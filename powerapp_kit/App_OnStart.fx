Set(varLoaded, false);
    Set(varCoreFile, RepBriefFile.Run("open-" & Substitute(Substitute(Lower(User().Email), "@", "-"), ".", "-")));
    If(varCoreFile.status <> "ok", Set(varCoreFile, RepBriefFile.Run("core")));
    If(varCoreFile.status <> "ok", Notify("Couldn't load this week's brief (" & varCoreFile.status & "). Close the app and open it again.", NotificationType.Error));
    Set(varData, ParseJSON(varCoreFile.data));
    Set(colStores, ForAll(Table(varData.stores) As s, {Key: Text(s.Value.k), Name: Text(s.Value.n), NameH: Text(s.Value.nh), SM: Text(s.Value.sm), RouteSort: Value(s.Value.rs), Chains: Text(s.Value.ch), NextVisit: Text(s.Value.nv), Label: Text(s.Value.lb), TopIssue: Text(s.Value.ti), TopSev: Value(s.Value.tv), Gaps: Value(s.Value.g), GapNote: Text(s.Value.gn), About: Text(s.Value.ab)}));
    Set(colAliases, ForAll(Table(varData.aliases) As a, {Alias: Text(a.Value.a), Key: Text(a.Value.k), Kind: Value(a.Value.n), Rank: Value(a.Value.rk)}));
    Set(colIntents, ForAll(Table(varData.intents) As i, {Phrase: Text(i.Value.m), Section: Text(i.Value.s), Rank: Value(i.Value.rk)}));
    Set(colWordMap, ForAll(Table(varData.wordMap) As w, {Heard: Text(w.Value.h), Meant: Text(w.Value.m)}));
    Set(colAllowed, ForAll(Table(varData.allowed) As w, {Word: Text(w.Value)}));
    Set(colNoStore, ForAll(Table(varData.rules.noStore) As r, {Section: Text(r.Value.s), Status: Text(r.Value.st), StoreSection: Text(r.Value.ss)}));
    Set(colFallback, ForAll(Table(varData.rules.fallback) As r, {Section: Text(r.Value.s), Status: Text(r.Value.st)}));
    Set(colDayWords, ForAll(Table(varData.rules.dayWords) As r, {Word: Text(r.Value.w), Ord: Value(r.Value.o)}));
    Set(colChains, ForAll(Table(varData.rules.chains) As r, {Word: Text(r.Value.w), Display: Text(r.Value.d), Ord: Value(r.Value.o)}));
    Set(colPick, ForAll(Table(varData.rules.pick) As r, {Word: Text(r.Value.w), N: Value(r.Value.n)}));
    Set(colPickFill, ForAll(Table(varData.rules.pickFiller) As r, {Word: Text(r.Value)}));
    Set(colTexts, ForAll(Table(varData.texts) As r, {K: Text(r.Value.k), T: Text(r.Value.t)}));
    Set(colHtml, ForAll(Table(varData.html) As r, {K: Text(r.Value.k), T: Text(r.Value.t)}));
    Set(colSections, ForAll(Table(varData.sections) As r, {Section: Text(r.Value.s), Title: Text(r.Value.t)}));
    Set(colSMs, ForAll(Table(varData.sms) As r, {SM: Text(r.Value.sm), Login: Text(r.Value.login), Stores: Value(r.Value.stores), Covering: Text(r.Value.covering), File: Text(r.Value.file)}));
    Set(colRoute, ForAll(Table(varData.route) As r, {SM: Text(r.Value.sm), DNum: Value(Substitute(Text(r.Value.d), "-", "")), Order: Value(r.Value.o), Key: Text(r.Value.k), Gaps: Value(r.Value.g), Seq: Value(Substitute(Text(r.Value.d), "-", "")) * 1000 + Value(r.Value.o)}));
    Set(colOutcomes, ForAll(Table(varData.rules.outcomes) As r, {Value: Text(r.Value)}));
    Set(varBuild, {BuiltAt: Text(varData.build.builtAt), WindowStart: Text(varData.build.windowStart), WindowEnd: Text(varData.build.windowEnd), DataWeek: Text(varData.build.dataWeek), DataNote: Text(varData.build.dataNote)});
    Set(varDataNoteH, Substitute(Substitute(Substitute(varBuild.DataNote, "&", "&amp;"), "<", "&lt;"), ">", "&gt;"));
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
    If(!IsBlank(Text(varData.own.file)), Collect(colTiles, ForAll(Table(varData.own.tiles) As t, {Key: Text(t.Value.k), Section: Text(t.Value.s), Ord: Value(t.Value.o), H: Text(t.Value.h), C: Text(t.Value.c), V: Value(t.Value.v), L: Text(t.Value.l)}));
Collect(colLog, ForAll(Table(varData.own.log) As g, {Key: Text(g.Value.k), Section: Text(g.Value.s), Rule: Text(g.Value.r), LineText: Text(g.Value.t)}));
Collect(colLoaded, {File: Text(varData.own.file)}));
    With(
    {lf: LookUp(colSMs, SM = varViewerSM).File},
    If(
        !IsBlank(lf) && IsBlank(LookUp(colLoaded, File = lf)),
        With(
            {ld: RepBriefFile.Run(lf)},
            If(
                ld.status = "ok",
                With(
                    {lj: ParseJSON(ld.data)},
                    Collect(colTiles, ForAll(Table(lj.tiles) As t, {Key: Text(t.Value.k), Section: Text(t.Value.s), Ord: Value(t.Value.o), H: Text(t.Value.h), C: Text(t.Value.c), V: Value(t.Value.v), L: Text(t.Value.l)}));
Collect(colLog, ForAll(Table(lj.log) As g, {Key: Text(g.Value.k), Section: Text(g.Value.s), Rule: Text(g.Value.r), LineText: Text(g.Value.t)}));
Collect(colLoaded, {File: lf})
                ),
                Notify("Couldn't load these stores' briefs (" & ld.status & "). Try again in a minute.", NotificationType.Error)
            )
        )
    )
);
    Clear(colThread);
    Set(varX, 0);
    With(
        {od: Coalesce(If(CountRows(Filter(colRoute, SM = varViewerSM && DNum = varTodayNum)) > 0, varTodayNum, Min(Filter(colRoute, SM = varViewerSM && DNum > varTodayNum), DNum)), 0)},
        With(
            {oc: Sort(Filter(colRoute, SM = varViewerSM && DNum = od), Order)},
            Collect(colThread, {
                X: 0, N: 1, Who: "app", Key: "", Sec: "", Chips: "",
                Html: "<div style='background:#121821;border-radius:20px;padding:16px 20px;color:#FFFFFF;font-family:Segoe UI;font-size:24px'>" & If(
                    IsBlank(varViewerSM),
                    "<div style='font-weight:600'>Hi</div><div>You're not in the SM directory, so you see all " & CountRows(colStores) & " pilot stores. Ask about any store, or pick one above.</div>",
                    "<div style='font-weight:600'>Hi " & First(Split(varViewerSM, " ")).Value & "</div><div>" &
                    If(od = 0, "No calls planned in the next two weeks.", If(od = varTodayNum, Text(Date(RoundDown(od / 10000, 0), Mod(RoundDown(od / 100, 0), 100), Mod(od, 100)), "ddd d mmm", "en-GB") & ": " & CountRows(oc) & If(CountRows(oc) = 1, " call", " calls") & " planned.", "No calls today. Next: " & Text(Date(RoundDown(od / 10000, 0), Mod(RoundDown(od / 100, 0), 100), Mod(od, 100)), "ddd d mmm", "en-GB") & ", " & CountRows(oc) & If(CountRows(oc) = 1, " call.", " calls."))) & "</div>" &
                    If(CountRows(oc) > 0, "<div style='margin-top:10px'>First call: <b>" & LookUp(colStores, Key = First(oc).Key).NameH & " (" & First(oc).Key & ")</b></div><div style='color:#A9B4C2'>" & LookUp(colStores, Key = First(oc).Key).TopIssue & "</div>", "")
                ) & "</div>"
            });
            Collect(colThread, {
                X: 0, N: 2, Who: "chips", Key: "", Sec: "", Html: "",
                Chips: If(CountRows(oc) > 0, "Open " & LookUp(colStores, Key = First(oc).Key).Name & "¤" & First(oc).Key & " " & LookUp(colTexts, K = "ask|Brief", T) & "¦", "") &
                    If(IsBlank(varViewerSM), "", "Today's calls¤my calls today¦My scorecard¤my scorecard¦Stores with gaps¤stores with gaps¦") & "Help¤help"
            })
        )
    );
    Set(varLoaded, true)
