"""The generated app screen (tools/build_app_screen.py): YAML Studio can paste, Power Fx that is well formed, and every
name a formula uses defined somewhere. The lookup itself is proven in the app by its self-test panel (every golden
phrase and every next-call, stores-with-gaps and day case from Python)."""
import collections
import json
import re
from pathlib import Path

import jsonschema
import pytest
import yaml

import build_app_data
import build_app_screen

KNOWN_CONTROLS = {"GroupContainer@1.5.0", "Label@2.5.1", "Classic/DropDown@2.3.1", "Classic/ComboBox@2.4.0",
                  "Classic/TextInput@2.3.2", "Classic/Button@2.2.0", "Gallery@2.15.0", "HtmlViewer@2.1.0",
                  "Classic/DatePicker@2.6.0", "Rectangle@2.3.0",   # the types Studio wrote for the v2 screen
                  "Timer@2.1.0"}   # Studio's timer, as written in Microsoft's published pa.yaml samples
SCHEMA = Path(__file__).parent / "fixtures" / "pa.schema.v3.0.yaml"
SIZED_CONTROLS = {"Label@2.5.1", "Classic/Button@2.2.0", "Classic/TextInput@2.3.2", "Classic/DropDown@2.3.1",
                  "Classic/ComboBox@2.4.0", "Classic/DatePicker@2.6.0"}
MIN_TEXT_SIZE, MIN_INPUT_HEIGHT = 11, 64


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    folder = tmp_path_factory.mktemp("app")
    build_app_screen.SCREEN_YAML = folder / "screen.pa.yaml"
    build_app_screen.ONSTART = folder / "onstart.fx"
    screen, onstart = build_app_screen.build()
    return yaml.safe_load(screen.read_text(encoding="utf-8")), onstart.read_text(encoding="utf-8")


def controls(nodes):
    for node in nodes:
        name, body = next(iter(node.items()))
        yield name, body
        yield from controls(body.get("Children", []))


def formulas(tree, onstart):
    found = [("App.OnStart", "=" + onstart.strip())]
    for name, body in controls(tree):
        found += [(f"{name}.{prop}", value) for prop, value in body["Properties"].items()]
    return found


def strip_strings(formula: str) -> str:
    """The formula with every string literal emptied ("" is an escaped quote inside one)."""
    out, i, inside = [], 0, False
    while i < len(formula):
        ch = formula[i]
        if ch == '"':
            if inside and formula[i + 1:i + 2] == '"':
                i += 2
                continue
            inside = not inside
            out.append('"')
        elif not inside:
            out.append(ch)
        i += 1
    assert not inside, "unclosed string"
    return "".join(out)


def test_screen_is_three_panels_of_known_controls(built):
    tree, _ = built
    assert [next(iter(node)) for node in tree] == ["conApp", "conLog", "conTest"]
    names = [name for name, _ in controls(tree)]
    assert len(names) == len(set(names))
    assert {body["Control"] for _, body in controls(tree)} <= KNOWN_CONTROLS
    assert all(value.startswith("=") for name, body in controls(tree) for value in body["Properties"].values())


def test_every_formula_is_well_formed(built):
    tree, onstart = built
    for where, formula in formulas(tree, onstart):
        bare = strip_strings(formula[1:])
        for left, right in ("()", "{}", "[]"):
            depth = 0
            for ch in bare:
                depth += (ch == left) - (ch == right)
                assert depth >= 0, f"{where}: {right} before {left}"
            assert depth == 0, f"{where}: unbalanced {left}{right}"
        assert not re.search(r"\{(key|section|note|text|viewer|last|sm|today_num|word|today|last_cands|last_sec)\}",
                             formula), where


def test_every_collection_and_variable_is_defined(built):
    tree, onstart = built
    text = "\n".join(formula for _, formula in formulas(tree, onstart))
    collections = set(re.findall(r"\b(col[A-Z]\w*)", text))
    made = set(re.findall(r"(?:ClearCollect|Collect|Clear|Set)\((col[A-Z]\w*)", text))   # Set: read-only table variables
    assert collections <= made, collections - made
    variables = set(re.findall(r"\b(var[A-Z]\w*)", text))
    assigned = set(re.findall(r"Set\((var[A-Z]\w*)", text))
    assert variables <= assigned, variables - assigned


def test_every_text_key_is_in_the_app_data(built, tmp_path):
    """Each file the app loads has every field its formulas read: core (App.OnStart), a tiles file (load_fx), tests."""
    tree, onstart = built
    build_app_data.build(out=tmp_path / "app.json")
    folder = tmp_path / "app"
    core, tests = (json.loads((folder / f"{name}.json").read_text(encoding="utf-8")) for name in ("core", "tests"))
    tiles = json.loads(next(folder.glob("tiles-*.json")).read_text(encoding="utf-8"))
    opening = next(part for part in (json.loads(p.read_text(encoding="utf-8")) for p in folder.glob("open-*.json")) if "own" in part)
    text = "\n".join(formula for _, formula in formulas(tree, onstart))
    texts, html = {t["k"] for t in core["texts"]}, {t["k"] for t in core["html"]}
    assert set(re.findall(r'colTexts, K = "([^"]+)"\s*,', text)) <= texts
    assert set(re.findall(r'colHtml, K = "([^"]+)"\s*,', text)) <= html
    for prefix in ("title|", "ask|"):
        assert {k for k in texts if k.startswith(prefix)}, prefix
    for variable, part in (("varData", opening), ("varTests", tests)):
        fields = set(re.findall(rf"{variable}\.(\w+)", text))
        assert fields and fields <= set(part), (variable, fields - set(part))
    assert set(re.findall(r"varData\.(\w+)", text)) - {"own"} <= set(core)   # core alone serves anyone without an open file
    assert set(re.findall(r"varData\.own\.(\w+)", text)) == set(opening["own"]) == {"file", "tiles", "log"}
    assert set(re.findall(r"\bs\.Value\.(\w+)", onstart)) <= set(core["stores"][0])
    load = build_app_screen.load_fx("x")
    assert set(re.findall(r"\blj\.(\w+)", load)) <= set(tiles)
    assert set(re.findall(r"\bt\.Value\.(\w+)", load)) <= set(tiles["tiles"][0])
    assert set(re.findall(r"\bg\.Value\.(\w+)", load)) <= set(tiles["log"][0])


def test_the_lookup_and_the_self_test_share_one_formula(built):
    tree, _ = built
    found = dict(controls(tree))
    run = found["btnRun"]["Properties"]["OnSelect"]
    test = found["btnTestRun"]["Properties"]["OnSelect"]
    assert build_app_screen.resolve_fx("varQ", "varViewerSM", "varLastStore", "varLastCands", "varLastSec") in run
    assert build_app_screen.resolve_fx("g.P", "g.VS", "g.LS", "g.LC", "g.LSc") in test
    # The list just shown is kept for the next question only (a pick), and cleared by any other answer.
    assert 'Set(varLastCands, If(varRes.St in ["candidates", "otherchain"], varRes.Cands, ""))' in run
    assert "Set(varLastSec, varRes.Sec)" in run
    assert 'Set(varLastCands, "")' in build_app_screen.view_as_fx()
    assert build_app_screen.next_fx("rt.SM", "rt.Last", "rt.DNum") in test
    assert build_app_screen.gaps_fx("rt.SM", "rt.DNum") in test
    assert "Patch('Rep Brief Asks'" in run and "Select(btnRun)" in found["btnAsk"]["Properties"]["OnSelect"]


def test_every_lookup_result_has_the_same_fields(built):
    """Power Fx needs every branch of the lookup's If to give a record with the same fields (7 Nov 2026: Chain and
    Place were added for the chain rule)."""
    formula = build_app_screen.resolve_fx("varQ", "varViewerSM", "varLastStore", "varLastCands", "varLastSec")
    results = re.findall(r"\{St: .*?, Place: [^}]*\}", formula)
    assert len(results) == 9
    assert all(re.findall(r"(\w+): ", result) == ["St", "Key", "Sec", "DayW", "Cands", "Chain", "Place"]
               for result in results)


def test_the_chain_and_list_replies_fill_in_the_chain_and_place(built):
    reply = build_app_screen.reply_fx()
    assert build_app_screen.chain_named_fx('LookUp(colHtml, K = "otherchain-head", T)') in reply
    assert build_app_screen.chain_named_fx('LookUp(colHtml, K = "nochain", T)') in reply
    assert reply.count(build_app_screen.candidate_list_fx()) == 2   # candidates and otherchain: the same numbered list
    assert '"otherchain", Concat(ForAll(Split(varRes.Cands, "|")' in build_app_screen.reply_chips_fx()


def test_screen_yaml_matches_the_pa_yaml_schema(built):
    tree, _ = built
    schema = yaml.safe_load(SCHEMA.read_text(encoding="utf-8"))
    # Draft7Validator directly: the published schema's CodeComponent-ComponentName regex is malformed (an unbalanced
    # ")"), so jsonschema.validate's schema self-check fails. That rule only applies to PCF controls, which we don't use.
    errors = list(jsonschema.Draft7Validator(schema).iter_errors({"Screens": {"scrRepBrief": {"Children": tree}}}))
    assert not errors, [f"{'/'.join(map(str, e.absolute_path))}: {e.message}" for e in errors[:5]]


def test_every_text_control_has_a_phone_sized_font(built):
    tree, _ = built
    for name, body in controls(tree):
        if body["Control"] not in SIZED_CONTROLS:
            continue
        size = body["Properties"].get("Size")
        assert size, f"{name} has no Size, so it takes Studio's default, out of step with the rest"
        numbers = [int(n) for n in re.findall(r"\d+", size)]
        assert numbers and min(numbers) >= MIN_TEXT_SIZE, f"{name}.Size {size} is too small on a phone"


def test_inputs_and_main_buttons_are_tall_enough_to_tap(built):
    tree, _ = built
    tall = {"txtAsk", "btnAsk", "cmbStore", "drpScope", "drpOutcome", "dteAgreed", "txtNote", "btnLogSave", "btnLogCancel",
            "btnTestRun", "btnTestClose", "drpViewAs"}
    heights = {name: body["Properties"].get("Height", "") for name, body in controls(tree)}
    for name in tall:
        assert re.fullmatch(r"=\d+", heights[name]) and int(heights[name][1:]) >= MIN_INPUT_HEIGHT, (name, heights[name])


def test_the_card_link_opens_its_store_once_the_data_has_loaded(built):
    # The published app runs App.OnStart without blocking the screen, so the screen's OnVisible ran before the week's
    # data was in and a ?store= link opened nothing (found 27 Oct 2026). A hidden timer starts when varLoaded turns true.
    tree, onstart = built
    found = dict(controls(tree))
    timer = found["tmrLink"]["Properties"]
    assert timer["Start"] == "=" + build_app_screen.LINK_START
    assert all(part in timer["Start"] for part in ("varLoaded", "!varLinkOpened", 'Param("store")'))
    assert (timer["AutoStart"], timer["Repeat"], timer["Visible"]) == ("=false", "=false", "=false")
    end = timer["OnTimerEnd"]
    assert end.index("Set(varLinkOpened, true)") < end.index("Select(btnRun)")
    assert 'Set(varSrc, "card")' in end and "LookUp(colStores, Key = pk)" in end
    # OnStart clears the flag first and sets varLoaded last, once everything the reply needs is collected.
    assert "Set(varLinkOpened, false)" in onstart and onstart.strip().endswith("Set(varLoaded, true)")
    assert "OnVisible" not in json.dumps(tree)


def call_args(formula: str, function: str) -> list[str]:
    """The argument text of every call to function in formula (string literals emptied)."""
    bare, found = strip_strings(formula), []
    for match in re.finditer(rf"\b{function}\(", bare):
        depth, start = 0, match.end() - 1
        for i in range(start, len(bare)):
            depth += (bare[i] == "(") - (bare[i] == ")")
            if depth == 0:
                found.append(bare[start + 1:i])
                break
    return found


def test_the_app_opens_on_core_and_loads_tiles_when_needed(built):
    """v3.1 (29 Oct 2026): the app opens with one call, on the user's open file (core and an SM's own tiles), or core
    for anyone without one; another SM's tiles load before the first reply about one of their stores is built; the
    self-test cases load only when the self-test runs."""
    tree, onstart = built
    found = dict(controls(tree))
    assert "RepBriefData" not in "\n".join(f for _, f in formulas(tree, onstart))
    own = build_app_screen.load_fx(build_app_screen.OWN_TILES)
    assert "IsBlank(LookUp(colLoaded, File = lf))" in own and "Collect(colLoaded, {File: lf})" in own
    flow = build_app_screen.FILE_FLOW
    opened = build_app_screen.tiles_collect_fx("varData.own", "Text(varData.own.file)")
    assert (onstart.index(f"{flow}.Run({build_app_screen.OPEN_NAME})") < onstart.index(f'If(varCoreFile.status <> "ok", Set(varCoreFile, {flow}.Run("core")))')
            < onstart.index("Set(varViewerSM, varSignedInSM)") < onstart.index("Clear(colLoaded)") < onstart.index(opened)
            < onstart.index(own) < onstart.index("Clear(colThread)") < onstart.rindex("Set(varLoaded, true)"))
    assert "Collect(colLoaded, {File: Text(varData.own.file)})" in opened   # so load_fx doesn't fetch them again
    run = found["btnRun"]["Properties"]["OnSelect"]
    store_tiles = build_app_screen.load_fx("LookUp(colSMs, SM = LookUp(colStores, Key = varShowKey).SM).File")
    assert run.index("Set(varShowKey") < run.index(store_tiles) < run.index("Set(varReply,") < run.index("Set(varReplyChips")
    assert f'{flow}.Run("tests")' in found["btnTestRun"]["Properties"]["OnSelect"]


def test_view_as_is_for_owners_and_never_changes_who_is_logged(built):
    tree, onstart = built
    found = dict(controls(tree))
    assert found["conViewAs"]["Properties"]["Visible"] == "=varIsOwner && varLoaded"
    drop = found["drpViewAs"]["Properties"]
    assert drop["OnChange"] == "=" + build_app_screen.view_as_fx()
    assert drop["Default"] == f'="{build_app_screen.ME}"' and f'"{build_app_screen.ME}"' in drop["Items"]
    assert "Set(varIsOwner" in onstart and "varData.owners" in onstart
    view_as = build_app_screen.view_as_fx()
    assert view_as.index(build_app_screen.load_fx(build_app_screen.OWN_TILES)) < view_as.index("Clear(colThread)")
    # Asks, outcomes and "looks wrong" reports are the signed-in user's own, whoever they are viewing the app as.
    logged = {where: formula for where, formula in formulas(tree, onstart)
              if "'Rep Brief Asks'" in formula or "'Rep Brief Outcomes'" in formula}
    assert set(logged) == {"btnRun.OnSelect", "btnChip.OnSelect", "btnLogSave.OnSelect"}
    for where, formula in logged.items():
        assert set(re.findall(r"\bSM: (\w+)", formula)) == {"varSignedInSM"}, where


MUTATIONS = ("Patch(", "Collect(", "Remove(", "RemoveIf(", "UpdateIf(", "Set(", "UpdateContext(", "Clear(")


def test_the_app_meets_the_app_checker_rules(built):
    """What App Checker raised on the 27 Oct 2026 package (40 items): labels, galleries and the hidden run button out of
    the tab order, labels with no focus border, an unlabelled gallery, 17 tables collected once and never changed (now
    Set), and a list write inside ForAll (outcomes are now saved with one Collect)."""
    tree, onstart = built
    for name, body in controls(tree):
        props, kind = body["Properties"], body["Control"].split("@")[0].split("/")[-1]
        if kind in ("Label", "Gallery"):
            assert props.get("TabIndex") == "=0", (name, props.get("TabIndex"))
        if kind == "Button":
            assert props.get("TabIndex", "=0") != "=-1", name
        if kind == "Label":
            assert int(props.get("FocusedBorderThickness", "=0")[1:]) > 0, name
        if kind in ("Gallery", "DropDown", "ComboBox", "TextInput", "DatePicker"):
            assert props.get("AccessibleLabel", '=""').strip('="'), name
    assert dict(controls(tree))["btnRun"]["Properties"]["Visible"] == "=false"
    every = [formula for _, formula in formulas(tree, onstart)]
    writes = collections.Counter(name for f in every for name in
                                 re.findall(r"\b(?:ClearCollect|Collect|Clear|Remove|RemoveIf|UpdateIf|Patch)\((col\w+)", f))
    collected = {name for f in every for name in re.findall(r"\b(?:ClearCollect|Collect)\((col\w+)", f)}
    assert all(writes[name] >= 2 for name in collected), {name: writes[name] for name in collected if writes[name] < 2}
    for where, formula in formulas(tree, onstart):
        for inside in call_args(formula, "ForAll"):
            assert not any(step in inside for step in MUTATIONS), where
