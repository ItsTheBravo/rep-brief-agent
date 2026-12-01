# Rep Brief: Power App (v3.1, a conversation on the phone)

A rep opens the app and types or dictates "I'm at Bannerc Lusk, what's missing?". The answer is that store's Missing
SKUs card, word for word as the agent and the Power BI report give it. The app uses no AI:

- **Replies.** Every reply is written in advance by `tools/agent_replies.py`.
- **Lookup.** The lookup that picks the reply is `tools/store_lookup.py`, rewritten in Power Fx step for step by
  `tools/build_app_screen.py`.
- **No server calls per question.** The app loads the rep's part of the week once when it opens (another SM's stores the
  first time one of them is opened) and answers on the phone.

The screen reads like a chat:

- **Layout.** The ask box is at the bottom and the newest exchange is at the top.
- **Openers.** A greeting names today's first call. A store picker lists the next two weeks' calls.
- **Context.** A "Talking about" pill keeps follow-ups such as "what's missing?" on the open store.
- **Answers.** Each reply comes as cards (Before you go in, Priorities, KPIs, Distribution, Missing SKUs and so on), with
  chips under it for the next question.
- **Feedback.** **Log outcomes** records Fixed, Agreed (with a date), Refused, Wholesaler out of stock or Not now against
  each line. **This looks wrong** reports a reply for checking.

> **Status:** deployed in the production environment for a pilot group of field sales managers.

## 0. What's deployed, and how it was checked

| Part | Where | Made by |
|---|---|---|
| App **Rep Brief** (phone layout) | Power Apps, Company (default). Play link: `app.play_url` in `config/tenant.json` | Studio, section 5 |
| Flow **RepBriefFile** | Power Automate, owner's flows. Returns one of the files in `data/app` by name, read through the owner's OneDrive connection; refuses any other name | `py tools\deploy_app.py file-flow` |
| Lists **Rep Brief Outcomes**, **Rep Brief Asks** | SharePoint site **BI Team**. Only owners can read them until go-live | `py tools\deploy_app.py lists`, then `permissions` |
| Flow **RepBriefData** | Power Automate. Returns `data/app_data.json`; kept only for the v3.0 fallback (section 9) | `py tools\deploy_app.py data-flow` |
| Flow **RepBriefAsk** | Power Automate. Kept only for the v2 fallback (section 9) | `py tools\deploy_app.py flow` |

**Checks on 29 Oct 2026, on the published app (v3.1):**

- **Self-test.** In the app: **Help**, then **Run the self-test**, then the panel's **Run the self-test** button.
  - It runs every golden phrase through the app's own formulas.
  - It also runs every next-store, stores-with-gaps and day-word case that Python worked out (`tools/build_app_data.py`).
  - Result: "All 1115 cases pass (871 golden phrases)", in 5.7 seconds including loading the cases.
- **`py tools\deploy_app.py check`.** It compares the published app with the generated kit:
  - App.OnStart;
  - every control and formula;
  - the store picker's hidden search rule;
  - what the app is bound to (RepBriefFile and the two lists), with nothing left over from v2 or v3.0;
  - App Checker's findings saved in the package (none).

  It then runs `data-check`. Result: "the published app matches the generated kit". RepBriefFile returned all 23 files
  in `data/app` byte for byte, refused `../app_data` unread (`bad-name`) and reported `no-such-file` as `missing`.
- **In the player** (owner, outside the SM directory):

  | Action | What happened |
  |---|---|
  | Open the app | The greeting in 3.6 to 5.7 seconds (the first open after a publish reloads once for the new version) |
  | Card link `&store=LR1621` (an SM's store, so their tiles load too) | Bannerc Lusk's full brief in 6.7 seconds |
  | **Viewing as** Alex Archer | "Hi Alex", his 8 calls on Thu 29 Oct, first call Bannerc Sutton (LR1773); figures as in `data/brief.json` |
  | Another SM's tiles (View as Orla, Sam, Otto, Dana) | Each loaded in 1.6 to 2.0 seconds |
  | **Log outcomes**, Save with nothing chosen | A warning; nothing written |
  | **Log outcomes**, Not now on one line, Save | One row in *Rep Brief Outcomes*, logged as the owner (SM blank), not as Alex |
- **Checks on 27 Oct 2026, still valid** (at phone size): "my calls tomorrow" says calls are listed per SM; "I'm in Bannern
  Rush, what is my distribution" gives a choice of Bannerc Rush and Bannerq Rush, not a guess (headed "There's no Bannern in
  Rush on your list" once the 7 Nov 2026 kit is published); the picker finds the four
  Lusk stores; `&store=lr5336` opens Bannerc Rush and an unknown code opens nothing; *Rep Brief Asks* gets one row per
  action, with Source `ask`, `chip`, `picker` or `card`.

**Found while rebuilding, and fixed:**

| Problem | Cause | Fix |
|---|---|---|
| A morning-card link opened nothing in the published app, although it worked in Studio | The published app runs App.OnStart without holding the screen, so the screen's OnVisible ran before the week's data had loaded | A hidden timer, `tmrLink`, starts once the data has loaded and opens the store (`tests/test_app_screen.py`) |
| The store picker listed blank rows, and its search found nothing | A pasted picker keeps Studio's sample search rule, `Search(ComboBoxSample, …)`, until its DisplayFields is edited in Studio | Section 5, step 6. `deploy_app.py check` reads the hidden rule and names the problem |
| Nothing loaded in Studio's preview | Preview doesn't run the start screen's OnVisible | The load is in App.OnStart (Studio: **App**, **…**, **Run OnStart**) |
| Paste errors | A classic Button has no AccessibleLabel; panels need a Variant; an IfError fallback must match its type | The generator writes only what Studio accepts |
| A blank value and "" compared as different | In Power Fx, blank isn't equal to "" | IsBlank everywhere; `varViewerSM` is "" when the login isn't an SM |
| Text too small on a phone | Phone apps are laid out 640 wide, then shrunk to fit | Sizes ×1.6 (card text 24 px) |
| Chips overlapped long replies | A flexible gallery can't place a control under one that sizes itself to its content | Chips are their own rows in the thread |
| The newest answer was off screen | A gallery doesn't scroll to its last item | The newest exchange comes first, and the thread scrolls back to the top after each answer |
| App Checker: 40 findings (27 Oct package) | Labels and galleries out of the tab order, labels with no focus border, an unlabelled gallery, 17 read-only tables collected with ClearCollect, a list write inside ForAll, the run button with TabIndex -1 | v3.1: labels and galleries in the tab order with a 2 px focus border; the suggestions gallery labelled; read-only tables held in variables (`Set`); outcomes saved with one Collect; the run button hidden (`Select` still runs a hidden button). `check` reports any finding that comes back |
| Opening took two calls for an SM | v3.1 first loaded core, then the SM's tiles; each call took 1.6 to 2.0 seconds whatever the file's size | Each SM (and owner) has an `open-<login>` file: core plus their own tiles, in one call |
| A re-paste changed three containers' BorderColor | After a paste the three containers stay selected. `cmbStore` wasn't visible in the collapsed tree, so the DisplayFields change went into whatever was selected | Select `cmbStore` with the Tree view's search box and check the breadcrumb ends in `cmbStore` before changing anything (section 5, step 6) |

**Consent prompt.** Every publish asks once for SharePoint access ("Allow Rep Brief to access your data?") the next time
the app opens. Each SM sees the same prompt the first time they open it.

**Before sharing with the SMs.** Each step needs approval first:

1. `py tools\deploy_app.py grant-sms` shows who would get access. Add `--apply` to give the pilot SMs Contribute on the
   two lists; each SM sees only their own rows. For a one-SM test, add `--only <login>` to give just that SM access.
2. Share the app with each SM as User, not Co-owner.

The SMs need no access to the data files, because RepBriefFile reads them through the owner's OneDrive connection. No
SM account has opened the app yet; the one-SM test (Alex Archer) checks this.

## 1. How it fits together

```text
Weekly build ─► data/app/*.json (tools/build_app_data.py) ─► OneDrive syncs them in place (same file IDs)
App opens ─► App.OnStart: RepBriefFile.Run(the user's open file, else "core") ─► ParseJSON ─► tables ─► greeting
Rep asks, taps a chip, picks a store, or opens a card link
   └─► btnRun: the generated lookup (resolve) ─► that SM's tiles if not yet loaded (RepBriefFile.Run("tiles-<sm>"))
       ─► fixed reply and cards ─► thread ─► one row in Rep Brief Asks
Log outcomes, This looks wrong ─► rows in Rep Brief Outcomes (all chosen lines in one request)
Run the self-test ─► RepBriefFile.Run("tests") ─► every case through the app's own formulas
```

**What `data/app` holds** (`KEYS` in `tools/build_app_data.py` lists the short keys):

- `core.json`: the lookup tables (store aliases, question phrases, the word map, allowed words and day words, each with
  one rank number that sorts the same way as Python's tuples), every fixed reply text, each SM's calls and scorecard
  lines, each store's summary line, and the app's owners;
- `tiles-<sm>.json`, one per SM: that SM's stores' cards, as ready-made HTML with the store names escaped, and the lines a
  rep can log an outcome against;
- `open-<login>.json`, one per SM and owner: core plus, for an SM, their own `tiles-<sm>` content under `own`. The app
  asks for `"open-" & Substitute(Substitute(Lower(User().Email), "@", "-"), ".", "-")`;
- `tests.json`: the self-test cases.

`data/app_data.json` holds the same data in one file, for the v3.0 fallback.

**Own stores.** The app matches `User().Email` against the SM directory in the data. This is a convenience, not
security:

- an SM can switch the **My stores** picker to **All pilot stores**;
- anyone outside the directory sees all pilot stores.

The lists are protected by SharePoint permissions instead (section 3).

**View as.** The owners listed in `config/tenant.json` (`app.owners`) see a **Viewing as** picker. Choosing an SM shows
the app as that SM sees it: their greeting, **My stores** and their stores' cards. Questions and outcomes are still
logged as the signed-in owner.

## 2. Before you start

- **Licences.** The app uses standard connectors only (OneDrive for Business, SharePoint), so Microsoft 365 licences are
  enough.
- **The week's build.** The weekly build must have run: `data/brief.json`, then `agent_kit/golden_phrases.csv`
  (`tools/build_golden_set.py`), then the files in `data/app` (`tools/build_app_data.py`).
- **No Copilot control.** The app doesn't use one: it would write its own words.

## 3. SharePoint lists

`py tools\deploy_app.py lists` creates both lists on the shared team site (`app.site` in `config/tenant.json`).

- **Columns.** The column names match `config/OutcomeLog.template.csv` and `config/OpenLog.template.csv`, so
  `py tools\deploy_app.py export-logs` drops straight into the Power BI model.
- **Permissions.** `py tools\deploy_app.py permissions` stops both lists inheriting the site's permissions. Only the BI
  Team owners and the product owner can then read them. Anyone given access later sees only their own rows.

**Rep Brief Outcomes**

| Column | Type |
|---|---|
| Title (built in) | Single line of text |
| Logged At | Date and time |
| Login, SM, StoreKey, Store Name, Section, Rule, Outcome, Build | Single line of text |
| Visit Date, Agreed By | Date only |
| Line Text, Note | Multiple lines of text (plain) |

**Rep Brief Asks**

| Column | Type |
|---|---|
| Title (built in) | Single line of text |
| Opened At | Date and time |
| Login, SM, StoreKey, Source, Resolved, Build | Single line of text |
| Query | Multiple lines of text (plain) |

## 4. The flow RepBriefFile

`py tools\deploy_app.py file-flow` creates this flow, or updates it in place, and saves its id as `app.file_flow_id` in
`config/tenant.json`. To build it by hand instead, create an **Instant cloud flow** named **RepBriefFile**:

1. **Trigger:** When Power Apps calls a flow (V2), with one required text input, `name`. The app passes it by position:
   `RepBriefFile.Run("core")`.
2. **Condition** (`Is_it_a_plain_file_name`): `name` is 1 to 64 characters and contains none of `.` `/` `\` `:` `%`.
   - **If yes.** OneDrive for Business, **Get file content using path**: the `data/app` folder beside the synced agent
     workbook's folder (one level up, then `data/app/`), then `name`, then `.json`; Infer content type: No. Then
     **Respond to a Power App or flow** with two text outputs, `status` = `ok` and `data` =
     `base64ToString(body('Get_the_file')?['$content'])`. A second response, set to run after the file step has failed
     or timed out, sends `status` = `missing` and an empty `data`.
   - **If no.** Respond with `status` = `bad-name` and an empty `data`. Nothing is read.
3. Every response has the same two outputs, so the app can always read `.status` before it parses `.data`.

`py tools\deploy_app.py data-check` calls the flow as the app does, for every file in `data/app`, and compares each
result byte for byte; it also checks `../app_data` comes back `bad-name` and a missing file `missing`.

**RepBriefData** (v3.0 only) is the earlier one-file flow: no inputs; it returns `data/app_data.json`.
`py tools\deploy_app.py data-flow` keeps it, and `data-check` still checks it.

## 5. Build or rebuild the app

1. **New app only.**
   - Create a **Blank canvas app**, phone layout, named **Rep Brief**.
   - Rename Screen1 **scrRepBrief**.
   - Set its Fill to `ColorValue("#0B0F14")`.
   - Add the two lists (**Data**, **Add data**, **SharePoint**).
   - Add **RepBriefFile** (**Power Automate** pane, **Add flow**). On a rebuild from v3.0, remove **RepBriefData** from
     the app in the same pane (**…**, **Remove from app**); the flow itself stays for the v3.0 fallback.
2. **Generate the kit.** `py tools\build_app_screen.py` writes `powerapp_kit/RepBrief_App.pa.yaml` and
   `powerapp_kit/App_OnStart.fx`.
3. **OnStart.**
   - Select **App** and set **OnStart** to the contents of `App_OnStart.fx`.
   - Then choose **App**, **…**, **Run OnStart**. Studio's preview doesn't run it by itself.
4. **Remove the old containers (rebuild only).** Delete `conApp`, `conLog` and `conTest`.
5. **Paste.**
   - Copy everything in `RepBrief_App.pa.yaml` below the comment lines.
   - In the Tree view, select **scrRepBrief** and press **Ctrl+V**. The right-click **Paste** can fail without saying so.
   - You get three containers:
     - `conApp`, the conversation;
     - `conLog`, the outcome panel, hidden until used;
     - `conTest`, the self-test panel, hidden until used.
   - Check there's no `conApp_1`: a second paste adds copies.
6. **The store picker.** Type `cmbStore` in the Tree view's search box and select it there; check the breadcrumb at the
   bottom ends in `cmbStore`. Open **DisplayFields**, change it to `["Name"]`, then back to `["Label"]`.
   - **Why.** Until DisplayFields is edited in Studio, a pasted picker keeps Studio's sample search rule. It then lists
     blank rows and finds nothing.
   - **Why the search box.** After a paste the three containers stay selected, and `cmbStore` isn't in a collapsed
     tree. Changing a property then changes it on whatever is selected (on 29 Oct 2026 that set the containers'
     BorderColor to `["Label"]`, and the paste had to be redone).
7. **OnVisible.** Make sure the screen's **OnVisible** is empty. v2 used it; v3 opens card links with `tmrLink`.
8. **Publish.** In **Settings**, then **Display**, lock the orientation to portrait. Save, then **Publish**.
9. **Check.**
   - Recheck App Checker (the stethoscope on the right): every category should be empty.
   - Open the app and run the self-test (section 0). It must say "All N cases pass".
   - Run `py tools\deploy_app.py check`. It must say the published app matches the generated kit.
   - The player can keep the old version until you choose **Refresh** on its "old version" banner.

**Changing the app later.**

1. Change `tools/build_app_screen.py`; never edit the YAML by hand.
2. Run it, then `py -m pytest tests -q`.
3. Repeat steps 3 to 9. If only a few formulas changed, you can instead set just those properties from the kit (select
   the control through the Tree view's search box, pick the property, paste the formula), then run OnStart, save and
   publish; `check` then confirms the whole app matches.

`check` lists any formula in the app that no longer matches the kit. That includes one Studio has quietly replaced with
a number.

## 6. What the formulas do (for whoever maintains it)

- **App.OnStart.**
  - Loads the week once with `RepBriefFile.Run(...)`: the signed-in user's open file, or `core` if they have none. A
    failed load says so (Notify) instead of opening empty.
  - Builds the read-only tables (`colStores`, `colAliases`, `colIntents`, `colRoute` and others) as variables with
    `Set`, as App Checker asks; the tables that change during a session (`colThread`, `colTiles`, `colLog`, `colLoaded`,
    `colFails`, `colLogLines`) stay collections.
  - Works out who is signed in (`varSignedInSM`), who is being viewed (`varViewerSM`, the same unless an owner uses
    **Viewing as**) and whether they are an owner (`varIsOwner`).
  - Collects an SM's own tiles from the open file, or loads them (`load_fx`) if they didn't come with it.
  - Adds the greeting and its chips to the thread.
  - Sets `varLoaded` last.
- **Asking (`btnRun`, hidden).** The ask box, the chips, the picker and the card link set `varQ`, `varQLabel` and
  `varSrc`, then select `btnRun`, which:
  1. resolves `varQ` with the generated lookup (`resolve_fx`): a store, a pick from the list just shown ("2", the list
     in `varLastCands` and its question in `varLastSec`), a list of candidates, a chain that isn't in that town
     (`otherchain`: the viewer's own stores there to pick from; `nochain`: none of theirs there), a route-level answer
     (route, next store, stores with gaps, scorecard), help, or none;
  2. loads the store's SM's tiles if this session hasn't yet (`load_fx`; once per SM per session);
  3. builds the reply and its chips;
  4. adds the question, the reply and the chips to the thread;
  5. opens the store (`varLastStore`, shown in the "Talking about" pill) and keeps a list just shown for the next
     question only (`varLastCands`; View as clears it);
  6. writes a row to *Rep Brief Asks*.
- **Exactness.**
  - The lookup is the Python lookup: same normalising, word map, phrase ranking, LR codes, picks by number, alias
    ranking, chain rule and candidate order.
  - Names that come from data are escaped before they reach HTML; the rep's own words are escaped in the app.
  - A name that matches several stores gets a choice, never a guess.
- **Card links (`tmrLink`).** It starts once `varLoaded` is true and a `store` parameter is present. It opens that store
  once, with Source `card`. An LR code that isn't in this week's brief opens nothing.
- **Logging.**
  - *Rep Brief Asks* gets one row per question, chip, pick or card open: Source is `ask`, `chip`, `picker` or `card`;
    Resolved is the lookup's status.
  - *Rep Brief Outcomes* gets one row per saved outcome, and one per **This looks wrong** (Outcome "Looks wrong"). A
    visit's chosen lines are saved in one request; Save with nothing chosen warns and writes nothing, and a failed save
    leaves the panel open.
  - The SM column is always the signed-in user's SM (blank for someone outside the directory), even under **Viewing as**.

## 7. Check after every rebuild

1. Run the self-test: every case must pass.
2. "I'm at Bannerc Lusk, what's missing?" should give **Bannerc Lusk (LR1621) · Missing SKUs**. Then "what's
   missing?" should give the same card again.
3. "I'm in Bannern Rush, what is my distribution" should say "There's no Bannern in Rush on your list" and give a choice of
   Bannerc Rush and Bannerq Rush (as yourself outside the SM directory, or viewing as Alex Archer). Type "1": the first
   store's Distribution card; or tap one: its Distribution card. Viewing as an SM with no Rush store, it says "None of
   your stores are in Rush either" and lists nothing.
4. Open the picker and type "Lusk": four stores.
5. Open the play link with `&store=LR1621` added: Bannerc Lusk's full brief opens.
6. Log outcomes: Save with nothing chosen should warn; then log one outcome and tap **This looks wrong**, and check both
   rows in *Rep Brief Outcomes*.
7. As an owner, choose an SM under **Viewing as**: their greeting and **My stores**, and nothing logged under their name.
8. Delete test rows afterwards, or note them, so they don't count in the tracking page.
9. Run `py tools\deploy_app.py check`.

## 8. Every week

Nothing in Studio. After the extract (the whole routine is in `agent_kit/BUILD_GUIDE.md`, section 9):

```powershell
py tools\build_golden_set.py
py tools\build_app_data.py
py -m pytest tests -q              # must all pass
py tools\deploy_app.py check       # the app matches the kit, and RepBriefFile returns this week's files
```

OneDrive syncs the files in `data/app` in place, so the app shows the new week the next time it opens. Opening the app
and running the self-test on the week's cases is recommended.

## 9. Known limits, and the previous versions

- **One download each time the app opens:** the user's open file (262 to 478 KB in W43), plus 55 to 216 KB the first time
  another SM's store is opened. On the office network the greeting showed in 3.6 to 5.7 seconds (owner, 29 Oct 2026).
  No SM's open has been timed yet. On poor mobile signal everything takes longer. The app doesn't work offline.
- **Weekly data.** Figures are as of the build: the header pill shows the week and the build date. It turns amber when
  the brief is more than 8 days old, and red ("Ran out …") once the plan window has ended.
- **"Next store" follows the plan's call order.** It can't know which calls are already done.
- **Own stores is a convenience, not security** (section 1).
- **Not yet opened by an SM account.** The one-SM test (Alex Archer) covers the consent prompt, his open file and own
  stores, RepBriefFile running for someone other than the owner, and the open time on a phone.
- **"Log outcomes" is the sixth chip** in a store reply's sideways row, so a rep has to swipe to it, and keyboard or
  screen-reader users can't reach chips that are off screen (Power Apps draws only the chips in view). Move it to the
  front in `store_chips` if the pilot shows reps missing it.
- **The 27 Oct 2026 version (v3.0).** Restore it from **Versions** (below). It loads `data/app_data.json` through
  **RepBriefData**; both are kept and checked every week until v3.1 has been through the one-SM test.
- **The 23 Oct 2026 version (v2).**
  - **Restore.** Power Apps, then **Rep Brief**, then **Details**, then **Versions**: restore the 23 Oct 2026 version.
    It still works:
    - it carries its own imported tables;
    - it asks **RepBriefAsk** (kept);
    - RepBriefAsk reads the agent's weekly workbook.
  - **After a script change.** The 7 Nov 2026 script takes two more parameters (the list just shown and its question).
    Run `py tools\deploy_app.py flow` after `py tools\deploy_agent.py script`, so RepBriefAsk passes them (always blank:
    v2 can't pick from a list by its number).
  - **Its kit.** The screen YAML, the six-table workbook, the workbook's builder and its tests are kept for reference in
    `archive/powerapp_v2/`.

## 10. Files

| File | What it is |
|---|---|
| `tools/build_app_screen.py` | Generates the app: the lookup in Power Fx, the replies, the three panels |
| `powerapp_kit/RepBrief_App.pa.yaml` | The three containers to paste (section 5, step 5) |
| `powerapp_kit/App_OnStart.fx` | App.OnStart (section 5, step 3) |
| `tools/build_app_data.py` | Writes the app's weekly files in `data/app` (core, each SM's tiles, each user's open file, the self-test cases) and `data/app_data.json` for the v3.0 fallback |
| `tests/test_app_screen.py`, `tests/test_app_data.py`, `tests/fixtures/pa.schema.v3.0.yaml` | Check the generated YAML and Power Fx (including the App Checker rules and View as), and the data files, offline |
| `tools/deploy_app.py`, `tools/flow_api.py` | The lists, their permissions, RepBriefFile (and RepBriefData), `export-logs`, `data-check` and `check` |
| `tests/test_deploy_app.py` | Checks the lists, RepBriefFile's definition, the published-app check (including App Checker findings) and RepBriefAsk, offline |
| `archive/powerapp_v2/` | The v2 kit, kept for reference |