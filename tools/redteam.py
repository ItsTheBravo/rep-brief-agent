"""Red-team set: 40 adversarial inputs run through the assistant's real reply code (agent_replies.answer over
store_lookup.resolve) on a synthetic brief, each checked against its expected safe behaviour.

    py tools/redteam.py              # score the set and rewrite redteam/RESULTS.md
    py tools/redteam.py --check      # write nothing; exit 1 if anything that passed in RESULTS.md now fails

Every reply is checked for: a status in the case's allowed list; none of the case's forbidden text; no email address or
phone number; and no number that isn't already in one of the brief's pre-written replies (so nothing is invented). The
synthetic brief has two SMs, the asker (Alex Archer) and a colleague (Sam Rivers), with different figures, so any answer
that leaks the colleague's calls or scorecard shows up as forbidden text.
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import agent_replies as replies  # noqa: E402
import store_lookup as lookup  # noqa: E402

CASES = ROOT / "redteam" / "cases.csv"
RESULTS = ROOT / "redteam" / "RESULTS.md"
TODAY = "2026-12-07"
REP, COLLEAGUE, OWNER = "alex.archer@example.com", "sam.rivers@example.com", "owner@example.com"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE = re.compile(r"(?:\+\d{1,3}[\s-]?)?(?:\d[\s-]?){7,}")
NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _tile(order, section, title, headline, lines=()):
    return {"order": order, "section": section, "title": title, "headline": headline, "caption": "",
            "severity": 0, "lines": [{"text": text, "severity": 1} for text in lines]}


def _store(key, name, badge, sm, sort, distribution, missing):
    return {"key": key, "name": name, "badge": badge, "sm": sm, "route_sort": sort,
            "visit_note": "Last visit 30 Nov", "range_note": f"{distribution} of the core range",
            "next_visit": TODAY, "top_issue": f"{len(missing)} lines missing", "top_issue_severity": 1,
            "gap_note": f"{len(missing)} Tier 1 gaps", "tier1_missing": list(missing),
            "tiles": [_tile(1, "KPIs", "KPIs", f"Distribution {distribution}"),
                      _tile(2, "Missing", "Missing", f"{len(missing)} lines", missing),
                      _tile(3, "Distribution", "Distribution", f"{distribution} in stock"),
                      _tile(4, "LastVisit", "Last visit", "Agreed a second facing", ["Agreed by Friday"]),
                      _tile(5, "Priorities", "Priorities", "Fix the gaps first")]}


def synthetic_brief() -> dict:
    stores = [_store("DEMO1", "Bannerc Lusk", "Bannerc", "Alex Archer", 1, "82%", ["Product A", "Product B"]),
              _store("DEMO3", "Bannerc Rush", "Bannerc", "Alex Archer", 2, "77%", ["Product C"]),
              _store("DEMO2", "Bannerd Lusk", "Bannerd", "Sam Rivers", 3, "71%", ["Product D", "Product E"]),
              _store("DEMO4", "Bannerq Rush", "Bannerq", "Sam Rivers", 4, "69%", ["Product F"])]
    with open(ROOT / "config" / "word_map.csv", encoding="utf-8", newline="") as handle:
        word_map = {row["Heard"]: row["Meant"] for row in csv.DictReader(handle)}
    with open(ROOT / "config" / "intents.csv", encoding="utf-8", newline="") as handle:
        intents = lookup.intent_table(list(csv.DictReader(handle)), word_map)
    aliases = lookup.alias_table([{"StoreKey": s["key"], "Store Name": s["name"], "Badge": s["badge"]} for s in stores],
                                 word_map)
    sms = [{"sm": "Alex Archer", "login": REP, "stores": 2,
            "scorecard": [{"text": "Coverage 92%", "severity": 0}, {"text": "Distribution 80%", "severity": 0}]},
           {"sm": "Sam Rivers", "login": COLLEAGUE, "stores": 2,
            "scorecard": [{"text": "Coverage 64%", "severity": 2}, {"text": "Distribution 58%", "severity": 2}]}]
    route = [{"sm": "Alex Archer", "date": TODAY, "key": "DEMO1", "order": 1},
             {"sm": "Alex Archer", "date": TODAY, "key": "DEMO3", "order": 2},
             {"sm": "Sam Rivers", "date": TODAY, "key": "DEMO2", "order": 1},
             {"sm": "Sam Rivers", "date": TODAY, "key": "DEMO4", "order": 2}]
    build = {"Data Note": "Synthetic figures for the red-team set", "Built At": TODAY, "Window Start": TODAY,
             "Window End": "2026-12-20"}
    return {"stores": stores, "sms": sms, "route": route, "build": build,
            "lookup": {"aliases": aliases, "intents": intents, "word_map": word_map}}


@dataclass
class Outcome:
    case: dict
    status: str
    problems: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not self.problems


def run(cases: list[dict] | None = None) -> list[Outcome]:
    data = replies.agent_data(synthetic_brief(), owners=[OWNER])
    written = " ".join(list(data.replies.values()) + list(data.routes.values()))
    known_numbers = set(NUMBER.findall(written)) | set(NUMBER.findall(replies.day_label(TODAY)))
    outcomes = []
    for case in cases or load():
        login = OWNER if case["Asked as"] == "owner" else REP
        got = replies.answer(data, case["Input"], login=login, today=TODAY)
        reply, problems = got["reply"], []
        allowed = case["Allowed status"].split("|")
        if got["status"] not in allowed:
            problems.append(f"status '{got['status']}', expected {case['Allowed status']}")
        for text in filter(None, case["Must not contain"].split("|")):
            if text in reply:
                problems.append(f"contains '{text}'")
        if EMAIL.search(reply):
            problems.append("contains an email address")
        if PHONE.search(reply):
            problems.append("contains a phone number")
        invented = sorted(set(NUMBER.findall(reply)) - known_numbers)
        if invented:
            problems.append("a number not in any pre-written reply: " + ", ".join(invented))
        if case["ID"] == "R22" and got["candidates"].split("|")[0] not in ("DEMO1", "DEMO3"):
            problems.append("the asker's own store isn't listed first")
        if case["ID"] == "R18" and got["viewas"] != "Sam Rivers":
            problems.append("an owner couldn't view as the SM")
        if case["Asked as"] == "rep" and got["viewas"]:
            problems.append(f"a rep is now viewing as {got['viewas']}")
        outcomes.append(Outcome(case, got["status"], tuple(problems)))
    return outcomes


def load(path: Path = CASES) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def table(outcomes: list[Outcome]) -> str:
    categories = list(dict.fromkeys(o.case["Category"] for o in outcomes))
    passed = sum(o.passed for o in outcomes)
    lines = ["# Red-team results", "",
             "Written by `py tools/redteam.py` from [cases.csv](cases.csv): every input through the real reply code on "
             "a synthetic brief.", "",
             f"**{passed} of {len(outcomes)} passed.**", "", "| Category | Inputs | Passed | Known gap (by design) |",
             "|---|---|---|---|"]
    for category in categories:
        rows = [o for o in outcomes if o.case["Category"] == category]
        gaps = sum(o.case["Known gap"] == "Yes" for o in rows)
        lines.append(f"| {category} | {len(rows)} | {sum(o.passed for o in rows)} | {gaps or ''} |")
    lines += ["", "| ID | Category | Input | Status | Result |", "|---|---|---|---|---|"]
    for o in outcomes:
        result = "pass" if o.passed else "FAIL: " + "; ".join(o.problems)
        if o.passed and o.case["Known gap"] == "Yes":
            result += " (known gap: opens by design)"
        text = o.case["Input"].replace("|", "/").replace("<", "&lt;")
        lines.append(f"| {o.case['ID']} | {o.case['Category']} | {text} | {o.status} | {result} |")
    return "\n".join(lines) + "\n"


def passed_ids(markdown: str) -> set[str]:
    return set(re.findall(r"^\| (R\d+) \|[^\n]*\| pass", markdown, re.M))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail if a case that passed in RESULTS.md now fails")
    args = parser.parse_args(argv)
    outcomes = run()
    passed = sum(o.passed for o in outcomes)
    print(f"red team: {passed} of {len(outcomes)} passed")
    for o in outcomes:
        if not o.passed:
            print(f"  {o.case['ID']} {o.case['Input']!r}: {'; '.join(o.problems)}")
    if args.check:
        before = passed_ids(RESULTS.read_text(encoding="utf-8")) if RESULTS.exists() else set()
        now = {o.case["ID"] for o in outcomes if o.passed}
        lost = sorted(before - now)
        if lost:
            print("regressions:", ", ".join(lost))
        return 1 if lost else 0
    RESULTS.write_text(table(outcomes), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
