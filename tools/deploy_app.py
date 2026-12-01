"""Deploy and check the Rep Brief Power App's back end: the two SharePoint log lists and the flow RepBriefFile.

    py tools\\deploy_app.py lists        # create 'Rep Brief Outcomes' and 'Rep Brief Asks' on the app site; add missing columns
    py tools\\deploy_app.py permissions  # lists stop inheriting the site: owners only, everyone else sees only their own rows
    py tools\\deploy_app.py grant-sms    # show who would get access; add --apply at go-live (after approval); --only <login> for one SM
    py tools\\deploy_app.py export-logs  # both lists -> data\\OutcomeLog.csv and data\\OpenLog.csv for the Power BI model
    py tools\\deploy_app.py file-flow    # create or update the instant flow RepBriefFile (one of this week's files in data\\app)
    py tools\\deploy_app.py data-check   # call the flows; compare what they return with data\\app\\*.json and data\\app_data.json
    py tools\\deploy_app.py check        # download the published app; compare it with the generated kit; then data-check
    py tools\\deploy_app.py status       # each list's columns and the flows
    py tools\\deploy_app.py data-flow    # v3.0 fallback only: create or update RepBriefData (the 27 Oct 2026 app's flow)
    py tools\\deploy_app.py flow         # v2 fallback only: create or update RepBriefAsk (the 23 Oct 2026 app's flow)
    py tools\\deploy_app.py smoke        # v2 fallback only: ask RepBriefAsk the smoke questions, compare with Python

The lists' columns are the log templates' columns (config/OutcomeLog.template.csv, config/OpenLog.template.csv),
so exports drop straight into the Power BI model. The app (v3.1, 29 Oct 2026) loads this week's files in data/app
through RepBriefFile, on the owner's OneDrive connection, so reps need no access to the files: core.json when it
opens, the rep's own stores' tiles, another SM's tiles the first time one of their stores is opened, and tests.json
when the self-test runs (tools/build_app_data.py). It answers on the phone with the lookup tools/build_app_screen.py
generates and is built in Power Apps Studio (powerapp_kit/BUILD_GUIDE.md). RepBriefData (data/app_data.json, one file)
and RepBriefAsk are kept only so the 27 Oct (v3.0) and 23 Oct 2026 (v2) versions still work if one is restored from
the app's version history. SharePoint is reached through the owner's SharePoint connector connection (Send an HTTP
request to SharePoint).
"""
from __future__ import annotations

import argparse
import collections
import csv
import io
import json
import re
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

import agent_replies as replies
import flow_api
from build_app_data import MAX_NAME, NOT_IN_A_NAME   # a name is one file in data/app: no extension, folder or encoding
from deploy_agent import FLOW_INPUTS, SCRIPT_ARGUMENTS, http, load_config, save_config, token

ROOT = Path(__file__).resolve().parents[1]
HUB_SCOPE = "https://apihub.azure.com/.default"
POWERAPPS_APPS = "https://api.powerapps.com/providers/Microsoft.PowerApps/apps"
EXCEL = "shared_excelonlinebusiness"
ASK_FLOW_NAME = "RepBriefAsk"
ASK_OUTPUTS = ("status", "store", "section", "candidates", "reply")   # what the app reads from varAnswer
# What the v2 app passes, by position: RepBriefAsk.Run(text, login, laststore). The list just shown (the agent's
# lastcandidates and lastsection) isn't one of them, so the script gets it blank.
ASK_INPUTS = ("text", "login", "laststore")
LISTS = {
    "Rep Brief Outcomes": ("OutcomeLog.template.csv",
                           "Rep Brief pilot: one row per outcome or 'This looks wrong' report from the Rep Brief app."),
    "Rep Brief Asks": ("OpenLog.template.csv",
                       "Rep Brief pilot: one row per question, store pick, chip or call tap in the Rep Brief app."),
}
COLUMN_KINDS = {"Logged At": "DateTime", "Opened At": "DateTime", "Visit Date": "DateOnly", "Agreed By": "DateOnly",
                "Line Text": "Note", "Note": "Note", "Query": "Note"}   # every other column is a single line of text
SP_TYPES = {"Text": "Text", "Note": "Note", "DateTime": "DateTime", "DateOnly": "DateTime"}
ADD_FIELD_OPTIONS = 1 | 8 | 16   # default content type, use the Name attribute as the internal name, default view


# ---- the lists -----------------------------------------------------------------------------------------------------
def list_columns(listname: str) -> list[tuple[str, str, str]]:
    """(display name, internal name, kind) for each column, in the template's order. Title is built in."""
    with open(ROOT / "config" / LISTS[listname][0], encoding="utf-8-sig", newline="") as handle:
        header = next(csv.reader(handle))
    return [(name, name.replace(" ", ""), COLUMN_KINDS.get(name, "Text")) for name in header]


def field_xml(display: str, internal: str, kind: str) -> str:
    common = f'DisplayName="{display}" Name="{internal}" StaticName="{internal}"'
    if kind == "Text":
        return f'<Field Type="Text" {common} MaxLength="255" />'
    if kind == "Note":
        return f'<Field Type="Note" {common} NumLines="6" RichText="FALSE" />'
    return f'<Field Type="DateTime" {common} Format="{kind}" />'


def sharepoint(cfg: dict, method: str, uri: str, body=None, headers: dict | None = None):
    """Send an HTTP request to the app site through the owner's SharePoint connection."""
    connection = cfg["connections"]["sharepoint"]["name"]
    dataset = urllib.parse.quote(urllib.parse.quote(cfg["app"]["site"], safe=""), safe="")
    payload = {"method": method, "uri": uri, "headers": {"Accept": "application/json;odata=nometadata",
                                                         "Content-Type": "application/json;odata=nometadata",
                                                         **(headers or {})}}
    if body is not None:
        payload["body"] = json.dumps(body)
    code, result, _ = http("POST", f"{cfg['environment']['apihub']}/sharepointonline/{connection}/datasets/{dataset}"
                                   "/httprequest", token(cfg, HUB_SCOPE), payload)
    if code >= 400:
        raise RuntimeError(f"SharePoint {method} {uri}: {code} {str(result)[:500]}")
    return result


def _list_path(listname: str) -> str:
    return "_api/web/lists/getbytitle('" + urllib.parse.quote(listname.replace("'", "''")) + "')"


def list_fields(cfg: dict, listname: str) -> dict[str, dict]:
    fields = sharepoint(cfg, "GET", _list_path(listname) + "/fields?$filter=" + urllib.parse.quote("Hidden eq false"))
    return {field["Title"]: field for field in fields["value"]}


def ensure_lists(cfg: dict) -> None:
    for listname, (_, description) in LISTS.items():
        found = sharepoint(cfg, "GET", "_api/web/lists?$select=Title&$filter="
                           + urllib.parse.quote(f"Title eq '{listname}'"))["value"]
        if not found:
            sharepoint(cfg, "POST", "_api/web/lists", {"Title": listname, "BaseTemplate": 100,
                                                       "Description": description})
            print("created list:", listname)
        existing = list_fields(cfg, listname)
        for display, internal, kind in list_columns(listname):
            if display not in existing:
                sharepoint(cfg, "POST", _list_path(listname) + "/fields/createfieldasxml", {"parameters": {
                    "SchemaXml": field_xml(display, internal, kind), "Options": ADD_FIELD_OPTIONS}})
                print(f"  added {display} ({kind})")
    problems = check_lists(cfg)
    print("lists match the templates" if not problems else "\n".join(problems))


def check_lists(cfg: dict) -> list[str]:
    problems = []
    for listname in LISTS:
        fields = list_fields(cfg, listname)
        for display, internal, kind in list_columns(listname):
            field = fields.get(display)
            if not field:
                problems.append(f"{listname}: {display} is missing")
                continue
            if field["TypeAsString"] != SP_TYPES[kind] or field["InternalName"] != internal:
                problems.append(f"{listname}: {display} is {field['TypeAsString']} ({field['InternalName']}), "
                                f"expected {SP_TYPES[kind]} ({internal})")
            if kind in ("DateTime", "DateOnly") and field.get("DisplayFormat") != (1 if kind == "DateTime" else 0):
                problems.append(f"{listname}: {display} should show {kind}")
            if kind == "Note" and field.get("RichText"):
                problems.append(f"{listname}: {display} should be plain text")
    return problems


# ---- list permissions ----------------------------------------------------------------------------------------------
OWN_ITEMS = 2          # ReadSecurity / WriteSecurity 2: people read, and create and edit, only the rows they created
FULL_CONTROL, CONTRIBUTE = 5, 3   # SharePoint role types (Administrator = Full Control)


def list_permissions(cfg: dict, listname: str) -> dict:
    path = _list_path(listname)
    info = sharepoint(cfg, "GET", path + "?$select=HasUniqueRoleAssignments,ReadSecurity,WriteSecurity")
    assignments = sharepoint(cfg, "GET", path + "/roleassignments?$expand=Member,RoleDefinitionBindings")["value"]
    return {"unique": info["HasUniqueRoleAssignments"], "read": info["ReadSecurity"], "write": info["WriteSecurity"],
            "who": sorted((a["Member"]["Title"], ", ".join(r["Name"] for r in a["RoleDefinitionBindings"]))
                          for a in assignments)}


def lock_lists(cfg: dict) -> None:
    """Each list stops inheriting the site's permissions: the site's Owners group and the person running this (whom
    SharePoint adds when inheritance is broken) keep full control, site Members and Visitors lose access, and anyone
    given access later reads and edits only their own rows. Nobody is emailed and nobody new gets access."""
    owners = sharepoint(cfg, "GET", "_api/web/associatedownergroup?$select=Id,Title")
    full = sharepoint(cfg, "GET", f"_api/web/roledefinitions/getbytype({FULL_CONTROL})?$select=Id,Name")
    for listname in LISTS:
        path = _list_path(listname)
        before = list_permissions(cfg, listname)
        if not before["unique"]:
            sharepoint(cfg, "POST", path + "/breakroleinheritance(copyRoleAssignments=false,clearSubscopes=true)")
        sharepoint(cfg, "POST", path + f"/roleassignments/addroleassignment(principalid={owners['Id']},roledefid={full['Id']})")
        if (before["read"], before["write"]) != (OWN_ITEMS, OWN_ITEMS):
            sharepoint(cfg, "POST", path, {"ReadSecurity": OWN_ITEMS, "WriteSecurity": OWN_ITEMS},
                       {"X-HTTP-Method": "MERGE", "IF-MATCH": "*"})
        after = list_permissions(cfg, listname)
        print(f"{listname}: own permissions {after['unique']}, read/write own rows only "
              f"{(after['read'], after['write']) == (OWN_ITEMS, OWN_ITEMS)}")
        for who, roles in after["who"]:
            print(f"  {who}: {roles}")


def grant_sms(cfg: dict, apply: bool = False, only: str = "") -> None:
    """Contribute on both lists for each pilot SM login in data/SMDirectory.csv (they still see only their own rows), or
    for just one of them (only=login, for a one-SM test). Prints the plan; changes nothing unless apply is set. Run at
    go-live, with the app shared, after approval."""
    with open(ROOT / "data" / "SMDirectory.csv", encoding="utf-8", newline="") as handle:
        logins = [row["Login"].strip().lower() for row in csv.DictReader(handle) if row["Login"].strip()]
    if only:
        if only.strip().lower() not in logins:
            raise SystemExit(f"{only} is not an SM login in data/SMDirectory.csv; nothing changed")
        logins = [only.strip().lower()]
    contribute = sharepoint(cfg, "GET", f"_api/web/roledefinitions/getbytype({CONTRIBUTE})?$select=Id,Name")
    for login in logins:
        if not apply:
            print(f"would give {login} {contribute['Name']} on {', '.join(LISTS)}")
            continue
        user = sharepoint(cfg, "POST", "_api/web/ensureuser", {"logonName": f"i:0#.f|membership|{login}"})
        for listname in LISTS:
            sharepoint(cfg, "POST", _list_path(listname)
                       + f"/roleassignments/addroleassignment(principalid={user['Id']},roledefid={contribute['Id']})")
        print(f"gave {login} {contribute['Name']} on {', '.join(LISTS)}")
    if not apply:
        print("Nothing changed. Run with --apply at go-live (after approval).")


# ---- the logs, for the Power BI tracking page ------------------------------------------------------------------------
def list_items(cfg: dict, listname: str) -> list[dict]:
    """Every row of a list (the owner sees all rows whatever the item-level permissions), oldest first."""
    fields = [internal for _, internal, _ in list_columns(listname)]
    uri = _list_path(listname) + "/items?$top=5000&$orderby=Id&$select=" + ",".join(["Id", *fields])
    rows: list[dict] = []
    site = cfg["app"]["site"].rstrip("/") + "/"
    while uri:
        page = sharepoint(cfg, "GET", uri)
        rows += page["value"]
        following = page.get("odata.nextLink") or page.get("@odata.nextLink") or ""
        uri = following.split(site, 1)[1] if site in following else following
    return rows


def local_time(value: str, kind: str) -> str:
    """SharePoint's UTC time as Irish time (a date-only column is stored as local midnight in UTC)."""
    if not value:
        return ""
    when = datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(ZoneInfo("Europe/Dublin"))
    return when.strftime("%Y-%m-%d") if kind == "DateOnly" else when.strftime("%Y-%m-%d %H:%M:%S")


def export_logs(cfg: dict) -> None:
    """Both lists to data/OutcomeLog.csv and data/OpenLog.csv in the template columns (the model's Outcome Log and
    Open Log tables). The weekly extract keeps an export it finds in data."""
    for listname, (template, _) in LISTS.items():
        columns = list_columns(listname)
        items = list_items(cfg, listname)
        out = ROOT / "data" / template.replace(".template", "")
        with out.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow([display for display, _, _ in columns])
            for item in items:
                writer.writerow([local_time(item.get(internal) or "", kind) if kind in ("DateTime", "DateOnly")
                                 else str(item.get(internal) or "") for _, internal, kind in columns])
        print(f"{listname}: {len(items)} rows -> {out.relative_to(ROOT)}")


# ---- the flow RepBriefAsk: the 23 Oct 2026 app (v2), kept so that version still works if restored ----------------
def _respond(body: dict, run_after: dict, outputs: tuple[str, ...] = ASK_OUTPUTS) -> dict:
    return {"type": "Response", "kind": "PowerApp", "runAfter": run_after,
            "inputs": {"statusCode": 200, "body": body, "schema": {"type": "object", "properties": {
                name: {"title": name, "type": "string", "x-ms-dynamically-added": True} for name in outputs}}}}


def ask_flow_definition(cfg: dict) -> dict:
    """When Power Apps calls a flow (V2) with text, login, laststore (all required: the app passes them by position)
    -> Run script -> Respond to a Power App or flow. If the script can't run, the app gets the agent's fixed error
    reply with status "error" instead of a failed call."""
    excel = cfg["excel"]
    parameters = {"source": excel["source"], "drive": excel["drive"], "file": excel["file"],
                  "scriptId": excel["script_id"],
                  **{f"ScriptParameters/{name}": expression for name, expression in SCRIPT_ARGUMENTS.items()}}
    result = {name: f"@{{outputs('Run_script')?['body/result/{name}']}}" for name in ASK_OUTPUTS}
    error = {"status": "error", "store": "", "section": "", "candidates": "", "reply": replies.FLOW_ERROR_REPLY}
    trigger = {"manual": {"type": "Request", "kind": "PowerAppV2", "inputs": {"schema": {
        "type": "object", "properties": {name: flow_api.text_input(name, FLOW_INPUTS[name]) for name in ASK_INPUTS},
        "required": list(ASK_INPUTS)}}}}
    actions = {
        "Run_script": {**flow_api.connector_action(EXCEL, "RunScriptProd", parameters),
                       "metadata": {excel["file"]: excel["file_path"]}},
        "Respond_to_a_PowerApp_or_flow": _respond(result, {"Run_script": ["Succeeded"]}),
        "Respond_after_an_error": _respond(error, {"Run_script": ["Failed", "TimedOut"]}),
    }
    return flow_api.definition(trigger, actions, "Rep Brief app: answers a typed question with the RepBriefAnswer "
                                                 "Office Script (the same as the agent). No AI.")


def deploy_ask_flow(cfg: dict) -> str:
    app = cfg["app"]
    flow_id, properties = flow_api.save_flow(cfg, app.get("ask_flow_id", ""), ASK_FLOW_NAME, ask_flow_definition(cfg),
                                             flow_api.embedded_references({EXCEL: cfg["excel"]["connection"]}))
    app["ask_flow_id"] = flow_id
    save_config(cfg)
    print(f"{ASK_FLOW_NAME}: {flow_id} ({properties.get('state')})")
    return flow_id


# ---- the flow RepBriefData: this week's data for the app ---------------------------------------------------------
DATA_FLOW_NAME = "RepBriefData"
ONEDRIVE = "shared_onedriveforbusiness"
APP_DATA = ROOT / "data" / "app_data.json"


def app_data_path(cfg: dict) -> str:
    """data/app_data.json as a path in the owner's OneDrive (the agent workbook's folder, one level up, then data)."""
    return cfg["excel"]["file_path"].rsplit("/agent_kit/", 1)[0] + "/data/app_data.json"


def data_flow_definition(cfg: dict) -> dict:
    """When Power Apps calls a flow (V2), no inputs -> Get file content using path (the owner's OneDrive, so reps need
    no access to the file) -> Respond with the file as text. The app parses it once at start."""
    trigger = {"manual": {"type": "Request", "kind": "PowerAppV2",
                          "inputs": {"schema": {"type": "object", "properties": {}, "required": []}}}}
    actions = {
        "Get_app_data": flow_api.connector_action(ONEDRIVE, "GetFileContentByPath",
                                                  {"path": app_data_path(cfg), "inferContentType": False}),
        "Respond_to_a_PowerApp_or_flow": {
            "type": "Response", "kind": "PowerApp", "runAfter": {"Get_app_data": ["Succeeded"]},
            "inputs": {"statusCode": 200, "body": {"data": "@{base64ToString(body('Get_app_data')?['$content'])}"},
                       "schema": {"type": "object", "properties": {
                           "data": {"title": "data", "type": "string", "x-ms-dynamically-added": True}}}}},
    }
    return flow_api.definition(trigger, actions, "Rep Brief app: this week's data (data/app_data.json) for the app to "
                                                 "load at start. No AI.")


def deploy_data_flow(cfg: dict) -> str:
    app = cfg["app"]
    flow_id, properties = flow_api.save_flow(cfg, app.get("data_flow_id", ""), DATA_FLOW_NAME, data_flow_definition(cfg),
                                             flow_api.embedded_references({ONEDRIVE: cfg["connections"]["onedrive"]["name"]}))
    app["data_flow_id"] = flow_id
    save_config(cfg)
    print(f"{DATA_FLOW_NAME}: {flow_id} ({properties.get('state')})")
    return flow_id


def _run_timed(cfg: dict, flow_id: str, inputs: dict) -> tuple[int, object, float]:
    import time
    started = time.monotonic()
    code, body = flow_api.run_manual(cfg, flow_id, inputs)
    return code, body, time.monotonic() - started


def data_check(cfg: dict) -> int:
    """Call each data flow as the app does and compare what comes back with this week's files, byte for byte:
    RepBriefFile for every file in data/app (the v3.1 app), then for a name that isn't a plain file name (refused
    unread) and one with no file; then RepBriefData for data/app_data.json (the v3.0 app, kept for a restore)."""
    failures = 0
    if cfg["app"].get("file_flow_id"):
        files = sorted(APP_FILES.glob("*.json"))
        if not files:
            print(f"no files in {APP_FILES}: run tools/build_app_data.py")
            failures += 1
        for path in files:
            code, body, seconds = _run_timed(cfg, cfg["app"]["file_flow_id"], {"name": path.stem})
            local = path.read_text(encoding="utf-8")
            sent, state = (body.get("data"), body.get("status")) if isinstance(body, dict) else (None, None)
            same = state == "ok" and sent == local
            failures += not same
            print(f"{FILE_FLOW_NAME} {path.stem}: HTTP {code} in {seconds:.1f}s, status {state}; "
                  f"{len((sent or '').encode('utf-8')) / 1e3:.0f} KB {'identical to' if same else 'DIFFERENT from'} "
                  f"data/app/{path.name}")
            if not same and not sent:
                print("   ", str(body)[:300])
        for name, expected in (("../app_data", "bad-name"), ("no-such-file", "missing")):
            code, body, seconds = _run_timed(cfg, cfg["app"]["file_flow_id"], {"name": name})
            state = body.get("status") if isinstance(body, dict) else None
            failures += state != expected or bool(body.get("data") if isinstance(body, dict) else True)
            print(f"{FILE_FLOW_NAME} {name!r}: HTTP {code} in {seconds:.1f}s, status {state} "
                  f"({'as expected' if state == expected else 'EXPECTED ' + expected})")
    else:
        print(f"{FILE_FLOW_NAME} isn't deployed yet: py tools\\deploy_app.py file-flow")
        failures += 1
    if cfg["app"].get("data_flow_id"):
        code, body, seconds = _run_timed(cfg, cfg["app"]["data_flow_id"], {})
        sent = body.get("data") if isinstance(body, dict) else None
        local = APP_DATA.read_text(encoding="utf-8")
        same = sent == local
        failures += not same
        print(f"{DATA_FLOW_NAME} (v3.0): HTTP {code} in {seconds:.1f}s; {len((sent or '').encode('utf-8')) / 1e6:.2f} MB "
              f"{'identical to' if same else 'DIFFERENT from'} data/app_data.json ({len(local.encode('utf-8')) / 1e6:.2f} MB)")
        if not same and not sent:
            print("   ", str(body)[:500])
    return 1 if failures else 0


# ---- the flow RepBriefFile: one of the v3.1 app's files (data/app) ------------------------------------------------
FILE_FLOW_NAME = "RepBriefFile"
FILE_OUTPUTS = ("status", "data")   # what the app reads: .status ("ok", "missing" or "bad-name") and .data (the file)
APP_FILES = ROOT / "data" / "app"


def app_folder_path(cfg: dict) -> str:
    """data/app as a path in the owner's OneDrive, beside data/app_data.json."""
    return app_data_path(cfg).rsplit("/", 1)[0] + "/app/"


def file_flow_definition(cfg: dict) -> dict:
    """When Power Apps calls a flow (V2) with name (required, so the app passes it by position: RepBriefFile.Run("core"))
    -> if it is a plain file name (1 to 64 characters, none of . / \\ : %), Get file content using path
    data/app/<name>.json in the owner's OneDrive (so reps need no access to the files) -> Respond with status "ok" and
    the file as text. A file that can't be read gets "missing"; any other name gets "bad-name" and nothing is read, so
    the flow can return only this week's app files. The app checks status before it parses data."""
    name = "triggerBody()?['name']"
    trigger = {"manual": {"type": "Request", "kind": "PowerAppV2", "inputs": {"schema": {
        "type": "object", "required": ["name"], "properties": {
            "name": flow_api.text_input("name", "A file in data/app without .json: core, tests or tiles-<sm>.")}}}}}
    plain = {"and": [{"greater": [f"@length(coalesce({name}, ''))", 0]},
                     {"lessOrEquals": [f"@length(coalesce({name}, ''))", MAX_NAME]},
                     *({"not": {"contains": [f"@coalesce({name}, '')", character]}} for character in NOT_IN_A_NAME)]}
    read = {
        "Get_the_file": flow_api.connector_action(ONEDRIVE, "GetFileContentByPath", {
            "path": app_folder_path(cfg).replace("@", "@@") + f"@{{{name}}}.json", "inferContentType": False}),
        "Respond_with_the_file": _respond({"status": "ok", "data": "@{base64ToString(body('Get_the_file')?['$content'])}"},
                                          {"Get_the_file": ["Succeeded"]}, FILE_OUTPUTS),
        "Respond_missing": _respond({"status": "missing", "data": ""}, {"Get_the_file": ["Failed", "TimedOut"]}, FILE_OUTPUTS),
    }
    actions = {"Is_it_a_plain_file_name": {
        "type": "If", "expression": plain, "runAfter": {}, "actions": read,
        "else": {"actions": {"Respond_bad_name": _respond({"status": "bad-name", "data": ""}, {}, FILE_OUTPUTS)}}}}
    return flow_api.definition(trigger, actions, "Rep Brief app: one of this week's app files (data/app: core, tests, "
                                                 "each SM's tiles) for the app to load. No AI.")


def deploy_file_flow(cfg: dict) -> str:
    app = cfg["app"]
    flow_id, properties = flow_api.save_flow(cfg, app.get("file_flow_id", ""), FILE_FLOW_NAME, file_flow_definition(cfg),
                                             flow_api.embedded_references({ONEDRIVE: cfg["connections"]["onedrive"]["name"]}))
    app["file_flow_id"] = flow_id
    save_config(cfg)
    print(f"{FILE_FLOW_NAME}: {flow_id} ({properties.get('state')})")
    return flow_id


def status(cfg: dict) -> None:
    print("site:", cfg["app"]["site"])
    for listname in LISTS:
        fields = list_fields(cfg, listname)
        print(f"  {listname}: " + ", ".join(f"{display} [{fields[display]['TypeAsString']}]"
                                             for display, _, _ in list_columns(listname) if display in fields))
    problems = check_lists(cfg)
    print("  " + ("lists match the templates" if not problems else "; ".join(problems)))
    for name, key in ((FILE_FLOW_NAME, "file_flow_id"), (DATA_FLOW_NAME + " (v3.0 fallback)", "data_flow_id"),
                      (ASK_FLOW_NAME + " (v2 fallback)", "ask_flow_id")):
        if cfg["app"].get(key):
            flow = flow_api.get_flow(cfg, cfg["app"][key])
            print(f"{name}: {flow['properties'].get('state')} {flow_api.run_link(cfg, cfg['app'][key])}")


def smoke(cfg: dict) -> int:
    """Ask RepBriefAsk the agent's smoke questions through its trigger address, as the app would, and compare each
    answer field by field with the Python reference."""
    import datetime
    from deploy_agent import SMOKE, owner_data
    data = owner_data()   # the workbook's Settings: Owners, as the script reads them
    flow_id = cfg["app"]["ask_flow_id"]
    uri = flow_api.get_flow(cfg, flow_id)["properties"].get("flowTriggerUri")
    if not uri:
        raise SystemExit("RepBriefAsk has no trigger address; test it from the app instead")
    # RepBriefAsk can't pass the list just shown or an owner's view as, so the script sees neither.
    asked = [(text, login, last) for text, login, last, _listed, _section, view_as in SMOKE if not view_as]
    same = 0
    for text, login, last in asked:
        code, got, _ = http("POST", uri, token(cfg, HUB_SCOPE), {"text": text, "login": login, "laststore": last},
                            timeout=150)
        want = replies.answer(data, text, login, last, datetime.date.today().isoformat())
        ok = isinstance(got, dict) and all(got.get(name) == (want.get(name) or "") for name in ASK_OUTPUTS)
        same += ok
        print(("OK  " if ok else "DIFF"), code, (got or {}).get("status") if isinstance(got, dict) else str(got)[:120],
              "|", text)
    print(f"{same} of {len(asked)} identical to the Python reference")
    return 0 if same == len(asked) else 1


# ---- the published app, checked against the kit --------------------------------------------------------------------
KIT = ROOT / "powerapp_kit"
SCREEN = "scrRepBrief"
# What the 23 Oct 2026 app (v2) was bound to; RepBriefData replaced them on 27 Oct 2026, so none may be left in the app.
V2_SOURCES = ("Stores", "Route", "SMDirectory", "Sections", "Outcomes", "BuildInfo", ASK_FLOW_NAME)
V30_SOURCES = (DATA_FLOW_NAME,)   # the 27 Oct 2026 app's (v3.0) one-file flow; RepBriefFile replaced it on 29 Oct 2026
STUDIO_SAMPLES = {"DropDownSample", "ComboBoxSample", "CustomGallerySample"}   # sample tables Studio adds by itself
# Studio leaves out a property whose value is its default; these are the ones it dropped from the kit on paste.
STUDIO_DEFAULTS = {("FillPortions", "=0"), ("FillPortions", "=1"), ("Fill", "=RGBA(0, 0, 0, 0)"), ("Height", "=70"),
                   ("IsSearchable", "=true"), ("FontWeight", "=FontWeight.Semibold"), ("ShowScrollbar", "=true"),
                   ("BorderThickness", "=0"), ("TemplatePadding", "=5"), ("AutoStart", "=false"), ("Repeat", "=false"),
                   ("X", "=0"), ("Y", "=0")}
STUDIO_ADDED = {"Items.Value"}   # Studio adds the display field of a dropdown's Items


def published_package(cfg: dict) -> zipfile.ZipFile:
    """The app package (.msapp) Power Apps serves for the app: its screens, data sources and imported rows."""
    query = urllib.parse.quote(f"environment eq '{cfg['environment']['id']}'")
    code, app, _ = http("GET", f"{POWERAPPS_APPS}/{cfg['app']['id']}?api-version=2016-11-01&$filter={query}",
                        token(cfg, "https://service.powerapps.com//.default"))
    if code >= 400:
        raise SystemExit(f"app: {code} {str(app)[:300]}")
    uri = app["properties"]["appUris"]["documentUri"]["value"]
    with urllib.request.urlopen(uri, timeout=180) as response:
        return zipfile.ZipFile(io.BytesIO(response.read()))


def _controls(sequence, found=None) -> dict:
    found = {} if found is None else found
    for item in sequence or []:
        (name, control), = item.items()
        found[name] = control
        _controls(control.get("Children"), found)
    return found


def _same(a, b) -> bool:
    return re.sub(r"\s+", "", str(a)) == re.sub(r"\s+", "", str(b))


def _rules(package: zipfile.ZipFile, name: str) -> dict:
    """Every rule Studio keeps for one control, hidden ones included (the package's Controls/*.json)."""
    def find(node):
        if isinstance(node, dict):
            if node.get("Name") == name and "Rules" in node:
                return node
            node = list(node.values())
        if isinstance(node, list):
            return next((found for item in node if (found := find(item))), None)
        return None
    for item in package.namelist():
        if item.startswith("Controls/") and item.endswith(".json"):
            control = find(json.loads(package.read(item)))
            if control:
                return {rule["Property"]: rule.get("InvariantScript", "") for rule in control["Rules"]}
    return {}


def check_package(package: zipfile.ZipFile, cfg: dict) -> list[str]:
    """Everything that differs between the app package and the generated kit: App.OnStart, the screen (every control and
    formula; no OnVisible), and what the app is bound to (RepBriefFile and the two lists, nothing left from v2 or v3.0)."""
    problems = []
    app_props = yaml.safe_load(package.read("Src/App.pa.yaml").decode("utf-8"))["App"].get("Properties") or {}
    on_start = (KIT / "App_OnStart.fx").read_text(encoding="utf-8").strip()
    if not _same(app_props.get("OnStart", "").lstrip("="), on_start):
        problems.append("App.OnStart differs from powerapp_kit/App_OnStart.fx")
    screen = yaml.safe_load(package.read(f"Src/{SCREEN}.pa.yaml").decode("utf-8"))["Screens"][SCREEN]
    if (screen.get("Properties") or {}).get("OnVisible", "").lstrip("=").strip():
        problems.append("the screen's OnVisible is set; the kit has none (tmrLink opens the morning card's link)")
    kit = _controls(yaml.safe_load((KIT / "RepBrief_App.pa.yaml").read_text(encoding="utf-8")))
    app = _controls(screen.get("Children"))
    problems += [f"control {name} is missing" for name in kit if name not in app]
    problems += [f"control {name} is not in the kit" for name in app if name not in kit]
    for name, control in kit.items():
        if name not in app:
            continue
        if control["Control"].split("@")[0] != app[name]["Control"].split("@")[0]:
            problems.append(f"{name} is {app[name]['Control']}, the kit has {control['Control']}")
        mine, theirs = control.get("Properties") or {}, app[name].get("Properties") or {}
        for prop, value in mine.items():
            if prop not in theirs:
                if (prop, value) not in STUDIO_DEFAULTS:
                    problems.append(f"{name}.{prop} is missing (kit: {value[:60]})")
            elif not _same(theirs[prop], value):
                problems.append(f"{name}.{prop} is {str(theirs[prop])[:60]} (kit: {value[:60]})")
        problems += [f"{name}.{prop} is set in the app only" for prop in theirs
                     if prop not in mine and prop not in STUDIO_ADDED]
    # Studio works out the store picker's hidden SearchItems when DisplayFields is edited in Studio, not on paste: a
    # pasted picker keeps Search(ComboBoxSample, ...) and lists blank rows (27 Oct 2026; BUILD_GUIDE section 5).
    picker = (kit.get("cmbStore") or {}).get("Properties") or {}
    if picker:
        fields = ",".join(json.loads(picker["SearchFields"].lstrip("=")))
        searches = _rules(package, "cmbStore").get("SearchItems", "")
        if not _same(searches, f"Search({picker['Items'].lstrip('=')},cmbStore.SearchText,{fields})"):
            problems.append(f"cmbStore lists {searches[:50] or 'nothing'}, not its Items: re-enter its DisplayFields in Studio")
    sources = {d["Name"]: d for d in json.loads(package.read("References/DataSources.json"))["DataSources"]}
    bound = sources.get(FILE_FLOW_NAME, {}).get("FlowNameId")
    if bound != cfg["app"].get("file_flow_id"):
        problems.append(f"{FILE_FLOW_NAME} is bound to flow {bound}, not {cfg['app'].get('file_flow_id')}")
    for listname in LISTS:
        source = sources.get(listname, {})
        if source.get("DatasetName") != cfg["app"]["site"]:
            problems.append(f"{listname} is bound to {source.get('DatasetName')}, not {cfg['app']['site']}")
    problems += [f"{name} (v2) is still a data source" for name in V2_SOURCES if name in sources]
    problems += [f"{name} (v3.0) is still a data source" for name in V30_SOURCES if name in sources]
    problems += [f"data source {name} is not in the kit" for name in sources
                 if name not in {FILE_FLOW_NAME, *LISTS, *V2_SOURCES, *V30_SOURCES, *STUDIO_SAMPLES}]
    # App Checker's findings, as Studio saved them in the package (the 27 Oct 2026 app had 40; v3.1 has none).
    for item in package.namelist():
        if item.lower().endswith(".sarif"):
            found = [r for run in json.loads(package.read(item).decode("utf-8-sig")).get("runs", [])
                     for r in run.get("results", [])]
            for rule, count in sorted(collections.Counter(r.get("ruleId", "?") for r in found).items()):
                where = sorted({(r.get("locations") or [{}])[0].get("logicalLocations", [{}])[0].get("fullyQualifiedName", "")
                                for r in found if r.get("ruleId", "?") == rule})
                problems.append(f"App Checker: {count} x {rule} ({', '.join(w for w in where if w)[:120]})")
    return problems


def check(cfg: dict) -> int:
    """The published app against the generated kit, then the data flows against this week's files (data_check)."""
    problems = check_package(published_package(cfg), cfg)
    for problem in problems:
        print("DIFF", problem)
    print("the published app matches the generated kit" if not problems else f"{len(problems)} difference(s)")
    return max(1 if problems else 0, data_check(cfg))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("lists", "permissions", "grant-sms", "flow", "data-flow", "file-flow",
                                            "data-check", "smoke", "check", "status", "export-logs"))
    parser.add_argument("--apply", action="store_true", help="grant-sms: really give the SMs access (go-live only)")
    parser.add_argument("--only", default="", help="grant-sms: just this SM login (a one-SM test)")
    args = parser.parse_args()
    cfg = load_config()
    if args.command in ("smoke", "check", "data-check"):
        return {"smoke": smoke, "check": check, "data-check": data_check}[args.command](cfg)
    if args.command == "grant-sms":
        grant_sms(cfg, apply=args.apply, only=args.only)
        return 0
    {"lists": ensure_lists, "permissions": lock_lists, "flow": deploy_ask_flow, "data-flow": deploy_data_flow,
     "file-flow": deploy_file_flow, "status": status, "export-logs": export_logs}[args.command](cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
