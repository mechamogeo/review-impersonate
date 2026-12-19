"""Unifica os achados de scanner de uma execução em `scan.json`.

Fontes:
- `pipeline.head.json` / `pipeline.base.json`: o que a pipeline da MR já produziu no
  GitLab (SAST, segredos, dependências, container, DAST) e a base para saber o que é novo;
- `sast.raw.json`: Semgrep local (pacotes do registry + regras deste repo);
- `gitleaks.json`, `trivy.json`: reforço local quando a pipeline não tem esses relatórios;
- `dast.json`: ZAP passivo, quando há alvo;
- `sonar.json`: issues do PR no SonarQube, quando a sessão consegue buscar.

Nada é descartado, mas o foco é o diff. Cada achado recebe um `scope`. Os que a MR
escreveu ou introduziu (`linha_nova`, `novo_na_mr`, `runtime`) exigem disposição explícita.
Os que já existiam ficam como contexto: `touched_preexisting` (em arquivo tocado) e
`context_only` (no resto do repo). Preexistente não se comenta, salvo necessidade.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

Scope = Literal["linha_nova", "arquivo_tocado", "novo_na_mr", "runtime", "ja_existia"]
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4, "unknown": 5}
SEMGREP_SEVERITY = {"ERROR": "high", "WARNING": "medium", "INFO": "low"}
ZAP_RISK = {"High": "high", "Medium": "medium", "Low": "low", "Informational": "info"}
# Só o que a MR escreveu ou introduziu exige disposição. O que já existia, mesmo em arquivo tocado,
# é contexto: não vira comentário, a menos que a revisão precise dele ou o usuário peça.
MANDATORY: tuple[Scope, ...] = ("linha_nova", "novo_na_mr", "runtime")
CONTEXT_LIMIT = 12


class ScanFinding(BaseModel):
    id: str = ""
    source: Literal["pipeline", "local", "sonar"]
    tool: str
    kind: str
    rule: str
    name: str
    severity: str
    file: str | None = None
    line: int | None = None
    package: str | None = None
    cwe: list[str] = []
    ri_rule: str | None = None
    scope: Scope
    must_dispose: bool = False
    message: str = ""


class ScanFile(BaseModel):
    sources: dict[str, str]
    counts: dict[str, int]
    by_severity: dict[str, int]
    must_dispose: int
    findings: list[ScanFinding]
    touched_preexisting: list[ScanFinding] = []
    context_only: list[ScanFinding]
    context_omitted: int = 0


def _load(path: Path) -> object:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError:
        return None


def _scope(file: str | None, line: int | None, added: dict[str, list[int]]) -> Scope:
    if file and file in added:
        return "linha_nova" if line and line in added[file] else "arquivo_tocado"
    return "ja_existia"


def _pipeline(run: Path, added: dict[str, list[int]], sources: dict[str, str]) -> list[ScanFinding]:
    context = _load(run / "context.json")
    forge = context.get("forge", "gitlab") if isinstance(context, dict) else "gitlab"
    if forge != "gitlab":
        sources["pipeline"] = f"não disponível em {forge}: só o GitLab entrega os achados de segurança da pipeline"
        return []
    head = _load(run / "pipeline.head.json")
    base = _load(run / "pipeline.base.json")
    if not isinstance(head, list):
        sources["pipeline"] = "não coletado (rode bin/ri-pipeline-scans)"
        return []
    base_ids = {item.get("uuid") for item in base} if isinstance(base, list) else set()
    comparable = bool(base_ids)
    sources["pipeline"] = f"{len(head)} achado(s) no head" + (
        f", comparado com {len(base_ids)} da base" if comparable else ", sem base para comparar"
    )
    out: list[ScanFinding] = []
    for item in head:
        location = item.get("location") or {}
        file, line = location.get("file"), location.get("start_line")
        package = ((location.get("dependency") or {}).get("package") or {}).get("name")
        identifiers = item.get("identifiers") or []
        scope = _scope(file, line, added)
        if scope == "ja_existia" and comparable and item.get("uuid") not in base_ids:
            scope = "novo_na_mr"
        rule = next((i["external_id"] for i in identifiers if i.get("external_type") == "semgrep_id"), None)
        out.append(
            ScanFinding(
                source="pipeline",
                tool=(item.get("scanner") or {}).get("external_id") or "gitlab",
                kind=item.get("report_type") or "sast",
                rule=rule or (identifiers[0]["external_id"] if identifiers else item.get("name", "")),
                name=item.get("name") or "",
                severity=(item.get("severity") or "unknown").lower(),
                file=file,
                line=line,
                package=package,
                cwe=[f"CWE-{i['external_id']}" for i in identifiers if i.get("external_type") == "cwe"],
                scope=scope,
                message=(item.get("description") or "").strip()[:400],
            )
        )
    return out


def _semgrep(run: Path, added: dict[str, list[int]], sources: dict[str, str]) -> list[ScanFinding]:
    raw = _load(run / "sast.raw.json")
    if not isinstance(raw, dict):
        sources["semgrep"] = "não rodou"
        return []
    results = raw.get("results", [])
    sources["semgrep"] = f"{len(results)} achado(s) em {len(raw.get('paths', {}).get('scanned', []))} arquivo(s)"
    out: list[ScanFinding] = []
    for item in results:
        extra = item.get("extra") or {}
        meta = extra.get("metadata") or {}
        start, end = item["start"]["line"], item["end"]["line"]
        lines = set(added.get(item["path"], []))
        hit = next((n for n in range(start, end + 1) if n in lines), None)
        cwe = meta.get("cwe") or []
        out.append(
            ScanFinding(
                source="local",
                tool="semgrep",
                kind="sast",
                rule=item["check_id"],
                name=item["check_id"].rsplit(".", 1)[-1],
                severity=SEMGREP_SEVERITY.get(extra.get("severity", ""), "unknown"),
                file=item["path"],
                line=hit or start,
                cwe=[cwe] if isinstance(cwe, str) else list(cwe),
                ri_rule=meta.get("ri_rule"),
                scope=_scope(item["path"], hit or start, added),
                message=(extra.get("message") or "").strip()[:400],
            )
        )
    return out


def _gitleaks(run: Path, added: dict[str, list[int]], sources: dict[str, str]) -> list[ScanFinding]:
    raw = _load(run / "gitleaks.json")
    if not isinstance(raw, list):
        sources["gitleaks"] = "não rodou"
        return []
    sources["gitleaks"] = f"{len(raw)} achado(s)"
    return [
        ScanFinding(
            source="local",
            tool="gitleaks",
            kind="secret_detection",
            rule=item.get("RuleID", ""),
            name=item.get("Description") or item.get("RuleID", ""),
            severity="high",
            file=item.get("File"),
            line=item.get("StartLine"),
            ri_rule="RI-SEC-005",
            scope=_scope(item.get("File"), item.get("StartLine"), added),
            message="valor omitido no relatório",
        )
        for item in raw
    ]


def _trivy(run: Path, added: dict[str, list[int]], sources: dict[str, str]) -> list[ScanFinding]:
    raw = _load(run / "trivy.json")
    if not isinstance(raw, dict):
        sources["trivy"] = "não rodou"
        return []
    out: list[ScanFinding] = []
    for result in raw.get("Results") or []:
        target = result.get("Target")
        for vuln in result.get("Vulnerabilities") or []:
            out.append(
                ScanFinding(
                    source="local",
                    tool="trivy",
                    kind="dependency_scanning",
                    rule=vuln.get("VulnerabilityID", ""),
                    name=vuln.get("Title") or vuln.get("VulnerabilityID", ""),
                    severity=(vuln.get("Severity") or "unknown").lower(),
                    file=target,
                    package=f"{vuln.get('PkgName')}@{vuln.get('InstalledVersion')}",
                    cwe=vuln.get("CweIDs") or [],
                    scope=_scope(target, None, added),
                    message=f"corrigido em {vuln.get('FixedVersion') or 'sem versão corrigida'}",
                )
            )
    sources["trivy"] = f"{len(out)} achado(s)"
    return out


def _dast(run: Path, sources: dict[str, str]) -> list[ScanFinding]:
    raw = _load(run / "dast.json")
    if not isinstance(raw, dict):
        sources["dast"] = "não rodou: nenhum alvo informado (target:<url> ou targets.yaml)"
        return []
    if raw.get("skipped"):
        sources["dast"] = f"pulado: {raw['skipped']}"
        return []
    alerts = raw.get("alerts") or []
    sources["dast"] = f"{len(alerts)} alerta(s) em {raw.get('target')}"
    return [
        ScanFinding(
            source="local",
            tool="zap",
            kind="dast",
            rule=str(alert.get("cwe") or alert.get("name")),
            name=alert.get("name") or "",
            severity=ZAP_RISK.get(str(alert.get("risk", "")).split(" ")[0], "unknown"),
            file=next((s.get("uri") for s in alert.get("samples") or []), None),
            cwe=[f"CWE-{alert['cwe']}"] if alert.get("cwe") not in (None, "-1", "0") else [],
            scope="runtime",
            message=(alert.get("solution") or "")[:400],
        )
        for alert in alerts
    ]


def _sonar(run: Path, added: dict[str, list[int]], sources: dict[str, str]) -> list[ScanFinding]:
    raw = _load(run / "sonar.json")
    if not isinstance(raw, list):
        sources["sonar"] = "não coletado (opcional; a skill busca pelo MCP do SonarQube quando existe)"
        return []
    sources["sonar"] = f"{len(raw)} issue(s) do PR"
    out: list[ScanFinding] = []
    for item in raw:
        file = item.get("file")
        line = item.get("line")
        scope = _scope(file, line, added)
        out.append(
            ScanFinding(
                source="sonar",
                tool="sonarqube",
                kind=str(item.get("type") or "code_smell").lower(),
                rule=item.get("rule") or "",
                name=item.get("message") or item.get("rule") or "",
                severity=str(item.get("severity") or "unknown").lower(),
                file=file,
                line=line,
                scope="novo_na_mr" if scope == "ja_existia" else scope,
                message=(item.get("message") or "")[:400],
            )
        )
    return out


def merge(run: Path) -> ScanFile:
    added_raw = _load(run / "added_lines.json")
    added: dict[str, list[int]] = added_raw if isinstance(added_raw, dict) else {}
    sources: dict[str, str] = {}
    findings = [
        *_pipeline(run, added, sources),
        *_semgrep(run, added, sources),
        *_gitleaks(run, added, sources),
        *_trivy(run, added, sources),
        *_dast(run, sources),
        *_sonar(run, added, sources),
    ]
    # o mesmo ponto visto pela pipeline e pelo scanner local conta uma vez (fica o da pipeline)
    seen: set[tuple[str | None, int | None, str]] = set()
    unique: list[ScanFinding] = []
    for finding in sorted(findings, key=lambda f: f.source != "pipeline"):
        key = (finding.file, finding.line, (finding.cwe[0] if finding.cwe else finding.rule).lower())
        if finding.kind == "sast" and key in seen:
            continue
        seen.add(key)
        unique.append(finding)

    unique.sort(key=lambda f: (SEVERITY_ORDER.get(f.severity, 5), f.scope != "linha_nova", f.file or "", f.line or 0))
    for number, finding in enumerate(unique, 1):
        finding.id = f"S{number}"
        finding.must_dispose = finding.scope in MANDATORY

    mandatory = [f for f in unique if f.must_dispose]
    touched = [f for f in unique if f.scope == "arquivo_tocado"]
    context = [f for f in unique if f.scope == "ja_existia"]
    result = ScanFile(
        sources=sources,
        counts=dict(Counter(f.scope for f in unique)),
        by_severity=dict(Counter(f.severity for f in unique)),
        must_dispose=len(mandatory),
        findings=mandatory,
        touched_preexisting=touched,
        context_only=context[:CONTEXT_LIMIT],
        context_omitted=max(0, len(context) - CONTEXT_LIMIT),
    )
    (run / "scan.json").write_text(result.model_dump_json(indent=2))
    return result


def render(scan: ScanFile) -> str:
    lines = [f"  {name}: {status}" for name, status in scan.sources.items()]
    lines.append(f"  por escopo: {scan.counts}; por severidade: {scan.by_severity}")
    lines.append(f"  exigem disposição na revisão (linha nova, novo na MR ou runtime): {scan.must_dispose}")
    lines.append(f"  já existiam em arquivo tocado (contexto, não se comenta): {len(scan.touched_preexisting)}")
    for finding in scan.findings:
        where = f"{finding.file}:{finding.line}" if finding.line else (finding.package or finding.file or "-")
        lines.append(
            f"    {finding.id} [{finding.severity}/{finding.scope}] {finding.tool} {finding.name[:60]} @ {where}"
        )
    return "\n".join(lines)


SECRET_TOKEN = __import__("re").compile(r"[A-Za-z0-9_\-+/=]{24,}")


def leaked_secrets(run: Path) -> list[str]:
    """Confere se algum valor apontado pelo Gitleaks foi copiado para a saída da revisão."""
    raw = _load(run / "gitleaks.json")
    context = _load(run / "context.json")
    if not isinstance(raw, list) or not isinstance(context, dict) or not context.get("worktree"):
        return []
    worktree = Path(context["worktree"])
    tokens: set[str] = set()
    for item in raw:
        source = worktree / str(item.get("File"))
        if not source.is_file():
            continue
        lines = source.read_text(errors="ignore").splitlines()
        start, end = int(item.get("StartLine") or 0), int(item.get("EndLine") or item.get("StartLine") or 0)
        for line in lines[max(0, start - 1) : end]:
            tokens.update(SECRET_TOKEN.findall(line))
    leaked: list[str] = []
    outputs = [
        *run.glob("findings.*.json"),
        run / "review.json",
        run / "review.md",
        run / "triage.json",
        run / "advisor.json",
    ]
    for output in outputs:
        if output.exists():
            text = output.read_text(errors="ignore")
            leaked += [f"{output.name}: valor de segredo copiado ({token[:4]}…)" for token in tokens if token in text]
    return leaked
