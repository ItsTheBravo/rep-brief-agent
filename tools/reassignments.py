"""Journey-plan cover: an absent SM's plan rows moved to the SM covering them (config/sm_reassignments.csv), and the
loaded plan's last day. Pure pandas, so the tests can run without the scorecard app."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

COLUMNS = ["Plan SM", "Team", "RSM", "Covered By", "From", "Reason"]
OPTIONAL = ["To"]   # the last build start a row applies to; blank: no end (added 25 Nov 2026 for P12)


def norm(value) -> str:
    return " ".join(str(value or "").upper().split())


def plan_end_date(raw: pd.DataFrame, plan_start: date) -> date:
    """The last day of the loaded journey plan (Sunday of its last week)."""
    weeks = pd.to_numeric(raw["Week"], errors="coerce").max()
    return plan_start + timedelta(weeks=int(weeks)) - timedelta(days=1)


def read_table(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=COLUMNS)
    table = pd.read_csv(path, keep_default_na=False, dtype=str)
    missing = [column for column in COLUMNS if column not in table.columns]
    if missing:
        raise SystemExit(f"{path.name} is missing columns: {', '.join(missing)}")
    return table


def apply(raw: pd.DataFrame, table: pd.DataFrame, team: str, start: date
          ) -> tuple[pd.DataFrame, dict[str, tuple[str, ...]], list[dict]]:
    """Moves each listed SM's plan rows for the team to the SM covering them, for builds whose window starts on or
    after the row's From date and, when the row has a To date, on or before it. Returns the plan with the SM column
    changed, each covering SM's plan names (the scorecard still knows the stores by the plan name; the covering SM's
    own name is kept only if they have rows of their own in the team) and what moved."""
    plan = raw.copy()
    in_team = plan["TEAM"].map(norm) == norm(team)
    own = set(plan.loc[in_team, "SM"].map(norm))
    covers: dict[str, list[str]] = defaultdict(list)
    moved = []
    for row in table.to_dict("records"):
        if norm(row["Team"]) != norm(team) or date.fromisoformat(row["From"].strip()) > start:
            continue
        if str(row.get("To") or "").strip() and date.fromisoformat(row["To"].strip()) < start:
            continue
        rows = in_team & (plan["SM"].map(norm) == norm(row["Plan SM"]))
        if row["RSM"].strip():
            rows &= plan["RSM"].map(norm) == norm(row["RSM"])
        if not rows.any():
            raise SystemExit(f"sm_reassignments: no {team} journey-plan rows for {row['Plan SM']!r} under {row['RSM']!r}.")
        covered_by = row["Covered By"].strip()
        plan.loc[rows, "SM"] = covered_by
        covers[covered_by].append(row["Plan SM"].strip())
        moved.append({"plan_sm": row["Plan SM"].strip(), "covered_by": covered_by, "from": row["From"].strip(),
                      "plan_rows": int(rows.sum()), "reason": row["Reason"].strip()})
    plan_names = {sm: tuple(sorted(names + ([sm] if norm(sm) in own else []))) for sm, names in covers.items()}
    return plan, plan_names, moved
