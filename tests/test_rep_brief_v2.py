"""v2 rules: last visit, since-last-audit, KPIs against the bonus pass lines, needles, talking points, tile order."""
from datetime import date

import rep_brief_logic as logic
from test_rep_brief_logic import ROUTE, store

AS_OF = date(2026, 10, 21)
PHOTO = "https://example.invalid/photo.jpg"
RULES = {
    "DIST_T1": logic.KpiRule("DIST_T1", "T1 ≥95%", 0.95), "DIST_T2": logic.KpiRule("DIST_T2", "T2 ≥85%", 0.85),
    "SPACE_EXIT": logic.KpiRule("SPACE_EXIT", "Exit share", 0.25), "WHS_RELAY": logic.KpiRule("WHS_RELAY", "Relays", 5),
}


def history(**overrides):
    base = dict(
        as_of=AS_OF, since=date(2026, 4, 1), quarter_start=date(2026, 9, 28),
        visits=[logic.VisitRecord("V1", date(2026, 9, 16), "Complete", "Alex Archer", 25, "Na"),
                logic.VisitRecord("V2", date(2026, 9, 23), "Complete", "Alex Archer", 20, "Asked Jess to stock cherry"),
                logic.VisitRecord("V3", date(2026, 9, 30), "Incomplete", "Alex Archer", 3),
                logic.VisitRecord("V4", date(2026, 10, 7), "Not Made", "Alex Archer")],
        orders=[logic.OrderRecord("V1", date(2026, 9, 16), True, 22, "BANNERB North Rd"),
                logic.OrderRecord("V2", date(2026, 9, 23), False)],
        pos=[logic.PosRecord(date(2026, 9, 23), "CEL022 BRANDX FSDU", 1, "New", PHOTO)],
        space=[logic.SpaceReading(date(2026, 9, 16), 42, 164), logic.SpaceReading(date(2026, 9, 23), 2, 164)],
        features=[logic.FeatureAnswer(date(2026, 10, 1), "relay"), logic.FeatureAnswer(date(2026, 9, 1), "presentation")],
    )
    base.update(overrides)
    return logic.VisitHistory(**base)


def rich(**overrides):
    base = dict(sm="Alex Archer", history=history(), kpi_rules=RULES,
                change=logic.AuditChange(date(2026, 9, 16), date(2026, 9, 23), recovered=(), new_missing=("A2",),
                                         still_missing=("B1",)),
                peers=logic.PeerStats("BANNERC", 9, 7),
                route_kpis=logic.RouteKpis({1: (452, 490), 2: (246, 363)}, relays=3, whs_stores=12))
    base.update(overrides)
    return store(**base)


def texts(lines, section):
    return [line["Text"] for line in lines if line["Section"] == section]


def test_small_helpers():
    assert logic.ago(date(2026, 9, 23), AS_OF) == "4 weeks ago"
    assert logic.ago(date(2026, 10, 16), AS_OF) == "5 days ago"
    assert logic.ago(date(2026, 10, 20), AS_OF) == "yesterday"
    assert logic.clean_note("  Na ") == "" and logic.clean_note("n/a.") == ""
    assert logic.clean_note("x " * 200).endswith("…") and len(logic.clean_note("x " * 200)) == logic.NOTE_MAX
    assert logic.to_fix(452, 490, 0.95) == 14 and logic.to_fix(14, 14, 0.95) == 0 and logic.to_fix(19, 20, 0.95) == 0
    assert logic.pos_label("CEL022 BRANDX FSDU") == "Brandx FSDU (CEL022)"
    assert logic.name_list(["a", "b", "c", "d"]) == "a, b +2 more"
    assert logic.frequency_days("Twice Weekly") == 4 and logic.frequency_days("BI-WEEKLY") == 14


def test_space_reading_uses_the_scorecard_capture_check():
    assert logic.SpaceReading(AS_OF, 2, 164).correct
    assert not logic.SpaceReading(AS_OF, 5, 5).correct          # Client at or above total is faulty
    assert not logic.SpaceReading(AS_OF, 0, 0).correct          # no total is faulty
    assert logic.SpaceReading(AS_OF, 5, 5).share is None


def test_last_visit_picks_are_the_latest_by_date():
    visit = logic.last_visit(history())
    assert visit.last.ref == "V2"
    assert [v.ref for v in visit.since] == ["V3", "V4"]
    assert visit.order.ref == "V2" and visit.order.ordered is False
    assert visit.last_order.ref == "V1"
    assert [p.item for p in visit.installs] == ["CEL022 BRANDX FSDU"]
    assert (visit.space_now.client, visit.space_prev.client) == (2, 42) and visit.space_dropped
    assert visit.note.ref == "V2"
    assert visit.relay.on == date(2026, 10, 1)
    assert visit.presentation is None  # 1 Sep is before the quarter started


def test_last_visit_tile_and_lines():
    facts = rich()
    assert logic.last_visit_tile(facts) == ("Wed 23 Sep", "4 weeks ago · Alex Archer · 20 min in store",
                                           logic.SEVERITY_PROBLEM)
    lines = logic.brief_lines(facts, route=ROUTE)
    assert texts(lines, "LastVisit") == [
        "Since then: Wed 30 Sep incomplete · Wed 7 Oct not made",
        "Order: none taken",
        "Last order: Wed 16 Sep · 22 cases · BANNERB North Rd",
        "Installed: Brandx FSDU (CEL022) · Wed 23 Sep",
        "Space: 2 of 164 facings (1.2%) · down from 42: check the cooler",
        "Note, Wed 23 Sep (Alex): Asked Jess to stock cherry",
    ]
    photo = [line for line in lines if line["Rule"] == "pos"]
    assert photo[0]["Link"] == PHOTO and all(line["Link"] == "" for line in lines if line["Rule"] != "pos")


def test_overdue_and_no_visit_cases():
    quiet = history(visits=[logic.VisitRecord("V1", date(2026, 10, 1), "Complete", "Alex Archer", 10)])
    facts = rich(history=quiet)
    assert logic.last_visit_tile(facts)[2] == logic.SEVERITY_PROBLEM  # weekly store, 20 days without a call
    assert texts(logic.brief_lines(facts, route=ROUTE), "LastVisit")[0] == \
        "Overdue: weekly store, last completed visit 2 weeks ago"
    empty = rich(history=history(visits=[], orders=[], pos=[], space=[], features=[]))
    assert logic.last_visit_tile(empty) == ("No visit", "No completed visit in field system (records from Wed 1 Apr)",
                                           logic.SEVERITY_PROBLEM)
    assert logic.needles(empty)[0] == ("visit", "No completed visit in field system (records from Wed 1 Apr)",
                                       logic.SEVERITY_PROBLEM)


def test_a_call_in_progress_today_is_not_a_missed_call():
    today = history(visits=[logic.VisitRecord("V1", date(2026, 10, 20), "Complete", "Alex Archer", 10),
                            logic.VisitRecord("V2", AS_OF, "Incomplete", "Alex Archer")], space=[])
    assert logic.last_visit(today).since == ()
    assert logic.last_visit_tile(rich(history=today))[2] == logic.SEVERITY_OK


def test_newly_missing_is_red_only_for_must_stock_lines():
    tier2_only = rich(change=logic.AuditChange(date(2026, 9, 16), date(2026, 9, 23), new_missing=("B1",)))
    assert ("new-gaps", "1 line newly missing since Wed 16 Sep: B1", logic.SEVERITY_INFO) in logic.needles(tier2_only)


def test_kpi_lines_against_the_pass_lines():
    lines = logic.brief_lines(rich(), route=ROUTE)
    assert texts(lines, "KPIs") == [
        "Tier 1: 50% (1 of 2) · line 95% · 1 to fix",
        "Tier 2: 50% (1 of 2) · line 85% · 1 to fix",
        "Space: 1.2% (2 of 164) · line 25% · 39 more facings",
        "BRANDD: 1 of 3 flavours (part of Future Stars)",
        "Relay: done Thu 1 Oct this quarter",
        "Presentation stock reset: none recorded this quarter",
        "Your route Tier 1: 92.2% · 14 to fix for 95% · this store's 1 would take it to 92.4%",
        "Your route relays this quarter: 3 of 5 WHS stores",
    ]
    assert logic.kpi_tile(rich()) == ("0 of 3 on target", "Against this quarter's bonus pass lines", logic.SEVERITY_PROBLEM)


def test_faulty_space_count_is_flagged_and_kpi_uses_the_last_valid_one():
    facts = rich(history=history(space=[logic.SpaceReading(date(2026, 9, 16), 60, 200),
                                        logic.SpaceReading(date(2026, 9, 23), 5, 5)]))
    rules = [needle[0] for needle in logic.needles(facts)]
    assert "space-check" in rules and "space-drop" not in rules
    kpis = texts(logic.brief_lines(facts, route=ROUTE), "KPIs")
    assert "Space: 30.0% (60 of 200) · on target (line 25%)" in kpis
    assert "Space count looks wrong (5 of 5 facings, Wed 23 Sep): re-count" in \
        texts(logic.brief_lines(facts, route=ROUTE), "LastVisit")


def test_needles_rank_problems_first_and_before_shows_the_top_three():
    facts = rich()
    assert [needle[0] for needle in logic.needles(facts)] == \
        ["visit", "space-drop", "new-gaps", "tier1", "note", "brandd", "range"]
    lines = logic.brief_lines(facts, route=ROUTE)
    assert texts(lines, "Before") == [
        "Last completed visit Wed 23 Sep (4 weeks ago); 2 calls since not completed",
        "Space fell from 42 to 2 facings on Wed 23 Sep: check the cooler",
        "1 line newly missing since Wed 16 Sep: A2",
    ]
    assert logic.top_issue(facts) == (texts(lines, "Before")[0], logic.SEVERITY_PROBLEM)
    clean = store(results=[logic.SkuResult(p, t, 1, 1, "field system") for t, ps in {1: ["A1", "A2", "A3"],
                                                                                    2: ["B1", "B2"]}.items() for p in ps],
                  brandd=logic.BranddStatus(False))
    assert logic.top_issue(clean) == ("Nothing flagged", logic.SEVERITY_OK)
    tiles = {t["Section"]: t for t in logic.store_tiles(clean)}
    assert (tiles["Before"]["Headline"], tiles["Before"]["Caption"]) == ("All clear", "Nothing flagged at this store")


def test_relay_needle_only_for_whs_stores_without_a_relay_this_quarter():
    no_relay = history(features=[])
    assert "relay" in [n[0] for n in logic.needles(rich(history=no_relay))]
    assert "relay" not in [n[0] for n in logic.needles(rich(history=no_relay, badge="Bannerj"))]
    assert not [l for l in logic.kpi_lines(rich(badge="Bannerj")) if l[2].startswith(("WHS", "route-WHS"))]


def test_talking_points_use_fixed_templates_and_the_store_figures():
    assert logic.talking_points(rich()) == [
        ("talk-range", "You stock 1 of our 2 must-stock lines; 7 of 9 other Bannerc stores on our pilot routes stock "
                       "all 2. Missing: A2."),
        ("talk-tier2", "For a 12ft cooler you have 1 of 2 lines in the 12ft range; B1 would complete it."),
        ("talk-brandd", "BRANDD: you have 1 of 3 flavours; adding Grapefruit, Peach completes the range."),
    ]  # the space count that fell from 42 to 2 is flagged for a check, so it isn't a talking point
    steady = rich(history=history(space=[logic.SpaceReading(date(2026, 9, 16), 40, 164),
                                         logic.SpaceReading(date(2026, 9, 23), 44, 164)]))
    assert ("talk-space", "Client has 44 of your 164 cooler facings (26.8%), up from 40 at the last count.") in \
        logic.talking_points(steady, limit=5)
    few_peers = logic.talking_points(rich(peers=logic.PeerStats("BANNERC", 2, 2)))
    assert few_peers[0][1] == "You stock 1 of our 2 must-stock lines. Missing: A2."


def test_route_contribution_only_for_scorecard_stores():
    route_line = [l[0] for l in logic.kpi_lines(rich(in_scorecard=False)) if l[2] == "route-DIST_T1"]
    assert route_line == ["Your route Tier 1: 92.2% · 14 to fix for 95%"]


def test_since_last_audit_marks_distribution_and_missing_lines():
    lines = logic.brief_lines(rich(), route=ROUTE)
    since = [line for line in lines if line["Rule"] == "since-audit"]
    assert [(line["Text"], line["Severity"]) for line in since] == \
        [("Since the audit on Wed 16 Sep: 1 newly missing", logic.SEVERITY_PROBLEM)]
    assert texts(lines, "Missing")[:2] == ["A2 · Tier 1 · new", "B1 · Tier 2 · 2 audits running"]
    assert logic.since_audit_line(rich(change=logic.AuditChange(date(2026, 9, 16), date(2026, 9, 23))))[0] == \
        "Since the audit on Wed 16 Sep: no change"


def test_red_tiles_move_up_and_before_always_leads():
    tiles = logic.store_tiles(rich())
    order = sorted(tiles, key=lambda t: t["Tile Order"])
    assert [t["Section"] for t in order] == ["Before", "Priorities", "LastVisit", "KPIs", "Missing", "Talk",
                                              "Distribution", "Activations", "Offers"]
    assert sorted(t["Tile Order"] for t in tiles) == list(range(1, len(logic.SECTIONS) + 1))


def test_route_kpis_add_up_over_the_route():
    a = rich()
    b = rich(key="LR0002", badge="Bannerj", history=history(space=[logic.SpaceReading(AS_OF, 30, 100)], features=[]))
    route = logic.route_kpis([a, b])
    assert route.tier == {1: (2, 4), 2: (2, 4)}
    assert route.space == (32.0, 264.0)
    assert (route.relays, route.whs_stores) == (1, 1)


def test_lines_are_in_tile_then_line_order_with_unique_positions():
    lines = logic.brief_lines(rich(), route=ROUTE)
    keys = [(line["Section Order"], line["Line Order"]) for line in lines]
    assert keys == sorted(keys) and len(set(keys)) == len(keys)
    assert all(set(line) == {"StoreKey", "Section", "Section Order", "Line Order", "Text", "Severity", "Rule", "Link"}
               for line in lines)
