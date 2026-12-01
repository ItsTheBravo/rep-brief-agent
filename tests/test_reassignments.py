"""config/sm_reassignments.csv and tools/reassignments.py: an absent SM's plan rows move to the SM covering them."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

import reassignments as ra

ROOT = Path(__file__).resolve().parents[1]
PLAN = pd.DataFrame([
    {"SM": "Robin Cole", "TEAM": "IMPULSE", "RSM": "Casey Moore", "Week": 1, "Day": 1, "Code": "LR0001"},
    {"SM": "Robin Cole ", "TEAM": "IMPULSE", "RSM": "Casey Moore", "Week": 4, "Day": 5, "Code": "LR0002"},
    {"SM": "Drew Calder", "TEAM": "GROCERY", "RSM": "Morgan Quinn", "Week": 1, "Day": 1, "Code": "LR0003"},
    {"SM": "Alex Archer", "TEAM": "IMPULSE", "RSM": "Casey Moore", "Week": 2, "Day": 3, "Code": "LR0004"},
])
ROB_TO_DREW = pd.DataFrame([{"Plan SM": "Robin Cole", "Team": "IMPULSE", "RSM": "Casey Moore",
                              "Covered By": "Drew Calder", "From": "2026-10-27", "Reason": "accounts disabled"}])


def test_rows_move_to_the_covering_sm_for_the_team_only():
    plan, names, moved = ra.apply(PLAN, ROB_TO_DREW, "IMPULSE", date(2026, 10, 27))
    assert plan["SM"].tolist() == ["Drew Calder", "Drew Calder", "Drew Calder", "Alex Archer"]
    assert plan["TEAM"].tolist() == PLAN["TEAM"].tolist()   # Drew's Grocery row is untouched and stays Grocery
    # Drew has no Impulse rows of his own, so the scorecard filters use Robin's plan name only.
    assert names == {"Drew Calder": ("Robin Cole",)}
    assert moved == [{"plan_sm": "Robin Cole", "covered_by": "Drew Calder", "from": "2026-10-27", "plan_rows": 2,
                      "reason": "accounts disabled"}]
    assert PLAN["SM"].iloc[0] == "Robin Cole"   # the input plan is not changed


def test_builds_starting_before_the_from_date_keep_the_plan_names():
    plan, names, moved = ra.apply(PLAN, ROB_TO_DREW, "IMPULSE", date(2026, 10, 26))
    assert plan.equals(PLAN) and names == {} and moved == []


def test_other_teams_ignore_the_row():
    plan, names, moved = ra.apply(PLAN, ROB_TO_DREW, "GROCERY", date(2026, 11, 1))
    assert plan.equals(PLAN) and names == {} and moved == []


def test_a_covering_sm_with_own_rows_in_the_team_keeps_their_own_name():
    table = ROB_TO_DREW.assign(**{"Covered By": "Alex Archer"})
    plan, names, _ = ra.apply(PLAN, table, "IMPULSE", date(2026, 10, 27))
    assert names == {"Alex Archer": ("Alex Archer", "Robin Cole")}
    assert (plan["SM"] == "Alex Archer").sum() == 3


def test_a_row_that_matches_no_plan_rows_stops_the_build():
    table = ROB_TO_DREW.assign(RSM="Riley Vale")
    with pytest.raises(SystemExit, match="no IMPULSE journey-plan rows for 'Robin Cole'"):
        ra.apply(PLAN, table, "IMPULSE", date(2026, 10, 27))


def test_plan_end_is_the_sunday_of_the_last_plan_week():
    assert ra.plan_end_date(PLAN, date(2026, 10, 12)) == date(2026, 11, 8)


def test_a_row_past_its_to_date_no_longer_applies():
    """P12 2026 has no Robin Cole rows (Drew Calder holds his stores in the plan itself), so the cover row ends on 8 Nov
    2026, P11's last day, rather than stopping every later build."""
    table = ROB_TO_DREW.assign(To="2026-11-08")
    assert ra.apply(PLAN, table, "IMPULSE", date(2026, 11, 8))[2][0]["covered_by"] == "Drew Calder"
    no_rob = PLAN.assign(SM="Drew Calder")
    plan, names, moved = ra.apply(no_rob, table, "IMPULSE", date(2026, 11, 25))
    assert plan.equals(no_rob) and names == {} and moved == []


def test_the_config_file_moves_rob_to_drew_until_p11_ends():
    table = ra.read_table(ROOT / "config" / "sm_reassignments.csv")
    assert list(table.columns) == ra.COLUMNS[:5] + ra.OPTIONAL + ra.COLUMNS[5:]
    assert table[["Plan SM", "Team", "RSM", "Covered By", "From", "To"]].to_dict("records") == [
        {"Plan SM": "Robin Cole", "Team": "IMPULSE", "RSM": "Casey Moore", "Covered By": "Drew Calder",
         "From": "2026-10-27", "To": "2026-11-08"}]
    assert all(date.fromisoformat(value) for value in table["From"])


def test_a_missing_file_means_no_reassignments(tmp_path):
    assert ra.read_table(tmp_path / "none.csv").empty
