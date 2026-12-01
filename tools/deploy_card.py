"""Deploy the Rep Brief morning card flow ("Rep Brief - morning card") to Power Automate.

    py tools\\deploy_card.py deploy                  # test mode: runs only when started by hand, every card to the owner
    py tools\\deploy_card.py run [--date 2026-10-23] [--sm "Alex Archer"]   # start the test-mode flow now
    py tools\\deploy_card.py runs                    # the latest runs and each step's result
    py tools\\deploy_card.py deploy --live           # go-live: 07:00 Mon-Fri Irish time, each card to its own SM

Go live only with the data lead's approval (teams_card/FLOW_GUIDE.md, section 6).

The flow reads the cards file the weekly builder writes to Rep_Brief\\data\\cards (yyyy-mm-dd.json). It reads it from
the owner's OneDrive, which that folder syncs to, so nothing has to be uploaded. It posts each card with the Teams
Flow bot. The "no cards file" and failure alerts go to the owner, in the same Teams chat with Workflows. It uses only
the Teams and OneDrive for Business connectors, on the owner's connections (config/tenant.json, "connections").
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from pathlib import Path

import flow_api
from deploy_agent import load_config, save_config

ROOT = Path(__file__).resolve().parents[1]
PARSE_SCHEMA = ROOT / "teams_card" / "flow_parse_schema.json"
FLOW_NAME = "Rep Brief - morning card"
CARDS_FOLDER = "/Documents/Client/Rep_Brief/data/cards"   # OneDrive path of Rep_Brief\data\cards
TEAMS = "shared_teams"
ONEDRIVE = "shared_onedriveforbusiness"
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
TODAY = "formatDateTime(convertTimeZone(utcNow(), 'UTC', 'GMT Standard Time'), 'yyyy-MM-dd')"
DATE_INPUT = "trim(coalesce(triggerBody()?['text'], ''))"
SM_INPUT = "trim(coalesce(triggerBody()?['text_1'], ''))"
HAS_LOGIN = "not(empty(trim(coalesce(items('Apply_to_each')?['login'], ''))))"
RUN_LINK = ("concat('https://make.powerautomate.com/environments/', workflow()?['tags']?['environmentName'], "
            "'/flows/', workflow()?['name'], '/runs/', workflow()?['run']?['name'])")
# The file comes back as JSON (Infer Content Type); if OneDrive ever sends it as binary, decode it instead. Both
# branches are always valid, because Power Automate evaluates both sides of if().
CARDS_CONTENT = ("@if(equals(body('Get_cards_file')?['$content'], null), body('Get_cards_file'), "
                 "json(base64ToString(coalesce(body('Get_cards_file')?['$content'], 'e30='))))")
NO_FILE_MESSAGE = ("<p><b>Rep Brief: no cards file for @{outputs('Today')}</b></p>"
                   "<p>There is no @{outputs('Today')}.json in OneDrive " + CARDS_FOLDER + ", so no morning cards "
                   "were sent. If SMs have calls that day, run the weekly builder and then run this flow again.</p>")
FAILED_MESSAGE = ("<p><b>Rep Brief morning card failed: @{outputs('Today')}</b></p>"
                  "<p>Some or all morning cards were not sent. OneDrive status: "
                  "@{outputs('Get_cards_file')?['statusCode']}.</p>"
                  "<p><a href=\"@{" + RUN_LINK + "}\">Open the run</a> to see which post failed and why.</p>")


def settings(cfg: dict) -> dict:
    return cfg.setdefault("card_flow", {"name": FLOW_NAME, "id": "", "mode": "test",
                                        "test_recipient": cfg["owner"], "alert_to": cfg["owner"]})


def _teams(operation: str, recipient: str, message: str, run_after: dict | None = None) -> dict:
    return flow_api.connector_action(TEAMS, operation, {
        "poster": "Flow bot", "location": "Chat with Flow bot",
        "body/recipient": recipient, "body/messageBody": message}, run_after)


def _trigger(live: bool, start: str) -> dict:
    if live:
        return {"Recurrence": {"type": "Recurrence", "recurrence": {
            "frequency": "Week", "interval": 1, "timeZone": "GMT Standard Time", "startTime": start,
            "schedule": {"weekDays": WEEKDAYS, "hours": ["7"], "minutes": [0]}}}}
    return {"manual": {"type": "Request", "kind": "Button", "inputs": {"schema": {
        "type": "object", "required": [], "properties": {
            "text": flow_api.text_input("Date", "yyyy-mm-dd, for example 2026-10-23. Leave blank for today."),
            "text_1": flow_api.text_input("Only this SM", "Full name as on the card, for example Alex Archer. "
                                                          "Leave blank for every SM.")}}}}}


def card_flow_definition(cfg: dict, live: bool = False, start: str | None = None) -> dict:
    """Test mode: started by hand, optional date and SM, every card to the test recipient. Live: 07:00 on weekdays,
    each card to its SM's login. Alerts go to alert_to in both modes."""
    flow = settings(cfg)
    today = TODAY if live else f"if(empty({DATE_INPUT}), {TODAY}, {DATE_INPUT})"
    send = HAS_LOGIN if live else (f"and({HAS_LOGIN}, or(empty({SM_INPUT}), equals(toLower(trim(coalesce("
                                   f"items('Apply_to_each')?['sm'], ''))), toLower({SM_INPUT}))))")
    recipient = "@items('Apply_to_each')?['login']" if live else flow["test_recipient"]
    schema = json.loads(PARSE_SCHEMA.read_text(encoding="utf-8"))
    actions = {
        "Today": {"type": "Compose", "runAfter": {}, "inputs": "@" + today},
        "Get_cards_file": flow_api.connector_action(ONEDRIVE, "GetFileContentByPath", {
            "path": f"@concat('{CARDS_FOLDER}/', outputs('Today'), '.json')", "inferContentType": True},
            {"Today": ["Succeeded"]}),
        "No_file_today": {
            "type": "If", "runAfter": {"Get_cards_file": ["Succeeded", "Failed"]},
            "expression": {"and": [{"equals": ["@equals(outputs('Get_cards_file')?['statusCode'], 404)", True]}]},
            "actions": {
                "Tell_data_team_no_file": _teams("PostMessageToConversation", flow["alert_to"], NO_FILE_MESSAGE),
                "Stop_no_file": {"type": "Terminate", "inputs": {"runStatus": "Cancelled"},
                                 "runAfter": {"Tell_data_team_no_file": ["Succeeded"]}}},
            "else": {"actions": {}}},
        "Post_cards": {
            "type": "Scope", "runAfter": {"No_file_today": ["Succeeded"]},
            "actions": {
                "Parse_cards": {"type": "ParseJson", "runAfter": {},
                                "inputs": {"content": CARDS_CONTENT, "schema": schema}},
                "Apply_to_each": {
                    "type": "Foreach", "foreach": "@body('Parse_cards')?['cards']",
                    "runAfter": {"Parse_cards": ["Succeeded"]},
                    "runtimeConfiguration": {"concurrency": {"repetitions": 1}},
                    "actions": {"Has_login": {
                        "type": "If", "runAfter": {},
                        "expression": {"and": [{"equals": ["@" + send, True]}]},
                        "actions": {"Post_morning_card": _teams(
                            "PostCardToConversation", recipient, "@string(items('Apply_to_each')?['card'])")},
                        "else": {"actions": {}}}}}}},
        "Failure_alert": _teams("PostMessageToConversation", flow["alert_to"], FAILED_MESSAGE,
                                {"Post_cards": ["Failed", "TimedOut"]}),
        "Mark_run_as_failed": {"type": "Terminate", "runAfter": {"Failure_alert": ["Succeeded", "Failed"]},
                               "inputs": {"runStatus": "Failed", "runError": {
                                   "code": "MorningCardFailed", "message": "See the failure alert in Teams."}}},
    }
    mode = ("LIVE: 07:00 Monday to Friday, each card to its SM." if live else
            f"TEST MODE: runs only when started by hand, and posts every card to {flow['test_recipient']}.")
    return flow_api.definition(_trigger(live, start or f"{dt.date.today().isoformat()}T07:00:00"), actions,
                               f"Rep Brief: posts each SM's morning card from the weekly build in Teams. {mode}")


def deploy(cfg: dict, live: bool = False) -> str:
    flow = settings(cfg)
    references = flow_api.embedded_references({TEAMS: cfg["connections"]["teams"]["name"],
                                               ONEDRIVE: cfg["connections"]["onedrive"]["name"]})
    flow_id, properties = flow_api.save_flow(cfg, flow.get("id", ""), flow["name"], card_flow_definition(cfg, live),
                                             references)
    flow.update({"id": flow_id, "mode": "live" if live else "test"})
    save_config(cfg)
    print(f"{flow['name']}: {flow_id} ({flow['mode']} mode, {properties.get('state')})")
    print(flow_api.run_link(cfg, flow_id))
    return flow_id


def _post_counts(cfg: dict, flow_id: str, run_name: str) -> str:
    code, body, _ = flow_api.http("GET", flow_api.flow_url(cfg, flow_id, f"/runs/{run_name}/actions/Post_morning_card"
                                                                         "/repetitions"),
                                  flow_api.token(cfg, flow_api.FLOW_SCOPE))
    if code >= 400 or not isinstance(body, dict):
        return ""
    statuses = [item["properties"].get("status") for item in body.get("value", [])]
    return ", ".join(f"{statuses.count(s)} {s.lower()}" for s in sorted(set(statuses))) or "no posts"


def runs(cfg: dict, top: int = 5) -> None:
    flow_id = settings(cfg)["id"]
    found = flow_api.latest_runs(cfg, flow_id, top)
    for run in found:
        properties = run["properties"]
        print(f"{run['name']}  {properties.get('status'):<10} {properties.get('startTime', '')[:19]}  "
              f"{(properties.get('error') or {}).get('message', '')[:120]}")
    if found:
        latest = found[0]["name"]
        print("latest run:", flow_api.run_link(cfg, flow_id, latest))
        for action in flow_api.run_actions(cfg, flow_id, latest):
            print(f"   {action['name']:<24} {action['properties'].get('status'):<10} {action['properties'].get('code', '')}")
        counts = _post_counts(cfg, flow_id, latest)
        if counts:
            print("   cards posted:", counts)


def run(cfg: dict, date: str = "", sm: str = "") -> int:
    flow = settings(cfg)
    if flow.get("mode") != "test":
        raise SystemExit("The flow is live, so a run posts to every SM. Start it from Power Automate if you mean to.")
    before = {run["name"] for run in flow_api.latest_runs(cfg, flow["id"], 5)}
    code, body = flow_api.run_manual(cfg, flow["id"], {"text": date, "text_1": sm})
    if not 200 <= code < 300:
        print(f"Could not start it from here ({code} {str(body)[:200]}). Use Run on {flow_api.run_link(cfg, flow['id'])}")
        return 1
    print("started; waiting for the run to finish")
    for _ in range(36):
        time.sleep(5)
        latest = flow_api.latest_runs(cfg, flow["id"], 1)
        if latest and latest[0]["name"] not in before and \
                latest[0]["properties"].get("status") not in ("Running", "Waiting"):
            break
    runs(cfg, 1)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("deploy")
    make.add_argument("--live", action="store_true", help="07:00 weekdays, each card to its SM (needs approval)")
    start = sub.add_parser("run")
    start.add_argument("--date", default="")
    start.add_argument("--sm", default="")
    history = sub.add_parser("runs")
    history.add_argument("--top", type=int, default=5)
    args = parser.parse_args()
    cfg = load_config()
    if args.command == "deploy":
        deploy(cfg, args.live)
    elif args.command == "run":
        return run(cfg, args.date, args.sm)
    else:
        runs(cfg, args.top)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
