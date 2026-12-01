"""Deterministic store and question lookup for the Rep Brief (Power App, look-alike and Copilot Studio agent kit).

The same text and the same tables always give the same answer. There is no fuzzy matching and no AI:

1. Normalise: lower case, drop apostrophes, anything that isn't a letter or digit becomes a space, single spaces.
2. Word map: each word, or pair of words, found in the word map is replaced (dictation slips such as "lust" ->
   "lusk", short forms such as "bc" -> "bannerc"). A pair is checked before the single word.
3. An LR code ("LR1621", "lr 1621") picks that store outright.
4. Otherwise every alias found in the text as whole words is a match. The best match is the lowest Kind
   (1 name, 2 fascia + place, 3 place), then the most words, then the longest alias. If the best matches all point
   at one store, that's the answer; if they point at several, the rep picks from up to five (own route first, then
   next visit, then name). Nothing is ever picked when there's more than one candidate.
   A chain named with a place (the best match is the place word alone, so no store of that chain is there under its
   own name) keeps only the place's stores of that chain (a store's chains are every chain word in its full name:
   "Bannero Mulhuddart" finds "Bannerm/Bannero Mulhuddart"). If there are none, the message names a chain that isn't in that
   place: "otherchain" lists the asker's own stores in that place to pick from, even if only one ("Bannern Rush" when
   the Rush stores are Bannerc Rush and Bannerq Rush), and "nochain" says none of the asker's stores are there, naming
   no other SM's store. The asker's own stores are their route's (the viewer SM's); for someone outside the SM
   directory, every pilot store. Bannerj and Bannerg are different chains.
   Before matching, a message that only picks a number ("2", "the second one", "2 offers") right after a list
   (candidates or otherchain) opens that store, with the list's question unless the message asks another.
5. The question is the intent phrase found with the most words (then the most characters, then the table order).
   No phrase means the full brief. A named store always wins: if a store (or a candidate list) is found, a Route or
   Help phrase ("Bannerc Lusk today") gives the full brief instead.
6. Follow-up: if no store is named but the rep had a store open, a question about that store ("what's missing?",
   "and the last visit?") answers for it. Only when every word is a question word (from the intent table) or one of
   FOLLOW_UP_WORDS, so "Bannern Swords, what's missing?" (a store outside the pilot) is never answered with the open
   store, and never when an LR code is given.
7. Route-level questions need no store: "my calls" (Route; a day word such as "tomorrow" or "Thursday" picks the day),
   "my scorecard" (Scorecard), "next store" (Next), "stores with gaps" (RouteGaps) and "help". A store question with
   no store named and none open falls back to the route-level answer where there is one ("how am I doing?" gives the
   scorecard, "what's missing?" the stores with gaps), under the same every-word-is-a-question-word rule as step 6.
   next_call() and gap_calls() pick the stores for Next and RouteGaps from the SM's planned calls.

Every front end implements exactly these steps; tests/test_store_lookup.py and the golden phrase set hold them to it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Iterable, Mapping

KIND_NAME, KIND_FASCIA_PLACE, KIND_PLACE = 1, 2, 3
MAX_CANDIDATES = 5
DEFAULT_SECTION = "Brief"
NO_STORE_SECTIONS = frozenset({"Route", "Help", "Scorecard", "Next", "RouteGaps"})
# The status a route-level question resolves to when no store is named.
NO_STORE_STATUS = {"Route": "route", "Help": "help", "Scorecard": "scorecard", "Next": "next", "RouteGaps": "gaps"}
# The tile a route-level question shows when a store is named ("my scorecard at Bannerd Howth"); otherwise the brief.
STORE_SECTION_FOR = {"Scorecard": "KPIs", "RouteGaps": "Missing"}
# A store question with no store named and none open: the route-level answer it falls back to.
ROUTE_FALLBACK = {"KPIs": "scorecard", "Missing": "gaps"}
DAY_WORDS = ("today", "tomorrow", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MAX_GAP_CALLS = 10
_LR_RE = re.compile(r" lr ?(\d{4}) ")
FOLLOW_UP_WORDS = frozenset({
    "about", "again", "all", "also", "and", "any", "are", "can", "could", "do", "does", "for", "full", "get", "give",
    "here", "how", "is", "it", "just", "list", "me", "my", "now", "of", "ok", "okay", "please", "see", "show", "so",
    "store", "tell", "that", "then", "there", "this", "to", "us", "was", "we", "were", "what", "whats", "with", "you",
})
# Chains as a store's normalised name spells them, with how a reply names them: the fascia words (FASCIA_WORDS) and the
# other chains in pilot store names (Bannerp, Fresh, bannerr; not "Go", a question word in "before I go in"). Longest
# first, then alphabetical: the first one named in a message is the one a reply names. A store's chains are every
# chain word in its full name, so a "Bannerm/Bannero" store answers to either (Bannerj and
# Bannerg are different chains).
CHAIN_NAMES = {"bannera": "Bannera", "bannerh": "Bannerh", "bannerc": "Bannerc",
               "bannere": "bannere", "bannerf": "Bannerf", "bannerg": "Bannerg", "bannerr": "bannerr",
               "bannerd": "Bannerd", "banneri": "Banneri", "bannerk": "Bannerk", "bannerp": "Bannerp", "fresh": "Fresh",
               "bannero": "Bannero", "bannern": "Bannern", "bannerl": "Bannerl", "bannerm": "Bannerm", "bannerj": "Bannerj", "bannerq": "Bannerq"}
CHAINS = tuple(sorted(CHAIN_NAMES, key=lambda chain: (-len(chain), chain)))
# Picking from the list just shown by its number: "2", "number 2", "the second one",
# "2 offers". "one" counts as 1 only when no other number is said ("the second one" is 2).
PICK_WORDS = {"1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "1st": 1, "2nd": 2, "3rd": 3, "4th": 4, "5th": 5,
              "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
              "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5}
PICK_FILLER = frozenset({"the", "number", "no", "option", "store", "one", "please", "its", "it"})

# The first line of every reply, the same in the app, the look-alike and the agent (and what agent evaluation checks).
REPLY_TITLES = {"Brief": "Full brief", "Before": "Before you go in", "Priorities": "Priorities", "LastVisit": "Last visit",
                "KPIs": "KPIs at this store", "Talk": "Talking points", "Distribution": "Distribution",
                "Activations": "Energy activations", "Offers": "Offers", "Missing": "Missing SKUs"}
REPLIES = {"candidates": "Which store do you mean?", "route": "Your calls",
           "help": "I can show the brief for any pilot store", "none": "I couldn't match that to a pilot store",
           "scorecard": "Your scorecard", "gaps": "Your stores with Tier 1 gaps", "next": "Your next call",
           "otherchain": "There's no {chain} in {place} on your list", "nochain": "There's no {chain} in {place} on your list"}
# One question per section that the intent table maps back to that section. Buttons and chips send "<LR code> <phrase>",
# so a tap goes through the same lookup as typing.
ASK_PHRASES = {
    "Brief": "what do I need to know", "Before": "before I go in", "Priorities": "what are my priorities",
    "LastVisit": "what happened last visit", "KPIs": "how am I doing", "Talk": "give me talking points",
    "Distribution": "what's my distribution", "Activations": "any activations", "Offers": "what offers are there",
    "Missing": "what's missing",
}


def reply_line(status: str, store_key: str = "", store_name: str = "", section: str = DEFAULT_SECTION,
               chain: str = "", place: str = "") -> str:
    if status == "store":
        return f"{store_name} ({store_key}) · {REPLY_TITLES[section]}"
    return REPLIES[status].replace("{chain}", CHAIN_NAMES.get(chain, chain)).replace("{place}", place_name(place))


def place_name(place: str) -> str:
    """A place word as a reply writes it: "rush" -> "Rush" (place words are single, already normalised words)."""
    return place.capitalize()


def chains_in(text: str) -> list[str]:
    """The chains named in prepared text (" ... "), in CHAINS order."""
    return [chain for chain in CHAINS if f" {chain} " in text]


def pick_index(prepared_text: str, intents: Iterable[Mapping], matched: str = "") -> int:
    """The list position a message picks ("2", "the second one", "number 2 offers"), or 0 if it isn't a pick: exactly
    one number (or "one" alone), and every other word a pick filler, a follow-up word or a question word. A number in
    the question phrase that matched (matched: "tier 1", "top 3", "next one") belongs to the question, so it isn't a
    pick."""
    words = prepared_text.split()
    counted = (prepared_text.replace(f" {matched} ", " ", 1) if matched else prepared_text).split()
    numbers = [PICK_WORDS[word] for word in counted if word in PICK_WORDS and word != "one"]
    if not numbers and "one" in counted:
        numbers = [1]
    if len(numbers) != 1:
        return 0
    allowed = FOLLOW_UP_WORDS | PICK_FILLER | set(PICK_WORDS) | {word for row in intents for word in row["Match"].split(" ")}
    return numbers[0] if all(word in allowed for word in words) else 0

# Fascia words as the builder writes them into aliases (the normalised display-name prefix).
FASCIA_WORDS = {
    "BANNERC": "bannerc", "BANNERG": "bannerg", "BANNERH": "bannerh", "BANNERF": "bannerf",
    "bannere": "bannere", "BANNERA": "bannera", "BANNERD": "bannerd", "BANNERJ": "bannerj", "BANNERM": "bannerm",
    "BANNERK": "bannerk", "Bannerq": "bannerq", "BANNERL": "bannerl", "BANNERO": "bannero", "BANNERN": "bannern", "BANNERI": "banneri",
}
# Words that never identify a place on their own, and every chain's words: a chain is never a place, so "Bannerp Rush"
# can't find a Bannerp store somewhere else (7 Nov 2026).
PLACE_STOP = frozenset({
    "the", "and", "of", "at", "st", "rd", "road", "street", "main", "post", "office", "service", "station", "top", "oil",
    "village", "vlg", "centre", "center", "shopping", "plaza", "cross", "upper", "lower", "north", "south", "east",
    "west", "new", "old", "store", "stores", "shop", "express", "forecourt", "co", "ltd",
} | {word for fascia in FASCIA_WORDS.values() for word in fascia.split()}
  | {word for chain in CHAIN_NAMES for word in chain.split()})


def normalise(text: str) -> str:
    text = str(text or "").lower().replace("’", "").replace("'", "").replace("‘", "")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def apply_word_map(words: list[str], word_map: Mapping[str, str]) -> list[str]:
    """Pairs first: a pair in the map becomes its replacement and the pair's second word is dropped; otherwise the
    single word is replaced if it's in the map. Exactly what the Power Fx and flow versions do."""
    out: list[str] = []
    for i, word in enumerate(words):
        nxt = words[i + 1] if i + 1 < len(words) else ""
        prv = words[i - 1] if i > 0 else ""
        if nxt and f"{word} {nxt}" in word_map:
            out.append(word_map[f"{word} {nxt}"])
        elif prv and f"{prv} {word}" in word_map:
            continue
        else:
            out.append(word_map.get(word, word))
    return [word for word in " ".join(out).split(" ") if word]


def prepared(text: str, word_map: Mapping[str, str]) -> str:
    """The text as matching sees it: normalised, word-mapped, with a space at each end."""
    return " " + " ".join(apply_word_map(normalise(text).split(" ") if normalise(text) else [], word_map)) + " "


def fascia_word(badge: str, name: str) -> str:
    """The fascia as it appears at the front of the prepared name ("bannerc", "bannere"), or ""."""
    key = " ".join(str(badge or "").upper().split())
    words = normalise(name)
    if key in FASCIA_WORDS and (words + " ").startswith(FASCIA_WORDS[key] + " "):
        return FASCIA_WORDS[key]
    return next((fascia for fascia in sorted(FASCIA_WORDS.values(), key=len, reverse=True)
                 if (words + " ").startswith(fascia + " ")), "")


def place_tokens(name: str, fascia: str) -> list[str]:
    words = normalise(name).split(" ")
    if fascia:
        lead = fascia.split(" ")
        if words[:len(lead)] == lead:
            words = words[len(lead):]
    seen: list[str] = []
    for word in words:
        if len(word) >= 3 and word.isalpha() and word not in PLACE_STOP and word not in seen:
            seen.append(word)
    return seen


def store_aliases(key: str, name: str, badge: str, word_map: Mapping[str, str] | None = None) -> list[dict]:
    """Alias rows for one store: its full name, fascia + each place word, and each place word on its own. Aliases are
    stored prepared (normalised and word-mapped) so front ends only compare prepared text with them. A name that is only
    a chain ("Bannerj") isn't an alias: it names no particular store, and as a full name it would beat every place word,
    so any message naming that chain would open that store (7 Nov 2026). Such a store opens by its code, from the
    picker or from a list."""
    full = prepared(name, word_map or {}).strip()
    fascia = fascia_word(badge, full)
    rows = [] if full in CHAIN_NAMES or full == fascia else [{"Alias": full, "StoreKey": key, "Kind": KIND_NAME}]
    places = place_tokens(full, fascia)
    if fascia:
        rows += [{"Alias": f"{fascia} {place}", "StoreKey": key, "Kind": KIND_FASCIA_PLACE} for place in places
                 if f"{fascia} {place}" != full]
    rows += [{"Alias": place, "StoreKey": key, "Kind": KIND_PLACE} for place in places if place != full]
    return rows


def alias_table(stores: Iterable[Mapping], word_map: Mapping[str, str] | None = None) -> list[dict]:
    """Alias rows for every store, sorted for stable output; the same alias for the same store appears once."""
    rows: dict[tuple[str, str], dict] = {}
    for store in stores:
        for row in store_aliases(store["StoreKey"], store["Store Name"], store.get("Badge", ""), word_map):
            have = rows.get((row["Alias"], row["StoreKey"]))
            if have is None or row["Kind"] < have["Kind"]:
                rows[(row["Alias"], row["StoreKey"])] = row
    return sorted(rows.values(), key=lambda r: (r["Kind"], r["Alias"], r["StoreKey"]))


def intent_table(rows: Iterable[Mapping], word_map: Mapping[str, str] | None = None) -> list[dict]:
    """Intent phrases with their prepared form (Match) and table order (Order breaks ties)."""
    out = []
    for order, row in enumerate(rows, start=1):
        match = prepared(row["Phrase"], word_map or {}).strip()
        if match:
            out.append({"Phrase": row["Phrase"], "Section": row["Section"], "Match": match, "Order": order})
    return out


@dataclass(frozen=True)
class Resolution:
    status: str                         # store | candidates | none | route | help | scorecard | next | gaps
                                        # | otherchain (a chain not in that place: the asker's stores there to pick)
                                        # | nochain (a chain not in that place, and none of the asker's stores there)
    store: str = ""
    candidates: tuple[str, ...] = ()
    section: str = DEFAULT_SECTION
    text: str = ""
    matched: str = ""                   # the alias that matched (otherchain/nochain: the place word)
    day: str = ""                       # route only: the day word asked about ("tomorrow", "thursday"), if any
    chain: str = ""                     # otherchain/nochain: the chain named (a CHAINS word)


@dataclass
class LookupTables:
    stores: Mapping[str, Mapping]                    # StoreKey -> {"Store Name", "SM", "Route Sort"}
    aliases: list[Mapping]                           # Alias (prepared), StoreKey, Kind
    intents: list[Mapping]                           # Phrase, Section, Match (prepared), Order
    word_map: Mapping[str, str] = field(default_factory=dict)
    chains: Mapping[str, frozenset] = field(default_factory=dict)   # StoreKey -> its chains (from its full name)

    def __post_init__(self):
        if not self.chains:
            found: dict[str, set[str]] = {}
            for row in self.aliases:
                if int(row["Kind"]) == KIND_NAME:
                    found.setdefault(row["StoreKey"], set()).update(chains_in(f" {row['Alias']} "))
            self.chains = {key: frozenset(words) for key, words in found.items()}

    def chain_text(self, key: str) -> str:
        """A store's chains as the Office Script and the app read them: " bannerm bannero " (blank: "  ")."""
        return " " + " ".join(sorted(self.chains.get(key, ()))) + " "


def section_for(text: str, intents: list[Mapping]) -> tuple[str, str]:
    best = None
    for row in intents:
        match = row["Match"]
        if f" {match} " in text:
            rank = (-len(match.split(" ")), -len(match), int(row["Order"]))
            if best is None or rank < best[0]:
                best = (rank, row["Section"], match)
    return (best[1], best[2]) if best else (DEFAULT_SECTION, "")


def candidate_order(keys: Iterable[str], tables: LookupTables, viewer_sm: str = "") -> list[str]:
    def rank(key: str):
        store = tables.stores[key]
        own = 0 if viewer_sm and store.get("SM") == viewer_sm else 1
        return own, int(store.get("Route Sort") or 0), str(store.get("Store Name", "")), key
    return sorted(set(keys), key=rank)


def is_follow_up(prepared_text: str, matched: str, intents: Iterable[Mapping]) -> bool:
    """A question was found and every word is a question word (any intent phrase's) or a follow-up word."""
    allowed = FOLLOW_UP_WORDS | {word for row in intents for word in row["Match"].split(" ")}
    return bool(matched) and all(word in allowed for word in prepared_text.split())


def resolve(text: str, tables: LookupTables, viewer_sm: str = "", last_store: str = "",
            last_candidates: Iterable[str] = (), last_section: str = "") -> Resolution:
    """last_candidates and last_section: the list just shown (candidates or otherchain) and its question, so "2" or
    "the second one" picks from it. A chain named with a place where that chain has no store (the best match is the
    place word alone) is never answered with another chain's store: "otherchain" lists the asker's own stores in that
    place to pick from (viewer_sm's; every pilot store when viewer_sm is blank), even if there's only one, and
    "nochain" says the asker has none there, naming no other SM's store."""
    prepared_text = prepared(text, tables.word_map)
    section, matched = section_for(prepared_text, tables.intents)
    store_section = (STORE_SECTION_FOR.get(section, DEFAULT_SECTION) if section in NO_STORE_SECTIONS else section)
    code = _LR_RE.search(prepared_text)
    if code and f"LR{code.group(1)}" in tables.stores:
        return Resolution("store", f"LR{code.group(1)}", (), store_section, prepared_text.strip(), f"lr{code.group(1)}")
    listed = [key for key in last_candidates if key]
    pick = pick_index(prepared_text, tables.intents, matched) if listed and not code else 0
    if 0 < pick <= len(listed) and listed[pick - 1] in tables.stores:
        pick_section = store_section if matched else (last_section if last_section in REPLY_TITLES else DEFAULT_SECTION)
        return Resolution("store", listed[pick - 1], (), pick_section, prepared_text.strip(), str(pick))
    best_rank, best_keys, best_alias = None, set(), ""
    for row in tables.aliases:
        alias = row["Alias"]
        if f" {alias} " not in prepared_text or row["StoreKey"] not in tables.stores:
            continue
        rank = (int(row["Kind"]), -len(alias.split(" ")), -len(alias))
        if best_rank is None or rank < best_rank:
            best_rank, best_keys, best_alias = rank, {row["StoreKey"]}, alias
        elif rank == best_rank:
            best_keys.add(row["StoreKey"])
    if not best_keys:
        follow_up = not code and is_follow_up(prepared_text, matched, tables.intents)
        if last_store in tables.stores and follow_up and section not in NO_STORE_SECTIONS:
            return Resolution("store", last_store, (), section, prepared_text.strip(), "")
        if section in NO_STORE_SECTIONS:
            status = NO_STORE_STATUS[section]
        elif follow_up and section in ROUTE_FALLBACK:
            status = ROUTE_FALLBACK[section]
        else:
            status = "none"
        return Resolution(status, section=section, text=prepared_text.strip(),
                          day=day_word(prepared_text) if status == "route" else "")
    named = chains_in(prepared_text)
    if named and best_rank[0] == KIND_PLACE:
        in_chain = {key for key in best_keys if tables.chains.get(key, frozenset()) & set(named)}
        if in_chain:
            best_keys = in_chain
        else:
            mine = [key for key in candidate_order(best_keys, tables, viewer_sm)
                    if not viewer_sm or tables.stores[key].get("SM") == viewer_sm]
            return Resolution("otherchain" if mine else "nochain", "", tuple(mine[:MAX_CANDIDATES]), store_section,
                              prepared_text.strip(), best_alias, chain=named[0])
    if len(best_keys) == 1:
        return Resolution("store", next(iter(best_keys)), (), store_section, prepared_text.strip(), best_alias)
    ordered = candidate_order(best_keys, tables, viewer_sm)[:MAX_CANDIDATES]
    return Resolution("candidates", "", tuple(ordered), store_section, prepared_text.strip(), best_alias)


def day_word(prepared_text: str) -> str:
    """The first day word in the text ("" if none)."""
    return next((word for word in prepared_text.split() if word in DAY_WORDS), "")


def day_date(word: str, today: date) -> date:
    """The day a day word means: today, tomorrow, or the next such weekday on or after today."""
    if word in ("", "today"):
        return today
    if word == "tomorrow":
        return today + timedelta(days=1)
    return today + timedelta(days=(DAY_WORDS.index(word) - 2 - today.weekday()) % 7)


def _in_call_order(calls: Iterable[Mapping]) -> list[Mapping]:
    return sorted(calls, key=lambda call: (str(call["date"]), int(call["order"])))


def next_call(calls: Iterable[Mapping], last_store: str, today: str) -> tuple[Mapping, int, int] | None:
    """One SM's next call: the call after the open store on today's route, else today's first call, else the first
    call of the next day with calls. calls: route rows with key, date (ISO) and order. Returns (call, its number that
    day, calls that day), or None when nothing is planned after today in the brief."""
    rows = _in_call_order(calls)
    todays = [call for call in rows if call["date"] == today]
    keys = [call["key"] for call in todays]
    after = keys.index(last_store) + 1 if last_store in keys else 0
    if after < len(todays):
        return todays[after], after + 1, len(todays)
    later = [call for call in rows if call["date"] > today]
    if not later:
        return None
    day = [call for call in later if call["date"] == later[0]["date"]]
    return day[0], 1, len(day)


def gap_calls(calls: Iterable[Mapping], gaps: Mapping[str, int], today: str) -> list[Mapping]:
    """One SM's stores with Tier 1 gaps that are still to visit (today on): each store once, at its next call, in call
    order."""
    seen: set[str] = set()
    out = []
    for call in _in_call_order(calls):
        if call["date"] >= today and int(gaps.get(call["key"], 0) or 0) > 0 and call["key"] not in seen:
            seen.add(call["key"])
            out.append(call)
    return out
