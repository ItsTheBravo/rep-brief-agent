"""The deterministic store and question lookup (tools/store_lookup.py)."""
import csv
from pathlib import Path

import pytest

import store_lookup as lookup

CONFIG = Path(__file__).resolve().parents[1] / "config"
ALEX, Blake = "Alex Archer", "Blake Carter"
STORES = {
    "LR1621": ("Bannerc Lusk", "Bannerc", ALEX, 20261023001),
    "LR5486": ("Bannerd Lusk", "Bannerd", ALEX, 20261023002),
    "LR5690": ("Bannerh Lusk", "Bannerh", ALEX, 20261030001),
    "LR1653": ("Bannerf bannerr Hollins Cross Lusk", "Bannerf", ALEX, 20261030002),
    "LR5336": ("Bannerc Rush", "Bannerc", ALEX, 20261027001),
    "LR7713": ("Bannerq Rush", "Bannerq", ALEX, 20261103001),
    "LR5487": ("Bannerj Clontarf", "Bannerj", ALEX, 20261102001),
    "LR1787": ("Bannerj Clontarf Vernon", "Bannerj", ALEX, 20261026001),
    "LR6810": ("Bannerm (Post Office) alderford", "Bannerm", ALEX, 20261022001),
    "LR5478": ("Bannero alderford", "Bannero", ALEX, 20261026002),
    "LR9001": ("Bannerd Lusk Village", "Bannerd", Blake, 20261021001),
    "LR8801": ("Bannerg Meakstown", "Bannerg", ALEX, 20261104001),
    "LR8802": ("Bannero Bannerm Kilkenny", "Bannero", Blake, 20261104002),
    "LR8803": ("Bannerd Kilkenny", "Bannerd", ALEX, 20261104003),
    "LR8804": ("Bannerj Bannerp Celbridge", "Bannerj", Blake, 20261104004),
    "LR8805": ("Bannerc Celbridge Hollys", "Bannerc", ALEX, 20261104005),
}


def read(name):
    with open(CONFIG / name, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


@pytest.fixture(scope="module")
def tables():
    stores = {key: {"Store Name": name, "Badge": badge, "SM": sm, "Route Sort": sort}
              for key, (name, badge, sm, sort) in STORES.items()}
    word_map = {row["Heard"]: row["Meant"] for row in read("word_map.csv")}
    aliases = lookup.alias_table([{"StoreKey": key, **row} for key, row in stores.items()], word_map)
    return lookup.LookupTables(stores, aliases, lookup.intent_table(read("intents.csv"), word_map), word_map)


def ask(tables, text, viewer=ALEX):
    return lookup.resolve(text, tables, viewer)


def test_normalise_and_word_map():
    assert lookup.normalise("I'm at Bannerc, Lusk!  ") == "im at bannerc lusk"
    assert lookup.normalise("D’Arcy’s") == "darcys"
    word_map = {"banner c": "bannerc", "lust": "lusk", "bc": "bannerc"}
    assert lookup.apply_word_map(["banner", "c", "lust"], word_map) == ["bannerc", "lusk"]
    assert lookup.apply_word_map(["bc", "rush"], word_map) == ["bannerc", "rush"]
    assert lookup.prepared("", word_map) == "  "


def test_aliases_are_unique_and_kinds_are_right(tables):
    pairs = [(row["Alias"], row["StoreKey"]) for row in tables.aliases]
    assert len(pairs) == len(set(pairs))
    lusk = {(row["Alias"], row["Kind"]) for row in tables.aliases if row["StoreKey"] == "LR1621"}
    assert lusk == {("bannerc lusk", lookup.KIND_NAME), ("lusk", lookup.KIND_PLACE)}
    bannerm = {(row["Alias"], row["Kind"]) for row in tables.aliases if row["StoreKey"] == "LR6810"}
    assert bannerm == {("bannerm post office alderford", 1), ("bannerm alderford", 2), ("alderford", 3)}
    bannerf = {row["Alias"] for row in tables.aliases if row["StoreKey"] == "LR1653" and row["Kind"] == 3}
    assert bannerf == {"hollins", "lusk"}


def test_a_name_that_is_only_a_chain_is_no_alias():
    # LR3321 is called just "Bannerj": as a full name it beat every place word, so "the Bannerj in Walkinstown" opened it
    # (7 Nov 2026). It now opens by its code, from the picker or from a list.
    assert lookup.store_aliases("LR3321", "Bannerj", "BANNERJ") == []
    assert lookup.store_aliases("LR3323", "Bannerp", "") == []
    assert {row["Alias"] for row in lookup.store_aliases("LR3324", "Bannerj Walkinstown", "BANNERJ")} == {
        "bannerj walkinstown", "walkinstown"}


@pytest.mark.parametrize("text, status, store, section", [
    ("I'm at Bannerc Lusk, what do I need to know?", "store", "LR1621", "Brief"),
    ("bannerc lust what's missing", "store", "LR1621", "Missing"),
    ("LR1621", "store", "LR1621", "Brief"),
    ("lr 1621 how am I doing", "store", "LR1621", "KPIs"),
    ("bannerj clontarf", "store", "LR5487", "Brief"),
    ("Bannerj Clontarf Vernon last visit", "store", "LR1787", "LastVisit"),
    ("bannerm alderford talking points", "store", "LR6810", "Talk"),
    ("Bannerd Lusk Village activations", "store", "LR9001", "Activations"),
    ("bannerd lusk offers", "store", "LR5486", "Offers"),
    ("my calls today", "route", "", "Route"),
    ("help", "help", "", "Help"),
    ("hello there", "none", "", "Brief"),
    ("I'm at Bannerc Lusk today", "store", "LR1621", "Brief"),
    ("LR1621 help", "store", "LR1621", "Brief"),
])
def test_resolve(tables, text, status, store, section):
    result = ask(tables, text)
    assert (result.status, result.store, result.section) == (status, store, section)


def test_banner_rush_lists_the_rush_stores_and_never_guesses(tables):
    # No Bannern in Rush: never another chain's store, even when only one store is there.
    result = ask(tables, "I'm in Bannern Rush, what is my distribution")
    assert (result.status, result.candidates, result.section) == ("otherchain", ("LR5336", "LR7713"), "Distribution")
    assert (result.chain, result.matched) == ("bannern", "rush")
    assert lookup.reply_line(result.status, chain=result.chain, place=result.matched) == \
        "There's no Bannern in Rush on your list"


def test_a_chain_not_in_that_town_lists_even_one_store(tables):
    result = ask(tables, "Bannern Meakstown offers")
    assert (result.status, result.candidates, result.section) == ("otherchain", ("LR8801",), "Offers")


def test_similar_banner_names_are_different_chains(tables):
    assert lookup.chains_in(" bannerg meakstown ") == ["bannerg"]
    assert ask(tables, "Bannerj Meakstown").status == "otherchain"
    assert ask(tables, "Bannerg Meakstown").store == "LR8801"
    assert ask(tables, "euro bannerj meakstown").store == "LR8801"                 # the word map joins it
    assert ask(tables, "Bannerg Clontarf").status == "otherchain"


def test_a_store_with_two_chain_words_answers_to_either(tables):
    assert ask(tables, "Bannero Kilkenny").store == "LR8802"          # its first chain: an alias of its own
    result = ask(tables, "Bannerm Kilkenny")                             # its second chain: kept among Kilkenny's stores
    assert (result.status, result.store) == ("store", "LR8802")
    assert ask(tables, "Kilkenny").status == "candidates"            # no chain named: both Kilkenny stores


def test_chains_found_only_in_pilot_store_names_work_too(tables):
    assert ask(tables, "Bannerp Celbridge").store == "LR8804"          # Celbridge's store, kept for its Bannerp name
    assert ask(tables, "bannerr Lusk").store == "LR1653"
    result = ask(tables, "bannerr Rush")
    assert (result.status, result.chain, result.candidates) == ("otherchain", "bannerr", ("LR5336", "LR7713"))


def test_a_chain_is_never_a_place(tables):
    # "bannerp" was a place word in Bannerp stores' names, so it beat "rush" and listed the Bannerp stores (7 Nov 2026).
    assert not [row for row in tables.aliases if row["Kind"] == lookup.KIND_PLACE and row["Alias"] in lookup.CHAIN_NAMES]
    result = ask(tables, "Bannerp Rush")
    assert (result.status, result.chain, result.candidates) == ("otherchain", "bannerp", ("LR5336", "LR7713"))


def test_two_chains_named_keep_either_and_the_reply_names_the_longest(tables):
    assert ask(tables, "Bannern Bannerm Kilkenny").store == "LR8802"
    result = ask(tables, "Bannern or Banneri in Rush")
    assert (result.status, result.chain) == ("otherchain", "banneri")
    assert lookup.reply_line(result.status, chain=result.chain, place=result.matched) == \
        "There's no Banneri in Rush on your list"


def test_a_chain_where_the_sm_has_no_stores_names_no_other_sms_store(tables):
    result = ask(tables, "Bannern Meakstown", viewer=Blake)
    assert (result.status, result.store, result.candidates) == ("nochain", "", ())
    result = ask(tables, "Bannern Celbridge", viewer=Blake)              # only Blake's own Celbridge store, not Alex's
    assert (result.status, result.candidates) == ("otherchain", ("LR8804",))
    result = ask(tables, "Bannern Meakstown", viewer="")                 # outside the SM directory: every pilot store
    assert (result.status, result.candidates) == ("otherchain", ("LR8801",))
    assert ask(tables, "Bannerd Kilkenny", viewer=Blake).store == "LR8803"   # a named store still opens, anyone's


def test_chains_come_from_every_full_name():
    assert set(lookup.CHAIN_NAMES) >= set(lookup.FASCIA_WORDS.values())
    assert {"bannerp", "fresh", "bannerr"} <= set(lookup.CHAIN_NAMES) and "go" not in lookup.CHAIN_NAMES
    assert lookup.CHAINS[0] in ("bannera", "bannerh") and lookup.CHAINS[-1] == "bannerq"
    assert [len(chain) for chain in lookup.CHAINS] == sorted((len(chain) for chain in lookup.CHAINS), reverse=True)
    assert lookup.chains_in(" bannerm bannero mulhuddart ") == ["bannero", "bannerm"]
    assert lookup.chains_in(" bannerf bannere blanchardstown ") == ["bannere", "bannerf"]


def test_store_chains_are_read_from_the_alias_table(tables):
    assert tables.chains["LR8802"] == frozenset({"bannero", "bannerm"})
    assert tables.chains["LR1653"] == frozenset({"bannerf", "bannerr"})
    assert tables.chain_text("LR8802") == " bannerm bannero " and tables.chain_text("LR0000") == "  "


LISTED = ("LR1621", "LR5486", "LR5690")


@pytest.mark.parametrize("text, store, section", [
    ("2", "LR5486", "Missing"), ("number 2", "LR5486", "Missing"), ("the second one", "LR5486", "Missing"),
    ("2nd", "LR5486", "Missing"), ("one", "LR1621", "Missing"), ("the first", "LR1621", "Missing"),
    ("3 offers", "LR5690", "Offers"), ("number three, how am I doing", "LR5690", "KPIs"),
])
def test_a_number_picks_from_the_list_just_shown(tables, text, store, section):
    result = lookup.resolve(text, tables, ALEX, last_candidates=LISTED, last_section="Missing")
    assert (result.status, result.store, result.section) == ("store", store, section)


@pytest.mark.parametrize("text, listed", [
    ("6", LISTED), ("2 3", LISTED), ("2", ()), ("bannerj 2", LISTED), ("2 bannern", LISTED),
])
def test_anything_else_is_not_a_pick(tables, text, listed):
    assert lookup.resolve(text, tables, ALEX, last_candidates=listed, last_section="Missing").status == "none"


@pytest.mark.parametrize("text, last, status, store, section", [
    ("next one", "", "next", "", "Next"),                       # the next call, not the first store in the list
    ("tier 1", "", "none", "", "Distribution"),                 # a distribution question, not the first store
    ("tier 2", "LR1621", "store", "LR1621", "Distribution"),    # ...about the open store
    ("top 3", "", "none", "", "Before"),                        # what to know first, not the third store
    ("number 2 tier 3", "", "store", "LR5486", "Distribution"), # a number outside the question still picks
])
def test_a_number_inside_a_question_is_not_a_pick(tables, text, last, status, store, section):
    result = lookup.resolve(text, tables, ALEX, last, last_candidates=LISTED, last_section="Missing")
    assert (result.status, result.store, result.section) == (status, store, section)


def test_a_code_wins_over_a_pick_and_any_store_in_the_list_opens(tables):
    assert lookup.resolve("LR5336 2", tables, ALEX, last_candidates=LISTED).store == "LR5336"
    result = lookup.resolve("2", tables, Blake, last_candidates=("LR9001", "LR1621"))
    assert (result.status, result.store) == ("store", "LR1621")       # no lock: another SM's store opens too
    assert lookup.resolve("1", tables, ALEX, last_candidates=LISTED, last_section="Route").section == "Brief"
    assert lookup.resolve("1", tables, ALEX, last_candidates=("LR0000",)).status == "none"   # not in this week's brief


def test_a_named_store_wins_over_route_and_help(tables):
    result = ask(tables, "I'm in Rush today")
    assert (result.status, result.section) == ("candidates", "Brief")


@pytest.mark.parametrize("text, status, store, section", [
    ("what's missing?", "store", "LR1621", "Missing"),
    ("and what about the last visit", "store", "LR1621", "LastVisit"),
    ("ok show me the KPIs please", "store", "LR1621", "KPIs"),
    ("what's missing and last visit", "store", "LR1621", "Missing"),
    ("brief me", "store", "LR1621", "Brief"),
    ("bannerj clontarf what's missing", "store", "LR5487", "Missing"),     # a named store still wins
    ("Bannern Swords, what's missing?", "none", "", "Missing"),           # a store outside the pilot: never the open one
    ("LR9999 what's missing", "none", "", "Missing"),                    # an unknown LR code: never the open one
    ("hello there", "none", "", "Brief"),                                # no question at all
    ("my calls today", "route", "", "Route"),
    ("help", "help", "", "Help"),
])
def test_follow_up_questions_answer_for_the_open_store(tables, text, status, store, section):
    result = lookup.resolve(text, tables, "Alex Archer", last_store="LR1621")
    assert (result.status, result.store, result.section) == (status, store, section)


def test_follow_up_needs_an_open_pilot_store(tables):
    # Without an open pilot store the question is never answered for a store: it gets the route-level list instead.
    for last in ("", "LR0000"):
        result = lookup.resolve("what's missing", tables, "Alex Archer", last_store=last)
        assert (result.status, result.store) == ("gaps", "")


def test_a_town_lists_own_route_first_then_next_visit(tables):
    assert ask(tables, "lusk").candidates == ("LR1621", "LR5486", "LR5690", "LR1653", "LR9001")
    assert ask(tables, "lusk", viewer="Blake Carter").candidates[0] == "LR9001"


def test_same_text_same_answer(tables):
    assert all(ask(tables, "I'm at the Bannerc in Rush") == ask(tables, "I'm at the Bannerc in Rush") for _ in range(5))
    assert ask(tables, "I'm at the Bannerc in Rush").store == "LR5336"  # fillers (the, in, at, I'm) are dropped


def test_intent_phrases_are_stored_prepared_like_the_text(tables):
    rows = {row["Phrase"]: row["Match"] for row in tables.intents}
    assert rows["in stock"] == "stock" and rows["what do i need to know"] == "what do need to know"
    assert ask(tables, "what's in stock at bannerq rush").section == "Distribution"


def test_reply_titles_match_the_tiles():
    import rep_brief_logic as logic
    assert lookup.REPLY_TITLES == {"Brief": "Full brief", **logic.TILE_TITLES}
    assert set(lookup.ASK_PHRASES) == set(lookup.REPLY_TITLES)


@pytest.mark.parametrize("section", sorted(lookup.ASK_PHRASES))
def test_each_button_phrase_asks_for_its_own_section(tables, section):
    result = ask(tables, f"LR1621 {lookup.ASK_PHRASES[section]}")
    assert (result.status, result.store, result.section) == ("store", "LR1621", section)
    assert lookup.reply_line(result.status, result.store, "Bannerc Lusk", result.section) == \
        f"Bannerc Lusk (LR1621) · {lookup.REPLY_TITLES[section]}"


def test_every_intent_phrase_asks_for_its_own_section(tables):
    """No phrase is shadowed: each one, said on its own, gives its own section (prepared phrases never clash)."""
    sections: dict[str, set[str]] = {}
    for row in tables.intents:
        sections.setdefault(row["Match"], set()).add(row["Section"])
    assert {match: found for match, found in sections.items() if len(found) > 1} == {}
    wrong = [(row["Phrase"], lookup.section_for(f" {row['Match']} ", tables.intents)[0]) for row in tables.intents
             if lookup.section_for(f" {row['Match']} ", tables.intents)[0] != row["Section"]]
    assert wrong == []


@pytest.mark.parametrize("text, last, status, store, section, day", [
    ("my scorecard", "", "scorecard", "", "Scorecard", ""),
    ("how am I doing overall", "", "scorecard", "", "Scorecard", ""),
    ("my scorecard", "LR1621", "scorecard", "", "Scorecard", ""),          # route-level: never the open store
    ("how am I doing", "", "scorecard", "", "KPIs", ""),                   # store question, none open: the scorecard
    ("how am I doing", "LR1621", "store", "LR1621", "KPIs", ""),           # ...with a store open: its KPIs tile
    ("my scorecard at Bannerd Lusk", "", "store", "LR5486", "KPIs", ""),    # a named store gets its KPIs tile
    ("what's missing", "", "gaps", "", "Missing", ""),
    ("which stores have gaps", "LR1621", "gaps", "", "RouteGaps", ""),
    ("gaps on my route", "", "gaps", "", "RouteGaps", ""),
    ("stores with gaps bannerj clontarf", "", "store", "LR5487", "Missing", ""),
    ("Bannern Swords, what's missing?", "", "none", "", "Missing", ""),      # a store outside the pilot: no fallback
    ("LR9999 how am I doing", "", "none", "", "KPIs", ""),                 # an unknown LR code: no fallback
    ("next store", "LR1621", "next", "", "Next", ""),
    ("what's next", "", "next", "", "Next", ""),
    ("where to next", "", "next", "", "Next", ""),
    ("my calls tomorrow", "", "route", "", "Route", "tomorrow"),
    ("where am I on Thursday", "LR1621", "route", "", "Route", "thursday"),
    ("my calls today", "", "route", "", "Route", "today"),
    ("my route", "", "route", "", "Route", ""),
    ("Bannerc Lusk tomorrow", "", "store", "LR1621", "Brief", ""),
    ("what's missing tomorrow", "LR1621", "store", "LR1621", "Missing", ""),
])
def test_route_level_questions(tables, text, last, status, store, section, day):
    result = lookup.resolve(text, tables, "Alex Archer", last_store=last)
    assert (result.status, result.store, result.section, result.day) == (status, store, section, day)


CALLS = [
    {"key": "LR1621", "date": "2026-10-27", "order": 1}, {"key": "LR5486", "date": "2026-10-27", "order": 2},
    {"key": "LR5690", "date": "2026-10-27", "order": 3}, {"key": "LR1653", "date": "2026-10-29", "order": 1},
    {"key": "LR1621", "date": "2026-10-29", "order": 2},
]


def test_next_call_follows_the_open_store_then_today_then_the_next_day():
    assert lookup.next_call(CALLS, "LR1621", "2026-10-27") == (CALLS[1], 2, 3)
    assert lookup.next_call(list(reversed(CALLS)), "LR1621", "2026-10-27") == (CALLS[1], 2, 3)
    assert lookup.next_call(CALLS, "", "2026-10-27") == (CALLS[0], 1, 3)
    assert lookup.next_call(CALLS, "LR9001", "2026-10-27") == (CALLS[0], 1, 3)   # open store not on today's route
    assert lookup.next_call(CALLS, "LR5690", "2026-10-27") == (CALLS[3], 1, 2)   # last call today: next day's first
    assert lookup.next_call(CALLS, "", "2026-10-28") == (CALLS[3], 1, 2)
    assert lookup.next_call(CALLS, "LR1621", "2026-10-29") is None               # nothing after the last call


def test_gap_calls_are_stores_still_to_visit_each_once_in_call_order():
    gaps = {"LR1621": 2, "LR5690": 1, "LR1653": 0}
    assert lookup.gap_calls(CALLS, gaps, "2026-10-27") == [CALLS[0], CALLS[2]]
    assert lookup.gap_calls(CALLS, gaps, "2026-10-28") == [CALLS[4]]
    assert lookup.gap_calls(CALLS, gaps, "2026-10-30") == []


@pytest.mark.parametrize("word, expected", [
    ("", "2026-10-27"), ("today", "2026-10-27"), ("tomorrow", "2026-10-28"), ("tuesday", "2026-10-27"),
    ("wednesday", "2026-10-28"), ("sunday", "2026-11-01"), ("monday", "2026-11-02"),
])
def test_day_words_mean_today_tomorrow_or_the_next_such_day(word, expected):
    from datetime import date
    assert lookup.day_date(word, date(2026, 10, 27)).isoformat() == expected   # a Tuesday
