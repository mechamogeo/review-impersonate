"""Liga execuções de MRs enviadas juntas (back e front, aplicação e pipeline): cada uma recebe as outras como contexto.

Continua sendo uma revisão por MR. O que muda é o que cada execução enxerga do outro lado:

- `related/<pasta>/mr.json` e `related/<pasta>/diff.patch`: o resumo e o diff da outra MR, copiados;
- `context.json → related[].worktree`: o código da outra MR no head dela. O clone vizinho do mesmo
  projeto sai de `sibling_repos`, para a revisão não ler duas cópias em estados diferentes.

Uma execução nunca lê a saída da outra (achados, `review.md`), então a ordem em que rodam não muda o resultado.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from pydantic import BaseModel


class Related(BaseModel):
    """Uma MR enviada junto com a desta execução. Fica em `context.json → related`."""

    ref: str  # como a outra MR é citada num comentário: grupo/projeto!18, dono/repo#18
    url: str
    title: str | None = None
    author: str | None = None
    dir: str  # pasta, dentro desta execução, com mr.json e diff.patch da outra
    worktree: str = ""  # código da outra no head dela; vazio quando não há clone local
    files: list[str] = []


def _load(path: Path) -> dict:
    return json.loads(path.read_text())


def _reference(run: Path) -> str:
    mr = _load(run / "mr.json")
    context = _load(run / "context.json")
    return (mr.get("references") or {}).get("full") or f"{context['project']}!{context['iid']}"


def _siblings(clone: str, hidden: set[str]) -> list[str]:
    """Pastas ao lado do clone, como o ri-fetch-mr lista, sem os projetos que já entram pelo checkout da MR."""
    if not clone:
        return []
    folders = (str(d) for d in Path(clone).parent.iterdir() if d.is_dir() and d != Path(clone))
    return sorted(folder for folder in folders if folder not in hidden)


def link(runs: list[Path]) -> list[Path]:
    """Grava em cada execução o contexto das outras. Refaz tudo a cada chamada, sem herdar um par antigo."""
    runs = [run.resolve() for run in runs]
    if len(runs) < 2:
        raise ValueError("ligar execuções precisa de pelo menos duas pastas: ri link <run> <run>…")
    if len(set(runs)) != len(runs):
        raise ValueError("a mesma execução apareceu duas vezes")
    contexts = {run: _load(run / "context.json") for run in runs}
    identities = [(c.get("host"), c["project"], c["iid"]) for c in contexts.values()]
    if len(set(identities)) != len(identities):
        raise ValueError("a mesma MR apareceu duas vezes (em versões diferentes, talvez); passe MRs distintas")

    for run in runs:
        folder = run / "related"
        if folder.exists():
            shutil.rmtree(folder)
        entries: list[Related] = []
        for other in (r for r in runs if r != run):
            theirs, mr = contexts[other], _load(other / "mr.json")
            target = folder / other.name
            target.mkdir(parents=True)
            shutil.copyfile(other / "diff.patch", target / "diff.patch")
            files = [change["new_path"] for change in _load(other / "changes.json")["changes"]]
            summary = {key: mr.get(key) for key in ("title", "description", "source_branch", "target_branch", "state")}
            (target / "mr.json").write_text(json.dumps({**summary, "files": files}, ensure_ascii=False, indent=2))
            entries.append(
                Related(
                    ref=_reference(other), url=theirs["url"], title=mr.get("title"), author=theirs.get("author"),
                    dir=str(target), worktree=theirs.get("worktree") or "", files=files,
                )
            )  # fmt: skip
            if not theirs.get("worktree"):
                print(f"aviso: sem checkout de {entries[-1].ref}; {run.name} recebe só o diff dela", file=sys.stderr)
        context = contexts[run]
        covered = {contexts[other]["clone"] for other in runs if other != run and contexts[other].get("worktree")}
        context["related"] = [entry.model_dump() for entry in entries]
        context["sibling_repos"] = _siblings(context.get("clone") or "", covered)
        (run / "context.json").write_text(json.dumps(context, ensure_ascii=False, indent=2))
    return runs


def related(run: Path) -> list[Related]:
    """As MRs ligadas a esta execução, ou nada se ela foi revisada sozinha."""
    file = run / "context.json"
    return [Related.model_validate(item) for item in _load(file).get("related") or []] if file.exists() else []


def foreign_anchors(run: Path, comment_files: list[str | None]) -> list[str]:
    """Arquivos citados em comentários que não são desta MR e são de uma das ligadas: o ponto é da outra revisão."""
    mine = {change["new_path"] for change in _load(run / "changes.json")["changes"]}
    theirs = {file for entry in related(run) for file in entry.files}
    return sorted({file for file in comment_files if file and file not in mine and file in theirs})
