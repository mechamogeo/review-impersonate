"""Agente falso para os testes: grava saídas válidas para cada etapa, sem chamar modelo nenhum.

O orquestrador informa a etapa em RI_STEP e a pasta da execução em RI_RUN_DIR.
"""

import json
import os
import sys
from pathlib import Path

run = Path(os.environ["RI_RUN_DIR"])
step = os.environ["RI_STEP"]
with (run / "stub.calls.jsonl").open("a") as log:
    log.write(json.dumps({"step": step, "tier": os.environ["RI_MODEL_TIER"], "argv": sys.argv[1:]}) + "\n")

if os.environ.get("STUB_FAIL") == step:
    sys.exit("falha simulada")

if step.startswith("triagem"):
    (run / "triage.json").write_text(json.dumps({"resumo_mr": "MR de teste", "claims": ["faz X"]}))
elif step.startswith("investigacao."):
    groups = step.split(".")[1].split("+")
    for group in groups:
        doc = {"group": group, "rules_checked": [], "findings": [], "discarded": [], "scanner_dispositions": []}
        (run / f"findings.{group}.json").write_text(json.dumps(doc))
elif step.startswith("conselho"):
    doc = {"complexity": "baixa", "verdicts": [], "reinvestigar": [], "final_model": "sonnet", "final_effort": "low"}
    (run / "advisor.json").write_text(json.dumps(doc))
elif step.startswith("fecho"):
    comment = {"rule": "RI-BEH-001", "file": "app.py", "line": 3, "severity": "minor", "body": "Dúvida sobre `x`."}
    doc = {"persona": "padrao", "mr": "grupo/projeto!1", "verdict": "aprovaria-com-comentarios", "comments": [comment]}
    (run / "review.json").write_text(json.dumps(doc))
    (run / "review.md").write_text("# Revisão\n\nDúvida sobre `x`.\n")
