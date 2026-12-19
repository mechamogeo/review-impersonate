"""O que GitHub e Gitea/Forgejo têm em comum: a API de pull request no mesmo molde.

A tradução para o contrato mora aqui. Cada plataforma só diz como agrupa os comentários de linha em
conversas, como lê o status do commit e onde procura a atividade de uma pessoa.
"""

from abc import abstractmethod
from typing import ClassVar

from .base import APPROVED, CHANGES_REQUESTED, Forge, utc

REVIEW_COMMENT, ISSUE_COMMENT, REVIEW, VERDICT = 1, 2, 3, 4


class PullForge(Forge):
    verdicts: ClassVar[dict[str, str]] = {"APPROVED": APPROVED, "CHANGES_REQUESTED": CHANGES_REQUESTED}

    def note(self, kind: int, raw: dict, at: str, **extra: object) -> dict:
        login = (raw.get("user") or {}).get("login") or "ghost"  # conta apagada vem sem usuário
        return {
            "id": self.uid(kind, raw["id"]), "author": {"username": login}, "body": raw.get("body") or "",
            "created_at": utc(at), "system": False, "type": None, **extra,
        }  # fmt: skip

    def line_note(self, raw: dict, new_line: int | None, old_line: int | None, resolved: bool) -> dict:
        position = {
            "new_path": raw["path"],
            "new_line": new_line,
            "old_line": old_line,
            "head_sha": raw.get("commit_id"),
        }
        return self.note(
            REVIEW_COMMENT,
            raw,
            raw["created_at"],
            type="DiffNote",
            resolvable=True,
            resolved=resolved,
            position=position,
        )

    def to_mr(self, raw: dict, status: str | None) -> dict:
        base, number = raw["base"], raw["number"]
        mergeable = raw.get("mergeable")
        merged = raw.get("merged") or raw.get("merged_at")
        return {
            "iid": number,
            "project_id": base["repo"]["id"],
            "title": raw["title"],
            "description": raw.get("body"),
            "state": "merged" if merged else {"open": "opened"}.get(raw["state"], raw["state"]),
            "draft": bool(raw.get("draft")),
            "author": {"username": (raw.get("user") or {}).get("login") or "ghost"},
            "source_branch": raw["head"]["ref"],
            "target_branch": base["ref"],
            "web_url": raw["html_url"],
            "created_at": utc(raw["created_at"]),
            "updated_at": utc(raw.get("updated_at")),
            "labels": [label["name"] for label in raw.get("labels") or []],
            "has_conflicts": None if mergeable is None else not mergeable,
            "references": {"full": f"{base['repo']['full_name']}{self.sigil}{number}"},
            "diff_refs": {"base_sha": raw.get("merge_base") or base["sha"], "head_sha": raw["head"]["sha"]},
            "head_pipeline": {"id": None, "status": status} if status else None,
        }  # fmt: skip

    @abstractmethod
    def line_threads(self, review_comments: list[dict], resolved: frozenset[int]) -> list[dict]:
        """Comentários de linha agrupados em conversas. `resolved` traz o que a plataforma só informa à parte."""

    def to_threads(
        self, review_comments: list[dict], issue_comments: list[dict], reviews: list[dict],
        resolved: frozenset[int] = frozenset(),
    ) -> list[dict]:  # fmt: skip
        out = self.line_threads(sorted(review_comments, key=lambda c: utc(c["created_at"])), resolved)
        out += [
            {"id": f"issue-{raw['id']}", "notes": [self.note(ISSUE_COMMENT, raw, raw["created_at"])]}
            for raw in issue_comments
        ]
        for raw in reviews:
            at = raw.get("submitted_at")
            if not at or raw.get("state") == "PENDING":  # revisão ainda em rascunho
                continue
            if raw.get("body"):
                out.append({"id": f"summary-{raw['id']}", "notes": [self.note(REVIEW, raw, at)]})
            verdict = self.verdicts.get(raw.get("state", ""))
            if verdict:  # aprovação e pedido de mudança entram como nota de sistema, como no GitLab
                notes = [self.note(VERDICT, raw, at, body=verdict, system=True)]
                out.append({"id": f"verdict-{raw['id']}", "notes": notes})
        return sorted(out, key=lambda thread: thread["notes"][0]["created_at"])
