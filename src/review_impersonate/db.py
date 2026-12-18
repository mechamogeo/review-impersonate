"""Banco local em DuckDB (um arquivo, data/ri.duckdb).

Guarda catálogo, pesos por persona, corpus, execuções, achados e comentários
simulados. `symbols` e `edges` ficam vazias: são o ponto de encaixe do grafo
de código por linguagem (fase 2, docs/arquitetura.md).
"""

import json
from pathlib import Path

import duckdb

from . import paths
from .catalog import list_personas, load_catalog, load_persona
from .models import FindingsFile, Review
from .stats import load_comments, outcome_of

SCHEMA = """
CREATE TABLE IF NOT EXISTS rules (
  id VARCHAR PRIMARY KEY, name VARCHAR, grp VARCHAR, category VARCHAR,
  kind VARCHAR, severity VARCHAR, check_text VARCHAR, ask VARCHAR);
CREATE TABLE IF NOT EXISTS persona_rules (
  persona VARCHAR, rule_id VARCHAR, weight INTEGER, PRIMARY KEY (persona, rule_id));
CREATE TABLE IF NOT EXISTS comments (
  note_id BIGINT PRIMARY KEY, persona VARCHAR, mr VARCHAR, mr_state VARCHAR, mr_author VARCHAR,
  own_mr BOOLEAN, created_at TIMESTAMP, type VARCHAR, idx_in_thread INTEGER, thread_len INTEGER,
  resolved BOOLEAN, file VARCHAR, line INTEGER, body VARCHAR, first_reply VARCHAR,
  outcome VARCHAR, rule_id VARCHAR);
CREATE TABLE IF NOT EXISTS runs (
  run_id VARCHAR PRIMARY KEY, persona VARCHAR, project VARCHAR, iid INTEGER, head_sha VARCHAR,
  verdict VARCHAR, rules_selected INTEGER, sast_findings INTEGER, created_at TIMESTAMP DEFAULT now());
CREATE TABLE IF NOT EXISTS findings (
  run_id VARCHAR, grp VARCHAR, rule_id VARCHAR, file VARCHAR, line INTEGER, kind VARCHAR,
  severity VARCHAR, confidence DOUBLE, verification VARCHAR, claim VARCHAR, scenario VARCHAR,
  proposal VARCHAR, alternative VARCHAR);
CREATE TABLE IF NOT EXISTS simulated_comments (
  run_id VARCHAR, rule_id VARCHAR, file VARCHAR, line INTEGER, severity VARCHAR, body VARCHAR);
CREATE TABLE IF NOT EXISTS scanner_findings (
  run_id VARCHAR, tool VARCHAR, rule VARCHAR, file VARCHAR, line INTEGER, severity VARCHAR, message VARCHAR);
CREATE TABLE IF NOT EXISTS symbols (
  repo VARCHAR, sha VARCHAR, lang VARCHAR, symbol VARCHAR, kind VARCHAR, file VARCHAR,
  line_start INTEGER, line_end INTEGER);
CREATE TABLE IF NOT EXISTS edges (
  repo VARCHAR, sha VARCHAR, src VARCHAR, dst VARCHAR, kind VARCHAR, file VARCHAR, line INTEGER);
"""


def connect(path: Path | None = None) -> duckdb.DuckDBPyConnection:
    target = path or paths.db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(target))
    con.execute(SCHEMA)
    return con


def load_rules(con: duckdb.DuckDBPyConnection) -> tuple[int, int]:
    con.execute("DELETE FROM rules")
    for rule in load_catalog().values():
        con.execute(
            "INSERT INTO rules VALUES (?,?,?,?,?,?,?,?)",
            [rule.id, rule.name, rule.group, rule.category, rule.kind, rule.severity, rule.check, rule.ask],
        )
    con.execute("DELETE FROM persona_rules")
    for name in list_personas():
        persona = load_persona(name)
        for rule_id, weight in persona.rules.items():
            con.execute("INSERT INTO persona_rules VALUES (?,?,?)", [persona.persona, rule_id, weight])
    return _count(con, "rules"), _count(con, "persona_rules")


def load_corpus(con: duckdb.DuckDBPyConnection, user: str) -> int:
    rows = load_comments(user)
    con.execute("DELETE FROM comments WHERE persona = ?", [user])
    for row in rows:
        first = next((r.body for r in row.replies if r.by == row.mr_author), None)
        is_review_thread = not row.own_mr and row.idx_in_thread == 0
        con.execute(
            "INSERT OR REPLACE INTO comments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL)",
            [
                row.note_id, user, row.mr, row.mr_state, row.mr_author, row.own_mr, row.created_at,
                row.type, row.idx_in_thread, row.thread_len, row.resolved, row.file, row.line,
                row.body, first, outcome_of(row) if is_review_thread else None,
            ],
        )  # fmt: skip
    return len(rows)


def load_run(con: duckdb.DuckDBPyConnection, run_dir: Path) -> str:
    run_id = run_dir.name
    context = json.loads((run_dir / "context.json").read_text())
    for table in ("runs", "findings", "simulated_comments", "scanner_findings"):
        con.execute(f"DELETE FROM {table} WHERE run_id = ?", [run_id])

    review_file = run_dir / "review.json"
    review = Review.model_validate_json(review_file.read_text()) if review_file.exists() else None
    candidates = _read_json(run_dir / "candidates.json")
    sast = _read_json(run_dir / "sast.json")

    con.execute(
        "INSERT INTO runs (run_id, persona, project, iid, head_sha, verdict, rules_selected, sast_findings)"
        " VALUES (?,?,?,?,?,?,?,?)",
        [
            run_id, review.persona if review else candidates.get("persona"), context["project"],
            context["iid"], context["head_sha"], review.verdict if review else None,
            candidates.get("rules_selected"), len(sast.get("results", [])),
        ],
    )  # fmt: skip
    for file in sorted(run_dir.glob("findings.*.json")):
        doc = FindingsFile.model_validate_json(file.read_text())
        for f in doc.findings:
            con.execute(
                "INSERT INTO findings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [
                    run_id, doc.group, f.rule, f.file, f.line, f.kind, f.severity, f.confidence,
                    f.verification, f.claim, f.scenario, f.proposal, f.alternative,
                ],
            )  # fmt: skip
    for comment in review.comments if review else []:
        con.execute(
            "INSERT INTO simulated_comments VALUES (?,?,?,?,?,?)",
            [run_id, comment.rule, comment.file, comment.line, comment.severity, comment.body],
        )
    for item in sast.get("results", []):
        con.execute(
            "INSERT INTO scanner_findings VALUES (?,?,?,?,?,?,?)",
            [
                run_id,
                "semgrep",
                item["rule"],
                item["path"],
                item["line"],
                item.get("severity"),
                item.get("message"),
            ],
        )
    return run_id


def similar(con: duckdb.DuckDBPyConnection, user: str, text: str, limit: int = 5) -> list[tuple]:
    """Comentários reais parecidos com um texto (BM25). Serve de exemplo para a redação."""
    con.execute("INSTALL fts")
    con.execute("LOAD fts")
    con.execute("PRAGMA create_fts_index('comments', 'note_id', 'body', overwrite=1, stemmer='portuguese')")
    return con.execute(
        """
        SELECT mr, file, line, left(body, 300) AS trecho, round(score, 2) AS score FROM (
          SELECT *, fts_main_comments.match_bm25(note_id, ?) AS score FROM comments
          WHERE persona = ? AND NOT own_mr AND idx_in_thread = 0)
        WHERE score IS NOT NULL ORDER BY score DESC LIMIT ?
        """,
        [text, user, limit],
    ).fetchall()


def _count(con: duckdb.DuckDBPyConnection, table: str) -> int:
    row = con.execute(f"SELECT count(*) FROM {table}").fetchone()
    return int(row[0]) if row else 0


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}
