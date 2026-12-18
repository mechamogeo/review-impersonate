"""Caminhos do projeto.

Duas raízes, de propósito separadas:

- `root()`: o código (catálogo, agentes, skills, perfil neutro). Vem do checkout ou da pasta do plugin, que é
  trocada a cada atualização. Nada do usuário mora aqui.
- `data_root()`: o que é de quem usa (personas de pessoas reais, corpus, execuções, banco, alvos de DAST).
  `RI_DATA`, ou `~/.local/share/review-impersonate` por padrão.
"""

import os
from pathlib import Path


def root() -> Path:
    env = os.environ.get("RI_HOME") or os.environ.get("CLAUDE_PLUGIN_ROOT")
    if env:
        return Path(env).resolve()
    return Path(__file__).resolve().parents[2]


def data_root() -> Path:
    env = os.environ.get("RI_DATA")
    if env:
        return Path(env).expanduser().resolve()
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "review-impersonate"


def catalog_dir() -> Path:
    return root() / "rules" / "catalog"


def extra_catalog_dir() -> Path:
    """Regras que chegaram com uma persona importada e o catálogo do código não tem."""
    return data_root() / "catalog"


def builtin_personas_dir() -> Path:
    return root() / "personas"


def personas_dir() -> Path:
    return data_root() / "personas"


def persona_dir(name: str) -> Path:
    """Pasta da persona: a do usuário, se existir; senão a que vem com o código (padrao, _template)."""
    builtin = builtin_personas_dir() / name
    if not (personas_dir() / name).exists() and builtin.exists():
        return builtin
    return personas_dir() / name


def corpus_dir(name: str) -> Path:
    return data_root() / "corpus" / name


def runs_dir() -> Path:
    return data_root() / "runs"


def dist_dir() -> Path:
    return data_root() / "dist"


def targets_file() -> Path:
    return data_root() / "targets.yaml"


def db_path() -> Path:
    return data_root() / "data" / "ri.duckdb"
