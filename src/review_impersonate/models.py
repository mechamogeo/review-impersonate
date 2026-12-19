"""Modelos pydantic: catálogo de regras, persona, achados e revisão.

São o contrato entre os scripts e os agentes. `ri validate <run>` confere a
saída de cada agente contra estes modelos.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Severity = Literal["blocker", "major", "minor", "info"]
RuleKind = Literal["investigation", "pattern", "process"]
FindingKind = Literal["problema", "duvida", "sugestao", "nit"]
Verification = Literal["read", "executed", "diff-only", "assumed"]
Verdict = Literal["aprovaria", "aprovaria-com-comentarios", "seguraria-aprovacao"]
ModelName = Literal["haiku", "sonnet", "opus"]
Effort = Literal["low", "medium", "high"]
Complexity = Literal["baixa", "media", "alta"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Loose(BaseModel):
    """Saída de agente: campos a mais não derrubam a execução."""

    model_config = ConfigDict(extra="ignore")


# ---------------------------------------------------------------- catálogo


class When(Strict):
    paths: list[str] = []
    exclude_paths: list[str] = []
    added: list[str] = []
    removed: list[str] = []
    mr: list[str] = []
    always: bool = False
    deleted_file: bool = False
    any_change: bool = False
    related: bool = False  # entra quando a MR foi enviada junto com outra (ri link)

    @field_validator("added", "removed", "mr")
    @classmethod
    def _regex_compila(cls, value: list[str]) -> list[str]:
        for pattern in value:
            re.compile(pattern)
        return value


class RuleExample(Strict):
    mr: str
    ponto: str
    outcome: str | None = None


class Rule(Strict):
    id: str = Field(pattern=r"^RI-[A-Z]+-\d{3}$")
    name: str
    kind: RuleKind = "investigation"
    severity: Severity = "minor"
    when: When = When()
    check: str
    ask: str
    examples: list[RuleExample] = []
    group: str = ""
    category: str = ""


class CatalogFile(Strict):
    group: str
    category: str
    rules: list[Rule]


# ----------------------------------------------------------------- persona


class AuthorReplies(Strict):
    accepted: int = 0
    kept_or_declined: int = 0
    other: int = 0
    no_reply: int = 0


class CorpusInfo(Strict):
    period: list[str] = []
    threads_on_others_mrs: int = 0
    mrs_commented: int = 0
    approvals_in_period: int = 0
    author_first_reply: AuthorReplies = AuthorReplies()


class BudgetStep(Strict):
    max_added_lines: int
    max_comments: int


class Volume(Strict):
    comments_per_mr_median: float = 0
    comments_per_mr_p75: float = 0
    comments_per_mr_max: int = 0
    budget: list[BudgetStep] = []
    silence_is_valid: bool = True
    min_confidence_to_comment: float = Field(default=0.6, ge=0, le=1)

    def max_comments(self, added_lines: int) -> int:
        for step in sorted(self.budget, key=lambda s: s.max_added_lines):
            if added_lines <= step.max_added_lines:
                return step.max_comments
        return self.budget[-1].max_comments if self.budget else 5


class Persona(Strict):
    persona: str
    display_name: str
    language: str = "pt-BR"
    corpus: CorpusInfo = CorpusInfo()
    volume: Volume = Volume()
    default_rule_weight: int = Field(default=0, ge=0, le=5)
    rules: dict[str, int] = {}
    never: list[str] = []
    severity_voice: dict[Severity, str] = {}
    approval_blockers: list[str] = []

    @field_validator("rules")
    @classmethod
    def _pesos_validos(cls, value: dict[str, int]) -> dict[str, int]:
        for rule_id, weight in value.items():
            if not 0 <= weight <= 5:
                raise ValueError(f"peso de {rule_id} fora de 0..5: {weight}")
        return value

    def weight(self, rule_id: str) -> int:
        return self.rules.get(rule_id, self.default_rule_weight)


# ------------------------------------------------- roteamento (ri route)


class HitSample(Strict):
    line: int
    side: str
    text: str
    pattern: str


class FileHit(Strict):
    path: str
    samples: list[HitSample]


class SelectedRule(Strict):
    id: str
    name: str
    group: str
    category: str
    kind: RuleKind
    severity: Severity
    weight: int
    reasons: list[str]
    hits: list[FileHit]


class FileSummary(Strict):
    path: str
    added: int
    removed: int
    new: bool
    deleted: bool


class MrSummary(Strict):
    title: str | None
    author: str | None
    files: int
    added_lines: int
    removed_lines: int


class PlanStep(Strict):
    """Uma etapa com modelo. A execução sobe de modelo só quando o conselheiro pede."""

    step: str
    groups: list[str] = []
    model: ModelName
    effort: Effort | None = None
    when: str = "sempre"


class Candidates(Strict):
    persona: str
    mr: MrSummary
    max_comments: int
    plan: list[PlanStep] = []
    file_list: list[FileSummary]
    rules_total: int
    rules_selected: int
    groups: dict[str, list[str]]
    rules: list[SelectedRule]


# ------------------------------------------------------ saída dos agentes


class Evidence(Loose):
    where: str
    what: str


class Finding(Loose):
    rule: str
    file: str | None = None
    line: int | None = None
    in_diff: bool = True
    preexisting: bool = False
    claim: str
    scenario: str
    evidence: list[Evidence] = []
    verification: Verification = "read"
    unverified: str = ""
    proposal: str = ""
    alternative: str = ""
    neighbor: str = ""
    kind: FindingKind = "problema"
    severity: Severity = "minor"
    confidence: float = Field(default=0.5, ge=0, le=1)


ScanVerdict = Literal["confirmado", "falso_positivo", "fora_do_escopo"]


class ScanDisposition(Loose):
    """O que a revisão concluiu sobre um achado de scanner. Todo `must_dispose` precisa de uma."""

    scan_id: str
    verdict: ScanVerdict
    note: str
    finding_rule: str | None = None


class Discarded(Loose):
    rule: str
    why: str


class FindingsFile(Loose):
    group: str
    rules_checked: list[str] = []
    findings: list[Finding] = []
    discarded: list[Discarded] = []
    scanner_dispositions: list[ScanDisposition] = []
    needs_opus: bool = False
    needs_opus_reason: str = ""


class ReviewComment(Loose):
    rule: str
    file: str | None = None
    line: int | None = None
    in_diff: bool = True
    severity: Severity = "minor"
    kind: FindingKind = "problema"
    confidence: float = Field(default=0.5, ge=0, le=1)
    body: str


class NotCommented(Loose):
    rule: str = ""
    claim: str = ""
    why: str = ""


class Review(Loose):
    persona: str
    mr: str
    simulated: Literal[True] = True
    verdict: Verdict
    verdict_reason: str = ""
    comments: list[ReviewComment] = []
    not_commented: list[NotCommented] = []
    scanner: list[ScanDisposition] = []


# ------------------------------------------------------------- conselheiro


class AdvisorVerdict(Loose):
    group: str = ""
    rule: str
    file: str | None = None
    line: int | None = None
    verdict: Literal["confirmado", "derrubado", "escalar"]
    confidence: float = Field(default=0.5, ge=0, le=1)
    note: str = ""


class Reinvestigate(Loose):
    group: str
    rule: str
    hint: str = ""


class Advice(Loose):
    complexity: Complexity
    complexity_reason: str = ""
    verdicts: list[AdvisorVerdict] = []
    reinvestigar: list[Reinvestigate] = []
    final_model: Literal["sonnet", "opus"] = "sonnet"
    final_effort: Effort = "low"
