"""Pacote portátil de persona: exportar para outra pessoa reusar, e importar.

Um pacote é uma pasta `<usuario>.ripack/` com:

  manifest.json        versão do formato, persona, modo, contagens
  soul.parquet         a persona em linhas (kind, key, value_json, text): metadados,
                       tetos de volume, peso por regra, o que nunca comenta e a voz
  thinking.graph.jsonl grafo persona -> regra -> grupo -> exemplo/traço de voz.
                       Cada nó traz `text` pronto para virar embedding e `payload`
                       para o Qdrant; cada aresta liga dois ids de nó.
  rules.parquet        o recorte do catálogo usado pela persona (para o pacote
                       funcionar mesmo se o catálogo de quem importa for outro)

`soul.parquet` é a fonte de verdade na importação: `ri import` refaz
persona.yaml e voice.md a partir dele.

Modo `share` (padrão) tira os exemplos, que citam MRs e código internos. Modo
`internal` mantém. O guia de voz vai nos dois modos e contém frases da pessoa
com nomes de classes internas: revise antes de mandar para fora da empresa.
"""

import hashlib
import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import duckdb
import yaml
from pydantic import BaseModel

from . import __version__, paths
from .catalog import check_persona_against_catalog, dump_examples, load_catalog, load_persona
from .models import Persona, Rule, RuleExample

PACK_FORMAT = 1
Mode = Literal["share", "internal"]


class Manifest(BaseModel):
    format: int = PACK_FORMAT
    tool_version: str = __version__
    persona: str
    display_name: str
    mode: Mode
    created_at: str
    rules: int
    graph_nodes: int
    graph_edges: int
    voice_sha256: str
    notice: str = (
        "Perfil derivado de comentários de revisão de uma pessoa real. Serve para simular "
        "o estilo de revisão dela em relatórios locais. Não publique texto gerado como se fosse dela."
    )


class SoulRow(BaseModel):
    persona: str
    kind: str
    key: str
    value_json: str
    text: str


class GraphNode(BaseModel):
    type: Literal["node"] = "node"
    id: str
    kind: str
    text: str
    payload: dict


class GraphEdge(BaseModel):
    type: Literal["edge"] = "edge"
    src: str
    dst: str
    kind: str
    weight: float = 1.0


def _voice_sections(voice: str) -> list[tuple[str, str]]:
    sections: list[tuple[str, str]] = []
    title, buffer = "intro", []
    for line in voice.splitlines():
        if line.startswith("## "):
            if "".join(buffer).strip():
                sections.append((title, "\n".join(buffer).strip()))
            title, buffer = line[3:].strip(), []
        else:
            buffer.append(line)
    if "".join(buffer).strip():
        sections.append((title, "\n".join(buffer).strip()))
    return sections


def _soul_rows(persona: Persona, voice: str) -> list[SoulRow]:
    name = persona.persona

    def row(kind: str, key: str, value: object, text: str = "") -> SoulRow:
        return SoulRow(persona=name, kind=kind, key=key, value_json=json.dumps(value, ensure_ascii=False), text=text)

    meta = persona.model_dump(include={"persona", "display_name", "language", "default_rule_weight"})
    rows = [
        row("meta", "persona", meta),
        row("meta", "corpus", persona.corpus.model_dump()),
        row("volume", "volume", persona.volume.model_dump()),
        row("severity_voice", "severity_voice", persona.severity_voice),
        row("voice", "voice.md", {"sha256": hashlib.sha256(voice.encode()).hexdigest()}, voice),
    ]
    rows += [row("rule_weight", rule_id, weight) for rule_id, weight in sorted(persona.rules.items())]
    rows += [row("never", str(i), item, item) for i, item in enumerate(persona.never)]
    rows += [row("approval_blocker", str(i), item, item) for i, item in enumerate(persona.approval_blockers)]
    rows += [row("voice_section", title, {"order": i}, body) for i, (title, body) in enumerate(_voice_sections(voice))]
    return rows


def _graph(
    persona: Persona, catalog: dict[str, Rule], voice: str, mode: Mode
) -> tuple[list[GraphNode], list[GraphEdge]]:
    pid = f"persona:{persona.persona}"
    nodes = [
        GraphNode(
            id=pid, kind="persona", text=f"Perfil de revisão de {persona.display_name}",
            payload={"persona": persona.persona, "language": persona.language},
        )
    ]  # fmt: skip
    edges: list[GraphEdge] = []
    seen_groups: set[str] = set()
    for rule_id, weight in sorted(persona.rules.items()):
        rule = catalog.get(rule_id)
        if rule is None or weight == 0:
            continue
        rid, gid = f"rule:{rule.id}", f"group:{rule.group}"
        nodes.append(
            GraphNode(
                id=rid, kind="rule", text=f"{rule.name}\n{rule.check}\nPergunta: {rule.ask}",
                payload={"rule": rule.id, "group": rule.group, "severity": rule.severity, "kind": rule.kind},
            )
        )  # fmt: skip
        if rule.group not in seen_groups:
            seen_groups.add(rule.group)
            nodes.append(GraphNode(id=gid, kind="group", text=rule.group, payload={"group": rule.group}))
        edges.append(GraphEdge(src=pid, dst=rid, kind="procura", weight=weight / 5))
        edges.append(GraphEdge(src=rid, dst=gid, kind="pertence_a"))
        if mode == "internal":
            for i, example in enumerate(rule.examples):
                eid = f"example:{rule.id}:{i}"
                nodes.append(
                    GraphNode(
                        id=eid, kind="example", text=example.ponto,
                        payload={"mr": example.mr, "outcome": example.outcome, "rule": rule.id},
                    )
                )  # fmt: skip
                edges.append(GraphEdge(src=rid, dst=eid, kind="exemplificada_por"))
    for i, (title, body) in enumerate(_voice_sections(voice)):
        vid = f"voice:{persona.persona}:{i}"
        nodes.append(GraphNode(id=vid, kind="voice_trait", text=f"{title}\n{body}", payload={"section": title}))
        edges.append(GraphEdge(src=pid, dst=vid, kind="escreve_assim"))
    return nodes, edges


def _write_parquet(rows: list[dict], target: Path) -> None:
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as tmp:
        for item in rows:
            tmp.write(json.dumps(item, ensure_ascii=False) + "\n")
        source = tmp.name
    con = duckdb.connect()
    con.execute(
        f"COPY (SELECT * FROM read_json_auto('{source}', format='newline_delimited')) "
        f"TO '{target}' (FORMAT PARQUET, COMPRESSION ZSTD)"
    )
    Path(source).unlink()


def export_pack(name: str, out_dir: Path, mode: Mode = "share") -> Path:
    persona = load_persona(name)
    catalog = load_catalog(examples_from=name)
    missing = check_persona_against_catalog(persona, catalog)
    if missing:
        raise ValueError(f"persona aponta para regras fora do catálogo: {', '.join(missing)}")
    voice = (paths.persona_dir(name) / "voice.md").read_text()

    pack = out_dir / f"{name}.ripack"
    pack.mkdir(parents=True, exist_ok=True)

    _write_parquet([r.model_dump() for r in _soul_rows(persona, voice)], pack / "soul.parquet")

    used = [catalog[rule_id] for rule_id, weight in persona.rules.items() if weight > 0]
    rule_rows = []
    for rule in used:
        data = rule.model_dump()
        if mode == "share":
            data["examples"] = []
        rule_rows.append({"id": rule.id, "group": rule.group, "rule_json": json.dumps(data, ensure_ascii=False)})
    _write_parquet(rule_rows, pack / "rules.parquet")

    nodes, edges = _graph(persona, catalog, voice, mode)
    with (pack / "thinking.graph.jsonl").open("w") as handle:
        for item in [*nodes, *edges]:
            handle.write(item.model_dump_json() + "\n")

    manifest = Manifest(
        persona=persona.persona, display_name=persona.display_name, mode=mode,
        created_at=datetime.now(UTC).isoformat(timespec="seconds"), rules=len(used),
        graph_nodes=len(nodes), graph_edges=len(edges),
        voice_sha256=hashlib.sha256(voice.encode()).hexdigest(),
    )  # fmt: skip
    (pack / "manifest.json").write_text(manifest.model_dump_json(indent=2))
    return pack


def import_pack(pack: Path, *, force: bool = False) -> Path:
    manifest = Manifest.model_validate_json((pack / "manifest.json").read_text())
    if manifest.format != PACK_FORMAT:
        raise ValueError(f"formato de pacote {manifest.format} não suportado (esperado {PACK_FORMAT})")
    target = paths.personas_dir() / manifest.persona
    if target.exists() and not force:
        raise FileExistsError(f"{target} já existe. Use --force para sobrescrever.")

    con = duckdb.connect()
    rows = con.execute(f"SELECT kind, key, value_json, text FROM read_parquet('{pack / 'soul.parquet'}')").fetchall()
    by_kind: dict[str, list[tuple[str, object, str]]] = {}
    for kind, key, value_json, text in rows:
        by_kind.setdefault(kind, []).append((key, json.loads(value_json), text))

    meta = {key: value for key, value, _ in by_kind.get("meta", [])}
    base = meta["persona"]
    if not isinstance(base, dict):
        raise ValueError("soul.parquet sem a linha meta/persona")
    persona = Persona.model_validate(
        {
            **base,
            "corpus": meta.get("corpus", {}),
            "volume": by_kind["volume"][0][1],
            "severity_voice": by_kind["severity_voice"][0][1] if "severity_voice" in by_kind else {},
            "rules": {key: value for key, value, _ in by_kind.get("rule_weight", [])},
            "never": [text for _, _, text in sorted(by_kind.get("never", []), key=lambda r: int(r[0]))],
            "approval_blockers": [
                text for _, _, text in sorted(by_kind.get("approval_blocker", []), key=lambda r: int(r[0]))
            ],
        }
    )
    voice = by_kind["voice"][0][2]
    if hashlib.sha256(voice.encode()).hexdigest() != manifest.voice_sha256:
        raise ValueError("voice.md do pacote não confere com o manifest (arquivo alterado ou corrompido)")

    target.mkdir(parents=True, exist_ok=True)
    header = f"# Importado de {pack.name} em {datetime.now(UTC).date()} (modo {manifest.mode}).\n"
    (target / "persona.yaml").write_text(
        header + yaml.safe_dump(persona.model_dump(), allow_unicode=True, sort_keys=False)
    )
    (target / "voice.md").write_text(voice)

    # regras que o catálogo local não tem entram num arquivo à parte, sem tocar nas existentes
    local = load_catalog()
    imported = [
        json.loads(rule_json)
        for (rule_json,) in con.execute(f"SELECT rule_json FROM read_parquet('{pack / 'rules.parquet'}')").fetchall()
    ]
    # exemplos (só vêm em pacote do modo internal) ficam na pasta da persona, nunca no catálogo
    examples = {r["id"]: [RuleExample.model_validate(x) for x in r["examples"]] for r in imported if r.get("examples")}
    if examples:
        (target / "examples.yaml").write_text(
            "# Exemplos reais por regra, importados com a persona. Citam MRs e código internos: fora do git.\n"
            + dump_examples(examples)
        )
    new_rules = [Rule.model_validate(r) for r in imported if r["id"] not in local]
    if new_rules:
        by_group: dict[str, list[Rule]] = {}
        for rule in new_rules:
            by_group.setdefault(rule.group, []).append(rule)
        for group, group_rules in by_group.items():
            paths.extra_catalog_dir().mkdir(parents=True, exist_ok=True)
            file = paths.extra_catalog_dir() / f"importado-{manifest.persona}-{group}.yaml"
            doc = {
                "group": group,
                "category": group_rules[0].category,
                "rules": [r.model_dump(exclude={"group", "category", "examples"}) for r in group_rules],
            }
            file.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False))
    return target
