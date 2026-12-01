"""Deploy the Rep Brief project's Teams agent, RepAI, to Copilot Studio (pilot) through the Dataverse and connector APIs.

    py tools\\deploy_agent.py status     # what exists: connection, flow, agent name and logo, settings, topics, last publish
    py tools\\deploy_agent.py script     # install the Office Script (RepBriefAnswer.osts) in OneDrive's Office Scripts
    py tools\\deploy_agent.py flow       # connection reference + agent flow "Rep Brief - Answer" (creates, or updates)
    py tools\\deploy_agent.py agent      # name and logo, classic settings, Fallback + Conversation Start topics, others off
    py tools\\deploy_agent.py publish    # publish the agent and wait for the result
    py tools\\deploy_agent.py smoke      # run the Office Script in Excel Online for sample questions, compare with Python
    py tools\\deploy_agent.py runs       # the flow's latest runs (real conversations), each reply compared with Python

Identifiers (environment, agent, Excel connection, OneDrive drive/file/script, flow) live in config/tenant.json.
Tokens come from the scorecard app's auth.get_token with allow_interactive=False: the cached sign-in is reused
silently, and the script stops rather than prompting if that fails.

The agent's display name (agent_replies.AGENT_NAME, "RepAI" since 5 Nov 2026) and logo (agent_kit/logo: the agent's
icon and the Teams app's colour and outline icons) are set by `agent`, so a redeploy keeps them. Internal names stay
as they were (schema new_RepBrief, flow "Rep Brief - Answer", script RepBriefAnswer).

A topic written through the API must also be linked to the flow it calls (botcomponent_workflow), as Copilot Studio's
editor does; `agent` adds that link, without which publishing fails with "CloudFlow ... not found".

Since 7 Nov 2026 the topic also passes the list just shown and its question (lastcandidates, lastsection; outputs
candidates and section), so "2" picks from it: after a change of inputs, run script, flow, agent and publish together.
Since 26 Nov 2026 it also passes viewas (the SM an owner is viewing as; output viewas), for "view as <SM>". The script's
viewAs parameter is optional, so the flow saved before it keeps working while the new script is installed.
"""
from __future__ import annotations

import argparse
import base64
import gzip
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

import agent_replies as replies

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "tenant.json"
TOPIC_TEMPLATE = ROOT / "agent_kit" / "topic_fallback.yaml"
# The RepAI logo: the colour mark is the agent's icon (its avatar in chats) and the Teams
# app's colour icon (192 x 192); the outline is the Teams app-bar icon (32 x 32, white on transparent).
COLOUR_ICON = ROOT / "agent_kit" / "logo" / "repAI-mark-192.png"
OUTLINE_ICON = ROOT / "agent_kit" / "logo" / "repAI-outline-32.png"
PLACEHOLDER_FLOW_ID = "00000000-0000-0000-0000-000000000000"
EXCEL_API = "/providers/Microsoft.PowerApps/apis/shared_excelonlinebusiness"
SHAREPOINT_API = "/providers/Microsoft.PowerApps/apis/shared_sharepointonline"
FLOW_INPUTS = {
    "text": "The rep's message, exactly as typed or dictated.",
    "login": "The rep's sign-in (user principal name).",
    "laststore": "The LR code of the store open in the conversation, or blank.",
    "lastcandidates": "The LR codes of the list just shown, separated by |, or blank (so '2' picks from it).",
    "lastsection": "The question the list just shown was for (a tile name), or blank.",
    "viewas": "The SM an owner is viewing as (the last answer's viewas), or blank.",
}
FLOW_OUTPUTS = {
    "reply": "The reply to send, exactly as written.",
    "status": "store, candidates, route, help, none, scorecard, next, gaps, otherchain, nochain, viewas or error.",
    "store": "The LR code answered for, or blank.",
    "candidates": "The LR codes listed to pick from, separated by |, or blank.",
    "section": "The tile the reply is about (Brief = all tiles), or blank.",
    "viewas": "The SM an owner is viewing as from now on, or blank (always blank for anyone who isn't an owner).",
}
# After the reply has gone, the flow logs the question to the app's 'Rep Brief Asks' list (the app's own columns,
# Source "agent"), so the pilot sees the agent's questions next to the app's. Logging never delays or changes a reply.
TEXT = "coalesce(triggerBody()?['text'], '')"
# The script's answer, from the retry when there was one (outputs of an action that didn't run are null).
RESULT = "coalesce(outputs('Run_script_again')?['body/result/{name}'], outputs('Run_script')?['body/result/{name}'])"
# Excel Online usually answers in 4 to 9 seconds and in up to 20 from cold, but on 25 Nov 2026 one run hung for 18
# minutes and Copilot Studio, which waits 100 seconds for the whole flow, showed the rep "FlowActionTimedOut". A run that
# takes longer than RUN_TIMEOUT is tried once more (RETRY_TIMEOUT); if that fails too, the rep gets FLOW_ERROR_REPLY.
RUN_TIMEOUT, RETRY_TIMEOUT = "PT40S", "PT45S"
RESPONSES = ("Respond_to_the_agent", "Respond_after_trying_again", "Respond_to_the_agent_after_an_error")
LOG_FIELDS = {
    "Title": f"@{{if(empty({TEXT}), '(no text)', take({TEXT}, 255))}}",
    "OpenedAt": "@{utcNow()}",
    "Login": "@{toLower(coalesce(triggerBody()?['login'], ''))}",
    "SM": f"@{{coalesce({RESULT.format(name='sm')}, '')}}",
    "StoreKey": f"@{{coalesce({RESULT.format(name='store')}, '')}}",
    "Source": "agent",
    "Query": f"@{{{TEXT}}}",
    "Resolved": f"@{{coalesce({RESULT.format(name='status')}, 'error')}}",
    "Build": f"@{{replace(coalesce({RESULT.format(name='build')}, ''), 'T', ' ')}}",
}
SCRIPT_ARGUMENTS = {   # Office Script parameter -> flow expression (blank when the agent sends nothing)
    "text": "@coalesce(triggerBody()?['text'], '')",
    "login": "@coalesce(triggerBody()?['login'], '')",
    "lastStore": "@coalesce(triggerBody()?['laststore'], '')",
    "today": "@formatDateTime(convertFromUtc(utcNow(), 'GMT Standard Time'), 'yyyy-MM-dd')",
    "lastCandidates": "@coalesce(triggerBody()?['lastcandidates'], '')",
    "lastSection": "@coalesce(triggerBody()?['lastsection'], '')",
    "viewAs": "@coalesce(triggerBody()?['viewas'], '')",
}
# Topics switched off so that every message reaches Fallback: trigger-phrase topics (an utterance such as "talk to
# the manager" could match Escalate), Conversational boosting (generative answers) and End of Conversation (only
# reached from Goodbye and Escalate).
TOPICS_OFF = ("Greeting", "Goodbye", "ThankYou", "StartOver", "Escalate", "EndofConversation", "Search")


# ---- configuration and HTTP ----------------------------------------------------------------------------------------
def load_config(path: Path = CONFIG) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def save_config(cfg: dict, path: Path = CONFIG) -> None:
    path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")


def token(cfg: dict, scope: str) -> str:
    sys.path.insert(0, cfg["auth_module_dir"])
    import auth   # the scorecard app's shared token cache (silent reuse only)
    return auth.get_token(scopes=[scope], allow_interactive=False)["access_token"]


def http(method: str, url: str, bearer: str, body=None, headers: dict | None = None, timeout: int = 120):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {bearer}", "Accept": "application/json", "Content-Type": "application/json",
        "OData-MaxVersion": "4.0", "OData-Version": "4.0", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = _decode(response.read())
            return response.status, (json.loads(raw) if raw.strip() else {}), dict(response.headers)
    except urllib.error.HTTPError as error:
        return error.code, _decode(error.read(), "replace"), dict(error.headers)


def _decode(raw: bytes, errors: str = "strict") -> str:
    if raw[:2] == b"\x1f\x8b":   # SharePoint answers through the connector gzip-compressed
        raw = gzip.decompress(raw)
    return raw.decode("utf-8", errors)


class Dataverse:
    def __init__(self, cfg: dict):
        self.base = cfg["environment"]["dataverse"].rstrip("/") + "/api/data/v9.2/"
        self.bearer = token(cfg, cfg["environment"]["dataverse"].rstrip("/") + "/.default")

    def call(self, method: str, path: str, body=None, headers=None):
        status, payload, response_headers = http(method, self.base + path, self.bearer, body, headers)
        if status >= 400:
            raise RuntimeError(f"{method} {path} -> {status}: {str(payload)[:800]}")
        return payload, response_headers

    def get(self, path: str):
        return self.call("GET", path)[0]


# ---- the agent flow ------------------------------------------------------------------------------------------------
def _text_property(name: str, description: str) -> dict:
    return {"title": name, "type": "string", "description": description, "x-ms-content-hint": "TEXT",
            "x-ms-dynamically-added": True}


def _respond(body: dict, run_after: dict, name: str, outputs: dict | None = None) -> dict:
    return {"type": "Response", "kind": "Skills", "runAfter": run_after,
            "inputs": {"schema": {"type": "object", "additionalProperties": {},
                                  "properties": {k: _text_property(k, d) for k, d in (outputs or FLOW_OUTPUTS).items()}},
                       "statusCode": 200, "body": body},
            "metadata": {"operationMetadataId": str(uuid.uuid5(uuid.NAMESPACE_URL, f"rep-brief/{name}"))}}


def flow_clientdata(cfg: dict) -> dict:
    """The agent flow: When an agent calls the flow -> Run script (Excel Online; once more if it fails or takes longer
    than RUN_TIMEOUT) -> Respond to the agent. If neither run works, a third response sends the fixed FLOW_ERROR_REPLY
    instead of failing the conversation."""
    excel = cfg["excel"]
    parameters = {"source": excel["source"], "drive": excel["drive"], "file": excel["file"], "scriptId": excel["script_id"],
                  **{f"ScriptParameters/{name}": expression for name, expression in SCRIPT_ARGUMENTS.items()}}

    def run(name: str, run_after: dict, timeout: str) -> dict:
        return {"type": "OpenApiConnection", "runAfter": run_after,
                "inputs": {"host": {"apiId": EXCEL_API, "operationId": "RunScriptProd",
                                    "connectionName": "shared_excelonlinebusiness"},
                           "parameters": parameters},
                "limit": {"timeout": timeout},
                "metadata": {"operationMetadataId": str(uuid.uuid5(uuid.NAMESPACE_URL, f"rep-brief/{name}")),
                             excel["file"]: excel["file_path"]}}

    def result(action: str) -> dict:
        return {name: f"@{{outputs('{action}')?['body/result/{name}']}}" for name in FLOW_OUTPUTS}

    definition = {
        "$schema": "https://schema.management.azure.com/providers/Microsoft.Logic/schemas/2016-06-01/workflowdefinition.json#",
        "contentVersion": "1.0.0.0",
        "parameters": {"$authentication": {"defaultValue": {}, "type": "SecureObject"},
                       "$connections": {"defaultValue": {}, "type": "Object"}},
        "triggers": {"manual": {
            "type": "Request", "kind": "Skills",
            # No input is required: Copilot Studio refuses to send a blank value to a required input, and blank is
            # normal here (no store open yet, an image with no text).
            "inputs": {"schema": {"type": "object",
                                  "properties": {k: _text_property(k, d) for k, d in FLOW_INPUTS.items()}}},
            "metadata": {"operationMetadataId": str(uuid.uuid5(uuid.NAMESPACE_URL, "rep-brief/manual"))}}},
        "actions": {
            "Run_script": run("Run_script", {}, RUN_TIMEOUT),
            "Run_script_again": run("Run_script_again", {"Run_script": ["Failed", "TimedOut"]}, RETRY_TIMEOUT),
            "Respond_to_the_agent": _respond(result("Run_script"), {"Run_script": ["Succeeded"]}, "Respond_to_the_agent"),
            "Respond_after_trying_again": _respond(result("Run_script_again"), {"Run_script_again": ["Succeeded"]},
                                                   "Respond_after_trying_again"),
            # An owner's view as is kept through an error (the topic stores whatever viewas comes back).
            "Respond_to_the_agent_after_an_error": _respond(
                {"reply": replies.FLOW_ERROR_REPLY, "status": "error", "store": "", "candidates": "", "section": "",
                 "viewas": "@{coalesce(triggerBody()?['viewas'], '')}"},
                {"Run_script_again": ["Failed", "TimedOut"]}, "Respond_to_the_agent_after_an_error"),
        },
        "outputs": {},
        "description": "Rep Brief: runs the RepBriefAnswer Office Script and returns its fixed reply. No AI.",
        "metadata": {"defaultToEmbeddedConnections": True},
    }
    references = {"shared_excelonlinebusiness": {
        "api": {"name": "shared_excelonlinebusiness"},
        "connection": {"connectionReferenceLogicalName": cfg["flow"]["connection_reference"]},
        "runtimeSource": "embedded"}}
    log = cfg["flow"].get("log")
    if log:
        # Runs once whichever response went (the others are skipped).
        definition["actions"]["Log_the_question"] = {
            "type": "OpenApiConnection",
            "runAfter": {name: ["Succeeded", "Skipped"] for name in RESPONSES},
            "inputs": {"host": {"apiId": SHAREPOINT_API, "operationId": "PostItem",
                                "connectionName": "shared_sharepointonline"},
                       "parameters": {"dataset": log["site"], "table": log["list_id"],
                                      **{f"item/{name}": value for name, value in LOG_FIELDS.items()}}},
            "metadata": {"operationMetadataId": str(uuid.uuid5(uuid.NAMESPACE_URL, "rep-brief/Log_the_question"))}}
        references["shared_sharepointonline"] = {
            "api": {"name": "shared_sharepointonline"},
            "connection": {"connectionReferenceLogicalName": log["connection_reference"]},
            "runtimeSource": "embedded"}
    return {"properties": {"connectionReferences": references, "definition": definition}, "schemaVersion": "1.0.0.0"}


def workflow_record(cfg: dict) -> dict:
    """The Dataverse workflow row for an agent flow (the fields Copilot Studio writes for one it creates)."""
    return {"name": cfg["flow"]["name"], "type": 1, "category": 5, "mode": 0, "scope": 4, "ondemand": False,
            "triggeroncreate": False, "triggerondelete": False, "asyncautodelete": False,
            "syncworkflowlogonfailure": False, "runas": 1, "istransacted": True, "introducedversion": "1.0",
            "businessprocesstype": 0, "modernflowtype": 1, "primaryentity": "none",
            "description": "Rep Brief: runs the RepBriefAnswer Office Script and returns its fixed reply. No AI.",
            "clientdata": json.dumps(flow_clientdata(cfg), ensure_ascii=False)}


def ensure_connection_reference(cfg: dict, dv: Dataverse, name: str = "", display: str = "Rep Brief - Excel Online (Business)",
                                connector: str = EXCEL_API, connection: str = "") -> str:
    name = name or cfg["flow"]["connection_reference"]
    found = dv.get("connectionreferences?$select=connectionreferenceid,connectionid&$filter="
                   + urllib.parse.quote(f"connectionreferencelogicalname eq '{name}'"))["value"]
    if found:
        return found[0]["connectionreferenceid"]
    _, headers = dv.call("POST", "connectionreferences", {
        "connectionreferencelogicalname": name, "connectionreferencedisplayname": display,
        "connectorid": connector, "connectionid": connection or cfg["excel"]["connection"]})
    return headers["OData-EntityId"].rsplit("(", 1)[1].rstrip(")")


def update_flow(cfg: dict) -> None:
    """Replace the existing flow's definition through the Power Automate API (a Dataverse PATCH on a published flow
    can be refused), keeping its connection references and adding the log list's SharePoint one."""
    bearer = token(cfg, "https://service.flow.microsoft.com//.default")
    url = (f"https://api.flow.microsoft.com/providers/Microsoft.ProcessSimple/environments/{cfg['environment']['id']}"
           f"/flows/{cfg['flow']['id']}?api-version=2016-11-01")
    code, current, _ = http("GET", url, bearer)
    if code >= 400:
        raise SystemExit(f"flow GET: {code} {str(current)[:300]}")
    definition = flow_clientdata(cfg)["properties"]["definition"]
    references = dict(current["properties"]["connectionReferences"])
    log = cfg["flow"].get("log")
    if log:
        references["shared_sharepointonline"] = {
            "connectionName": cfg["connections"]["sharepoint"]["name"],
            "connectionReferenceLogicalName": log["connection_reference"], "source": "Embedded",
            "id": SHAREPOINT_API, "tier": "Standard", "apiName": "sharepointonline"}
    code, updated, _ = http("PATCH", url, bearer, {"properties": {
        "displayName": cfg["flow"]["name"], "definition": definition, "connectionReferences": references}})
    if code >= 400:
        raise SystemExit(f"flow PATCH: {code} {str(updated)[:500]}")
    print("flow updated:", updated["properties"]["state"], updated["properties"]["lastModifiedTime"])


def deploy_flow(cfg: dict) -> str:
    dv = Dataverse(cfg)
    reference = ensure_connection_reference(cfg, dv)
    print("connection reference:", reference)
    log = cfg["flow"].get("log")
    if log:
        print("log connection reference:", ensure_connection_reference(
            cfg, dv, log["connection_reference"], "Rep Brief - SharePoint (question log)", SHAREPOINT_API,
            cfg["connections"]["sharepoint"]["name"]))
    if cfg["flow"].get("id"):
        update_flow(cfg)
        return cfg["flow"]["id"]
    _, headers = dv.call("POST", "workflows", workflow_record(cfg))
    flow_id = headers["OData-EntityId"].rsplit("(", 1)[1].rstrip(")")
    dv.call("PATCH", f"workflows({flow_id})", {"statecode": 1, "statuscode": 2})
    cfg["flow"]["id"] = flow_id
    save_config(cfg)
    print("flow created and turned on:", flow_id)
    return flow_id


# ---- the agent flow Rep Brief - Data (the Power Fx engine, 25 Nov 2026) ---------------------------------------------
# The agent answers in its own topic (tools/build_agent_topic.py) and needs only files: this week's lookup.json once per
# conversation, and a store's replies (data/agent/<LR code>.json) when that store is opened. The flow reads one file from
# the owner's OneDrive (so reps need no access to it), says what today is in Ireland, and, after it has responded, logs
# the question to 'Rep Brief Asks' as the old flow did. No Excel, no AI.
ONEDRIVE_API = "/providers/Microsoft.PowerApps/apis/shared_onedriveforbusiness"
DATA_FLOW_NAME = "Rep Brief - Data"
DATA_FLOW_DESCRIPTION = ("Rep Brief: one of this week's agent files (data/agent) for the RepAI agent to answer from, and "
                         "the question log. No AI.")
NOT_IN_A_NAME, MAX_NAME = (".", "/", "\\", ":", "%"), 64   # a file name with none of these: no folder, extension or encoding
DATA_FLOW_INPUTS = {
    "file": "A file in data/agent without .json (lookup, tests or an LR code), or blank to log only.",
    "text": "The rep's message, exactly as typed or dictated.",
    "login": "The rep's sign-in (user principal name).",
    "status": "What the agent answered (store, candidates, route, ...); blank when nothing is to be logged.",
    "store": "The LR code answered for, or blank.",
    "sm": "The SM the sign-in matched, or blank.",
    "build": "The build the answer came from.",
}
DATA_FLOW_OUTPUTS = {
    "status": "ok, missing (the file can't be read) or bad-name (not a plain file name; nothing read).",
    "data": "The file as text, or blank.",
    "today": "Today's date in Ireland, yyyy-MM-dd.",
}
_IN = "coalesce(triggerBody()?['{name}'], '')"
DATA_LOG_FIELDS = {
    "Title": f"@{{if(empty({_IN.format(name='text')}), '(no text)', take({_IN.format(name='text')}, 255))}}",
    "OpenedAt": "@{utcNow()}",
    "Login": f"@{{toLower({_IN.format(name='login')})}}",
    "SM": f"@{{{_IN.format(name='sm')}}}",
    "StoreKey": f"@{{{_IN.format(name='store')}}}",
    "Source": "agent",
    "Query": f"@{{{_IN.format(name='text')}}}",
    "Resolved": f"@{{{_IN.format(name='status')}}}",
    "Build": f"@{{replace({_IN.format(name='build')}, 'T', ' ')}}",
}


def agent_folder_path(cfg: dict) -> str:
    """data/agent as a path in the owner's OneDrive (the agent workbook's folder, one level up, then data/agent)."""
    return cfg["excel"]["file_path"].rsplit("/agent_kit/", 1)[0] + "/data/agent/"


def _meta(name: str) -> dict:
    return {"operationMetadataId": str(uuid.uuid5(uuid.NAMESPACE_URL, f"rep-brief-data/{name}"))}


def data_flow_definition(cfg: dict) -> dict:
    """When an agent calls the flow -> Today (Irish date) -> if file is a plain name: Get file content using path
    data/agent/<file>.json -> Respond (ok and the file, or missing); otherwise Respond (ok with no file when none was
    asked for, else bad-name) -> then, if status is set, log the question to 'Rep Brief Asks'."""
    file, today = _IN.format(name="file"), "@{outputs('Today')}"
    plain = {"and": [{"greater": [f"@length({file})", 0]}, {"lessOrEquals": [f"@length({file})", MAX_NAME]},
                     *({"not": {"contains": [f"@{file}", character]}} for character in NOT_IN_A_NAME)]}
    respond = lambda body, after, name: _respond({**body, "today": today}, after, name, DATA_FLOW_OUTPUTS)
    read = {
        "Get_the_file": {"type": "OpenApiConnection", "runAfter": {},
                         "inputs": {"host": {"apiId": ONEDRIVE_API, "operationId": "GetFileContentByPath",
                                             "connectionName": "shared_onedriveforbusiness"},
                                    "parameters": {"path": agent_folder_path(cfg).replace("@", "@@") + f"@{{{file}}}.json",
                                                   "inferContentType": False}},
                         "metadata": _meta("Get_the_file")},
        "Respond_with_the_file": respond({"status": "ok", "data": "@{base64ToString(body('Get_the_file')?['$content'])}"},
                                         {"Get_the_file": ["Succeeded"]}, "Respond_with_the_file"),
        "Respond_missing": respond({"status": "missing", "data": ""}, {"Get_the_file": ["Failed", "TimedOut"]},
                                   "Respond_missing"),
    }
    log = cfg["flow"]["log"]
    actions = {
        "Today": {"type": "Compose", "runAfter": {},
                  "inputs": "@formatDateTime(convertFromUtc(utcNow(), 'GMT Standard Time'), 'yyyy-MM-dd')",
                  "metadata": _meta("Today")},
        "Is_it_a_plain_file_name": {
            "type": "If", "expression": plain, "runAfter": {"Today": ["Succeeded"]}, "actions": read,
            "else": {"actions": {"Respond_without_a_file": respond(
                {"status": f"@{{if(empty({file}), 'ok', 'bad-name')}}", "data": ""}, {}, "Respond_without_a_file")}},
            "metadata": _meta("Is_it_a_plain_file_name")},
        # After the response has gone, so logging never delays or changes a reply.
        "Was_it_an_answer": {
            "type": "If", "expression": {"not": {"equals": [f"@{_IN.format(name='status')}", ""]}},
            "runAfter": {"Is_it_a_plain_file_name": ["Succeeded", "Failed", "Skipped", "TimedOut"]},
            "actions": {"Log_the_question": {
                "type": "OpenApiConnection", "runAfter": {},
                "inputs": {"host": {"apiId": SHAREPOINT_API, "operationId": "PostItem",
                                    "connectionName": "shared_sharepointonline"},
                           "parameters": {"dataset": log["site"], "table": log["list_id"],
                                          **{f"item/{name}": value for name, value in DATA_LOG_FIELDS.items()}}},
                "metadata": _meta("Log_the_question")}},
            "else": {"actions": {}}, "metadata": _meta("Was_it_an_answer")},
    }
    trigger = {"manual": {"type": "Request", "kind": "Skills",
                          "inputs": {"schema": {"type": "object", "properties": {
                              k: _text_property(k, d) for k, d in DATA_FLOW_INPUTS.items()}}},
                          "metadata": _meta("manual")}}
    return {"$schema": "https://schema.management.azure.com/providers/Microsoft.Logic/schemas/2016-06-01/workflowdefinition.json#",
            "contentVersion": "1.0.0.0",
            "parameters": {"$authentication": {"defaultValue": {}, "type": "SecureObject"},
                           "$connections": {"defaultValue": {}, "type": "Object"}},
            "triggers": trigger, "actions": actions, "outputs": {}, "description": DATA_FLOW_DESCRIPTION}


def data_flow_clientdata(cfg: dict) -> dict:
    references = {api: {"api": {"name": api}, "connection": {"connectionReferenceLogicalName": logical},
                        "runtimeSource": "embedded"}
                  for api, logical in (("shared_onedriveforbusiness", cfg["data_flow"]["connection_reference"]),
                                       ("shared_sharepointonline", cfg["flow"]["log"]["connection_reference"]))}
    return {"properties": {"connectionReferences": references, "definition": data_flow_definition(cfg)},
            "schemaVersion": "1.0.0.0"}


def deploy_data_flow(cfg: dict) -> str:
    """Create the agent flow Rep Brief - Data (switched on), or replace its definition through the Power Automate API."""
    dv = Dataverse(cfg)
    data = cfg.setdefault("data_flow", {"name": DATA_FLOW_NAME, "connection_reference": "new_RepBrief.cr.OneDrive"})
    print("OneDrive connection reference:", ensure_connection_reference(
        cfg, dv, data["connection_reference"], "Rep Brief - OneDrive (agent files)", ONEDRIVE_API,
        cfg["connections"]["onedrive"]["name"]))
    print("log connection reference:", ensure_connection_reference(
        cfg, dv, cfg["flow"]["log"]["connection_reference"], "Rep Brief - SharePoint (question log)", SHAREPOINT_API,
        cfg["connections"]["sharepoint"]["name"]))
    if data.get("id"):
        bearer = token(cfg, "https://service.flow.microsoft.com//.default")
        url = (f"https://api.flow.microsoft.com/providers/Microsoft.ProcessSimple/environments/{cfg['environment']['id']}"
               f"/flows/{data['id']}?api-version=2016-11-01")
        code, current, _ = http("GET", url, bearer)
        if code >= 400:
            raise SystemExit(f"data flow GET: {code} {str(current)[:300]}")
        code, updated, _ = http("PATCH", url, bearer, {"properties": {
            "displayName": data["name"], "definition": data_flow_definition(cfg),
            "connectionReferences": current["properties"]["connectionReferences"]}})
        if code >= 400:
            raise SystemExit(f"data flow PATCH: {code} {str(updated)[:500]}")
        print("data flow updated:", updated["properties"]["state"], updated["properties"]["lastModifiedTime"])
        return data["id"]
    record = {**workflow_record(cfg), "name": data["name"], "description": DATA_FLOW_DESCRIPTION,
              "clientdata": json.dumps(data_flow_clientdata(cfg), ensure_ascii=False)}
    _, headers = dv.call("POST", "workflows", record)
    flow_id = headers["OData-EntityId"].rsplit("(", 1)[1].rstrip(")")
    dv.call("PATCH", f"workflows({flow_id})", {"statecode": 1, "statuscode": 2})
    data["id"] = flow_id
    save_config(cfg)
    print("data flow created and turned on:", flow_id)
    return flow_id


# ---- the agent -----------------------------------------------------------------------------------------------------
def fallback_topic(flow_id: str, template: Path = TOPIC_TEMPLATE) -> str:
    """The Fallback topic as Copilot Studio stores it: the reference YAML without its comment header."""
    lines = [line for line in template.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#")]
    return "\n".join(lines).strip().replace(PLACEHOLDER_FLOW_ID, flow_id) + "\n"


def engine_topic(cfg: dict) -> tuple[str, str]:
    """The Fallback topic to deploy and the flow it calls. agent.engine "powerfx" (25 Nov 2026): the topic answers
    in Power Fx from the files the flow Rep Brief - Data reads (tools/build_agent_topic.py). Anything else: the
    Office Script topic and its flow Rep Brief - Answer (agent_kit/topic_fallback.yaml), which can be restored by
    setting agent.engine to "script" and running `agent` and `publish`."""
    if cfg["agent"].get("engine") == "powerfx":
        import build_agent_topic
        flow_id = cfg.get("data_flow", {}).get("id")
        if not flow_id:
            raise SystemExit("Create the data flow first: py tools\\deploy_agent.py data-flow")
        return build_agent_topic.topic_yaml(flow_id), flow_id
    return fallback_topic(cfg["flow"]["id"]), cfg["flow"]["id"]


def conversation_start_topic() -> str:
    return ("kind: AdaptiveDialog\nbeginDialog:\n  kind: OnConversationStart\n  id: main\n  actions:\n"
            "    - kind: SendActivity\n      id: sendMessage_repBriefWelcome\n      activity:\n        text:\n"
            f"          - {json.dumps(replies.CONVERSATION_START, ensure_ascii=False)}\n")


def agent_configuration(current: dict) -> dict:
    """Classic (rules) orchestration with every generative capability off."""
    config = json.loads(json.dumps(current))
    config.setdefault("settings", {})["GenerativeActionsEnabled"] = False
    ai = config.setdefault("aISettings", {"$kind": "AISettings"})
    ai.update({"useModelKnowledge": False, "isFileAnalysisEnabled": False, "isSemanticSearchEnabled": False})
    for key, value in config["settings"].items():
        if isinstance(value, dict):
            capabilities = value.get("content", {}).get("capabilities")
            if isinstance(capabilities, dict) and "webBrowsing" in capabilities:
                capabilities["webBrowsing"] = False
    config.pop("recognizer", None)
    return config


def icon_base64(path: Path) -> str:
    """A PNG as Dataverse stores agent and Teams icons: plain base64, no data: prefix."""
    return base64.b64encode(path.read_bytes()).decode("ascii")


def agent_branding(bot: dict) -> dict:
    """The agent row's name and logo: the display name (agent_replies.AGENT_NAME, which Teams also shows as the app's
    name), the agent's own icon (its avatar in chats) and the Teams app's colour and outline icons. Everything else in
    the Teams and Microsoft 365 details (app version, bot registration, Microsoft 365 title) is kept as it is."""
    manifest = json.loads(bot.get("applicationmanifestinformation") or "{}") or {"$kind": "ApplicationDetails"}
    teams = manifest.setdefault("teams", {"$kind": "TeamsApplicationDetails"})
    teams["colorIcon"] = icon_base64(COLOUR_ICON)
    teams["outlineIcon"] = icon_base64(OUTLINE_ICON)
    return {"name": replies.AGENT_NAME, "iconbase64": icon_base64(COLOUR_ICON),
            "applicationmanifestinformation": json.dumps(manifest, ensure_ascii=False)}


def gpt_component(cfg: dict, dv: Dataverse) -> dict | None:
    """The agent's default GPT component (schema <agent>.gpt.default), which carries the agent's name as well."""
    flt = urllib.parse.quote(f"_parentbotid_value eq {cfg['agent']['id']} and componenttype eq 15")
    rows = dv.get(f"botcomponents?$select=botcomponentid,schemaname,name&$filter={flt}")["value"]
    return next((row for row in rows if row["schemaname"].endswith(".gpt.default")), None)


def bot_components(cfg: dict, dv: Dataverse) -> dict[str, dict]:
    flt = urllib.parse.quote(f"_parentbotid_value eq {cfg['agent']['id']}")
    rows = dv.get(f"botcomponents?$select=botcomponentid,schemaname,componenttype,statecode&$filter={flt}")["value"]
    return {row["schemaname"].split(".")[-1]: row for row in rows if ".topic." in row["schemaname"]}


def ensure_flow_link(dv: Dataverse, component_id: str, flow_id: str) -> bool:
    """Copilot Studio finds the flows a topic calls through the botcomponent_workflow link, which its editor writes
    when a flow node is added. A topic written through the API needs the link added the same way, or publishing
    fails with "CloudFlow ... not found". Returns True if the link was added."""
    linked = dv.get(f"workflows({flow_id})?$select=workflowid&$expand=botcomponent_workflow($select=botcomponentid)")
    if any(row["botcomponentid"] == component_id for row in linked.get("botcomponent_workflow", [])):
        return False
    dv.call("POST", f"botcomponents({component_id})/botcomponent_workflow/$ref",
            {"@odata.id": f"{dv.base}workflows({flow_id})"})
    return True


def deploy_agent(cfg: dict) -> None:
    if not cfg["flow"].get("id"):
        raise SystemExit("Create the flow first: py tools\\deploy_agent.py flow")
    dv = Dataverse(cfg)
    bot = dv.get(f"bots({cfg['agent']['id']})")
    dv.call("PATCH", f"bots({cfg['agent']['id']})",
            {"configuration": json.dumps(agent_configuration(json.loads(bot["configuration"])), ensure_ascii=False),
             **agent_branding(bot)},
            {"If-Match": "*"})
    print(f"name and logo: {replies.AGENT_NAME}, {COLOUR_ICON.name} (agent and Teams colour icon), "
          f"{OUTLINE_ICON.name} (Teams outline icon)")
    print("settings: classic orchestration, no general knowledge, no web, no file analysis")
    gpt = gpt_component(cfg, dv)
    if gpt and gpt["name"] != replies.AGENT_NAME:
        dv.call("PATCH", f"botcomponents({gpt['botcomponentid']})", {"name": replies.AGENT_NAME}, {"If-Match": "*"})
        print("GPT component renamed:", gpt["schemaname"])
    topics = bot_components(cfg, dv)
    fallback, flow_id = engine_topic(cfg)
    for name, data in (("Fallback", fallback), ("ConversationStart", conversation_start_topic())):
        dv.call("PATCH", f"botcomponents({topics[name]['botcomponentid']})", {"data": data}, {"If-Match": "*"})
        print("topic written:", name)
    added = ensure_flow_link(dv, topics["Fallback"]["botcomponentid"], flow_id)
    print("Fallback linked to the flow" + ("" if added else " (already)"), flow_id)
    for name in TOPICS_OFF:
        row = topics.get(name)
        if row and row["statecode"] == 0:
            try:
                dv.call("PATCH", f"botcomponents({row['botcomponentid']})", {"statecode": 1, "statuscode": 2}, {"If-Match": "*"})
                print("topic off:", name)
            except RuntimeError as error:
                print("topic NOT switched off:", name, str(error)[:300])


def _last_publish(dv: Dataverse, bot_id: str) -> tuple[dict, dict]:
    bot = dv.get(f"bots({bot_id})")   # synchronizationstatus is only returned on the full row
    sync = json.loads(bot.get("synchronizationstatus") or "{}")
    return bot, sync.get("lastFinishedPublishOperation") or {}


def publish(cfg: dict, wait_seconds: int = 600) -> dict:
    """Publish and wait for the result. A content-only publish took 18 s (27 Oct 2026); the one that changed the
    agent's name and icons took 5.5 minutes (5 Nov 2026), while Copilot Studio rebuilt the Teams app."""
    dv = Dataverse(cfg)
    _, before = _last_publish(dv, cfg["agent"]["id"])
    dv.call("POST", f"bots({cfg['agent']['id']})/Microsoft.Dynamics.CRM.PvaPublish", {})
    started = time.time()
    while time.time() - started < wait_seconds:
        time.sleep(10)
        bot, last = _last_publish(dv, cfg["agent"]["id"])
        if last and last.get("operationEnd") != before.get("operationEnd"):
            print("published on:", bot.get("publishedon"), "| status:", last.get("status"), "| finished:", last.get("operationEnd"))
            if last.get("status") != "Succeeded":
                print(json.dumps(last, indent=1)[:3000])
            return last
    raise SystemExit("Publish still running after the wait; run `status` later.")


def status(cfg: dict) -> None:
    dv = Dataverse(cfg)
    bot = dv.get(f"bots({cfg['agent']['id']})")
    config = json.loads(bot["configuration"])
    sync = json.loads(bot.get("synchronizationstatus") or "{}")
    print("agent:", bot["name"], "| published:", bot.get("publishedon"),
          "| last publish:", (sync.get("lastFinishedPublishOperation") or {}).get("status"))
    teams = json.loads(bot.get("applicationmanifestinformation") or "{}").get("teams") or {}
    gpt = gpt_component(cfg, dv)
    print("name and logo as in the repo:", bot["name"] == replies.AGENT_NAME,
          "| agent icon:", bot.get("iconbase64") == icon_base64(COLOUR_ICON),
          "| Teams colour icon:", teams.get("colorIcon") == icon_base64(COLOUR_ICON),
          "| Teams outline icon:", teams.get("outlineIcon") == icon_base64(OUTLINE_ICON),
          "| GPT component:", (gpt or {}).get("name"), "| Teams app version:", teams.get("version"))
    print("generative orchestration:", config.get("settings", {}).get("GenerativeActionsEnabled"),
          "| model knowledge:", config.get("aISettings", {}).get("useModelKnowledge"))
    for name, row in sorted(bot_components(cfg, dv).items()):
        print(f"  topic {name:<24} {'on' if row['statecode'] == 0 else 'off'}")
    if cfg["flow"].get("id"):
        flow = dv.get(f"workflows({cfg['flow']['id']})?$select=name,statecode,modernflowtype")
        print("flow:", flow["name"], "| on" if flow["statecode"] == 1 else "| off", "| agent flow:", flow["modernflowtype"] == 1)


# ---- live smoke test -----------------------------------------------------------------------------------------------
ALEX, DREW = "alex.archer@example.com", "user@example.com"
OWNER = "owner@example.com"   # config/tenant.json app.owners: can "view as" an SM
# (text, login, open store, list just shown, its question, SM viewed as)
SMOKE = [("I'm at Bannerc Lusk, what do I need to know?", ALEX, "", "", "", ""),
         ("what's missing?", ALEX, "LR1621", "", "", ""),
         ("I'm in Bannern Rush, what is my distribution", ALEX, "", "", "", ""),
         ("1", ALEX, "", "LR5336|LR7713", "Distribution", ""),
         ("next one", ALEX, "", "LR5336|LR7713", "Distribution", ""),
         ("I'm in Bannern Rush, what is my distribution", DREW, "", "", "", ""),
         ("2", ALEX, "", "LR5690|LR1621|LR1653|LR5486", "Brief", ""),
         ("my calls today", ALEX, "", "", "", ""),
         ("my calls tomorrow", DREW, "", "", "", ""),
         ("my scorecard", DREW, "", "", "", ""),
         ("next store", DREW, "", "", "", ""),
         ("stores with gaps", DREW, "", "", "", ""),
         ("how am I doing", "", "", "", "", ""),
         ("what's the weather like", "", "", "", "", ""),
         ("my scorecard", OWNER, "", "", "", ""),
         ("View as Alex", OWNER, "", "", "", ""),
         ("my calls today", OWNER, "", "", "", "Alex Archer"),
         ("view as me", OWNER, "", "", "", "Alex Archer"),
         ("view as drew", ALEX, "", "", "", "")]


def owner_data() -> replies.AgentData:
    """The Python reference with the owners the workbook carries (Settings: Owners)."""
    import build_app_data
    brief = json.loads((ROOT / "data" / "brief.json").read_text(encoding="utf-8"))
    return replies.agent_data(brief, owners=build_app_data.owner_logins())


def smoke(cfg: dict) -> int:
    import datetime
    data = owner_data()
    excel = cfg["excel"]
    quote = lambda value: urllib.parse.quote(value, safe="")
    url = (f"{cfg['environment']['apihub']}/excelonlinebusiness/{excel['connection']}/officescripting/api/unattended/run/"
           f"{quote(excel['drive'])}/{quote(excel['file'])}?source={excel['source']}&scriptId={quote(excel['script_id'])}")
    today = datetime.date.today().isoformat()
    same = 0
    for text, login, last, listed, section, view_as in SMOKE:
        status_code, out, _ = http("POST", url, token(cfg, "https://apihub.azure.com/.default"),
                                   {"text": text, "login": login, "lastStore": last, "today": today,
                                    "lastCandidates": listed, "lastSection": section, "viewAs": view_as}, timeout=150)
        got = out.get("result") if isinstance(out, dict) else None
        want = replies.answer(data, text, login, last, today, listed, section, view_as)
        ok = got == want
        same += ok
        print(("OK  " if ok else "DIFF"), status_code, (got or {}).get("status"), "|", text,
              f"(as {view_as})" if view_as else "")
    print(f"{same} of {len(SMOKE)} identical to the Python reference")
    return 0 if same == len(SMOKE) else 1


def _blob(url: str):
    """Run inputs and outputs sit behind signed storage links (no bearer token)."""
    with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/json"}), timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def runs(cfg: dict, top: int = 15) -> int:
    """The flow's latest runs: what the agent was asked and whether the reply is exactly the Python reference's. A run
    answered from an earlier weekly build (its build time isn't this build's) is shown as "older build", not compared."""
    data = owner_data()
    bearer = token(cfg, "https://service.flow.microsoft.com//.default")
    base = (f"https://api.flow.microsoft.com/providers/Microsoft.ProcessSimple/environments/{cfg['environment']['id']}"
            f"/flows/{cfg['flow']['id']}")
    status_code, page, _ = http("GET", f"{base}/runs?api-version=2016-11-01&$top={top}", bearer)
    if status_code >= 400:
        raise SystemExit(f"runs: {status_code} {str(page)[:300]}")
    mismatches = 0
    for run in reversed(page.get("value", [])):
        props = run["properties"]
        code, action, _ = http("GET", f"{base}/runs/{run['name']}/actions/Run_script?api-version=2016-11-01", bearer)
        if code < 400 and action.get("properties", {}).get("status") != "Succeeded":   # the retry, if it answered
            again_code, again, _ = http("GET", f"{base}/runs/{run['name']}/actions/Run_script_again?api-version=2016-11-01",
                                        bearer)
            if again_code < 400 and again.get("properties", {}).get("status") == "Succeeded":
                action = again
        if code >= 400 or "inputsLink" not in action.get("properties", {}):
            print(f"{props['startTime'][:19]} {props['status']:<10} (Run script didn't run)")
            continue
        sent = _blob(action["properties"]["inputsLink"]["uri"])
        params = sent.get("parameters") or {}   # stored as "ScriptParameters/<name>"
        args = {name: str(params.get(f"ScriptParameters/{name}") or "")
                for name in ("text", "login", "lastStore", "today", "lastCandidates", "lastSection", "viewAs")}
        result = (_blob(action["properties"]["outputsLink"]["uri"]).get("body", {}).get("result")
                  if "outputsLink" in action["properties"] else None)
        want = replies.answer(data, args["text"], args["login"], args["lastStore"], args["today"],
                              args["lastCandidates"], args["lastSection"], args["viewAs"])
        if result is not None and "viewas" not in result:   # a run from before the script returned viewas
            want = {k: v for k, v in want.items() if k != "viewas"}
        older = result is not None and result.get("build") != data.built_at   # answered from an earlier weekly build
        same = result == want
        mismatches += not same and not older
        label = "same" if same else "older build" if older else "DIFFERENT"
        print(f"{props['startTime'][:19]} {props['status']:<10} {label:<11} "
              f"{(result or {}).get('status', '-'):<10} | {args['text'][:60]}"
              + (f" (open: {args['lastStore']})" if args["lastStore"] else "")
              + (f" (as {args['viewAs']})" if args["viewAs"] else ""))
    return 1 if mismatches else 0


def install_script(cfg: dict) -> Path:
    """Copy the current .osts over the one in OneDrive's Office Scripts folder (OneDrive syncs it; same file, same
    script id, so the flow keeps working)."""
    import build_agent_kit
    source = build_agent_kit.write_osts()
    target = Path(cfg["excel"]["office_scripts_folder"]) / f"{cfg['excel']['script_name']}.osts"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(source.read_bytes())
    print("installed:", target)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=["status", "script", "flow", "data-flow", "agent", "publish", "smoke", "runs"])
    args = parser.parse_args()
    cfg = load_config()
    if args.step == "status":
        status(cfg)
    elif args.step == "script":
        install_script(cfg)
    elif args.step == "flow":
        deploy_flow(cfg)
    elif args.step == "data-flow":
        deploy_data_flow(cfg)
    elif args.step == "agent":
        deploy_agent(cfg)
    elif args.step == "publish":
        last = publish(cfg)
        return 0 if last.get("status") == "Succeeded" else 1
    elif args.step == "smoke":
        return smoke(cfg)
    elif args.step == "runs":
        return runs(cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
