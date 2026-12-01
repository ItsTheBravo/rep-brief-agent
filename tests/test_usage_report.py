import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import usage_report as ur  # noqa: E402

ASK_COLUMNS = ["Opened At", "Login", "SM", "StoreKey", "Source", "Query", "Resolved", "Build"]
OUTCOME_COLUMNS = ["Logged At", "Login", "SM", "StoreKey", "Store Name", "Visit Date", "Section", "Rule", "Line Text", "Outcome",
                   "Agreed By", "Note", "Build"]


def write(path, columns, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({c: row.get(c, "") for c in columns})


def logs(tmp_path):
    asks = [
        {"Opened At": "2026-11-09T08:01:00", "Login": "a@example.com", "Source": "ask", "Resolved": "store"},
        {"Opened At": "2026-11-09T08:05:00", "Login": "a@example.com", "Source": "agent", "Resolved": "route"},
        {"Opened At": "2026-11-10T09:00:00", "Login": "b@example.com", "Source": "ask", "Resolved": "none"},
        {"Opened At": "2026-11-10T09:02:00", "Login": "b@example.com", "Source": "ask", "Resolved": "candidates"},
        {"Opened At": "2026-11-16T07:30:00", "Login": "a@example.com", "Source": "card", "Resolved": "store"},
        {"Opened At": "2026-11-16T10:00:00", "Login": "c@example.com", "Source": "chip", "Resolved": "store"},
    ]
    outcomes = [
        {"Logged At": "2026-11-09T12:00:00", "Login": "a@example.com", "Outcome": "Fixed"},
        {"Logged At": "2026-11-09T12:05:00", "Login": "a@example.com", "Outcome": "Agreed"},
        {"Logged At": "2026-11-10T12:00:00", "Login": "b@example.com", "Outcome": "Looks wrong"},
    ]
    a, o = tmp_path / "OpenLog.csv", tmp_path / "OutcomeLog.csv"
    write(a, ASK_COLUMNS, asks)
    write(o, OUTCOME_COLUMNS, outcomes)
    return a, o


def test_the_report_follows_the_kpi_dictionary_definitions(tmp_path):
    a, o = logs(tmp_path)
    out = ur.report(ur.read(a), ur.read(o))
    assert out["questions_asked"] == 4                # ask box and agent only (card and chip taps are not questions)
    assert out["answered_straight_away"] == 2 and out["answered_straight_away_share"] == 0.5
    assert out["not_understood"] == 1 and out["briefs_opened"] == 3
    assert out["outcomes_logged"] == 2 and out["looks_wrong_reports"] == 1
    assert out["distinct_users_ever"] == 3
    assert out["active_users_per_week"] == {"2026-W46": 2, "2026-W47": 2}
    assert out["questions_per_week"] == {"2026-W46": 4}
    assert "time_saved_minutes" not in out


def test_time_saved_needs_both_measured_numbers(tmp_path):
    a, o = logs(tmp_path)
    out = ur.report(ur.read(a), ur.read(o), baseline_minutes=10, assisted_minutes=1)
    assert out["time_saved_minutes"] == 3 * 9 and "supplied by you" in out["time_saved_basis"]
    assert "time_saved_minutes" not in ur.report(ur.read(a), ur.read(o), baseline_minutes=10)


def test_an_empty_log_reports_zeros_not_errors(tmp_path):
    out = ur.report([], [])
    assert out["questions_asked"] == 0 and out["answered_straight_away_share"] == 0.0 and out["active_users_per_week"] == {}
