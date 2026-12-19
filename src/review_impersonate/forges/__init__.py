"""Plataformas de código: GitLab, GitHub e Gitea/Forgejo atrás de um contrato só."""

from .base import ForgeError, access
from .ops import Source, collect, fetch
from .refs import FORGES, Config, HostEntry, MrRef, default_forge, forge_type, host_entry, resolve

__all__ = [
    "FORGES", "Config", "ForgeError", "HostEntry", "MrRef", "Source", "access", "collect", "default_forge", "fetch",
    "forge_type", "host_entry", "resolve",
]  # fmt: skip
