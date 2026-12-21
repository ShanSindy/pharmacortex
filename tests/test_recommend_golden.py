"""The default and review-aware recommendation output is pinned to values recorded before `compute` was split out of `recommend` (frozen assistant
hold-outs depend on it). Regenerate only with a reviewed, deliberate policy change."""
import json
from pathlib import Path

import pandas as pd

from pharmacortex.recommend import recommend
from pharmacortex.risk import Snapshot
from pharmacortex.synth import generate


def test_recommendation_output_is_unchanged_for_both_triggers():
    golden = json.loads((Path(__file__).parent / "golden" / "recommend_outputs.json").read_text())
    ds = generate(seed=11, n_meds=6, days=400, slow_movers=1)
    snaps = {off: Snapshot(ds, pd.Timestamp("2025-01-01") + pd.Timedelta(days=off)) for off in (250, 330)}
    for key, want in golden.items():
        off, loc, med, trig = key.split("|")
        got = json.loads(json.dumps(recommend(snaps[int(off)], loc, med, trigger=trig), default=str, sort_keys=True))
        assert got == want, key
