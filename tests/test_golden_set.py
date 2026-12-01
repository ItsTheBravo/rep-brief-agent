"""Every golden phrase (agent_kit/golden_phrases.csv) resolves exactly as expected against the extract's lookup tables.
The same check runs before each weekly publish: 100% must pass."""
import csv
import json
from pathlib import Path

import pytest

import store_lookup as lookup

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def tables():
    brief = json.loads((ROOT / "data" / "brief.json").read_text(encoding="utf-8"))
    stores = {s["key"]: {"Store Name": s["name"], "SM": s["sm"], "Route Sort": s["route_sort"]} for s in brief["stores"]}
    found = brief["lookup"]
    return lookup.LookupTables(stores, found["aliases"], found["intents"], found["word_map"])


@pytest.fixture(scope="module")
def golden():
    with (ROOT / "agent_kit" / "golden_phrases.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_golden_set_covers_every_store_and_every_question(tables, golden):
    stores = {row["Expected Store"] for row in golden if row["Expected Status"] == "store"}
    assert stores == set(tables.stores)
    assert {row["Expected Section"] for row in golden} >= {"Brief", "Before", "Priorities", "LastVisit", "KPIs", "Talk",
                                                            "Distribution", "Activations", "Offers", "Missing"}
    assert {row["Expected Status"] for row in golden} == {"store", "candidates", "none", "route", "help", "scorecard",
                                                           "next", "gaps", "otherchain", "nochain"}
    assert any(row["Last Store"] for row in golden), "follow-up cases missing"
    assert any(row["Last Candidates"] for row in golden), "pick-by-number cases missing"
    sms = {row["SM"] for row in tables.stores.values()}
    assert {row["Viewer SM"] for row in golden if row["Expected Status"] == "otherchain"} >= sms, \
        "every SM needs a chain-not-in-that-town case"
    assert {row["Viewer SM"] for row in golden if row["Expected Status"] == "nochain"} >= sms, \
        "every SM needs a town where none of their stores are"
    example = [row for row in golden if row["Phrase"] == "I'm in Bannern Rush, what is my distribution"]
    assert {row["Expected Status"] for row in example} == {"otherchain", "nochain"}, "the user's own example"


def test_every_golden_phrase_resolves_as_expected(tables, golden):
    failures = []
    for row in golden:
        listed = tuple(filter(None, row["Last Candidates"].split("|")))
        got = lookup.resolve(row["Phrase"], tables, row["Viewer SM"], row["Last Store"], listed, row["Last Section"])
        want_candidates = set(filter(None, row["Expected Candidates"].split("|")))
        ok = got.status == row["Expected Status"] and got.section == row["Expected Section"]
        if row["Expected Status"] == "store":
            ok &= got.store == row["Expected Store"]
        if row["Expected Status"] in ("candidates", "otherchain"):
            ok &= set(got.candidates) <= want_candidates and len(got.candidates) == min(len(want_candidates),
                                                                                          lookup.MAX_CANDIDATES)
        if row["Expected Status"] == "nochain":
            ok &= got.candidates == ()
        if not ok:
            failures.append(f"{row['Phrase']!r}: got {got.status} {got.store or got.candidates} {got.section}; "
                            f"expected {row['Expected Status']} {row['Expected Store'] or row['Expected Candidates']} "
                            f"{row['Expected Section']}")
    assert not failures, f"{len(failures)} of {len(golden)} failed:\n" + "\n".join(failures[:25])


def test_alias_table_fits_a_power_apps_collection(tables):
    assert len(tables.aliases) <= 2000  # Excel/SharePoint non-delegable loads stop at 2,000 rows
