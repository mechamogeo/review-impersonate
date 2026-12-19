"""Números observáveis do corpus de uma pessoa (base para persona.yaml).

Só conta o que está nos dados: volume, cadência de postagem, primeira resposta
do autor e marcadores de linguagem. Nada aqui é interpretação.
"""

import json
import re
import statistics
from collections import Counter

from pydantic import BaseModel, ConfigDict

from . import paths


class CorpusReply(BaseModel):
    model_config = ConfigDict(extra="ignore")
    by: str
    body: str


class CorpusComment(BaseModel):
    model_config = ConfigDict(extra="ignore")
    mr: str
    mr_state: str
    mr_author: str
    own_mr: bool
    note_id: int
    created_at: str
    type: str
    idx_in_thread: int
    thread_len: int
    thread_starter: str
    resolved: bool = False
    file: str | None = None
    line: int | None = None
    body: str
    replies: list[CorpusReply] = []


class CorpusStats(BaseModel):
    usuario: str
    periodo: list[str]
    comentarios_total: int
    em_mrs_de_outros: int
    em_mrs_proprias: int
    threads_abertas_em_mrs_de_outros: int
    mrs_de_outros_comentadas: int
    aprovacoes_no_periodo: int | None
    comentarios_por_mr: dict[str, float]
    tamanho_chars: dict[str, int]
    tipo: dict[str, int]
    threads_resolvidas: int
    primeira_resposta_do_autor: dict[str, int]
    cadencia: dict[str, int]
    por_extensao: dict[str, int]
    marcadores: dict[str, int]


ACEITE = re.compile(
    r"^\W*(procede|procedente|boa\b|feito|ajustad|corrigid|inclu[ií]|adicion|movid|renomead|"
    r"troquei|tirei|removi|registrei|atualizei|preenchi|concordo|valeu|bem visto|faz sentido|"
    r"segui a sua|tinha raz[aã]o|simplificad|resolvid|deixei)",
    re.IGNORECASE,
)
RECUSA = re.compile(
    r"(é intencional|fica como está|não foi necessário|prefiro não|comportamento esperado|"
    r"manter o mesmo comportamento|não tem processo|sem altera)",
    re.IGNORECASE,
)

MARCADORES: dict[str, str] = {
    "abre com 'Opa'": r"^\W*opa\b",
    "'Que tal'": r"que tal",
    "'O que acha'": r"o que acha",
    "'Talvez valha'": r"talvez valha",
    "rotula como dúvida": r"d[uú]vida",
    "rotula como sugestão/detalhe/nit": r"sugest[aã]o|detalhe|\bnit\b",
    "declara não bloqueante": (
        r"n[aã]o (é )?bloque|sem bloquear|a (seu|teu) crit[eé]rio|pode ignorar|tudo (bem|certo)"
    ),
    "admite o que não verificou": (
        r"n[aã]o (rodei|testei|simulei|cheguei a testar|consegui confirmar)"
        r"|s[oó] li o c[oó]digo|se n[aã]o me escapou"
    ),
    "'pelo que vi' / 'não achei'": r"pelo que vi|n[aã]o achei",
    "aponta fora do diff": r"fora do diff|fora das linhas",
    "fala da descrição do MR": r"descri[cç][aã]o",
    "fala de teste": r"\bteste",
    "fala de log": r"\blog",
    "fala de flag/toggle": r"\bflag|toggle",
    "fala de deploy/rollout": r"deploy|rollout|ativa[cç][aã]o",
    "fala de prod": r"\bpro?d\b|produ[cç][aã]o",
    "pede confirmação com Produto": r"\bproduto\b|\bPO\b",
    "bloco de código": r"```",
    "emoji": r"[\U0001F300-\U0001FAFF]",
}


def load_comments(user: str) -> list[CorpusComment]:
    path = paths.corpus_dir(user) / "comments.jsonl"
    if not path.exists():
        raise FileNotFoundError(f"corpus não encontrado: {path}. Rode bin/ri-collect {user}")
    return [CorpusComment.model_validate_json(line) for line in path.read_text().splitlines() if line.strip()]


def _first_reply_outcome(comment: CorpusComment) -> str:
    first = next((r for r in comment.replies if r.by == comment.mr_author), None)
    if first is None:
        return "sem_resposta"
    if RECUSA.search(first.body[:400]) and not ACEITE.search(first.body[:40]):
        return "recusou_ou_manteve"
    if ACEITE.search(first.body[:60]):
        return "aceitou"
    return "outra"


def outcome_of(comment: CorpusComment) -> str:
    return _first_reply_outcome(comment)


def compute(user: str) -> CorpusStats:
    rows = load_comments(user)
    others = [r for r in rows if not r.own_mr]
    starters = [r for r in others if r.idx_in_thread == 0]
    per_mr = Counter(r.mr for r in starters)
    per_minute = Counter(r.created_at[:16] for r in others)
    lengths = sorted(len(r.body) for r in starters)
    counts = sorted(per_mr.values())

    approvals: int | None = None
    source_file = paths.corpus_dir(user) / "source.json"
    events_file = paths.corpus_dir(user) / "events.json"  # corpus coletado antes de existir source.json
    if source_file.exists():
        approvals = json.loads(source_file.read_text()).get("approvals")
    elif events_file.exists():
        approvals = sum(1 for e in json.loads(events_file.read_text()) if e.get("action_name") == "approved")

    outcomes = Counter(_first_reply_outcome(r) for r in starters)
    extensions = Counter(r.file.rsplit(".", 1)[-1] if r.file else "(nota geral)" for r in starters)

    return CorpusStats(
        usuario=user,
        periodo=[min(r.created_at for r in rows)[:10], max(r.created_at for r in rows)[:10]] if rows else [],
        comentarios_total=len(rows),
        em_mrs_de_outros=len(others),
        em_mrs_proprias=len(rows) - len(others),
        threads_abertas_em_mrs_de_outros=len(starters),
        mrs_de_outros_comentadas=len(per_mr),
        aprovacoes_no_periodo=approvals,
        comentarios_por_mr={
            "mediana": statistics.median(counts) if counts else 0,
            "p75": counts[int(len(counts) * 0.75)] if counts else 0,
            "max": counts[-1] if counts else 0,
        },
        tamanho_chars={
            "mediana": int(statistics.median(lengths)) if lengths else 0,
            "p90": lengths[int(len(lengths) * 0.9)] if lengths else 0,
        },
        tipo=dict(Counter(r.type for r in starters)),
        threads_resolvidas=sum(1 for r in starters if r.resolved),
        primeira_resposta_do_autor={
            k: outcomes.get(k, 0) for k in ("aceitou", "recusou_ou_manteve", "outra", "sem_resposta")
        },
        cadencia={
            "minutos_com_postagem": len(per_minute),
            "max_no_mesmo_minuto": max(per_minute.values(), default=0),
            "minutos_com_3_ou_mais": sum(1 for v in per_minute.values() if v >= 3),
        },
        por_extensao=dict(extensions.most_common()),
        marcadores={
            name: sum(1 for r in starters if re.search(pattern, r.body, re.IGNORECASE | re.MULTILINE))
            for name, pattern in MARCADORES.items()
        },
    )


def render(stats: CorpusStats) -> str:
    lines: list[str] = []
    for key, value in stats.model_dump().items():
        if isinstance(value, dict):
            lines.append(f"{key}:")
            lines.extend(f"  {k}: {v}" for k, v in value.items())
        else:
            lines.append(f"{key}: {value}")
    return "\n".join(lines)
