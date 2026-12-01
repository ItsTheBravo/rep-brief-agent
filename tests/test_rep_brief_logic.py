from datetime import date

import pytest

import rep_brief_logic as logic


def store(**overrides):
    base = dict(
        key="LR0001", name="Bannerc Test", badge="Bannerc", frequency="WEEKLY", next_visit=date(2026, 10, 23),
        visits_in_window=2, store_tier=2, cooler_size="12ft",
        expected={1: ["A1", "A2", "A3"], 2: ["B1", "B2"]},
        results=[
            logic.SkuResult("A1", 1, 1, 1, "field system"), logic.SkuResult("A2", 1, 0, 1, "field system"),
            logic.SkuResult("B1", 2, 0, 1, "field system"), logic.SkuResult("B2", 2, 1, 1, "PFS"),
        ],
        audit_note="Last audit: field system W42 (12–18 Oct)",
        brandd=logic.BranddStatus(True, {"LEMON": True, "GRAPEFRUIT": False, "PEACH": False}, date(2026, 10, 16)),
        installs=[],
    )
    base.update(overrides)
    return logic.StoreFacts(**base)


def test_plan_date_maps_p11_week_and_day():
    assert logic.plan_date(date(2026, 10, 12), 1, 1) == date(2026, 10, 12)
    assert logic.plan_date(date(2026, 10, 12), 2, 3) == date(2026, 10, 21)
    assert logic.plan_date(date(2026, 10, 12), 4, 2) == date(2026, 11, 3)
    with pytest.raises(ValueError):
        logic.plan_date(date(2026, 10, 12), 0, 1)


def test_window_is_inclusive_fourteen_days():
    assert logic.window_dates(date(2026, 10, 21), 14) == (date(2026, 10, 21), date(2026, 11, 3))


@pytest.mark.parametrize("raw, expected", [
    ("Bannerc Lusk , Station Road , Dublin", "Bannerc Lusk"),
    ("Bannerq Rush , Main St , Rush , Dublin", "Bannerq Rush"),
    ("Bannerg Kinsealy , Kinsealy", "Bannerg Kinsealy"),
    ("Bannerm (Post Office) alderford , Dublin", "Bannerm (Post Office) alderford"),
    ("Rush Golf Club, Rush", "Rush Golf Club"),
])
def test_display_name(raw, expected):
    assert logic.display_name(raw) == expected


@pytest.mark.parametrize("raw, expected", [
    ("RIVALBRAND SPORT RASPBERRY 500ML", "Rivalbrand Sport Raspberry 500ml"),
    ("BRANDX MANGO AND LEMON ENERGY DRINK 4 X 335ML", "Brandx Mango And Lemon Energy Drink 4 x 335ml"),
    ("Already Mixed Case 500ml", "Already Mixed Case 500ml"),
])
def test_product_label(raw, expected):
    assert logic.product_label(raw) == expected


def test_expected_tiers_are_cumulative_and_unanswered_stores_get_tier1_only():
    assert logic.expected_tiers(None) == (1,)
    assert logic.expected_tiers(1) == (1,)
    assert logic.expected_tiers(2) == (1, 2)
    assert logic.expected_tiers(3) == (1, 2, 3)


def test_gaps_and_counts_use_only_checked_expected_skus():
    facts = store(results=[*store().results, logic.SkuResult("C1", 3, 0, 1, "field system")])
    assert logic.tier_counts(facts) == {1: (1, 2), 2: (1, 2)}
    assert [row.product for row in logic.missing_skus(facts)] == ["A2", "B1"]
    assert logic.unchecked_count(facts) == 1  # A3 was not checked; C1 is outside a Tier 2 store's range


def test_priorities_follow_fixed_rule_order_and_stop_at_three():
    facts = store()
    rules = [rule for rule, _ in logic.priority_lines(facts)]
    assert rules == ["P1 Tier 1 gaps", "P2 Tier 2 gaps", "P3 BRANDD gaps"]
    texts = [text for _, text in logic.priority_lines(facts)]
    assert texts[0] == "1 · Fix 1 Tier 1 gap (must stock in every store)"
    assert texts[2] == "3 · BRANDD missing: Grapefruit, Peach (licensed store)"


ROUTE = logic.RouteActivations(installed=40, target=38)


def test_unlicensed_store_never_shows_brandd_gaps():
    facts = store(brandd=logic.BranddStatus(False))
    assert logic.problem_count(facts) == 2
    assert not any("BRANDD" in line["Text"] for line in logic.brief_lines(facts, route=ROUTE))
    assert not any("BRANDD" in tile["Caption"] for tile in logic.store_tiles(facts))


def test_clean_store_says_nothing_to_fix():
    facts = store(results=[logic.SkuResult(p, t, 1, 1, "field system") for t, ps in store().expected.items() for p in ps],
                  brandd=logic.BranddStatus(False))
    tiles = {t["Section"]: t for t in logic.store_tiles(facts)}
    lines = logic.brief_lines(facts, route=ROUTE)
    assert logic.store_summary(facts).startswith("Nothing to fix")
    assert (tiles["Priorities"]["Headline"], tiles["Priorities"]["Severity"]) == ("Nothing to fix", logic.SEVERITY_OK)
    assert (tiles["Missing"]["Headline"], tiles["Distribution"]["Headline"]) == ("Nothing missing", "100%")
    assert not [l for l in lines if l["Section"] in ("Priorities", "Missing")]
    assert all(l["Severity"] < logic.SEVERITY_PROBLEM for l in lines)


def test_tiles_have_one_summary_per_section_in_display_order():
    tiles = logic.store_tiles(store())
    assert [t["Section"] for t in tiles] == list(logic.SECTIONS)
    assert [t["Section Order"] for t in tiles] == list(range(1, len(logic.SECTIONS) + 1))
    summary = {t["Section"]: (t["Title"], t["Headline"], t["Caption"], t["Severity"]) for t in tiles}
    assert summary == {
        "Before": ("Before you go in", "3 things", "Most important first", logic.SEVERITY_PROBLEM),
        "Priorities": ("Priorities", "4 to fix", "Top 3 actions, most important first", logic.SEVERITY_PROBLEM),
        "LastVisit": ("Last visit", "Not loaded", "Visit history isn't in this build", logic.SEVERITY_INFO),
        "KPIs": ("KPIs at this store", "No pass lines", "Bonus rules not loaded in this build", logic.SEVERITY_INFO),
        "Talk": ("Talking points", "3 points", "From this store's own figures", logic.SEVERITY_OK),
        "Distribution": ("Distribution", "50%", "2 of 4 expected SKUs in stock", logic.SEVERITY_INFO),
        "Activations": ("Energy activations", "0 installed", "No energy activation recorded here this campaign",
                        logic.SEVERITY_INFO),
        "Offers": ("Offers", "Not loaded", logic.OFFERS_PLACEHOLDER, logic.SEVERITY_INFO),
        "Missing": ("Missing SKUs", "4 SKUs", "1 Tier 1 · 1 Tier 2 · 2 BRANDD", logic.SEVERITY_PROBLEM),
    }


def test_tile_figures_agree_with_their_lines():
    facts = store()
    tiles = {t["Section"]: t for t in logic.store_tiles(facts)}
    lines = logic.brief_lines(facts, route=ROUTE)
    missing = [l for l in lines if l["Section"] == "Missing"]
    assert tiles["Missing"]["Headline"] == f"{len(missing)} SKUs" == f"{logic.problem_count(facts)} SKUs"
    assert tiles["Priorities"]["Headline"] == f"{logic.problem_count(facts)} to fix"
    assert len([l for l in lines if l["Section"] == "Priorities"]) == 3


def test_brief_lines_structure_and_wording():
    facts = store(installs=[logic.Install("FSDU", date(2026, 10, 6), 1, "field-system"),
                            logic.Install("FSDU", date(2026, 10, 7), 2, "legacy")])
    lines = logic.brief_lines(facts, route=ROUTE)
    sections = [l["Section"] for l in lines]
    # no offer lines until the close sheet is loaded; no last-visit lines without visit history
    assert set(sections) == set(logic.SECTIONS) - {"Offers", "LastVisit"}
    assert sections == sorted(sections, key=logic.SECTION_ORDER.get)
    assert all(l["Severity"] in (0, 1, 2) for l in lines)
    assert not any("Due" in l["Text"] for l in lines)  # no store-level activation targets exist
    texts = {section: [l["Text"] for l in lines if l["Section"] == section] for section in logic.SECTIONS}
    assert texts["Priorities"][0] == "1 · Fix 1 Tier 1 gap (must stock in every store)"
    assert texts["Distribution"] == [
        "Tier 1 (must stock): 1 of 2", "Tier 2 (12ft cooler range): 1 of 2", "1 expected SKU not checked at the last audit",
        "BRANDD (licensed): 1 of 3 flavours · last capture Fri 16 Oct", "Last audit: field system W42 (12–18 Oct)"]
    assert texts["Activations"] == ["FSDU × 3 · Tue 6 Oct – Wed 7 Oct (2 installs)", "Your route: 40 installed vs target 38"]
    assert texts["Missing"] == ["A2 · Tier 1", "B1 · Tier 2", "BRANDD Grapefruit 330ml · licensed store",
                                "BRANDD Peach 330ml · licensed store"]
    assert {l["Section"] for l in lines if l["Severity"] == logic.SEVERITY_PROBLEM} == {"Before", "Priorities", "Missing"}
    tiles = {t["Section"]: t for t in logic.store_tiles(facts)}
    assert tiles["Activations"]["Headline"] == "3 installed"  # units, so tiles add up to the route total


def test_route_line_marks_a_shortfall_only():
    assert logic.route_line(logic.RouteActivations(40, 38)) == ("Your route: 40 installed vs target 38", logic.SEVERITY_OK)
    assert logic.route_line(logic.RouteActivations(30, 38))[1] == logic.SEVERITY_INFO
    assert logic.route_line(logic.RouteActivations(30, None)) == ("Your route: 30 installed (no target set)",
                                                                  logic.SEVERITY_INFO)


def test_store_header_notes():
    facts = store()
    assert logic.visit_note(facts) == "Next visit Fri 23 Oct · Weekly · 2 calls planned"
    assert logic.range_note(facts) == "Tier 2 · 12ft cooler · 5 SKUs expected"
    assert logic.range_note(store(store_tier=None, cooler_size=None, expected={1: ["A1"]})) == \
        "Tier 1 (no cooler answer) · 1 SKU expected"


def test_no_audit_store_is_flagged_not_hidden():
    facts = store(results=[], brandd=logic.BranddStatus(False))
    tiles = {t["Section"]: t for t in logic.store_tiles(facts)}
    assert {s: tiles[s]["Headline"] for s in ("Priorities", "Distribution", "Missing")} == \
        {"Priorities": "No audit", "Distribution": "No audit", "Missing": "No audit"}
    assert tiles["Distribution"]["Caption"].startswith("No audit result in the last 4 weeks")
    distribution = [l["Text"] for l in logic.brief_lines(facts, route=ROUTE) if l["Section"] == "Distribution"]
    assert distribution == ["Last audit: field system W42 (12–18 Oct)"]


def test_route_label_and_sort_are_stable():
    assert logic.route_label(date(2026, 10, 21), "Bannerd Malahide") == "Wed 21 Oct · Bannerd Malahide"
    assert logic.route_sort(date(2026, 10, 21), 3) == 2026102100003
    assert logic.route_sort(date(2026, 10, 21), 3, sm_number=7) == 2026102107003
    with pytest.raises(ValueError):
        logic.check_unique(["a", "b", "a"], "labels")
