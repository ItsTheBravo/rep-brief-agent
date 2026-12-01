"""Build the agent's weekly files: data/agent/*.json, which the RepAI agent reads through the flow Rep Brief - Data.

    py tools\\build_agent_files.py

Since 25 Nov 2026 the agent answers in Copilot Studio itself: its Fallback topic runs the lookup in Power Fx (the same
formulas the app runs, from tools/build_app_screen.py) and writes the reply from these files, so no Excel Online
script runs per message. The Office Script was taking 5 to 15 seconds a message, and on 25 Nov 2026 a run hung for 18
minutes, so Copilot Studio gave up after 100 seconds with FlowActionTimedOut.

  lookup.json   every table the lookup needs, each SM's calls, and every reply that isn't a single store's: route
                replies, scorecards, the fixed replies and their parts. Loaded once per conversation.
  <LR code>.json  one store's reply to each question (Full brief, Missing SKUs, ...), loaded when that store is
                  opened. Exactly agent_replies.agent_data's replies.
  tests.json    the self-test the agent runs on "#selftest": the golden phrases, and replies worked out by
                agent_replies.answer with a stand-in for each store's own reply (STORE_STAND_IN).

Nothing in Copilot Studio or Power Automate changes week to week: OneDrive replaces these files in place.
"""
from __future__ import annotations

import dataclasses
import json
from datetime import date, timedelta
from pathlib import Path

import agent_replies as replies
import build_app_data
import store_lookup as lookup

ROOT = Path(__file__).resolve().parents[1]
BRIEF = ROOT / "data" / "brief.json"
OUT = ROOT / "data" / "agent"
VERSION = 1
STORE_STAND_IN = "«{key}|{section}»\n\nbody"   # the self-test's stand-in for a store's own reply (its file isn't loaded)
NOTE_FIELDS = ("route-tip", "next-note", "candidates-tip", "gaps-more", "stale-ended", "stale-old")


def store_file(data: replies.AgentData, key: str) -> dict:
    return {"v": VERSION, "k": key, "built": data.built_at,
            "r": [{"s": section, "r": data.replies[replies.SECTION_KEY.format(key=key, section=section)]}
                  for section in lookup.REPLY_TITLES]}


def lookup_file(brief: dict, data: replies.AgentData) -> dict:
    app = build_app_data.app_data(brief)
    rules = app["rules"]
    tables = lookup.LookupTables({}, brief["lookup"]["aliases"], brief["lookup"]["intents"], brief["lookup"]["word_map"])
    texts = {**replies.fixed_replies(), **{f"ask|{k}": v for k, v in lookup.ASK_PHRASES.items()}}
    return {
        "v": VERSION,
        "build": {"builtAt": data.built_at, "windowStart": data.window_start, "windowEnd": data.window_end},
        "rules": {key: rules[key] for key in ("maxCandidates", "maxGapCalls", "staleDays", "noStore", "fallback",
                                              "dayWords", "chains", "pick", "pickFiller")},
        "wordMap": app["wordMap"], "intents": app["intents"], "allowed": app["allowed"], "aliases": app["aliases"],
        "sections": [{"s": section} for section in lookup.REPLY_TITLES],
        "stores": [{"k": s["key"], "n": s["name"], "sm": s["sm"], "rs": int(s["route_sort"]),
                    "ch": tables.chain_text(s["key"]), "nv": s["next_visit"], "g": len(s.get("tier1_missing") or []),
                    "gn": s.get("gap_note", "")}
                   for s in brief["stores"]],
        "logins": [{"l": login, "sm": sm} for login, sm in sorted(data.logins.items())],
        "route": app["route"],
        "routes": [{"sm": sm, "d": day, "r": reply} for (sm, day), reply in sorted(data.routes.items())],
        "scorecards": [{"sm": sm["sm"], "r": data.replies[replies.SCORECARD_KEY.format(sm=sm["sm"])]}
                       for sm in brief["sms"]],
        "texts": [{"k": k, "t": v} for k, v in texts.items()],
    }


def stand_in_data(data: replies.AgentData) -> replies.AgentData:
    """The agent's data with every store reply replaced by STORE_STAND_IN, as the self-test composes replies."""
    stand_ins = dict(data.replies)
    for key in data.stores:
        for section in lookup.REPLY_TITLES:
            stand_ins[replies.SECTION_KEY.format(key=key, section=section)] = STORE_STAND_IN.format(key=key, section=section)
    return dataclasses.replace(data, replies=stand_ins)


def reply_cases(brief: dict, data: replies.AgentData) -> list[dict]:
    """Messages the self-test answers in full: route-level questions for every SM on every route day (and before and
    after the window, for the stale warnings), lists and picks, chains, follow-ups and the no-login cases."""
    logins = {sm["sm"]: (sm.get("login") or "").lower() for sm in brief["sms"]}
    days = sorted({call["date"] for call in brief["route"]})
    end = date.fromisoformat(data.window_end)
    built = date.fromisoformat(data.built_at[:10])
    edge_days = sorted({(built + timedelta(days=replies.STALE_DAYS)).isoformat(),
                        (built + timedelta(days=replies.STALE_DAYS + 1)).isoformat(),
                        (end + timedelta(days=1)).isoformat(), (end + timedelta(days=30)).isoformat()})
    cases = []
    route_texts = ("my calls today", "my calls tomorrow", "where am I on Thursday", "my calls Saturday", "next store",
                   "stores with gaps", "my scorecard", "how am I doing", "what's missing", "help", "hello there")
    for sm in brief["sms"]:
        login = logins[sm["sm"]]
        own = [s["key"] for s in brief["stores"] if s["sm"] == sm["sm"]]
        for day in [days[0], days[len(days) // 2], days[-1], *edge_days]:
            cases += [(text, login, "", "", "", day) for text in route_texts]
        if own:
            cases += [("what's next", login, own[0], "", "", days[0]), ("next store", login, own[0], "", "", days[-1]),
                      ("what's missing?", login, own[0], "", "", days[0]),
                      ("2", login, own[0], "|".join(own[:3]), "Missing", days[0]),
                      ("the second one", login, "", "|".join(own[:3]), "Brief", days[0]),
                      ("number 3 offers", login, "", "|".join(own[:3]), "Brief", days[0])]
    golden_texts = sorted({row["p"] for row in build_app_data.golden_rows()
                           if row["st"] in ("candidates", "otherchain", "nochain")})
    for text in golden_texts:
        for sm in brief["sms"][:3]:
            cases.append((text, logins[sm["sm"]], "", "", "", days[0]))
        cases.append((text, "", "", "", "", days[0]))
    cases += [("", "", "", "", "", days[0]), ("LR1621 what's missing", "", "", "", "", days[-1]),
              ("D’Arcy’s Bannerc,, LUST!", "", "", "", "", days[0]), ("help", "user@example.com", "", "", "", days[0])]
    out, seen = [], set()
    test_data = stand_in_data(data)
    for text, login, last, listed, section, today in cases:
        if (text, login, last, listed, section, today) in seen:
            continue
        seen.add((text, login, last, listed, section, today))
        got = replies.answer(test_data, text, login, last, today, listed, section)
        out.append({"p": text, "l": login, "ls": last, "lc": listed, "lsc": section, "t": today,
                    "st": got["status"], "sk": got["store"], "se": got["section"], "sc": got["candidates"],
                    "r": got["reply"]})
    return out


def tests_file(brief: dict, data: replies.AgentData) -> dict:
    return {"v": VERSION, "standIn": STORE_STAND_IN, "golden": build_app_data.golden_rows(),
            "replies": reply_cases(brief, data)}


def dump(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def build(brief_path: Path = BRIEF, out: Path = OUT) -> dict[str, int]:
    brief = json.loads(brief_path.read_text(encoding="utf-8"))
    data = replies.agent_data(brief)
    out.mkdir(parents=True, exist_ok=True)
    files = {"lookup": lookup_file(brief, data), "tests": tests_file(brief, data),
             **{key: store_file(data, key) for key in data.stores}}
    sizes = {}
    for name, payload in files.items():
        text = dump(payload)
        path = out / f"{name}.json"
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            path.write_text(text, encoding="utf-8")
        sizes[name] = len(text.encode("utf-8"))
    for stale in out.glob("*.json"):   # a store that has left the brief
        if stale.stem not in files:
            stale.unlink()
    return sizes


if __name__ == "__main__":
    sizes = build()
    stores = {k: v for k, v in sizes.items() if k not in ("lookup", "tests")}
    print(f"data/agent: lookup {sizes['lookup'] / 1e3:.0f} KB, tests {sizes['tests'] / 1e3:.0f} KB, "
          f"{len(stores)} store files ({min(stores.values()) / 1e3:.1f} to {max(stores.values()) / 1e3:.1f} KB)")
