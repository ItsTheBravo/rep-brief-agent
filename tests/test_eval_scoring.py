"""The evaluation scorer (tools/eval_scoring.py): its pass rules, its regression check, and a run through the real
lookup on synthetic stores. The real evaluation set holds store and rep names, so it isn't in this copy; see
eval/README.md for the method and an anonymised sample."""
import csv
from pathlib import Path

import pytest

import eval_scoring as ev
import store_lookup as lookup

CONFIG = Path(__file__).resolve().parents[1] / "config"


def read(name):
    with open(CONFIG / name, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def case(**cells):
    row = {name: "" for name in ev.FIELDS}
    row.update({"ID": "T1", "Channel": "typed", "Question": "q", "Category": "c", "Rule": "r", "Decided By": "rules"})
    row.update({name.replace("_", " ").title().replace("Id", "ID"): value for name, value in cells.items()})
    return ev.case_from_row(row)


def test_any_listed_status_passes_and_others_fail():
    no_call = case(expected_status="nocall|none")
    assert ev.check(no_call, ev.Answer("none")) == []
    assert ev.check(no_call, ev.Answer("route")) == ["status 'route', expected nocall|none"]


def test_an_answer_about_one_store_needs_the_right_store_and_section():
    brief = case(expected_status="store|candidates", expected_store="S1", expected_section="KPIs")
    assert ev.check(brief, ev.Answer("store", "S1", "KPIs")) == []
    assert ev.check(brief, ev.Answer("store", "S2", "KPIs")) == ["store S2, expected S1"]
    assert ev.check(brief, ev.Answer("store", "S1", "Brief")) == ["section 'Brief', expected KPIs"]


def test_a_list_must_stay_inside_the_allowed_stores_and_include_the_one_meant():
    listed = case(expected_status="store|candidates", expected_store="S1", allowed_candidates="S1|S2",
                  must_include="S1")
    assert ev.check(listed, ev.Answer("candidates", candidates=("S2", "S1"))) == []
    assert ev.check(listed, ev.Answer("candidates", candidates=("S2", "S3"))) == [
        "listed stores outside the allowed set: S3", "the list leaves out S1"]
    assert ev.check(listed, ev.Answer("candidates")) == ["an empty list of stores", "the list leaves out S1"]


def test_an_outcome_needs_the_line_the_outcome_and_the_agreed_by_day():
    agreed = case(expected_status="outcome", expected_outcome="Agreed", expected_line="2", agreed_by_day="Friday")
    assert ev.check(agreed, ev.Answer("outcome", outcome="Agreed", line=2, agreed_by="2026-11-13")) == []
    assert ev.check(agreed, ev.Answer("outcome", outcome="Fixed", line=1, agreed_by="2026-11-12")) == [
        "outcome 'Fixed', expected 'Agreed'", "checklist line 1, expected 2", "agreed by thursday, expected friday"]


def test_a_case_that_passed_in_the_baseline_and_fails_now_is_a_regression():
    one, two = case(id="A"), case(id="B")
    results = [ev.Result(one, ev.Answer("none"), ()), ev.Result(two, ev.Answer("none"), ("status",))]
    assert ev.regressions(results, {"A", "B"}) == (["B"], [])
    assert ev.regressions(results, set()) == ([], ["A"])


def test_the_set_file_is_checked_before_anything_is_scored(tmp_path):
    path = tmp_path / "cases.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, ev.FIELDS)
        writer.writeheader()
        for _ in range(2):
            writer.writerow({**{name: "x" for name in ev.REQUIRED}, "ID": "D1", "Expected Status": "store"})
    with pytest.raises(ValueError, match="ID D1 used twice"):
        ev.load_cases(path)


STORES = {"DEMO1": ("Bannerc Lusk", "Bannerc"), "DEMO2": ("Bannerd Lusk", "Bannerd"),
          "DEMO3": ("Bannerc Rush", "Bannerc"), "DEMO4": ("Bannerq Rush", "Bannerq")}
DEMO = [  # synthetic stores; questions shaped like real ones in the private set
    ("D1", "I'm at Bannerc Lusk, what do I need to know?", "", "store", "DEMO1", "Brief", ""),
    ("D2", "What are my KPIs for rush", "", "candidates", "", "", "DEMO3|DEMO4"),
    ("D3", "help", "DEMO1", "help", "", "", ""),
    ("D4", "my calls today", "DEMO1", "route", "", "", ""),
    ("D5", "What is the share of shelf of that store", "DEMO1", "store", "DEMO1", "KPIs", ""),
]


def test_a_demo_run_through_the_real_lookup_finds_the_known_miss():
    stores = {key: {"Store Name": name, "Badge": badge, "SM": "Alex Archer", "Route Sort": n}
              for n, (key, (name, badge)) in enumerate(STORES.items())}
    word_map = {row["Heard"]: row["Meant"] for row in read("word_map.csv")}
    tables = lookup.LookupTables(stores, lookup.alias_table([{"StoreKey": k, **v} for k, v in stores.items()], word_map),
                                 lookup.intent_table(read("intents.csv"), word_map), word_map)
    cases = [case(id=i, question=q, last_store=last, expected_status=status, expected_store=store,
                  expected_section=section, allowed_candidates=allowed)
             for i, q, last, status, store, section, allowed in DEMO]

    def answer(c):
        got = lookup.resolve(c.question, tables, "Alex Archer", c.last_store, c.last_candidates, c.last_section)
        return ev.Answer(got.status, got.store, got.section, got.candidates)

    results = ev.score(cases, answer)
    stats = ev.summary(results)
    assert (stats["passed"], stats["failed"]) == (4, ["D5"])   # "share of shelf" isn't in the phrase list
    assert results[-1].problems == ("status 'none', expected store",)
