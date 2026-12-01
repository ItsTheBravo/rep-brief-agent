"""Build the Rep Brief app's weekly data: data/app_data.json and the files in data/app that the app loads.

    py tools\\build_app_data.py

The app (v3.1, 29 Oct 2026) opens on the signed-in user's data/app/open-<login>.json: core (every lookup table and
rule, each SM's calls and scorecard, each store's summary) and, for an SM, their own stores' tiles, in one call. Anyone
without an open file gets data/app/core.json. Another SM's tiles (data/app/tiles-<sm>.json) load the first time one of
their stores is opened, and the self-test cases (data/app/tests.json) when the self-test runs. The flow RepBriefFile
returns one of these files by name (tools/deploy_app.py file-flow). data/app_data.json is everything in one file, as
the 27 Oct 2026 app (v3.0) loads it through the flow RepBriefData; it is kept so that version still works if it is
restored. A new week needs no Studio re-import or republish: rebuild the extract, run this, and OneDrive syncs the
files in place. Everything the app needs to answer on the phone without a round trip per question is here: the
lookup tables and rules (tools/store_lookup.py, with the chains and the pick-by-number words since 7 Nov 2026), every
fixed reply text (tools/agent_replies.py), each SM's calls and scorecard, each store's tiles and chains, and the golden
phrases the app's self-test screen runs (with the list a pick is made from). Short keys keep the files small; KEYS
documents them.
"""
from __future__ import annotations

import csv
import html
import json
import re
from datetime import date
from pathlib import Path

import agent_replies as replies
import rep_brief_logic as logic
import store_lookup as lookup

ROOT = Path(__file__).resolve().parents[1]
BRIEF = ROOT / "data" / "brief.json"
GOLDEN = ROOT / "agent_kit" / "golden_phrases.csv"
TENANT = ROOT / "config" / "tenant.json"
OUT = ROOT / "data" / "app_data.json"
VERSION = 1        # data/app_data.json (the v3.0 app)
PARTS_VERSION = 2  # data/app/*.json (the v3.1 app)
TEST_KEYS = ("golden", "routeTests", "dayTests")
NOT_IN_A_NAME, MAX_NAME = (".", "/", "\\", ":", "%"), 64   # names RepBriefFile refuses (tools/deploy_app.py)
KEYS = {  # short key -> meaning, for whoever reads the file or the app's formulas
    "a": "alias (prepared)", "k": "LR code", "n": "name, or alias kind", "m": "intent match (prepared)", "s": "section",
    "o": "order", "h": "heard / headline", "w": "word", "t": "text / title", "v": "severity", "r": "rule", "u": "photo link",
    "c": "caption", "d": "date (ISO)", "sm": "SM", "rs": "route sort", "nv": "next visit", "ti": "top issue",
    "tv": "top issue severity", "g": "Tier 1 gaps", "gn": "gap note", "vn": "visit note", "rn": "range note", "l": "lines",
    "ab": "the store's about line (SM, visits, range)", "file": "the SM's tiles file in data/app",
    "owners": "|login|login| of the app owners (config/tenant.json app.owners): they get the View as picker",
    "own": "in an SM's open-<login> file: their tiles file's name, tiles and loggable lines, loaded with core",
    "ch": "a store's chains, ' bannerm bannero ' (every chain word in its full name)",
    "lc": "the list just shown (self-test: LR codes separated by |)", "lsc": "the list's question (self-test)",
}


def golden_rows() -> list[dict]:
    with GOLDEN.open(encoding="utf-8", newline="") as handle:
        return [{"p": r["Phrase"], "vs": r["Viewer SM"], "ls": r["Last Store"], "lc": r["Last Candidates"],
                 "lsc": r["Last Section"], "st": r["Expected Status"], "sk": r["Expected Store"],
                 "se": r["Expected Section"], "sc": r["Expected Candidates"]}
                for r in csv.DictReader(handle)]


def esc(text: str) -> str:
    """Text for the app's HTML (the app never escapes data text itself)."""
    return html.escape(str(text or ""), quote=False)


def fixed_html(text: str) -> str:
    """A fixed reply as HTML: the first paragraph is the reply line (bold); {placeholders} stay for the app to fill."""
    first, *rest = text.split("\n\n")
    return "".join([f"<div style='font-weight:600'>{esc(first)}</div>",
                    *(f"<div style='margin-top:10px'>{esc(p)}</div>" for p in rest)])


def line_html(text: str, severity: int) -> str:
    """One brief line, compact (about 10,000 lines a week): red dot for a problem, green for good news."""
    if severity == 2:
        return f"<font color='#DC3232'>&#9679;</font> {esc(text)}<br>"
    if severity == 0:
        return f"<font color='#7FD8A6'>&#8226; {esc(text)}</font><br>"
    return f"&#8226; {esc(text)}<br>"


def scorecard_html(sm: dict, data_note: str) -> str:
    about = f"{sm['sm']} · {logic.plural(int(sm['stores']), 'store')}" + (
        f" · covering {sm['covering']}'s calls" if sm.get("covering") else "")
    lines = "".join(line_html(l["text"], l["severity"]) for l in sm.get("scorecard", []))
    return (f"<div style='font-weight:600'>{esc(lookup.REPLIES['scorecard'])}</div>"
            f"<div style='color:#A9B4C2;font-size:19px'>{esc(about)}</div>{lines}"
            f"<div style='color:#A9B4C2;font-size:19px;margin-top:10px'>{esc(replies.SCORECARD_NOTE)}</div>"
            f"<div style='color:#6B7684;font-size:17px'>{esc(data_note)}</div>")


def route_tests(brief: dict) -> list[dict]:
    """Expected next call and stores with gaps for each SM on each route day (and before and after the window), with
    nothing open and with each of the day's first calls open: the app's self-test runs its own formulas on these."""
    days = sorted({c["date"] for c in brief["route"]})
    gaps = {s["key"]: len(s.get("tier1_missing") or []) for s in brief["stores"]}
    before, after = "2026-01-01", "2099-12-31"
    out = []
    for sm in sorted({c["sm"] for c in brief["route"]}):
        calls = [{"key": c["key"], "date": c["date"], "order": int(c["order"])} for c in brief["route"] if c["sm"] == sm]
        for day in [before, *days, after]:
            todays = [c["key"] for c in calls if c["date"] == day][:2]
            for last in ["", *todays]:
                picked = lookup.next_call(calls, last, day)
                out.append({"sm": sm, "d": day, "l": last,
                            "nx": "" if picked is None else f"{picked[0]['key']}|{picked[1]}|{picked[2]}|{picked[0]['date']}",
                            "gp": "|".join(c["key"] for c in lookup.gap_calls(calls, gaps, day))})
    return out


def app_data(brief: dict) -> dict:
    build = brief["build"]
    found = brief["lookup"]
    texts = {**replies.fixed_replies(), "scorecard-note": replies.SCORECARD_NOTE,
             **{f"title|{k}": v for k, v in lookup.REPLY_TITLES.items()},
             **{f"reply|{k}": v for k, v in lookup.REPLIES.items()},
             **{f"ask|{k}": v for k, v in lookup.ASK_PHRASES.items()}}
    gaps = {s["key"]: len(s.get("tier1_missing") or []) for s in brief["stores"]}
    allowed = sorted(lookup.FOLLOW_UP_WORDS | {w for r in found["intents"] for w in r["Match"].split(" ")})
    chains = lookup.LookupTables({}, found["aliases"], found["intents"], found["word_map"])
    return {
        "v": VERSION,
        "build": {"builtAt": build["Built At"], "windowStart": build["Window Start"], "windowEnd": build["Window End"],
                  "planEnd": build.get("Plan End", build["Window End"]), "dataWeek": build["Data Week"],
                  "dataNote": build["Data Note"], "pilot": build["Pilot"]},
        "rules": {"defaultSection": lookup.DEFAULT_SECTION, "maxCandidates": lookup.MAX_CANDIDATES,
                  "maxGapCalls": lookup.MAX_GAP_CALLS, "staleDays": replies.STALE_DAYS,
                  "noStore": [{"s": s, "st": lookup.NO_STORE_STATUS[s], "ss": lookup.STORE_SECTION_FOR.get(s, lookup.DEFAULT_SECTION)}
                              for s in sorted(lookup.NO_STORE_SECTIONS)],
                  "fallback": [{"s": s, "st": st} for s, st in sorted(lookup.ROUTE_FALLBACK.items())],
                  "dayWords": [{"w": w, "o": i} for i, w in enumerate(lookup.DAY_WORDS)],
                  # Chains in naming order (o), how a reply names them (d); picking from a list by its number.
                  "chains": [{"w": c, "d": lookup.CHAIN_NAMES[c], "o": i} for i, c in enumerate(lookup.CHAINS)],
                  "pick": [{"w": w, "n": n} for w, n in lookup.PICK_WORDS.items()],
                  "pickFiller": sorted(lookup.PICK_FILLER),
                  "outcomeSections": list(logic.OUTCOME_SECTIONS), "infoRules": sorted(logic.INFO_RULES),
                  "outcomes": list(logic.OUTCOME_CHOICES), "looksWrong": logic.LOOKS_WRONG},
        "texts": [{"k": k, "t": v} for k, v in texts.items()],
        "html": [{"k": k, "t": fixed_html(v)} for k, v in replies.fixed_replies().items() if "\n\n" in v],
        "sections": [{"s": s, "o": o, "t": logic.TILE_TITLES[s]} for s, o in logic.SECTION_ORDER.items()],
        "wordMap": [{"h": h, "m": m} for h, m in found["word_map"].items()],
        # rk: one number that sorts exactly as store_lookup ranks a match (most words, then most characters, then
        # table order for intents; lowest kind, then most words, then most characters for aliases).
        "intents": [{"m": r["Match"], "s": r["Section"], "o": int(r["Order"]),
                     "rk": -len(r["Match"].split(" ")) * 1_000_000 - len(r["Match"]) * 1_000 + int(r["Order"])}
                    for r in found["intents"]],
        "followUp": [{"w": w} for w in sorted(lookup.FOLLOW_UP_WORDS)],
        "allowed": allowed,
        "aliases": [{"a": r["Alias"], "k": r["StoreKey"], "n": int(r["Kind"]),
                     "rk": int(r["Kind"]) * 1_000_000 - len(r["Alias"].split(" ")) * 1_000 - len(r["Alias"])}
                    for r in found["aliases"]],
        "sms": [{"sm": s["sm"], "login": (s.get("login") or "").lower(), "stores": int(s["stores"]),
                 "covering": s.get("covering") or "", "score": [{"t": l["text"], "v": l["severity"]} for l in s.get("scorecard", [])],
                 "html": scorecard_html(s, build["Data Note"])}
                for s in brief["sms"]],
        "route": [{"sm": c["sm"], "d": c["date"], "o": int(c["order"]), "k": c["key"], "g": gaps[c["key"]]}
                  for c in brief["route"]],
        "stores": [{"k": s["key"], "n": s["name"], "nh": esc(s["name"]), "sm": s["sm"], "rs": int(s["route_sort"]),
                    "ch": chains.chain_text(s["key"]),
                    "nv": s["next_visit"], "lb": s["label"], "ti": esc(s["top_issue"]), "tv": s["top_issue_severity"],
                    "g": len(s.get("tier1_missing") or []), "gn": esc(s.get("gap_note", "")),
                    "ab": esc(f"{s['sm']} · {s['visit_note']} · {s['range_note']}"),
                    "tiles": [{"s": t["section"], "h": esc(t["headline"]), "c": esc(t["caption"]), "v": t["severity"],
                               "o": t["order"], "l": "".join(line_html(l["text"], l["severity"]) + (
                                   f"<a href='{l['link']}'>Photo</a><br>" if l.get("link") else "") for l in t["lines"])}
                              for t in t_sorted(s["tiles"])],
                    "log": [{"s": t["section"], "t": l["text"], "r": l["rule"]} for t in t_sorted(s["tiles"])
                            for l in t["lines"] if logic.can_log_outcome(t["section"], l["rule"])]}
                   for s in brief["stores"]],
        "golden": golden_rows(),
        "routeTests": route_tests(brief),
        "dayTests": [{"t": today, "w": word, "d": lookup.day_date(word, date.fromisoformat(today)).isoformat()}
                     for today in ("2026-10-26", "2026-10-27", "2026-10-31", "2026-11-01") for word in lookup.DAY_WORDS],
    }


def t_sorted(tiles: list[dict]) -> list[dict]:
    return sorted(tiles, key=lambda t: t["order"])


def tile_file(sm: str) -> str:
    """The name of an SM's tiles file in data/app (and the name the app asks RepBriefFile for)."""
    return "tiles-" + re.sub(r"[^a-z0-9]+", "-", sm.lower()).strip("-")


def open_file(login: str) -> str:
    """The name of a user's opening file in data/app: 'open-' and their login, lower case, with @ and . as hyphens. The
    app works the same name out from User().Email (build_app_screen.OPEN_NAME); tests/test_app_data.py keeps them in step."""
    return "open-" + login.strip().lower().replace("@", "-").replace(".", "-")


def owner_logins() -> list[str]:
    """The app's owners (config/tenant.json app.owners), lower case."""
    try:
        listed = json.loads(TENANT.read_text(encoding="utf-8")).get("app", {}).get("owners", [])
    except (OSError, ValueError):
        listed = []
    return sorted({str(login).strip().lower() for login in listed if str(login).strip()})


def owners() -> str:
    """'|login|login|' of the app's owners (config/tenant.json app.owners), or '' if none are listed."""
    logins = owner_logins()
    return "|" + "|".join(logins) + "|" if logins else ""


def app_parts(data: dict) -> dict[str, dict]:
    """The full app data split as the v3.1 app loads it: 'core' (every lookup table and rule, each SM's calls and
    scorecard, each store's summary, no tiles); 'tiles-<sm>' with each SM's stores' tiles and loggable lines (another
    SM's are loaded the first time one of their stores is opened); 'tests' with the self-test cases (loaded when the
    self-test runs); and 'open-<login>' for each SM and owner: core, plus an SM's own tiles under 'own', so the app
    opens with one call (an SM's tiles cost a second call of about 2 s, measured 29 Oct 2026). Anyone without an open
    file gets core. Together the core, tiles and tests files hold exactly what the full file holds."""
    files = {s["sm"]: tile_file(s["sm"]) for s in data["sms"]}
    if len(set(files.values())) != len(files):
        raise SystemExit("Two SMs' names give the same tiles file name: " + ", ".join(sorted(files)))
    unknown = sorted({s["sm"] for s in data["stores"]} - set(files))
    if unknown:
        raise SystemExit("Stores belong to SMs missing from the SM list: " + ", ".join(unknown))
    core = {key: value for key, value in data.items() if key not in ("stores", "sms", *TEST_KEYS)}
    core.update(v=PARTS_VERSION, owners=owners(),
                sms=[{**s, "file": files[s["sm"]]} for s in data["sms"]],
                stores=[{key: value for key, value in s.items() if key not in ("tiles", "log")} for s in data["stores"]])
    parts = {"core": core, "tests": {"v": PARTS_VERSION, **{key: data[key] for key in TEST_KEYS}}}
    for sm, name in files.items():
        mine = [s for s in data["stores"] if s["sm"] == sm]
        parts[name] = {"v": PARTS_VERSION, "sm": sm,
                       "tiles": [{"k": s["k"], **tile} for s in mine for tile in s["tiles"]],
                       "log": [{"k": s["k"], **line} for s in mine for line in s["log"]]}
    opening = {open_file(s["login"]): {**core, "own": {"file": files[s["sm"]], "tiles": parts[files[s["sm"]]]["tiles"],
                                                       "log": parts[files[s["sm"]]]["log"]}}
               for s in data["sms"] if s["login"]}
    if len(opening) != sum(1 for s in data["sms"] if s["login"]):
        raise SystemExit("Two SMs' logins give the same open file name")
    for login in owner_logins():
        opening.setdefault(open_file(login), core)   # an owner who is also an SM keeps their own stores
    parts.update(opening)
    bad = [name for name in parts if not 0 < len(name) <= MAX_NAME or any(c in name for c in NOT_IN_A_NAME)]
    if bad:
        raise SystemExit("File names RepBriefFile would refuse: " + ", ".join(bad))
    return parts


def dump(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def build(brief_path: Path = BRIEF, out: Path = OUT, parts_dir: Path | None = None) -> Path:
    """Write the full file (out) and the app's files (parts_dir, by default the folder 'app' beside out). Files are
    overwritten in place, so OneDrive keeps their IDs; a tiles file for an SM who has left the pilot is removed."""
    data = app_data(json.loads(brief_path.read_text(encoding="utf-8")))
    out.write_text(dump(data), encoding="utf-8")
    folder = parts_dir or out.parent / "app"
    folder.mkdir(parents=True, exist_ok=True)
    parts = app_parts(data)
    for old in folder.glob("*.json"):
        if old.stem not in parts:
            old.unlink()
    for name, part in parts.items():
        (folder / f"{name}.json").write_text(dump(part), encoding="utf-8")
    return out


if __name__ == "__main__":
    path = build()
    sizes = {p.stem: p.stat().st_size for p in (path.parent / "app").glob("*.json")}
    tiles = [size for name, size in sizes.items() if name.startswith("tiles-")]
    opening = [size for name, size in sizes.items() if name.startswith("open-")]
    print(f"Wrote {path} ({path.stat().st_size / 1e6:.2f} MB) and {len(sizes)} files in {path.parent / 'app'}: "
          f"core {sizes['core'] / 1e3:.0f} KB, tests {sizes['tests'] / 1e3:.0f} KB, "
          f"{len(tiles)} tiles files {min(tiles) / 1e3:.0f}-{max(tiles) / 1e3:.0f} KB, "
          f"{len(opening)} open files {min(opening) / 1e3:.0f}-{max(opening) / 1e3:.0f} KB")
