"""Generate the RepAI agent's Fallback topic: the lookup and every reply, in Power Fx, run by Copilot Studio itself.

    py tools\\build_agent_topic.py      (writes agent_kit/topic_fallback_fx.yaml; deploy_agent.py agent deploys it)

Until 25 Nov 2026 every message went to the flow Rep Brief - Answer, which ran an Office Script in Excel Online: 5 to 15
seconds a message, and on 25 Nov a run hung for 18 minutes, so Copilot Studio gave up after 100 seconds
(FlowActionTimedOut). Now the topic answers on its own, the way the app does on the phone:

  1. Once per conversation, the flow Rep Brief - Data returns data/agent/lookup.json (tools/build_agent_files.py), and
     the topic turns it into tables (Global.RB...).
  2. Every message: the lookup is tools/build_app_screen.resolve_fx, the formula the app runs and its self-test proves
     against store_lookup.py, with the app's collections renamed to these tables.
  3. A store's replies come from data/agent/<LR code>.json, through the same flow, the first time that store is opened
     in a conversation (a follow-up about the same store needs no call). Every other reply is written here from the
     tables, exactly as agent_replies.answer writes it.
  4. The reply goes out; the question is logged by the flow (after it has responded, so logging never delays a reply).

"#selftest", from an owner, runs the golden phrases and the reply cases in data/agent/tests.json through these same
formulas and says how many match the Python reference.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import agent_replies as replies
import build_app_screen as app

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "agent_kit" / "topic_fallback_fx.yaml"
TENANT = ROOT / "config" / "tenant.json"
PLACEHOLDER_FLOW_ID = "00000000-0000-0000-0000-000000000000"
SELF_TEST = "#selftest"
NL, NL2 = "Char(10)", "Char(10) & Char(10)"
WEEKDAYS = '["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]'
MONTHS = '["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]'
# The app's collections -> the agent's tables (filled once per conversation from lookup.json).
RENAME = {"colWordMap": "Global.RBWordMap", "colIntents": "Global.RBIntents", "colNoStore": "Global.RBNoStore",
          "colAliases": "Global.RBAliases", "colPick": "Global.RBPick", "colPickFill": "Global.RBPickFill",
          "colChains": "Global.RBChains", "colStores": "Global.RBStores", "colAllowed": "Global.RBAllowed",
          "colSections": "Global.RBSections", "colDayWords": "Global.RBDayWords", "colFallback": "Global.RBFallback",
          "colRoute": "Global.RBRoute", "varMaxCandidates": "Global.RBMaxCands"}
_RENAME_RE = re.compile(r"\b(" + "|".join(sorted(RENAME, key=len, reverse=True)) + r")\b")
J = "ParseJSON(Topic.Raw)"
LOAD = {   # Global table -> how lookup.json fills it (the app's App.OnStart, for the same short keys)
    "Global.RBStores": f"ForAll(Table({J}.stores) As s, {{Key: Text(s.Value.k), Name: Text(s.Value.n), SM: Text(s.Value.sm), "
                       "RouteSort: Value(s.Value.rs), Chains: Text(s.Value.ch), NextVisit: Text(s.Value.nv), "
                       "Gaps: Value(s.Value.g), GapNote: Text(s.Value.gn)})",
    "Global.RBAliases": f"ForAll(Table({J}.aliases) As a, {{Alias: Text(a.Value.a), Key: Text(a.Value.k), "
                        "Kind: Value(a.Value.n), Rank: Value(a.Value.rk)})",
    "Global.RBIntents": f"ForAll(Table({J}.intents) As i, {{Phrase: Text(i.Value.m), Section: Text(i.Value.s), "
                        "Rank: Value(i.Value.rk)})",
    "Global.RBWordMap": f"ForAll(Table({J}.wordMap) As w, {{Heard: Text(w.Value.h), Meant: Text(w.Value.m)}})",
    "Global.RBAllowed": f"ForAll(Table({J}.allowed) As w, {{Word: Text(w.Value)}})",
    "Global.RBNoStore": f"ForAll(Table({J}.rules.noStore) As r, {{Section: Text(r.Value.s), Status: Text(r.Value.st), "
                        "StoreSection: Text(r.Value.ss)})",
    "Global.RBFallback": f"ForAll(Table({J}.rules.fallback) As r, {{Section: Text(r.Value.s), Status: Text(r.Value.st)}})",
    "Global.RBDayWords": f"ForAll(Table({J}.rules.dayWords) As r, {{Word: Text(r.Value.w), Ord: Value(r.Value.o)}})",
    "Global.RBChains": f"ForAll(Table({J}.rules.chains) As r, {{Word: Text(r.Value.w), Display: Text(r.Value.d), "
                       "Ord: Value(r.Value.o)})",
    "Global.RBPick": f"ForAll(Table({J}.rules.pick) As r, {{Word: Text(r.Value.w), N: Value(r.Value.n)}})",
    "Global.RBPickFill": f"ForAll(Table({J}.rules.pickFiller) As r, {{Word: Text(r.Value)}})",
    "Global.RBSections": f"ForAll(Table({J}.sections) As r, {{Section: Text(r.Value.s)}})",
    "Global.RBRoute": f"ForAll(Table({J}.route) As r, {{SM: Text(r.Value.sm), DNum: Value(Substitute(Text(r.Value.d), \"-\", \"\")), "
                      "Order: Value(r.Value.o), Key: Text(r.Value.k), Gaps: Value(r.Value.g), "
                      "Seq: Value(Substitute(Text(r.Value.d), \"-\", \"\")) * 1000 + Value(r.Value.o)})",
    "Global.RBRoutes": f"ForAll(Table({J}.routes) As r, {{SM: Text(r.Value.sm), DNum: Value(Substitute(Text(r.Value.d), \"-\", \"\")), "
                       "R: Text(r.Value.r)})",
    "Global.RBScorecards": f"ForAll(Table({J}.scorecards) As r, {{SM: Text(r.Value.sm), R: Text(r.Value.r)}})",
    "Global.RBTexts": f"ForAll(Table({J}.texts) As r, {{K: Text(r.Value.k), T: Text(r.Value.t)}})",
    "Global.RBLogins": f"ForAll(Table({J}.logins) As r, {{L: Text(r.Value.l), SM: Text(r.Value.sm)}})",
    "Global.RBMaxCands": f"Value({J}.rules.maxCandidates)",
    "Global.RBMaxGap": f"Value({J}.rules.maxGapCalls)",
    "Global.RBStaleDays": f"Value({J}.rules.staleDays)",
    "Global.RBWindowEnd": f"Text({J}.build.windowEnd)",
}


# ---- the shared formulas -------------------------------------------------------------------------------------------
def rename(fx: str) -> str:
    return _RENAME_RE.sub(lambda match: RENAME[match.group(1)], fx)


def resolve(text: str, viewer: str, last: str, cands: str, sec: str) -> str:
    return rename(app.resolve_fx(text, viewer, last, cands, sec))


def next_call(sm: str, last: str, today_num: str) -> str:
    return rename(app.next_fx(sm, last, today_num))


def text(key: str) -> str:
    """A fixed reply or reply part (agent_replies.fixed_replies, and ask|<section>), by a Power Fx text key."""
    return f"LookUp(Global.RBTexts, K = {key}, T)"


def fixed(key: str) -> str:
    return text(json.dumps(key))


def iso_date(iso: str) -> str:
    return f"Date(Value(Left({iso}, 4)), Value(Mid({iso}, 6, 2)), Value(Mid({iso}, 9, 2)))"


def day_num(day: str) -> str:
    return f"(Year({day}) * 10000 + Month({day}) * 100 + Day({day}))"


def day_label(day: str) -> str:
    """agent_replies.day_label ("Wed 25 Nov"), with English names whatever the server's language."""
    return (f'(Index({WEEKDAYS}, Weekday({day}, StartOfWeek.Monday)).Value & " " & Text(Day({day})) & " " & '
            f'Index({MONTHS}, Month({day})).Value)')


def with_note(reply: str, note: str) -> str:
    """agent_replies.with_note: the note as the reply's second paragraph. reply and note are names, not formulas."""
    return (f"If(IsBlank({note}), {reply}, With({{wP: Find({NL2}, {reply})}}, "
            f"With({{wH: If(IsBlank(wP), {reply}, Left({reply}, wP - 1)), wR: If(IsBlank(wP), \"\", Mid({reply}, wP + 2))}}, "
            f"Concat(Filter(Table({{p: wH}}, {{p: {note}}}, {{p: wR}}), !IsBlank(p)), p, {NL2}))))")


def stale(today: str, today_num: str) -> str:
    """agent_replies.stale_warning."""
    end, built = "Global.RBWindowEnd", "Left(Global.RBBuiltAt, 10)"
    return (f'If({today_num} > Value(Substitute({end}, "-", "")), '
            f'Substitute({fixed("stale-ended")}, "{{day}}", {day_label(iso_date(end))}), '
            f'With({{sAge: DateDiff({iso_date(built)}, {today}, TimeUnit.Days)}}, If(sAge > Global.RBStaleDays, '
            f'Substitute(Substitute({fixed("stale-old")}, "{{day}}", {day_label(iso_date(built))}), "{{days}}", Text(sAge)), "")))')


def answer_store(res: str, nx: str, sm: str) -> str:
    """The store the answer is about (agent_replies.answer's "store"): the store, or the next call's."""
    return f'If({res}.St = "store", {res}.Key, {res}.St = "next" && !IsBlank({sm}) && !IsBlank({nx}), {nx}.Key, "")'


def answer_section(res: str, nx: str, sm: str) -> str:
    return f'If({res}.St = "next" && !IsBlank({sm}) && !IsBlank({nx}), "Brief", {res}.Sec)'


def reply(res: str, nx: str, sm: str, today: str, today_num: str, store) -> str:
    """agent_replies.answer's reply for the resolved message res (resolve), the next call nx (next_call, or blank), the
    asker's SM sm, today (a date) and today_num (yyyymmdd). store(key, section) is a store's own reply."""
    listed = f'Filter(Split({res}.Cands, "|"), !IsBlank(Value))'
    numbered = (f'Concat(ForAll(Sequence(CountRows(aL)) As aI, With({{aO: LookUp(Global.RBStores, Key = Index(aL, aI.Value).Value)}}, '
                f'Text(aI.Value) & ". " & aO.Name & " (" & aO.Key & ") · " & aO.SM & " · next visit " & '
                f'{day_label(iso_date("aO.NextVisit"))})), Value, {NL})')
    tip = f'Substitute({fixed("candidates-tip")}, "{{example}}", First(aL).Value & " " & {text(f"{chr(34)}ask|{chr(34)} & {res}.Sec")})'
    chain = lambda template: (f'Substitute(Substitute({template}, "{{chain}}", LookUp(Global.RBChains, Word = {res}.Chain, Display)), '
                              f'"{{place}}", Upper(Left({res}.Place, 1)) & Lower(Mid({res}.Place, 2)))')
    route = (f'If(IsBlank({sm}), {fixed("route-not-sm")}, IsBlank({res}.DayW) || {res}.DayW = "today", '
             f'With({{aD: Min(Filter(Global.RBRoutes, SM = {sm} && DNum >= {today_num}), DNum)}}, '
             f'If(IsBlank(aD), {fixed("route-none")}, LookUp(Global.RBRoutes, SM = {sm} && DNum = aD, R))), '
             f'With({{aW: {rename(app.day_date_fx(res + ".DayW", today))}}}, '
             f'Coalesce(LookUp(Global.RBRoutes, SM = {sm} && DNum = {day_num("aW")}, R), '
             f'Substitute({fixed("route-day-none")}, "{{day}}", {day_label("aW")}))))')
    scorecard = (f'If(IsBlank({sm}), {fixed("scorecard-not-sm")}, '
                 f'Coalesce(LookUp(Global.RBScorecards, SM = {sm}, R), {fixed("scorecard-not-sm")}))')
    next_reply = f'If(IsBlank({sm}), {fixed("next-not-sm")}, IsBlank({nx}), {fixed("next-none")}, {store(f"{nx}.Key", chr(34) + "Brief" + chr(34))})'
    gap_lines = (f'Concat(ForAll(Sequence(Min(CountRows(aG), Global.RBMaxGap)) As aJ, With({{aC: Index(aG, aJ.Value)}}, '
                 f'With({{aS: LookUp(Global.RBStores, Key = aC.Key)}}, Text(aJ.Value) & ". **" & aS.Name & " (" & aC.Key & ")** · " & '
                 f'{day_label(app.num_date("aC.DNum"))} & " · " & aS.GapNote))), Value, {NL})')
    gaps = (f'If(IsBlank({sm}), {fixed("gaps-not-sm")}, With({{aG: {rename(app.gaps_fx(sm, today_num))}}}, '
            f'If(CountRows(aG) = 0, Substitute({fixed("gaps-none")}, "{{day}}", {day_label(today)}), '
            f'Substitute(Substitute({fixed("gaps-head")}, "{{count}}", Text(CountRows(aG)) & If(CountRows(aG) = 1, " store", " stores")), '
            f'"{{day}}", {day_label(today)}) & {NL2} & {gap_lines} & '
            f'If(CountRows(aG) > Global.RBMaxGap, {NL} & Substitute({fixed("gaps-more")}, "{{count}}", Text(CountRows(aG) - Global.RBMaxGap)), "") & '
            f'{NL2} & {fixed("route-tip")})))')
    body = (f'Switch({res}.St, '
            f'"store", {store(res + ".Key", res + ".Sec")}, '
            f'"candidates", With({{aL: {listed}}}, {fixed("candidates-head")} & {NL2} & {numbered} & {NL2} & {tip}), '
            f'"otherchain", With({{aL: {listed}}}, {chain(fixed("otherchain-head"))} & {NL2} & {numbered} & {NL2} & {tip}), '
            f'"nochain", {chain(fixed("nochain"))}, '
            f'"route", {route}, "scorecard", {scorecard}, "next", {next_reply}, "gaps", {gaps}, '
            f'{text(res + ".St")})')
    note = (f'If({res}.St = "next" && !IsBlank({sm}) && !IsBlank({nx}), Substitute(Substitute(Substitute({fixed("next-note")}, '
            f'"{{day}}", {day_label(app.num_date(nx + ".DNum"))}), "{{number}}", Text({nx}.Num)), "{{count}}", Text({nx}.Count)), "")')
    return (f"With({{aB: {body}, aN: {note}, aW0: {stale(today, today_num)}}}, "
            f"With({{a1: {with_note('aB', 'aN')}}}, {with_note('a1', 'aW0')}))")


def cached_store(key: str, section: str) -> str:
    """A store's reply from its file, loaded for this message (Global.RBCached holds the open store's replies)."""
    return f"LookUp(Global.RBCached, S = {section}, R)"


def stand_in_store(key: str, section: str) -> str:
    """The self-test's stand-in for a store's reply (build_agent_files.STORE_STAND_IN)."""
    return f'"«" & {key} & "|" & {section} & "»" & {NL2} & "body"'


# ---- the topic -----------------------------------------------------------------------------------------------------
def block(fx: str, indent: int) -> list[str]:
    pad = " " * indent
    return [pad + line if line.strip() else "" for line in ("=" + fx).splitlines()]


def set_var(node_id: str, variable: str, fx: str) -> list[str]:
    return [f"- kind: SetVariable", f"  id: {node_id}", f"  variable: {variable}", "  value: |-", *block(fx, 4)]


def invoke(node_id: str, flow_id: str, inputs: dict[str, str], outputs: dict[str, str]) -> list[str]:
    return [f"- kind: InvokeFlowAction", f"  id: {node_id}", "  input:", "    binding:",
            *(f"      {name}: ={fx}" for name, fx in inputs.items()), "  output:", "    binding:",
            *(f"      {name}: {variable}" for name, variable in outputs.items()), f"  flowId: {flow_id}"]


def condition(node_id: str, fx: str, actions: list[str]) -> list[str]:
    return [f"- kind: ConditionGroup", f"  id: conditionGroup_{node_id}", "  conditions:",
            f"    - id: conditionItem_{node_id}", f"      condition: ={fx}", "      actions:",
            *("        " + line if line else "" for line in actions)]


def send(node_id: str, activity: str) -> list[str]:
    return [f"- kind: SendActivity", f"  id: {node_id}", f"  activity: {json.dumps(activity, ensure_ascii=False)}"]


def flow_inputs(file: str, status: str = '""', store: str = '""') -> dict[str, str]:
    return {"file": file, "text": "Topic.Ask", "login": 'Coalesce(System.User.PrincipalName, "")', "status": status,
            "store": store, "sm": "Topic.SM", "build": 'Coalesce(Global.RBBuiltAt, "")'}


FLOW_OUT = {"data": "Topic.Raw", "status": "Topic.FileStatus", "today": "Topic.FlowToday"}
LAST_STORE = 'Coalesce(Global.LastStore, "")'


def owners() -> list[str]:
    cfg = json.loads(TENANT.read_text(encoding="utf-8"))
    return [login.lower() for login in cfg.get("app", {}).get("owners", [])]


def self_test(flow_id: str) -> list[str]:
    golden = ("Filter(ForAll(Topic.TGolden As g, With({r: " + resolve("g.P", "g.VS", "g.LS", "g.LC", "g.LSc") + "}, "
              "{Case: g.P, Ok: r.St = g.St && r.Sec = g.Se && (g.St <> \"store\" || r.Key = g.SK) && "
              "(!(g.St in [\"candidates\", \"otherchain\"]) || (CountRows(Filter(Split(r.Cands, \"|\"), !(Value in Split(g.SC, \"|\").Value))) = 0 && "
              "CountRows(Split(r.Cands, \"|\")) = Min(CountRows(Split(g.SC, \"|\")), Global.RBMaxCands))) && "
              "(g.St <> \"nochain\" || IsBlank(r.Cands))})), !Ok)")
    cases = ("Filter(ForAll(Topic.TCases As c, With({tSm: Coalesce(LookUp(Global.RBLogins, L = Lower(Trim(c.L)), SM), \"\"), "
             f"tTd: {iso_date('c.T')}}}, With({{tTn: {day_num('tTd')}, r: {resolve('c.P', 'tSm', 'c.LS', 'c.LC', 'c.LSc')}}}, "
             f"With({{nx: If(r.St = \"next\" && !IsBlank(tSm), {next_call('tSm', 'c.LS', 'tTn')}, Blank())}}, "
             f"With({{got: {reply('r', 'nx', 'tSm', 'tTd', 'tTn', stand_in_store)}, gk: {answer_store('r', 'nx', 'tSm')}, "
             f"gs: {answer_section('r', 'nx', 'tSm')}}}, "
             "{Case: c.P & \" (\" & c.L & \", \" & c.T & If(IsBlank(c.LS), \"\", \", open \" & c.LS) & If(IsBlank(c.LC), \"\", \", after \" & c.LC) & \")\", "
             "Want: c.St & \" \" & c.SK & \" \" & c.Se & \" \" & c.SC & Char(10) & c.R, Got: r.St & \" \" & gk & \" \" & gs & \" \" & r.Cands & Char(10) & got, "
             "Ok: got = c.R && r.St = c.St && gk = c.SK && gs = c.Se && r.Cands = c.SC}))))), !Ok)")
    first = "First(Topic.TFails)"
    summary = (f'"Self-test on build " & Global.RBBuiltAt & ": " & Text(CountRows(Topic.TGolden) - CountRows(Topic.TGoldFails)) & " of " & '
               f'Text(CountRows(Topic.TGolden)) & " golden phrases and " & Text(CountRows(Topic.TCases) - CountRows(Topic.TFails)) & " of " & '
               f'Text(CountRows(Topic.TCases)) & " replies identical to the Python reference." & '
               f'If(CountRows(Topic.TGoldFails) > 0, {NL2} & "First golden difference: " & First(Topic.TGoldFails).Case, "") & '
               f'If(CountRows(Topic.TFails) > 0, {NL2} & "First reply difference: " & {first}.Case & {NL2} & "Want:" & {NL} & {first}.Want & '
               f'{NL2} & "Got:" & {NL} & {first}.Got, "")')
    return [*invoke("invokeFlowAction_tests", flow_id, flow_inputs('"tests"'), FLOW_OUT),
            *set_var("setVariable_tGolden", "Topic.TGolden",
                     "ForAll(Table(ParseJSON(Topic.Raw).golden) As g, {P: Text(g.Value.p), VS: Text(g.Value.vs), LS: Text(g.Value.ls), "
                     "LC: Text(g.Value.lc), LSc: Text(g.Value.lsc), St: Text(g.Value.st), SK: Text(g.Value.sk), Se: Text(g.Value.se), "
                     "SC: Text(g.Value.sc)})"),
            *set_var("setVariable_tCases", "Topic.TCases",
                     "ForAll(Table(ParseJSON(Topic.Raw).replies) As c, {P: Text(c.Value.p), L: Text(c.Value.l), LS: Text(c.Value.ls), "
                     "LC: Text(c.Value.lc), LSc: Text(c.Value.lsc), T: Text(c.Value.t), St: Text(c.Value.st), SK: Text(c.Value.sk), "
                     "Se: Text(c.Value.se), SC: Text(c.Value.sc), R: Text(c.Value.r)})"),
            *set_var("setVariable_tGoldFails", "Topic.TGoldFails", golden),
            *set_var("setVariable_tFails", "Topic.TFails", cases),
            *set_var("setVariable_tSummary", "Topic.Reply", summary),
            *send("sendActivity_selfTest", "{Topic.Reply}"),
            "- kind: EndDialog", "  id: endDialog_selfTest"]


def topic_yaml(flow_id: str = PLACEHOLDER_FLOW_ID, owner_logins: list[str] | None = None, debug: bool = False) -> str:
    owner_text = "|" + "|".join(owner_logins if owner_logins is not None else owners()) + "|"
    mark = (lambda node_id, text: send(f"sendActivity_debug_{node_id}", text)) if debug else (lambda node_id, text: [])
    load = [*invoke("invokeFlowAction_load", flow_id, flow_inputs('"lookup"'), FLOW_OUT),
            *mark("flow", "debug: lookup file read, {Topic.FileStatus}"),
            *condition("loadFailed", 'Topic.FileStatus <> "ok"',
                       [*send("sendActivity_loadFailed", replies.FLOW_ERROR_REPLY), "- kind: EndDialog", "  id: endDialog_loadFailed"]),
            *set_var("setVariable_today0", "Global.RBToday", "Topic.FlowToday")]
    for index, (variable, fx) in enumerate(LOAD.items()):
        load += set_var(f"setVariable_load{index:02d}", variable, fx)
        if debug and index in (0, 1, 12):
            load += mark(f"load{index:02d}", f"debug: {variable} loaded")
    load += set_var("setVariable_loadBuild", "Global.RBBuiltAt", f"Text({J}.build.builtAt)")   # last: marks the load done
    fetch = [*invoke("invokeFlowAction_store", flow_id, flow_inputs("Topic.ShowKey", "Topic.Res.St", "Topic.ShowKey"), FLOW_OUT),
             *set_var("setVariable_logged", "Topic.Logged", "true"),
             *set_var("setVariable_today1", "Global.RBToday", "Coalesce(Topic.FlowToday, Global.RBToday)"),
             *condition("storeLoaded", 'Topic.FileStatus = "ok"', [
                 *set_var("setVariable_cached", "Global.RBCached",
                          'ForAll(Table(ParseJSON(Topic.Raw).r) As x, {S: Text(x.Value.s), R: Text(x.Value.r)})'),
                 *set_var("setVariable_cachedKey", "Global.RBCachedKey", "Topic.ShowKey")])]
    log = [*invoke("invokeFlowAction_log", flow_id, flow_inputs('""', 'If(Topic.FileStatus = "ok", Topic.Res.St, "error")', "Topic.AnswerStore"), FLOW_OUT),
           *set_var("setVariable_today2", "Global.RBToday", "Coalesce(Topic.FlowToday, Global.RBToday)")]
    error_reply = json.dumps(replies.FLOW_ERROR_REPLY)
    lines = [
        "kind: AdaptiveDialog", "beginDialog:", "  kind: OnUnknownIntent", "  id: main", "  actions:",
        *("    " + line if line else "" for line in [
            *condition("load", "IsBlank(Global.RBBuiltAt)", load),
            *set_var("setVariable_text", "Topic.Ask", 'Coalesce(System.Activity.Text, "")'),
            *condition("selfTest", f'Topic.Ask = "{SELF_TEST}" && ("|" & Lower(Coalesce(System.User.PrincipalName, "")) & "|") in "{owner_text}"',
                       self_test(flow_id)),
            *set_var("setVariable_sm", "Topic.SM", 'Coalesce(LookUp(Global.RBLogins, L = Lower(Trim(Coalesce(System.User.PrincipalName, ""))), SM), "")'),
            *set_var("setVariable_todayDate", "Topic.Today", iso_date("Global.RBToday")),
            *set_var("setVariable_todayNum", "Topic.TodayNum", day_num("Topic.Today")),
            *mark("beforeResolve", "debug: before the lookup"),
            *set_var("setVariable_res", "Topic.Res", resolve("Topic.Ask", "Topic.SM", LAST_STORE,
                                                               'Coalesce(Global.LastCandidates, "")', 'Coalesce(Global.LastSection, "")')),
            *mark("afterResolve", "debug: lookup {Topic.Res.St} {Topic.Res.Key} {Topic.Res.Sec}"),
            *set_var("setVariable_nx", "Topic.Nx", f'If(Topic.Res.St = "next" && !IsBlank(Topic.SM), '
                                                    f'{next_call("Topic.SM", LAST_STORE, "Topic.TodayNum")}, Blank())'),
            *set_var("setVariable_answerStore", "Topic.AnswerStore", answer_store("Topic.Res", "Topic.Nx", "Topic.SM")),
            *set_var("setVariable_showKey", "Topic.ShowKey", "Topic.AnswerStore"),
            *set_var("setVariable_notLogged", "Topic.Logged", "false"),
            *set_var("setVariable_fileOk", "Topic.FileStatus", '"ok"'),
            *condition("fetch", '!IsBlank(Topic.ShowKey) && Topic.ShowKey <> Coalesce(Global.RBCachedKey, "")', fetch),
            *mark("beforeReply", "debug: store file {Topic.FileStatus}"),
            *set_var("setVariable_reply", "Topic.Reply", f'If(Topic.FileStatus <> "ok", {error_reply}, '
                                                          f'{reply("Topic.Res", "Topic.Nx", "Topic.SM", "Topic.Today", "Topic.TodayNum", cached_store)})'),
            *send("sendActivity_reply", "{Topic.Reply}"),
            *set_var("setVariable_lastStore", "Global.LastStore",
                     'If(Topic.FileStatus = "ok" && !IsBlank(Topic.AnswerStore), Topic.AnswerStore, Global.LastStore)'),
            *set_var("setVariable_lastCandidates", "Global.LastCandidates", 'If(Topic.FileStatus = "ok", Topic.Res.Cands, "")'),
            *set_var("setVariable_lastSection", "Global.LastSection",
                     f'If(Topic.FileStatus = "ok", {answer_section("Topic.Res", "Topic.Nx", "Topic.SM")}, "")'),
            *condition("log", "!Topic.Logged", log),
            "- kind: EndDialog", "  id: endDialog_done"])]
    return "\n".join(lines) + "\n"


def write(path: Path = OUT) -> Path:
    path.write_text(topic_yaml(), encoding="utf-8")
    return path


if __name__ == "__main__":
    written = write()
    print(f"{written.relative_to(ROOT)}: {written.stat().st_size / 1e3:.0f} KB")
