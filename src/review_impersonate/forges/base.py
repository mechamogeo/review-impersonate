"""Contrato comum das plataformas de código (forges) e o acesso à API de cada uma.

O resto do projeto lê `mr.json`, `discussions.json` e `changes.json` num formato só, que é o
da API do GitLab. Cada plataforma é uma estratégia (`Forge`) que entrega esse formato; quem
roteia, escaneia ou revisa não sabe de onde a MR veio.

O acesso é um `Transport`: a CLI oficial quando há uma autenticada, senão HTTP com o token de um
arquivo 600, senão HTTP anônimo (repositório público). Só leitura.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import zlib
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict

TOKENS_DIR = Path.home() / ".config" / "review-impersonate" / "tokens"
APPROVED = "approved this merge request"
CHANGES_REQUESTED = "requested changes"
TIMEOUT_S = 60
HTTP_STATUS = re.compile(r"\b(40[134]|429)\b")  # o código que a CLI escreve na mensagem de erro
MAX_PAGES = 100  # teto de páginas por listagem: 10 mil itens no GitHub e no GitLab


class ForgeError(ValueError):
    """Falha ao falar com a plataforma, já com a causa em palavras de quem usa."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status  # código HTTP, quando deu para saber

    @property
    def missing(self) -> bool:
        """A MR não existe mais ou está fora do alcance da credencial; o resto é falha de verdade."""
        return self.status in (403, 404)


# ------------------------------------------------------------------ contrato


class Contract(BaseModel):
    # O GitLab manda muito mais do que o contrato pede; o que vier a mais é preservado.
    model_config = ConfigDict(extra="allow")


class Author(Contract):
    username: str


class Position(Contract):
    new_path: str | None = None
    new_line: int | None = None
    old_line: int | None = None
    head_sha: str | None = None


class Note(Contract):
    id: int
    author: Author
    body: str = ""
    created_at: str
    system: bool = False
    type: str | None = None  # "DiffNote" em comentário de linha
    resolvable: bool = False
    resolved: bool = False
    position: Position | None = None


class Thread(Contract):
    id: str
    notes: list[Note]


class Change(Contract):
    old_path: str
    new_path: str
    diff: str = ""
    new_file: bool = False
    deleted_file: bool = False
    renamed_file: bool = False


class DiffRefs(Contract):
    base_sha: str
    head_sha: str


class Pipeline(Contract):
    id: int | None = None
    status: str | None = None


class References(Contract):
    full: str


class MergeRequest(Contract):
    iid: int
    title: str
    description: str | None = None
    state: str
    author: Author
    source_branch: str
    target_branch: str
    web_url: str
    created_at: str
    labels: list[str] = []
    has_conflicts: bool | None = None
    references: References
    diff_refs: DiffRefs
    head_pipeline: Pipeline | None = None


class Activity(BaseModel):
    """MRs em que a pessoa comentou. `approvals` fica vazio quando a contagem sai das próprias threads."""

    mrs: list[tuple[str, int]]
    approvals: int | None = None
    found: str = "com atividade da pessoa"  # o que a lista representa, para a mensagem da coleta


# ---------------------------------------------------------------- utilitários


def utc(stamp: str | None) -> str:
    """Data ISO em UTC com `Z`, para ordenar e comparar texto entre plataformas."""
    if not stamp:
        return ""
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def note_id(host: str, kind: int, raw: int) -> int:
    """Id único entre plataformas, hosts e tipos de comentário (o banco usa esse número como chave).

    No gitlab.com fica o id original. Fora dele, o host e o tipo entram na frente do número.
    """
    salt = 0 if host == "gitlab.com" else 1 + zlib.crc32(host.encode()) % 9000
    return salt * 10**15 + kind * 10**13 + raw


DIFF_HEADER = re.compile(r"^diff --git a/(.+) b/(.+)$")


def split_diff(text: str) -> list[dict]:
    """Diff unificado de vários arquivos -> uma entrada por arquivo, com o `diff` começando no primeiro `@@`."""
    changes: list[dict] = []
    current: dict | None = None
    body: list[str] = []

    def close() -> None:
        if current is not None:
            current["diff"] = "".join(f"{line}\n" for line in body)
            changes.append(current)

    for line in text.splitlines():
        header = DIFF_HEADER.match(line)
        if header:
            close()
            current, body = {"old_path": header[1], "new_path": header[2]}, []
        elif current is None:
            continue
        elif body or line.startswith("@@"):
            body.append(line)
        elif line.startswith("new file mode"):
            current["new_file"] = True
        elif line.startswith("deleted file mode"):
            current["deleted_file"] = True
        elif line.startswith("rename from "):
            current["old_path"], current["renamed_file"] = line[len("rename from ") :], True
    close()
    return changes


# ----------------------------------------------------------------- transporte


class Transport(ABC):
    size_param = "per_page"
    page_size = 100
    authenticated = False

    @abstractmethod
    def text(self, path: str, **params: Any) -> str: ...

    def json(self, path: str, **params: Any) -> Any:
        return json.loads(self.text(path, **params) or "null")

    def pages(self, path: str, **params: Any) -> Iterator[Any]:
        """Todos os itens de uma listagem.

        Para na página vazia, porque o servidor pode devolver menos do que foi pedido, e na página repetida,
        porque há endpoint que ignora a paginação e devolveria a mesma lista para sempre.
        """
        previous = None
        for page in range(1, MAX_PAGES + 1):
            items = self.json(path, **{**params, self.size_param: self.page_size, "page": page})
            if not items or items == previous:
                return
            yield from items
            previous = items

    def graphql(self, query: str, **variables: Any) -> dict | None:
        return None


def _endpoint(path: str, params: dict[str, Any]) -> str:
    return path + ("?" + urllib.parse.urlencode(params) if params else "")


class Cli(Transport):
    """`glab api` ou `gh api`: quem autentica é a CLI. Parâmetros vão na URL, então a chamada é sempre GET."""

    authenticated = True

    def __init__(self, argv: list[str]) -> None:
        self.argv = argv

    def _run(self, *args: str) -> str:
        try:
            proc = subprocess.run([*self.argv, *args], capture_output=True, text=True, timeout=TIMEOUT_S * 2)
        except subprocess.TimeoutExpired as error:
            raise ForgeError(f"`{self.argv[0]} api` não respondeu em {TIMEOUT_S * 2}s") from error
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip()[-300:]
            status = HTTP_STATUS.search(detail)
            raise ForgeError(f"`{self.argv[0]} api {args[0]}` falhou: {detail}", int(status[1]) if status else None)
        return proc.stdout

    def text(self, path: str, **params: Any) -> str:
        return self._run(_endpoint(path, params))

    def graphql(self, query: str, **variables: Any) -> dict | None:
        # -f manda texto e -F converte: um repositório chamado "2048" viraria número
        fields = [a for k, v in variables.items() for a in ("-f" if isinstance(v, str) else "-F", f"{k}={v}")]
        return json.loads(self._run("graphql", "-f", f"query={query}", *fields))


class Http(Transport):
    def __init__(self, base: str, headers: dict[str, str] | None = None) -> None:
        self.base = base.rstrip("/")
        self.headers = {"User-Agent": "review-impersonate", "Accept": "application/json", **(headers or {})}
        self.authenticated = bool(headers)

    def _open(self, url: str, data: bytes | None = None) -> str:
        request = urllib.request.Request(url, data=data, headers=self.headers)
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
                return response.read().decode()
        except urllib.error.HTTPError as error:
            raise ForgeError(f"{error.code} em {url}: {self._reason(error)}", error.code) from error
        except urllib.error.URLError as error:
            raise ForgeError(f"sem resposta de {url}: {error.reason}") from error

    def _reason(self, error: urllib.error.HTTPError) -> str:
        if error.code == 429:
            wait = error.headers.get("Retry-After")
            return "o servidor limitou as chamadas" + (
                f"; tente de novo em {wait}s" if wait else "; tente de novo em alguns minutos"
            )
        if error.code in (401, 403, 404) and not self.authenticated:
            return "sem credencial só repositório público responde (veja `ri forge list`)"
        return {401: "credencial recusada", 403: "sem permissão", 404: "não encontrado"}.get(error.code, error.reason)

    def text(self, path: str, **params: Any) -> str:
        return self._open(f"{self.base}/{_endpoint(path, params)}")

    def graphql(self, query: str, **variables: Any) -> dict | None:
        if not self.authenticated:
            return None
        return json.loads(
            self._open(f"{self.base}/graphql", json.dumps({"query": query, "variables": variables}).encode())
        )


# ------------------------------------------------------------------ estratégia


class Forge(ABC):
    """Uma plataforma de código. As subclasses só traduzem a API dela para o contrato."""

    type: ClassVar[str]
    label: ClassVar[str]
    cli: ClassVar[str | None] = None
    sigil: ClassVar[str] = "#"
    mr_path: ClassVar[re.Pattern[str]]  # caminho da URL de uma MR, com os grupos `project` e `number`
    mr_url: ClassVar[str]  # o inverso: URL a partir de host, project e number
    head_ref: ClassVar[str]  # ref do git que aponta para o head da MR
    known_hosts: ClassVar[tuple[str, ...]] = ()
    default_host: ClassVar[str | None] = None  # host usado quando só o tipo foi dito
    hints: ClassVar[tuple[str, ...]] = ()  # pedaços de hostname que denunciam uma instalação própria
    page: ClassVar[tuple[str, int]] = ("per_page", 100)

    def __init__(self, host: str, api: Transport) -> None:
        self.host = host
        self.api = api
        self.api.size_param, self.api.page_size = self.page

    @classmethod
    @abstractmethod
    def api_base(cls, host: str) -> str: ...

    @classmethod
    @abstractmethod
    def auth_header(cls, token: str) -> dict[str, str]: ...

    @classmethod
    def cli_ready(cls, host: str) -> bool:
        return bool(cls.cli and shutil.which(cls.cli))

    @abstractmethod
    def merge_request(self, project: str, number: int) -> dict: ...

    @abstractmethod
    def threads(self, project: str, number: int) -> list[dict]: ...

    @abstractmethod
    def changes(self, project: str, number: int) -> list[dict]: ...

    @abstractmethod
    def activity(self, user: str, scope: list[str]) -> Activity: ...

    def uid(self, kind: int, raw: int) -> int:
        return note_id(self.host, kind, raw)


# Cadeia de credenciais: cada elo devolve um transporte ou passa a vez.
Link = Callable[[type[Forge], str, str], Transport | None]


def _from_cli(forge: type[Forge], host: str, api: str) -> Transport | None:
    return Cli([forge.cli or "", "api", "--hostname", host]) if forge.cli_ready(host) else None


def _from_token_file(forge: type[Forge], host: str, api: str) -> Transport | None:
    file = TOKENS_DIR / host
    if not file.is_file():
        return None
    if file.stat().st_mode & 0o077:
        raise ForgeError(f"{file} está legível por outros usuários. Rode: chmod 600 {file}")
    return Http(api, forge.auth_header(file.read_text().strip()))


def _anonymous(forge: type[Forge], host: str, api: str) -> Transport | None:
    return Http(api)


CREDENTIALS: tuple[Link, ...] = (_from_cli, _from_token_file, _anonymous)


def connect(forge: type[Forge], host: str, api: str | None = None) -> Forge:
    base = api or forge.api_base(host)
    transport = next(found for link in CREDENTIALS if (found := link(forge, host, base)))
    return forge(host, transport)


def access(forge: type[Forge], host: str) -> str:
    """De onde sai a credencial deste host, para `ri forge list`."""
    if forge.cli_ready(host):
        return f"{forge.cli} (CLI)"
    file = TOKENS_DIR / host
    return f"token em {file}" if file.is_file() else "anônimo (só repositório público)"
