"""GitLab: o formato do contrato é o da própria API, então aqui quase nada é traduzido."""

import re
from urllib.parse import quote

from .base import Activity, Forge


class GitLab(Forge):
    type = "gitlab"
    label = "GitLab"
    cli = "glab"
    sigil = "!"
    mr_path = re.compile(r"^(?P<project>.+?)(?:/-)?/merge_requests/(?P<number>\d+)")
    mr_url = "https://{host}/{project}/-/merge_requests/{number}"
    head_ref = "refs/merge-requests/{number}/head"
    known_hosts = ("gitlab.com",)
    default_host = "gitlab.com"
    hints = ("gitlab",)

    @classmethod
    def api_base(cls, host: str) -> str:
        return f"https://{host}/api/v4"

    @classmethod
    def auth_header(cls, token: str) -> dict[str, str]:
        return {"PRIVATE-TOKEN": token}

    @staticmethod
    def _mr(project: str, number: int) -> str:
        # `project` é o caminho (grupo/projeto) ou o id numérico, que é o que os eventos trazem
        return f"projects/{quote(project, safe='')}/merge_requests/{number}"

    def merge_request(self, project: str, number: int) -> dict:
        return self.api.json(self._mr(project, number))

    def threads(self, project: str, number: int) -> list[dict]:
        return list(self.api.pages(f"{self._mr(project, number)}/discussions"))

    def changes(self, project: str, number: int) -> list[dict]:
        return self.api.json(f"{self._mr(project, number)}/changes", access_raw_diffs="true")["changes"]

    def activity(self, user: str, scope: list[str]) -> Activity:
        """A API de eventos guarda cerca de três anos e só mostra o que o token enxerga."""
        found = self.api.json("users", username=user)
        if not found:
            raise ValueError(f"usuário '{user}' não encontrado em {self.host}")
        events = list(self.api.pages(f"users/{found[0]['id']}/events"))
        on_mrs = (e for e in events if (e.get("note") or {}).get("noteable_type") == "MergeRequest")
        mrs = sorted({(str(e["project_id"]), int(e["note"]["noteable_iid"])) for e in on_mrs})
        return Activity(mrs=mrs, approvals=sum(1 for e in events if e.get("action_name") == "approved"))
