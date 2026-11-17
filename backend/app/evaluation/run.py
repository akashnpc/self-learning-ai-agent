"""CLI: python -m app.evaluation.run [--ids a,b] [--min-pass-rate 0.8]

Runs the evaluation dataset against the real LLM configured in backend/.env
and stores the results so they appear on the Insights page.
"""

import argparse
import sys

from app.config import get_settings
from app.db import Database
from app.evaluation.runner import run_evaluation
from app.llm import build_llm


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate the agent on the bundled dataset")
    parser.add_argument("--ids", help="comma-separated case ids to run (default: all)")
    parser.add_argument("--min-pass-rate", type=float, default=0.0, help="exit 1 if pass rate is lower")
    args = parser.parse_args()

    settings = get_settings()
    llm = build_llm(settings)
    if not llm.configured:
        print("GROQ_API_KEY is not set. Copy backend/.env.example to backend/.env and add your key.")
        return 2
    db = Database(settings.database_path)
    db.migrate()
    case_ids = [c.strip() for c in args.ids.split(",")] if args.ids else None

    report = run_evaluation(llm, settings, db, case_ids)
    for r in report["results"]:
        mark = "PASS" if r["passed"] else "FAIL"
        print(f"[{mark}] {r['case_id']:<24} {r['latency_s']:>5}s  tools={','.join(r['tools_used']) or '-'}")
        for c in r["checks"]:
            if not c["passed"]:
                print(f"         x {c['name']} {c['detail']}")
    m = report["metrics"]
    print(
        f"\nRun {report['run_id']}: {m['passed']}/{m['total']} passed "
        f"(pass rate {m['pass_rate']:.0%}, tool selection {m['tool_selection_accuracy']}, "
        f"avg {m['avg_llm_calls']} LLM calls, {m['avg_latency_s']}s per case)"
    )
    return 0 if m["pass_rate"] >= args.min_pass_rate else 1


if __name__ == "__main__":
    sys.exit(main())
