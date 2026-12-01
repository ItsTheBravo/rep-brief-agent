"""Guards on the generated PBIR report (run `node tools/build_report.js` first, with no verification flags).

Page 1 shows one store at a time as tiles. Each check pins something found while verifying in Power BI Desktop:
- the store dropdown forces a single store (the page opens on the next visit) and lists the stores in scope;
- each tile is a card (title, headline, caption, red bar) over a table of its lines, filtered to its section;
- tiles cannot grow with their content, so phone heights fit every store in the data (Missing: 95% of stores);
- tapping a tile or a line must not filter the other tiles.
Pages 2 and 3 are the pilot tracking page and the KPI dictionary.
"""
import json
import math
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "Client_Rep_Brief.Report"
DEFINITION = REPORT / "definition"
BRIEF_PAGE = "043529c5919247249bd4"
PHONE_WIDTH = 324
SECTIONS = list(pd.read_csv(ROOT / "data" / "Section.csv").sort_values("Section Order")["Section"])
FONT = Path(r"C:\Windows\Fonts\segoeui.ttf")
# Row metrics measured in Desktop's phone preview at 9pt: 23 px for a row with a red dot, 20 px without,
# 16 px for each extra wrapped line. Card, header band and bottom padding take the rest of the tile.
PHONE_DOT_ROW, PHONE_ROW, PHONE_WRAP, PHONE_BAND, PHONE_BOTTOM = 23, 20, 16, 14, 6
COVER = {"Missing": 0.95}


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _literal(prop):
    return prop["expr"]["Literal"]["Value"]


def _read(folder):
    mobile = folder / "mobile.json"
    return {"folder": folder, "visual": _load(folder / "visual.json"), "mobile": _load(mobile) if mobile.exists() else None}


@pytest.fixture(scope="module")
def visuals():
    return [_read(folder) for folder in sorted((DEFINITION / "pages" / BRIEF_PAGE / "visuals").glob("*"))]


@pytest.fixture(scope="module")
def pages():
    meta = _load(DEFINITION / "pages" / "pages.json")
    out = {}
    for page_id in meta["pageOrder"]:
        page = _load(DEFINITION / "pages" / page_id / "page.json")
        out[page["displayName"]] = [_read(f) for f in sorted((DEFINITION / "pages" / page_id / "visuals").glob("*"))]
    return meta, out


def _section_of(item):
    filters = item["visual"].get("filterConfig", {}).get("filters", [])
    for flt in filters:
        if flt["field"].get("Column", {}).get("Property") == "Section":
            return flt["filter"]["Where"][0]["Condition"]["In"]["Values"][0][0]["Literal"]["Value"].strip("'")
    return None


def _of_type(visuals, visual_type):
    return [v for v in visuals if v["visual"]["visual"]["visualType"] == visual_type]


def _slicer(visuals, entity):
    return next(v for v in _of_type(visuals, "slicer")
                if v["visual"]["visual"]["query"]["queryState"]["Values"]["projections"][0]["queryRef"].startswith(entity + "."))


def test_report_has_the_three_pages_in_order(pages):
    meta, by_name = pages
    assert list(by_name) == ["Store brief", "Pilot tracking", "KPI dictionary"]
    assert meta["activePageName"] == BRIEF_PAGE


def test_page_has_the_tile_layout(visuals):
    types = sorted(v["visual"]["visual"]["visualType"] for v in visuals)
    assert types.count("cardVisual") == len(SECTIONS) + 3  # subtitle, store header, one per tile, footer
    assert types.count("tableEx") == len(SECTIONS) - 1     # every tile except Offers lists lines
    assert types.count("slicer") == 2 and types.count("textbox") == 1
    assert not _of_type(visuals, "pivotTable"), "the old matrix is gone"


def test_store_dropdown_forces_one_store_lists_the_stores_in_scope_and_saves_no_pick(visuals):
    item = _slicer(visuals, "Store")
    slicer = item["visual"]["visual"]
    selection = slicer["objects"]["selection"][0]["properties"]
    assert _literal(selection["strictSingleSelect"]) == "true"
    assert _literal(slicer["objects"]["data"][0]["properties"]["mode"]) == "'Dropdown'"
    assert "filter" not in slicer["objects"]["general"][0]["properties"], \
        "a saved pick is for verification only; the shipped report opens on the next visit"
    scope = [f for f in item["visual"]["filterConfig"]["filters"] if "Measure" in f["field"]]
    assert [f["field"]["Measure"]["Property"] for f in scope] == ["Store In Scope"]
    assert scope[0]["isHiddenInViewMode"] and scope[0]["isLockedInViewMode"]
    report = _load(DEFINITION / "report.json")
    assert report["settings"]["isPersistentUserStateDisabled"] is True, "viewers' last store must not be remembered"


def test_scope_slicer_offers_my_stores_or_all_pilot_stores(visuals):
    slicer = _slicer(visuals, "Scope")["visual"]["visual"]
    assert slicer["query"]["queryState"]["Values"]["projections"][0]["queryRef"] == "Scope.Scope"
    assert _literal(slicer["objects"]["selection"][0]["properties"]["strictSingleSelect"]) == "true"


def test_line_tables_never_merge_several_stores(visuals):
    for table in _of_type(visuals, "tableEx"):
        guards = [f for f in table["visual"]["filterConfig"]["filters"] if "Measure" in f["field"]]
        assert len(guards) == 1 and guards[0]["field"]["Measure"]["Property"] == "Store Picked"
        comparison = guards[0]["filter"]["Where"][0]["Condition"]["Comparison"]
        assert comparison["ComparisonKind"] == 1 and comparison["Right"]["Literal"]["Value"] == "0D"
        assert guards[0]["isHiddenInViewMode"] and guards[0]["isLockedInViewMode"]


def test_every_tile_card_shows_title_headline_caption_and_red_bar(visuals):
    cards = {_section_of(v): v for v in _of_type(visuals, "cardVisual") if _section_of(v)}
    assert sorted(cards) == sorted(SECTIONS)
    titles = pd.read_csv(ROOT / "data" / "Section.csv").set_index("Section")["Title"]
    for section, item in cards.items():
        visual = item["visual"]["visual"]
        assert visual["query"]["queryState"]["Data"]["projections"][0]["queryRef"] == "Tile.Tile Headline"
        objects = visual["objects"]
        assert _literal(objects["label"][0]["properties"]["text"]) == f"'{titles[section].upper()}'"
        assert objects["referenceLabel"][1]["properties"]["value"]["expr"]["Measure"]["Property"] == "Tile Caption"
        rule = objects["accentBar"][0]["properties"]["color"]["solid"]["color"]["expr"]["Conditional"]
        assert rule["Cases"][0]["Condition"]["Comparison"]["Left"]["Measure"]["Property"] == "Tile Severity"
        assert rule["Cases"][0]["Value"]["Literal"]["Value"] == "'#DC3232'"
        assert _literal(objects["divider"][0]["properties"]["show"]) == "false"
        flt = item["visual"]["filterConfig"]["filters"][0]
        assert flt["isHiddenInViewMode"] and flt["isLockedInViewMode"]


def test_line_tables_are_sorted_flagged_and_sit_under_their_card(visuals):
    tables = {_section_of(v): v for v in _of_type(visuals, "tableEx")}
    cards = {_section_of(v): v for v in _of_type(visuals, "cardVisual") if _section_of(v)}
    assert sorted(tables) == sorted(set(SECTIONS) - {"Offers"})
    for section, item in tables.items():
        visual = item["visual"]["visual"]
        refs = [p["queryRef"] for p in visual["query"]["queryState"]["Values"]["projections"]]
        expected = ["Brief Line.Line Order", "Brief Line.Line Text"] + (["Brief Line.Link"] if section == "LastVisit" else [])
        assert refs == expected
        sort = visual["query"]["sortDefinition"]["sort"][0]
        assert sort["field"]["Column"]["Property"] == "Line Order" and sort["direction"] == "Ascending"
        icon = next(v["properties"]["icon"] for v in visual["objects"]["values"] if "icon" in v.get("properties", {}))
        assert _literal(icon["layout"]) == "'IconOnly'"
        case = icon["value"]["expr"]["Conditional"]["Cases"][0]
        assert case["Condition"]["Comparison"]["Left"]["Measure"]["Property"] == "Line Severity"
        card = cards[section]
        for layout, table_pos, card_pos, vco in [
            ("desktop", item["visual"]["position"], card["visual"]["position"], visual["visualContainerObjects"]),
            ("phone", item["mobile"]["position"], card["mobile"]["position"], item["mobile"]["visualContainerObjects"]),
        ]:
            assert (card_pos["x"], card_pos["y"], card_pos["width"]) == (table_pos["x"], table_pos["y"], table_pos["width"]), layout
            assert card_pos["z"] > table_pos["z"], layout
            assert float(_literal(vco["padding"][0]["properties"]["top"]).rstrip("D")) == card_pos["height"], layout


def test_last_visit_photos_show_as_a_link_icon(visuals):
    table = next(v for v in _of_type(visuals, "tableEx") if _section_of(v) == "LastVisit")
    base = table["visual"]["visual"]["objects"]["values"][0]["properties"]
    assert _literal(base["urlIcon"]) == "true"


def test_desktop_tiles_never_overlap(visuals):
    boxes = [v["visual"]["position"] for v in visuals
             if v["visual"]["visual"]["visualType"] == "tableEx" or (v["visual"]["visual"]["visualType"] == "cardVisual"
                                                                     and _section_of(v) == "Offers")]
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            apart = (a["x"] + a["width"] <= b["x"] or b["x"] + b["width"] <= a["x"] or
                     a["y"] + a["height"] <= b["y"] or b["y"] + b["height"] <= a["y"])
            assert apart, f"tiles overlap at {a} and {b}"


def test_phone_layout_stacks_every_visual_in_tile_order(visuals):
    assert all(v["mobile"] for v in visuals), "every visual on the store page needs a phone position"
    for v in visuals:
        pos = v["mobile"]["position"]
        assert pos["x"] >= 0 and pos["x"] + pos["width"] <= PHONE_WIDTH
    tops = {_section_of(v): v["mobile"]["position"]["y"] for v in _of_type(visuals, "cardVisual") if _section_of(v)}
    assert sorted(tops, key=tops.get) == SECTIONS
    blocks = sorted({(v["mobile"]["position"]["y"], v["mobile"]["position"]["height"]) for v in visuals
                     if v["visual"]["visual"]["visualType"] != "cardVisual" or not _section_of(v)
                     or _section_of(v) == "Offers"})
    for (y1, h1), (y2, _) in zip(blocks, blocks[1:]):
        assert y1 + h1 <= y2, f"phone visuals overlap at y={y2}"


def test_phone_tiles_fit_the_stores_in_the_data(visuals):
    pytest.importorskip("PIL")
    if not FONT.exists():
        pytest.skip("Segoe UI not installed")
    from PIL import ImageFont

    font = ImageFont.truetype(str(FONT), 12)  # 9pt at 96 dpi
    tables = {_section_of(v): v for v in _of_type(visuals, "tableEx")}
    lines = pd.read_csv(ROOT / "data" / "BriefLine.csv", keep_default_na=False, na_values=[""])

    def wrapped(text, width):
        count, current = 1, ""
        for word in text.split(" "):
            trial = (current + " " + word).strip()
            if font.getlength(trial) <= width:
                current = trial
            else:
                count, current = count + 1, word
        return count

    for section, item in tables.items():
        widths = {w["selector"]["metadata"]: float(_literal(w["properties"]["value"]).rstrip("D"))
                  for w in item["mobile"]["objects"]["columnWidth"]}
        text_width = widths["Brief Line.Line Text"] - 12  # cell padding
        mine = lines[lines["Section"] == section]
        need = mine.assign(px=[(PHONE_DOT_ROW if s == 2 else PHONE_ROW) + (wrapped(t, text_width) - 1) * PHONE_WRAP
                               for t, s in zip(mine["Text"], mine["Severity"])]).groupby("StoreKey")["px"].sum()
        pos = item["mobile"]["position"]
        top = float(_literal(item["mobile"]["visualContainerObjects"]["padding"][0]["properties"]["top"]).rstrip("D"))
        room = pos["height"] - top - PHONE_BAND - PHONE_BOTTOM
        share = COVER.get(section, 1.0)
        fits = (need <= room).mean()
        assert fits >= share, f"{section}: {fits:.1%} of stores fit in {room} px (needs {share:.0%}); worst {need.idxmax()} {need.max()} px"
        if share < 1:
            assert need.sort_values().iloc[math.ceil(share * len(need)) - 1] <= room


def test_tapping_a_tile_or_line_never_filters_other_tiles(visuals):
    page = _load(DEFINITION / "pages" / BRIEF_PAGE / "page.json")
    names = {v["visual"]["name"] for v in visuals}
    sources = {v["visual"]["name"] for v in visuals if v["visual"]["visual"]["visualType"] in ("cardVisual", "tableEx")}
    pairs = {(i["source"], i["target"]) for i in page["visualInteractions"] if i["type"] == "NoFilter"}
    for source in sources:
        assert {(source, target) for target in names - {source}} <= pairs


def test_tab_order_reads_each_tile_card_before_its_lines(visuals):
    cards = {_section_of(v): v for v in _of_type(visuals, "cardVisual") if _section_of(v)}
    tabs = sorted(v["visual"]["position"]["tabOrder"] for v in visuals)
    assert len(set(tabs)) == len(tabs), "tab orders must be unique"
    for table in _of_type(visuals, "tableEx"):
        card = cards[_section_of(table)]
        assert card["visual"]["position"]["tabOrder"] < table["visual"]["position"]["tabOrder"]
        assert card["mobile"]["position"]["tabOrder"] < table["mobile"]["position"]["tabOrder"]


def test_tracking_page_shows_the_baseline_and_the_pilot_measures(pages):
    _, by_name = pages
    visuals = by_name["Pilot tracking"]
    tables = sorted(_of_type(visuals, "tableEx"), key=lambda t: t["visual"]["position"]["y"])
    refs = [[p["queryRef"] for p in t["visual"]["visual"]["query"]["queryState"]["Values"]["projections"]] for t in tables]
    assert refs[0][0] == "Tracking Baseline.SM" and "Tracking Baseline.Gap Closure" in refs[0] and "SM Directory.Login Status" in refs[0]
    # Pilot against the comparison group, one row per SM, pilot first.
    assert refs[1][:2] == ["Tracking Weekly.Group", "Tracking Weekly.SM"] and "Tracking Weekly.Change" in refs[1]
    sort = tables[1]["visual"]["visual"]["query"]["sortDefinition"]["sort"][0]
    assert (sort["field"]["Column"]["Property"], sort["direction"]) == ("Group", "Descending")
    card = _of_type(visuals, "cardVisual")
    measures = [[p["field"]["Measure"]["Property"] for p in c["visual"]["visual"]["query"]["queryState"]["Data"]["projections"]]
                for c in sorted(card, key=lambda c: c["visual"]["position"]["y"])]
    assert measures == [["Pilot Stores", "Calls Planned In Window", "Call Completion", "Tier 1 Share", "Gap Closure Rate",
                         "Pilot Space Share"],
                        ["Questions Asked", "Answered Straight Away", "Not Understood", "Briefs Opened", "Outcomes Logged",
                         "Looks Wrong Reports"],
                        ["Pilot Tier 1 Change", "Comparison Tier 1 Change", "Pilot Lead", "Pilot Gaps Closed",
                         "Comparison Gaps Closed"]]
    assert all(v["mobile"] is None for v in visuals), "tracking is a desktop page"


def test_kpi_dictionary_page_lists_bonus_kpis_first(pages):
    _, by_name = pages
    table = _of_type(by_name["KPI dictionary"], "tableEx")[0]["visual"]["visual"]
    refs = [p["queryRef"] for p in table["query"]["queryState"]["Values"]["projections"]]
    assert refs[0] == "KPI Dictionary.KPI"
    assert table["query"]["sortDefinition"]["sort"][0]["field"]["Column"]["Property"] == "KPI"
    model = (ROOT / "Client_Rep_Brief.SemanticModel" / "definition" / "tables" / "KPI Dictionary.tmdl").read_text(encoding="utf-8")
    assert "sortByColumn: Order" in model


def test_registered_theme_file_exists():
    report = _load(DEFINITION / "report.json")
    name = report["themeCollection"]["customTheme"]["name"]
    assert (REPORT / "StaticResources" / "RegisteredResources" / name).is_file()


def test_open_log_is_not_related_to_store():
    # A question that matched no store has a blank store key. Related to Store, those rows would add a (Blank) member
    # to the store list, and the single-select store dropdown would open on it.
    relationships = (ROOT / "Client_Rep_Brief.SemanticModel" / "definition" / "relationships.tmdl").read_text(encoding="utf-8")
    assert "'Open Log'" not in relationships
    assert "'Outcome Log'.'Store Key'" in relationships   # every outcome is logged against a store
