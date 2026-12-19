"""MRs enviadas juntas: o que cada execução passa a enxergar da outra, e o que continua fora do alcance."""

import json
import sys
from pathlib import Path

import pytest
import yaml

from review_impersonate import link, sandbox
from review_impersonate.route import write_candidates

STUB = Path(__file__).parent / "stub_agent.py"
DIFF = "@@ -1 +1,2 @@\n linha\n+outra linha\n"


@pytest.fixture
def data_dir(tmp_path, monkeypatch) -> Path:
    data = tmp_path / "dados"
    data.mkdir()
    monkeypatch.setenv("RI_DATA", str(data))
    return data


def make_run(root: Path, clones: Path, project: str, iid: int, file: str, checkout: bool = True) -> Path:
    """Uma execução como o ri-fetch-mr deixa: arquivos da MR, clone do projeto e checkout do head."""
    name = project.rsplit("/", 1)[-1]
    run = root / f"{name}-{iid}"
    clone = clones / name
    (run / "worktree").mkdir(parents=True) if checkout else run.mkdir(parents=True)
    clone.mkdir(parents=True, exist_ok=True)
    mr = {
        "title": f"MR {iid} de {name}", "description": f"Muda {file}.", "author": {"username": "autora"},
        "source_branch": "feat/x", "target_branch": "main", "state": "opened",
        "references": {"full": f"{project}!{iid}"},
    }  # fmt: skip
    (run / "mr.json").write_text(json.dumps(mr))
    (run / "changes.json").write_text(json.dumps({"changes": [{"old_path": file, "new_path": file, "diff": DIFF}]}))
    (run / "diff.patch").write_text(f"diff --git a/{file} b/{file}\n{DIFF}")
    (run / "discussions.json").write_text("[]")
    context = {
        "forge": "gitlab", "host": "gitlab.com", "project": project, "iid": iid, "author": "autora",
        "url": f"https://gitlab.com/{project}/-/merge_requests/{iid}", "clone": str(clone),
        "worktree": str(run / "worktree") if checkout else "",
        "sibling_repos": sorted(str(d) for d in clones.iterdir() if d != clone),
    }  # fmt: skip
    (run / "context.json").write_text(json.dumps(context))
    return run


@pytest.fixture
def pair(tmp_path, data_dir) -> tuple[Path, Path]:
    clones = tmp_path / "clones"
    (clones / "outro-servico").mkdir(parents=True)
    back = make_run(tmp_path / "runs", clones, "time/back", 18, "docs/contrato.md")
    front = make_run(tmp_path / "runs", clones, "time/front", 7, "src/tela.md")
    for run in (back, front):  # as pastas vizinhas mudaram depois que a primeira execução foi criada
        context = json.loads((run / "context.json").read_text())
        context["sibling_repos"] = sorted(str(d) for d in clones.iterdir() if str(d) != context["clone"])
        (run / "context.json").write_text(json.dumps(context))
    return back, front


def context_of(run: Path) -> dict:
    return json.loads((run / "context.json").read_text())


def test_cada_execucao_recebe_o_resumo_o_diff_e_o_codigo_da_outra(pair, tmp_path):
    back, front = pair
    link.link([back, front])

    seen = link.related(back)
    assert [(r.ref, r.title, r.files) for r in seen] == [("time/front!7", "MR 7 de front", ["src/tela.md"])]
    assert seen[0].worktree == str(front / "worktree") and seen[0].dir == str(back / "related" / "front-7")
    copied = back / "related" / "front-7"
    assert (copied / "diff.patch").read_text() == (front / "diff.patch").read_text()
    assert json.loads((copied / "mr.json").read_text())["description"] == "Muda src/tela.md."
    assert sorted(p.name for p in copied.iterdir()) == ["diff.patch", "mr.json"], (
        "só resumo e diff, nada da saída da outra"
    )

    siblings = context_of(back)["sibling_repos"]
    assert str(tmp_path / "clones" / "front") not in siblings, "o clone da outra sai: o código dela entra pelo checkout"
    assert str(tmp_path / "clones" / "outro-servico") in siblings
    assert [r.ref for r in link.related(front)] == ["time/back!18"]


def test_religar_nao_herda_o_par_antigo(pair, tmp_path):
    back, front = pair
    link.link([back, front])
    third = make_run(tmp_path / "runs", tmp_path / "clones", "time/pipeline", 3, "deploy.yml", checkout=False)
    link.link([back, third])
    assert [r.ref for r in link.related(back)] == ["time/pipeline!3"]
    assert sorted(p.name for p in (back / "related").iterdir()) == ["pipeline-3"]
    assert link.related(back)[0].worktree == "", "sem checkout da outra, vai só o diff"
    assert str(tmp_path / "clones" / "front") in context_of(back)["sibling_repos"], (
        "o clone de antes volta a ser vizinho"
    )
    assert str(tmp_path / "clones" / "pipeline") in context_of(back)["sibling_repos"], "sem checkout, o clone fica"


def test_recusa_par_que_nao_faz_sentido(pair, tmp_path):
    back, front = pair
    with pytest.raises(ValueError, match="pelo menos duas"):
        link.link([back])
    with pytest.raises(ValueError, match="mesma execução"):
        link.link([back, back])
    other_version = make_run(tmp_path / "v1", tmp_path / "clones", "time/back", 18, "docs/contrato.md")
    with pytest.raises(ValueError, match="mesma MR"):
        link.link([back, other_version])
    assert link.related(front) == []


def test_mesmo_repositorio_sao_dois_checkouts_do_mesmo_clone(tmp_path, data_dir):
    clones = tmp_path / "clones"
    first = make_run(tmp_path / "runs", clones, "time/back", 18, "a.md")
    second = make_run(tmp_path / "runs", clones, "time/back", 19, "b.md")
    link.link([first, second])
    assert link.related(first)[0].worktree == str(second / "worktree")
    assert str(clones / "back") not in context_of(first)["sibling_repos"]


def test_mr_enviada_junto_aciona_as_regras_de_contrato_entre_repositorios(pair):
    back, front = pair
    alone = {rule.id for rule in write_candidates(back, "padrao").rules}
    link.link([back, front])
    together = {rule.id: rule for rule in write_candidates(back, "padrao").rules}
    assert {"RI-CTR-001", "RI-OPS-001"} - alone == {"RI-CTR-001", "RI-OPS-001"}, "sozinha, um .md não aciona nenhuma"
    assert together["RI-CTR-001"].reasons == ["related:time/front!7"] and "RI-OPS-001" in together


def test_sandbox_le_o_checkout_da_outra_e_nao_a_execucao_dela(pair, data_dir, monkeypatch):
    back, front = pair
    link.link([back, front])
    (front / "review.md").write_text("saída da outra revisão")
    ctx = sandbox.load_context(back)
    assert front / "worktree" in ctx.readable() and front not in ctx.readable()

    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "token-de-teste")
    inner = sandbox.claude_args(ctx, "haiku", None, "prompt")
    outer, _ = sandbox.docker_args(ctx, inner)
    exposed = [arg for arg in inner + outer if str(front) in arg]
    assert exposed and all(str(front / "worktree") in arg for arg in exposed), exposed

    provider = {
        "description": "agente falso", "isolation": "sandbox-do-agente", "allows_shell": False, "tested": True,
        "command": [sys.executable, str(STUB), "--model", "{model}", "{read_dirs}", "{prompt}"],
        "models": {"haiku": "p", "sonnet": "m", "opus": "g"}, "read_dir_args": ["--ler", "{dir}"],
    }  # fmt: skip
    (data_dir / "providers.yaml").write_text(yaml.safe_dump({"providers": {"falso": provider}}))
    write_candidates(back, "padrao")
    report = sandbox.run(back, "padrao", provider="falso")
    assert all(step.ok for step in report.steps), [(s.label, s.note) for s in report.steps]
    calls = [json.loads(line) for line in (back / "stub.calls.jsonl").read_text().splitlines()]
    assert all("related/<pasta>/diff.patch" in call["argv"][-1] for call in calls), (
        "toda etapa sabe onde está a outra MR"
    )
    assert all(str(front / "worktree") in call["argv"] and str(front) not in call["argv"] for call in calls)
    assert json.loads((back / "brief" / "mr.json").read_text())["related"][0]["ref"] == "time/front!7"


def test_comentario_em_arquivo_que_so_a_outra_mr_altera_e_apontado(pair):
    back, front = pair
    assert link.foreign_anchors(back, ["src/tela.md"]) == [], "sem ligação não há o que conferir"
    link.link([back, front])
    assert link.foreign_anchors(back, ["docs/contrato.md", None, "README.md", "src/tela.md"]) == ["src/tela.md"]
