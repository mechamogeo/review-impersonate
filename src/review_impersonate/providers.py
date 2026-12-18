"""Quem executa cada etapa com modelo.

A escada do review-impersonate é a mesma para qualquer agente de linha de comando: triagem e
investigação no modelo pequeno, conselho e redação no médio, e o grande só quando sobra um ponto
bloqueante. O que muda de um agente para outro é o comando, os nomes dos modelos e o quanto ele
consegue se isolar. Um provider descreve essas três coisas.

Fontes, da menos para a mais específica (a última ganha):

1. `claude`, embutido, que é o caminho testado;
2. `providers/presets.yaml`, no repositório: outros agentes, montados a partir da documentação deles;
3. `<dados>/providers.yaml`: os seus, ou ajustes por cima dos anteriores.

Os nomes `haiku`, `sonnet` e `opus` são tratados como degraus (pequeno, médio, grande). Eles
continuam sendo o que fica gravado nos arquivos da execução; cada provider diz qual modelo dele
ocupa cada degrau.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from . import paths
from .models import Effort, ModelName

Isolation = Literal["sem-shell-sem-rede", "sandbox-do-agente", "sem-garantia"]

ISOLATION_TEXT: dict[str, str] = {
    "sem-shell-sem-rede": "sem shell e sem rede; lê só as pastas da revisão e grava só na pasta da execução",
    "sandbox-do-agente": "depende do sandbox do próprio agente; confira as flags do comando",
    "sem-garantia": "sem isolamento garantido: o agente pode rodar comandos e acessar a rede",
}

CLAUDE_NAME = "claude"


class Provider(BaseModel):
    model_config = {"extra": "forbid"}

    name: str
    description: str = ""
    # Modelo do argv. Marcadores: {prompt} {model} {run_dir} {effort}. Um item igual a "{read_dirs}" é
    # trocado por `read_dir_args` repetido para cada pasta legível; "{effort_args}" por `effort_args`.
    command: list[str] = []
    models: dict[ModelName, str]
    read_dir_args: list[str] = []
    effort_args: list[str] = []
    prompt_via: Literal["arg", "stdin"] = "arg"
    env: dict[str, str] = {}
    isolation: Isolation = "sem-garantia"
    # True quando o comando não consegue impedir o agente de rodar shell. Exige --allow-shell.
    allows_shell: bool = True
    # True só para o que foi executado de verdade pelos mantenedores.
    tested: bool = False
    # Como o agente lê e grava arquivos; entra no prompt de cada etapa.
    file_tools_note: str = Field(
        default="Leia e grave arquivos com as ferramentas de arquivo do seu agente. Não rode comandos de shell."
    )

    @property
    def builtin(self) -> bool:
        return self.name == CLAUDE_NAME and not self.command

    def binary(self) -> str:
        return CLAUDE_NAME if self.builtin else self.command[0]

    def installed(self) -> bool:
        return shutil.which(self.binary()) is not None

    def model_for(self, tier: ModelName) -> str:
        if tier not in self.models:
            raise ValueError(f"provider '{self.name}' não define o modelo do degrau '{tier}'")
        return self.models[tier]


CLAUDE = Provider(
    name=CLAUDE_NAME,
    description="Claude Code (`claude -p`), o caminho padrão e o único com modo container",
    models={"haiku": "haiku", "sonnet": "sonnet", "opus": "opus"},
    isolation="sem-shell-sem-rede",
    allows_shell=False,
    tested=True,
    file_tools_note="Leia com Read, Grep e Glob e grave com Write.",
)


def presets_file() -> Path:
    return paths.root() / "providers" / "presets.yaml"


def user_file() -> Path:
    return paths.data_root() / "providers.yaml"


def _read(file: Path) -> dict[str, dict]:
    if not file.exists():
        return {}
    doc = yaml.safe_load(file.read_text()) or {}
    entries = doc.get("providers") or {}
    if not isinstance(entries, dict):
        raise ValueError(f"{file}: 'providers' precisa ser um mapa de nome para definição")
    return entries


def load_providers() -> dict[str, Provider]:
    found: dict[str, Provider] = {CLAUDE_NAME: CLAUDE}
    for file in (presets_file(), user_file()):
        for name, raw in _read(file).items():
            base = found[name].model_dump() if name in found else {}
            try:
                found[name] = Provider.model_validate({**base, **(raw or {}), "name": name})
            except ValueError as error:
                raise ValueError(f"{file}: provider '{name}' inválido: {error}") from error
    for provider in found.values():
        if not provider.builtin and not provider.command:
            raise ValueError(f"provider '{provider.name}' precisa de `command`")
    return found


def get_provider(name: str) -> Provider:
    providers = load_providers()
    if name not in providers:
        known = ", ".join(sorted(providers))
        raise ValueError(f"provider '{name}' não existe. Disponíveis: {known}. Defina o seu em {user_file()}.")
    return providers[name]


def build_argv(
    provider: Provider,
    *,
    prompt: str,
    tier: ModelName,
    effort: Effort | None,
    run_dir: Path,
    read_dirs: list[Path],
) -> tuple[list[str], str | None]:
    """Expande o modelo de comando. Devolve o argv e o texto para o stdin (quando o prompt vai por lá)."""
    values = {
        "prompt": prompt if provider.prompt_via == "arg" else "",
        "model": provider.model_for(tier),
        "run_dir": str(run_dir),
        "effort": effort or "",
    }

    def fill(token: str, extra: dict[str, str] | None = None) -> str:
        out = token
        for key, value in {**values, **(extra or {})}.items():
            out = out.replace("{" + key + "}", value)
        return out

    argv: list[str] = []
    for token in provider.command:
        if token == "{read_dirs}":
            for directory in read_dirs:
                argv += [fill(part, {"dir": str(directory)}) for part in provider.read_dir_args]
        elif token == "{effort_args}":
            if effort:
                argv += [fill(part) for part in provider.effort_args]
        else:
            argv.append(fill(token))
    return argv, (prompt if provider.prompt_via == "stdin" else None)


def render_list() -> str:
    lines = []
    for provider in load_providers().values():
        status = "instalado" if provider.installed() else "não encontrado no PATH"
        tested = "testado" if provider.tested else "não testado (montado pela documentação)"
        models = ", ".join(f"{tier}={model}" for tier, model in provider.models.items())
        lines.append(f"{provider.name}: {provider.description}".rstrip(": "))
        lines.append(f"  comando    {provider.binary()} ({status}); {tested}")
        lines.append(f"  isolamento {ISOLATION_TEXT[provider.isolation]}")
        lines.append(f"  modelos    {models}")
        if provider.allows_shell:
            lines.append("  atenção    não consegue desligar o shell: exige --allow-shell")
        elif not provider.tested:
            lines.append("  atenção    não testado: exige --allow-shell até você marcar `tested: true` no seu arquivo")
    lines.append(f"\nSeus providers e ajustes: {user_file()}")
    return "\n".join(lines)
