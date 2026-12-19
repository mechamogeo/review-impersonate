"""As duas operações que usam uma plataforma: baixar uma MR para a pasta da execução e coletar o corpus de alguém."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pydantic import BaseModel

from .. import paths
from .base import APPROVED, Change, Forge, ForgeError, MergeRequest, Thread, connect
from .refs import default_forge, find_clone, forge_type, host_entry, remotes, resolve

WORKERS = 6


def _dump(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False))


def read_mr(forge: Forge, project: str, number: int) -> tuple[dict, list[dict]]:
    """MR e threads já conferidas contra o contrato; é aqui que uma tradução errada aparece."""
    mr = MergeRequest.model_validate(forge.merge_request(project, number))
    threads = [Thread.model_validate(thread) for thread in forge.threads(project, number)]
    return mr.model_dump(mode="json"), [thread.model_dump(mode="json") for thread in threads]


def fetch(ref: str, cwd: Path, version: str = "") -> dict:
    """Grava mr.json, discussions.json e changes.json em `<dados>/runs/<slug>`; devolve o que o script usa depois."""
    target = resolve(ref, cwd)
    if version and target.type != "gitlab":
        raise ValueError(
            "version: só existe no GitLab, que guarda cada versão da MR. "
            f"Em {target.forge.label} a revisão é do estado atual."
        )
    forge = target.connect()
    run = paths.runs_dir() / (target.slug + (f"-v{version}" if version else ""))
    run.mkdir(parents=True, exist_ok=True)
    mr, threads = read_mr(forge, target.project, target.number)
    changes = [
        Change.model_validate(change).model_dump(mode="json") for change in forge.changes(target.project, target.number)
    ]
    _dump(run / "mr.json", mr)
    _dump(run / "discussions.json", threads)
    _dump(run / "changes.json", {"changes": changes})
    roots = [
        Path(p) for p in os.environ.get("RI_REPO_ROOTS", str(Path.home() / ".workspace" / "gitlab")).split(":") if p
    ]
    clone = find_clone(target, cwd, [root for root in roots if root.is_dir()])
    return {
        **target.model_dump(), "url": target.url, "run": str(run),
        "head_ref": target.forge.head_ref.format(number=target.number),
        "clone": str(clone[0]) if clone else "", "remote": clone[1] if clone else "",
    }  # fmt: skip


# ------------------------------------------------------------------- corpus


class Source(BaseModel):
    """De onde veio o corpus de uma pessoa. Fica em `corpus/<nome>/source.json`."""

    forge: str
    host: str
    user: str
    scope: list[str] = []
    approvals: int | None = None


def corpus_rows(user: str, mr: dict, threads: list[dict]) -> Iterator[dict]:
    """Uma linha por comentário da pessoa, com a posição dela na conversa e o que responderam depois."""
    for thread in threads:
        notes = thread["notes"]
        for index, note in enumerate(notes):
            if note["author"]["username"] != user or note["system"]:
                continue
            position = note.get("position") or {}
            yield {
                "mr": mr["references"]["full"],
                "mr_url": mr["web_url"],
                "mr_title": mr["title"],
                "mr_state": mr["state"],
                "mr_author": mr["author"]["username"],
                "own_mr": mr["author"]["username"] == user,
                "note_id": note["id"],
                "created_at": note["created_at"],
                "type": note.get("type") or "Note",
                "idx_in_thread": index,
                "thread_len": len(notes),
                "thread_starter": notes[0]["author"]["username"],
                "resolvable": note.get("resolvable"),
                "resolved": bool(note.get("resolved")),
                "file": position.get("new_path"),
                "line": position.get("new_line") or position.get("old_line"),
                "head_sha": position.get("head_sha"),
                "body": note["body"],
                "replies": [
                    {"by": reply["author"]["username"], "body": reply["body"]}
                    for reply in notes[index + 1 :]
                    if not reply["system"]
                ],
            }


def _where(forge: str | None, host: str | None, cwd: Path) -> tuple[type[Forge], str, str | None]:
    """Plataforma e host da coleta: o que foi pedido, senão o remoto da pasta atual, senão o padrão."""
    if host:
        entry = host_entry(host)
        kind = forge or (entry.type if entry else None)
        if not kind:
            raise ValueError(
                f"não sei que plataforma roda em '{host}'. Passe --forge ou rode: ri forge add {host} <tipo>"
            )
        return forge_type(kind), host, entry.api if entry else None
    if not forge:
        for remote_host, _ in remotes(cwd).values():
            if entry := host_entry(remote_host):
                return forge_type(entry.type), remote_host, entry.api
    chosen = forge_type(forge) if forge else default_forge()
    if not chosen.default_host:
        raise ValueError(f"{chosen.label} não tem um host único. Passe --host <host> (codeberg.org, o do seu time...).")
    return chosen, chosen.default_host, None


def collect(
    user: str, *, forge: str | None = None, host: str | None = None, scope: list[str] | None = None,
    name: str | None = None, refresh: bool = False, cwd: Path | None = None,
) -> Path:  # fmt: skip
    """Baixa os comentários que `user` fez em MRs e grava `corpus/<nome>/comments.jsonl`."""
    kind, real_host, api = _where(forge, host, cwd or Path.cwd())
    out = paths.corpus_dir(name or user)
    source = Source(forge=kind.type, host=real_host, user=user, scope=scope or [])
    source_file = out / "source.json"
    if source_file.exists():
        previous = Source.model_validate_json(source_file.read_text())
        if (previous.forge, previous.host, previous.user) != (source.forge, source.host, source.user):
            raise ValueError(
                f"{out} guarda o corpus de {previous.user} em {previous.host}. Para coletar {user} em {real_host} "
                "sem misturar, dê outro nome à pasta com --name."
            )
    for sub in ("mrs", "disc"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    platform = connect(kind, real_host, api)

    activity_file = out / "activity.json"
    if refresh or not activity_file.exists():
        activity = platform.activity(user, source.scope)
        _dump(activity_file, activity.model_dump())
    activity = json.loads(activity_file.read_text())
    print(f"{kind.label} em {real_host}: {len(activity['mrs'])} MR(s) {activity['found']}", file=sys.stderr)

    def one(item: tuple[str, int]) -> tuple[dict, list[dict]] | None:
        project, number = item
        key = f"{project.replace('/', '__')}-{number}"
        mr_file, disc_file = out / "mrs" / f"{key}.json", out / "disc" / f"{key}.json"
        if refresh or not (mr_file.exists() and disc_file.exists()):
            try:
                mr, threads = read_mr(platform, project, number)
            except ForgeError as error:
                if not error.missing:  # limite de chamadas, rede: para aqui, e a próxima rodada retoma do cache
                    raise
                print(f"aviso: {project} {number} ficou de fora (apagada ou sem acesso)", file=sys.stderr)
                return None
            _dump(mr_file, mr)
            _dump(disc_file, threads)
        return json.loads(mr_file.read_text()), json.loads(disc_file.read_text())

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        fetched = [pair for pair in pool.map(one, [tuple(item) for item in activity["mrs"]]) if pair]

    rows = [row for mr, threads in fetched for row in corpus_rows(user, mr, threads)]
    (out / "comments.jsonl").write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
    approvals = activity["approvals"]
    if approvals is None:  # sem contagem pronta, valem as aprovações registradas nas próprias MRs
        approvals = sum(
            1 for _, threads in fetched for thread in threads for note in thread["notes"]
            if note["system"] and note["author"]["username"] == user and note["body"] == APPROVED
        )  # fmt: skip
    source.approvals = approvals
    source_file.write_text(source.model_dump_json(indent=2))
    print(f"comentários normalizados: {len(rows)} -> {out / 'comments.jsonl'}", file=sys.stderr)
    return out
