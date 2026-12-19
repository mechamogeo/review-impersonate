"""GitHub: a resposta aponta para o comentário de origem, e thread resolvida só existe no GraphQL."""

import re
import subprocess
import sys

from .base import Activity, ForgeError
from .pulls import PullForge

SEARCH_CAP = 1000  # a busca não passa disso por consulta
FAILED = {"failure", "timed_out", "cancelled", "action_required", "startup_failure"}
THREADS_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) { pullRequest(number: $number) {
    reviewThreads(first: 100, after: $after) { pageInfo { hasNextPage endCursor }
      nodes { isResolved comments(first: 1) { nodes { databaseId } } } } } } }"""


def pipeline_status(conclusions: list[str | None], combined: dict | None) -> str | None:
    """Check runs e status do commit no vocabulário do GitLab: success, failed, running ou nada."""
    if any(c in FAILED for c in conclusions):
        return "failed"
    if any(c is None for c in conclusions):
        return "running"
    if conclusions:
        return "success"
    if not combined or not combined.get("total_count"):
        return None
    return {"success": "success", "pending": "running"}.get(combined.get("state", ""), "failed")


class GitHub(PullForge):
    type = "github"
    label = "GitHub"
    cli = "gh"
    mr_path = re.compile(r"^(?P<project>[^/]+/[^/]+)/pull/(?P<number>\d+)")
    mr_url = "https://{host}/{project}/pull/{number}"
    head_ref = "refs/pull/{number}/head"
    known_hosts = ("github.com",)
    default_host = "github.com"
    hints = ("github",)

    @classmethod
    def api_base(cls, host: str) -> str:
        return "https://api.github.com" if host == "github.com" else f"https://{host}/api/v3"

    @classmethod
    def auth_header(cls, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    @classmethod
    def cli_ready(cls, host: str) -> bool:
        # `gh` instalado e sem login não lê nem repositório público; nesse caso vale o acesso anônimo
        if not super().cli_ready(host):
            return False
        return subprocess.run(["gh", "auth", "token", "--hostname", host], capture_output=True).returncode == 0

    def line_threads(self, review_comments: list[dict], resolved: frozenset[int]) -> list[dict]:
        threads: dict[int, list[dict]] = {}
        root_of: dict[int, int] = {}
        for raw in review_comments:
            root = root_of[raw["id"]] = root_of.get(raw.get("in_reply_to_id") or 0, raw["id"])
            line = raw.get("line") or raw.get("original_line")  # comentário desatualizado perde a linha atual
            left = raw.get("side") == "LEFT"
            note = self.line_note(raw, None if left else line, line if left else None, root in resolved)
            threads.setdefault(root, []).append(note)
        return [{"id": f"review-{root}", "notes": notes} for root, notes in threads.items()]

    def _status(self, project: str, sha: str) -> str | None:
        try:
            runs = self.api.json(f"repos/{project}/commits/{sha}/check-runs", per_page=100).get("check_runs", [])
            combined = None if runs else self.api.json(f"repos/{project}/commits/{sha}/status")
        except ForgeError:
            return None
        return pipeline_status([run.get("conclusion") for run in runs], combined)

    def _resolved(self, project: str, number: int) -> frozenset[int]:
        """Sem credencial o GraphQL não responde, e nenhuma thread conta como resolvida."""
        owner, name = project.split("/", 1)
        done: set[int] = set()
        after = None
        while True:
            variables = {"owner": owner, "name": name, "number": number, **({"after": after} if after else {})}
            try:
                reply = self.api.graphql(THREADS_QUERY, **variables)
            except ForgeError:
                reply = None
            if not reply or not reply.get("data"):
                return frozenset(done)
            page = reply["data"]["repository"]["pullRequest"]["reviewThreads"]
            done |= {t["comments"]["nodes"][0]["databaseId"] for t in page["nodes"] if t["isResolved"]}
            if not page["pageInfo"]["hasNextPage"]:
                return frozenset(done)
            after = page["pageInfo"]["endCursor"]

    def merge_request(self, project: str, number: int) -> dict:
        raw = self.api.json(f"repos/{project}/pulls/{number}")
        return self.to_mr(raw, self._status(project, raw["head"]["sha"]))

    def threads(self, project: str, number: int) -> list[dict]:
        base = f"repos/{project}"
        return self.to_threads(
            list(self.api.pages(f"{base}/pulls/{number}/comments")),
            list(self.api.pages(f"{base}/issues/{number}/comments")),
            list(self.api.pages(f"{base}/pulls/{number}/reviews")),
            self._resolved(project, number),
        )

    def changes(self, project: str, number: int) -> list[dict]:
        return [
            {
                "old_path": file.get("previous_filename") or file["filename"],
                "new_path": file["filename"],
                "diff": file.get("patch") or "",  # binário ou arquivo grande demais vem sem patch
                "new_file": file["status"] == "added",
                "deleted_file": file["status"] == "removed",
                "renamed_file": file["status"] == "renamed",
            }
            for file in self.api.pages(f"repos/{project}/pulls/{number}/files")
        ]

    def activity(self, user: str, scope: list[str]) -> Activity:
        """PRs em que a pessoa comentou ou revisou, pela busca. `scope` são filtros como `org:acme` ou `repo:a/b`."""
        found: set[tuple[str, int]] = set()
        for role in ("commenter", "reviewed-by"):
            query = " ".join(["type:pr", f"{role}:{user}", *scope])
            total = 0
            for page in range(1, SEARCH_CAP // 100 + 1):
                reply = self.api.json("search/issues", q=query, per_page=100, page=page)
                items, total = reply.get("items") or [], reply.get("total_count", 0)
                found |= {(item["repository_url"].split("/repos/", 1)[1], item["number"]) for item in items}
                if len(items) < 100:
                    break
            if total > SEARCH_CAP:
                print(
                    f"aviso: {total} PRs para `{query}`; a busca do GitHub entrega os {SEARCH_CAP} primeiros. "
                    "Divida com --scope (org:<nome> ou repo:<dono>/<repo>).",
                    file=sys.stderr,
                )
        return Activity(mrs=sorted(found))
