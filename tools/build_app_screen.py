"""Generate the Rep Brief app screen (v3) for Power Apps Studio from the shared Python rules.

    py tools\\build_app_screen.py

Writes powerapp_kit/RepBrief_App.pa.yaml (containers to paste onto the screen) and powerapp_kit/App_OnStart.fx (the app's
OnStart). The app loads this week's data once through the flow RepBriefData (data/app_data.json, built by
tools/build_app_data.py) and answers on the phone with no round trip: the lookup below is tools/store_lookup.py written
in Power Fx, step for step, with the chain rule and picking from the list just shown by its number (7 Nov 2026). The
same generated formulas run in the app's self-test panel against the golden phrases and the next-call,
stores-with-gaps and day cases that Python worked out, so the app proves it answers like the agent.
"""
from __future__ import annotations

import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "powerapp_kit"
SCREEN_YAML = KIT / "RepBrief_App.pa.yaml"
ONSTART = KIT / "App_OnStart.fx"
CHIP_SEP, FIELD_SEP = "¦", "¤"   # chips are stored as text in the thread: label¤ask¦label¤ask
BG, SURFACE, LINE, ACCENT, MUTED, RED, AMBER, ME = "#0B0F14", "#121821", "#253142", "#52C4DA", "#A9B4C2", "#DC3232", "#E8A33D", "#1B2A3A"
MAX_CANDIDATES_FX = "varMaxCandidates"


# ---- the lookup, in Power Fx (tools/store_lookup.py) --------------------------------------------------------------
def resolve_fx(text: str, viewer: str, last: str, last_cands: str = '""', last_sec: str = '""') -> str:
    """store_lookup.resolve(text, tables, viewer, last, last_candidates, last_section) -> {St, Key, Sec, DayW, Cands,
    Chain, Place}. text, viewer, last, last_cands ("LR1|LR2", the list just shown) and last_sec (its question) are
    Power Fx text expressions. Steps: normalise; word map (a pair before a single word); the question (most words, most
    characters, table order: the precomputed Rank); an LR code; a pick from the list just shown ("2", "the second
    one"; a number in the matched question, "tier 1" or "next one", isn't a pick); the best alias (lowest kind, most
    words, most characters: Rank); a chain named with a place word alone keeps that chain's stores there, or lists
    the viewer's own stores there (otherchain; every pilot store with no viewer) or says they have none (nochain);
    then one store, a list to pick from, or no store (follow-up, route-level question, fallback, none). Every result
    has the same fields, as Power Fx needs."""
    return f"""With(
    {{rN: Concat(MatchAll(Lower(Substitute(Substitute(Substitute({text}, "’", ""), "'", ""), "‘", "")), "[a-z0-9]+"), FullMatch, " ")}},
    With(
        {{rW: Filter(Split(rN, " "), !IsBlank(Value))}},
        With(
            {{rP: " " & Concat(Filter(Split(Concat(ForAll(Sequence(CountRows(rW)) As rI,
                With(
                    {{rWd: Index(rW, rI.Value).Value, rNx: If(rI.Value < CountRows(rW), Index(rW, rI.Value + 1).Value, ""), rPv: If(rI.Value > 1, Index(rW, rI.Value - 1).Value, "")}},
                    If(
                        !IsBlank(rNx) && !IsBlank(LookUp(colWordMap, Heard = rWd & " " & rNx)), LookUp(colWordMap, Heard = rWd & " " & rNx, Meant),
                        !IsBlank(rPv) && !IsBlank(LookUp(colWordMap, Heard = rPv & " " & rWd)), "",
                        !IsBlank(LookUp(colWordMap, Heard = rWd)), LookUp(colWordMap, Heard = rWd, Meant),
                        rWd
                    )
                )), Value, " "), " "), !IsBlank(Value)), Value, " ") & " "}},
            With(
                {{rIB: First(Sort(Filter(colIntents, (" " & Phrase & " ") in rP), Rank))}},
                With(
                    {{rSec: If(IsBlank(rIB), "Brief", rIB.Section), rMt: If(IsBlank(rIB), "", rIB.Phrase), rCd: Match(rP, " lr ?(?<d>[0-9]{{4}}) ")}},
                    With(
                        {{rSS: If(rSec in colNoStore.Section, LookUp(colNoStore, Section = rSec, StoreSection), rSec), rCK: If(IsBlank(rCd), "", "LR" & rCd.d), rAH: Filter(colAliases, (" " & Alias & " ") in rP), rLC: Filter(Split({last_cands}, "|"), !IsBlank(Value)), rWs: Filter(Split(Trim(rP), " "), !IsBlank(Value)), rWP: Filter(Split(Trim(If(IsBlank(rMt), rP, Substitute(rP, " " & rMt & " ", " ", 1))), " "), !IsBlank(Value))}},
                        With(
                            {{rBest: First(Sort(rAH, Rank)), rNums: Filter(rWP, Value in colPick.Word && Value <> "one"), rChN: Sort(Filter(colChains, (" " & Word & " ") in rP), Ord)}},
                            With(
                                {{rKs0: Distinct(Filter(rAH, Rank = rBest.Rank), Key), rFu: IsBlank(rCd) && !IsBlank(rMt) && CountRows(Filter(rWs, !(Value in colAllowed.Word))) = 0,
                                  rPk: If(CountRows(rLC) = 0 || !IsBlank(rCd) || CountRows(Filter(rWs, !(Value in colAllowed.Word || Value in colPickFill.Word || Value in colPick.Word))) > 0, 0,
                                          CountRows(rNums) = 1, LookUp(colPick, Word = First(rNums).Value, N),
                                          CountRows(rNums) = 0 && "one" in rWP.Value, 1,
                                          0)}},
                                With(
                                    {{rPK: If(rPk > 0 && rPk <= CountRows(rLC), Index(rLC, rPk).Value, ""), rInCh: Filter(rKs0 As kk, CountRows(Filter(rChN As cn, (" " & cn.Word & " ") in LookUp(colStores, Key = kk.Value, Chains))) > 0), rChain: !IsBlank(rBest) && CountRows(rChN) > 0 && rBest.Kind = 3}},
                                    With(
                                        {{rOther: rChain && CountRows(rInCh) = 0, rKs: If(rChain && CountRows(rInCh) > 0, rInCh, rKs0)}},
                                        With(
                                            {{rMine: Sort(Filter(colStores, Key in rKs.Value && (IsBlank({viewer}) || SM = {viewer})), If(!IsBlank({viewer}) && SM = {viewer}, 0, 1) * 10000000000000 + RouteSort)}},
                                            If(
                                                !IsBlank(rCK) && !IsBlank(LookUp(colStores, Key = rCK)), {{St: "store", Key: rCK, Sec: rSS, DayW: "", Cands: "", Chain: "", Place: ""}},
                                                !IsBlank(rPK) && !IsBlank(LookUp(colStores, Key = rPK)), {{St: "store", Key: rPK, Sec: If(!IsBlank(rMt), rSS, {last_sec} = "Brief" || {last_sec} in colSections.Section, {last_sec}, "Brief"), DayW: "", Cands: "", Chain: "", Place: ""}},
                                                rOther, {{St: If(CountRows(rMine) > 0, "otherchain", "nochain"), Key: "", Sec: rSS, DayW: "", Cands: Concat(FirstN(rMine, {MAX_CANDIDATES_FX}), Key, "|"), Chain: First(rChN).Word, Place: rBest.Alias}},
                                                CountRows(rKs) = 1, {{St: "store", Key: First(rKs).Value, Sec: rSS, DayW: "", Cands: "", Chain: "", Place: ""}},
                                                CountRows(rKs) > 1, {{St: "candidates", Key: "", Sec: rSS, DayW: "", Cands: Concat(FirstN(Sort(Filter(colStores, Key in rKs.Value), If(!IsBlank({viewer}) && SM = {viewer}, 0, 1) * 10000000000000 + RouteSort), {MAX_CANDIDATES_FX}), Key, "|"), Chain: "", Place: ""}},
                                                !IsBlank({last}) && !IsBlank(LookUp(colStores, Key = {last})) && rFu && !(rSec in colNoStore.Section), {{St: "store", Key: {last}, Sec: rSec, DayW: "", Cands: "", Chain: "", Place: ""}},
                                                rSec in colNoStore.Section, {{St: LookUp(colNoStore, Section = rSec, Status), Key: "", Sec: rSec, DayW: If(LookUp(colNoStore, Section = rSec, Status) = "route", If(IsBlank(First(Filter(rWs, Value in colDayWords.Word)).Value), "", First(Filter(rWs, Value in colDayWords.Word)).Value), ""), Cands: "", Chain: "", Place: ""}},
                                                rFu && rSec in colFallback.Section, {{St: LookUp(colFallback, Section = rSec, Status), Key: "", Sec: rSec, DayW: "", Cands: "", Chain: "", Place: ""}},
                                                {{St: "none", Key: "", Sec: rSec, DayW: "", Cands: "", Chain: "", Place: ""}}
                                            )
                                        )
                                    )
                                )
                            )
                        )
                    )
                )
            )
        )
    )
)"""


def next_fx(sm: str, last: str, today_num: str) -> str:
    """store_lookup.next_call -> {Key, Num, Count, DNum} or blank: the call after the open store today, else today's
    first call, else the first call of the next day with calls. Orders are 1..N within a day."""
    return f"""With(
    {{nMine: Filter(colRoute, SM = {sm})}},
    With(
        {{nToday: Sort(Filter(nMine, DNum = {today_num}), Order)}},
        With(
            {{nAt: Coalesce(LookUp(nToday, Key = {last}).Order, 0)}},
            If(
                nAt + 1 <= CountRows(nToday),
                {{Key: LookUp(nToday, Order = nAt + 1).Key, Num: nAt + 1, Count: CountRows(nToday), DNum: {today_num}}},
                With(
                    {{nDay: Min(Filter(nMine, DNum > {today_num}), DNum)}},
                    If(IsBlank(nDay), Blank(), {{Key: LookUp(nMine, DNum = nDay && Order = 1).Key, Num: 1, Count: CountRows(Filter(nMine, DNum = nDay)), DNum: nDay}})
                )
            )
        )
    )
)"""


def gaps_fx(sm: str, today_num: str) -> str:
    """store_lookup.gap_calls: the SM's stores with Tier 1 gaps still to visit, each once at its next call, in order."""
    return f"""Sort(
    Filter(
        colRoute As gc,
        gc.SM = {sm} && gc.DNum >= {today_num} && gc.Gaps > 0 &&
        gc.Seq = Min(Filter(colRoute, SM = {sm} && Key = gc.Key && DNum >= {today_num}), Seq)
    ),
    Seq
)"""


def day_date_fx(word: str, today: str) -> str:
    """store_lookup.day_date: today, tomorrow, or the next such weekday on or after today (Mod keeps the divisor's sign)."""
    return (f'If(IsBlank({word}) || {word} = "today", {today}, {word} = "tomorrow", DateAdd({today}, 1, TimeUnit.Days), '
            f'DateAdd({today}, Mod(LookUp(colDayWords, Word = {word}, Ord) - 2 - (Weekday({today}, StartOfWeek.Monday) - 1), 7), TimeUnit.Days))')


def num_date(n: str) -> str:
    return f"Date(RoundDown({n} / 10000, 0), Mod(RoundDown({n} / 100, 0), 100), Mod({n}, 100))"


def day_label(date_fx: str) -> str:
    return f'Text({date_fx}, "ddd d mmm", "en-GB")'


def iso(n: str) -> str:
    return f'Text({num_date(n)}, "yyyy-mm-dd")'


def text_of(key: str) -> str:
    return f'LookUp(colTexts, K = "{key}", T)'


def html_of(key: str) -> str:
    return f'LookUp(colHtml, K = "{key}", T)'


def bubble(inner: str) -> str:
    return f"\"<div style='background:{SURFACE};border-radius:20px;padding:16px 20px;color:#FFFFFF;font-family:Segoe UI;font-size:24px'>\" & {inner} & \"</div>\""


def esc(fx: str) -> str:
    return f'Substitute(Substitute(Substitute({fx}, "&", "&amp;"), "<", "&lt;"), ">", "&gt;")'


FILE_FLOW = "RepBriefFile"
ME = "Me (all stores)"   # the View as picker's first choice: the signed-in user's own view
# The signed-in user's open file (build_app_data.open_file): core and, for an SM, their own stores' tiles in one call.
OPEN_NAME = '"open-" & Substitute(Substitute(Lower(User().Email), "@", "-"), ".", "-")'


def tiles_collect_fx(source: str, file_expr: str) -> str:
    """Collect a parsed tiles object (source: its .tiles and .log) into colTiles and colLog, and mark its file loaded."""
    return (f"Collect(colTiles, ForAll(Table({source}.tiles) As t, {{Key: Text(t.Value.k), Section: Text(t.Value.s), "
            f"Ord: Value(t.Value.o), H: Text(t.Value.h), C: Text(t.Value.c), V: Value(t.Value.v), L: Text(t.Value.l)}}));\n"
            f"Collect(colLog, ForAll(Table({source}.log) As g, {{Key: Text(g.Value.k), Section: Text(g.Value.s), "
            f"Rule: Text(g.Value.r), LineText: Text(g.Value.t)}}));\n"
            f"Collect(colLoaded, {{File: {file_expr}}})")


def load_fx(file_expr: str) -> str:
    """Load one SM's tiles file (data/app/tiles-<sm>.json, through RepBriefFile) into colTiles and colLog, once a
    session. A failed load isn't marked as loaded, so the next attempt tries again, and the rep is told why."""
    return f"""With(
    {{lf: {file_expr}}},
    If(
        !IsBlank(lf) && IsBlank(LookUp(colLoaded, File = lf)),
        With(
            {{ld: {FILE_FLOW}.Run(lf)}},
            If(
                ld.status = "ok",
                With(
                    {{lj: ParseJSON(ld.data)}},
                    {tiles_collect_fx("lj", "lf")}
                ),
                Notify("Couldn't load these stores' briefs (" & ld.status & "). Try again in a minute.", NotificationType.Error)
            )
        )
    )
)"""


def store_html(key: str, section: str, note: str) -> str:
    """A store's reply: its name, the note (next call), who and when, then every tile (Full brief) or the one asked
    for, in the store's own tile order, with a red bar for a problem tile. The store's tiles file is loaded first."""
    return f"""With(
    {{sx: LookUp(colStores, Key = {key})}},
    "<div style='font-weight:600'>" & sx.NameH & " (" & {key} & ") &#183; " & LookUp(colTexts, K = "title|" & {section}, T) & "</div>" &
    If(!IsBlank({note}), "<div style='color:{MUTED};margin-top:2px'>" & {note} & "</div>", "") &
    "<div style='color:{MUTED};font-size:19px;margin-top:2px'>" & sx.About & "</div>" &
    Concat(
        Sort(Filter(colTiles, Key = {key} && ({section} = "Brief" || Section = {section})), Ord) As tl,
        "<div style='background:{BG};border-radius:14px;padding:12px 16px;margin-top:12px;border-left:4px solid " & If(tl.V = 2, "{RED}", "{LINE}") & "'>" &
        "<div style='color:{MUTED};font-size:19px'>" & LookUp(colSections, Section = tl.Section, Title) & "</div>" &
        "<div style='font-weight:600'>" & tl.H & "</div>" &
        If(!IsBlank(tl.C), "<div style='color:{MUTED};font-size:19px'>" & tl.C & "</div>", "") &
        "<div style='margin-top:4px;line-height:1.45'>" & tl.L & "</div></div>",
        ""
    ) &
    "<div style='color:#6B7684;font-size:17px;margin-top:12px'>" & varDataNoteH & "</div>"
)"""


def chips(rows: str) -> str:
    """rows: a Power Fx table of {L, A} -> the thread's chip text."""
    return f'Concat({rows}, L & "{FIELD_SEP}" & A, "{CHIP_SEP}")'


def chain_named_fx(template: str) -> str:
    """A reply with {chain} and {place} filled in ("Bannern", "Rush"), wherever they appear (Substitute replaces all)."""
    return (f'Substitute(Substitute({template}, "{{chain}}", LookUp(colChains, Word = varRes.Chain, Display)), '
            f'"{{place}}", Proper(varRes.Place))')


def candidate_list_fx() -> str:
    """The numbered stores of a list to pick from (candidates, or a chain that isn't in that town)."""
    return ('Concat(ForAll(Sequence(CountRows(Split(varRes.Cands, "|"))) As ci, '
            'With({cs: LookUp(colStores, Key = Index(Split(varRes.Cands, "|"), ci.Value).Value)}, '
            '"<div style=\'margin-top:10px\'>" & ci.Value & ". <b>" & cs.NameH & " (" & cs.Key & ")</b> &#183; " & cs.SM '
            f'& " &#183; next visit " & {day_label("DateValue(cs.NextVisit)")} & "</div>")), Value, "")')


STORE_CHIP_SECTIONS = ("Brief", "Before", "LastVisit", "KPIs", "Talk", "Missing")


def store_chips(key: str, section: str) -> str:
    sections = ", ".join(f'"{s}"' for s in STORE_CHIP_SECTIONS)
    return (f'{chips(f"""ForAll(Filter([{sections}], Value <> {section}) As cs, {{L: LookUp(colTexts, K = "title|" & cs.Value, T), A: {key} & " " & LookUp(colTexts, K = "ask|" & cs.Value, T)}})""")} & '
            f'If(CountRows(Filter(colLog, Key = {key})) > 0, "{CHIP_SEP}Log outcomes{FIELD_SEP}#log|" & {key}, "") & '
            f'"{CHIP_SEP}This looks wrong{FIELD_SEP}#wrong|" & {key} & "|" & {section}')


def reply_fx() -> str:
    """varReply for the resolved question (varRes, varNx)."""
    route_day = (f'If(IsBlank(varRes.DayW) || varRes.DayW = "today", Min(Filter(colRoute, SM = varViewerSM && DNum >= varTodayNum), DNum), '
                 f'Value(Text({day_date_fx("varRes.DayW", "varToday")}, "yyyymmdd")))')
    return f"""Switch(
    varRes.St,
    "store", {store_html("varShowKey", "varShowSec", '""')},
    "next", If(
        IsBlank(varViewerSM), {html_of("next-not-sm")},
        IsBlank(varNx), {html_of("next-none")},
        {store_html("varShowKey", '"Brief"', f'Substitute(Substitute(Substitute({text_of("next-note")}, "{{day}}", {day_label(num_date("varNx.DNum"))}), "{{number}}", Text(varNx.Num)), "{{count}}", Text(varNx.Count))')}
    ),
    "candidates", {html_of("candidates-head")} & {candidate_list_fx()},
    "otherchain", {chain_named_fx(html_of("otherchain-head"))} & {candidate_list_fx()},
    "nochain", {chain_named_fx(html_of("nochain"))},
    "route", If(
        IsBlank(varViewerSM), {html_of("route-not-sm")},
        With(
            {{rDay: {route_day}}},
            With(
                {{rCalls: Sort(Filter(colRoute, SM = varViewerSM && DNum = rDay), Order)}},
                If(
                    CountRows(rCalls) = 0,
                    If(IsBlank(varRes.DayW) || varRes.DayW = "today", {html_of("route-none")}, Substitute({html_of("route-day-none")}, "{{day}}", {day_label(day_date_fx("varRes.DayW", "varToday"))})),
                    "<div style='font-weight:600'>" & {text_of("reply|route")} & "</div><div>" & {day_label(num_date("rDay"))} & ": " & CountRows(rCalls) & If(CountRows(rCalls) = 1, " call", " calls") & " planned.</div>" &
                    Concat(rCalls As rc, With({{rs: LookUp(colStores, Key = rc.Key)}},
                        "<div style='margin-top:10px'><b>" & rc.Order & ". " & rs.NameH & " (" & rc.Key & ")</b>" & If(!IsBlank(rs.TopIssue), " &#183; <font color='" & If(rs.TopSev = 2, "{RED}", "{MUTED}") & "'>" & rs.TopIssue & "</font>", "") & "</div>"), "") &
                    "<div style='color:{MUTED};margin-top:10px'>" & {text_of("route-tip")} & "</div>"
                )
            )
        )
    ),
    "scorecard", If(IsBlank(varViewerSM), {html_of("scorecard-not-sm")}, Text(LookUp(Table(varData.sms), Text(ThisRecord.Value.sm) = varViewerSM).Value.html)),
    "gaps", If(
        IsBlank(varViewerSM), {html_of("gaps-not-sm")},
        With(
            {{gR: {gaps_fx("varViewerSM", "varTodayNum")}}},
            If(
                CountRows(gR) = 0, Substitute({html_of("gaps-none")}, "{{day}}", {day_label("varToday")}),
                Substitute(Substitute({html_of("gaps-head")}, "{{count}}", CountRows(gR) & If(CountRows(gR) = 1, " store", " stores")), "{{day}}", {day_label("varToday")}) &
                Concat(ForAll(Sequence(Min(CountRows(gR), varMaxGapCalls)) As gi, With({{gc: Index(gR, gi.Value), gs: LookUp(colStores, Key = Index(gR, gi.Value).Key)}},
                    "<div style='margin-top:10px'>" & gi.Value & ". <b>" & gs.NameH & " (" & gc.Key & ")</b> &#183; " & {day_label(num_date("gc.DNum"))} & " &#183; " & gs.GapNote & "</div>")), Value, "") &
                If(CountRows(gR) > varMaxGapCalls, "<div>" & Substitute({text_of("gaps-more")}, "{{count}}", Text(CountRows(gR) - varMaxGapCalls)) & "</div>", "") &
                "<div style='color:{MUTED};margin-top:10px'>" & {text_of("route-tip")} & "</div>"
            )
        )
    ),
    "help", {html_of("help")},
    {html_of("none")}
)"""


def reply_chips_fx() -> str:
    route_rows = (f'ForAll(Sort(Filter(colRoute, SM = varViewerSM && DNum = Coalesce(If(IsBlank(varRes.DayW) || varRes.DayW = "today", '
                  f'Min(Filter(colRoute, SM = varViewerSM && DNum >= varTodayNum), DNum), Value(Text({day_date_fx("varRes.DayW", "varToday")}, "yyyymmdd"))), 0)), Order) As rc, '
                  f'{{L: rc.Order & " · " & LookUp(colStores, Key = rc.Key).Name, A: rc.Key & " " & {text_of("ask|Brief")}}})')
    gap_rows = (f'ForAll(FirstN({gaps_fx("varViewerSM", "varTodayNum")}, varMaxGapCalls) As gc, '
                f'{{L: LookUp(colStores, Key = gc.Key).Name, A: gc.Key & " " & {text_of("ask|Missing")}}})')
    cand_rows = (f'ForAll(Split(varRes.Cands, "|") As cc, {{L: LookUp(colStores, Key = cc.Value).Name, '
                 f'A: cc.Value & " " & LookUp(colTexts, K = "ask|" & varRes.Sec, T)}})')
    return f"""Switch(
    varRes.St,
    "store", {store_chips("varShowKey", "varShowSec")},
    "next", If(IsBlank(varNx), "Today's calls{FIELD_SEP}my calls today", {store_chips("varShowKey", '"Brief"')}),
    "candidates", {chips(cand_rows)},
    "otherchain", {chips(cand_rows)},
    "route", If(IsBlank(varViewerSM), "Help{FIELD_SEP}help", {chips(route_rows)}),
    "gaps", If(IsBlank(varViewerSM), "Help{FIELD_SEP}help", {chips(gap_rows)}),
    "scorecard", "Stores with gaps{FIELD_SEP}stores with gaps{CHIP_SEP}Next store{FIELD_SEP}next store{CHIP_SEP}Today's calls{FIELD_SEP}my calls today",
    "help", "My calls today{FIELD_SEP}my calls today{CHIP_SEP}My scorecard{FIELD_SEP}my scorecard{CHIP_SEP}Stores with gaps{FIELD_SEP}stores with gaps{CHIP_SEP}Next store{FIELD_SEP}next store{CHIP_SEP}Run the self-test{FIELD_SEP}#test",
    "Help{FIELD_SEP}help"
)"""


def run_fx() -> str:
    """btnRun.OnSelect: resolve varQ, add the question and the reply to the thread, open the store, log the ask."""
    return f"""Set(varX, varX + 1);
Set(varRes, {resolve_fx("varQ", "varViewerSM", "varLastStore", "varLastCands", "varLastSec")});
Set(varNx, If(varRes.St = "next" && !IsBlank(varViewerSM), {next_fx("varViewerSM", "varLastStore", "varTodayNum")}, Blank()));
Set(varShowKey, If(varRes.St = "store", varRes.Key, varRes.St = "next" && !IsBlank(varNx), varNx.Key, ""));
If(!IsBlank(varShowKey), {load_fx("LookUp(colSMs, SM = LookUp(colStores, Key = varShowKey).SM).File")});
Set(varShowSec, If(varRes.St = "next", "Brief", varRes.Sec));
Set(varReply, {reply_fx()});
Set(varReplyChips, {reply_chips_fx()});
Collect(colThread, {{X: varX, N: CountRows(colThread) + 1, Who: "me", Html: "<div style='background:{ME};border-radius:20px;padding:14px 20px;color:#FFFFFF;font-family:Segoe UI;font-size:24px'>" & {esc("varQLabel")} & "</div>", Chips: "", Key: "", Sec: ""}});
Collect(colThread, {{X: varX, N: CountRows(colThread) + 1, Who: "app", Html: {bubble("varReply")}, Chips: "", Key: varShowKey, Sec: varShowSec}});
If(!IsBlank(varReplyChips), Collect(colThread, {{X: varX, N: CountRows(colThread) + 1, Who: "chips", Html: "", Chips: varReplyChips, Key: varShowKey, Sec: varShowSec}}));
If(!IsBlank(varShowKey), Set(varLastStore, varShowKey));
Set(varLastCands, If(varRes.St in ["candidates", "otherchain"], varRes.Cands, ""));
Set(varLastSec, varRes.Sec);
Reset(txtAsk);
Reset(cmbStore);
Reset(galThread);
IfError(Patch('Rep Brief Asks', Defaults('Rep Brief Asks'), {{Title: Left(varQ, 255), 'Opened At': Now(), Login: Lower(User().Email), SM: varSignedInSM, StoreKey: varShowKey, Source: varSrc, Query: varQ, Resolved: varRes.St, Build: Substitute(varBuild.BuiltAt, "T", " ")}}); true, false)"""


def chip_select_fx() -> str:
    return f"""Switch(
    First(Split(ThisItem.A, "|")).Value,
    "#log",
        Set(varLogKey, Last(Split(ThisItem.A, "|")).Value);
        ClearCollect(colLogLines, ForAll(Filter(colLog, Key = varLogKey) As lg, {{Section: lg.Section, Rule: lg.Rule, LineText: lg.LineText}}));
        Set(varLogOpen, true),
    "#wrong",
        With({{wk: Index(Split(ThisItem.A, "|"), 2).Value, ws: Last(Split(ThisItem.A, "|")).Value}},
            IfError(Patch('Rep Brief Outcomes', Defaults('Rep Brief Outcomes'), {{Title: wk & " · " & varLooksWrong, 'Logged At': Now(), Login: Lower(User().Email), SM: varSignedInSM, StoreKey: wk, 'Store Name': LookUp(colStores, Key = wk).Name, 'Visit Date': Today(), Section: ws, Rule: "", 'Line Text': "Reply: " & LookUp(colTexts, K = "title|" & ws, T), Outcome: varLooksWrong, Note: "", Build: Substitute(varBuild.BuiltAt, "T", " ")}}); true, false));
        Notify("Thanks: reported for checking.", NotificationType.Success),
    "#test", Set(varTestOpen, true),
    Set(varQ, ThisItem.A); Set(varQLabel, ThisItem.L); Set(varSrc, "chip"); Select(btnRun)
)"""


def self_test_fx() -> str:
    """The self-test: every golden phrase through the lookup, and every next-call, stores-with-gaps and day case. The
    cases (data/app/tests.json) are loaded only when the test runs."""
    got_next = 'If(IsBlank(nn), "", nn.Key & "|" & nn.Num & "|" & nn.Count & "|" & ' + iso("nn.DNum") + ')'
    return f"""Set(varTesting, true);
Set(varTestFile, {FILE_FLOW}.Run("tests"));
If(
    varTestFile.status <> "ok",
    Set(varCaseCount, 0); Notify("Couldn't load the self-test cases (" & varTestFile.status & ").", NotificationType.Error),
    Set(varTests, ParseJSON(varTestFile.data));
    Set(colGolden, ForAll(Table(varTests.golden) As g, {{P: Text(g.Value.p), VS: Text(g.Value.vs), LS: Text(g.Value.ls), LC: Text(g.Value.lc), LSc: Text(g.Value.lsc), St: Text(g.Value.st), SK: Text(g.Value.sk), Se: Text(g.Value.se), SC: Text(g.Value.sc)}}));
    ClearCollect(colFails, Filter(ForAll(colGolden As g, With({{r: {resolve_fx("g.P", "g.VS", "g.LS", "g.LC", "g.LSc")}}},
        {{Case: g.P & If(IsBlank(g.VS), "", " (as " & g.VS & ")") & If(IsBlank(g.LC), "", " (after " & g.LC & ")"), Want: g.St & " " & g.SK & " " & g.Se & " " & g.SC, Got: r.St & " " & r.Key & " " & r.Sec & " " & r.Cands,
          Ok: r.St = g.St && r.Sec = g.Se && (g.St <> "store" || r.Key = g.SK) &&
              (!(g.St in ["candidates", "otherchain"]) || (CountRows(Filter(Split(r.Cands, "|"), !(Value in Split(g.SC, "|").Value))) = 0 && CountRows(Split(r.Cands, "|")) = Min(CountRows(Split(g.SC, "|")), {MAX_CANDIDATES_FX}))) &&
              (g.St <> "nochain" || IsBlank(r.Cands))}})), !Ok));
    Set(varGoldenCount, CountRows(colGolden));
    Set(colRouteTests, ForAll(Table(varTests.routeTests) As t, {{SM: Text(t.Value.sm), DNum: Value(Substitute(Text(t.Value.d), "-", "")), Last: Text(t.Value.l), Nx: Text(t.Value.nx), Gp: Text(t.Value.gp)}}));
    Collect(colFails, Filter(ForAll(colRouteTests As rt, With({{nn: {next_fx("rt.SM", "rt.Last", "rt.DNum")}, gp: Concat({gaps_fx("rt.SM", "rt.DNum")}, Key, "|")}},
        {{Case: "next/gaps " & rt.SM & " " & rt.DNum & " " & rt.Last, Want: rt.Nx & " / " & rt.Gp, Got: {got_next} & " / " & gp, Ok: Coalesce({got_next}, "-") = Coalesce(rt.Nx, "-") && Coalesce(gp, "-") = Coalesce(rt.Gp, "-")}})), !Ok));
    Set(colDayTests, ForAll(Table(varTests.dayTests) As t, {{Today: DateValue(Text(t.Value.t)), W: Text(t.Value.w), D: Text(t.Value.d)}}));
    Collect(colFails, Filter(ForAll(colDayTests As dt, With({{dd: Text({day_date_fx("dt.W", "dt.Today")}, "yyyy-mm-dd")}},
        {{Case: "day " & dt.W & " from " & Text(dt.Today, "yyyy-mm-dd"), Want: dt.D, Got: dd, Ok: dd = dt.D}})), !Ok));
    Set(varCaseCount, varGoldenCount + CountRows(colRouteTests) + CountRows(colDayTests))
);
Set(varTesting, false)"""


def greeting_fx() -> str:
    """The thread's first message for the SM being viewed (varViewerSM): their day's calls and first call, or the
    all-stores greeting; then its chips. App.OnStart and the View as picker both start the thread with it."""
    return f"""Clear(colThread);
    Set(varX, 0);
    With(
        {{od: Coalesce(If(CountRows(Filter(colRoute, SM = varViewerSM && DNum = varTodayNum)) > 0, varTodayNum, Min(Filter(colRoute, SM = varViewerSM && DNum > varTodayNum), DNum)), 0)}},
        With(
            {{oc: Sort(Filter(colRoute, SM = varViewerSM && DNum = od), Order)}},
            Collect(colThread, {{
                X: 0, N: 1, Who: "app", Key: "", Sec: "", Chips: "",
                Html: {bubble(f'''If(
                    IsBlank(varViewerSM),
                    "<div style='font-weight:600'>Hi</div><div>You're not in the SM directory, so you see all " & CountRows(colStores) & " pilot stores. Ask about any store, or pick one above.</div>",
                    "<div style='font-weight:600'>Hi " & First(Split(varViewerSM, " ")).Value & "</div><div>" &
                    If(od = 0, "No calls planned in the next two weeks.", If(od = varTodayNum, {day_label(num_date("od"))} & ": " & CountRows(oc) & If(CountRows(oc) = 1, " call", " calls") & " planned.", "No calls today. Next: " & {day_label(num_date("od"))} & ", " & CountRows(oc) & If(CountRows(oc) = 1, " call.", " calls."))) & "</div>" &
                    If(CountRows(oc) > 0, "<div style='margin-top:10px'>First call: <b>" & LookUp(colStores, Key = First(oc).Key).NameH & " (" & First(oc).Key & ")</b></div><div style='color:{MUTED}'>" & LookUp(colStores, Key = First(oc).Key).TopIssue & "</div>", "")
                )''')}
            }});
            Collect(colThread, {{
                X: 0, N: 2, Who: "chips", Key: "", Sec: "", Html: "",
                Chips: If(CountRows(oc) > 0, "Open " & LookUp(colStores, Key = First(oc).Key).Name & "{FIELD_SEP}" & First(oc).Key & " " & {text_of("ask|Brief")} & "{CHIP_SEP}", "") &
                    If(IsBlank(varViewerSM), "", "Today's calls{FIELD_SEP}my calls today{CHIP_SEP}My scorecard{FIELD_SEP}my scorecard{CHIP_SEP}Stores with gaps{FIELD_SEP}stores with gaps{CHIP_SEP}") & "Help{FIELD_SEP}help"
            }})
        )
    )"""


OWN_TILES = "LookUp(colSMs, SM = varViewerSM).File"


def onstart_fx() -> str:
    """App.OnStart: load this week's data in one call (RepBriefFile: the user's open-<login> file, which for an SM holds
    their own stores' tiles too; anyone without one gets "core"), build the lookup tables, collect the own tiles (or load
    them, if they didn't come with the open file), and greet the rep. (Studio can run it with Run OnStart. OnStart
    doesn't block the screen, so the hidden timer tmrLink, not the screen's OnVisible, opens a store from the morning
    card's link once varLoaded is true.) Read-only tables are table variables (Set), not collections, as App Checker asks."""
    return f"""Set(varLoaded, false);
    Set(varCoreFile, {FILE_FLOW}.Run({OPEN_NAME}));
    If(varCoreFile.status <> "ok", Set(varCoreFile, {FILE_FLOW}.Run("core")));
    If(varCoreFile.status <> "ok", Notify("Couldn't load this week's brief (" & varCoreFile.status & "). Close the app and open it again.", NotificationType.Error));
    Set(varData, ParseJSON(varCoreFile.data));
    Set(colStores, ForAll(Table(varData.stores) As s, {{Key: Text(s.Value.k), Name: Text(s.Value.n), NameH: Text(s.Value.nh), SM: Text(s.Value.sm), RouteSort: Value(s.Value.rs), Chains: Text(s.Value.ch), NextVisit: Text(s.Value.nv), Label: Text(s.Value.lb), TopIssue: Text(s.Value.ti), TopSev: Value(s.Value.tv), Gaps: Value(s.Value.g), GapNote: Text(s.Value.gn), About: Text(s.Value.ab)}}));
    Set(colAliases, ForAll(Table(varData.aliases) As a, {{Alias: Text(a.Value.a), Key: Text(a.Value.k), Kind: Value(a.Value.n), Rank: Value(a.Value.rk)}}));
    Set(colIntents, ForAll(Table(varData.intents) As i, {{Phrase: Text(i.Value.m), Section: Text(i.Value.s), Rank: Value(i.Value.rk)}}));
    Set(colWordMap, ForAll(Table(varData.wordMap) As w, {{Heard: Text(w.Value.h), Meant: Text(w.Value.m)}}));
    Set(colAllowed, ForAll(Table(varData.allowed) As w, {{Word: Text(w.Value)}}));
    Set(colNoStore, ForAll(Table(varData.rules.noStore) As r, {{Section: Text(r.Value.s), Status: Text(r.Value.st), StoreSection: Text(r.Value.ss)}}));
    Set(colFallback, ForAll(Table(varData.rules.fallback) As r, {{Section: Text(r.Value.s), Status: Text(r.Value.st)}}));
    Set(colDayWords, ForAll(Table(varData.rules.dayWords) As r, {{Word: Text(r.Value.w), Ord: Value(r.Value.o)}}));
    Set(colChains, ForAll(Table(varData.rules.chains) As r, {{Word: Text(r.Value.w), Display: Text(r.Value.d), Ord: Value(r.Value.o)}}));
    Set(colPick, ForAll(Table(varData.rules.pick) As r, {{Word: Text(r.Value.w), N: Value(r.Value.n)}}));
    Set(colPickFill, ForAll(Table(varData.rules.pickFiller) As r, {{Word: Text(r.Value)}}));
    Set(colTexts, ForAll(Table(varData.texts) As r, {{K: Text(r.Value.k), T: Text(r.Value.t)}}));
    Set(colHtml, ForAll(Table(varData.html) As r, {{K: Text(r.Value.k), T: Text(r.Value.t)}}));
    Set(colSections, ForAll(Table(varData.sections) As r, {{Section: Text(r.Value.s), Title: Text(r.Value.t)}}));
    Set(colSMs, ForAll(Table(varData.sms) As r, {{SM: Text(r.Value.sm), Login: Text(r.Value.login), Stores: Value(r.Value.stores), Covering: Text(r.Value.covering), File: Text(r.Value.file)}}));
    Set(colRoute, ForAll(Table(varData.route) As r, {{SM: Text(r.Value.sm), DNum: Value(Substitute(Text(r.Value.d), "-", "")), Order: Value(r.Value.o), Key: Text(r.Value.k), Gaps: Value(r.Value.g), Seq: Value(Substitute(Text(r.Value.d), "-", "")) * 1000 + Value(r.Value.o)}}));
    Set(colOutcomes, ForAll(Table(varData.rules.outcomes) As r, {{Value: Text(r.Value)}}));
    Set(varBuild, {{BuiltAt: Text(varData.build.builtAt), WindowStart: Text(varData.build.windowStart), WindowEnd: Text(varData.build.windowEnd), DataWeek: Text(varData.build.dataWeek), DataNote: Text(varData.build.dataNote)}});
    Set(varDataNoteH, {esc("varBuild.DataNote")});
    Set(varMaxCandidates, Value(varData.rules.maxCandidates));
    Set(varMaxGapCalls, Value(varData.rules.maxGapCalls));
    Set(varStaleDays, Value(varData.rules.staleDays));
    Set(varLooksWrong, Text(varData.rules.looksWrong));
    Set(varSignedInSM, If(IsBlank(LookUp(colSMs, Login = Lower(User().Email))), "", LookUp(colSMs, Login = Lower(User().Email)).SM));
    Set(varViewerSM, varSignedInSM);
    Set(varIsOwner, !IsBlank(Text(varData.owners)) && ("|" & Lower(User().Email) & "|") in Text(varData.owners));
    Set(varScope, If(IsBlank(varViewerSM), "All pilot stores", "My stores"));
    Set(varToday, Today());
    Set(varTodayNum, Value(Text(Today(), "yyyymmdd")));
    Set(varLastStore, "");
    Set(varLastCands, "");
    Set(varLastSec, "");
    Set(varLinkOpened, false);
    Set(varLogOpen, false);
    Set(varTestOpen, false);
    Set(varTesting, false);
    Set(varCaseCount, 0);
    Clear(colFails);
    Clear(colLogLines);
    Clear(colTiles);
    Clear(colLog);
    Clear(colLoaded);
    If(!IsBlank(Text(varData.own.file)), {tiles_collect_fx("varData.own", "Text(varData.own.file)")});
    {load_fx(OWN_TILES)};
    {greeting_fx()};
    Set(varLoaded, true)"""


def view_as_fx() -> str:
    """drpViewAs.OnChange (owners only): show the app as that SM sees it, starting from their greeting, with their
    own stores' tiles loaded as theirs would be. Questions asked meanwhile are logged as the owner's, not the SM's."""
    return f"""Set(varViewerSM, If(Self.Selected.Value = "{ME}", varSignedInSM, Self.Selected.Value));
Set(varScope, If(IsBlank(varViewerSM), "All pilot stores", "My stores"));
Reset(drpScope);
Set(varLastStore, "");
Set(varLastCands, "");
{load_fx(OWN_TILES)};
{greeting_fx()};
Reset(galThread)"""

LINK_START = 'varLoaded && !varLinkOpened && !IsBlank(Param("store"))'


def link_fx() -> str:
    """tmrLink.OnTimerEnd: open the store from the morning card's link (?store=LR…), once. The app's OnStart doesn't
    block the screen (non-blocking OnStart), so the screen's OnVisible runs before the data has loaded; the timer starts
    when varLoaded turns true (LINK_START) instead. A link to a store that isn't in this week's brief opens nothing."""
    return f"""With(
    {{pk: Upper(Param("store"))}},
    Set(varLinkOpened, true);
    If(
        !IsBlank(LookUp(colStores, Key = pk)),
        Set(varQ, pk & " " & {text_of("ask|Brief")}); Set(varQLabel, LookUp(colStores, Key = pk).Name); Set(varSrc, "card"); Select(btnRun)
    )
)"""


# ---- the screen ---------------------------------------------------------------------------------------------------
def prop(name: str, value: str, indent: int) -> str:
    """A property as Studio writes it: =formula, or a |- block when the formula has several lines or text that YAML
    would read as structure (": " or " #")."""
    pad = " " * indent
    if "\n" in value or ": " in value or " #" in value or value.endswith(":"):
        body = "\n".join(f"{pad}  {line}" if line else "" for line in ("=" + value).split("\n"))
        return f"{pad}{name}: |-\n{body}"
    return f"{pad}{name}: ={value}"


def control(name: str, kind: str, props: dict, variant: str = "", children: list[str] | None = None) -> str:
    """One control as Studio's pa.yaml writes it, at column 0; children sit six spaces in."""
    out = [f"- {name}:", f"    Control: {kind}"]
    if variant:
        out.append(f"    Variant: {variant}")
    out.append("    Properties:")
    out += [prop(k, v, 6) for k, v in sorted(props.items())]
    if children:
        out.append("    Children:")
        out += [textwrap.indent(child, " " * 6) for child in children]
    return "\n".join(out)


def colour(hex_value: str) -> str:
    return f'ColorValue("{hex_value}")'


def label(name: str, text: str, **extra) -> str:
    """A label in the tab order with a visible focus border, so a screen reader reaches it (App Checker)."""
    props = {"Color": colour("#FFFFFF"), "Font": "Font.'Segoe UI'", "Size": "16", "Text": text, "FillPortions": "0",
             "TabIndex": "0", "FocusedBorderThickness": "2", "FocusedBorderColor": colour(ACCENT), **extra}
    return control(name, "Label@2.5.1", props)


def button(name: str, text: str, on_select: str, **extra) -> str:
    props = {"Color": colour(BG), "Fill": colour(ACCENT), "Font": "Font.'Segoe UI'", "FontWeight": "FontWeight.Semibold",
             "Size": "16", "Text": text, "OnSelect": on_select, "BorderThickness": "0", "RadiusBottomLeft": "22",
             "RadiusBottomRight": "22", "RadiusTopLeft": "22", "RadiusTopRight": "22", **extra}
    return control(name, "Classic/Button@2.2.0", props)


def container(name: str, props: dict, children: list[str], layout: str = "AutoLayout") -> str:
    base = {"DropShadow": "DropShadow.None", "RadiusBottomLeft": "0", "RadiusBottomRight": "0", "RadiusTopLeft": "0",
            "RadiusTopRight": "0", **props}
    return control(name, "GroupContainer@1.5.0", base, layout, children)


def stale_text() -> str:
    built = 'DateValue(Left(varBuild.BuiltAt, 10))'
    return (f'If(varTodayNum > Value(Substitute(varBuild.WindowEnd, "-", "")), "Ran out " & {day_label("DateValue(varBuild.WindowEnd)")}, '
            f'DateDiff({built}, varToday, TimeUnit.Days) > varStaleDays, "Built " & {day_label(built)} & " · " & DateDiff({built}, varToday, TimeUnit.Days) & " days old", '
            f'varBuild.DataWeek & " · built " & {day_label(built)})')


def stale_fill() -> str:
    built = 'DateValue(Left(varBuild.BuiltAt, 10))'
    return (f'If(varTodayNum > Value(Substitute(varBuild.WindowEnd, "-", "")), {colour(RED)}, '
            f'DateDiff({built}, varToday, TimeUnit.Days) > varStaleDays, {colour(AMBER)}, {colour(LINE)})')


def screen_yaml() -> str:
    header = container("conHeader", {"Fill": "RGBA(0, 0, 0, 0)", "FillPortions": "0", "Height": "64", "LayoutDirection": "LayoutDirection.Horizontal",
                                     "LayoutAlignItems": "LayoutAlignItems.Center", "LayoutGap": "12"}, [
        label("lblTitle", '"Rep Brief"', FontWeight="FontWeight.Semibold", Size="24", Height="56", Width="220"),
        label("lblAge", stale_text(), Size="13", Height="44", Width="300", Fill=stale_fill(), Align="Align.Center",
              Color=colour("#FFFFFF"), Visible="varLoaded"),
    ])
    pickers = container("conPickers", {"Fill": "RGBA(0, 0, 0, 0)", "FillPortions": "0", "Height": "70", "LayoutDirection": "LayoutDirection.Horizontal",
                                       "LayoutGap": "12"}, [
        control("drpScope", "Classic/DropDown@2.3.1", {
            "AccessibleLabel": '"Show my stores or all pilot stores"', "BorderColor": colour(LINE), "ChevronBackground": colour(SURFACE),
            "ChevronFill": colour(MUTED), "Color": colour("#FFFFFF"), "Default": "varScope", "Fill": colour(SURFACE), "FillPortions": "0",
            "Font": "Font.'Segoe UI'", "Height": "70", "Items": '["My stores", "All pilot stores"]', "OnChange": "Set(varScope, Self.Selected.Value)",
            "SelectionColor": colour("#FFFFFF"), "SelectionFill": colour(LINE), "Size": "16", "Visible": '!IsBlank(varViewerSM)', "Width": "208"}),
        control("cmbStore", "Classic/ComboBox@2.4.0", {
            "AccessibleLabel": '"Pick a store (next two weeks)"', "BorderColor": colour(LINE), "ChevronBackground": colour(SURFACE),
            "ChevronFill": colour(MUTED), "Color": colour("#FFFFFF"), "DisplayFields": '["Label"]', "Fill": colour(SURFACE), "FillPortions": "1",
            "Font": "Font.'Segoe UI'", "Height": "70", "InputTextPlaceholder": '"Pick a store"', "IsSearchable": "true",
            "Items": 'Sort(Filter(colStores, varScope = "All pilot stores" || SM = varViewerSM), RouteSort)', "LayoutMinWidth": "200",
            "OnChange": ('If(!IsBlank(Self.Selected), Set(varQ, Self.Selected.Key & " " & ' + text_of("ask|Brief")
                         + '); Set(varQLabel, Self.Selected.Name); Set(varSrc, "picker"); Select(btnRun))'),
            "SearchFields": '["Label", "SM"]', "SelectMultiple": "false", "SelectionColor": colour("#FFFFFF"), "SelectionFill": colour(LINE),
            "Size": "16"}),
    ])
    context = container("conContext", {"Fill": "RGBA(0, 0, 0, 0)", "FillPortions": "0", "Height": "48", "LayoutDirection": "LayoutDirection.Horizontal",
                                       "LayoutGap": "8", "Visible": '!IsBlank(varLastStore)'}, [
        button("btnContext", '"Talking about: " & LookUp(colStores, Key = varLastStore).Name & "  ✕"', 'Set(varLastStore, "")',
               Color=colour("#FFFFFF"), Fill=colour(LINE), Size="14", Height="44", FillPortions="1", Align="Align.Left", PaddingLeft="16"),
    ])
    thread_children = [
        control("htmMsg", "HtmlViewer@2.1.0", {"AutoHeight": "true", "HtmlText": "ThisItem.Html", "PaddingBottom": "0", "PaddingLeft": "0",
                                               "PaddingRight": "0", "PaddingTop": "0", "Width": 'Parent.TemplateWidth - If(ThisItem.Who = "me", 96, 0)',
                                               "X": 'If(ThisItem.Who = "me", 96, 0)', "Y": "0", "Visible": 'ThisItem.Who <> "chips"'}),
        control("galChips", "Gallery@2.15.0", {"AccessibleLabel": '"Suggested questions"', "BorderThickness": "0", "Fill": "RGBA(0, 0, 0, 0)",
                                               "Height": 'If(ThisItem.Who = "chips", 60, 0)', "Items": (
            f'Filter(ForAll(Split(ThisItem.Chips, "{CHIP_SEP}") As cc, {{L: First(Split(cc.Value, "{FIELD_SEP}")).Value, A: Last(Split(cc.Value, "{FIELD_SEP}")).Value}}), !IsBlank(L))'),
                                               "ShowScrollbar": "false", "TabIndex": "0", "TemplatePadding": "4", "TemplateSize": "300",
                                               "Visible": 'ThisItem.Who = "chips"', "Width": "Parent.TemplateWidth", "X": "0", "Y": "0"},
                variant="Horizontal", children=[
            button("btnChip", "ThisItem.L", chip_select_fx(), Color=colour(ACCENT), Fill=colour(SURFACE), BorderColor=colour(LINE),
                   BorderThickness="1", Size="14", Height="52", Width="Parent.TemplateWidth", X="0", Y="0", FontWeight="FontWeight.Normal"),
        ]),
    ]
    thread = control("galThread", "Gallery@2.15.0", {
        "AccessibleLabel": '"The conversation"', "BorderThickness": "0", "Default": "First(Sort(colThread, -X * 100000 + N))", "TabIndex": "0",
        "Fill": "RGBA(0, 0, 0, 0)", "FillPortions": "1", "Items": "Sort(colThread, -X * 100000 + N)", "ShowScrollbar": "true", "TemplatePadding": "6",
        "TemplateSize": "120", "Visible": "varLoaded"}, "BrowseLayout_Flexible_SocialFeed_ver5.0", thread_children)
    loading = label("lblLoading", '"Loading this week\'s brief…"', Color=colour(MUTED), Height="60", Visible="!varLoaded", FillPortions="1")
    ask = container("conAsk", {"Fill": "RGBA(0, 0, 0, 0)", "FillPortions": "0", "Height": "70", "LayoutDirection": "LayoutDirection.Horizontal",
                               "LayoutGap": "10"}, [
        control("txtAsk", "Classic/TextInput@2.3.2", {
            "AccessibleLabel": '"Ask about a store"', "BorderColor": colour(LINE), "Color": colour("#FFFFFF"), "Default": '""',
            "Fill": colour(SURFACE), "FillPortions": "1", "Font": "Font.'Segoe UI'", "Height": "70", "HintText": '"Ask, e.g. what\'s missing at Bannerc Lusk"',
            "LayoutMinWidth": "200", "RadiusBottomLeft": "35", "RadiusBottomRight": "35", "RadiusTopLeft": "35", "RadiusTopRight": "35",
            "PaddingLeft": "20", "Size": "16"}),
        button("btnAsk", '"Ask"', 'If(!IsBlank(Trim(txtAsk.Text)), Set(varQ, txtAsk.Text); Set(varQLabel, txtAsk.Text); Set(varSrc, "ask"); Select(btnRun))',
               Height="70", Width="112", FillPortions="0", DisplayMode='If(varLoaded, DisplayMode.Edit, DisplayMode.Disabled)'),
        button("btnRun", '""', run_fx(), Height="4", Width="4", FillPortions="0", Fill="RGBA(0, 0, 0, 0)", Visible="false"),
        control("tmrLink", "Timer@2.1.0", {"AutoPause": "false", "AutoStart": "false", "Duration": "50", "FillPortions": "0", "Height": "4",
                                           "OnTimerEnd": link_fx(), "Repeat": "false", "Start": LINK_START, "Visible": "false", "Width": "4"}),
    ])
    view_as = container("conViewAs", {"Fill": "RGBA(0, 0, 0, 0)", "FillPortions": "0", "Height": "64", "LayoutDirection": "LayoutDirection.Horizontal",
                                      "LayoutAlignItems": "LayoutAlignItems.Center", "LayoutGap": "12", "Visible": "varIsOwner && varLoaded"}, [
        label("lblViewAs", '"Viewing as"', Color=colour(MUTED), Size="14", Height="56", Width="150"),
        control("drpViewAs", "Classic/DropDown@2.3.1", {
            "AccessibleLabel": '"View the app as one of the SMs sees it"', "BorderColor": colour(LINE), "ChevronBackground": colour(SURFACE),
            "ChevronFill": colour(MUTED), "Color": colour("#FFFFFF"), "Default": f'"{ME}"', "Fill": colour(SURFACE), "FillPortions": "1",
            "Font": "Font.'Segoe UI'", "Height": "64",
            "Items": f'ForAll(Sequence(CountRows(colSMs) + 1) As vi, If(vi.Value = 1, "{ME}", Index(Sort(colSMs, SM), vi.Value - 1).SM))',
            "LayoutMinWidth": "200", "OnChange": view_as_fx(), "SelectionColor": colour("#FFFFFF"), "SelectionFill": colour(LINE), "Size": "16"}),
    ])
    main = container("conApp", {"Fill": colour(BG), "Height": "Parent.Height", "Width": "Parent.Width", "LayoutAlignItems": "LayoutAlignItems.Stretch",
                                "LayoutDirection": "LayoutDirection.Vertical", "LayoutGap": "8", "PaddingBottom": "10", "PaddingLeft": "16",
                                "PaddingRight": "16", "PaddingTop": "10"},
                     [header, view_as, pickers, context, loading, thread, ask])
    # One Collect of every chosen line (App Checker: no Patch inside ForAll); the panel stays open if the save fails.
    log_save = f"""With(
    {{lr: Filter(galLogLines.AllItems, !IsBlank(ThisRecord.drpOutcome.Selected.Value))}},
    If(
        CountRows(lr) = 0,
        Notify("Choose an outcome for at least one line, or Cancel.", NotificationType.Warning),
        Set(varSaved, IfError(Collect('Rep Brief Outcomes', ForAll(lr As row, {{Title: varLogKey & " · " & row.drpOutcome.Selected.Value, 'Logged At': Now(), Login: Lower(User().Email), SM: varSignedInSM, StoreKey: varLogKey, 'Store Name': LookUp(colStores, Key = varLogKey).Name, 'Visit Date': Today(), Section: row.Section, Rule: row.Rule, 'Line Text': row.LineText, Outcome: row.drpOutcome.Selected.Value, 'Agreed By': If(row.drpOutcome.Selected.Value = "Agreed", row.dteAgreed.SelectedDate, Blank()), Note: row.txtNote.Text, Build: Substitute(varBuild.BuiltAt, "T", " ")}})); true, false));
        If(
            varSaved,
            Notify("Saved " & CountRows(lr) & If(CountRows(lr) = 1, " outcome.", " outcomes."), NotificationType.Success); Set(varLogOpen, false),
            Notify("Couldn't save. Check the signal and tap Save again.", NotificationType.Error)
        )
    )
)"""
    log_children = [
        label("lblLogTitle", '"Log outcomes · " & LookUp(colStores, Key = varLogKey).Name', FontWeight="FontWeight.Semibold", Size="19",
              Height="45", AutoHeight="true"),
        control("galLogLines", "Gallery@2.15.0", {
            "AccessibleLabel": '"Lines to log an outcome against"', "BorderThickness": "0", "Fill": "RGBA(0, 0, 0, 0)", "FillPortions": "1", "TabIndex": "0",
            "Items": "colLogLines", "ShowScrollbar": "true", "TemplatePadding": "10", "TemplateSize": "240"},
            "BrowseLayout_Flexible_SocialFeed_ver5.0", [
            label("lblLogLine", 'LookUp(colSections, Section = ThisItem.Section, Title) & ": " & ThisItem.LineText', AutoHeight="true",
                  Height="38", Width="Parent.TemplateWidth"),
            control("drpOutcome", "Classic/DropDown@2.3.1", {
                "AccessibleLabel": '"Outcome"', "AllowEmptySelection": "true", "BorderColor": colour(LINE), "Color": colour("#FFFFFF"),
                "Default": '""', "Fill": colour(BG), "Font": "Font.'Segoe UI'", "Height": "64", "Items": "colOutcomes", "Size": "16",
                "Width": "Parent.TemplateWidth", "Y": "lblLogLine.Y + lblLogLine.Height + 6"}),
            control("dteAgreed", "Classic/DatePicker@2.6.0", {
                "AccessibleLabel": '"Agreed by"', "DefaultDate": "DateAdd(Today(), 7, TimeUnit.Days)", "Height": "64", "Size": "16",
                "Visible": 'drpOutcome.Selected.Value = "Agreed"', "Width": "256", "Y": "drpOutcome.Y + drpOutcome.Height + 6"}),
            control("txtNote", "Classic/TextInput@2.3.2", {
                "AccessibleLabel": '"Note"', "BorderColor": colour(LINE), "Color": colour("#FFFFFF"), "Default": '""', "Fill": colour(BG),
                "Font": "Font.'Segoe UI'", "Height": "64", "HintText": '"Note (optional)"', "Size": "16",
                "Width": "Parent.TemplateWidth - If(dteAgreed.Visible, dteAgreed.Width + 10, 0)", "X": "If(dteAgreed.Visible, dteAgreed.Width + 10, 0)",
                "Y": "drpOutcome.Y + drpOutcome.Height + 6"}),
        ]),
        button("btnLogSave", '"Save"', log_save, Height="70", FillPortions="0"),
        button("btnLogCancel", '"Cancel"', "Set(varLogOpen, false)", Height="70", FillPortions="0", Color=colour("#FFFFFF"), Fill=colour(LINE)),
    ]
    log_panel = container("conLog", {"Fill": colour(SURFACE), "Height": "Parent.Height", "Width": "Parent.Width", "LayoutAlignItems": "LayoutAlignItems.Stretch",
                                     "LayoutDirection": "LayoutDirection.Vertical", "LayoutGap": "13", "PaddingBottom": "19", "PaddingLeft": "19",
                                     "PaddingRight": "19", "PaddingTop": "19", "Visible": "varLogOpen"}, log_children)
    test_children = [
        label("lblTestTitle", '"Self-test: does this app answer exactly like the agent?"', FontWeight="FontWeight.Semibold", Size="19",
              Height="45", AutoHeight="true"),
        label("lblTestResult", ('If(varTesting, "Running…", varCaseCount = 0, "Runs every golden phrase, next call, stores with gaps and day case '
                                'from this week\'s data through the app\'s own formulas.", CountRows(colFails) = 0, "All " & varCaseCount & '
                                '" cases pass (" & varGoldenCount & " golden phrases).", CountRows(colFails) & " of " & varCaseCount & " cases differ.")'),
              AutoHeight="true", Height="60", Color='If(varCaseCount > 0 && CountRows(colFails) = 0, ' + colour("#7FD8A6") + ', ' + colour("#FFFFFF") + ')'),
        control("galFails", "Gallery@2.15.0", {
            "AccessibleLabel": '"Cases that differ"', "BorderThickness": "0", "Fill": "RGBA(0, 0, 0, 0)", "FillPortions": "1", "TabIndex": "0",
            "Items": "colFails", "ShowScrollbar": "true", "TemplatePadding": "6", "TemplateSize": "120"},
            "BrowseLayout_Flexible_SocialFeed_ver5.0", [
            label("lblFail", 'ThisItem.Case & Char(10) & "want: " & ThisItem.Want & Char(10) & "got:  " & ThisItem.Got', AutoHeight="true",
                  Height="100", Size="13", Width="Parent.TemplateWidth"),
        ]),
        button("btnTestRun", '"Run the self-test"', self_test_fx(), Height="70", FillPortions="0",
               DisplayMode="If(varTesting, DisplayMode.Disabled, DisplayMode.Edit)"),
        button("btnTestClose", '"Close"', "Set(varTestOpen, false)", Height="70", FillPortions="0", Color=colour("#FFFFFF"), Fill=colour(LINE)),
    ]
    test_panel = container("conTest", {"Fill": colour(SURFACE), "Height": "Parent.Height", "Width": "Parent.Width", "LayoutAlignItems": "LayoutAlignItems.Stretch",
                                       "LayoutDirection": "LayoutDirection.Vertical", "LayoutGap": "13", "PaddingBottom": "19", "PaddingLeft": "19",
                                       "PaddingRight": "19", "PaddingTop": "19", "Visible": "varTestOpen"}, test_children)
    head = ["# Rep Brief app screen (v3.1), generated by tools/build_app_screen.py: don't edit by hand.",
            "# Paste onto the screen scrRepBrief after App.OnStart is set and run (BUILD_GUIDE.md section 5). Data: the flow",
            "# RepBriefFile (data/app: 'core' loaded by App.OnStart, powerapp_kit/App_OnStart.fx; each SM's tiles; the self-test",
            "# cases) and the SharePoint lists 'Rep Brief Outcomes' and 'Rep Brief Asks'. Every answer comes from this week's",
            "# data through the same rules as the agent; no AI."]
    return "\n".join([*head, main, log_panel, test_panel]) + "\n"


def build() -> tuple[Path, Path]:
    SCREEN_YAML.write_text(screen_yaml(), encoding="utf-8")
    ONSTART.write_text(onstart_fx() + "\n", encoding="utf-8")
    return SCREEN_YAML, ONSTART


if __name__ == "__main__":
    for path in build():
        print(f"Wrote {path} ({path.stat().st_size / 1000:.0f} KB)")
