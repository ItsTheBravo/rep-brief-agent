"""Build the golden phrase set for the deterministic lookup from the extract (data/brief.json).

    py tools\\build_golden_set.py

Every pilot store is asked for by its own name and by its LR code (each with a different question), Bannerc stores
also as "Bannerc ...", plus seeded dictation slips, towns shared by several stores, the "Bannern Rush" case and
out-of-scope text, follow-up questions with a store already open, chains named with a town where that chain has no
store (each SM's own stores there to pick from, or none), Bannerj against Bannerg, a store with two chain words, and
picking a store by its number from the list just shown. Expected answers come from how each phrase was built, not from
running the lookup, so the test (tests/test_golden_set.py) catches alias clashes and rule changes.
tools/build_agent_kit.py turns these into the Copilot Studio evaluation files.
"""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path

import store_lookup as lookup

ROOT = Path(__file__).resolve().parents[1]
BRIEF = ROOT / "data" / "brief.json"
OUT = ROOT / "agent_kit"
SECTION_PHRASES = lookup.ASK_PHRASES
SLIPS = {"lusk": "lust", "naas": "nice"}
FIELDS = ["Phrase", "Viewer SM", "Last Store", "Last Candidates", "Last Section", "Expected Status", "Expected Store",
          "Expected Section", "Expected Candidates", "Why"]
FOLLOW_UPS = {"Missing": "what's missing?", "LastVisit": "and what about the last visit", "KPIs": "ok show me the KPIs",
              "Talk": "talking points please", "Brief": "brief me"}
EXAMPLE = "I'm in Bannern Rush, what is my distribution"   # the product owner's own example, 7 Nov 2026


def build() -> list[dict]:
    brief = json.loads(BRIEF.read_text(encoding="utf-8"))
    stores = brief["stores"]
    word_map = brief["lookup"]["word_map"]
    sections = list(SECTION_PHRASES)
    rows: list[dict] = []

    def add(phrase, viewer, status, store="", section="Brief", candidates=(), why="", last="", listed=(),
            listed_section=""):
        rows.append({"Phrase": phrase, "Viewer SM": viewer, "Last Store": last, "Last Candidates": "|".join(listed),
                     "Last Section": listed_section, "Expected Status": status, "Expected Store": store,
                     "Expected Section": section, "Expected Candidates": "|".join(sorted(candidates)), "Why": why})

    store_chains: dict[str, set[str]] = defaultdict(set)
    name_aliases = set()
    for row in brief["lookup"]["aliases"]:
        if int(row["Kind"]) == lookup.KIND_NAME:
            store_chains[row["StoreKey"]].update(lookup.chains_in(f" {row['Alias']} "))
            name_aliases.add((row["Alias"], row["StoreKey"]))
    for number, store in enumerate(stores):
        name, key, sm = store["name"], store["key"], store["sm"]
        first, second = sections[number % len(sections)], sections[(number + 3) % len(sections)]
        if (lookup.prepared(name, word_map).strip(), key) in name_aliases:
            add(f"I'm at {name}, {SECTION_PHRASES[first]}", sm, "store", key, first, why="store by its own name")
        else:
            add(f"I'm at {name}", sm, "none",
                why="a name that is only a chain names no store, so it opens none; the store opens by its LR code")
        add(f"{key} {SECTION_PHRASES[second]}", sm, "store", key, second, why="store by its LR code")
        if name.lower().startswith("bannerc "):
            add(f"Bannerc {name[10:]} {SECTION_PHRASES['Missing']}", sm, "store", key, "Missing",
                why="fascia said as two words")
        for heard, slip in SLIPS.items():
            words = name.split(" ")
            if heard in [w.lower() for w in words]:
                said = " ".join(slip if w.lower() == heard else w for w in words)
                add(f"I'm in {said}", sm, "store", key, "Brief", why=f"dictation slip: {slip} for {heard}")

    places: dict[str, set[str]] = defaultdict(set)
    first = stores[0]
    add(f"I'm at {first['name']} today", first["sm"], "store", first["key"], "Brief",
        why="a named store wins over a route word")
    add(f"{first['key']} help", first["sm"], "store", first["key"], "Brief", why="a named store wins over help")
    full_names = {lookup.prepared(s["name"], word_map).strip() for s in stores}
    for store in stores:
        prepared_name = lookup.prepared(store["name"], word_map).strip()
        fascia = lookup.fascia_word("", prepared_name)
        for place in lookup.place_tokens(prepared_name, fascia):
            places[place].add(store["key"])
    for place, keys in sorted(places.items()):
        if len(keys) >= 2 and place not in full_names:
            add(f"I'm in {place.title()}", "", "candidates", candidates=keys, why="town shared by several stores")
    # The user's example: no Bannern in Rush, so the Rush stores to pick from, even one, never a guess: every Rush store
    # for someone outside the SM directory, an SM's own Rush stores, and for an SM with none there, a plain "no".
    rush = places.get("rush", set())
    sm_of = {s["key"]: s["sm"] for s in stores}
    pine_rush = [s for s in stores if lookup.prepared(s["name"], word_map).strip() == "bannern rush"]
    if pine_rush:
        add(EXAMPLE, "", "store", pine_rush[0]["key"], "Distribution", why="the user's own example")
    elif rush and not any("bannern" in store_chains[key] for key in rush):
        add(EXAMPLE, "", "otherchain", section="Distribution", candidates=rush,
            why="the user's own example: no Bannern in Rush, so the Rush stores to pick, even one; never a guess")
        with_rush = sorted({sm_of[key] for key in rush})
        add(EXAMPLE, with_rush[0], "otherchain", section="Distribution",
            candidates={key for key in rush if sm_of[key] == with_rush[0]},
            why=f"the user's own example as {with_rush[0]}: their Rush stores to pick")
        without = sorted({s["sm"] for s in stores} - set(with_rush))
        if without:
            add(EXAMPLE, without[0], "nochain", section="Distribution",
                why=f"the user's own example as {without[0]}: none of their stores in Rush, and no other SM's named")
    add("hello there", "", "none", why="out of scope")
    add("what's the weather like", "", "none", why="out of scope")
    add("my calls today", "", "route", section="Route", why="route question, no store")
    add("my calls tomorrow", "", "route", section="Route", why="route question for a named day")
    add("where am I on Thursday", "", "route", section="Route", why="route question for a weekday")
    add("help", "", "help", section="Help", why="help")
    add("my scorecard", "", "scorecard", section="Scorecard", why="the SM's route against the pass lines")
    add("how am I doing", "", "scorecard", section="KPIs", why="store question with no store: the scorecard")
    add("next store", "", "next", section="Next", why="the next planned call")
    add("what's next", "", "next", section="Next", why="the next planned call")
    add("stores with gaps", "", "gaps", section="RouteGaps", why="stores still to visit with Tier 1 gaps")
    add("what's missing", "", "gaps", section="Missing", why="store question with no store: the stores with gaps")
    add(f"my scorecard at {first['name']}", first["sm"], "store", first["key"], "KPIs",
        why="a named store wins: its KPIs tile")
    add(f"stores with gaps {first['name']}", first["sm"], "store", first["key"], "Missing",
        why="a named store wins: its missing SKUs")

    # Follow-ups with a store already open (multi-turn, so they stay out of the single-question evaluation files).
    aliases = {row["Alias"] for row in brief["lookup"]["aliases"]}
    keys = {s["key"] for s in stores}
    for number, store in enumerate(stores[::25]):
        section = list(FOLLOW_UPS)[number % len(FOLLOW_UPS)]
        add(FOLLOW_UPS[section], store["sm"], "store", store["key"], section, why="follow-up about the open store",
            last=store["key"])
    first = stores[0]
    outside = next(word for word in ("atlantis", "narnia", "gotham") if word not in aliases)
    add(f"Bannern {outside.title()}, what's missing?", first["sm"], "none", section="Missing",
        why="store outside the pilot: never the open store", last=first["key"])
    unknown = next(f"LR{n:04d}" for n in range(9999, 0, -1) if f"LR{n:04d}" not in keys)
    add(f"{unknown} what's missing", first["sm"], "none", section="Missing", why="unknown LR code: never the open store",
        last=first["key"])
    add("hello there", first["sm"], "none", why="no question: never the open store", last=first["key"])
    add("my calls today", first["sm"], "route", section="Route", why="route question with a store open",
        last=first["key"])
    add("my scorecard", first["sm"], "scorecard", section="Scorecard", why="route-level: never the open store",
        last=first["key"])
    add("how am I doing", first["sm"], "store", first["key"], "KPIs", why="follow-up: the open store's KPIs",
        last=first["key"])
    add("what's missing tomorrow", first["sm"], "store", first["key"], "Missing",
        why="a day word is a question word: still the open store", last=first["key"])

    # Chains. A chain named with a town where that chain has no store lists the SM's own
    # stores there to pick, even one ("otherchain"); a town where the SM has none says so ("nochain"); a store with two
    # chain words in its name answers to either; Bannerj and Bannerg are different chains. Towns and chains come from the
    # alias table (place words and each store's full name), so a case can't hit another store's name.
    by_place: dict[str, set[str]] = defaultdict(set)
    kind_one = set()
    for row in brief["lookup"]["aliases"]:
        if int(row["Kind"]) == lookup.KIND_PLACE:
            by_place[row["Alias"]].add(row["StoreKey"])
        elif int(row["Kind"]) == lookup.KIND_NAME:
            kind_one.add(row["Alias"])
    question_words = {word for row in brief["lookup"]["intents"] for word in row["Match"].split(" ")}
    usable = {place: keys for place, keys in by_place.items()
              if place not in question_words and place not in kind_one and place not in lookup.CHAIN_NAMES}
    # Chains a phrase can name without the chain word matching a store itself (Bannerp and Fresh are also place words).
    nameable = [chain for chain in lookup.CHAINS if chain not in by_place and chain not in kind_one]

    def absent_chain(keys: set[str], turn: int) -> str:
        there = set().union(*(store_chains[key] for key in keys))
        absent = [chain for chain in nameable if chain not in there and " " not in chain]
        return absent[turn % len(absent)]

    def chain_case(sm: str, mine: set[str], section: str, want_mine: int, turn: int) -> None:
        """want_mine: 1 (one of the SM's stores there), 2 (several), 0 (none of theirs there). turn varies the chain."""
        for place, keys in sorted(usable.items()):
            own = keys & mine if sm else keys
            if (want_mine == 0 and not own) or (want_mine == 1 and len(own) == 1) or (want_mine == 2 and len(own) >= 2):
                chain = absent_chain(keys, turn)
                phrase = f"I'm in {lookup.CHAIN_NAMES[chain]} {place.title()}, {SECTION_PHRASES[section]}"
                if want_mine:
                    add(phrase, sm, "otherchain", section=section, candidates=own,
                        why=f"no {lookup.CHAIN_NAMES[chain]} in {place.title()}: the stores there to pick, never a guess")
                else:
                    add(phrase, sm, "nochain", section=section,
                        why=f"no {lookup.CHAIN_NAMES[chain]} in {place.title()} and none of {sm}'s stores there")
                return

    chain_case("", set(), "Missing", 1, 0)
    sms = sorted({s["sm"] for s in stores})
    for number, sm in enumerate(sms):
        mine = {s["key"] for s in stores if s["sm"] == sm}
        chain_case(sm, mine, sections[number % len(sections)], 1, 3 * number)
        chain_case(sm, mine, sections[(number + 2) % len(sections)], 2, 3 * number + 1)
        chain_case(sm, mine, sections[(number + 4) % len(sections)], 0, 3 * number + 2)
        # A chain that is also a place word (Bannerp) needs a longer place word, so that the place is the best match.
        two = next(((s, chain, place) for s in stores if s["key"] in mine and len(store_chains[s["key"]]) >= 2
                    for chain in sorted(store_chains[s["key"]])
                    for place in sorted(p for p, keys in usable.items() if s["key"] in keys)
                    if {k for k in usable[place] if chain in store_chains[k]} == {s["key"]}
                    and not lookup.prepared(s["name"], word_map).strip().startswith(chain + " ")
                    and chain not in kind_one and (chain not in by_place or len(place) > len(chain))), None)
        if two is not None:
            store, chain, place = two
            add(f"{lookup.CHAIN_NAMES[chain]} {place.title()}", sm, "store", store["key"], "Brief",
                why="a store with two chain words answers to the one that isn't first")
    # Bannerj and Bannerg: a town with one and not the other. Not for a chain that is a store's whole name (a store
    # called just "Bannerj" is the best match for any message with "Bannerj" in it, ahead of any town).
    for named, other in (("bannerj", "bannerg"), ("bannerg", "bannerj")):
        place = next((p for p, keys in sorted(usable.items()) if any(other in store_chains[k] for k in keys)
                      and not any(named in store_chains[k] for k in keys)), None)
        if place is not None and named not in kind_one:
            add(f"{lookup.CHAIN_NAMES[named]} {place.title()}", "", "otherchain", candidates=usable[place],
                why=f"no {lookup.CHAIN_NAMES[named]} in {place.title()}, only {lookup.CHAIN_NAMES[other]}: different chains")

    # Picking from the list just shown by its number (7 Nov 2026). The list is given, so the answer is its nth store.
    for sm in sms[:3]:
        own = sorted(s["key"] for s in stores if s["sm"] == sm)[:3]
        other = next(s["key"] for s in stores if s["sm"] != sm)
        add("2", sm, "store", own[1], "Missing", listed=own, listed_section="Missing",
            why="a number picks from the list just shown, with its question")
        add("the first one", sm, "store", own[0], "Offers", listed=own, listed_section="Offers",
            why="an ordinal picks from the list")
        add("number 3 how am I doing", sm, "store", own[2], "KPIs", listed=own, listed_section="Missing",
            why="a number with a question: that store, that question")
        add("6", sm, "none", listed=own, listed_section="Missing", why="no sixth store in the list")
        add("2", sm, "store", other, "Brief", listed=[own[0], other], listed_section="Brief",
            why="another SM's store in the list opens too: any pilot store can be opened")
        # A number inside a question phrase belongs to the question, not to the list.
        if sm == sms[0]:
            add("next one", "", "next", section="Next", listed=own, listed_section="Missing",
                why="'next one' asks for the next call, even right after a list")
        add("tier 1", sm, "none", section="Distribution", listed=own, listed_section="Missing",
            why="'tier 1' asks about distribution, not for the first store; with no store open, nothing to answer")
        add("tier 2", sm, "store", own[0], "Distribution", last=own[0], listed=own, listed_section="Missing",
            why="'tier 2' asks about the open store's distribution, not for the second store in the list")
        add("top 3", sm, "none", section="Before", listed=own, listed_section="Missing",
            why="'top 3' asks what to know first, not for the third store; with no store open, nothing to answer")
    add("2", "", "none", why="a number with no list shown is nothing")
    return rows


def main() -> int:
    rows = build()
    OUT.mkdir(exist_ok=True)
    with (OUT / "golden_phrases.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} golden phrases ({sum(bool(r['Last Store']) for r in rows)} follow-ups, "
          f"{sum(bool(r['Last Candidates']) for r in rows)} picks from a list, "
          f"{sum(r['Expected Status'] in ('otherchain', 'nochain') for r in rows)} chains not in that town)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
