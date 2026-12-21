"""Run the recommendation evaluation gate (src/pharmacortex/reco_gate.py) on a per-case results file.

    python experiments/reco_gate.py RESULTS.json --candidate review_aware --baseline recommended --config GATE.json [--reproduced SECOND_RUN.json] [--out report.json]

The config is supplied by the policy owner; there is no built-in standard (see docs/recommendation-evaluation.md). Exit code: 0 pass, 1 fail,
2 insufficient evidence. The gate only reports; it never promotes a policy and nothing in the application reads it."""
import argparse
import json
import sys
from pathlib import Path

from pharmacortex import reco_gate


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("results")
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--config", required=True, help="JSON file with the owner's criteria (see reco_gate.CRITERIA / CONFIG_KEYS)")
    ap.add_argument("--reproduced", default=None, help="a second run of the same evaluation; its per-case results must be identical")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    results = json.loads(Path(args.results).read_text())
    report = reco_gate.evaluate_gate(results, args.candidate, args.baseline, json.loads(Path(args.config).read_text()))
    if args.reproduced:
        check = reco_gate.check_reproduced(results, json.loads(Path(args.reproduced).read_text()))
        report["invariants"].append(check)
        if check["status"] == "fail":
            report["status"] = "fail"
    print(f"gate: {report['status'].upper()}  candidate={args.candidate} baseline={args.baseline} role={report['results_role']} cases={report['n_cases']}")
    for problem in report.get("config_problems", []):
        print(f"  config: {problem}")
    for item in report["invariants"] + report["criteria"]:
        print(f"  [{item['status']:>21s}] {item['name']}: {item['detail']}")
    print(f"  {report['promotion']}")
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=1, default=str) + "\n")
    return {"pass": 0, "fail": 1}.get(report["status"], 2)


if __name__ == "__main__":
    sys.exit(main())
