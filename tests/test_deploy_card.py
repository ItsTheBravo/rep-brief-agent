"""The morning card flow (tools/deploy_card.py), checked offline. Until go-live it must run only by hand and post
only to the owner; going live must post each card to its SM at 07:00 Irish time on weekdays. Both modes read the
day's file from the synced cards folder and send their alerts to the owner."""
import json
import re

import deploy_card

OWNER = "owner@example.com"
CFG = {"owner": OWNER, "environment": {"id": "Default-x"}}


def _cfg():
    return json.loads(json.dumps(CFG))


def _actions(definition):
    """Every action at any depth, by name."""
    found = {}

    def walk(actions):
        for name, action in actions.items():
            found[name] = action
            walk(action.get("actions", {}))
            walk(action.get("else", {}).get("actions", {}))
    walk(definition["actions"])
    return found


def _teams_posts(definition):
    return {name: action for name, action in _actions(definition).items()
            if action.get("type") == "OpenApiConnection" and action["inputs"]["host"]["connectionName"] == "shared_teams"}


def test_test_mode_runs_only_by_hand_and_posts_only_to_the_owner():
    definition = deploy_card.card_flow_definition(_cfg(), live=False)
    (name, trigger), = definition["triggers"].items()
    assert (name, trigger["type"], trigger["kind"]) == ("manual", "Request", "Button")
    assert trigger["inputs"]["schema"]["required"] == []          # both inputs optional: blank = today, every SM
    posts = _teams_posts(definition)
    assert set(posts) == {"Tell_data_team_no_file", "Post_morning_card", "Failure_alert"}
    assert all(action["inputs"]["parameters"]["body/recipient"] == OWNER for action in posts.values())
    assert "login" not in json.dumps({name: a["inputs"]["parameters"]["body/recipient"] for name, a in posts.items()})
    assert "TEST MODE" in definition["description"]


def test_test_mode_can_pick_a_date_and_one_sm():
    actions = _actions(deploy_card.card_flow_definition(_cfg(), live=False))
    assert "triggerBody()?['text']" in actions["Today"]["inputs"] and deploy_card.TODAY in actions["Today"]["inputs"]
    condition = actions["Has_login"]["expression"]["and"][0]["equals"][0]
    assert deploy_card.HAS_LOGIN in condition and "triggerBody()?['text_1']" in condition
    assert "items('Apply_to_each')?['sm']" in condition


def test_live_mode_posts_each_card_to_its_sm_at_seven_on_weekdays():
    definition = deploy_card.card_flow_definition(_cfg(), live=True, start="2026-10-26T07:00:00")
    (name, trigger), = definition["triggers"].items()
    recurrence = trigger["recurrence"]
    assert (name, trigger["type"], recurrence["frequency"], recurrence["interval"]) == ("Recurrence", "Recurrence", "Week", 1)
    assert recurrence["timeZone"] == "GMT Standard Time"           # Irish time, summer time included
    assert recurrence["startTime"] == "2026-10-26T07:00:00" and not recurrence["startTime"].endswith("Z")
    assert recurrence["schedule"] == {"weekDays": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
                                      "hours": ["7"], "minutes": [0]}
    posts = _teams_posts(definition)
    assert posts["Post_morning_card"]["inputs"]["parameters"]["body/recipient"] == "@items('Apply_to_each')?['login']"
    assert posts["Failure_alert"]["inputs"]["parameters"]["body/recipient"] == OWNER
    assert posts["Tell_data_team_no_file"]["inputs"]["parameters"]["body/recipient"] == OWNER
    actions = _actions(definition)
    assert actions["Today"]["inputs"] == "@" + deploy_card.TODAY and "triggerBody" not in json.dumps(definition)
    assert actions["Has_login"]["expression"]["and"][0]["equals"][0] == "@" + deploy_card.HAS_LOGIN


def test_live_start_time_defaults_to_today_at_seven_local():
    trigger = deploy_card.card_flow_definition(_cfg(), live=True)["triggers"]["Recurrence"]
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T07:00:00", trigger["recurrence"]["startTime"])


def test_reads_the_days_file_from_the_synced_cards_folder():
    assert deploy_card.ROOT.name == "Rep_Brief" and deploy_card.ROOT.parent.name == "Client"
    assert deploy_card.CARDS_FOLDER == "/Documents/Client/Rep_Brief/data/cards"
    assert (deploy_card.ROOT / "data" / "cards").is_dir()
    get = _actions(deploy_card.card_flow_definition(_cfg()))["Get_cards_file"]
    assert get["inputs"]["host"]["operationId"] == "GetFileContentByPath"
    assert get["inputs"]["parameters"] == {
        "path": "@concat('/Documents/Client/Rep_Brief/data/cards/', outputs('Today'), '.json')", "inferContentType": True}


def test_parse_schema_is_the_guides_schema_and_content_handles_binary():
    parse = _actions(deploy_card.card_flow_definition(_cfg()))["Parse_cards"]["inputs"]
    assert parse["schema"] == json.loads(deploy_card.PARSE_SCHEMA.read_text(encoding="utf-8"))
    assert "base64ToString" in parse["content"] and "'e30='" in parse["content"]   # e30= is "{}"


def test_no_file_cancels_and_any_failure_alerts_and_fails_the_run():
    actions = _actions(deploy_card.card_flow_definition(_cfg()))
    no_file = actions["No_file_today"]
    assert no_file["runAfter"] == {"Get_cards_file": ["Succeeded", "Failed"]}
    assert "statusCode'], 404)" in no_file["expression"]["and"][0]["equals"][0]
    assert actions["Stop_no_file"]["inputs"] == {"runStatus": "Cancelled"}
    assert actions["Post_cards"]["runAfter"] == {"No_file_today": ["Succeeded"]}
    assert actions["Failure_alert"]["runAfter"] == {"Post_cards": ["Failed", "TimedOut"]}
    assert actions["Mark_run_as_failed"]["inputs"]["runStatus"] == "Failed"
    assert "workflow()?['run']?['name']" in actions["Failure_alert"]["inputs"]["parameters"]["body/messageBody"]


def test_posts_one_card_at_a_time_as_the_flow_bot_with_the_connector_field_names():
    actions = _actions(deploy_card.card_flow_definition(_cfg()))
    assert actions["Apply_to_each"]["runtimeConfiguration"] == {"concurrency": {"repetitions": 1}}
    assert actions["Apply_to_each"]["foreach"] == "@body('Parse_cards')?['cards']"
    for name, action in _teams_posts(deploy_card.card_flow_definition(_cfg())).items():
        parameters = action["inputs"]["parameters"]
        # Field names from the Teams connector's schema for Flow bot / Chat with Flow bot.
        assert set(parameters) == {"poster", "location", "body/recipient", "body/messageBody"}, name
        assert (parameters["poster"], parameters["location"]) == ("Flow bot", "Chat with Flow bot")
    card = actions["Post_morning_card"]["inputs"]
    assert card["host"]["operationId"] == "PostCardToConversation"
    assert card["parameters"]["body/messageBody"] == "@string(items('Apply_to_each')?['card'])"


def test_uses_only_teams_and_onedrive():
    apis = {action["inputs"]["host"]["apiId"] for action in _actions(deploy_card.card_flow_definition(_cfg())).values()
            if action.get("type") == "OpenApiConnection"}
    assert apis == {"/providers/Microsoft.PowerApps/apis/shared_teams",
                    "/providers/Microsoft.PowerApps/apis/shared_onedriveforbusiness"}
