"""The morning Teams cards: tools/teams_card.py and the built data/cards/*.json files that the flow in
teams_card/FLOW_GUIDE.md posts.

Every built card is checked against the official Adaptive Card schema (tests/fixtures/adaptive-card.schema.json,
downloaded from https://adaptivecards.io/schemas/adaptive-card.json), the Teams message size limit, the card version,
the route (one card per SM with calls, right number of rows) and the colour palette. The Parse JSON schema used by
the flow is checked against every file and against the copy in FLOW_GUIDE.md, and morning_card/day_cards are
unit-tested with small synthetic inputs.

Quirks in the official schema, handled here rather than skipped:
* Its "$schema" is "https://json-schema.org/draft-06/schema#". jsonschema only knows the http:// form, so
  validator_for() would fall back to the latest draft with a warning. We pin Draft6Validator and check the schema
  against the draft-06 metaschema.
* The root uses the draft-04 keyword "id", which draft 6 ignores. We register the document under that URL and check
  that every "$ref" resolves (all of them are local "#/definitions/...").
* Each enum is {"anyOf": [{"enum": [...]}, {"pattern": "^(a)|(b)|...|(z)$"}]}. The ^ and $ only anchor the first and
  last alternatives, so a value such as "Goodish" passes. Cards are also validated against a copy in which each
  pattern is rebuilt as a case-insensitive full match of its own enum list.
* jsonschema does not check the "uri-reference" format without extra packages, so Action.OpenUrl urls are checked
  by hand.
"""
from __future__ import annotations

import csv
import json
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from jsonschema import Draft4Validator, Draft6Validator
from referencing import Registry
from referencing.jsonschema import DRAFT6

import teams_card

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SCHEMA_PATH = ROOT / "tests" / "fixtures" / "adaptive-card.schema.json"
PARSE_SCHEMA_PATH = ROOT / "teams_card" / "flow_parse_schema.json"
TEAMS_MESSAGE_LIMIT = 28_000  # bytes; the Teams connector caps a posted message at about 28 KB
PALETTE = {"Attention", "Default", "Good"}
DOT = "\u00b7"
MORE_SUFFIX = "more in the app"


def read_csv(name: str) -> list[dict]:
    with open(DATA / name, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


DAY_FILES = {path.stem: json.loads(path.read_text(encoding="utf-8"))
             for path in sorted((DATA / "cards").glob("*.json"))}
CARDS = [pytest.param(entry, id=f"{day}-{entry['sm']}") for day, doc in DAY_FILES.items() for entry in doc["cards"]]


def walk(node):
    """Every dict in a card, depth first."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value)


def call_rows(card: dict) -> list[dict]:
    return [element for element in card["body"] if element["type"] == "ColumnSet"]


def anchored(node):
    """Copy of the schema with each loosely anchored enum pattern rebuilt as a case-insensitive full match."""
    if isinstance(node, list):
        return [anchored(value) for value in node]
    if not isinstance(node, dict):
        return node
    out = {key: anchored(value) for key, value in node.items()}
    options = out.get("anyOf")
    if (isinstance(options, list) and len(options) == 2 and set(options[0]) == {"enum"}
            and set(options[1]) == {"pattern"}):
        words = "|".join(re.escape(word) for word in options[0]["enum"])
        out["anyOf"] = [options[0], {"pattern": f"^(?i:{words})$"}]
    return out


def registry_for(schema: dict) -> Registry:
    # Draft 6 reads "$id", not the draft-04 "id" this schema uses, so register the document under its URL ourselves.
    return Registry().with_resource(schema["id"], DRAFT6.create_resource(schema))


def draft6_validator(schema: dict) -> Draft6Validator:
    return Draft6Validator({"$ref": schema["id"]}, registry=registry_for(schema))


def schema_errors(validator: Draft6Validator, card: dict) -> list[str]:
    return [f"{'/'.join(map(str, error.absolute_path)) or '(card)'}: {error.message[:300]}"
            for error in validator.iter_errors(card)]


@pytest.fixture(scope="module")
def official_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def validators(official_schema) -> dict[str, Draft6Validator]:
    return {"official": draft6_validator(official_schema),
            "official, enums anchored": draft6_validator(anchored(official_schema))}


@pytest.fixture(scope="module")
def route() -> list[dict]:
    return read_csv("Route.csv")


@pytest.fixture(scope="module")
def logins() -> dict[str, str]:
    return {row["SM"]: row["Login"] for row in read_csv("SMDirectory.csv")}


# --- the official schema itself -------------------------------------------------------------------------------------

def test_official_schema_is_draft6_and_every_ref_resolves(official_schema):
    assert official_schema["$schema"].rstrip("#").endswith("json-schema.org/draft-06/schema")
    Draft6Validator.check_schema(official_schema)
    resolver = registry_for(official_schema).resolver(base_uri=official_schema["id"])
    refs = {node["$ref"] for node in walk(official_schema) if isinstance(node.get("$ref"), str)}
    assert refs and all(ref.startswith("#/definitions/") for ref in refs)
    for ref in sorted(refs):
        resolver.lookup(ref)  # raises if the ref dangles
    loose = [name for name, node in official_schema["definitions"].items()
             if node.get("anyOf") and any("pattern" in option for option in node["anyOf"])]
    assert "Colors" in loose  # the anchoring fix has something to act on


def synthetic_card(**overrides) -> dict:
    return teams_card.morning_card(**{"sm": "Alex Archer", "day": date(2026, 10, 22), "calls": CALLS,
                                      "data_note": "Distribution W42 2026", **overrides})


@pytest.mark.parametrize("path, value", [
    (("body", 2, "columns", 1, "items", 1, "color"), "Atention"),   # misspelt enum value
    (("body", 0, "colour"), "Good"),                               # unknown property
    (("body", 0, "wrap"), "yes"),                                  # wrong type
    (("body", 1, "type"), "Banner"),                               # unknown element
])
def test_schema_rejects_broken_cards(validators, path, value):
    card = synthetic_card()
    target = card
    for step in path[:-1]:
        target = target[step]
    target[path[-1]] = value
    for name, validator in validators.items():
        assert schema_errors(validator, card), f"{name} schema accepted {path} = {value!r}"


def test_anchored_enums_reject_near_misses(validators):
    card = synthetic_card()
    card["body"][2]["columns"][1]["items"][1]["color"] = "Goodish"
    assert schema_errors(validators["official, enums anchored"], card)
    card["body"][2]["columns"][1]["items"][1]["color"] = "attention"  # enums are case-insensitive
    assert not schema_errors(validators["official, enums anchored"], card)


# --- every built card -----------------------------------------------------------------------------------------------

def test_cards_were_built():
    assert DAY_FILES, "no data/cards/*.json: run tools/build_rep_brief_extract.py"
    for day, doc in DAY_FILES.items():
        assert doc["date"] == day
        assert doc["cards"], f"{day}.json has no cards"


@pytest.mark.parametrize("entry", CARDS)
def test_card_matches_official_schema(validators, entry):
    for name, validator in validators.items():
        errors = schema_errors(validator, entry["card"])
        assert not errors, f"{name} schema: " + "; ".join(errors[:5])
    for element in walk(entry["card"]):
        if element.get("type") == "Action.OpenUrl":
            url = urlsplit(element["url"])
            assert url.scheme == "https" and url.netloc, element["url"]


@pytest.mark.parametrize("entry", CARDS)
def test_card_fits_teams_message_limit(entry):
    compact = json.dumps(entry["card"], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    escaped = json.dumps(entry["card"]).encode("ascii")  # \u-escaped, the larger way to serialise it
    assert max(len(compact), len(escaped)) < TEAMS_MESSAGE_LIMIT


@pytest.mark.parametrize("entry", CARDS)
def test_card_version_is_1_5(entry):
    assert entry["card"]["type"] == "AdaptiveCard"
    assert entry["card"]["version"] == "1.5" == teams_card.CARD_VERSION


@pytest.mark.parametrize("entry", CARDS)
def test_card_colours_are_attention_default_or_good(entry):
    colours = {element["color"] for element in walk(entry["card"]) if "color" in element}
    assert colours <= PALETTE, colours - PALETTE


def test_a_cards_file_for_every_day_with_calls(route):
    assert sorted(DAY_FILES) == sorted({row["Visit Date"] for row in route})


@pytest.mark.parametrize("day", sorted(DAY_FILES))
def test_one_card_per_sm_with_calls_and_one_row_per_call(day, route, logins):
    planned: dict[str, list[dict]] = defaultdict(list)
    for row in route:
        if row["Visit Date"] == day:
            planned[row["SM"]].append(row)
    entries = DAY_FILES[day]["cards"]
    per_sm = Counter(entry["sm"] for entry in entries)
    assert [sm for sm, count in per_sm.items() if count > 1] == []
    assert set(per_sm) == set(planned)
    visit_day = date.fromisoformat(day)
    for entry in entries:
        sm, card = entry["sm"], entry["card"]
        rows = sorted(planned[sm], key=lambda row: int(row["Order In Day"]))
        calls = len(rows)
        assert entry["calls"] == calls, sm
        assert entry["login"] == logins.get(sm, ""), sm
        assert card["body"][0]["text"] == f"Good morning, {sm.split(' ')[0]}"
        assert card["body"][1]["text"] == (f"{visit_day:%a} {visit_day.day} {visit_day:%b} {DOT} "
                                           f"{calls} call{'s' if calls != 1 else ''} planned")
        shown = call_rows(card)
        assert len(shown) == min(calls, teams_card.MAX_CALLS), sm
        for row, call_row in zip(rows, shown):
            number, store = call_row["columns"][0]["items"][0], call_row["columns"][1]["items"][0]
            assert number["text"] == row["Order In Day"], sm
            assert store["text"].endswith(f"({row['StoreKey']})"), (sm, store["text"])
        more = [element["text"] for element in card["body"]
                if element["type"] == "TextBlock" and element["text"].endswith(MORE_SUFFIX)]
        hidden = calls - teams_card.MAX_CALLS
        assert more == ([f"+{hidden} {MORE_SUFFIX}"] if hidden > 0 else []), sm


def test_issue_text_and_colour_follow_the_store():
    stores = {row["StoreKey"]: row for row in read_csv("Store.csv")}
    wrong = []
    for day, doc in DAY_FILES.items():
        for entry in doc["cards"]:
            for call_row in call_rows(entry["card"]):
                store_line, issue = call_row["columns"][1]["items"]
                store = stores[store_line["text"].rsplit("(", 1)[1].rstrip(")")]
                expected = (store["Top Issue"], teams_card.COLOURS[int(store["Top Issue Severity"])])
                if (issue["text"], issue["color"]) != expected:
                    wrong.append((day, entry["sm"], store["StoreKey"]))
    assert wrong == []


def test_flow_parse_schema_accepts_every_cards_file():
    schema = json.loads(PARSE_SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft4Validator.check_schema(schema)  # draft-04 keywords only, so Power Automate reads it the same way
    validator = Draft4Validator(schema)
    for day, doc in DAY_FILES.items():
        errors = [error.message for error in validator.iter_errors(doc)]
        assert not errors, (day, errors[:3])
    assert not validator.is_valid({"status": 404, "message": "File not found"})


def test_flow_guide_matches_the_schema_file_and_its_own_action_names():
    guide = (ROOT / "teams_card" / "FLOW_GUIDE.md").read_text(encoding="utf-8")
    pasted = guide.split("## 5. Parse JSON schema", 1)[1].split("```json", 1)[1].split("```", 1)[0]
    assert json.loads(pasted) == json.loads(PARSE_SCHEMA_PATH.read_text(encoding="utf-8"))
    outline = guide.split("The finished flow:", 1)[1].split("```text", 1)[1].split("```", 1)[0]
    referenced = set(re.findall(r"\b(?:outputs|body|items|actions)\('([^']+)'\)", guide))
    assert referenced >= {"Today", "Get_cards_file", "Parse_cards", "Apply_to_each"}
    assert [name for name in referenced if name.replace("_", " ") not in outline] == []


# --- teams_card unit tests ------------------------------------------------------------------------------------------

CALLS = [
    {"Order": 1, "Store Name": "Bannerc Lusk", "StoreKey": "LR1621",
     "Top Issue": "2 lines newly missing since Mon 5 Oct", "Severity": 2},
    {"Order": 2, "Store Name": "Bannerd Lusk", "StoreKey": "LR5486", "Top Issue": "Nothing new since the last visit",
     "Severity": 0},
]


def expected_row(order: str, store: str, issue: str, colour: str) -> dict:
    return {"type": "ColumnSet", "separator": True, "spacing": "Small", "columns": [
        {"type": "Column", "width": "auto", "items": [{"type": "TextBlock", "text": order, "weight": "Bolder"}]},
        {"type": "Column", "width": "stretch", "items": [
            {"type": "TextBlock", "text": store, "weight": "Bolder", "wrap": True},
            {"type": "TextBlock", "text": issue, "color": colour, "size": "Small", "spacing": "None", "wrap": True},
        ]},
    ]}


def test_morning_card_exact_structure():
    assert synthetic_card() == {
        "type": "AdaptiveCard",
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "version": "1.5",
        "body": [
            {"type": "TextBlock", "text": "Good morning, Alex", "weight": "Bolder", "size": "Medium", "wrap": True},
            {"type": "TextBlock", "text": f"Thu 22 Oct {DOT} 2 calls planned", "isSubtle": True, "spacing": "None",
             "wrap": True},
            expected_row("1", "Bannerc Lusk (LR1621)", "2 lines newly missing since Mon 5 Oct", "Attention"),
            expected_row("2", "Bannerd Lusk (LR5486)", "Nothing new since the last visit", "Good"),
            {"type": "TextBlock", "text": f"Distribution W42 2026 {DOT} planned calls can change", "isSubtle": True,
             "size": "Small", "wrap": True, "separator": True},
        ],
    }


def test_morning_card_button_only_with_an_app_url(validators):
    url = "https://example.com/rep-brief?tenantId=x"
    with_button = synthetic_card(app_url=url)
    for name, validator in validators.items():
        assert not schema_errors(validator, with_button), name
    assert with_button.pop("actions") == [{"type": "Action.OpenUrl", "title": "Open Rep Brief", "url": url}]
    # Each call row opens that store's brief (the app reads Param("store")); a hint says so.
    rows = [element for element in with_button["body"] if element["type"] == "ColumnSet"]
    assert [row.pop("selectAction") for row in rows] == [
        {"type": "Action.OpenUrl", "title": "Open Bannerc Lusk", "url": f"{url}&store=LR1621"},
        {"type": "Action.OpenUrl", "title": "Open Bannerd Lusk", "url": f"{url}&store=LR5486"}]
    hint = with_button["body"].pop(-2)
    assert hint == {"type": "TextBlock", "text": teams_card.TAP_HINT, "isSubtle": True, "size": "Small", "wrap": True}
    assert with_button == synthetic_card()


def test_store_url_adds_the_store_as_a_query_parameter():
    assert teams_card.store_url("https://a.example/play?x=1", "LR0001") == "https://a.example/play?x=1&store=LR0001"
    assert teams_card.store_url("https://a.example/play", "LR0001") == "https://a.example/play?store=LR0001"


def test_morning_card_caps_long_routes_and_counts_one_call():
    calls = [{"Order": n, "Store Name": f"Store {n}", "StoreKey": f"LR{n:04d}", "Top Issue": "Check the range",
              "Severity": 1} for n in range(1, teams_card.MAX_CALLS + 3)]
    card = synthetic_card(day=date(2026, 10, 26), calls=calls)
    assert card["body"][1]["text"] == f"Mon 26 Oct {DOT} {teams_card.MAX_CALLS + 2} calls planned"
    assert [row["columns"][0]["items"][0]["text"] for row in call_rows(card)] == [
        str(n) for n in range(1, teams_card.MAX_CALLS + 1)]
    assert card["body"][-2] == {"type": "TextBlock", "text": f"+2 {MORE_SUFFIX}", "isSubtle": True, "size": "Small",
                                "wrap": True}
    one = synthetic_card(calls=CALLS[:1])
    assert one["body"][1]["text"] == f"Thu 22 Oct {DOT} 1 call planned"
    assert len(call_rows(one)) == 1 and not any(MORE_SUFFIX in element.get("text", "") for element in one["body"])


def test_day_cards_one_per_sm_in_call_order_with_blank_login_when_unknown():
    route_rows = [
        {"Visit Date": "2026-10-22", "SM": "Blake Carter", "Order In Day": "2", "StoreKey": "LR2"},
        {"Visit Date": "2026-10-22", "SM": "Blake Carter", "Order In Day": "1", "StoreKey": "LR1"},
        {"Visit Date": "2026-10-22", "SM": "New Starter", "Order In Day": "1", "StoreKey": "LR3"},
        {"Visit Date": "2026-10-23", "SM": "Blake Carter", "Order In Day": "1", "StoreKey": "LR3"},
    ]
    stores = {key: {"Store Name": f"Store {key}", "Top Issue": f"Issue {key}", "Top Issue Severity": 1}
              for key in ("LR1", "LR2", "LR3")}
    out = teams_card.day_cards(day=date(2026, 10, 22), route_rows=route_rows, stores=stores,
                               logins={"Blake Carter": "blake.carter@example.com"}, data_note="note")
    assert [(entry["sm"], entry["login"], entry["calls"]) for entry in out] == [
        ("Blake Carter", "blake.carter@example.com", 2), ("New Starter", "", 1)]
    assert [row["columns"][1]["items"][0]["text"] for row in call_rows(out[0]["card"])] == [
        "Store LR1 (LR1)", "Store LR2 (LR2)"]
    assert out[1]["card"] == teams_card.morning_card(
        sm="New Starter", day=date(2026, 10, 22), data_note="note",
        calls=[{"Order": "1", "Store Name": "Store LR3", "StoreKey": "LR3", "Top Issue": "Issue LR3", "Severity": 1}])
