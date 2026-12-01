"""The Power App's back end (tools/deploy_app.py), checked offline: the SharePoint lists have exactly the log
templates' columns and take every column the app writes; the published-app check passes the generated kit and names
what has gone wrong before; RepBriefFile takes the one name the app passes, reads only that file in data/app and always
answers with status and data; and RepBriefAsk, kept for the 23 Oct 2026 app (v2) in version history, still takes what
that app sends, runs the agent's Office Script and returns exactly what it reads."""
import copy
import csv
import io
import json
import re
import zipfile

import yaml

import agent_replies as replies
import deploy_agent
import deploy_app

CFG = {
    "environment": {"id": "Default-x", "dataverse": "https://example.crm.dynamics.com"},
    "excel": {"connection": "c1", "source": "me", "drive": "b!drive", "file": "01FILE", "file_path": "/Documents/x.xlsx",
              "script_id": "ms-officescript%3A%2F%2Fonedrive_business_itemlink%2F01SCRIPT"},
    "flow": {"name": "Rep Brief - Answer", "id": "", "connection_reference": "new_RepBrief.cr.ExcelOnline"},
}
APP_SCREEN = deploy_app.KIT / "RepBrief_App.pa.yaml"                                  # the app (v3)
V2_SCREEN = deploy_app.ROOT / "archive" / "powerapp_v2" / "RepBrief_Screen.pa.yaml"   # the 23 Oct 2026 app


def _template(name):
    with (deploy_app.ROOT / "config" / name).open(encoding="utf-8-sig", newline="") as handle:
        return next(csv.reader(handle))


def test_list_columns_are_the_log_templates_columns():
    for listname, (template, _) in deploy_app.LISTS.items():
        columns = deploy_app.list_columns(listname)
        assert [display for display, _, _ in columns] == _template(template)
        internals = [internal for _, internal, _ in columns]
        assert len(set(internals)) == len(internals) and all(re.fullmatch(r"[A-Za-z]+", i) for i in internals)


def test_list_column_types_fit_what_the_app_writes():
    kinds = {display: kind for listname in deploy_app.LISTS for display, _, kind in deploy_app.list_columns(listname)}
    assert {d for d, k in kinds.items() if k == "DateTime"} == {"Logged At", "Opened At"}     # Now()
    assert {d for d, k in kinds.items() if k == "DateOnly"} == {"Visit Date", "Agreed By"}    # Today(), a date picker
    assert {d for d, k in kinds.items() if k == "Note"} == {"Line Text", "Note", "Query"}     # can pass 255 characters
    assert set(deploy_app.COLUMN_KINDS) <= set(kinds)


def test_field_xml():
    assert deploy_app.field_xml("Agreed By", "AgreedBy", "DateOnly") == \
        '<Field Type="DateTime" DisplayName="Agreed By" Name="AgreedBy" StaticName="AgreedBy" Format="DateOnly" />'
    assert 'RichText="FALSE"' in deploy_app.field_xml("Note", "Note", "Note")
    assert 'MaxLength="255"' in deploy_app.field_xml("Login", "Login", "Text")


def test_grant_sms_is_a_dry_run_and_can_name_one_sm(monkeypatch, capsys):
    import pytest
    calls = []
    monkeypatch.setattr(deploy_app, "sharepoint", lambda cfg, method, uri, *rest: calls.append((method, uri)) or
                        {"Id": 3, "Name": "Contribute"})
    with (deploy_app.ROOT / "data" / "SMDirectory.csv").open(encoding="utf-8", newline="") as handle:
        logins = [row["Login"].strip().lower() for row in csv.DictReader(handle) if row["Login"].strip()]
    deploy_app.grant_sms(CFG)
    assert [line for line in capsys.readouterr().out.splitlines() if line.startswith("would give")] == \
        [f"would give {login} Contribute on {', '.join(deploy_app.LISTS)}" for login in logins]
    deploy_app.grant_sms(CFG, only=logins[0].upper())
    assert [line for line in capsys.readouterr().out.splitlines() if line.startswith("would give")] == \
        [f"would give {logins[0]} Contribute on {', '.join(deploy_app.LISTS)}"]
    assert all(method == "GET" for method, _ in calls)   # a dry run only reads
    calls.clear()
    with pytest.raises(SystemExit):
        deploy_app.grant_sms(CFG, apply=True, only="someone.else@example.com")
    assert calls == []


def test_every_list_column_the_app_writes_exists():
    for screen in (APP_SCREEN, V2_SCREEN):
        text = screen.read_text(encoding="utf-8")
        for listname in deploy_app.LISTS:
            columns = {display for display, _, _ in deploy_app.list_columns(listname)} | {"Title"}
            records = re.findall(r"Patch\('" + listname + r"', Defaults\('" + listname + r"'\), \{(.*?)\}\)", text)
            # v3.1 saves a visit's outcomes with one Collect of a ForAll (App Checker: no Patch inside ForAll).
            records += re.findall(r"Collect\('" + listname + r"', ForAll\(\w+ As \w+, \{(.*?)\}\)\)", text)
            assert records, (screen.name, listname)
            for record in records:
                written = set(re.findall(r"(?:^|, )('[^']+'|\w+): ", record))
                assert {name.strip("'") for name in written} <= columns, (screen.name, listname)
    assert "Collect('Rep Brief Outcomes', ForAll(" in APP_SCREEN.read_text(encoding="utf-8")


def test_ask_flow_takes_the_apps_arguments_in_order():
    trigger = deploy_app.ask_flow_definition(CFG)["triggers"]["manual"]
    assert (trigger["type"], trigger["kind"]) == ("Request", "PowerAppV2")
    schema = trigger["inputs"]["schema"]
    # Power Apps passes required inputs by position: RepBriefAsk.Run(text, login, laststore).
    assert list(schema["properties"]) == schema["required"] == ["text", "login", "laststore"]
    assert 'RepBriefAsk.Run(txtAsk.Text, Lower(User().Email), If(IsBlank(varLastStore), "", varLastStore))' in V2_SCREEN.read_text(encoding="utf-8")


def test_ask_flow_runs_the_agents_script_on_the_agents_workbook():
    ask = deploy_app.ask_flow_definition(CFG)["actions"]["Run_script"]["inputs"]
    agent_definition = json.loads(deploy_agent.workflow_record(CFG)["clientdata"])["properties"]["definition"]
    agent = agent_definition["actions"]["Run_script"]["inputs"]
    assert ask["host"] == agent["host"] and ask["parameters"] == agent["parameters"]


def test_ask_flow_returns_exactly_what_the_app_reads_even_after_an_error():
    actions = deploy_app.ask_flow_definition(CFG)["actions"]
    ok, error = actions["Respond_to_a_PowerApp_or_flow"], actions["Respond_after_an_error"]
    assert ok["kind"] == error["kind"] == "PowerApp" and ok["inputs"]["schema"] == error["inputs"]["schema"]
    assert set(ok["inputs"]["schema"]["properties"]) == set(ok["inputs"]["body"]) == set(error["inputs"]["body"]) \
        == {"status", "store", "section", "candidates", "reply"}
    assert ok["inputs"]["body"]["candidates"] == "@{outputs('Run_script')?['body/result/candidates']}"
    assert error["runAfter"] == {"Run_script": ["Failed", "TimedOut"]}
    assert (error["inputs"]["body"]["status"], error["inputs"]["body"]["reply"]) == ("error", replies.FLOW_ERROR_REPLY)
    text = V2_SCREEN.read_text(encoding="utf-8")
    assert set(re.findall(r"varAnswer\.(\w+)", text)) <= set(ok["inputs"]["body"])


def test_ask_flow_uses_only_the_owners_excel_connection():
    definition = deploy_app.ask_flow_definition(CFG)
    apis = {a["inputs"]["host"]["apiId"] for a in definition["actions"].values() if a["type"] == "OpenApiConnection"}
    assert apis == {"/providers/Microsoft.PowerApps/apis/shared_excelonlinebusiness"}


CHECK_CFG = {**CFG, "app": {"site": "https://example.sharepoint.com/sites/x", "data_flow_id": "flow-data",
                            "file_flow_id": "flow-file"}}


def _sources(cfg, *extra):
    """What the published app is bound to: RepBriefFile, the two lists, and the sample tables Studio adds itself."""
    found = [{"Name": deploy_app.FILE_FLOW_NAME, "Type": "ServiceInfo", "FlowNameId": cfg["app"]["file_flow_id"]}]
    found += [{"Name": name, "Type": "ConnectedDataSourceInfo", "DatasetName": cfg["app"]["site"]} for name in deploy_app.LISTS]
    found += [{"Name": name, "Type": "StaticDataSourceInfo"} for name in sorted(deploy_app.STUDIO_SAMPLES)]
    return found + list(extra)


def _fake_package(children, on_start, sources, on_visible="", search_items=None, sarif=None):
    """An app package shaped like the .msapp Power Apps serves: App and screen source, the data sources, the hidden
    rules Studio keeps per control (Controls/*.json; only the store picker's SearchItems matters to the check), and
    App Checker's results (AppCheckerResult.sarif) when given."""
    picker = deploy_app._controls(children)["cmbStore"]["Properties"]
    if search_items is None:   # what Studio writes once DisplayFields has been edited in Studio
        search_items = f"Search({picker['Items'][1:]},cmbStore.SearchText,{','.join(json.loads(picker['SearchFields'][1:]))})"
    rules = {"TopParent": {"Name": deploy_app.SCREEN, "Children": [
        {"Name": "cmbStore", "Rules": [{"Property": "SearchItems", "InvariantScript": search_items}], "Children": []}]}}
    screen = {"Fill": '=ColorValue("#0B0F14")', **({"OnVisible": "=" + on_visible} if on_visible else {})}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as package:
        package.writestr("Src/App.pa.yaml", yaml.safe_dump({"App": {"Properties": {"OnStart": "=" + on_start}}}, allow_unicode=True))
        package.writestr(f"Src/{deploy_app.SCREEN}.pa.yaml", yaml.safe_dump(
            {"Screens": {deploy_app.SCREEN: {"Properties": screen, "Children": children}}}, allow_unicode=True))
        package.writestr("Controls/4.json", json.dumps(rules))
        package.writestr("References/DataSources.json", json.dumps({"DataSources": sources}))
        if sarif is not None:
            package.writestr("AppCheckerResult.sarif", json.dumps(sarif))
    return zipfile.ZipFile(io.BytesIO(buffer.getvalue()))


def test_published_app_check_passes_the_kit_and_names_what_went_wrong_before():
    cfg = CHECK_CFG
    kit = yaml.safe_load(APP_SCREEN.read_text(encoding="utf-8"))
    on_start = (deploy_app.KIT / "App_OnStart.fx").read_text(encoding="utf-8").strip()
    check = lambda children, start=on_start, sources=None, on_visible="", search_items=None: deploy_app.check_package(
        _fake_package(children, start, sources or _sources(cfg), on_visible, search_items), cfg)
    assert check(kit) == []

    # 27 Oct 2026: after pasting, the store picker still searched Studio's sample table and listed blank rows.
    assert check(kit, search_items="Search(ComboBoxSample, Self.SearchText, Value1)") == [
        "cmbStore lists Search(ComboBoxSample, Self.SearchText, Value1), not its Items: re-enter its DisplayFields in Studio"]

    # Studio leaves out a property at its default value (27 Oct 2026 paste): not a difference.
    trimmed = copy.deepcopy(kit)
    found = deploy_app._controls(trimmed)
    for name, prop in (("tmrLink", "AutoStart"), ("tmrLink", "Repeat"), ("btnChip", "X"), ("htmMsg", "Y")):
        del found[name]["Properties"][prop]
    assert check(trimmed) == []

    # 27 Oct 2026: a test edit in Studio left the store picker showing names without the visit day.
    edited = copy.deepcopy(kit)
    deploy_app._controls(edited)["cmbStore"]["Properties"]["DisplayFields"] = '=["Name"]'
    assert check(edited) == ['cmbStore.DisplayFields is =["Name"] (kit: =["Label"])']

    # The earlier apps' leftovers: the screen's OnVisible, an imported table, the flows RepBriefAsk (v2) and RepBriefData
    # (v3.0, one file).
    leftovers = _sources(cfg, {"Name": "Stores", "Type": "StaticDataSourceInfo"},
                         {"Name": deploy_app.ASK_FLOW_NAME, "Type": "ServiceInfo", "FlowNameId": "flow-ask"},
                         {"Name": deploy_app.DATA_FLOW_NAME, "Type": "ServiceInfo", "FlowNameId": "flow-data"},
                         {"Name": "Sheet1", "Type": "StaticDataSourceInfo"})
    assert check(kit, sources=leftovers, on_visible='With({pk: Param("store")}, true)') == [
        "the screen's OnVisible is set; the kit has none (tmrLink opens the morning card's link)",
        "Stores (v2) is still a data source", "RepBriefAsk (v2) is still a data source",
        "RepBriefData (v3.0) is still a data source", "data source Sheet1 is not in the kit"]

    # An OnStart that isn't this kit's, and the app bound to another copy of the file flow.
    other = _sources({"app": {**cfg["app"], "file_flow_id": "flow-old"}})
    assert check(kit, start=on_start.replace("Set(varLoaded, true)", ""), sources=other) == [
        "App.OnStart differs from powerapp_kit/App_OnStart.fx",
        f"{deploy_app.FILE_FLOW_NAME} is bound to flow flow-old, not flow-file"]


FILE_CFG = {**CHECK_CFG, "excel": {**CFG["excel"], "file_path": "/Documents/Client/Rep_Brief/agent_kit/Rep_Brief_Agent_Data.xlsx"}}


def test_published_app_check_reports_app_checker_findings():
    """The 27 Oct 2026 package carried 40 App Checker findings; v3.1 has none, and any that come back are named."""
    kit = yaml.safe_load(APP_SCREEN.read_text(encoding="utf-8"))
    on_start = (deploy_app.KIT / "App_OnStart.fx").read_text(encoding="utf-8").strip()
    found = lambda rule, where: {"ruleId": rule, "locations": [{"logicalLocations": [{"fullyQualifiedName": where}]}]}
    clean = {"runs": [{"results": []}]}
    dirty = {"runs": [{"results": [found("app-CollectingReadOnlyTable", "App.OnStart"),
                                   found("app-CollectingReadOnlyTable", "App.OnStart"),
                                   found("acc-AccessibleLabelNeeded", "scrRepBrief.conApp.galThread.galChips.AccessibleLabel")]}]}
    check = lambda sarif: deploy_app.check_package(_fake_package(kit, on_start, _sources(CHECK_CFG), sarif=sarif), CHECK_CFG)
    assert check(clean) == []
    assert check(dirty) == [
        "App Checker: 1 x acc-AccessibleLabelNeeded (scrRepBrief.conApp.galThread.galChips.AccessibleLabel)",
        "App Checker: 2 x app-CollectingReadOnlyTable (App.OnStart)"]


def test_file_flow_takes_one_name_as_the_app_passes_it():
    trigger = deploy_app.file_flow_definition(FILE_CFG)["triggers"]["manual"]
    assert (trigger["type"], trigger["kind"]) == ("Request", "PowerAppV2")
    schema = trigger["inputs"]["schema"]
    assert list(schema["properties"]) == schema["required"] == ["name"]
    text = APP_SCREEN.read_text(encoding="utf-8") + (deploy_app.KIT / "App_OnStart.fx").read_text(encoding="utf-8")
    calls = re.findall(rf"{deploy_app.FILE_FLOW_NAME}\.Run\(([^()]*)\)", text)
    assert {'"core"', '"tests"', "lf"} == set(calls)   # one argument each, by position
    import build_app_screen
    assert f"{deploy_app.FILE_FLOW_NAME}.Run({build_app_screen.OPEN_NAME})" in text   # the user's open file, first


def test_file_flow_reads_only_a_plain_name_in_data_app():
    definition = deploy_app.file_flow_definition(FILE_CFG)
    gate = definition["actions"]["Is_it_a_plain_file_name"]
    assert gate["type"] == "If" and list(definition["actions"]) == ["Is_it_a_plain_file_name"]
    rules = gate["expression"]["and"]
    refused = {rule["not"]["contains"][1] for rule in rules if "not" in rule}
    assert refused == set(deploy_app.NOT_IN_A_NAME) >= {".", "/", "\\"}
    assert {"greater", "lessOrEquals"} <= {key for rule in rules for key in rule}
    read = gate["actions"]["Get_the_file"]
    assert read["inputs"]["host"]["operationId"] == "GetFileContentByPath"
    assert read["inputs"]["parameters"]["path"] == "/Documents/Client/Rep_Brief/data/app/@{triggerBody()?['name']}.json"
    assert deploy_app.app_folder_path(FILE_CFG).rsplit("/", 2)[0] == deploy_app.app_data_path(FILE_CFG).rsplit("/", 1)[0]
    assert gate["else"]["actions"]["Respond_bad_name"]["inputs"]["body"] == {"status": "bad-name", "data": ""}
    apis = {a["inputs"]["host"]["apiId"] for a in gate["actions"].values() if a["type"] == "OpenApiConnection"}
    assert apis == {"/providers/Microsoft.PowerApps/apis/shared_onedriveforbusiness"}


def test_file_flow_answers_every_call_with_status_and_data():
    gate = deploy_app.file_flow_definition(FILE_CFG)["actions"]["Is_it_a_plain_file_name"]
    responses = {**{k: v for k, v in gate["actions"].items() if v["type"] == "Response"}, **gate["else"]["actions"]}
    assert len(responses) == 3 and all(r["kind"] == "PowerApp" for r in responses.values())
    assert len({json.dumps(r["inputs"]["schema"], sort_keys=True) for r in responses.values()}) == 1
    assert all(set(r["inputs"]["body"]) == set(deploy_app.FILE_OUTPUTS) for r in responses.values())
    assert {r["inputs"]["body"]["status"] for r in responses.values()} == {"ok", "missing", "bad-name"}
    assert responses["Respond_missing"]["runAfter"] == {"Get_the_file": ["Failed", "TimedOut"]}
    text = APP_SCREEN.read_text(encoding="utf-8") + (deploy_app.KIT / "App_OnStart.fx").read_text(encoding="utf-8")
    assert set(re.findall(r"\b(?:varCoreFile|varTestFile|ld)\.(\w+)", text)) == set(deploy_app.FILE_OUTPUTS)


def test_every_app_file_name_passes_the_flows_name_rule(tmp_path):
    import build_app_data
    build_app_data.build(out=tmp_path / "app.json")
    names = [path.stem for path in (tmp_path / "app").glob("*.json")]
    assert {"core", "tests"} <= set(names) and any(name.startswith("tiles-") for name in names)
    for name in names:
        assert 0 < len(name) <= deploy_app.MAX_NAME and not any(c in name for c in deploy_app.NOT_IN_A_NAME), name