"""Usage report from the two logs the assistant writes (exported by `deploy_app.py export-logs`).

    py tools/usage_report.py data/OpenLog.csv data/OutcomeLog.csv
    py tools/usage_report.py data/OpenLog.csv data/OutcomeLog.csv --baseline-minutes <measured> --assisted-minutes <measured>

Columns it reads (see config/OpenLog.template.csv and config/OutcomeLog.template.csv): Opened At, Login, Source, Resolved
for the asks; Logged At, Login, Outcome for the outcomes. Definitions follow config/kpi_dictionary.csv: questions asked
(ask box and agent), answered straight away (resolved to one store, the calls, a scorecard, next store, gaps or help),
not understood, briefs opened (resolved to a store, from any source), outcomes logged, "Looks wrong" reports.

Logins are only counted, never printed. Time saved is calculated ONLY when you pass both measured per-lookup minutes; the
basis is printed beside it, and nothing is estimated for you.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

QUESTION_SOURCES = {"ask", "agent"}
STRAIGHT = {"store", "route", "scorecard", "next", "gaps", "help"}


def read(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def week_of(stamp: str) -> str:
    when = datetime.fromisoformat(stamp.strip().replace("Z", "")[:19])
    year, week, _ = when.isocalendar()
    return f"{year}-W{week:02d}"


def report(asks: list[dict], outcomes: list[dict], baseline_minutes: float | None = None,
           assisted_minutes: float | None = None) -> dict:
    questions = [r for r in asks if (r.get("Source") or "").strip().lower() in QUESTION_SOURCES]
    straight = [r for r in questions if (r.get("Resolved") or "").strip().lower() in STRAIGHT]
    lost = [r for r in questions if (r.get("Resolved") or "").strip().lower() == "none"]
    briefs = [r for r in asks if (r.get("Resolved") or "").strip().lower() == "store"]
    logged = [r for r in outcomes if (r.get("Outcome") or "").strip().lower() not in ("", "looks wrong")]
    wrong = [r for r in outcomes if (r.get("Outcome") or "").strip().lower() == "looks wrong"]
    per_week: dict[str, set] = defaultdict(set)
    questions_per_week: Counter = Counter()
    for r in asks:
        if r.get("Opened At"):
            wk = week_of(r["Opened At"])
            per_week[wk].add((r.get("Login") or "").strip().lower())
            if r in questions:
                questions_per_week[wk] += 1
    n = len(questions)
    out = {
        "questions_asked": n,
        "answered_straight_away": len(straight),
        "answered_straight_away_share": round(len(straight) / n, 3) if n else 0.0,
        "not_understood": len(lost),
        "briefs_opened": len(briefs),
        "outcomes_logged": len(logged),
        "looks_wrong_reports": len(wrong),
        "distinct_users_ever": len({(r.get("Login") or "").strip().lower() for r in asks if r.get("Login")}),
        "active_users_per_week": {wk: len(users) for wk, users in sorted(per_week.items())},
        "questions_per_week": dict(sorted(questions_per_week.items())),
    }
    if baseline_minutes is not None and assisted_minutes is not None:
        out["time_saved_minutes"] = round(len(briefs) * (baseline_minutes - assisted_minutes), 1)
        out["time_saved_basis"] = (f"{len(briefs)} briefs opened x ({baseline_minutes:g} min without - {assisted_minutes:g} min with); "
                                   "both figures supplied by you")
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("open_log", type=Path)
    parser.add_argument("outcome_log", type=Path)
    parser.add_argument("--baseline-minutes", type=float)
    parser.add_argument("--assisted-minutes", type=float)
    args = parser.parse_args()
    print(json.dumps(report(read(args.open_log), read(args.outcome_log), args.baseline_minutes, args.assisted_minutes), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
