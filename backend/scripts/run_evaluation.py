"""Run the evaluation suite against a seeded database; writes a markdown + JSON report.

    python scripts/run_evaluation.py --report reports/eval.md --baseline ../evals/baseline.json

Exit code is non-zero when the regression gate fails (CI uses this).
Run `python scripts/seed_demo_data.py` first (demo tenants/documents are the evaluation corpus).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.db.session import session_scope  # noqa: E402
from app.services import evaluation_service as ev  # noqa: E402

EVALS_DIR = ev.EVALS_DIR


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", type=Path, default=None)
    ap.add_argument("--baseline", type=Path, default=EVALS_DIR / "baseline.json")
    ap.add_argument("--report", type=Path, default=Path("reports/eval_report.md"))
    ap.add_argument("--json", type=Path, default=Path("reports/eval_metrics.json"))
    ap.add_argument("--update-baseline", action="store_true", help="overwrite baseline with this run")
    ap.add_argument("--no-persist", action="store_true")
    args = ap.parse_args()

    s = get_settings()
    with session_scope() as db:
        result = ev.run_evaluation(db, dataset=args.dataset, persist=not args.no_persist)
    metrics = result["metrics"]

    baseline = None
    if args.baseline.exists() and not args.update_baseline:
        baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    gate = ev.compare_to_baseline(metrics, baseline, s.eval_regression_threshold)

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(ev.render_report(metrics, gate, result["details"]), encoding="utf-8")
    args.json.write_text(json.dumps({"metrics": metrics, "gate": gate}, indent=2), encoding="utf-8")
    if args.update_baseline:
        keep = {k: metrics[k] for k in ev.CRITICAL_METRICS if k in metrics}
        args.baseline.write_text(json.dumps(keep, indent=2) + "\n", encoding="utf-8")
        print(f"baseline written to {args.baseline}")

    print(args.report.read_text(encoding="utf-8"))
    return 0 if gate["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
