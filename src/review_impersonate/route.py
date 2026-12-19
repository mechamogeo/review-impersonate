"""Roteamento determinístico: quais regras do catálogo se aplicam a uma MR.

Uma regra entra quando algum gatilho casa (caminho + regex nas linhas
adicionadas/removidas, regex no título/descrição) ou quando é `always`.
Regras com peso 0 na persona ficam de fora. Os hits são pistas para o
investigador, não achados.
"""

import fnmatch
import json
import re
from pathlib import Path

from . import link
from .catalog import load_catalog, load_persona
from .models import Candidates, FileHit, FileSummary, HitSample, MrSummary, PlanStep, Rule, SelectedRule
from .scan import ScanFile

MAX_SAMPLES_PER_FILE = 6
MAX_FILES_PER_RULE = 12
HUNK = re.compile(r"@@ -(\d+)(?:,\d+)? \+(\d+)")

Line = tuple[int, str]

# Grupos que cabem juntos num mesmo investigador (menos agentes, menos contexto repetido).
MERGE = (("seguranca", "comportamento"), ("entrega", "acabamento", "infra"))
# Regra do catálogo que recebe cada tipo de achado de scanner (quando o achado não traz `ri_rule`).
SCAN_KIND_RULE = {
    "sast": "RI-SAST-001",
    "secret_detection": "RI-SEC-005",
    "dependency_scanning": "RI-SCA-001",
    "container_scanning": "RI-SCA-001",
    "dast": "RI-DAST-001",
}


def scan_hits(run_dir: Path) -> dict[str, list[FileHit]]:
    """Achados de scanner que exigem disposição viram pistas da regra correspondente."""
    file = run_dir / "scan.json"
    if not file.exists():
        return {}
    scan = ScanFile.model_validate_json(file.read_text())
    hits: dict[str, list[FileHit]] = {}
    for finding in scan.findings:
        rule_id = finding.ri_rule or SCAN_KIND_RULE.get(finding.kind, "RI-SAST-001")
        text = f"{finding.id} [{finding.severity}] {finding.tool}: {finding.name}"[:160]
        sample = HitSample(line=finding.line or 0, side="scanner", text=text, pattern=finding.id)
        hits.setdefault(rule_id, []).append(FileHit(path=finding.file or finding.package or "-", samples=[sample]))
    return hits


SMALL_DIFF_LINES = 150


def build_plan(groups: dict[str, list[str]], added_lines: int) -> list[PlanStep]:
    """Escada de modelos: Haiku executa, Sonnet aconselha, e só sobe quando o conselheiro pede."""
    present = list(groups)
    batches: list[list[str]] = []
    if added_lines < SMALL_DIFF_LINES:
        half = (len(present) + 1) // 2
        batches = [b for b in (present[:half], present[half:]) if b]
    else:
        used: set[str] = set()
        for pair in MERGE:
            batch = [g for g in pair if g in groups]
            if batch:
                batches.append(batch)
                used.update(batch)
        batches += [[g] for g in present if g not in used]
    steps = [PlanStep(step="triagem", model="haiku")]
    steps += [PlanStep(step="investigacao", groups=batch, model="haiku") for batch in batches]
    steps += [
        PlanStep(step="conselho", model="sonnet", effort="low"),
        PlanStep(
            step="reinvestigacao", model="sonnet", effort="medium",
            when="só para os grupos em advisor.json -> reinvestigar ou com veredito escalar",
        ),
        PlanStep(
            step="fecho", model="sonnet", effort="low",
            when="modelo e effort vêm de advisor.json; opus só com complexidade alta",
        ),
    ]  # fmt: skip
    return steps


class ChangedFile:
    def __init__(self, change: dict) -> None:
        self.path: str = change["new_path"]
        self.new: bool = bool(change.get("new_file"))
        self.deleted: bool = bool(change.get("deleted_file"))
        self.added, self.removed = split_diff(change.get("diff") or "")


def split_diff(diff: str) -> tuple[list[Line], list[Line]]:
    added: list[Line] = []
    removed: list[Line] = []
    new_n = old_n = 0
    for line in diff.splitlines():
        match = HUNK.match(line)
        if match:
            old_n, new_n = int(match.group(1)), int(match.group(2))
        elif line.startswith("+") and not line.startswith("+++"):
            added.append((new_n, line[1:]))
            new_n += 1
        elif line.startswith("-") and not line.startswith("---"):
            removed.append((old_n, line[1:]))
            old_n += 1
        else:
            new_n += 1
            old_n += 1
    return added, removed


def _path_matches(path: str, globs: list[str]) -> bool:
    return not globs or any(fnmatch.fnmatch(path, glob) for glob in globs)


def _samples(rule: Rule, file: ChangedFile) -> list[HitSample]:
    samples: list[HitSample] = []
    for side, patterns, lines in (
        ("added", rule.when.added, file.added),
        ("removed", rule.when.removed, file.removed),
    ):
        for pattern in patterns:
            regex = re.compile(pattern, re.IGNORECASE)
            for number, text in lines:
                if len(samples) >= MAX_SAMPLES_PER_FILE:
                    return samples
                if regex.search(text):
                    samples.append(HitSample(line=number, side=side, text=text.strip()[:160], pattern=pattern))
    if rule.when.deleted_file and file.deleted:
        samples.append(HitSample(line=0, side="deleted_file", text=file.path, pattern="deleted_file"))
    if rule.when.any_change and (file.added or file.removed) and not samples:
        first = file.added[0][0] if file.added else 0
        samples.append(HitSample(line=first, side="any", text="", pattern="any_change"))
    return samples


def route(run_dir: Path, persona_name: str) -> Candidates:
    persona = load_persona(persona_name)
    catalog = load_catalog()
    mr = json.loads((run_dir / "mr.json").read_text())
    changes = json.loads((run_dir / "changes.json").read_text())["changes"]
    files = [ChangedFile(change) for change in changes]
    mr_text = f"{mr.get('title', '')}\n{mr.get('description') or ''}"
    has_dast = (run_dir / "dast.json").exists()
    from_scanner = scan_hits(run_dir)
    together = link.related(run_dir)

    selected: list[SelectedRule] = []
    for rule in catalog.values():
        weight = persona.weight(rule.id)
        if rule.id not in from_scanner and (weight == 0 or (rule.id.startswith("RI-DAST") and not has_dast)):
            continue
        reasons = ["always"] if rule.when.always else []
        reasons += [f"mr~/{p}/" for p in rule.when.mr if re.search(p, mr_text, re.IGNORECASE)]
        if rule.when.related and together:
            reasons.append("related:" + ",".join(entry.ref for entry in together))
        hits: list[FileHit] = []
        for file in files:
            if not _path_matches(file.path, rule.when.paths):
                continue
            if rule.when.exclude_paths and _path_matches(file.path, rule.when.exclude_paths):
                continue
            samples = _samples(rule, file)
            if samples:
                hits.append(FileHit(path=file.path, samples=samples))
        if rule.id in from_scanner:
            reasons.append(f"scanner:{len(from_scanner[rule.id])}")
            hits = [*from_scanner[rule.id], *hits]
            weight = max(weight, 4)  # achado de scanner ligado à MR nunca fica para o fim da fila
        if hits or reasons:
            selected.append(
                SelectedRule(
                    id=rule.id, name=rule.name, group=rule.group, category=rule.category,
                    kind=rule.kind, severity=rule.severity, weight=weight,
                    reasons=reasons, hits=hits[:MAX_FILES_PER_RULE],
                )
            )  # fmt: skip

    selected.sort(key=lambda r: (-r.weight, r.id))
    groups: dict[str, list[str]] = {}
    for rule_sel in selected:
        groups.setdefault(rule_sel.group, []).append(rule_sel.id)

    added_lines = sum(len(f.added) for f in files)
    return Candidates(
        persona=persona_name,
        mr=MrSummary(
            title=mr.get("title"),
            author=(mr.get("author") or {}).get("username"),
            files=len(files),
            added_lines=added_lines,
            removed_lines=sum(len(f.removed) for f in files),
        ),
        max_comments=persona.volume.max_comments(added_lines),
        plan=build_plan(groups, added_lines),
        file_list=[
            FileSummary(path=f.path, added=len(f.added), removed=len(f.removed), new=f.new, deleted=f.deleted)
            for f in files
        ],
        rules_total=len(catalog),
        rules_selected=len(selected),
        groups=groups,
        rules=selected,
    )


def write_candidates(run_dir: Path, persona_name: str) -> Candidates:
    candidates = route(run_dir, persona_name)
    (run_dir / "candidates.json").write_text(candidates.model_dump_json(indent=2))
    return candidates
