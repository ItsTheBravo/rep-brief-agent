"""Write the Rep Brief semantic model tables (TMDL) from one declarative spec.

    py tools\\build_model.py

Each table imports one CSV from the DataFolder parameter (data\\). Lineage tags are derived from object names, so
re-running gives identical files. Date.tmdl, expressions.tmdl and the culture file are left as they are.
"""
from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFINITION = ROOT / "Client_Rep_Brief.SemanticModel" / "definition"
NS = uuid.UUID("00000000-0000-0000-0000-000000000000")
TYPES = {"text": ("string", "type text"), "int": ("int64", "Int64.Type"), "date": ("dateTime", "type date"),
         "datetime": ("dateTime", "type datetime"), "num": ("double", "type number")}
T = "\t"


def tag(*parts: str) -> str:
    return str(uuid.uuid5(NS, "|".join(parts)))


def q(name: str) -> str:
    return f"'{name}'" if any(not ch.isalnum() for ch in name) else name


def col(name, source=None, kind="text", *, hidden=False, fmt=None, desc=None, sort_by=None, category=None, key=False):
    return dict(name=name, source=source or name, kind=kind, hidden=hidden, fmt=fmt, desc=desc, sort_by=sort_by,
                category=category, key=key)


def mea(name, expr, *, fmt=None, desc=None, hidden=False):
    return dict(name=name, expr=expr.strip("\n"), fmt=fmt, desc=desc, hidden=hidden)


def table(name, csv, desc, columns, measures=(), renames=None):
    return dict(name=name, csv=csv, desc=desc, columns=columns, measures=list(measures), renames=renames or {})


def measure_lines(table_name: str, m: dict) -> list[str]:
    out = [f"{T}/// {m['desc']}"] if m["desc"] else []
    body = m["expr"].split("\n")
    if len(body) == 1:
        out.append(f"{T}measure {q(m['name'])} = {body[0]}")
    else:
        out.append(f"{T}measure {q(m['name'])} =")
        out += [f"{T * 3}{line}" for line in body]
    if m["fmt"]:
        out.append(f"{T * 2}formatString: {m['fmt']}")
    if m["hidden"]:
        out.append(f"{T * 2}isHidden")
    out.append(f"{T * 2}lineageTag: {tag(table_name, 'measure', m['name'])}")
    return out + [""]


def column_lines(table_name: str, c: dict) -> list[str]:
    data_type = TYPES[c["kind"]][0]
    out = [f"{T}/// {c['desc']}"] if c["desc"] else []
    out.append(f"{T}column {q(c['name'])}")
    out.append(f"{T * 2}dataType: {data_type}")
    if c["key"]:
        out.append(f"{T * 2}isKey")
    if c["hidden"]:
        out.append(f"{T * 2}isHidden")
    if c["fmt"]:
        out.append(f"{T * 2}formatString: {c['fmt']}")
    out.append(f"{T * 2}lineageTag: {tag(table_name, 'column', c['name'])}")
    out.append(f"{T * 2}summarizeBy: none")
    out.append(f"{T * 2}sourceColumn: {c['name']}")
    if c["category"]:
        out.append(f"{T * 2}dataCategory: {c['category']}")
    if c["sort_by"]:
        out.append(f"{T * 2}sortByColumn: {q(c['sort_by'])}")
    return out + [""]


def partition_lines(t: dict) -> list[str]:
    sources = [c["source"] for c in t["columns"]]
    renames = [(c["source"], c["name"]) for c in t["columns"] if c["source"] != c["name"]]
    types = ", ".join(f'{{"{c["name"]}", {TYPES[c["kind"]][1]}}}' for c in t["columns"])
    steps = [
        f'Source = Csv.Document(File.Contents(DataFolder & "{t["csv"]}"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),',
        "Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),",
        "Selected = Table.SelectColumns(Promoted, {" + ", ".join(f'"{s}"' for s in sources) + "}),",
    ]
    last = "Selected"
    if renames:
        steps.append("Renamed = Table.RenameColumns(Selected, {" + ", ".join(f'{{"{a}", "{b}"}}' for a, b in renames) + "}),")
        last = "Renamed"
    steps.append(f'Typed = Table.TransformColumnTypes({last}, {{{types}}}, "en-GB")')
    out = [f"{T}partition {q(t['name'])} = m", f"{T * 2}mode: import", f"{T * 2}source =", f"{T * 4}let"]
    out += [f"{T * 4}    {step}" for step in steps]
    out += [f"{T * 4}in", f"{T * 4}    Typed", ""]
    return out


def write_table(t: dict) -> None:
    lines = [f"/// {t['desc']}", f"table {q(t['name'])}", f"{T}lineageTag: {tag(t['name'])}", ""]
    for m in t["measures"]:
        lines += measure_lines(t["name"], m)
    for c in t["columns"]:
        lines += column_lines(t["name"], c)
    lines += partition_lines(t)
    (DEFINITION / "tables" / f"{t['name']}.tmdl").write_text("\n".join(lines) + "\n", encoding="utf-8")


SCOPE_TMDL = f"""/// The store list's scope for a signed-in SM: their own stores, or every pilot store when covering. Not security: a default view.
table Scope
{T}lineageTag: {tag('Scope')}

{T}column Scope
{T * 2}dataType: string
{T * 2}isDataTypeInferred
{T * 2}lineageTag: {tag('Scope', 'column', 'Scope')}
{T * 2}summarizeBy: none
{T * 2}sourceColumn: [Scope]
{T * 2}sortByColumn: 'Scope Order'

{T}column 'Scope Order'
{T * 2}dataType: int64
{T * 2}isDataTypeInferred
{T * 2}isHidden
{T * 2}lineageTag: {tag('Scope', 'column', 'Scope Order')}
{T * 2}summarizeBy: none
{T * 2}sourceColumn: [Scope Order]

{T}partition Scope = calculated
{T * 2}mode: import
{T * 2}source = DATATABLE ( "Scope", STRING, "Scope Order", INTEGER, {{ {{ "My stores", 1 }}, {{ "All pilot stores", 2 }} }} )
"""

STORE = table("Store", "Store.csv",
    "One row per pilot store with a call in the two-week window: owner SM, tier, expected range, top issue and last visit. Grain: store (LR code).",
    [
        col("LR Code", "StoreKey", desc="Store LR code: the key used by the journey plan, territories file and Client Availability model.", key=True),
        col("Store Name"), col("Badge"), col("Fascia", desc="Fascia as shown to reps, e.g. Bannerc."),
        col("WHS", desc="Yes for Bannerc, Bannerd and Bannerf (the WHS KPI's stores)."),
        col("Region"), col("RSM"),
        col("SM", desc="SM with the store's first call in the window (the route owner)."),
        col("SM Login", hidden=True, desc="Owner SM's login (field system email), used for the signed-in default view."),
        col("PFS Ref", "Pfs"), col("Store Tier"), col("Cooler Size"), col("Expected SKUs", kind="int", fmt="0"),
        col("Licensed"), col("Frequency"), col("Next Visit", kind="date", fmt="ddd d mmm"),
        col("Visits In Window", kind="int", fmt="0"),
        col("Route Sort", kind="int", hidden=True, fmt="0", desc="Visit date, SM number, then call order: the dropdown's order."),
        col("Route Label", sort_by="Route Sort", desc="Dropdown label: next visit day and store name."),
        col("Store Summary", "Summary"), col("Problems", kind="int", fmt="0"), col("Tier 1 Gaps", kind="int", fmt="0"),
        col("Top Issue", desc="The store's most important flag (Before you go in, line 1)."),
        col("Top Issue Severity", kind="int", fmt="0", hidden=True),
        col("Last Visit", kind="date", fmt="d mmm yyyy", desc="Latest completed Client call in field system."),
        col("Last Visit By"), col("Days Since Visit", kind="int", fmt="0"),
        col("Visit Note", hidden=True, desc="Store header line 1: next visit, call frequency and calls in the window."),
        col("Range Note", hidden=True, desc="Store header line 2: tier, cooler size and expected range size."),
        col("Scorecard Store", desc="'No (Bootcamp)' for Bootcamp stores, which the weekly scorecard leaves out."),
    ],
    [
        mea("Stores On Route", "COUNTROWS ( 'Store' )", fmt="0", desc="Stores in context."),
        mea("Stores With Tier 1 Gaps", "COALESCE ( CALCULATE ( COUNTROWS ( 'Store' ), KEEPFILTERS ( 'Store'[Tier 1 Gaps] > 0 ) ), 0 )",
            fmt="0", desc="Stores with at least one missing Tier 1 (must-stock) SKU at the last audit."),
        mea("Route Status", """VAR _stores = COALESCE ( [Stores On Route], 0 )
VAR _calls = [Calls On Route]
RETURN
    FORMAT ( _stores, "0" ) & IF ( _stores = 1, " store · ", " stores · " )
        & FORMAT ( _calls, "0" ) & IF ( _calls = 1, " call", " calls" )""", desc="Text, e.g. '41 stores · 84 calls'."),
        mea("Store Heading", "SELECTEDVALUE ( 'Store'[Store Name], \"Pick a store above\" ) & IF ( HASONEVALUE ( 'Store'[LR Code] ), \" (\" & SELECTEDVALUE ( 'Store'[LR Code] ) & \")\" )",
            desc="Store header: the picked store's name and LR code."),
        mea("Store Picked", "IF ( HASONEVALUE ( 'Store'[LR Code] ), 1, 0 )", fmt="0",
            desc="1 when exactly one store is in context. Each tile's line table is filtered to 1, so stores' lines never merge."),
        mea("Store Visit Note", "IF ( HASONEVALUE ( 'Store'[LR Code] ), SELECTEDVALUE ( 'Store'[SM] ) & \" · \" & SELECTEDVALUE ( 'Store'[Visit Note] ) )",
            desc="Store header line 1, e.g. \"Alex Archer · Next visit Fri 23 Oct · Weekly · 2 calls planned\"."),
        mea("Store Range Note", "SELECTEDVALUE ( 'Store'[Range Note] )", desc="Store header line 2, e.g. 'Tier 2 · 12ft cooler · 25 SKUs expected'."),
        mea("Viewer Login", "LOWER ( USERPRINCIPALNAME () )", desc="The signed-in user's login (UPN), lower case."),
        mea("Viewer SM", "LOOKUPVALUE ( 'SM Directory'[SM], 'SM Directory'[Login], [Viewer Login] )",
            desc="The signed-in user's SM name from the SM directory; blank for anyone who isn't a pilot SM."),
        mea("Store In Scope", """VAR _viewer = [Viewer SM]
VAR _scope = SELECTEDVALUE ( 'Scope'[Scope], "My stores" )
RETURN
    IF ( ISBLANK ( _viewer ) || _scope = "All pilot stores", 1, IF ( SELECTEDVALUE ( 'Store'[SM] ) = _viewer, 1, 0 ) )""",
            fmt="0", desc="1 when the store belongs in the dropdown: a signed-in SM sees their own stores unless they pick 'All pilot stores'; anyone else sees every pilot store. A default view, not security."),
    ])

ROUTE = table("Route", "Route.csv", "One row per planned call in the two-week window (journey plan P11). Grain: call.",
    [col("Store Key", "StoreKey", hidden=True), col("Visit Date", kind="date", fmt="ddd d mmm"), col("Frequency"),
     col("SM", desc="SM making the call."), col("Order In Day", kind="int", fmt="0")],
    [mea("Calls On Route", "COALESCE ( COUNTROWS ( 'Route' ), 0 )", fmt="0", desc="Planned calls in context.")])

BRIEF_LINE = table("Brief Line", "BriefLine.csv",
    "One row per line under a tile, written by the extract builder's fixed rules. Grain: store x tile x line.",
    [col("Store Key", "StoreKey", hidden=True), col("Section Order", kind="int", hidden=True),
     col("Line Order", kind="int", fmt="0", desc="Position under the tile; the table's first column shows a red dot when Severity is 2."),
     col("Line Text", "Text", desc="The line as written by the builder; nothing is calculated here."),
     col("Severity", kind="int", hidden=True), col("Rule", desc="The rule that wrote the line."),
     col("Link", hidden=False, category="WebUrl", desc="Photo of the install where the line is a POS placement; blank otherwise.")],
    [mea("Line Severity", "MAX ( 'Brief Line'[Severity] )", fmt="0", desc="2 = something to fix (red dot), 1 = worth knowing, 0 = fine."),
     mea("Line Colour", "IF ( [Line Severity] = 0, \"#A9B4C2\", \"#FFFFFF\" )", desc="Fine lines are muted; the rest are white.")])

TILE = table("Tile", "Tile.csv", "One row per store per tile: heading, headline, caption, severity and the store's tile order. Grain: store x tile.",
    [col("Store Key", "StoreKey", hidden=True), col("Section Order", kind="int", hidden=True), col("Title"),
     col("Headline", hidden=True), col("Caption", hidden=True), col("Severity", kind="int", hidden=True),
     col("Tile Order", kind="int", fmt="0", desc="The store's own tile order: Before you go in first, then red tiles, then the rest.")],
    [mea("Tile Headline", "SELECTEDVALUE ( 'Tile'[Headline] )", desc="Tile headline, e.g. '11 to fix'."),
     mea("Tile Caption", "SELECTEDVALUE ( 'Tile'[Caption] )", desc="Tile caption under the headline."),
     mea("Tile Severity", "IF ( [Store Picked] = 1, MAX ( 'Tile'[Severity] ) )", fmt="0",
         desc="2 turns the tile's left bar red. Blank unless exactly one store is picked.")])

SECTION = table("Section", "Section.csv", "One row per tile type, in the default display order.",
    [col("Section Order", kind="int", fmt="0", key=True), col("Section", sort_by="Section Order"), col("Title")])

BUILD_INFO = table("Build Info", "BuildInfo.csv", "One row describing the extract: data week, window, pilot group and build time. Utility table.",
    [col("Data Week"), col("Week End", kind="date", fmt="d mmm yyyy"), col("Plan Period"),
     col("Window Start", kind="date", fmt="d mmm yyyy"), col("Window End", kind="date", fmt="d mmm yyyy"),
     col("Built At", kind="datetime", fmt="d mmm yyyy hh:nn"), col("Pilot"), col("SMs", kind="int", fmt="0"),
     col("Stores", kind="int", fmt="0"), col("Calls", kind="int", fmt="0"), col("KPI Quarter"),
     col("Quarter Start", kind="date", fmt="d mmm yyyy"), col("Data As At Label", "Data As At", hidden=True),
     col("Data Note", hidden=True), col("Source Summary")],
    [mea("Data As At", "SELECTEDVALUE ( 'Build Info'[Data As At Label] )", desc="Data week and week end, e.g. 'W42 · to 18 Oct'."),
     mea("Route Window", "FORMAT ( MIN ( 'Build Info'[Window Start] ), \"d mmm\" ) & \" – \" & FORMAT ( MAX ( 'Build Info'[Window End] ), \"d mmm\" )",
         desc="The two-week window, e.g. '22 Oct – 4 Nov'."),
     mea("Route Subtitle", """VAR _viewer = [Viewer SM]
VAR _mine = NOT ISBLANK ( _viewer ) && SELECTEDVALUE ( 'Scope'[Scope], "My stores" ) = "My stores"
VAR _status =
    IF (
        _mine,
        CALCULATE ( [Route Status], REMOVEFILTERS ( 'Store' ), 'Store'[SM] = _viewer ),
        CALCULATE ( [Route Status], REMOVEFILTERS ( 'Store' ) )
    )
RETURN
    IF ( _mine, _viewer, FORMAT ( SELECTEDVALUE ( 'Build Info'[SMs] ), "0" ) & " pilot SMs" ) & " · " & [Route Window] & " · " & _status""",
         desc="Page subtitle: the signed-in SM's route (or the whole pilot), the window, stores and calls."),
     mea("Footer Note", "SELECTEDVALUE ( 'Build Info'[Data Note] )", desc="Data dates and build date behind every figure.")])

SM_DIRECTORY = table("SM Directory", "SMDirectory.csv",
    "One row per pilot SM: login (field system email) for the signed-in default view, route size and energy target.",
    [col("SM", key=True), col("field system Name"), col("Login", hidden=True), col("Login Status"),
     col("SM Number", kind="int", hidden=True), col("Stores", kind="int", fmt="0"), col("Calls", kind="int", fmt="0"),
     col("Energy Installs", kind="num", fmt="0"), col("Energy Target", kind="num", fmt="0")])

ROUTE_KPI = table("Route KPI", "RouteKPI.csv", "Each SM's route position against the bonus pass lines (scorecard stores only).",
    [col("SM"), col("KPI"), col("Found", kind="num", fmt="#,0"), col("Checked", kind="num", fmt="#,0"),
     col("Value", kind="num", fmt="0.0%"), col("Pass Line", kind="num", fmt="0.0%"), col("To Fix", kind="num", fmt="0")],
    [mea("Pilot Space Share", """DIVIDE (
    CALCULATE ( SUM ( 'Route KPI'[Found] ), 'Route KPI'[KPI] = "Space" ),
    CALCULATE ( SUM ( 'Route KPI'[Checked] ), 'Route KPI'[KPI] = "Space" )
)""", fmt="0.0%", desc="Client facings over total facings at the latest valid count, summed over the stores in context.")])

TRACKING = table("Tracking Baseline", "TrackingBaseline.csv",
    "Pilot baseline per SM: calls completed since 21 Sep 2026, Tier 1 against the line, gaps closed between audits, space and relays.",
    [col("SM"), col("Stores", kind="int", fmt="0"), col("Calls Planned", kind="int", fmt="0"), col("Calls Since"),
     col("Complete", kind="int", fmt="0"), col("Incomplete", kind="int", fmt="0"), col("Not Made", kind="int", fmt="0"),
     col("Completion", kind="num", fmt="0%"), col("Tier 1 Found", kind="int", fmt="0"), col("Tier 1 Checked", kind="int", fmt="0"),
     col("Tier 1", kind="num", fmt="0.0%"), col("Tier 1 To Fix", kind="num", fmt="0"), col("Gaps Closed", kind="int", fmt="0"),
     col("Gaps Still Open", kind="int", fmt="0"), col("Gap Closure", kind="num", fmt="0%"), col("Space", kind="num", fmt="0.0%"),
     col("Relays", kind="num", fmt="0"), col("WHS Stores", kind="int", fmt="0")],
    [mea("Pilot Stores", "SUM ( 'Tracking Baseline'[Stores] )", fmt="0", desc="Pilot stores (route owners) in context."),
     mea("Calls Planned In Window", "SUM ( 'Tracking Baseline'[Calls Planned] )", fmt="0", desc="Planned calls in the two-week window."),
     mea("Call Completion", """DIVIDE (
    SUM ( 'Tracking Baseline'[Complete] ),
    SUM ( 'Tracking Baseline'[Complete] ) + SUM ( 'Tracking Baseline'[Incomplete] ) + SUM ( 'Tracking Baseline'[Not Made] )
)""", fmt="0%", desc="Completed calls over scheduled calls since 21 Sep 2026."),
     mea("Tier 1 Share", "DIVIDE ( SUM ( 'Tracking Baseline'[Tier 1 Found] ), SUM ( 'Tracking Baseline'[Tier 1 Checked] ) )", fmt="0.0%",
         desc="Tier 1 found over checked at the latest audits (scorecard stores)."),
     mea("Gap Closure Rate", """DIVIDE (
    SUM ( 'Tracking Baseline'[Gaps Closed] ),
    SUM ( 'Tracking Baseline'[Gaps Closed] ) + SUM ( 'Tracking Baseline'[Gaps Still Open] )
)""", fmt="0%", desc="Gaps at each store's previous audit that were found at its latest audit."),
     mea("Outcomes Logged", """COALESCE (
    CALCULATE ( COUNTROWS ( 'Outcome Log' ), 'Outcome Log'[Outcome] <> "Looks wrong" ),
    0
)""", fmt="0", desc="Outcomes the reps recorded against brief lines (0 until the pilot runs)."),
     mea("Looks Wrong Reports", """COALESCE (
    CALCULATE ( COUNTROWS ( 'Outcome Log' ), 'Outcome Log'[Outcome] = "Looks wrong" ),
    0
)""", fmt="0", desc="Tiles a rep flagged with 'This looks wrong' (0 until the pilot runs)."),
     mea("Briefs Opened", """COALESCE (
    CALCULATE ( COUNTROWS ( 'Open Log' ), 'Open Log'[Resolved] = "store" ),
    0
)""", fmt="0", desc="Store briefs shown in the app or the agent, however they were asked for (0 until the pilot runs)."),
     mea("Questions Asked", """COALESCE (
    CALCULATE ( COUNTROWS ( 'Open Log' ), 'Open Log'[Source] IN { "ask", "agent" } ),
    0
)""", fmt="0", desc="Questions typed or spoken in the app's ask box or to the agent."),
     mea("Answered Straight Away", """DIVIDE (
    CALCULATE (
        COUNTROWS ( 'Open Log' ),
        'Open Log'[Source] IN { "ask", "agent" },
        'Open Log'[Resolved] IN { "store", "route", "help", "scorecard", "next", "gaps" }
    ),
    [Questions Asked]
)""", fmt="0%", desc="Questions that went straight to an answer: one store, the calls, the scorecard, the next call, the stores with gaps or help (not 'which store?' or 'couldn't match')."),
     mea("Not Understood", """DIVIDE (
    CALCULATE ( COUNTROWS ( 'Open Log' ), 'Open Log'[Source] IN { "ask", "agent" }, 'Open Log'[Resolved] = "none" ),
    [Questions Asked]
)""", fmt="0%", desc="Questions that matched no pilot store and no question: words to add to the word map or aliases.")])

SIGNED_PCT = "+0.0%;-0.0%;0.0%"


def by_group(measure_name: str, group: str) -> str:
    return f"CALCULATE ( [{measure_name}], 'Tracking Weekly'[Group] = \"{group}\" )"


TRACKING_WEEKLY = table("Tracking Weekly", "TrackingWeekly.csv",
    "Pilot against the comparison group (the other Impulse SMs), on the stores and Tier 1 SKUs of the baseline frozen in "
    "config/baseline: one row per SM per build. Scorecard rules; a store is matched on the store, whoever owns it now.",
    [col("Group"), col("SM"), col("RSM"), col("Stores", kind="int", fmt="0"), col("Baseline Week"),
     col("Baseline Found", kind="num", fmt="#,0"), col("Baseline Checked", kind="num", fmt="#,0"),
     col("Baseline Tier 1", kind="num", fmt="0.0%"), col("Week"), col("Found", kind="num", fmt="#,0"),
     col("Checked", kind="num", fmt="#,0"), col("Tier 1", kind="num", fmt="0.0%"), col("Change", kind="num", fmt=SIGNED_PCT),
     col("Baseline Gaps", kind="int", fmt="#,0"), col("Gaps Rechecked", kind="int", fmt="#,0"),
     col("Gaps Closed", kind="int", fmt="#,0"), col("Gap Closure", kind="num", fmt="0%"), col("Calls Since"),
     col("Calls", kind="int", fmt="#,0"), col("Complete", kind="int", fmt="#,0"), col("Incomplete", kind="int", fmt="#,0"),
     col("Not Made", kind="int", fmt="#,0"), col("Completion", kind="num", fmt="0%")],
    [mea("Tier 1 Then", "DIVIDE ( SUM ( 'Tracking Weekly'[Baseline Found] ), SUM ( 'Tracking Weekly'[Baseline Checked] ) )",
         fmt="0.0%", desc="Tier 1 found over checked on the baseline stores when the baseline was frozen."),
     mea("Tier 1 Now", "DIVIDE ( SUM ( 'Tracking Weekly'[Found] ), SUM ( 'Tracking Weekly'[Checked] ) )", fmt="0.0%",
         desc="Tier 1 found over checked on the same stores and SKUs this week."),
     mea("Tier 1 Change", "[Tier 1 Now] - [Tier 1 Then]", fmt=SIGNED_PCT, desc="Tier 1 now minus Tier 1 at the baseline."),
     mea("Baseline Gaps Closed", "DIVIDE ( SUM ( 'Tracking Weekly'[Gaps Closed] ), SUM ( 'Tracking Weekly'[Gaps Rechecked] ) )",
         fmt="0%", desc="Tier 1 gaps at the baseline that were in stock when the store was next audited."),
     mea("Calls Completed", "DIVIDE ( SUM ( 'Tracking Weekly'[Complete] ), SUM ( 'Tracking Weekly'[Calls] ) )", fmt="0%",
         desc="Completed calls over scheduled calls at the baseline stores since the freeze."),
     mea("Pilot Tier 1 Change", by_group("Tier 1 Change", "Pilot"), fmt=SIGNED_PCT, desc="The pilot's Tier 1 change."),
     mea("Comparison Tier 1 Change", by_group("Tier 1 Change", "Comparison"), fmt=SIGNED_PCT,
         desc="The comparison group's Tier 1 change."),
     mea("Pilot Lead", "[Pilot Tier 1 Change] - [Comparison Tier 1 Change]", fmt=SIGNED_PCT,
         desc="How much more the pilot's Tier 1 moved than the comparison group's since the baseline (difference in differences)."),
     mea("Pilot Gaps Closed", by_group("Baseline Gaps Closed", "Pilot"), fmt="0%", desc="Baseline gaps closed, pilot."),
     mea("Comparison Gaps Closed", by_group("Baseline Gaps Closed", "Comparison"), fmt="0%",
         desc="Baseline gaps closed, comparison group.")])

KPI_DICTIONARY = table("KPI Dictionary", "KPIDictionary.csv", "The master KPI set: bonus parts from kpi_rules.csv plus the pilot's own measures.",
    [col("Order", kind="int", hidden=True, fmt="0"), col("KPI", sort_by="Order"), col("Part Code"), col("Bonus"),
     col("Definition"), col("Formula"), col("Grain"), col("Pass Line"), col("Source"), col("As At"), col("Shown In")])

OUTCOME_LOG = table("Outcome Log", "OutcomeLog.csv", "Outcomes recorded by reps in the app (export of the SharePoint list; empty until the pilot runs).",
    [col("Logged At", kind="datetime", fmt="d mmm yyyy hh:nn"), col("Login", hidden=True), col("SM"),
     col("Store Key", "StoreKey", hidden=True), col("Store Name"), col("Visit Date", kind="date", fmt="d mmm yyyy"),
     col("Section"), col("Rule"), col("Line Text"), col("Outcome"), col("Agreed By", kind="date", fmt="d mmm yyyy"),
     col("Note"), col("Build")])

OPEN_LOG = table("Open Log", "OpenLog.csv", "Every question, store pick and chip in the app and the agent, with what it resolved to (export of the 'Rep Brief Asks' list; empty until the pilot runs). Not related to Store: a question that matched no store has no store key, and a relationship would add a (Blank) store to the store list.",
    [col("Opened At", kind="datetime", fmt="d mmm yyyy hh:nn"), col("Login", hidden=True), col("SM"),
     col("Store Key", "StoreKey", hidden=True), col("Source"), col("Query"), col("Resolved"), col("Build")])

TABLES = [STORE, ROUTE, BRIEF_LINE, TILE, SECTION, BUILD_INFO, SM_DIRECTORY, ROUTE_KPI, TRACKING, TRACKING_WEEKLY, KPI_DICTIONARY,
          OUTCOME_LOG, OPEN_LOG]
RELATIONSHIPS = [
    ("Route to Store", "Route", "Store Key", "Store", "LR Code"),
    ("Brief Line to Store", "Brief Line", "Store Key", "Store", "LR Code"),
    ("Brief Line to Section", "Brief Line", "Section Order", "Section", "Section Order"),
    ("Tile to Store", "Tile", "Store Key", "Store", "LR Code"),
    ("Tile to Section", "Tile", "Section Order", "Section", "Section Order"),
    ("Route to Date", "Route", "Visit Date", "Date", "Date"),
    ("Store to SM Directory", "Store", "SM", "SM Directory", "SM"),
    ("Route KPI to SM Directory", "Route KPI", "SM", "SM Directory", "SM"),
    ("Tracking Baseline to SM Directory", "Tracking Baseline", "SM", "SM Directory", "SM"),
    ("Outcome Log to Store", "Outcome Log", "Store Key", "Store", "LR Code"),
]


def main() -> int:
    for t in TABLES:
        write_table(t)
    (DEFINITION / "tables" / "Scope.tmdl").write_text(SCOPE_TMDL, encoding="utf-8")
    # Power BI Desktop adds hidden date tables to every date column when auto date/time is on (and saves them into the
    # project). The model has its own Date table, so they are switched off and removed.
    for path in [*(DEFINITION / "tables").glob("LocalDateTable_*.tmdl"), *(DEFINITION / "tables").glob("DateTableTemplate_*.tmdl")]:
        path.unlink()
    rel = []
    for name, from_table, from_col, to_table, to_col in RELATIONSHIPS:
        rel += [f"relationship {q(name)}", f"{T}fromColumn: {q(from_table)}.{q(from_col)}",
                f"{T}toColumn: {q(to_table)}.{q(to_col)}", ""]
    (DEFINITION / "relationships.tmdl").write_text("\n".join(rel), encoding="utf-8")
    names = [t["name"] for t in TABLES[:6]] + ["Date"] + [t["name"] for t in TABLES[6:]] + ["Scope"]
    model = (DEFINITION / "model.tmdl").read_text(encoding="utf-8")
    head = model.split("\nref table ")[0].rstrip("\n")
    head = head.replace("one SM's next two weeks of calls", "the pilot SMs' next two weeks of calls")
    head = re.sub(r"Static W\d+ extract", "Static weekly extract", head)
    head = re.sub(r"annotation __PBI_TimeIntelligenceEnabled = \d", "annotation __PBI_TimeIntelligenceEnabled = 0", head)
    query_order = json.dumps([n for n in names if n != "Scope"] + ["DataFolder"], separators=(",", ":"))
    head = re.sub(r"annotation PBI_QueryOrder = \[.*\]", lambda _: f"annotation PBI_QueryOrder = {query_order}", head)
    body = "\n".join(f"ref table {q(n)}" for n in names)
    (DEFINITION / "model.tmdl").write_text(f"{head}\n\n{body}\n\nref cultureInfo en-GB\n\n", encoding="utf-8")
    print(f"Wrote {len(TABLES) + 1} tables and {len(RELATIONSHIPS)} relationships")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
