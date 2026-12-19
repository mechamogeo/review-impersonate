"""Gitea e Forgejo (Codeberg): a mesma API v1. Os arquivos vêm sem diff, então ele sai do `.diff` da PR."""

import re
from typing import ClassVar

from .base import CHANGES_REQUESTED, Activity, ForgeError, split_diff
from .pulls import PullForge

STATUS = {"success": "success", "pending": "running", "failure": "failed", "error": "failed", "warning": "success"}


class Gitea(PullForge):
    type = "gitea"
    label = "Gitea/Forgejo"
    mr_path = re.compile(r"^(?P<project>[^/]+/[^/]+)/pulls/(?P<number>\d+)")
    mr_url = "https://{host}/{project}/pulls/{number}"
    head_ref = "refs/pull/{number}/head"
    known_hosts = ("codeberg.org", "gitea.com")
    hints = ("gitea", "forgejo", "codeberg")
    page = ("limit", 50)
    verdicts: ClassVar[dict[str, str]] = {**PullForge.verdicts, "REQUEST_CHANGES": CHANGES_REQUESTED}

    @classmethod
    def api_base(cls, host: str) -> str:
        return f"https://{host}/api/v1"

    @classmethod
    def auth_header(cls, token: str) -> dict[str, str]:
        return {"Authorization": f"token {token}"}

    def line_threads(self, review_comments: list[dict], resolved: frozenset[int]) -> list[dict]:
        # A API não liga a resposta ao comentário de origem: a conversa é o que está no mesmo arquivo e linha.
        by_line: dict[tuple, list[dict]] = {}
        for raw in review_comments:
            by_line.setdefault((raw["path"], raw.get("position") or 0, raw.get("original_position") or 0), []).append(
                raw
            )
        threads = []
        for (_, new_line, old_line), raws in by_line.items():
            done = any(raw.get("resolver") for raw in raws)  # aqui a própria resposta diz quem resolveu
            old = None if new_line else old_line or None
            notes = [self.line_note(raw, new_line or None, old, done) for raw in raws]
            threads.append({"id": f"review-{raws[0]['id']}", "notes": notes})
        return threads

    def _status(self, project: str, sha: str) -> str | None:
        try:
            combined = self.api.json(f"repos/{project}/commits/{sha}/status")
        except ForgeError:
            return None
        return STATUS.get(combined.get("state", "")) if combined and combined.get("total_count") else None

    def merge_request(self, project: str, number: int) -> dict:
        raw = self.api.json(f"repos/{project}/pulls/{number}")
        return self.to_mr(raw, self._status(project, raw["head"]["sha"]))

    def threads(self, project: str, number: int) -> list[dict]:
        base = f"repos/{project}"
        reviews = list(self.api.pages(f"{base}/pulls/{number}/reviews"))
        comments = [
            comment
            for review in reviews
            if review.get("comments_count")
            for comment in self.api.json(f"{base}/pulls/{number}/reviews/{review['id']}/comments")  # sem paginação
        ]
        return self.to_threads(comments, list(self.api.pages(f"{base}/issues/{number}/comments")), reviews)

    def changes(self, project: str, number: int) -> list[dict]:
        return split_diff(self.api.text(f"repos/{project}/pulls/{number}.diff"))

    def activity(self, user: str, scope: list[str]) -> Activity:
        """O servidor não lista a atividade de revisão de uma pessoa, então a coleta percorre os repositórios dados.

        Entram as PRs com algum comentário; quem filtra os da pessoa é a montagem do corpus.
        """
        if not scope:
            raise ValueError(
                f"em {self.host} a coleta precisa dos repositórios onde procurar: --scope <dono>/<repo> (pode repetir)"
            )
        mrs = {
            (repo, pull["number"])
            for repo in scope
            for pull in self.api.pages(f"repos/{repo}/pulls", state="all")
            if pull.get("comments") or pull.get("review_comments")
        }
        return Activity(mrs=sorted(mrs), found="com comentário nos repositórios pedidos (a pessoa é filtrada depois)")
