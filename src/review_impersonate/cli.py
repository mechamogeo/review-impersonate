"""CLI `ri`: as etapas do review-impersonate que não usam modelo."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from pydantic import ValidationError

from . import db, export, forges, link, paths, providers, sandbox, scan, stats
from .catalog import check_persona_against_catalog, list_personas, load_catalog, load_persona
from .models import Advice, FindingsFile, Review
from .route import write_candidates


def _run_dir(value: str) -> Path:
    """Pasta de uma execução. Um argumento vazio viraria a pasta atual e gravaria arquivos onde não deve."""
    run = Path(value).resolve() if value.strip() else None
    if run is None or not (run / "mr.json").is_file():
        raise ValueError(f"'{value}' não é a pasta de uma execução (falta mr.json). Use a que o ri-fetch-mr imprime.")
    return run


def _cmd_route(args: argparse.Namespace) -> int:
    candidates = write_candidates(_run_dir(args.run_dir), args.persona)
    groups = ", ".join(f"{g}={len(ids)}" for g, ids in candidates.groups.items())
    print(
        f"{candidates.rules_selected}/{candidates.rules_total} regras em {len(candidates.groups)} grupo(s): "
        f"{groups}. Teto de comentários: {candidates.max_comments}",
        file=sys.stderr,
    )
    return 0


def _cmd_stats(args: argparse.Namespace) -> int:
    result = stats.compute(args.user)
    print(result.model_dump_json(indent=2) if args.json else stats.render(result))
    return 0


def _cmd_check(_: argparse.Namespace) -> int:
    catalog = load_catalog()
    print(f"catálogo: {len(catalog)} regras válidas")
    status = 0
    for name in list_personas():
        persona = load_persona(name)
        missing = check_persona_against_catalog(persona, catalog)
        active = sum(1 for w in persona.rules.values() if w > 0)
        print(f"persona {name}: {active} regras ativas" + (f"; FORA DO CATÁLOGO: {missing}" if missing else ""))
        status |= bool(missing)
    return status


def _cmd_scan(args: argparse.Namespace) -> int:
    result = scan.merge(_run_dir(args.run_dir))
    print(scan.render(result), file=sys.stderr)
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    """Confere a saída dos agentes de uma execução contra os modelos."""
    run = _run_dir(args.run_dir)
    catalog = load_catalog()
    status = 0
    for file in sorted(run.glob("findings.*.json")):
        try:
            doc = FindingsFile.model_validate_json(file.read_text())
        except ValidationError as error:
            print(f"INVÁLIDO {file.name}: {error.error_count()} erro(s)\n{error}")
            status = 1
            continue
        unknown = sorted({f.rule for f in doc.findings if f.rule not in catalog})
        print(f"ok {file.name}: {len(doc.findings)} achado(s), {len(doc.discarded)} descartado(s)"
              + (f"; regra desconhecida: {unknown}" if unknown else ""))  # fmt: skip
        status |= bool(unknown)
    scan_file = run / "scan.json"
    if scan_file.exists() and list(run.glob("findings.*.json")):
        required = {f.id for f in scan.ScanFile.model_validate_json(scan_file.read_text()).findings}
        disposed: set[str] = set()
        for file in run.glob("findings.*.json"):
            try:
                disposed |= {d.scan_id for d in FindingsFile.model_validate_json(file.read_text()).scanner_dispositions}
            except ValidationError:
                continue
        missing = sorted(required - disposed, key=lambda x: int(x[1:]))
        print(f"scanner: {len(required)} achado(s) exigem disposição, {len(required & disposed)} respondido(s)"
              + (f"; SEM DISPOSIÇÃO: {missing}" if missing else ""))  # fmt: skip
        status |= bool(missing)
    for leak in scan.leaked_secrets(run):
        print(f"SEGREDO NA SAÍDA: {leak}")
        status = 1
    advisor_file = run / "advisor.json"
    if advisor_file.exists():
        try:
            advice = Advice.model_validate_json(advisor_file.read_text())
            counts = {
                v: sum(1 for x in advice.verdicts if x.verdict == v) for v in ("confirmado", "derrubado", "escalar")
            }
            print(
                f"ok advisor.json: complexidade {advice.complexity}, {counts}, "
                f"{len(advice.reinvestigar)} a reinvestigar, "
                f"fecho em {advice.final_model}/{advice.final_effort}"
            )
        except ValidationError as error:
            print(f"INVÁLIDO advisor.json:\n{error}")
            status = 1
    review_file = run / "review.json"
    if review_file.exists():
        try:
            review = Review.model_validate_json(review_file.read_text())
            print(f"ok review.json: veredito {review.verdict}, {len(review.comments)} comentário(s)")
            foreign = link.foreign_anchors(run, [comment.file for comment in review.comments])
            if foreign:
                print(f"review.json comenta arquivo que só a MR ligada altera: {foreign}. O ponto é da outra revisão.")
                status = 1
            if scan_file.exists():
                required = {f.id for f in scan.ScanFile.model_validate_json(scan_file.read_text()).findings}
                missing = sorted(required - {d.scan_id for d in review.scanner}, key=lambda x: int(x[1:]))
                if missing:
                    print(f"review.json não traz a disposição dos achados de scanner: {missing}")
                    status = 1
        except ValidationError as error:
            print(f"INVÁLIDO review.json:\n{error}")
            status = 1
    return status


def _cmd_db(args: argparse.Namespace) -> int:
    con = db.connect()
    if args.action == "init":
        print("ok")
    elif args.action == "load-rules":
        rules, weights = db.load_rules(con)
        print(f"{rules} regras; {weights} pesos de persona")
    elif args.action == "load-corpus":
        print(f"{db.load_corpus(con, args.arg[0])} comentários de {args.arg[0]}")
    elif args.action == "load-run":
        print(f"execução {db.load_run(con, _run_dir(args.arg[0]))} registrada")
    elif args.action == "similar":
        limit = int(args.arg[2]) if len(args.arg) > 2 else 5
        for mr, file, line, snippet, score in db.similar(con, args.arg[0], args.arg[1], limit):
            print(f"[{score}] {mr} {file or '(geral)'}:{line or '-'}\n  {snippet!r}\n")
    elif args.action == "sql":
        result = con.execute(args.arg[0])
        if result.description:
            print("\t".join(col[0] for col in result.description))
            for row in result.fetchall():
                print("\t".join("" if v is None else str(v) for v in row))
    return 0


def _cmd_paths(args: argparse.Namespace) -> int:
    """Onde ficam o código e os dados. Com --persona, só a pasta daquela persona (para os agentes lerem)."""
    if args.persona:
        folder = paths.persona_dir(args.persona)
        if not (folder / "persona.yaml").exists():
            known = ", ".join(list_personas()) or "(nenhuma)"
            raise FileNotFoundError(f"persona '{args.persona}' não existe. Disponíveis: {known}")
        print(folder)
        return 0
    rows = {
        "codigo": paths.root(), "dados": paths.data_root(), "personas": paths.personas_dir(),
        "runs": paths.runs_dir(), "corpus": paths.data_root() / "corpus", "banco": paths.db_path(),
        "pacotes": paths.dist_dir(), "alvos_dast": paths.targets_file(),
    }  # fmt: skip
    for key, value in rows.items():
        print(f"{key}={value}")
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    out = Path(args.out).resolve() if args.out else paths.dist_dir()
    pack = export.export_pack(args.user, out, args.mode)
    print(pack)
    if args.mode == "share":
        print(
            "modo share: exemplos internos removidos. O guia de voz ainda cita trechos reais com nomes "
            "de classes; revise antes de enviar para fora da empresa.",
            file=sys.stderr,
        )
    return 0


def _cmd_import(args: argparse.Namespace) -> int:
    print(export.import_pack(Path(args.pack).resolve(), force=args.force))
    return 0


def _cmd_link(args: argparse.Namespace) -> int:
    """MRs enviadas juntas: cada execução passa a enxergar o diff e o código das outras."""
    runs = link.link([_run_dir(value) for value in args.run_dir])
    for run in runs:
        refs = ", ".join(entry.ref for entry in link.related(run))
        print(f"{run.name}: revisada junto com {refs}", file=sys.stderr)
    return 0


def _cmd_forge(args: argparse.Namespace) -> int:
    """Plataformas de código: de onde vêm as MRs e os comentários."""
    cwd = Path(args.cwd).resolve() if args.cwd else Path.cwd()
    config = forges.Config.load()
    if args.action == "list":
        hosts = {host: forge.type for forge in forges.FORGES.values() for host in forge.known_hosts}
        hosts |= {host: entry.type for host, entry in config.hosts.items()}
        print(f"padrão: {config.default or '(não definido; detectado no primeiro uso)'}")
        for host, kind in sorted(hosts.items()):
            origin = "mapeado por você" if host in config.hosts else "já conhecido"
            print(f"  {host:<28} {kind:<8} {origin:<18} acesso: {forges.access(forges.FORGES[kind], host)}")
        return 0
    if args.action == "default":
        if args.arg:
            config.default = forges.forge_type(args.arg[0]).type
            config.save()
        print(config.default or forges.default_forge(config).type)
        return 0
    if args.action == "add":
        if len(args.arg) != 2:
            raise ValueError(f"uso: ri forge add <host> <{'|'.join(forges.FORGES)}> [--api <url>]")
        config.hosts[args.arg[0]] = forges.HostEntry(type=forges.forge_type(args.arg[1]).type, api=args.api)
        config.save()
        print(f"{args.arg[0]} -> {args.arg[1]} (gravado em {config.file()})")
        return 0
    if not args.arg:
        raise ValueError(f"uso: ri forge {args.action} <{'usuario' if args.action == 'collect' else 'url-ou-numero'}>")
    if args.action == "resolve":
        ref = forges.resolve(args.arg[0], cwd)
        print(json.dumps({**ref.model_dump(), "url": ref.url, "slug": ref.slug}))
    elif args.action == "fetch":
        print(json.dumps(forges.fetch(args.arg[0], cwd, args.version or "")))
    elif args.action == "collect":
        out = forges.collect(
            args.arg[0], forge=args.forge, host=args.host, scope=args.scope,
            name=args.name, refresh=args.refresh, cwd=cwd,
        )  # fmt: skip
        print(stats.render(stats.compute(out.name)))
    return 0


def _cmd_sandbox(args: argparse.Namespace) -> int:
    if args.action == "stop":
        sandbox.stop_container_runtime()
        print("proxy e rede do sandbox removidos")
        return 0
    if args.action == "build":
        sandbox.ensure_container_runtime()
        print("imagens, rede interna e proxy de saída prontos")
        return 0
    if not args.run_dir or not args.persona:
        raise ValueError("uso: ri sandbox run <run_dir> <persona> [--provider <nome>] [--mode native|container]")
    report = sandbox.run(
        _run_dir(args.run_dir), args.persona, args.mode,
        humanize=args.humanize, provider=args.provider, allow_shell=args.allow_shell,
    )  # fmt: skip
    print(sandbox.render(report))
    return 0 if report.verdict else 1


def main() -> None:
    parser = argparse.ArgumentParser(prog="ri", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("route", help="regras do catálogo que se aplicam ao diff")
    p.add_argument("run_dir")
    p.add_argument("persona")
    p.set_defaults(func=_cmd_route)

    p = sub.add_parser("stats", help="números do corpus de uma pessoa")
    p.add_argument("user")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_stats)

    p = sub.add_parser("check", help="valida catálogo e personas")
    p.set_defaults(func=_cmd_check)

    p = sub.add_parser("scan", help="unifica os achados de scanner da execução em scan.json")
    p.add_argument("run_dir")
    p.set_defaults(func=_cmd_scan)

    p = sub.add_parser("validate", help="valida a saída dos agentes de uma execução")
    p.add_argument("run_dir")
    p.set_defaults(func=_cmd_validate)

    p = sub.add_parser("db", help="banco DuckDB local")
    p.add_argument("action", choices=["init", "load-rules", "load-corpus", "load-run", "similar", "sql"])
    p.add_argument("arg", nargs="*")
    p.set_defaults(func=_cmd_db)

    p = sub.add_parser("sandbox", help="roda a fase com modelo isolada (sem Bash, sem credenciais)")
    p.add_argument("action", choices=["run", "build", "stop"])
    p.add_argument("run_dir", nargs="?")
    p.add_argument("persona", nargs="?")
    p.add_argument("--mode", choices=["native", "container"], help="padrão: container com claude, native com os demais")
    p.add_argument(
        "--provider", default=os.environ.get("RI_PROVIDER", "claude"),
        help="agente que executa as etapas com modelo (veja `ri providers`)",
    )  # fmt: skip
    p.add_argument(
        "--allow-shell", action="store_true", help="aceita um provider não testado ou que não desliga o shell"
    )
    p.add_argument(
        "--humanize", action="store_true", help="passada de estilo em Haiku (a skill usa a humanizer no host)"
    )
    p.set_defaults(func=_cmd_sandbox)

    p = sub.add_parser("export", help="gera o pacote portátil de uma persona")
    p.add_argument("user")
    p.add_argument("--out", help="pasta de destino (padrão: <dados>/dist)")
    p.add_argument("--mode", choices=["share", "internal"], default="share")
    p.set_defaults(func=_cmd_export)

    p = sub.add_parser("link", help="liga as execuções de MRs enviadas juntas, antes do `route`")
    p.add_argument("run_dir", nargs="+")
    p.set_defaults(func=_cmd_link)

    p = sub.add_parser("forge", help="plataformas de código (GitLab, GitHub, Gitea): de onde vêm as MRs")
    p.add_argument("action", choices=["list", "default", "add", "resolve", "fetch", "collect"])
    p.add_argument("arg", nargs="*")
    p.add_argument("--cwd", help="pasta de onde o comando foi chamado (para `mr:18` achar o repositório)")
    p.add_argument("--version", help="fetch: versão da MR (só GitLab)")
    p.add_argument("--forge", choices=sorted(forges.FORGES), help="collect: plataforma da pessoa")
    p.add_argument("--host", help="collect: host da plataforma, se não for o público")
    p.add_argument("--scope", action="append", help="collect: onde procurar (GitHub: org:<nome>; Gitea: <dono>/<repo>)")
    p.add_argument("--name", help="collect: nome da pasta do corpus (padrão: o usuário)")
    p.add_argument("--refresh", action="store_true", help="collect: baixa tudo de novo")
    p.add_argument("--api", help="add: URL da API, se não for a padrão do tipo")
    p.set_defaults(func=_cmd_forge)

    p = sub.add_parser("providers", help="lista os agentes que podem executar as etapas com modelo")
    p.set_defaults(func=lambda _: print(providers.render_list()) or 0)

    p = sub.add_parser("paths", help="mostra onde ficam o código e os dados")
    p.add_argument("--persona", help="imprime só a pasta dessa persona")
    p.set_defaults(func=_cmd_paths)

    p = sub.add_parser("import", help="instala uma persona a partir de um pacote")
    p.add_argument("pack")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=_cmd_import)

    args = parser.parse_args()
    try:
        sys.exit(args.func(args))
    except (FileNotFoundError, FileExistsError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"erro: {error}")


if __name__ == "__main__":
    main()
