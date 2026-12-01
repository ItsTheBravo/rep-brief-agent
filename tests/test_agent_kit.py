"""The Copilot Studio agent kit: the Office Script (agent_kit/RepBriefAnswer.ts) answers exactly like the Python
reference (tools/agent_replies.py over tools/store_lookup.py) for every golden phrase, reading the workbook it will
really read, and the workbook stays inside Excel's and Office Scripts' limits."""
import csv
import json
import re
import shutil
import subprocess
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest
import yaml
from openpyxl import load_workbook

import agent_replies as replies
import build_agent_kit
import build_app_data
import store_lookup as lookup

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "agent_kit"
STALE = replies.STALE_DAYS
SCRIPT = KIT / "RepBriefAnswer.ts"
HARNESS = ROOT / "tests" / "office_script_harness.mjs"
TABLES = ["Stores", "Aliases", "Intents", "WordMap", "FollowUpWords", "AskPhrases", "SMDirectory", "Replies", "Routes",
          "Calls", "Settings"]
RESPONSE_LIMIT = 5_000_000   # Office Scripts: requests and responses to the workbook are limited to 5 MB
OWNERS = build_app_data.owner_logins()   # what build_agent_kit.build() writes to Settings: Owners


@pytest.fixture(scope="module")
def brief():
    return json.loads(build_agent_kit.BRIEF.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def data(brief):
    return replies.agent_data(brief, owners=OWNERS)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    folder = tmp_path_factory.mktemp("agent_kit")
    return build_agent_kit.build(workbook_path=folder / "data.xlsx", samples_path=folder / "samples.md",
                                 evaluation_dir=folder / "evaluation")


@pytest.fixture(scope="module")
def evaluation(built):
    found = {}
    for path in sorted((built.parent / "evaluation").glob("test_set_*.csv")):
        with path.open(encoding="utf-8-sig", newline="") as handle:
            found[path.name] = list(csv.reader(handle))
    return found


@pytest.fixture(scope="module")
def workbook_tables(built):
    """Each Excel table as the script sees it: headers, then rows (blank cells as "")."""
    book = load_workbook(built)
    found = {}
    for sheet in book.worksheets:
        for name, ref in sheet.tables.items():
            cells = [["" if cell.value is None else cell.value for cell in row] for row in sheet[ref]]
            found[name] = {"headers": [str(h) for h in cells[0]], "rows": cells[1:]}
    return found


@pytest.fixture(scope="module")
def golden():
    with (KIT / "golden_phrases.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


@pytest.fixture(scope="module")
def cases(brief, golden):
    login_of = {sm["sm"]: sm["login"] for sm in brief["sms"]}
    start, end = brief["build"]["Window Start"], brief["build"]["Window End"]
    found = [{"text": row["Phrase"], "login": login_of.get(row["Viewer SM"], ""), "lastStore": row["Last Store"],
              "today": start, "lastCandidates": row["Last Candidates"], "lastSection": row["Last Section"]}
             for row in golden]
    found += [{"text": row["Phrase"], "login": sm["login"], "lastStore": "", "today": start}
              for row in golden if row["Expected Status"] in ("candidates", "otherchain", "nochain")
              for sm in brief["sms"]]
    # Picking from a list by its number, for every SM: their own first stores, and one of another SM's.
    for sm in brief["sms"]:
        own = [s["key"] for s in brief["stores"] if s["sm"] == sm["sm"]][:4]
        theirs = next(s["key"] for s in brief["stores"] if s["sm"] != sm["sm"])
        for text in ("1", "2", "the second one", "number 3 offers", "4", "5", "6", "two of them", "one", "LR0000 2",
                     "next one", "top 3", "tier 1", "tier 2", "number 2 tier 3"):
            for listed, section in (("|".join(own), "Missing"), (f"{own[0]}|{theirs}", "Brief"), ("", ""),
                                    ("|".join(own), "Route")):
                found.append({"text": text, "login": sm["login"], "lastStore": own[0], "today": start,
                              "lastCandidates": listed, "lastSection": section})
    days = sorted({call["date"] for call in brief["route"]}) + ["2026-01-01", "2099-12-31", ""]
    found += [{"text": "my calls today", "login": sm["login"], "lastStore": "", "today": day}
              for sm in brief["sms"] for day in days]
    alex = login_of.get("Alex Archer", brief["sms"][0]["login"])
    found += [{"text": "my calls today", "login": who, "lastStore": "", "today": start}
              for who in (alex.upper(), f"  {alex} ", "user@example.com", "", None)]
    found += [{"text": text, "login": alex, "lastStore": last, "today": start} for text, last in [
        (None, ""), ("", ""), ("D’Arcy’s Bannerc,, LUST!", ""), ("and the KPIs?", brief["stores"][7]["key"]),
        ("what's missing", "LR0000"), ("Bannern Atlantis what's missing", brief["stores"][7]["key"])]]
    # Every single question again as whoever runs the Copilot Studio evaluation (not in the SM directory).
    found += [{"text": row["Phrase"], "login": "", "lastStore": "", "today": ""} for row in golden if not row["Last Store"]]
    # Route-level questions for every SM on every route day, and before and after the window (stale warnings).
    texts = ("next store", "stores with gaps", "my scorecard", "how am I doing", "my calls tomorrow",
             "where am I on Thursday", "my calls Saturday", "what's missing")
    for sm in brief["sms"]:
        found += [{"text": text, "login": sm["login"], "lastStore": "", "today": day} for day in days for text in texts]
        found += [{"text": "what's next", "login": sm["login"], "lastStore": call["key"], "today": call["date"]}
                  for call in brief["route"] if call["sm"] == sm["sm"]]
    built = brief["build"]["Built At"][:10]
    found += [{"text": "LR1621 what's missing", "login": alex, "lastStore": "", "today": day}
              for day in (built, (date.fromisoformat(built) + timedelta(days=STALE)).isoformat(),
                          (date.fromisoformat(built) + timedelta(days=STALE + 1)).isoformat(), end,
                          (date.fromisoformat(end) + timedelta(days=1)).isoformat())]
    assert start <= end
    # View as (owners only, 26 Nov 2026): the commands from an owner and from others, with and without a view already
    # on (an SM, or a name that isn't one), then route and store questions as every SM.
    owner = OWNERS[0] if OWNERS else "user@example.com"
    commands = ("view as alex", "View as Alex Archer", "view as Archer", "VIEW AS", "view as me", "view as nobody",
                "act as drew", "answer as Sam", "view as someone new", "view as alex please", "view as o",
                "view as Alex D’Arcy, Bannern Rush")
    for who in (owner, f" {owner.upper()} ", alex, "", None):
        for viewing in ("", "Alex Archer", "Not An SM"):
            found += [{"text": text, "login": who, "lastStore": "", "today": start, "viewAs": viewing}
                      for text in commands]
    asked = ("my calls today", "my calls tomorrow", "my scorecard", "next store", "stores with gaps", "how am I doing",
             "I'm in Bannern Rush, what is my distribution", "Bannerc Lusk", "help", "what's the weather like")
    for viewing in ["", "Not An SM", *(sm["sm"] for sm in brief["sms"])]:
        found += [{"text": text, "login": who, "lastStore": "", "today": start, "viewAs": viewing}
                  for who in (owner, alex) for text in asked]
        own = [s["key"] for s in brief["stores"] if s["sm"] == viewing][:3]
        found += [{"text": "2", "login": owner, "lastStore": "", "today": start, "lastCandidates": "|".join(own),
                   "lastSection": "Brief", "viewAs": viewing}]
    for item in found:   # every case passes the list just shown, blank when there isn't one
        item.setdefault("lastCandidates", "")
        item.setdefault("lastSection", "")
        item.setdefault("viewAs", "")
    # A flow saved before viewAs existed doesn't pass it at all.
    found += [{"text": text, "login": owner, "lastStore": "", "today": start, "lastCandidates": "", "lastSection": ""}
              for text in ("view as alex", "my calls today")]
    return found


@pytest.fixture(scope="module")
def script_answers(workbook_tables, cases, tmp_path_factory):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is not installed")
    folder = tmp_path_factory.mktemp("office_script")
    (folder / "tables.json").write_text(json.dumps(workbook_tables, ensure_ascii=False), encoding="utf-8")
    (folder / "cases.json").write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
    run = subprocess.run([node, str(HARNESS), str(SCRIPT), str(folder / "tables.json"), str(folder / "cases.json")],
                         capture_output=True, text=True, encoding="utf-8", timeout=600)
    assert run.returncode == 0, run.stderr[-3000:]
    return json.loads(run.stdout)


def test_workbook_has_every_table_and_fits_excel(built, workbook_tables, brief):
    book = load_workbook(built)
    assert book.sheetnames[0] == "About"
    assert set(workbook_tables) == set(TABLES)
    assert len(workbook_tables["Stores"]["rows"]) == len(brief["stores"])
    assert len(workbook_tables["Replies"]["rows"]) == (len(brief["stores"]) * len(lookup.REPLY_TITLES)
                                                       + len(replies.fixed_replies()) + len(replies.VIEW_AS_REPLIES)
                                                       + len(brief["sms"]))
    settings = dict(workbook_tables["Settings"]["rows"])
    assert settings["Owners"] == ("|" + "|".join(OWNERS) + "|" if OWNERS else "")
    assert len(workbook_tables["Calls"]["rows"]) == len(brief["route"])
    assert len(workbook_tables["Aliases"]["rows"]) == len(brief["lookup"]["aliases"])
    longest = max(len(str(v)) for t in workbook_tables.values() for row in t["rows"] for v in row)
    assert longest <= build_agent_kit.EXCEL_CELL_LIMIT


def test_every_reply_starts_with_its_reply_line(data):
    for key, text in data.replies.items():
        if key.startswith("scorecard|"):
            assert text.split("\n\n")[0] == lookup.REPLIES["scorecard"]
        elif "|" in key:
            store, section = key.split("|")
            assert text.split("\n\n")[0] == lookup.reply_line("store", store, data.stores[store]["name"], section)
    for (sm, day), text in data.routes.items():
        assert text.split("\n\n")[0] == lookup.REPLIES["route"]


def test_office_script_answers_exactly_like_the_python_reference(script_answers, cases, data):
    mismatches = []
    for case, got in zip(cases, script_answers):
        want = replies.answer(data, case["text"], case["login"], case["lastStore"], case["today"],
                              case["lastCandidates"], case["lastSection"], case.get("viewAs", ""))
        got = {key: value for key, value in got.items() if key != "bytes"}
        if got != want:
            diff = {k: (got.get(k), want[k]) for k in want if got.get(k) != want[k]}
            mismatches.append(f"{case}: {json.dumps(diff, ensure_ascii=False)[:400]}")
    assert len(script_answers) == len(cases)
    assert not mismatches, f"{len(mismatches)} of {len(cases)} differ:\n" + "\n".join(mismatches[:10])


def test_office_script_matches_every_golden_expectation(script_answers, golden):
    for row, got in zip(golden, script_answers):
        assert (got["status"], got["section"]) == (row["Expected Status"], row["Expected Section"]), row["Phrase"]
        if row["Expected Status"] == "store":
            assert got["store"] == row["Expected Store"], row["Phrase"]
        if row["Expected Status"] in ("candidates", "otherchain"):
            listed = got["candidates"].split("|")
            want = set(row["Expected Candidates"].split("|"))
            assert set(listed) <= want and len(listed) == min(len(want), lookup.MAX_CANDIDATES), row["Phrase"]
        if row["Expected Status"] == "nochain":
            assert got["candidates"] == "", row["Phrase"]


def test_the_users_example_reads_as_agreed(data):
    # "I'm in Bannern Rush, what is my distribution" never answers for another chain's store.
    text = "I'm in Bannern Rush, what is my distribution"
    alex = next(login for login, sm in data.logins.items() if sm == "Alex Archer")
    listed = replies.answer(data, text, alex)
    assert listed["status"] == "otherchain" and listed["reply"].startswith(
        "There's no Bannern in Rush on your list\n\nDid you mean one of these? I won't guess:\n\n1. ")
    picked = replies.answer(data, "1", alex, "", "", listed["candidates"], listed["section"])
    assert (picked["status"], picked["store"], picked["section"]) == ("store", listed["candidates"].split("|")[0],
                                                                      "Distribution")
    rush = {row["StoreKey"] for row in data.tables.aliases if row["Alias"] == "rush"}
    elsewhere = next(login for login, sm in data.logins.items() if not any(data.stores[k]["sm"] == sm for k in rush))
    none = replies.answer(data, text, elsewhere)
    assert (none["status"], none["candidates"]) == ("nochain", "")
    assert none["reply"].startswith("There's no Bannern in Rush on your list\n\nNone of your stores are in Rush either. ")
    assert not any(data.stores[key]["name"] in none["reply"] for key in rush)


def test_view_as_answers_route_questions_as_the_chosen_sm_for_owners_only(brief):
    # an owner can "view as" an SM for the proof of concept; nobody else can.
    owner = "user@example.com"
    data = replies.agent_data(brief, owners=[f" {owner.upper()} "])
    alex = next(login for login, sm in data.logins.items() if sm == "Alex Archer")
    start = brief["build"]["Window Start"]
    on = replies.answer(data, "View as Alex", owner, today=start)
    assert (on["status"], on["viewas"], on["sm"]) == ("viewas", "Alex Archer", "")
    assert on["reply"].startswith("Viewing as Alex Archer\n\n")
    for text in ("my calls today", "my scorecard", "next store", "stores with gaps", "I'm in Bannern Rush, what is my "
                 "distribution"):
        viewed = replies.answer(data, text, owner, today=start, view_as=on["viewas"])
        assert viewed["reply"] == replies.answer(data, text, alex, today=start)["reply"], text
        assert (viewed["sm"], viewed["viewas"]) == ("", "Alex Archer"), text   # still logged as the owner
    first = next(iter(data.logins.values())).split(" ")[0]
    own = replies.answer(data, "my calls today", owner, today=start)
    assert own["reply"].endswith(data.replies["viewas-tip"].replace("{example}", first))
    twins = replace(data, logins={**data.logins, "user@example.com": "Alex Twin"})
    many = replies.answer(twins, "view as alex", owner, today=start, view_as="Drew Calder")
    assert many["viewas"] == "Drew Calder" and "- Alex Archer\n- Alex Twin" in many["reply"]   # no guess
    off = replies.answer(data, "view as me", owner, today=start, view_as="Alex Archer")
    assert (off["status"], off["viewas"]) == ("viewas", "")
    refused = replies.answer(data, "view as drew", alex, today=start)
    assert refused["viewas"] == "" and refused["reply"].startswith("View as is for the brief's owners")
    assert (replies.answer(data, "my calls today", alex, today=start, view_as="Drew Calder")
            == replies.answer(data, "my calls today", alex, today=start))


def test_office_script_reads_little_of_the_workbook(script_answers):
    assert max(answer["bytes"] for answer in script_answers) < RESPONSE_LIMIT / 20


def test_evaluation_test_sets_expect_exactly_what_the_script_sends(evaluation, script_answers, cases, golden):
    sent = {case["text"]: got["reply"] for case, got in zip(cases, script_answers)
            if case["login"] == "" and case["today"] == "" and not case["lastStore"] and not case["lastCandidates"]}
    assert evaluation, "no test sets written"
    questions = []
    for name, rows in evaluation.items():
        assert rows[0] == ["Question", "Expected response"], name
        assert 0 < len(rows) - 1 <= build_agent_kit.CASES_PER_FILE, name
        for question, expected in rows[1:]:
            assert len(question) <= 1000
            assert expected == sent[question], question
            questions.append(question)
    assert len(questions) == len(set(questions))
    follow_ups = {row["Phrase"] for row in golden if row["Last Store"] or row["Last Candidates"]}
    singles = {row["Phrase"] for row in golden if not row["Last Store"] and not row["Last Candidates"]}
    assert not (set(questions) & follow_ups) - singles   # follow-ups need a store open, so they're not single questions
    statuses = {row["Expected Status"] for row in golden if row["Phrase"] in set(questions) and not row["Last Store"]
                and not row["Last Candidates"]}
    assert statuses == {"store", "candidates", "none", "route", "help", "scorecard", "next", "gaps", "otherchain",
                        "nochain"}


def test_osts_file_carries_the_script_and_its_signature(tmp_path):
    path = build_agent_kit.write_osts(tmp_path / "RepBriefAnswer.osts")
    saved = json.loads(path.read_text(encoding="utf-8"))
    source = SCRIPT.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert saved["version"] == "0.3.0" and saved["body"] == source
    info = json.loads(saved["parameterInfo"])
    signature = re.search(r"function main\(workbook: ExcelScript\.Workbook, ([^)]*)\): Answer", source).group(1)
    names = [part.split(":")[0].strip() for part in signature.split(",")]
    assert [p["name"] for p in info["originalParameterOrder"]] == names == list(build_agent_kit.SCRIPT_PARAMETERS)
    assert all(part.split(":")[1].split("=")[0].strip() == "string" for part in signature.split(","))
    # Optional parameters have a default in the script and aren't required, so an older flow still runs it.
    optional = [part.split(":")[0].strip() for part in signature.split(",") if re.search(r'=\s*""\s*$', part)]
    assert optional == list(build_agent_kit.OPTIONAL_PARAMETERS)
    assert info["parameterSchema"]["required"] == [name for name in names if name not in optional]
    fields = re.search(r"interface Answer \{(.*?)\}", source, re.S).group(1)
    declared = re.findall(r"^\s*(\w+): string;", fields, re.M)
    assert list(info["returnSchema"]["properties"]["result"]["properties"]) == declared == list(build_agent_kit.SCRIPT_RESULT)
    assert json.loads(saved["apiInfo"]) == {"variant": "synchronous", "variantVersion": 2}
    shipped = KIT / "RepBriefAnswer.osts"
    assert shipped.read_bytes() == path.read_bytes(), "run py tools\\build_agent_kit.py to refresh the .osts"


def test_script_keeps_to_office_scripts_rules():
    source = SCRIPT.read_text(encoding="utf-8")
    assert ("function main(workbook: ExcelScript.Workbook, text: string, login: string, lastStore: string, "
            "today: string,\n  lastCandidates: string, lastSection: string, viewAs: string = \"\"): Answer") in source
    code = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    code = "\n".join(line.split("//")[0] for line in code.splitlines())
    for banned in (r":\s*any\b", r"\bas any\b", r"<any>", r"\beval\(", r"\brequire\(", r"^\s*import\s", r"\bfetch\(",
                   r"\?\.", r"\?\?", r"\.flatMap\(", r"Object\.fromEntries"):
        assert not re.search(banned, code, re.M), banned


def test_script_type_checks_against_the_excelscript_api_subset(tmp_path):
    tsc = shutil.which("tsc")
    if not tsc:
        pytest.skip("TypeScript compiler (tsc) is not on PATH")
    run = subprocess.run([tsc, "--noEmit", "--strict", "--target", "ES2017", "--lib", "ES2017", str(SCRIPT),
                          str(ROOT / "tests" / "fixtures" / "excelscript.d.ts")], capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr


def test_topic_yaml_is_valid_and_calls_the_flow_with_the_six_inputs():
    topic = yaml.safe_load((KIT / "topic_fallback.yaml").read_text(encoding="utf-8"))
    assert topic["kind"] == "AdaptiveDialog" and topic["beginDialog"]["kind"] == "OnUnknownIntent"
    actions = topic["beginDialog"]["actions"]
    flow = next(a for a in actions if a["kind"] == "InvokeFlowAction")
    assert set(flow["input"]["binding"]) == {"text", "login", "laststore", "lastcandidates", "lastsection", "viewas"}
    assert set(flow["output"]["binding"]) >= {"reply", "status", "store", "candidates", "section", "viewas"}
    assert any(a["kind"] == "SendActivity" for a in actions)
    # The list just shown is kept for one turn, so "2" picks from it; any other reply clears it.
    remembered = {a["variable"]: a["value"] for a in actions if a["kind"] == "SetVariable"}
    assert remembered["Global.LastCandidates"] == "=Topic.Candidates"
    assert remembered["Global.LastSection"] == "=Topic.Section"
    # The SM an owner views as goes back with the next message, as the flow last returned it.
    assert flow["input"]["binding"]["viewas"] == '=Coalesce(Global.ViewAs, "")'
    assert flow["output"]["binding"]["viewas"] == "Topic.ViewAs" and remembered["Global.ViewAs"] == "=Topic.ViewAs"
    # Any reply that comes back with a store (a store question, or "next store") opens it for follow-ups.
    condition = next(a for a in actions if a["kind"] == "ConditionGroup")["conditions"][0]
    assert condition["condition"] == "=!IsBlank(Topic.Store)"
