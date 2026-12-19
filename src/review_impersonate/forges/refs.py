"""De uma referência (`https://…/merge_requests/18`, `18`, `!18`, `#18`) para plataforma, host, projeto e número.

A URL completa já diz de que plataforma é, pelo caminho. Só o número depende do repositório git onde o
comando foi chamado: o remoto dá o host e o projeto, e o host é mapeado para um tipo.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, ConfigDict

from .. import paths
from .base import Forge, ForgeError, connect
from .gitea import Gitea
from .github import GitHub
from .gitlab import GitLab

FORGES: dict[str, type[Forge]] = {forge.type: forge for forge in (GitLab, GitHub, Gitea)}
NUMBER = re.compile(r"^[!#]?(\d+)$")
SCP_REMOTE = re.compile(r"^(?:[^@/]+@)?(?P<host>[^:/]+):(?P<path>[^/].*)$")  # git@host:grupo/projeto.git
SKIP_DIRS = {"node_modules", "runs", ".venv", "vendor"}


class HostEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: str
    api: str | None = None


class Config(BaseModel):
    """`<dados>/forges.yaml`: plataforma padrão e hosts próprios que não dá para adivinhar."""

    model_config = ConfigDict(extra="forbid")
    default: str | None = None
    hosts: dict[str, HostEntry] = {}

    @staticmethod
    def file() -> Path:
        return paths.data_root() / "forges.yaml"

    @classmethod
    def load(cls) -> Config:
        file = cls.file()
        return cls.model_validate(yaml.safe_load(file.read_text()) or {}) if file.exists() else cls()

    def save(self) -> None:
        self.file().parent.mkdir(parents=True, exist_ok=True)
        self.file().write_text(yaml.safe_dump(self.model_dump(exclude_none=True), allow_unicode=True, sort_keys=False))


class MrRef(BaseModel):
    type: str
    host: str
    project: str
    number: int
    api: str | None = None

    @property
    def forge(self) -> type[Forge]:
        return FORGES[self.type]

    @property
    def url(self) -> str:
        return self.forge.mr_url.format(host=self.host, project=self.project, number=self.number)

    @property
    def slug(self) -> str:
        # o GitLab mantém o nome de pasta de sempre; as outras levam o tipo, porque o mesmo
        # projeto pode existir em duas plataformas com a mesma numeração
        suffix = "" if self.type == "gitlab" else f"-{self.type}"
        return f"{self.project.rsplit('/', 1)[-1]}-{self.number}{suffix}"

    def connect(self) -> Forge:
        return connect(self.forge, self.host, self.api)


def forge_type(name: str) -> type[Forge]:
    if name not in FORGES:
        raise ValueError(f"plataforma '{name}' desconhecida. Conhecidas: {', '.join(FORGES)}")
    return FORGES[name]


# Cadeia do host para o tipo: o que você mapeou, os hosts públicos e, por último, o nome do host.
def _mapped(host: str, config: Config) -> HostEntry | None:
    return config.hosts.get(host)


def _public(host: str, config: Config) -> HostEntry | None:
    return next((HostEntry(type=f.type) for f in FORGES.values() if host in f.known_hosts), None)


def _by_name(host: str, config: Config) -> HostEntry | None:
    return next((HostEntry(type=f.type) for f in FORGES.values() if any(h in host for h in f.hints)), None)


HOST_CHAIN = (_mapped, _public, _by_name)


def host_entry(host: str, config: Config | None = None) -> HostEntry | None:
    config = config or Config.load()
    return next((found for link in HOST_CHAIN if (found := link(host, config))), None)


@lru_cache
def real_host(host: str) -> str:
    """Um remoto ssh pode usar um apelido do ~/.ssh/config; `ssh -G` devolve o host de verdade."""
    if not shutil.which("ssh"):
        return host
    try:
        out = subprocess.run(["ssh", "-G", host], capture_output=True, text=True, timeout=5).stdout
    except (subprocess.TimeoutExpired, OSError):
        return host
    return next((line.split()[1] for line in out.splitlines() if line.startswith("hostname ")), host)


def parse_remote(url: str) -> tuple[str, str] | None:
    """URL de um remoto git -> (host, caminho do projeto). O host ssh ainda pode ser um apelido."""
    url = url.strip()
    if "://" in url:
        parsed = urlparse(url)
        host, path = parsed.hostname or "", parsed.path
    elif match := SCP_REMOTE.match(url):
        host, path = match["host"], match["path"]
    else:
        return None
    path = path.strip("/").removesuffix(".git")
    return (host, path) if host and path else None


def remotes(repo: Path) -> dict[str, tuple[str, str]]:
    """Remotos de um repositório: nome -> (host real, projeto)."""
    proc = subprocess.run(["git", "-C", str(repo), "remote", "-v"], capture_output=True, text=True)
    found: dict[str, tuple[str, str]] = {}
    for line in proc.stdout.splitlines() if proc.returncode == 0 else []:
        name, url, *_ = line.split()
        parsed = parse_remote(url)
        if parsed and name not in found:
            ssh = "://" not in url or url.startswith("ssh://")
            found[name] = (real_host(parsed[0]) if ssh else parsed[0], parsed[1])
    return found


def parse_url(url: str) -> MrRef | None:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    host, path = parsed.hostname, parsed.path.strip("/")
    known = host_entry(host)
    order = sorted(FORGES.values(), key=lambda forge: forge.type != (known.type if known else ""))
    for forge in order:  # o tipo mapeado para o host tem a vez; sem mapa, vale o formato da URL
        if match := forge.mr_path.match(path):
            return MrRef(
                type=forge.type, host=host, project=match["project"], number=int(match["number"]),
                api=known.api if known else None,
            )  # fmt: skip
    return None


def resolve(ref: str, cwd: Path | None = None) -> MrRef:
    ref = ref.strip()
    if found := parse_url(ref):
        return found
    number = NUMBER.match(ref)
    if not number:
        raise ValueError(
            f"'{ref}' não é uma MR que eu reconheça. Passe a URL (…/-/merge_requests/18, …/pull/18 ou …/pulls/18) "
            "ou só o número, de dentro do repositório."
        )
    cwd = cwd or Path.cwd()
    found_remotes = remotes(cwd)
    if not found_remotes:
        raise ValueError(f"'{ref}' é só um número e {cwd} não é um repositório git com remoto. Passe a URL da MR.")
    targets = sorted(set(found_remotes.values()))
    if len(targets) > 1:
        listed = "; ".join(f"{name} -> {host}/{project}" for name, (host, project) in found_remotes.items())
        raise ValueError(f"este repositório tem remotos para projetos diferentes ({listed}). Passe a URL da MR.")
    host, project = targets[0]
    entry = host_entry(host)
    if not entry:
        raise ValueError(
            f"não sei que plataforma roda em '{host}'. Mapeie uma vez: ri forge add {host} <{'|'.join(FORGES)}>"
        )
    return MrRef(type=forge_type(entry.type).type, host=host, project=project, number=int(number[1]), api=entry.api)


def find_clone(ref: MrRef, cwd: Path, roots: list[Path]) -> tuple[Path, str] | None:
    """Clone local do projeto da MR e o remoto que aponta para ele: primeiro a pasta atual, depois as raízes."""

    def match(repo: Path) -> tuple[Path, str] | None:
        return next(((repo, name) for name, target in remotes(repo).items() if target == (ref.host, ref.project)), None)

    top = subprocess.run(["git", "-C", str(cwd), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if top.returncode == 0 and (found := match(Path(top.stdout.strip()))):
        return found
    for root in roots:
        for folder, dirs, _ in os.walk(root):
            depth = len(Path(folder).relative_to(root).parts)
            if ".git" in dirs:
                # o caminho do projeto no fim da URL descarta quase tudo sem chamar o git
                config = Path(folder, ".git", "config")
                if (
                    config.is_file()
                    and ref.project in config.read_text(errors="ignore")
                    and (found := match(Path(folder)))
                ):
                    return found
                dirs.clear()
            elif depth >= 4:
                dirs.clear()
            else:
                dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
    return None


def default_forge(config: Config | None = None) -> type[Forge]:
    """Plataforma usada quando nada no comando ou na pasta diz qual é.

    Vem de `forges.yaml`. Na primeira vez, se só uma das CLIs estiver instalada, ela vira o padrão.
    """
    config = config or Config.load()
    if config.default:
        return forge_type(config.default)
    ready = [forge for forge in FORGES.values() if forge.cli and shutil.which(forge.cli)]
    if len(ready) != 1:
        raise ForgeError(
            f"não sei qual plataforma usar por padrão. Defina uma vez: ri forge default <{'|'.join(FORGES)}>"
        )
    config.default = ready[0].type
    config.save()
    print(f"plataforma padrão definida como {ready[0].type} (só `{ready[0].cli}` está instalado). "
          "Para trocar: ri forge default <tipo>", file=sys.stderr)  # fmt: skip
    return ready[0]
