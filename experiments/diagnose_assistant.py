"""Development diagnostic (not an evaluation): replays assistant questions on the development seed and prints the fallback
reason, the raw model answer and the verifier's problems. Used to investigate fallbacks without changing the verifier."""
import json
import sys

import pandas as pd

from pharmacortex import assistant
from pharmacortex.llm import repair_answer, run_agent
from pharmacortex.risk import Snapshot
from pharmacortex.synth import generate

QUESTIONS = sys.argv[1:] or [
    "What order quantity is advised for MED-009 at LOC-C?", "Replenishment advice for MED-004 at LOC-C, please.",
    "What order quantity is advised for MED-001 at LOC-A?", "How many medications at LOC-C are flagged for expiry risk?",
    "How many medications at LOC-B are flagged for expiry risk?",
]
ds = generate(seed=2026, n_meds=12, slow_movers=2)
snap = Snapshot(ds, pd.Timestamp(ds.demand.date.min()) + pd.Timedelta(days=640))
raw: dict = {}


def runner(q, tb, schema, d):
    out = run_agent(q, tb, schema, d, assistant.ASSISTANT_SYSTEM)
    raw["out"] = out
    return out


def repairer(q, tb, prev, problems, schema):
    fixed = repair_answer(q, tb, prev, problems, schema, assistant.ASSISTANT_SYSTEM)
    raw["repair"] = fixed
    return fixed


for q in QUESTIONS:
    raw.clear()
    r = assistant.ask(q, snap, runner=runner, repairer=repairer)
    o = raw.get("out", {})
    print("=" * 100, "\nQ:", q, "\n ai:", r["ai_generated"], "| reason:", r["fallback_reason"], "| tools:", o.get("tool_calls"))
    print(" model answer:", json.dumps(o.get("answer"))[:700])
    print(" problems:", json.dumps(r.get("rejected_claims"))[:600])
    if "repair" in raw:
        print(" repair attempt:", json.dumps(raw["repair"])[:700], "| repaired:", r.get("repaired"))
