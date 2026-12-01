"""Build the Copilot Studio agent kit data from the extract: agent_kit/Rep_Brief_Agent_Data.xlsx.

    py tools/build_golden_set.py
    py tools/build_agent_kit.py

The workbook holds everything the Office Script (agent_kit/RepBriefAnswer.ts) needs to answer a message: the lookup
tables, the SM directory, and every reply already written (tools/agent_replies.py). Each week, upload it over last
week's copy; the script, flow and topic don't change. Also writes agent_kit/sample_replies.md (a few replies exactly as
the agent sends them, for review) and the Copilot Studio evaluation test sets (agent_kit/evaluation/test_set_NN.csv:
Question, Expected response; up to 100 cases each), whose expected responses are the full replies for this week's data.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from openpyxl import Workbook

import agent_replies as replies
import build_app_data as app_data
import store_lookup as lookup
import xlsx_house as house

ROOT = Path(__file__).resolve().parents[1]
BRIEF = ROOT / "data" / "brief.json"
OUT = ROOT / "agent_kit"
WORKBOOK = OUT / "Rep_Brief_Agent_Data.xlsx"
SAMPLES = OUT / "sample_replies.md"
GOLDEN = OUT / "golden_phrases.csv"
EVALUATION = OUT / "evaluation"
SCRIPT = OUT / "RepBriefAnswer.ts"
OSTS = OUT / "RepBriefAnswer.osts"
SCRIPT_PARAMETERS = ("text", "login", "lastStore", "today", "lastCandidates", "lastSection", "viewAs")
# Optional (default ""), so a flow saved before the parameter was added still runs the script.
OPTIONAL_PARAMETERS = ("viewAs",)
SCRIPT_RESULT = ("status", "store", "section", "candidates", "reply", "sm", "build", "viewas")
EXCEL_CELL_LIMIT = 32767
CASES_PER_FILE = 100   # Copilot Studio: a test set holds up to 100 test cases
TEXT = (None, 30, False)


def osts(source: str) -> dict:
    """The Office Script as Excel saves it (.osts): copy it into OneDrive's Documents/Office Scripts folder and it
    appears in Excel's Automate tab and in Power Automate's Run script action, with these parameters and outputs."""
    parameter_info = {
        "version": 1,
        "originalParameterOrder": [{"name": name, "index": index} for index, name in enumerate(SCRIPT_PARAMETERS)],
        "parameterSchema": {"type": "object",
                            "required": [name for name in SCRIPT_PARAMETERS if name not in OPTIONAL_PARAMETERS],
                            "properties": {name: {"type": "string", **({"default": ""} if name in OPTIONAL_PARAMETERS
                                                                       else {})} for name in SCRIPT_PARAMETERS}},
        "returnSchema": {"type": "object", "properties": {"result": {
            "type": "object", "properties": {name: {"type": "string"} for name in SCRIPT_RESULT}}}},
        "signature": {"comment": "", "parameters": [{"name": "workbook", "comment": ""},
                                                    *({"name": name, "comment": ""} for name in SCRIPT_PARAMETERS)]},
    }
    compact = {"separators": (",", ":"), "ensure_ascii": False}
    return {"version": "0.3.0", "body": source.replace("\r\n", "\n"),
            "description": "Rep Brief: answer one message with the fixed store lookup. No AI.",
            "noCodeMetadata": None, "parameterInfo": json.dumps(parameter_info, **compact),
            "apiInfo": json.dumps({"variant": "synchronous", "variantVersion": 2}, **compact)}


def write_osts(path: Path = OSTS) -> Path:
    path.write_text(json.dumps(osts(SCRIPT.read_text(encoding="utf-8")), ensure_ascii=False, separators=(",", ":")),
                    encoding="utf-8")
    return path


def table_specs(brief: dict, data: replies.AgentData) -> list[tuple[str, str, list[str], list[list], dict]]:
    """(table, what it holds, headers, rows, column formats) in sheet order."""
    stores = sorted(brief["stores"], key=lambda s: s["route_sort"])
    found = brief["lookup"]
    reply_rows = [[key, text] for key, text in data.replies.items()]
    route_rows = [[sm, day, text] for (sm, day), text in sorted(data.routes.items())]
    call_rows = [[sm, call["date"], int(call["order"]), call["key"]]
                 for sm, calls in sorted(data.calls.items()) for call in sorted(calls, key=lambda c: (c["date"], c["order"]))]
    settings = [
        ["Built At", brief["build"]["Built At"]], ["Data Note", brief["build"]["Data Note"]],
        ["Window Start", brief["build"]["Window Start"]], ["Window End", brief["build"]["Window End"]],
        ["Pilot", brief["build"]["Pilot"]], ["Default Section", lookup.DEFAULT_SECTION],
        ["No Store Sections", "|".join(sorted(lookup.NO_STORE_SECTIONS))], ["Max Candidates", str(lookup.MAX_CANDIDATES)],
        ["No Store Status", "|".join(f"{k}={v}" for k, v in sorted(lookup.NO_STORE_STATUS.items()))],
        ["Store Section For", "|".join(f"{k}={v}" for k, v in sorted(lookup.STORE_SECTION_FOR.items()))],
        ["Route Fallback", "|".join(f"{k}={v}" for k, v in sorted(lookup.ROUTE_FALLBACK.items()))],
        ["Day Words", "|".join(lookup.DAY_WORDS)], ["Max Gap Calls", str(lookup.MAX_GAP_CALLS)],
        ["Stale Days", str(replies.STALE_DAYS)], ["Reply Sections", "|".join(lookup.REPLY_TITLES)],
        ["Chains", "|".join(f"{chain}={lookup.CHAIN_NAMES[chain]}" for chain in lookup.CHAINS)],
        ["Pick Words", "|".join(f"{word}={number}" for word, number in lookup.PICK_WORDS.items())],
        ["Pick Filler", "|".join(sorted(lookup.PICK_FILLER))],
        ["Owners", "|" + "|".join(sorted(data.owners)) + "|" if data.owners else ""],
    ]
    return [
        ("Stores", "One row per pilot store: who owns it, next-visit order, the line shown when a rep must pick, its "
                   "Tier 1 gaps and its chains (every chain word in its full name).",
         ["Key", "Name", "SM", "RouteSort", "Option", "Tier1Gaps", "GapNote", "Chains"],
         [[s["key"], s["name"], s["sm"], int(s["route_sort"]), replies.option_line(s), len(s.get("tier1_missing") or []),
           s.get("gap_note", ""), data.tables.chain_text(s["key"]).strip()] for s in stores],
         {"Key": (None, 12, False), "Name": (None, house.NAME_WIDTH, False), "SM": TEXT,
          "RouteSort": ("0", 18, False), "Option": (None, house.NOTE_WIDTH, False), "Tier1Gaps": (house.COUNT, 12, False),
          "GapNote": (None, house.NOTE_WIDTH, False), "Chains": (None, 20, False)}),
        ("Aliases", "Names, fascia + town and towns that point at a store (already normalised).",
         ["Alias", "StoreKey", "Kind"], [[r["Alias"], r["StoreKey"], int(r["Kind"])] for r in found["aliases"]],
         {"Alias": (None, 40, False), "StoreKey": (None, 12, False), "Kind": (house.COUNT, 10, False)}),
        ("Intents", "Question phrases and the tile each one asks for.",
         ["Phrase", "Section", "Match", "Order"],
         [[r["Phrase"], r["Section"], r["Match"], int(r["Order"])] for r in found["intents"]],
         {"Phrase": (None, 30, False), "Section": (None, 16, False), "Match": (None, 30, False),
          "Order": (house.COUNT, 10, False)}),
        ("WordMap", "Short forms and dictation slips, and filler words dropped (blank Meant).",
         ["Heard", "Meant"], [[heard, meant] for heard, meant in found["word_map"].items()],
         {"Heard": (None, 20, False), "Meant": (None, 20, False)}),
        ("FollowUpWords", "Words allowed around a follow-up question about the open store.",
         ["Word"], [[word] for word in sorted(lookup.FOLLOW_UP_WORDS)], {"Word": (None, 20, False)}),
        ("AskPhrases", "The example question used in \"Which store do you mean?\" replies.",
         ["Section", "Phrase"], [[section, phrase] for section, phrase in lookup.ASK_PHRASES.items()],
         {"Section": (None, 16, False), "Phrase": (None, 30, False)}),
        ("SMDirectory", "Logins of the pilot SMs (own stores first, \"my calls\").",
         ["Login", "SM"], [[login, sm] for login, sm in data.logins.items()],
         {"Login": (None, 40, False), "SM": TEXT}),
        ("Replies", "Every store reply (key LR code|section) and the fixed replies.",
         ["Key", "Text"], reply_rows, {"Key": (None, 24, False), "Text": (None, 100, False)}),
        ("Routes", "Each SM's calls for each day of the window.",
         ["SM", "Date", "Text"], route_rows, {"SM": TEXT, "Date": (None, 14, False), "Text": (None, 100, False)}),
        ("Calls", "Each SM's planned calls in order (for \"next store\" and \"stores with gaps\").",
         ["SM", "Date", "Order", "StoreKey"], call_rows,
         {"SM": TEXT, "Date": (None, 14, False), "Order": (house.COUNT, 10, False), "StoreKey": (None, 12, False)}),
        ("Settings", "Build details and lookup settings.",
         ["Name", "Value"], settings, {"Name": (None, 20, False), "Value": (None, 100, True)}),
    ]


def build(brief_path: Path = BRIEF, workbook_path: Path = WORKBOOK, samples_path: Path = SAMPLES,
          golden_path: Path = GOLDEN, evaluation_dir: Path = EVALUATION) -> Path:
    brief = json.loads(brief_path.read_text(encoding="utf-8"))
    data = replies.agent_data(brief, owners=app_data.owner_logins())
    if len(data.logins) != len({sm["login"].lower() for sm in brief["sms"] if sm.get("login")}):
        raise SystemExit("Two SMs share a login")
    specs = table_specs(brief, data)
    too_long = [(name, row[0]) for name, _, _, rows, _ in specs for row in rows
                if any(isinstance(v, str) and len(v) > EXCEL_CELL_LIMIT for v in row)]
    if too_long:
        raise SystemExit(f"Cells over Excel's {EXCEL_CELL_LIMIT}-character limit: {too_long[:5]}")

    wb = Workbook()
    about = wb.active
    about.title = "About"
    build_info = brief["build"]
    house.write_about_sheet(about, "Rep Brief agent data (Copilot Studio kit)", [
        ("This workbook", ["Item", "Value"], [
            ["What it is", "Everything the agent's Office Script (RepBriefAnswer) reads to answer a message. "
                           "Every reply is written here in advance; the agent adds no words of its own."],
            ["Pilot", build_info["Pilot"]],
            ["Route window", f"{replies.day_label(build_info['Window Start'])} to "
                             f"{replies.day_label(build_info['Window End'])} {build_info['Window End'][:4]}"],
            ["Data", build_info["Data Note"]],
            ["Built", build_info["Built At"]],
            ["Each week", "Run py tools\\build_agent_kit.py after the extract and upload this file over last week's "
                          "copy (same name, same folder). Don't rename tables or columns."],
        ]),
        ("Tables", ["Table", "Rows", "What it holds"],
         [[name, len(rows), purpose] for name, purpose, _, rows, _ in specs]),
    ], (24, 14, 110))
    for (name, _, headers, rows, columns), colour in zip(specs, house.TAB_SOURCES * 4):
        house.write_table_sheet(wb, name, headers, rows, columns, colour)
    workbook_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(workbook_path)

    write_samples(brief, data, samples_path)
    with golden_path.open(encoding="utf-8", newline="") as handle:
        golden = list(csv.DictReader(handle))
    write_evaluation(evaluation_cases(golden, data), evaluation_dir)
    return workbook_path


def evaluation_cases(golden: list[dict], data: replies.AgentData) -> list[tuple[str, str]]:
    """Single questions (no store open, no list just shown): one golden phrase in seven plus every non-store case, each
    with the full reply the agent sends to whoever runs the evaluation (a login outside the SM directory)."""
    single = [row for row in golden if not row["Last Store"] and not row.get("Last Candidates")]
    seen: set[str] = set()
    cases = []
    for row in single[::7] + [r for r in single if r["Expected Status"] != "store"]:
        if row["Phrase"] not in seen:
            seen.add(row["Phrase"])
            cases.append((row["Phrase"], replies.answer(data, row["Phrase"])["reply"]))
    return cases


def write_evaluation(cases: list[tuple[str, str]], folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("test_set_*.csv"):
        old.unlink()
    paths = []
    for start in range(0, len(cases), CASES_PER_FILE):
        path = folder / f"test_set_{start // CASES_PER_FILE + 1:02d}.csv"
        # UTF-8 with a BOM, as Excel's "CSV UTF-8" saves it, so the dots and red markers survive either way.
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["Question", "Expected response"])
            writer.writerows(cases[start:start + CASES_PER_FILE])
        paths.append(path)
    return paths


def write_samples(brief: dict, data: replies.AgentData, path: Path) -> None:
    alex = next((sm for sm in brief["sms"] if sm["sm"] == "Alex Archer"), brief["sms"][0])
    today = brief["build"]["Window Start"]
    lusk = next((s["key"] for s in brief["stores"] if s["name"] == "Bannerc Lusk"), brief["stores"][0]["key"])
    asks = [("I'm at Bannerc Lusk, what do I need to know?", ""), ("what's missing?", lusk),
            ("I'm in Bannern Rush, what is my distribution", ""), ("my calls today", ""), ("help", ""),
            ("what's the weather like", "")]
    parts = [
        "# Sample agent replies",
        "",
        f"Exactly what the agent sends (Office Script `RepBriefAnswer` over `Rep_Brief_Agent_Data.xlsx`), signed in as "
        f"{alex['sm']} on {replies.day_label(today)}. Built {brief['build']['Built At']}. Regenerated by "
        "`py tools\\build_agent_kit.py`.",
    ]
    for text, last in asks:
        result = replies.answer(data, text, alex["login"], last, today)
        context = f" (with {last} open)" if last else ""
        parts += ["", "---", "", f"**Rep:** {text}{context}", "", f"*status: {result['status']}*", "", result["reply"]]
    path.write_text("\n".join(parts) + "\n", encoding="utf-8")


def main() -> None:
    path = build()
    write_osts()
    files = sorted(EVALUATION.glob("test_set_*.csv"))
    print(f"Wrote {path}, {SAMPLES.name}, {OSTS.name} and {len(files)} evaluation test sets")


if __name__ == "__main__":
    main()
