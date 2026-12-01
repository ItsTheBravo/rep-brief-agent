"""data/app_data.json and data/app/*.json (tools/build_app_data.py): everything the app needs to answer on the phone,
taken unchanged from this week's brief and the shared Python rules."""
import json
import re

import pytest

import agent_replies as replies
import build_app_data
import rep_brief_logic as logic
import store_lookup as lookup


def built(tmp_path) -> tuple[dict, dict]:
    data = json.loads(build_app_data.build(out=tmp_path / "app.json").read_text(encoding="utf-8"))
    return data, json.loads(build_app_data.BRIEF.read_text(encoding="utf-8"))


def test_app_data_is_this_weeks_brief(tmp_path):
    data, brief = built(tmp_path)
    assert data["v"] == build_app_data.VERSION
    assert (data["build"]["builtAt"], data["build"]["windowEnd"]) == (brief["build"]["Built At"], brief["build"]["Window End"])
    assert [s["k"] for s in data["stores"]] == [s["key"] for s in brief["stores"]]
    assert len(data["route"]) == len(brief["route"]) and len(data["aliases"]) == len(brief["lookup"]["aliases"])
    first, source = data["stores"][0], brief["stores"][0]
    assert [t["s"] for t in first["tiles"]] == [t["section"] for t in sorted(source["tiles"], key=lambda t: t["order"])]
    bullets = sum(t["l"].count("&#8226;") + t["l"].count("&#9679;") for s in data["stores"] for t in s["tiles"])
    assert bullets == sum(len(t["lines"]) for s in brief["stores"] for t in s["tiles"])
    assert {s["sm"]: [l["t"] for l in s["score"]] for s in data["sms"]} == \
        {s["sm"]: [l["text"] for l in s["scorecard"]] for s in brief["sms"]}
    assert all("<" not in s["n"] or s["nh"] != s["n"] for s in data["stores"])


def test_app_data_carries_every_rule_and_reply_text(tmp_path):
    data, _ = built(tmp_path)
    texts = {t["k"]: t["t"] for t in data["texts"]}
    assert texts.items() >= replies.fixed_replies().items()
    assert all(texts[f"title|{k}"] == v for k, v in lookup.REPLY_TITLES.items())
    assert all(texts[f"ask|{k}"] == v for k, v in lookup.ASK_PHRASES.items())
    rules = data["rules"]
    assert {r["s"]: (r["st"], r["ss"]) for r in rules["noStore"]} == \
        {s: (lookup.NO_STORE_STATUS[s], lookup.STORE_SECTION_FOR.get(s, lookup.DEFAULT_SECTION)) for s in lookup.NO_STORE_SECTIONS}
    assert {r["s"]: r["st"] for r in rules["fallback"]} == lookup.ROUTE_FALLBACK
    assert [w["w"] for w in sorted(rules["dayWords"], key=lambda w: w["o"])] == list(lookup.DAY_WORDS)
    assert (rules["outcomes"], rules["looksWrong"]) == (list(logic.OUTCOME_CHOICES), logic.LOOKS_WRONG)
    assert sorted(w["w"] for w in data["followUp"]) == sorted(lookup.FOLLOW_UP_WORDS)
    assert [(c["w"], c["d"]) for c in sorted(rules["chains"], key=lambda c: c["o"])] == \
        [(c, lookup.CHAIN_NAMES[c]) for c in lookup.CHAINS]
    assert {p["w"]: p["n"] for p in rules["pick"]} == lookup.PICK_WORDS
    assert set(rules["pickFiller"]) == lookup.PICK_FILLER
    assert {"otherchain-head", "nochain"} <= {t["k"] for t in data["html"]}


def test_the_app_data_alone_resolves_every_golden_phrase(tmp_path):
    """What the app has gives every golden answer, picks after the list given. The alias kind (n) and each store's
    chains (ch) are the ones the app reads."""
    data, _ = built(tmp_path)
    tables = lookup.LookupTables(
        {s["k"]: {"Store Name": s["n"], "SM": s["sm"], "Route Sort": s["rs"]} for s in data["stores"]},
        [{"Alias": a["a"], "StoreKey": a["k"], "Kind": a["n"]} for a in data["aliases"]],
        [{"Match": i["m"], "Section": i["s"], "Order": i["o"]} for i in data["intents"]],
        {w["h"]: w["m"] for w in data["wordMap"]},
        {s["k"]: frozenset(lookup.chains_in(s["ch"])) for s in data["stores"] if s["ch"].strip()})
    assert all(a["n"] == a["rk"] // 1_000_000 + 1 for a in data["aliases"])
    derived = lookup.LookupTables(tables.stores, tables.aliases, tables.intents).chains
    assert tables.chains == {key: chains for key, chains in derived.items() if chains}
    assert len(data["golden"]) >= 2 * len(data["stores"])   # two per store at least, so it follows the window, not a fixed count
    assert {row["sk"] for row in data["golden"] if row["st"] == "store"} == {s["k"] for s in data["stores"]}
    for row in data["golden"]:
        got = lookup.resolve(row["p"], tables, row["vs"], row["ls"], tuple(filter(None, row["lc"].split("|"))), row["lsc"])
        assert (got.status, got.section) == (row["st"], row["se"]), row["p"]
        if row["st"] == "store":
            assert got.store == row["sk"], row["p"]
        if row["st"] in ("candidates", "otherchain"):
            assert set(got.candidates) <= set(row["sc"].split("|")), row["p"]
        if row["st"] == "nochain":
            assert got.candidates == (), row["p"]


def test_single_number_ranks_sort_exactly_like_the_lookup(tmp_path):
    """The app sorts by one number (rk); it must order matches exactly as store_lookup's tuples do."""
    data, _ = built(tmp_path)
    intents = sorted(data["intents"], key=lambda i: i["rk"])
    assert intents == sorted(data["intents"], key=lambda i: (-len(i["m"].split(" ")), -len(i["m"]), i["o"]))
    aliases = sorted(data["aliases"], key=lambda a: (a["rk"], a["k"]))
    assert aliases == sorted(data["aliases"], key=lambda a: ((a["n"], -len(a["a"].split(" ")), -len(a["a"])), a["k"]))
    assert len({a["rk"] for a in data["aliases"]}) == len({(a["n"], len(a["a"].split(" ")), len(a["a"])) for a in data["aliases"]})
    stores = {s["k"] for s in data["stores"]}
    assert all(a["k"] in stores for a in data["aliases"])   # the app skips store_lookup's "alias for a pilot store" check
    assert len({s["rs"] for s in data["stores"]}) == len(data["stores"]) and max(s["rs"] for s in data["stores"]) < 10 ** 13
    assert set(data["allowed"]) == lookup.FOLLOW_UP_WORDS | {w for i in data["intents"] for w in i["m"].split(" ")}


def test_self_test_cases_come_from_the_python_helpers(tmp_path):
    data, brief = built(tmp_path)
    assert {t["sm"] for t in data["routeTests"]} == {c["sm"] for c in brief["route"]}
    some = next(t for t in data["routeTests"] if t["l"] and t["nx"])
    key, number, count, day = some["nx"].split("|")
    assert int(number) >= 1 and int(count) >= int(number) and day >= some["d"]
    assert len(data["dayTests"]) == 4 * len(lookup.DAY_WORDS)


def test_app_data_stays_small_enough_to_load_once(tmp_path):
    path = build_app_data.build(out=tmp_path / "app.json")
    assert path.stat().st_size < 3_000_000


def app_files(tmp_path) -> tuple[dict, dict[str, dict]]:
    path = build_app_data.build(out=tmp_path / "app.json")
    return (json.loads(path.read_text(encoding="utf-8")),
            {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (tmp_path / "app").glob("*.json")})


def test_the_app_files_hold_exactly_the_full_data(tmp_path):
    """core + every SM's tiles + tests put back together are the full file: the split loses and adds nothing."""
    full, parts = app_files(tmp_path)
    core, tests = parts.pop("core"), parts.pop("tests")
    tiles_parts = {name: part for name, part in parts.items() if name.startswith("tiles-")}
    assert core["v"] == tests["v"] == build_app_data.PARTS_VERSION
    assert set(tests) == {"v", *build_app_data.TEST_KEYS} and all(tests[k] == full[k] for k in build_app_data.TEST_KEYS)
    assert {s["file"] for s in core["sms"]} == set(tiles_parts)
    tiles = {k: [] for k in (s["k"] for s in core["stores"])}
    logs = {k: [] for k in tiles}
    for name, part in tiles_parts.items():
        assert part["v"] == build_app_data.PARTS_VERSION and build_app_data.tile_file(part["sm"]) == name
        for tile in part["tiles"]:
            tiles[tile.pop("k")].append(tile)
        for line in part["log"]:
            logs[line.pop("k")].append(line)
    rebuilt = {**{k: v for k, v in core.items() if k not in ("owners",)}, "v": full["v"],
               "sms": [{k: v for k, v in s.items() if k != "file"} for s in core["sms"]],
               "stores": [{**s, "tiles": tiles[s["k"]], "log": logs[s["k"]]} for s in core["stores"]],
               **{k: tests[k] for k in build_app_data.TEST_KEYS}}
    assert rebuilt == full


def test_each_sm_file_holds_only_their_own_stores(tmp_path):
    full, parts = app_files(tmp_path)
    owner = {s["k"]: s["sm"] for s in full["stores"]}
    for name, part in parts.items():
        if name.startswith("tiles-"):
            assert re.fullmatch(r"tiles-[a-z0-9-]+", name)   # RepBriefFile refuses names with . / or \
            assert {owner[t["k"]] for t in part["tiles"]} <= {part["sm"]}
            assert {owner[l["k"]] for l in part["log"]} <= {part["sm"]}
    assert sum(len(p["tiles"]) for n, p in parts.items() if n.startswith("tiles-")) == sum(len(s["tiles"]) for s in full["stores"])


def test_the_first_load_is_well_under_the_full_file(tmp_path):
    """Opening the app loads one open file (core and the SM's own tiles); that must stay well under v3.0's one file."""
    build_app_data.build(out=tmp_path / "app.json")
    sizes = {p.stem: p.stat().st_size for p in (tmp_path / "app").glob("*.json")}
    biggest_open = max(size for name, size in sizes.items() if name.startswith("open-"))
    assert biggest_open < 0.5 * (tmp_path / "app.json").stat().st_size


def test_each_open_file_is_core_and_the_users_own_tiles(tmp_path):
    full, parts = app_files(tmp_path)
    core = parts["core"]
    sms = {s["login"]: s for s in core["sms"] if s["login"]}
    opening = {name: part for name, part in parts.items() if name.startswith("open-")}
    expected = {build_app_data.open_file(login) for login in [*sms, *build_app_data.owner_logins()]}
    assert set(opening) == expected
    for login, sm in sms.items():
        part = dict(opening[build_app_data.open_file(login)])
        own = part.pop("own")
        assert part == core   # the rest is core, unchanged
        tiles = parts[sm["file"]]
        assert own == {"file": sm["file"], "tiles": tiles["tiles"], "log": tiles["log"]}
    for login in set(build_app_data.owner_logins()) - set(sms):
        assert opening[build_app_data.open_file(login)] == core   # an owner who isn't an SM gets core only


def test_open_file_names_follow_the_apps_formula():
    """The app asks for "open-" & Substitute(Substitute(Lower(User().Email), "@", "-"), ".", "-"); Python must agree."""
    import build_app_screen
    assert build_app_screen.OPEN_NAME == '"open-" & Substitute(Substitute(Lower(User().Email), "@", "-"), ".", "-")'
    power_fx = lambda email: "open-" + email.lower().replace("@", "-").replace(".", "-")
    for email in ("alex.archer@example.com", "owner@example.com", "otto.carter@example.com"):
        assert build_app_data.open_file(email) == power_fx(email)


def test_two_logins_that_give_one_open_name_stop_the_build():
    data = build_app_data.app_data(json.loads(build_app_data.BRIEF.read_text(encoding="utf-8")))
    first = data["sms"][0]
    data["sms"] = [*data["sms"], {**first, "sm": "Someone Else", "login": first["login"].replace(".", "-", 1)}]
    with pytest.raises(SystemExit, match="same open file name"):
        build_app_data.app_parts(data)


def test_a_tiles_file_for_an_sm_who_left_is_removed(tmp_path):
    folder = tmp_path / "app"
    folder.mkdir()
    (folder / "tiles-someone-who-left.json").write_text("{}", encoding="utf-8")
    (folder / "notes.txt").write_text("kept", encoding="utf-8")
    build_app_data.build(out=tmp_path / "app.json")
    assert not (folder / "tiles-someone-who-left.json").exists() and (folder / "notes.txt").exists()


def test_owners_come_from_the_tenant_config(tmp_path, monkeypatch):
    config = tmp_path / "tenant.json"
    config.write_text(json.dumps({"app": {"owners": [" B@Example.com ", "a@example.com", ""]}}), encoding="utf-8")
    monkeypatch.setattr(build_app_data, "TENANT", config)
    assert build_app_data.owners() == "|a@example.com|b@example.com|"
    monkeypatch.setattr(build_app_data, "TENANT", tmp_path / "missing.json")
    assert build_app_data.owners() == ""


def test_two_sms_whose_names_give_one_file_name_stop_the_build(tmp_path):
    data = build_app_data.app_data(json.loads(build_app_data.BRIEF.read_text(encoding="utf-8")))
    data["sms"] = [*data["sms"], {**data["sms"][0], "sm": data["sms"][0]["sm"].upper() + "!"}]
    with pytest.raises(SystemExit, match="same tiles file name"):
        build_app_data.app_parts(data)
