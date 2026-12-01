"""The tenant deployment (tools/deploy_agent.py), checked offline: the agent flow, the topics and the Office Script
agree on every input and output name, the agent is set to classic orchestration with nothing generative on, and it
carries the RepAI name and logo."""
import base64
import json
import re
import struct

import pytest
import yaml

import agent_replies as replies
import build_agent_kit
import deploy_agent

CFG = {
    "environment": {"id": "Default-x", "dataverse": "https://example.crm.dynamics.com"},
    "agent": {"id": "b-1", "schema": "new_RepBrief"},
    "excel": {"connection": "c1", "source": "me", "drive": "b!drive", "file": "01FILE", "file_path": "/Documents/x.xlsx",
              "script_id": "ms-officescript%3A%2F%2Fonedrive_business_itemlink%2F01SCRIPT"},
    "flow": {"name": "Rep Brief - Answer", "id": "", "connection_reference": "new_RepBrief.cr.ExcelOnline"},
}
FLOW_ID = "00000000-0000-0000-0000-000000000000"


def test_agent_flow_has_the_shape_copilot_studio_needs():
    record = deploy_agent.workflow_record(CFG)
    assert (record["category"], record["type"], record["modernflowtype"], record["scope"], record["primaryentity"]) == \
        (5, 1, 1, 4, "none")
    data = json.loads(record["clientdata"])
    definition = data["properties"]["definition"]
    trigger = definition["triggers"]["manual"]
    assert (trigger["type"], trigger["kind"]) == ("Request", "Skills") and trigger["metadata"]["operationMetadataId"]
    # Blank is a normal value (no store open yet), and Copilot Studio refuses blanks for required inputs.
    assert not trigger["inputs"]["schema"].get("required")
    assert set(trigger["inputs"]["schema"]["properties"]) == set(deploy_agent.FLOW_INPUTS)
    reference = data["properties"]["connectionReferences"]["shared_excelonlinebusiness"]
    assert reference["connection"]["connectionReferenceLogicalName"] == CFG["flow"]["connection_reference"]


def test_run_script_passes_every_script_parameter_from_the_trigger():
    definition = json.loads(deploy_agent.workflow_record(CFG)["clientdata"])["properties"]["definition"]
    run = definition["actions"]["Run_script"]["inputs"]
    assert run["host"]["operationId"] == "RunScriptProd" and run["host"]["apiId"] == deploy_agent.EXCEL_API
    passed = {key.split("/", 1)[1] for key in run["parameters"] if key.startswith("ScriptParameters/")}
    assert passed == set(build_agent_kit.SCRIPT_PARAMETERS)
    used = set(re.findall(r"triggerBody\(\)\?\['(\w+)'\]", json.dumps(run["parameters"])))
    assert used == set(deploy_agent.FLOW_INPUTS)
    for name, expression in deploy_agent.SCRIPT_ARGUMENTS.items():
        if "triggerBody" in expression:
            assert expression.startswith("@coalesce(") and expression.endswith(", '')"), name   # never null
    assert (run["parameters"]["drive"], run["parameters"]["file"], run["parameters"]["scriptId"]) == \
        (CFG["excel"]["drive"], CFG["excel"]["file"], CFG["excel"]["script_id"])


def test_every_response_returns_the_outputs_the_topic_reads():
    actions = json.loads(deploy_agent.workflow_record(CFG)["clientdata"])["properties"]["definition"]["actions"]
    ok, retried, error = (actions[name] for name in deploy_agent.RESPONSES)
    for action in (ok, retried, error):
        assert (action["type"], action["kind"]) == ("Response", "Skills")
        assert set(action["inputs"]["body"]) == set(action["inputs"]["schema"]["properties"]) == set(deploy_agent.FLOW_OUTPUTS)
    assert ok["runAfter"] == {"Run_script": ["Succeeded"]}
    assert retried["runAfter"] == {"Run_script_again": ["Succeeded"]}
    assert error["runAfter"] == {"Run_script_again": ["Failed", "TimedOut"]}
    assert error["inputs"]["body"] == {"reply": replies.FLOW_ERROR_REPLY, "status": "error", "store": "",
                                       "candidates": "", "section": "",
                                       "viewas": "@{coalesce(triggerBody()?['viewas'], '')}"}
    for action, run in ((ok, "Run_script"), (retried, "Run_script_again")):
        assert set(re.findall(rf"outputs\('{run}'\)\?\['body/result/(\w+)'\]", json.dumps(action["inputs"]["body"]))) == \
            set(deploy_agent.FLOW_OUTPUTS) <= set(build_agent_kit.SCRIPT_RESULT)


def test_a_slow_or_failed_script_run_is_tried_once_more_within_copilot_studios_wait():
    """25 Nov 2026: a run hung for 18 minutes and Copilot Studio, which waits 100 seconds, showed FlowActionTimedOut."""
    actions = json.loads(deploy_agent.workflow_record(CFG)["clientdata"])["properties"]["definition"]["actions"]
    first, again = actions["Run_script"], actions["Run_script_again"]
    assert again["runAfter"] == {"Run_script": ["Failed", "TimedOut"]}
    assert again["inputs"] == first["inputs"]
    seconds = [int(re.fullmatch(r"PT(\d+)S", action["limit"]["timeout"]).group(1)) for action in (first, again)]
    assert sum(seconds) < 100 and min(seconds) >= 30   # a cold workbook can take 20 s


LOG = {"connection_reference": "new_RepBrief.cr.SharePoint", "site": "https://example.sharepoint.com/sites/BI",
       "list_id": "00000000-0000-0000-0000-000000000000"}
CFG_LOG = {**CFG, "flow": {**CFG["flow"], "log": LOG}}


def test_the_agent_flow_logs_each_question_after_the_reply():
    data = json.loads(deploy_agent.workflow_record(CFG_LOG)["clientdata"])
    log = data["properties"]["definition"]["actions"]["Log_the_question"]
    # After whichever response went (the others are skipped), so logging never delays or changes a reply.
    assert log["runAfter"] == {name: ["Succeeded", "Skipped"] for name in deploy_agent.RESPONSES}
    assert (log["inputs"]["host"]["apiId"], log["inputs"]["host"]["operationId"]) == (deploy_agent.SHAREPOINT_API, "PostItem")
    params = log["inputs"]["parameters"]
    assert (params["dataset"], params["table"]) == (LOG["site"], LOG["list_id"])
    import deploy_app
    columns = {internal for _, internal, _ in deploy_app.list_columns("Rep Brief Asks")}
    assert {key.split("/", 1)[1] for key in params if key.startswith("item/")} == columns | {"Title"}
    assert params["item/Source"] == "agent"
    assert set(re.findall(r"body/result/(\w+)", json.dumps(params))) <= set(build_agent_kit.SCRIPT_RESULT)
    reference = data["properties"]["connectionReferences"]["shared_sharepointonline"]
    assert reference["connection"]["connectionReferenceLogicalName"] == LOG["connection_reference"]


def test_without_a_log_list_the_flow_has_no_log_step():
    data = json.loads(deploy_agent.workflow_record(CFG)["clientdata"])
    assert "Log_the_question" not in data["properties"]["definition"]["actions"]
    assert set(data["properties"]["connectionReferences"]) == {"shared_excelonlinebusiness"}

def test_fallback_topic_calls_the_flow_with_matching_names():
    text = deploy_agent.fallback_topic(FLOW_ID)
    assert "#" not in text.split("\n", 1)[0] and not any(line.lstrip().startswith("#") for line in text.splitlines())
    topic = yaml.safe_load(text)
    actions = topic["beginDialog"]["actions"]
    call = next(a for a in actions if a["kind"] == "InvokeFlowAction")
    assert call["flowId"] == FLOW_ID
    assert set(call["input"]["binding"]) == set(deploy_agent.FLOW_INPUTS)
    assert set(call["output"]["binding"]) == set(deploy_agent.FLOW_OUTPUTS)
    assert "priority" not in topic["beginDialog"]


def test_conversation_start_is_the_fixed_welcome_without_formula_braces():
    topic = yaml.safe_load(deploy_agent.conversation_start_topic())
    assert topic["beginDialog"]["kind"] == "OnConversationStart"
    assert topic["beginDialog"]["actions"][0]["activity"]["text"] == [replies.CONVERSATION_START]
    assert not re.search(r"[{}]", replies.CONVERSATION_START + replies.FLOW_ERROR_REPLY)


def test_the_agent_is_called_repAI_wherever_it_names_itself():
    # the Teams bot and its Teams app are RepAI (the app, card and report stay Rep Brief).
    assert replies.AGENT_NAME == "RepAI"
    assert replies.CONVERSATION_START.startswith(f"Hi, I'm {replies.AGENT_NAME}. ")
    assert deploy_agent.load_config()["agent"]["name"] == replies.AGENT_NAME
    for text in (replies.CONVERSATION_START, replies.FLOW_ERROR_REPLY, *replies.fixed_replies().values(),
                 *replies.VIEW_AS_REPLIES.values()):
        assert "rep brief" not in text.lower(), text


def png_size(path) -> tuple[int, int]:
    raw = path.read_bytes()
    assert raw[:8] == b"\x89PNG\r\n\x1a\n" and raw[12:16] == b"IHDR", path
    return struct.unpack(">II", raw[16:24])


def test_the_logo_files_are_the_sizes_teams_uses():
    assert png_size(deploy_agent.COLOUR_ICON) == (192, 192)
    assert png_size(deploy_agent.OUTLINE_ICON) == (32, 32)
    image = pytest.importorskip("PIL.Image")
    outline = image.open(deploy_agent.OUTLINE_ICON).convert("RGBA")
    # Teams draws the outline icon on its app bar: white on transparent, nothing else.
    assert all(pixel[:3] == (255, 255, 255) for pixel in outline.getdata() if pixel[3])


def test_branding_sets_the_name_and_logo_and_keeps_the_other_teams_details():
    details = {"$kind": "ApplicationDetails",
               "teams": {"$kind": "TeamsApplicationDetails", "version": "1.0.3", "botChannelRegistrationAppId": "app-1"},
               "microsoft365": {"$kind": "Microsoft365ApplicationDetails", "titleId": "T_1", "appId": "m-1"},
               "copilotChat": {"$kind": "CopilotChatApplicationDetails", "isEnabled": True}}
    current = {"name": "Rep Brief", "iconbase64": "old", "applicationmanifestinformation": json.dumps(details)}
    patch = deploy_agent.agent_branding(current)
    colour = base64.b64encode(deploy_agent.COLOUR_ICON.read_bytes()).decode("ascii")
    outline = base64.b64encode(deploy_agent.OUTLINE_ICON.read_bytes()).decode("ascii")
    assert set(patch) == {"name", "iconbase64", "applicationmanifestinformation"}
    assert (patch["name"], patch["iconbase64"]) == (replies.AGENT_NAME, colour)
    written = json.loads(patch["applicationmanifestinformation"])
    assert (written["teams"].pop("colorIcon"), written["teams"].pop("outlineIcon")) == (colour, outline)
    assert written == details   # the app version, bot registration and Microsoft 365 title are kept
    assert "colorIcon" not in json.loads(current["applicationmanifestinformation"])["teams"]   # input untouched
    fresh = json.loads(deploy_agent.agent_branding({})["applicationmanifestinformation"])
    assert (fresh["teams"]["colorIcon"], fresh["teams"]["outlineIcon"]) == (colour, outline)


def test_agent_configuration_turns_everything_generative_off():
    current = {"settings": {"GenerativeActionsEnabled": True, "default-2.1.0": {"content": {"capabilities": {"webBrowsing": True}}}},
               "aISettings": {"$kind": "AISettings", "useModelKnowledge": True, "isFileAnalysisEnabled": True,
                              "isSemanticSearchEnabled": True, "optInUseLatestModels": False},
               "recognizer": {"$kind": "GenerativeAIRecognizer"}, "isAgentConnectable": True}
    config = deploy_agent.agent_configuration(current)
    assert config["settings"]["GenerativeActionsEnabled"] is False
    assert config["settings"]["default-2.1.0"]["content"]["capabilities"]["webBrowsing"] is False
    assert {k: config["aISettings"][k] for k in ("useModelKnowledge", "isFileAnalysisEnabled", "isSemanticSearchEnabled")} == \
        {"useModelKnowledge": False, "isFileAnalysisEnabled": False, "isSemanticSearchEnabled": False}
    assert "recognizer" not in config and config["isAgentConnectable"] is True
    assert current["settings"]["GenerativeActionsEnabled"] is True   # the input is left untouched


def test_tenant_config_has_every_identifier():
    cfg = deploy_agent.load_config()
    assert cfg["environment"]["id"] and cfg["environment"]["dataverse"].startswith("https://")
    assert cfg["agent"]["id"] and cfg["agent"]["schema"]
    assert all(cfg["excel"][k] for k in ("connection", "drive", "file", "script_id", "file_path"))
    assert cfg["excel"]["script_id"].startswith("ms-officescript%3A")


class FakeDataverse:
    base = "https://example.crm.dynamics.com/api/data/v9.2/"

    def __init__(self, linked):
        self.linked, self.calls = linked, []

    def get(self, path):
        self.calls.append(("GET", path, None))
        return {"botcomponent_workflow": [{"botcomponentid": c} for c in self.linked]}

    def call(self, method, path, body=None, headers=None):
        self.calls.append((method, path, body))
        return {}, {}


def test_fallback_topic_is_linked_to_the_flow_once():
    fake = FakeDataverse(linked=[])
    assert deploy_agent.ensure_flow_link(fake, "topic-1", FLOW_ID) is True
    method, path, body = fake.calls[-1]
    assert (method, path) == ("POST", "botcomponents(topic-1)/botcomponent_workflow/$ref")
    assert body == {"@odata.id": f"{FakeDataverse.base}workflows({FLOW_ID})"}
    again = FakeDataverse(linked=["topic-1"])
    assert deploy_agent.ensure_flow_link(again, "topic-1", FLOW_ID) is False
    assert [c[0] for c in again.calls] == ["GET"]


def test_http_reads_gzip_answers():
    # SharePoint answers through the connector gzip-compressed, whatever the request asked for.
    import gzip
    assert deploy_agent._decode(gzip.compress('{"Title": "Rep Brief · Asks"}'.encode())) == '{"Title": "Rep Brief · Asks"}'
    assert deploy_agent._decode(b'{"a": 1}') == '{"a": 1}'
