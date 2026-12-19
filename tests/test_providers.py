"""Providers: expansão do comando, travas de isolamento e a escada inteira com um agente falso."""

import json
import sys
from pathlib import Path

import pytest
import yaml

from review_impersonate import providers, sandbox
from review_impersonate.route import write_candidates

STUB = Path(__file__).parent / "stub_agent.py"

DIFF = """@@ -1,2 +1,6 @@
 import requests
+def consultar(url):
+    try:
+        return requests.get(url, timeout=3)
+    except Exception:
+        return None
"""


@pytest.fixture
def data_dir(tmp_path, monkeypatch) -> Path:
    data = tmp_path / "dados"
    data.mkdir()
    monkeypatch.setenv("RI_DATA", str(data))
    return data


@pytest.fixture
def run_dir(tmp_path, data_dir) -> Path:
    run = tmp_path / "run"
    run.mkdir()
    mr = {"title": "fix: consulta com timeout", "description": "Adiciona nova tentativa.", "author": {"username": "a"}}
    (run / "mr.json").write_text(json.dumps(mr))
    (run / "changes.json").write_text(json.dumps({"changes": [{"new_path": "app.py", "diff": DIFF}]}))
    (run / "discussions.json").write_text("[]")
    (run / "context.json").write_text(json.dumps({"project": "grupo/projeto", "iid": 1, "worktree": None}))
    write_candidates(run, "padrao")
    return run


def write_provider(data_dir: Path, **overrides) -> None:
    definition = {
        "description": "agente falso",
        "command": [sys.executable, str(STUB), "--model", "{model}", "{read_dirs}", "{effort_args}", "{prompt}"],
        "models": {"haiku": "pequeno-1", "sonnet": "medio-1", "opus": "grande-1"},
        "read_dir_args": ["--ler", "{dir}"],
        "effort_args": ["--esforco", "{effort}"],
        "isolation": "sandbox-do-agente",
        "allows_shell": False,
        "tested": True,
        **overrides,
    }
    (data_dir / "providers.yaml").write_text(yaml.safe_dump({"providers": {"falso": definition}}))


def test_claude_e_o_padrao_e_nao_muda_de_forma(data_dir):
    claude = providers.get_provider("claude")
    assert claude.builtin and claude.tested and not claude.allows_shell
    ctx = sandbox.Context(run_dir=Path("/x/run"), worktree=None, siblings=[], home=Path("/x/codigo"))
    argv = sandbox.claude_args(ctx, "sonnet", "low", "PROMPT")
    assert argv[:5] == ["claude", "-p", "PROMPT", "--model", "sonnet"]
    assert "--restricted" in argv and argv[argv.index("--tools") + 1] == "Read,Grep,Glob,Write"
    assert argv[-2:] == ["--effort", "low"]
    assert "Bash" not in argv


def test_expande_o_modelo_de_comando(data_dir):
    write_provider(data_dir)
    provider = providers.get_provider("falso")
    argv, stdin = providers.build_argv(
        provider, prompt="OLÁ", tier="sonnet", effort="low", run_dir=Path("/r"), read_dirs=[Path("/a"), Path("/b")]
    )
    assert stdin is None
    assert argv[2:] == ["--model", "medio-1", "--ler", "/a", "--ler", "/b", "--esforco", "low", "OLÁ"]
    argv, _ = providers.build_argv(provider, prompt="P", tier="haiku", effort=None, run_dir=Path("/r"), read_dirs=[])
    assert argv[2:] == ["--model", "pequeno-1", "P"], "sem effort e sem pastas, os dois blocos somem"


def test_prompt_por_stdin(data_dir):
    write_provider(data_dir, prompt_via="stdin", command=[sys.executable, str(STUB), "{prompt}"])
    argv, stdin = providers.build_argv(
        providers.get_provider("falso"), prompt="TEXTO", tier="haiku", effort=None, run_dir=Path("/r"), read_dirs=[]
    )
    assert stdin == "TEXTO" and argv[-1] == ""


def test_travas_antes_de_rodar(data_dir):
    write_provider(data_dir, allows_shell=True)
    with pytest.raises(ValueError, match="--allow-shell"):
        sandbox.resolve("falso", None, allow_shell=False)
    assert sandbox.resolve("falso", None, allow_shell=True)[1] == "native"
    with pytest.raises(ValueError, match="container só existe"):
        sandbox.resolve("falso", "container", allow_shell=True)
    with pytest.raises(ValueError, match="não existe"):
        sandbox.resolve("inexistente", None, allow_shell=False)
    write_provider(data_dir, tested=False)
    with pytest.raises(ValueError, match="ainda não foi testado"):
        sandbox.resolve("falso", None, allow_shell=False)
    assert sandbox.resolve("falso", None, allow_shell=True)[0].name == "falso"
    write_provider(data_dir, command=["comando-que-nao-existe-ri", "{prompt}"])
    with pytest.raises(ValueError, match="não está no PATH"):
        sandbox.resolve("falso", None, allow_shell=False)


def test_escada_inteira_com_agente_falso(run_dir, data_dir):
    write_provider(data_dir)
    report = sandbox.run(run_dir, "padrao", provider="falso", humanize=True)

    assert report.provider == "falso" and report.mode == "native"
    assert report.verdict == "aprovaria-com-comentarios" and report.comments == 1
    assert all(step.ok for step in report.steps), [(s.label, s.note) for s in report.steps]
    labels = [step.label for step in report.steps]
    assert labels[0] == "triagem" and "conselho" in labels and "fecho" in labels and labels[-1] == "humanizacao"
    assert any(label.startswith("investigacao.") for label in labels)

    calls = [json.loads(line) for line in (run_dir / "stub.calls.jsonl").read_text().splitlines()]
    by_step = {call["step"]: call for call in calls}
    assert by_step["triagem"]["tier"] == "haiku" and "pequeno-1" in by_step["triagem"]["argv"]
    assert by_step["conselho"]["tier"] == "sonnet" and "medio-1" in by_step["conselho"]["argv"]
    assert "--esforco" in by_step["conselho"]["argv"], "o conselho roda com effort"
    assert "--esforco" not in by_step["triagem"]["argv"]
    assert not any(call["tier"] == "opus" for call in calls), "sem blocker, não sobe ao modelo grande"
    prompt = by_step["triagem"]["argv"][-1]
    assert "Não rode comandos de shell" in prompt and "Read, Grep e Glob" not in prompt


def test_etapa_que_falha_aparece_no_relatorio(run_dir, data_dir, monkeypatch):
    write_provider(data_dir)
    monkeypatch.setenv("STUB_FAIL", "conselho")
    report = sandbox.run(run_dir, "padrao", provider="falso")
    failed = [step for step in report.steps if not step.ok]
    assert failed and all(step.label.startswith("conselho") for step in failed)
    assert "falha simulada" in failed[0].note


def test_presets_do_repositorio_sao_validos(data_dir):
    loaded = providers.load_providers()
    assert "claude" in loaded
    for name, provider in loaded.items():
        assert set(provider.models) == {"haiku", "sonnet", "opus"}, name
        if not provider.builtin:
            takes_prompt = provider.prompt_via == "stdin" or any("{prompt}" in token for token in provider.command)
            assert provider.command and takes_prompt, name
            assert not provider.tested, f"{name}: só marque tested depois de rodar de verdade"


def test_pasta_de_execucao_vazia_e_recusada(tmp_path, monkeypatch):
    from review_impersonate import cli

    monkeypatch.chdir(tmp_path)
    for value in ("", "  ", str(tmp_path)):
        with pytest.raises(ValueError, match="não é a pasta de uma execução"):
            cli._run_dir(value)
    assert not list(tmp_path.iterdir()), "nada pode ser gravado na pasta atual"


def test_instalacao_ignora_registros_privados_do_ambiente():
    """Dotfiles de empresa exportam UV_EXTRA_INDEX_URL; o wrapper não pode herdar isso."""
    root = Path(__file__).parent.parent
    for script in ("bin/ri", "install.sh"):
        text = (root / script).read_text()
        assert "-u UV_EXTRA_INDEX_URL" in text and "-u PIP_EXTRA_INDEX_URL" in text, script
        assert "--no-config" in text and "--default-index https://pypi.org/simple" in text, script
        assert "--locked" in text, script


@pytest.fixture
def pessoa(data_dir) -> str:
    """Persona de usuário com os quatro arquivos; só dois deles são entrada da revisão."""
    folder = data_dir / "personas" / "pessoa"
    folder.mkdir(parents=True)
    builtin = sandbox.paths.builtin_personas_dir() / "padrao"
    profile = yaml.safe_load((builtin / "persona.yaml").read_text())
    (folder / "persona.yaml").write_text(yaml.safe_dump({**profile, "persona": "pessoa"}, allow_unicode=True))
    (folder / "voice.md").write_text("# Voz: pessoa\n")
    (folder / "examples.yaml").write_text('RI-BEH-001:\n  - {mr: "projeto!1", ponto: "gabarito"}\n')
    (folder / "analysis.md").write_text("# Análise\n\ngabarito\n")
    return "pessoa"


def personas_folders() -> list[str]:
    return [str(sandbox.paths.personas_dir()), str(sandbox.paths.builtin_personas_dir())]


def test_etapas_recebem_so_dois_arquivos_da_persona(run_dir, data_dir, pessoa):
    write_provider(data_dir)
    write_candidates(run_dir, pessoa)
    report = sandbox.run(run_dir, pessoa, provider="falso", humanize=True)
    assert all(step.ok for step in report.steps), [(s.label, s.note) for s in report.steps]

    copied = run_dir / "brief" / "persona"
    assert sorted(p.name for p in copied.iterdir()) == ["persona.yaml", "voice.md"]
    assert (copied / "voice.md").read_text() == "# Voz: pessoa\n"

    calls = [json.loads(line) for line in (run_dir / "stub.calls.jsonl").read_text().splitlines()]
    for call in calls:
        for folder in personas_folders():
            assert not any(folder in arg for arg in call["argv"]), (call["step"], folder)
    by_step = {call["step"]: call["argv"][-1] for call in calls}
    for step in ("fecho", "humanizacao"):
        assert str(copied / "voice.md") in by_step[step], step


def test_persona_do_codigo_e_troca_de_persona_na_mesma_pasta(run_dir, data_dir, pessoa):
    copied = sandbox.copy_persona(run_dir, pessoa)
    (copied / "sobra.txt").write_text("de uma execução anterior")
    copied = sandbox.copy_persona(run_dir, "padrao")
    assert sorted(p.name for p in copied.iterdir()) == ["persona.yaml", "voice.md"]
    assert "persona: padrao" in (copied / "persona.yaml").read_text()


def test_comando_do_claude_e_do_container_nao_montam_personas(run_dir, data_dir, pessoa, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "token-de-teste")
    ctx = sandbox.load_context(run_dir)
    inner = sandbox.claude_args(ctx, "haiku", None, "prompt")
    outer, _ = sandbox.docker_args(ctx, inner)
    for folder in personas_folders():
        assert not any(folder in arg for arg in inner + outer), folder
