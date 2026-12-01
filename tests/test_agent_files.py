"""The agent's file-based engine (built 25 Nov 2026, not live yet): the files in data/agent, the flow Rep Brief - Data
and the Power Fx Fallback topic that reads them (tools/build_agent_files.py, tools/build_agent_topic.py)."""
import json
import re

import pytest
import yaml

import agent_replies as replies
import build_agent_files as files
import build_agent_topic as topic
import deploy_agent
import store_lookup as lookup

pytestmark = pytest.mark.skipif(not files.BRIEF.exists(), reason="extract not built")
FLOW_ID = "00000000-0000-0000-0000-000000000000"


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("agent")
    files.build(out=out)
    return out


@pytest.fixture(scope="module")
def data():
    return replies.agent_data(json.loads(files.BRIEF.read_text(encoding="utf-8")))


def test_each_store_file_holds_exactly_the_agents_replies(built, data):
    assert {path.stem for path in built.glob("*.json")} == {"lookup", "tests", *data.stores}
    for key in data.stores:
        found = json.loads((built / f"{key}.json").read_text(encoding="utf-8"))
        assert {row["s"]: row["r"] for row in found["r"]} == \
            {section: data.replies[replies.SECTION_KEY.format(key=key, section=section)] for section in lookup.REPLY_TITLES}


def test_the_self_test_covers_every_kind_of_reply(built):
    cases = json.loads((built / "tests.json").read_text(encoding="utf-8"))["replies"]
    assert {case["st"] for case in cases} == {"store", "candidates", "otherchain", "nochain", "route", "scorecard", "next",
                                              "gaps", "help", "none"}
    assert any(replies.WARN in case["r"] for case in cases) and any(replies.WARN not in case["r"] for case in cases)


def _actions(actions):
    for action in actions:
        yield action
        for branch in action.get("conditions", []):
            yield from _actions(branch["actions"])


def test_the_topic_calls_the_data_flow_with_its_names_and_only_the_agents_tables():
    text = topic.topic_yaml(FLOW_ID, ["owner@example.com"])
    actions = list(_actions(yaml.safe_load(text)["beginDialog"]["actions"]))
    calls = [action for action in actions if action["kind"] == "InvokeFlowAction"]
    assert len(calls) == 4 and all(call["flowId"] == FLOW_ID for call in calls)   # load, store, log, self-test
    for call in calls:
        assert set(call["input"]["binding"]) == set(deploy_agent.DATA_FLOW_INPUTS)
        assert set(call["output"]["binding"]) == set(deploy_agent.DATA_FLOW_OUTPUTS)
    formulas = [action["value"] for action in actions if "value" in action]
    assert all(formula.startswith("=") for formula in formulas)
    assert not re.findall(r"\b(col[A-Z]\w*|var[A-Z]\w*)\b", text)   # every app collection renamed to a Global table
    used = set(re.findall(r"Global\.RB\w+", text))
    assigned = {action["variable"] for action in actions if action["kind"] == "SetVariable"}
    assert used <= assigned
    assert not any(action["id"].startswith("sendActivity_debug") for action in actions)


def test_the_data_flow_reads_only_plain_file_names_and_logs_after_responding():
    cfg = {"excel": {"file_path": "/Documents/Client/Rep_Brief/agent_kit/x.xlsx"},
           "flow": {"log": {"site": "https://example.sharepoint.com/sites/BI", "list_id": "list-1",
                            "connection_reference": "cr.SharePoint"}},
           "data_flow": {"connection_reference": "cr.OneDrive"}}
    actions = deploy_agent.data_flow_definition(cfg)["actions"]
    guard = actions["Is_it_a_plain_file_name"]
    assert {list(rule["not"]["contains"])[1] for rule in guard["expression"]["and"] if "not" in rule} == \
        set(deploy_agent.NOT_IN_A_NAME)
    assert guard["actions"]["Get_the_file"]["inputs"]["parameters"]["path"].startswith("/Documents/Client/Rep_Brief/data/agent/")
    responses = [guard["actions"]["Respond_with_the_file"], guard["actions"]["Respond_missing"],
                 guard["else"]["actions"]["Respond_without_a_file"]]
    for response in responses:
        assert set(response["inputs"]["body"]) == set(deploy_agent.DATA_FLOW_OUTPUTS)
    log = actions["Was_it_an_answer"]
    assert log["runAfter"] == {"Is_it_a_plain_file_name": ["Succeeded", "Failed", "Skipped", "TimedOut"]}
    assert log["actions"]["Log_the_question"]["inputs"]["parameters"]["item/Source"] == "agent"
