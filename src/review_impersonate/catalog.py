"""Leitura do catálogo de regras e das personas (YAML -> pydantic)."""

from pathlib import Path

import yaml

from . import paths
from .models import CatalogFile, Persona, Rule, RuleExample


def load_examples(persona: str) -> dict[str, list[RuleExample]]:
    """Exemplos reais por regra. Ficam na pasta da persona (fora do git), não no catálogo compartilhado."""
    file = paths.persona_dir(persona) / "examples.yaml"
    if not file.exists():
        return {}
    doc = yaml.safe_load(file.read_text()) or {}
    return {rule_id: [RuleExample.model_validate(item) for item in items or []] for rule_id, items in doc.items()}


def dump_examples(examples: dict[str, list[RuleExample]]) -> str:
    doc = {rule_id: [item.model_dump(exclude_none=True) for item in items] for rule_id, items in examples.items()}
    return yaml.safe_dump(doc, allow_unicode=True, sort_keys=False, width=1000)


def load_catalog(directory: Path | None = None, *, examples_from: str | None = None) -> dict[str, Rule]:
    """Catálogo compartilhado. Com `examples_from`, junta os exemplos guardados na pasta daquela persona."""
    rules: dict[str, Rule] = {}
    files = sorted((directory or paths.catalog_dir()).glob("*.yaml"))
    if directory is None:
        files += sorted(paths.extra_catalog_dir().glob("*.yaml"))
    for file in files:
        doc = CatalogFile.model_validate(yaml.safe_load(file.read_text()))
        for rule in doc.rules:
            if rule.id in rules:
                raise ValueError(f"id repetido no catálogo: {rule.id} ({file.name})")
            rules[rule.id] = rule.model_copy(
                update={"group": rule.group or doc.group, "category": rule.category or doc.category}
            )
    if examples_from:
        for rule_id, examples in load_examples(examples_from).items():
            if rule_id in rules:
                rules[rule_id] = rules[rule_id].model_copy(update={"examples": examples})
    return rules


def load_persona(name: str) -> Persona:
    file = paths.persona_dir(name) / "persona.yaml"
    if not file.exists():
        known = ", ".join(list_personas()) or "(nenhuma)"
        raise FileNotFoundError(f"persona '{name}' não existe. Disponíveis: {known}")
    return Persona.model_validate(yaml.safe_load(file.read_text()))


def list_personas() -> list[str]:
    names = {
        p.parent.name
        for base in (paths.builtin_personas_dir(), paths.personas_dir())
        for p in base.glob("*/persona.yaml")
        if not p.parent.name.startswith("_")
    }
    return sorted(names)


def check_persona_against_catalog(persona: Persona, catalog: dict[str, Rule]) -> list[str]:
    """Pesos apontando para regra que não existe: quase sempre é erro de digitação."""
    return sorted(rule_id for rule_id in persona.rules if rule_id not in catalog)
