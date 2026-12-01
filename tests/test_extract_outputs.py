"""Checks on the built pilot extract in Rep_Brief\\data (run after tools\\build_rep_brief_extract.py)."""
import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

import rep_brief_logic as logic
import store_lookup as lookup

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"

pytestmark = pytest.mark.skipif(not (DATA / "Store.csv").exists(), reason="extract not built")


@pytest.fixture(scope="module")
def extract():
    # Only blank cells are missing values; text such as "None" must stay text.
    return {name: pd.read_csv(DATA / f"{name}.csv", keep_default_na=False, na_values=[""])
            for name in ("Store", "Route", "BriefLine", "Tile", "Section", "BuildInfo", "SMDirectory", "Alias", "Intent")}


@pytest.fixture(scope="module")
def brief():
    return json.loads((DATA / "brief.json").read_text(encoding="utf-8"))


def test_reconciliation_passed():
    recon = json.loads((DATA / "reconciliation.json").read_text(encoding="utf-8"))
    assert recon["passed"] is True
    assert recon["distribution"]["passed"] and all(row["match"] for row in recon["distribution"]["rows"])
    assert recon["brandd"]["passed"]
    # Route stores the scorecard doesn't count (P12 2026: six new stores not yet in the territories file, and two
    # RetailerCs) are labelled as such and kept out of roll-ups, like Bootcamp stores.
    store = pd.read_csv(DATA / "Store.csv", keep_default_na=False, na_values=[""]).set_index("StoreKey")
    outside = recon["route_stores_outside_universe_other"] + recon["route_stores_bootcamp"]
    assert store.loc[outside, "Scorecard Store"].str.startswith("No").all()


def test_manifest_hashes_match_the_files():
    manifest = json.loads((DATA / "build_manifest.json").read_text(encoding="utf-8"))
    for name, entry in manifest["outputs"].items():
        if name == "cards":
            assert sorted(p.name for p in (DATA / "cards").glob("*.json")) == entry
            continue
        assert hashlib.sha256((DATA / name).read_bytes()).hexdigest() == entry["sha256"], name
    assert (DATA / "KPIDictionary.csv").read_bytes() == (ROOT / "config" / "kpi_dictionary.csv").read_bytes()


def test_pilot_group_counts_agree(extract):
    build, sms = extract["BuildInfo"].iloc[0], extract["SMDirectory"]
    assert build["SMs"] == len(sms) == extract["Store"]["SM"].nunique()
    assert build["Stores"] == len(extract["Store"]) and build["Calls"] == len(extract["Route"])
    assert sms["Login"].str.endswith("@agency-int.com").all() and sms["Login"].is_unique
    per_sm = extract["Store"].groupby("SM").size()
    assert (sms.set_index("SM")["Stores"] == per_sm.reindex(sms["SM"]).values).all()


def test_slicer_sort_keys_are_unique_one_to_one(extract):
    store = extract["Store"]
    assert store["Route Label"].is_unique and store["Route Sort"].is_unique
    assert list(store.sort_values("Route Sort")["Next Visit"]) == sorted(store["Next Visit"])
    sm_number = extract["SMDirectory"].set_index("SM")["SM Number"]
    assert (store["Route Sort"] // 1000 % 100 == store["SM"].map(sm_number)).all()


def test_route_and_window(extract):
    build = extract["BuildInfo"].iloc[0]
    route = extract["Route"]
    assert route["Visit Date"].between(build["Window Start"], build["Window End"]).all()
    assert set(route["StoreKey"]) == set(extract["Store"]["StoreKey"])
    owner = extract["Store"].set_index("StoreKey")["SM"]
    assert (route["SM"] == route["StoreKey"].map(owner)).all()
    first = route.sort_values("Visit Date").drop_duplicates("StoreKey").set_index("StoreKey")["Visit Date"]
    next_visit = extract["Store"].set_index("StoreKey")["Next Visit"]
    assert (next_visit == first.reindex(next_visit.index)).all()


def test_no_invented_stores_and_rush_is_birch_and_xl(extract):
    import reassignments
    manifest = json.loads((DATA / "build_manifest.json").read_text(encoding="utf-8"))
    plan = pd.read_excel(manifest["inputs"]["journey_plan"]["path"], sheet_name="Journey Plan", dtype=object)   # the plan the build read
    build = extract["BuildInfo"].iloc[0]
    # The same cover the builder applies (config/sm_reassignments.csv): Drew Calder's stores are Robin Cole's rows.
    plan, _, moved = reassignments.apply(plan, reassignments.read_table(ROOT / "config" / "sm_reassignments.csv"), "IMPULSE",
                                         pd.Timestamp(build["Window Start"]).date())
    sms = set(extract["Store"]["SM"])
    impulse = plan["TEAM"].astype(str).str.strip().str.upper() == "IMPULSE"
    planned = set(plan.loc[impulse & plan["SM"].astype(str).str.strip().isin(sms), "Code"].astype(str).str.upper())
    assert set(extract["Store"]["StoreKey"]) <= planned
    recon = json.loads((DATA / "reconciliation.json").read_text(encoding="utf-8"))
    assert recon["reassignments"] == moved
    rush = extract["Store"][extract["Store"]["Store Name"].str.contains(r"\bRush\b", regex=True)]
    assert sorted(rush["Store Name"]) == ["Bannerc Rush", "Bannerq Rush"]
    assert not extract["Store"]["Store Name"].str.contains("Bannern").any()


def test_covering_sm_takes_over_the_absent_sms_stores(extract):
    sms = extract["SMDirectory"].set_index("SM")
    recon = json.loads((DATA / "reconciliation.json").read_text(encoding="utf-8"))
    for row in recon["reassignments"]:
        assert row["plan_sm"] not in set(extract["Store"]["SM"]) and row["plan_sm"] not in sms.index
        assert sms.loc[row["covered_by"], "Covering"] == row["plan_sm"]
        assert sms.loc[row["covered_by"], "Login Status"] == "Active"
        assert row["plan_sm"] in recon["scorecard_sms"] and row["covered_by"] not in recon["scorecard_sms"]
    build = extract["BuildInfo"].iloc[0]
    assert build["Window End"] <= build["Plan End"]


def test_tracking_matches_the_frozen_baseline(extract):
    tracking = pd.read_csv(DATA / "TrackingWeekly.csv", keep_default_na=False, na_values=[""])
    baseline = pd.read_csv(ROOT / "config" / "baseline" / "BaselineStoreSKU.csv", dtype={"StoreKey": str})
    info = pd.read_csv(ROOT / "config" / "baseline" / "BaselineInfo.csv", dtype=str).iloc[0]
    assert set(tracking["Group"]) == {"Pilot", "Comparison"}
    assert baseline.groupby("StoreKey")["Group"].nunique().max() == 1      # no store in both groups
    assert not set(tracking.loc[tracking["Group"] == "Comparison", "SM"]) & set(extract["SMDirectory"]["SM"])
    sums = baseline.groupby(["Group", "SM"])[["Available", "Possible"]].sum()
    got = tracking.set_index(["Group", "SM"])[["Baseline Found", "Baseline Checked"]]
    assert (got.values == sums.reindex(got.index).values).all()
    assert (tracking["Baseline Week"] == info["Data Week"]).all() and len(baseline) == int(info["Rows"])
    assert (tracking["Gaps Closed"] <= tracking["Gaps Rechecked"]).all() and (tracking["Gaps Rechecked"] <= tracking["Baseline Gaps"]).all()


def test_every_store_has_every_tile_in_its_own_order(extract):
    tiles, lines = extract["Tile"], extract["BriefLine"]
    assert list(extract["Section"].sort_values("Section Order")["Section"]) == list(logic.SECTIONS)
    assert (tiles.groupby("StoreKey")["Section"].nunique() == len(logic.SECTIONS)).all()
    assert set(tiles["StoreKey"]) == set(extract["Store"]["StoreKey"])
    assert tiles.groupby("StoreKey")["Tile Order"].apply(lambda s: sorted(s) == list(range(1, len(logic.SECTIONS) + 1))).all()
    assert (tiles.loc[tiles["Section"] == "Before", "Tile Order"] == 1).all()
    assert tiles[["Headline", "Caption", "Title"]].notna().all().all()
    assert set(tiles["Severity"]) <= {0, 1, 2} and set(lines["Severity"]) <= {0, 1, 2}
    assert set(lines["Section"]) <= set(logic.SECTIONS) - {"Offers"}
    assert lines.groupby(["StoreKey", "Section Order"])["Line Order"].apply(lambda s: list(s) == list(range(1, len(s) + 1))).all()
    assert not lines["Text"].str.contains(r"\bDue\b").any()
    assert lines["Rule"].notna().all()


def test_problem_counts_match_red_missing_lines(extract):
    lines = extract["BriefLine"]
    missing = lines[lines["Section"] == "Missing"]
    store = extract["Store"].set_index("StoreKey")
    red = missing[missing["Severity"] == 2].groupby("StoreKey").size()
    assert (store["Problems"] == red.reindex(store.index, fill_value=0)).all()
    tier1 = missing[missing["Rule"] == "gap-tier-1"].groupby("StoreKey").size()
    assert (store["Tier 1 Gaps"] == tier1.reindex(store.index, fill_value=0)).all()


def test_tile_headlines_agree_with_lines_and_store_counts(extract):
    tiles = extract["Tile"].set_index(["StoreKey", "Section"])["Headline"]
    lines = extract["BriefLine"]
    counts = lines[lines["Section"] == "Missing"].groupby("StoreKey").size()
    for row in extract["Store"].itertuples():
        missing = int(counts.get(row.StoreKey, 0))
        no_audit = tiles[(row.StoreKey, "Missing")] == "No audit"
        if missing == 0:
            assert tiles[(row.StoreKey, "Missing")] in ("Nothing missing", "No audit")
        else:
            assert tiles[(row.StoreKey, "Missing")] == f"{missing} SKU{'' if missing == 1 else 's'}"
        # Without an audit the brief never claims there's nothing to fix.
        expected = "No audit" if no_audit else f"{row.Problems} to fix" if row.Problems else "Nothing to fix"
        assert tiles[(row.StoreKey, "Priorities")] == expected, row.StoreKey


def test_activation_tiles_add_up_to_each_sms_total(extract):
    tiles = extract["Tile"].query("Section == 'Activations'").merge(extract["Store"][["StoreKey", "SM"]], on="StoreKey")
    installed = tiles["Headline"].str.extract(r"^(\d+) installed$")[0].astype(float).groupby(tiles["SM"]).sum()
    totals = extract["SMDirectory"].set_index("SM")["Energy Installs"]
    assert (installed.reindex(totals.index) == totals).all()


def test_expected_range_sizes(extract):
    store = extract["Store"]
    sizes = {"Tier 1": 14, "Tier 2": 25, "Tier 3": 31, "Tier 1 (no cooler answer)": 14}
    assert (store["Expected SKUs"] == store["Store Tier"].map(sizes)).all()


def test_brief_json_matches_csv(extract, brief):
    assert [s["key"] for s in brief["stores"]] == list(extract["Store"].sort_values("Route Sort")["StoreKey"])
    lines, tiles = extract["BriefLine"], extract["Tile"]
    store = extract["Store"].set_index("StoreKey")
    for item in brief["stores"]:
        assert (item["visit_note"], item["range_note"], item["sm"]) == \
            (store.at[item["key"], "Visit Note"], store.at[item["key"], "Range Note"], store.at[item["key"], "SM"])
        mine = tiles[tiles["StoreKey"] == item["key"]].sort_values("Section Order")
        assert [(t["section"], t["headline"], t["caption"], t["order"]) for t in item["tiles"]] == \
            list(zip(mine["Section"], mine["Headline"], mine["Caption"], mine["Tile Order"]))
        texts = [(line["text"], line["rule"]) for tile in item["tiles"] for line in tile["lines"]]
        mine_lines = lines[lines["StoreKey"] == item["key"]].sort_values(["Section Order", "Line Order"])
        assert texts == list(zip(mine_lines["Text"], mine_lines["Rule"]))
    assert brief["build"]["Data Note"] == extract["BuildInfo"].iloc[0]["Data Note"]
    assert len(brief["route"]) == len(extract["Route"]) and len(brief["sms"]) == len(extract["SMDirectory"])


def test_lookup_tables_match_brief_json_and_resolve_every_store(extract, brief):
    found = brief["lookup"]
    assert len(found["aliases"]) == len(extract["Alias"]) and len(found["intents"]) == len(extract["Intent"])
    stores = {s["key"]: {"Store Name": s["name"], "SM": s["sm"], "Route Sort": s["route_sort"]} for s in brief["stores"]}
    tables = lookup.LookupTables(stores, found["aliases"], found["intents"], found["word_map"])
    for item in brief["stores"]:
        if lookup.prepared(item["name"], found["word_map"]).strip() in lookup.CHAIN_NAMES:
            # A name that is only a chain ("Bannerj", LR3321) names no particular store, so it opens by its code (7 Nov 2026).
            assert lookup.resolve(f"I'm at {item['name']}", tables).store != item["key"], item["name"]
            assert lookup.resolve(f"{item['key']} what's missing", tables).store == item["key"], item["name"]
            continue
        assert lookup.resolve(f"I'm at {item['name']}", tables).store == item["key"], item["name"]
