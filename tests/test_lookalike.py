"""The Power App look-alike carries the extract unchanged, works offline, and its lookup gives exactly the Python
answers (tools/store_lookup.py) for every golden phrase."""
import csv
import json
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

import agent_replies as replies
import build_lookalike
import rep_brief_logic as logic
import store_lookup as lookup

ROOT = Path(__file__).resolve().parents[1]


def _block(html: str, name: str):
    match = re.search(rf'<script type="application/json" id="{name}">(.*?)</script>', html, re.S)
    assert match, f"embedded {name} block not found"
    return json.loads(match.group(1).replace("<\\/", "</"))


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return build_lookalike.build(output_path=tmp_path_factory.mktemp("lookalike") / "lookalike.html")


@pytest.fixture(scope="module")
def brief():
    return json.loads(build_lookalike.BRIEF.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def tables(brief):
    stores = {s["key"]: {"Store Name": s["name"], "SM": s["sm"], "Route Sort": s["route_sort"]} for s in brief["stores"]}
    found = brief["lookup"]
    return lookup.LookupTables(stores, found["aliases"], found["intents"], found["word_map"])


@pytest.fixture(scope="module")
def golden():
    with (ROOT / "agent_kit" / "golden_phrases.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_lookalike_embeds_brief_json_unchanged(built, brief):
    html = built.read_text(encoding="utf-8")
    assert _block(html, "brief-data") == brief
    assert build_lookalike.PLACEHOLDER not in html and build_lookalike.UI_PLACEHOLDER not in html


def test_shared_rules_come_from_the_python_modules(built):
    ui = _block(built.read_text(encoding="utf-8"), "ui-data")
    assert ui["reply_titles"] == lookup.REPLY_TITLES and ui["ask_phrases"] == lookup.ASK_PHRASES
    assert ui["replies"] == lookup.REPLIES and ui["max_candidates"] == lookup.MAX_CANDIDATES
    assert ui["no_store_sections"] == sorted(lookup.NO_STORE_SECTIONS)
    assert (ui["no_store_status"], ui["store_section_for"], ui["route_fallback"]) == \
        (lookup.NO_STORE_STATUS, lookup.STORE_SECTION_FOR, lookup.ROUTE_FALLBACK)
    assert ui["day_words"] == list(lookup.DAY_WORDS) and ui["max_gap_calls"] == lookup.MAX_GAP_CALLS
    assert ui["fixed"] == replies.fixed_replies() and ui["scorecard_note"] == replies.SCORECARD_NOTE
    assert ui["follow_up_words"] == sorted(lookup.FOLLOW_UP_WORDS)
    assert ui["outcomes"] == list(logic.OUTCOME_CHOICES) and ui["info_rules"] == sorted(logic.INFO_RULES)
    assert ui["outcome_sections"] == list(logic.OUTCOME_SECTIONS) and ui["looks_wrong"] == logic.LOOKS_WRONG
    assert ui["outcome_columns"] == build_lookalike.log_columns("OutcomeLog.template.csv")
    assert ui["open_columns"] == build_lookalike.log_columns("OpenLog.template.csv")
    assert ui["chains"] == [[chain, lookup.CHAIN_NAMES[chain]] for chain in lookup.CHAINS]
    assert ui["pick_words"] == lookup.PICK_WORDS and ui["pick_filler"] == sorted(lookup.PICK_FILLER)


def test_lookalike_has_no_external_resources(built):
    template = build_lookalike.TEMPLATE.read_text(encoding="utf-8")
    assert "<link" not in template and "@import" not in template and "<script src" not in template
    assert not re.search(r'(src|href)\s*=\s*"(https?:)?//', built.read_text(encoding="utf-8"))


def test_script_closing_tags_in_data_are_escaped():
    payload = build_lookalike.embed_payload({"text": "a </script> b"})
    assert "</script>" not in payload
    assert json.loads(payload.replace("<\\/", "</")) == {"text": "a </script> b"}


@pytest.fixture(scope="module")
def browser_page(built):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="msedge", headless=True)
        except Exception as exc:  # noqa: BLE001 - no Edge on this machine
            pytest.skip(f"Edge not available: {exc}")
        page = browser.new_page(viewport={"width": 390, "height": 844})
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(built.as_uri())
        page.wait_for_selector(".msg.app")
        yield page, errors
        browser.close()


def ask(page, text):
    page.fill("#ask-input", text)
    page.press("#ask-input", "Enter")
    return page.locator(".msg.app").last


def test_js_lookup_matches_python_for_every_golden_phrase(browser_page, brief, tables, golden):
    page, _ = browser_page
    cases = [(row["Phrase"], row["Viewer SM"], row["Last Store"], row["Last Candidates"].split("|") if row["Last Candidates"]
              else [], row["Last Section"]) for row in golden]
    # Town and chain phrases again as every SM, so "own route first" and "own stores there" are checked for each.
    cases += [(row["Phrase"], sm["sm"], "", [], "") for row in golden
              if row["Expected Status"] in ("candidates", "otherchain", "nochain") for sm in brief["sms"]]
    listed = [s["key"] for s in brief["stores"][:3]]
    cases += [(text, "", "", listed, section) for text in ("2", "the second one", "3 offers", "one", "6", "2 3", "LR 9999 2")
              for section in ("Missing", "Route", "")]
    cases += [("D’Arcy’s  Bannerc,, LUST!", "", "", [], ""), ("lr1621", "", "", [], ""),
              ("LR 9999 help", "", "", [], ""), ("Café Rush today", "", "", [], ""), ("", "", "", [], ""),
              ("and the KPIs?", "", brief["stores"][5]["key"], [], "")]
    got = page.evaluate("cases => cases.map(([t, v, l, c, s]) => RepBrief.resolve(t, v, l, c, s))", cases)
    mismatches = []
    for (text, viewer, last, listed, section), js in zip(cases, got):
        want = lookup.resolve(text, tables, viewer, last, listed, section)
        place = want.matched if want.status in ("otherchain", "nochain") else ""
        if (js["status"], js["store"], tuple(js["candidates"]), js["section"], js["day"], js["chain"], js["place"]) != \
                (want.status, want.store, want.candidates, want.section, want.day, want.chain, place):
            mismatches.append(f"{text!r} as {viewer or 'nobody'} after {last or listed or 'nothing'}: JS {js}, Python {want}")
    assert len(cases) > len(golden)
    assert not mismatches, f"{len(mismatches)} of {len(cases)} differ:\n" + "\n".join(mismatches[:20])
    prepared = page.evaluate("texts => texts.map(t => RepBrief.prepared(t))", [c[0] for c in cases[-6:]])
    assert prepared == [lookup.prepared(c[0], tables.word_map) for c in cases[-6:]]


def test_js_route_helpers_match_python_for_every_sm_and_day(browser_page, brief):
    from datetime import date
    page, _ = browser_page
    days = sorted({call["date"] for call in brief["route"]}) + ["2026-01-01", "2099-12-31"]
    gaps = {s["key"]: len(s.get("tier1_missing") or []) for s in brief["stores"]}
    cases = []
    for sm in brief["sms"]:
        calls = [{"key": c["key"], "date": c["date"], "order": int(c["order"])} for c in brief["route"] if c["sm"] == sm["sm"]]
        cases += [(calls, last, day) for day in days for last in ("", *(c["key"] for c in calls[:3]))]
    got = page.evaluate("([cases, gaps]) => cases.map(([calls, last, day]) => "
                        "[RepBrief.nextCall(calls, last, day), RepBrief.gapCalls(calls, gaps, day)])", [cases, gaps])
    for (calls, last, day), (js_next, js_gaps) in zip(cases, got):
        want = lookup.next_call(calls, last, day)
        assert (js_next and tuple(js_next)) == (want and (want[0], want[1], want[2])), (last, day)
        assert js_gaps == lookup.gap_calls(calls, gaps, day), day
    words = list(lookup.DAY_WORDS)
    for today in ("2026-10-26", "2026-10-27", "2026-11-01"):
        js = page.evaluate("([words, today]) => words.map(w => RepBrief.dayDate(w, today))", [words, today])
        assert js == [lookup.day_date(w, date.fromisoformat(today)).isoformat() for w in words], today


def test_opener_greets_the_rep_with_todays_first_call(browser_page, brief):
    page, _ = browser_page
    alex = next(s for s in brief["sms"] if s["sm"] == "Alex Archer")
    today = brief["build"]["Window Start"]
    calls = sorted((r for r in brief["route"] if r["sm"] == alex["sm"] and r["date"] == today), key=lambda r: r["order"])
    opener = page.locator(".msg.app").first
    assert opener.locator(".reply-line").inner_text() == "Hi Alex"
    first = next(s for s in brief["stores"] if s["key"] == calls[0]["key"])
    assert f"{len(calls)} calls planned." in opener.inner_text()
    assert f"First call: {first['name']} ({first['key']})" in opener.inner_text()
    before = next(t for t in first["tiles"] if t["section"] == "Before")
    assert opener.locator(".line").all_inner_texts() == [line["text"] for line in before["lines"]]
    assert page.locator("#store-picker option").count() == alex["stores"] + 1
    page.select_option("#scope", "All pilot stores")
    assert page.locator("#store-picker option").count() == len(brief["stores"]) + 1
    page.select_option("#scope", "My stores")


def test_banner_rush_says_there_is_none_then_opens_the_pick(browser_page, brief, tables):
    # no Bannern in Rush, so the rep's own Rush stores to pick from, by tap or by number.
    page, _ = browser_page
    want = lookup.resolve("I'm in Bannern Rush, what is my distribution", tables, "Alex Archer")
    reply = ask(page, "I'm in Bannern Rush, what is my distribution")
    assert reply.locator(".reply-line").inner_text() == lookup.reply_line(want.status, chain=want.chain, place=want.matched)
    assert want.status == "otherchain" and "Did you mean one of these? I won't guess:" in reply.inner_text()
    names = {s["key"]: s["name"] for s in brief["stores"]}
    shown = reply.locator(".call strong").all_inner_texts()
    assert shown == [f"{names[k]} ({k})" for k in want.candidates]
    reply.locator(".call").first.click()
    opened = page.locator(".msg.app").last
    key = want.candidates[0]
    assert opened.locator(".reply-line").inner_text() == lookup.reply_line("store", key, names[key], "Distribution")
    assert opened.locator(".tile").evaluate_all("ts => ts.map(t => t.dataset.section)") == ["Store", "Distribution"]
    ask(page, "I'm in Bannern Rush, what is my distribution")
    second = want.candidates[1]
    assert ask(page, "2").locator(".reply-line").inner_text() == lookup.reply_line("store", second, names[second], "Distribution")
    assert ask(page, "2").locator(".reply-line").inner_text() == lookup.REPLIES["none"]   # the list lasts one question
    lusk = lookup.resolve("I'm in Lusk", tables, "Alex Archer")
    assert ask(page, "I'm in Lusk").locator(".reply-line").inner_text() == lookup.REPLIES["candidates"]
    first = lusk.candidates[0]
    assert ask(page, "the first one").locator(".reply-line").inner_text() == lookup.reply_line("store", first, names[first], "Brief")


def test_full_brief_shows_every_tile_in_the_stores_own_order(browser_page, brief):
    page, _ = browser_page
    lusk = next(s for s in brief["stores"] if s["name"] == "Bannerc Lusk")
    tiles = sorted(lusk["tiles"], key=lambda t: t["order"])
    reply = ask(page, "I'm at Bannerc Lusk, what do I need to know?")
    assert reply.locator(".reply-line").inner_text() == f"Bannerc Lusk ({lusk['key']}) · Full brief"
    assert reply.locator(".tile").evaluate_all("ts => ts.map(t => t.dataset.section)") == \
        ["Store", *[t["section"] for t in tiles]]
    assert reply.locator(".tile-headline").all_inner_texts()[1:] == [t["headline"] for t in tiles]
    assert reply.locator(".tile.alert").count() == sum(t["severity"] == 2 for t in tiles)
    lines = reply.locator(".tile .line").evaluate_all("ls => ls.map(l => l.childNodes[0].textContent)")
    assert lines == [line["text"] for t in tiles for line in t["lines"]]
    loggable = sum(logic.can_log_outcome(t["section"], line["rule"]) for t in tiles for line in t["lines"])
    assert reply.locator(".log-outcome").count() == loggable
    assert reply.locator(".line a").count() == sum(bool(line["link"]) for t in tiles for line in t["lines"])


def test_a_follow_up_question_stays_on_the_open_store(browser_page, brief):
    page, _ = browser_page
    lusk = next(s for s in brief["stores"] if s["name"] == "Bannerc Lusk")
    ask(page, "I'm at Bannerc Lusk")
    reply = ask(page, "and what's missing?")
    assert reply.locator(".reply-line").inner_text() == f"Bannerc Lusk ({lusk['key']}) · Missing SKUs"
    assert ask(page, "Bannern Atlantis, what's missing?").locator(".reply-line").inner_text() == lookup.REPLIES["none"]


def test_logging_an_outcome_writes_the_outcome_log_columns(browser_page, brief):
    page, _ = browser_page
    alex = next(s for s in brief["sms"] if s["sm"] == "Alex Archer")
    store = next(s for s in brief["stores"] if s["sm"] == alex["sm"]
                 and any(t["section"] == "Priorities" and t["lines"] for t in s["tiles"]))
    line = next(t for t in store["tiles"] if t["section"] == "Priorities")["lines"][0]
    reply = ask(page, f"{store['key']} what are my priorities")
    first = reply.locator(".tile[data-section=Priorities] .line").first
    first.locator(".log-outcome").click()
    assert first.locator(".save").is_disabled()
    first.locator(".outcome .chip", has_text="Agreed").click()
    first.locator("input[aria-label=Note]").fill("Manager to order Monday")
    first.locator(".save").click()
    agreed_by = date.fromisoformat(brief["build"]["Window Start"]) + timedelta(days=7)   # the editor's default: a week on
    assert first.locator(".logged").inner_text() == \
        f"Logged: Agreed by {agreed_by:%a} {agreed_by.day} {agreed_by:%b} · Manager to order Monday"
    row = page.evaluate("JSON.parse(localStorage.getItem('repbrief.v2.outcomes')).pop()")
    assert list(row) == build_lookalike.log_columns("OutcomeLog.template.csv")
    assert row["Outcome"] == "Agreed" and row["Agreed By"] == agreed_by.isoformat() and row["Note"] == "Manager to order Monday"
    assert (row["StoreKey"], row["Store Name"], row["Section"], row["Rule"], row["Line Text"]) == \
        (store["key"], store["name"], "Priorities", line["rule"], line["text"])
    assert (row["Login"], row["SM"], row["Visit Date"], row["Build"]) == \
        (alex["login"], alex["sm"], brief["build"]["Window Start"], brief["build"]["Built At"])
    reply.locator(".tile[data-section=Priorities] .looks-wrong").click()
    wrong = page.evaluate("JSON.parse(localStorage.getItem('repbrief.v2.outcomes')).pop()")
    assert wrong["Outcome"] == logic.LOOKS_WRONG and wrong["Section"] == "Priorities"
    again = ask(page, f"{store['key']} what are my priorities")
    assert "Your log here: 1 outcome" in again.locator(".tile.store").inner_text()
    assert again.locator(".tile[data-section=Priorities] .line").first.locator(".logged").count() == 1


def test_every_ask_is_logged_with_the_open_log_columns(browser_page):
    page, _ = browser_page
    ask(page, "hello there")
    rows = page.evaluate("JSON.parse(localStorage.getItem('repbrief.v2.opens'))")
    assert all(list(row) == build_lookalike.log_columns("OpenLog.template.csv") for row in rows)
    assert {row["Resolved"] for row in rows} >= {"store", "candidates", "otherchain", "none"}
    assert {row["Source"] for row in rows} >= {"ask", "chip"}
    assert rows[-1]["Query"] == "hello there" and rows[-1]["StoreKey"] == ""


def test_someone_outside_the_directory_sees_every_store(browser_page, brief):
    page, _ = browser_page
    page.select_option("#viewer", "Someone not in the SM directory")
    assert "not in the SM directory" in page.locator(".msg.app").first.inner_text()
    assert page.locator("#store-picker option").count() == len(brief["stores"]) + 1
    reply = ask(page, "my calls today")
    assert reply.locator(".reply-line").inner_text() == lookup.REPLIES["route"]
    page.select_option("#viewer", "Alex Archer")


def test_no_page_errors(browser_page):
    _, errors = browser_page
    assert not errors
