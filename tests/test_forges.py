"""Plataformas de código: resolução da referência, tradução para o contrato comum e coleta, sem rede."""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from review_impersonate import forges, stats
from review_impersonate.forges import base, ops, refs
from review_impersonate.forges.base import APPROVED, CHANGES_REQUESTED, MergeRequest, Thread, Transport, split_diff
from review_impersonate.forges.gitea import Gitea
from review_impersonate.forges.github import GitHub, pipeline_status


class Fake(Transport):
    """Responde de um dicionário caminho -> resposta, sem paginação de verdade."""

    def __init__(self, replies: dict[str, Any], paged: bool = True) -> None:
        self.replies, self.paged, self.calls = replies, paged, []

    def text(self, path: str, **params: Any) -> str:
        self.calls.append((path, params))
        reply = self.replies[path]
        if isinstance(reply, str):
            return reply
        if self.paged and isinstance(reply, list) and params.get("page", 1) > 1:
            return "[]"
        return json.dumps(reply)


@pytest.fixture
def data_dir(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv("RI_DATA", str(tmp_path / "dados"))
    monkeypatch.setattr(base, "TOKENS_DIR", tmp_path / "tokens")
    return tmp_path / "dados"


@pytest.fixture
def repo(tmp_path) -> Path:
    folder = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    return folder


def add_remote(repo: Path, name: str, url: str) -> None:
    subprocess.run(["git", "-C", str(repo), "remote", "add", name, url], check=True)


def user(login: str) -> dict:
    return {"login": login}


PULL = {
    "number": 7, "title": "Corrige o cálculo", "body": "Fecha o caso do desconto.", "state": "open", "draft": False,
    "user": user("autora"), "html_url": "https://exemplo.test/time/app/pull/7", "created_at": "2030-01-02T10:00:00Z",
    "updated_at": "2030-01-03T10:00:00Z", "mergeable": False, "labels": [{"name": "bug"}],
    "head": {"ref": "fix/desconto", "sha": "h" * 40},
    "base": {"ref": "main", "sha": "b" * 40, "repo": {"id": 99, "full_name": "time/app"}},
}  # fmt: skip


def review_comment(ident: int, login: str, at: str, **extra: Any) -> dict:
    return {
        "id": ident, "user": user(login), "body": f"comentário {ident}", "created_at": at, "path": "src/preco.py",
        "commit_id": "c" * 40, **extra,
    }  # fmt: skip


def review(ident: int, login: str, state: str, at: str | None, body: str = "") -> dict:
    return {"id": ident, "user": user(login), "body": body, "state": state, "submitted_at": at}


# ---------------------------------------------------------------- resolução


@pytest.mark.parametrize(
    ("url", "kind", "project", "number"),
    [
        ("https://gitlab.com/grupo/sub/app/-/merge_requests/42", "gitlab", "grupo/sub/app", 42),
        ("https://gitlab.com/grupo/app/-/merge_requests/42/diffs?x=1", "gitlab", "grupo/app", 42),
        ("https://git.interno.test/grupo/app/merge_requests/3", "gitlab", "grupo/app", 3),
        ("https://github.com/time/app/pull/18", "github", "time/app", 18),
        ("https://github.com/time/app/pull/18/files", "github", "time/app", 18),
        ("https://codeberg.org/time/app/pulls/5", "gitea", "time/app", 5),
        ("https://git.interno.test/time/app/pulls/5", "gitea", "time/app", 5),
    ],
)
def test_url_completa_diz_a_plataforma(data_dir, url, kind, project, number):
    ref = forges.resolve(url)
    assert (ref.type, ref.project, ref.number) == (kind, project, number)
    assert forges.resolve(ref.url) == ref, "a URL canônica volta para a mesma referência"


@pytest.mark.parametrize(
    ("remote", "expected"),
    [
        ("git@github.com:time/app.git", ("github.com", "time/app")),
        ("https://gitlab.com/grupo/sub/app.git", ("gitlab.com", "grupo/sub/app")),
        ("ssh://git@codeberg.org:2222/time/app.git", ("codeberg.org", "time/app")),
        ("https://usuario@github.com/time/app", ("github.com", "time/app")),
        ("../outro-repo", None),
    ],
)
def test_remoto_do_git(remote, expected):
    assert refs.parse_remote(remote) == expected


@pytest.mark.parametrize("ref", ["18", "!18", "#18"])
def test_numero_sozinho_usa_o_remoto_da_pasta(data_dir, repo, ref):
    add_remote(repo, "origin", "https://github.com/time/app.git")
    found = forges.resolve(ref, repo)
    assert (found.type, found.host, found.project, found.number) == ("github", "github.com", "time/app", 18)
    assert found.slug == "app-18-github", "fora do GitLab a pasta leva o tipo, para não colidir com o mesmo projeto"


def test_numero_sozinho_explica_quando_nao_da(data_dir, repo, tmp_path):
    with pytest.raises(ValueError, match="não é um repositório git com remoto"):
        forges.resolve("18", tmp_path)
    add_remote(repo, "origin", "https://git.interno.test/time/app.git")
    with pytest.raises(ValueError, match=r"ri forge add git\.interno\.test"):
        forges.resolve("18", repo)
    add_remote(repo, "upstream", "https://github.com/outro/app.git")
    with pytest.raises(ValueError, match="remotos para projetos diferentes"):
        forges.resolve("18", repo)
    with pytest.raises(ValueError, match="não é uma MR"):
        forges.resolve("minha-branch", repo)


def test_host_proprio_mapeado_e_plataforma_padrao(data_dir, repo, monkeypatch):
    config = forges.Config.load()
    config.hosts["git.interno.test"] = forges.HostEntry(type="gitea", api="https://git.interno.test/gitea/api/v1")
    config.save()
    add_remote(repo, "origin", "git@git.interno.test:time/app.git")
    monkeypatch.setattr(refs, "real_host", lambda host: host)
    ref = forges.resolve("#4", repo)
    assert (ref.type, ref.api) == ("gitea", "https://git.interno.test/gitea/api/v1")
    assert forges.host_entry("meu-gitlab.interno.test").type == "gitlab", "o nome do host denuncia o tipo"

    monkeypatch.setattr(refs.shutil, "which", lambda name: "/bin/x" if name == "gh" else None)
    assert forges.default_forge().type == "github", "só uma CLI instalada: ela vira o padrão"
    assert forges.Config.load().default == "github", "e fica gravado"
    monkeypatch.setattr(refs.shutil, "which", lambda name: "/bin/x")
    assert forges.default_forge().type == "github"
    assert forges.default_forge(forges.Config(default="gitlab")).type == "gitlab"
    with pytest.raises(ValueError, match="ri forge default"):
        forges.default_forge(forges.Config())


def test_clone_local_confere_host_e_projeto(data_dir, repo, tmp_path):
    add_remote(repo, "origin", "https://gitlab.com/time/app.git")
    add_remote(repo, "espelho", "https://github.com/time/app.git")
    assert refs.find_clone(forges.resolve("https://github.com/time/app/pull/1"), repo, []) == (repo, "espelho")
    assert refs.find_clone(forges.resolve("https://gitlab.com/time/app/-/merge_requests/1"), tmp_path, [tmp_path]) == (
        repo,
        "origin",
    )
    assert refs.find_clone(forges.resolve("https://codeberg.org/time/app/pulls/1"), repo, [tmp_path]) is None


# ------------------------------------------------------------------ tradução


def test_github_vira_o_contrato(data_dir):
    forge = GitHub("github.com", Fake({}))
    mr = MergeRequest.model_validate(forge.to_mr(PULL, "failed"))
    assert (mr.iid, mr.state, mr.author.username, mr.source_branch, mr.target_branch) == (
        7, "opened", "autora", "fix/desconto", "main",
    )  # fmt: skip
    assert mr.references.full == "time/app#7" and mr.has_conflicts is True and mr.labels == ["bug"]
    assert (mr.diff_refs.base_sha, mr.diff_refs.head_sha) == ("b" * 40, "h" * 40)
    assert mr.head_pipeline.status == "failed"
    assert forge.to_mr({**PULL, "state": "closed", "merged_at": "2030-01-04T00:00:00Z"}, None)["state"] == "merged"
    assert forge.to_mr({**PULL, "mergeable": None}, None)["has_conflicts"] is None

    threads = forge.to_threads(
        [
            review_comment(11, "autora", "2030-01-02T12:00:00Z", in_reply_to_id=10, line=4, side="RIGHT"),
            review_comment(10, "revisor", "2030-01-02T11:00:00Z", line=4, side="RIGHT"),
            review_comment(12, "revisor", "2030-01-02T11:30:00Z", line=None, original_line=9, side="LEFT"),
        ],
        [{"id": 20, "user": None, "body": "comentário geral", "created_at": "2030-01-02T09:00:00Z"}],
        [
            review(30, "revisor", "APPROVED", "2030-01-02T13:00:00Z"),
            review(31, "revisor", "COMMENTED", "2030-01-02T12:30:00Z", "Resumo."),
            review(32, "outra", "CHANGES_REQUESTED", "2030-01-02T14:00:00Z", "x"),
            review(33, "outra", "PENDING", None, "rascunho"),
        ],
        frozenset({10}),
    )  # fmt: skip
    threads = [Thread.model_validate(thread) for thread in threads]
    assert [t.notes[0].created_at for t in threads] == sorted(t.notes[0].created_at for t in threads)
    conversation = next(t for t in threads if len(t.notes) == 2)
    assert [n.author.username for n in conversation.notes] == ["revisor", "autora"], (
        "a resposta entra na thread de origem"
    )
    assert all(n.type == "DiffNote" and n.resolved for n in conversation.notes)
    left = next(t.notes[0] for t in threads if t.notes[0].position and t.notes[0].position.old_line)
    assert (left.position.old_line, left.position.new_line, left.resolved) == (9, None, False)
    assert next(t.notes[0] for t in threads if t.notes[0].body == "comentário geral").author.username == "ghost"
    system = {n.body: n.author.username for t in threads for n in t.notes if n.system}
    assert system == {APPROVED: "revisor", CHANGES_REQUESTED: "outra"}
    ids = [n.id for t in threads for n in t.notes]
    assert len(ids) == len(set(ids)) == 8, "revisão em rascunho fica de fora e nenhum id se repete"


def test_gitea_vira_o_contrato(data_dir):
    forge = Gitea("codeberg.org", Fake({}))
    raw = {**PULL, "created_at": "2030-01-02T11:00:00+01:00", "merged": True, "state": "closed", "merge_base": "m" * 40}
    mr = MergeRequest.model_validate(forge.to_mr(raw, None))
    assert (mr.state, mr.created_at, mr.diff_refs.base_sha, mr.head_pipeline) == (
        "merged", "2030-01-02T10:00:00Z", "m" * 40, None,
    )  # fmt: skip
    threads = forge.to_threads(
        [
            review_comment(
                2, "autora", "2030-01-02T12:00:00+01:00", position=8, original_position=0, resolver=user("x")
            ),
            review_comment(1, "revisor", "2030-01-02T11:00:00+01:00", position=8, original_position=0, resolver=None),
            review_comment(3, "revisor", "2030-01-02T11:10:00+01:00", position=0, original_position=3, resolver=None),
        ],
        [],
        [review(9, "outra", "REQUEST_CHANGES", "2030-01-02T13:00:00+01:00")],
    )  # fmt: skip
    threads = [Thread.model_validate(thread) for thread in threads]
    same_line = next(t for t in threads if len(t.notes) == 2)
    assert [n.author.username for n in same_line.notes] == ["revisor", "autora"], "mesma linha, mesma conversa"
    assert all(n.resolved and n.position.new_line == 8 for n in same_line.notes)
    old_side = next(t.notes[0] for t in threads if t.notes[0].position and t.notes[0].position.old_line)
    assert (old_side.position.old_line, old_side.position.new_line) == (3, None)
    assert [n.body for t in threads for n in t.notes if n.system] == [CHANGES_REQUESTED]
    assert all(n.created_at.endswith("Z") for t in threads for n in t.notes)


def test_ids_nao_colidem_entre_plataformas_hosts_e_tipos():
    assert base.note_id("gitlab.com", 0, 123) == 123, "no gitlab.com o id não muda"
    ids = {
        base.note_id(host, kind, 123)
        for host in ("github.com", "codeberg.org", "git.a.test", "git.b.test")
        for kind in (1, 2, 3, 4)
    }
    assert len(ids) == 16 and 123 not in ids and max(ids) < 2**63


def test_status_dos_checks():
    assert pipeline_status(["success", "skipped"], None) == "success"
    assert pipeline_status(["success", "failure"], None) == "failed"
    assert pipeline_status(["success", None], None) == "running"
    assert pipeline_status([], {"total_count": 0, "state": "pending"}) is None
    assert pipeline_status([], {"total_count": 2, "state": "pending"}) == "running"
    assert pipeline_status([], {"total_count": 2, "state": "error"}) == "failed"


DIFF = """diff --git a/app.py b/app.py
index 111..222 100644
--- a/app.py
+++ b/app.py
@@ -1,2 +1,2 @@
-velho
+novo
 igual
diff --git a/novo.txt b/novo.txt
new file mode 100644
--- /dev/null
+++ b/novo.txt
@@ -0,0 +1 @@
+linha
diff --git a/de.txt b/para.txt
similarity index 100%
rename from de.txt
rename to para.txt
diff --git a/fora.txt b/fora.txt
deleted file mode 100644
--- a/fora.txt
+++ /dev/null
@@ -1 +0,0 @@
-adeus
"""


def test_diff_unico_vira_uma_entrada_por_arquivo():
    changes = split_diff(DIFF)
    assert [(c["old_path"], c["new_path"]) for c in changes] == [
        ("app.py", "app.py"), ("novo.txt", "novo.txt"), ("de.txt", "para.txt"), ("fora.txt", "fora.txt"),
    ]  # fmt: skip
    assert changes[0]["diff"] == "@@ -1,2 +1,2 @@\n-velho\n+novo\n igual\n"
    assert changes[1].get("new_file") and changes[2].get("renamed_file") and changes[3].get("deleted_file")
    assert changes[2]["diff"] == ""


def test_paginacao_para_em_pagina_vazia_repetida_ou_no_teto(monkeypatch):
    assert list(Fake({"itens": [1, 2, 3]}).pages("itens")) == [1, 2, 3]
    stuck = Fake({"itens": [1, 2]}, paged=False)  # endpoint que ignora `page`
    assert list(stuck.pages("itens")) == [1, 2] and len(stuck.calls) == 2

    class Endless(Transport):
        def text(self, path: str, **params: Any) -> str:
            return json.dumps([params["page"]])

    monkeypatch.setattr(base, "MAX_PAGES", 5)
    assert list(Endless().pages("itens")) == [1, 2, 3, 4, 5]


def test_credencial_cli_token_ou_anonimo(data_dir, monkeypatch, tmp_path):
    monkeypatch.setattr(base.shutil, "which", lambda name: None)
    anonymous = base.connect(Gitea, "codeberg.org")
    assert isinstance(anonymous.api, base.Http) and not anonymous.api.authenticated
    assert anonymous.api.base == "https://codeberg.org/api/v1" and anonymous.api.size_param == "limit"

    base.TOKENS_DIR.mkdir(parents=True)
    token = base.TOKENS_DIR / "codeberg.org"
    token.write_text("segredo\n")
    token.chmod(0o644)
    with pytest.raises(ValueError, match="chmod 600"):
        base.connect(Gitea, "codeberg.org")
    token.chmod(0o600)
    assert base.connect(Gitea, "codeberg.org").api.headers["Authorization"] == "token segredo"

    monkeypatch.setattr(base.shutil, "which", lambda name: f"/bin/{name}")
    with_cli = base.connect(refs.GitLab, "gitlab.interno.test")
    assert isinstance(with_cli.api, base.Cli) and with_cli.api.argv == [
        "glab",
        "api",
        "--hostname",
        "gitlab.interno.test",
    ]


# -------------------------------------------------------------- fetch e coleta


def github_replies() -> dict[str, Any]:
    return {
        "repos/time/app/pulls/7": PULL,
        f"repos/time/app/commits/{'h' * 40}/check-runs": {"check_runs": [{"conclusion": "success"}]},
        "repos/time/app/pulls/7/comments": [
            review_comment(10, "revisor", "2030-01-02T11:00:00Z", line=4, side="RIGHT"),
            review_comment(11, "autora", "2030-01-02T12:00:00Z", in_reply_to_id=10, line=4, side="RIGHT"),
        ],
        "repos/time/app/issues/7/comments": [],
        "repos/time/app/pulls/7/reviews": [review(30, "revisor", "APPROVED", "2030-01-02T13:00:00Z")],
        "repos/time/app/pulls/7/files": [
            {"filename": "src/preco.py", "status": "modified", "patch": "@@ -1 +1 @@\n-a\n+b"},
            {"filename": "logo.png", "status": "added"},
        ],
        "search/issues": {
            "total_count": 1,
            "items": [{"number": 7, "repository_url": "https://api.github.com/repos/time/app"}],
        },
    }


@pytest.fixture
def fake_github(monkeypatch) -> Fake:
    transport = Fake(github_replies())
    monkeypatch.setattr(ops, "connect", lambda forge, host, api=None: forge(host, transport))
    monkeypatch.setattr(refs, "connect", lambda forge, host, api=None: forge(host, transport))
    return transport


def test_fetch_grava_os_tres_arquivos_no_formato_comum(data_dir, fake_github, tmp_path):
    info = forges.fetch("https://github.com/time/app/pull/7", tmp_path)
    run = Path(info["run"])
    assert run == data_dir / "runs" / "app-7-github" and info["head_ref"] == "refs/pull/7/head" and info["clone"] == ""
    mr = json.loads((run / "mr.json").read_text())
    assert mr["head_pipeline"]["status"] == "success" and mr["description"] == "Fecha o caso do desconto."
    changes = json.loads((run / "changes.json").read_text())["changes"]
    assert [c["new_path"] for c in changes] == ["src/preco.py", "logo.png"] and changes[1]["new_file"]
    assert changes[1]["diff"] == "", "binário vem sem patch"
    threads = json.loads((run / "discussions.json").read_text())
    assert [len(t["notes"]) for t in threads] == [2, 1]
    with pytest.raises(ValueError, match="só existe no GitLab"):
        forges.fetch("https://github.com/time/app/pull/7", tmp_path, version="1")


def test_coleta_monta_o_corpus_e_conta_aprovacoes(data_dir, fake_github, tmp_path):
    out = forges.collect("revisor", forge="github", cwd=tmp_path)
    rows = [json.loads(line) for line in (out / "comments.jsonl").read_text().splitlines()]
    assert len(rows) == 1, "a aprovação é nota de sistema e não entra como comentário"
    row = rows[0]
    assert (row["mr"], row["own_mr"], row["type"], row["file"], row["line"]) == (
        "time/app#7", False, "DiffNote", "src/preco.py", 4,
    )  # fmt: skip
    assert (row["idx_in_thread"], row["thread_len"], row["thread_starter"]) == (0, 2, "revisor")
    assert row["replies"] == [{"by": "autora", "body": "comentário 11"}]
    source = forges.Source.model_validate_json((out / "source.json").read_text())
    assert (source.forge, source.host, source.approvals) == ("github", "github.com", 1)
    assert stats.compute("revisor").aprovacoes_no_periodo == 1

    calls = len(fake_github.calls)
    forges.collect("revisor", forge="github", cwd=tmp_path)
    assert len(fake_github.calls) == calls, "sem --refresh, a segunda coleta sai toda do cache"
    with pytest.raises(ValueError, match="--name"):
        forges.collect("revisor", forge="gitlab", cwd=tmp_path)


def test_coleta_no_gitea_exige_o_escopo(data_dir, monkeypatch, tmp_path):
    monkeypatch.setattr(ops, "connect", lambda forge, host, api=None: forge(host, Fake({})))
    with pytest.raises(ValueError, match="--scope"):
        forges.collect("alguem", forge="gitea", host="codeberg.org", cwd=tmp_path)
    with pytest.raises(ValueError, match="--host"):
        forges.collect("alguem", forge="gitea", cwd=tmp_path)


def test_coleta_pula_mr_sumida_e_para_em_falha_de_verdade(data_dir, monkeypatch, tmp_path):
    replies = github_replies()
    replies["search/issues"] = {
        "total_count": 2,
        "items": [{"number": n, "repository_url": "https://api.github.com/repos/time/app"} for n in (7, 8)],
    }

    class Failing(Fake):
        status = 404

        def text(self, path: str, **params: Any) -> str:
            if path == "repos/time/app/pulls/8":
                raise base.ForgeError("falhou", self.status)
            return super().text(path, **params)

    transport = Failing(replies)
    monkeypatch.setattr(ops, "connect", lambda forge, host, api=None: forge(host, transport))
    out = forges.collect("revisor", forge="github", cwd=tmp_path)
    assert len((out / "comments.jsonl").read_text().splitlines()) == 1, "a MR apagada fica de fora e a coleta segue"

    Failing.status = 429
    with pytest.raises(base.ForgeError):
        forges.collect("revisor", forge="github", cwd=tmp_path, refresh=True)
    assert (out / "mrs" / "time__app-7.json").exists(), "o que já foi baixado fica para a próxima rodada"


def test_cli_le_o_codigo_do_erro_e_manda_texto_como_texto(monkeypatch):
    seen: list[list[str]] = []

    def fake_run(argv, **kwargs):
        seen.append(argv)
        failed = "pulls/8" in argv[-1]
        return subprocess.CompletedProcess(argv, int(failed), "{}", "gh: Not Found (HTTP 404)" if failed else "")

    monkeypatch.setattr(base.subprocess, "run", fake_run)
    cli = base.Cli(["gh", "api", "--hostname", "github.com"])
    with pytest.raises(base.ForgeError) as error:
        cli.json("repos/time/app/pulls/8")
    assert error.value.status == 404 and error.value.missing
    cli.graphql("query", owner="time", name="2048", number=7)
    assert seen[-1][-6:] == ["-f", "owner=time", "-f", "name=2048", "-F", "number=7"]
