# Rep Brief: Copilot Studio agent kit (the RepAI agent)

A rep asks in Teams, "I'm at Bannerc Lusk, what's missing?", and gets the Missing SKUs tile for that store, word for
word as the Power BI report and the Power App show it. The agent uses no generative AI. Every reply is written in
advance by `tools/agent_replies.py` and picked by a fixed lookup, so the same question always gets the same answer.

> **Status:** deployed in the production environment for a pilot group of field sales managers.
>
> Section 0 says what was built and how to redeploy. Sections 3 to 7 are the manual route, kept for rebuilding by hand.

## 0. What's deployed, and how

| Piece | Where | Built by |
|---|---|---|
| Office Script **RepBriefAnswer** | Company OneDrive, *Documents/Office Scripts/RepBriefAnswer.osts* | `py tools\deploy_agent.py script` (copies `agent_kit/RepBriefAnswer.osts` into the synced folder) |
| Data workbook | OneDrive, *Documents/Client/Rep_Brief/agent_kit/Rep_Brief_Agent_Data.xlsx* (this folder, synced) | `py tools\build_agent_kit.py` |
| Excel Online (Business) connection | the product owner's, in the Default environment | Created and consented once (23 Oct) |
| Connection reference `new_RepBrief.cr.ExcelOnline` + agent flow **Rep Brief - Answer** | Dataverse, Default environment | `py tools\deploy_agent.py flow` (creates, or updates the definition) |
| Agent **RepAI**: name, logo, settings and topics | Copilot Studio, created as a *standard* (rules) agent, English (UK) | `py tools\deploy_agent.py agent`, then `publish` |
| Teams channel | Added for the product owner in Copilot Studio (Channels) | By hand |

What `deploy_agent.py agent` sets:

- **Name and logo.** The display name **RepAI** (`AGENT_NAME` in `tools/agent_replies.py`), which Teams also shows as the app's name. The agent's icon (its avatar in chats) and the Teams app's colour icon are `agent_kit/logo/repAI-mark-192.png` (192 × 192). The Teams outline icon is `agent_kit/logo/repAI-outline-32.png` (32 × 32, white on transparent). The other Teams and Microsoft 365 details on the agent are kept as they are.
- **Orchestration and knowledge.** Classic orchestration. General knowledge, web, file analysis and semantic search are all off.
- **Topics.** It writes the Fallback and Conversation Start topics. Greeting, Goodbye, Thank you, Start over, Escalate, End of Conversation and Conversational boosting are turned off.
- **Flow link.** It links the Fallback topic to the flow (`botcomponent_workflow`). Without that link, publishing fails with "CloudFlow … not found".

All identifiers are in `config/tenant.json`. The script uses the scorecard app's cached sign-in silently, and never prompts.

**Each week.**
1. Run the extract.
2. Run `py tools\build_golden_set.py` and `py tools\build_agent_kit.py`.
3. Run `py -m pytest tests -q`.
4. Wait about a minute for OneDrive to sync, then run `py tools\deploy_agent.py smoke` to check that the live script answers the samples exactly.

The workbook keeps its OneDrive ID, so nothing in Copilot Studio changes and nothing needs publishing. Only if `RepBriefAnswer.ts` itself changes, also run `py tools\deploy_agent.py script`.

The Power App (v3.1, 29 Oct 2026) loads its files in `data/app` through the flow **RepBriefFile**, so this routine
updates it too, with no Studio work (`powerapp_kit/BUILD_GUIDE.md`, section 8). The flow **RepBriefData** still returns
`data/app_data.json` for the 27 Oct 2026 version, and **RepBriefAsk** still runs the same script on the same workbook
for the 23 Oct 2026 version, both kept in version history. The Excel connection kept working past the expiry time shown
when it was created: runs went through all afternoon on 23 Oct.

**Two things learned while deploying:**
- **Blank inputs.** Copilot Studio won't send a blank value to a required flow input. That's why none of the flow's inputs are required: `laststore` is blank until a store is open, `lastcandidates` and `lastsection` are blank unless the last reply was a list to pick from, and `viewas` is blank unless an owner is viewing as an SM.
- **Connections run as the product owner.** The flow runs the script with the product owner's Excel connection. Reps never touch the workbook.

**Still to do before the reps use it:**
- **Capacity.** A Power Platform admin should confirm that the tenant has Copilot Studio capacity for this environment, either a prepaid credit pack or a pay-as-you-go billing policy. Reps without a Microsoft 365 Copilot licence consume about 1.4 credits per message.
- **Share.** Then share the agent with the 10 pilot SMs: in Copilot Studio, Share, then Channels › Teams › Availability options.
- **Ownership.** For production, move the workbook and the connection to a service account or SharePoint site, so the agent doesn't depend on one person's OneDrive.

## 1. How it works

```text
Rep in Teams ──► Copilot Studio agent (standard harness: topics only, no generative answers)
                   └─ Fallback topic (every message lands here)
                        └─ agent flow "Rep Brief - Answer"
                             ├─ Excel Online (Business) · Run script: RepBriefAnswer.ts (40 s limit; once more, 45 s,
                             │      if it fails or runs over) over Rep_Brief_Agent_Data.xlsx → status, store, reply
                             ├─ SharePoint · Create item in "Rep Brief Asks" (pilot tracking, optional)
                             └─ Respond to the agent: reply, status, store, candidates, section
                   └─ sends the reply unchanged; remembers the open store for follow-ups, and the list just shown
                      for one turn (so "2" picks from it)
```

The lookup follows the same steps as the app and the look-alike (`tools/store_lookup.py`):

- **Normalise the text.** Then apply the word map, which handles short forms such as "bc", and dictation slips such as "lust" for Lusk.
- **LR code.** An LR code picks its store outright.
- **Picking by number.** Right after a list, "2", "number 2" or "the second one" opens that store, with the list's question unless the message asks another (7 Nov 2026).
- **Best alias match.** Otherwise the best name, fascia + town, or town match wins.
- **Several matches.** If more than one store matches, the agent lists up to five ("Which store do you mean?") and never guesses. The rep's own stores come first.
- **A chain that isn't in that town.** "I'm in Bannern Rush" matches only the town, so the agent keeps Rush's Bannern stores. There are none, so it says "There's no Bannern in Rush on your list" and lists the rep's own Rush stores to pick from, even if there's only one. If none of the rep's stores are in Rush, it says so and names no other SM's store. A store's chains are every chain word in its name ("Bannero Mulhuddart" finds Bannerm/Bannero Mulhuddart); Bannerj and Bannerg are different chains (7 Nov 2026).
- **Choosing the tile.** The question phrase chooses the tile. With no question, the rep gets the full brief.
- **Follow-ups.** Once a store is open, "what's missing?" or "and the last visit?" stays on that store. This only happens when every word is a question word or a follow-up word. "Bannern Swords, what's missing?" is never answered with the open store.
- **"My calls today".** This lists the signed-in SM's calls for today, or for the next day with calls. The login is matched to the SM directory.

## 2. What you need first

| Need | Why | Who |
|---|---|---|
| Copilot Studio in a Power Platform environment, with Copilot Credits (prepaid pack or pay-as-you-go) | Runs the agent | Power Platform admin |
| A business Microsoft 365 licence for the flow owner | Office Scripts in Power Automate need one | Already in place for most AGENCY users |
| Office Scripts turned on (Microsoft 365 admin centre > Settings > Org settings > Office Scripts), including use in Power Automate | The flow runs the script | M365 admin |
| *People in your organization* sharing links allowed | An Office Scripts requirement | M365 / SharePoint admin |
| A SharePoint library the flow owner can edit, for example **Rep Brief / Agent** | Holds the weekly workbook | Site owner |
| The agent allowed in Teams (custom app approval, if your tenant requires it) | Reps use it in Teams | Teams admin |

The reps need no access to the workbook, because the flow reads it with the owner's connection.

## 3. Put the data and the script in place

1. Upload `agent_kit/Rep_Brief_Agent_Data.xlsx` to the SharePoint folder. Keep the file name.
   - The **About** sheet lists the tables.
   - Don't rename tables or columns: the script reads them by name.
2. Open the workbook in Excel for the web and go to **Automate > New script**.
3. Replace the sample code with the whole of `agent_kit/RepBriefAnswer.ts`.
4. Name the script **RepBriefAnswer** and save it. Excel keeps it in your OneDrive under *Documents/Office Scripts*.

## 4. Build the agent flow

In Copilot Studio, open the agent, go to **Flows** (or **Tools > Add a tool > New agent flow**), and create **Rep Brief - Answer**.

1. **Trigger: When an agent calls the flow.** Add six text inputs: `text`, `login`, `laststore`, `lastcandidates`, `lastsection` and `viewas`. Make all six **optional**: Copilot Studio refuses to send a blank value to a required input, and `laststore` is blank until a store is open.
2. **Excel Online (Business): Run script.**
   - Location: *OneDrive for Business* (the pilot) or the SharePoint site. Document library and File: the workbook. Script: **RepBriefAnswer**.
   - Map the inputs:
     - `text` to `text`;
     - `login` to `login`;
     - `lastStore` to `laststore`;
     - `today` to the expression `formatDateTime(convertFromUtc(utcNow(), 'GMT Standard Time'), 'yyyy-MM-dd')`;
     - `lastCandidates` to `lastcandidates`;
     - `lastSection` to `lastsection`;
     - `viewAs` to `viewas` (since 26 Nov 2026; optional in the script, so a flow without it still runs).
3. **Optional, for pilot tracking: SharePoint, Create item** in a list **Rep Brief Asks**.
   - Use the same columns as `config/OpenLog.template.csv`:
     - **Opened At** = `utcNow()`;
     - **Login** = `login`;
     - **SM** = result `sm`;
     - **StoreKey** = result `store`;
     - **Source** = `agent`;
     - **Query** = `text`;
     - **Resolved** = result `status`;
     - **Build** = result `build`.
   - Export the list to `data/OpenLog.csv` before a model refresh. The Pilot tracking page counts it.
4. **Respond to the agent.** Add six text outputs:
   - `reply` = result `reply`;
   - `status` = result `status`;
   - `store` = result `store`;
   - `candidates` = result `candidates`;
   - `section` = result `section`;
   - `viewas` = result `viewas` (the SM an owner is viewing as from now on; always blank for anyone else).
5. **Limit and retry (since 25 Nov 2026).** In the Run script action's **Settings**, set **Timeout** to `PT40S`. Add a second **Run script**, *Run_script_again*, with the same inputs and a `PT45S` timeout, set to run after the first **has failed** or **has timed out**. Give it its own **Respond to the agent** (the same six outputs from its result), and add a third response that runs after the retry fails or times out and sends the fixed "I couldn't reach this week's brief just now…" reply with status `error`, passing the `viewas` input back unchanged so an owner's view survives the error. Copilot Studio waits 100 seconds for the whole flow: on 25 Nov 2026 one run hung for 18 minutes and the rep saw "FlowActionTimedOut". `py tools\deploy_agent.py flow` writes all of this.
6. Save and publish the flow.

The script reads well under 1% of the 5 MB Office Scripts allows per request: it reads the small lookup tables and the single reply cell it needs. A warm run takes 4 to 9 seconds and a cold one up to about 20 (measured 23 Oct and 25 Nov 2026).

## 5. Create the agent

1. Create a new agent as a **standard** agent: topics and rules. Copilot Studio calls this the *standard harness*.
   - Name: **RepAI**.
   - Description: *Store briefs for Client pilot reps. Exact figures from the weekly brief.*
   - Icon: `agent_kit/logo/repAI-mark-192.png`. For the Teams channel's **Edit details**, also use it as the colour icon, and `agent_kit/logo/repAI-outline-32.png` as the outline icon.
2. **Settings > Generative AI:**
   - set orchestration to **Classic**;
   - turn **off** general knowledge and web search;
   - add no knowledge sources.
3. **Settings > Security > Authentication:** choose **Authenticate with Microsoft**. `System.User.PrincipalName` then carries the rep's login, which the script matches to the SM directory.

## 6. Topics

1. **Turn off** these topics, so every message reaches Fallback:
   - Conversational boosting (it would answer with generative AI);
   - Greeting, Goodbye, Thank you, Start over and Escalate;
   - any sample topics.

   Leave Conversation Start, Fallback, On Error and the other system topics on.
2. **Conversation Start**: set the message to (`CONVERSATION_START` in `tools/agent_replies.py`):
   > Hi, I'm RepAI. Ask about any pilot store, for example "I'm at Bannerc Lusk, what's missing?" or "my calls today". I give this week's figures exactly as published, and if more than one store could match, I'll ask rather than guess.
3. **Fallback**: delete its nodes and build:
   1. **Call an action**: *Rep Brief - Answer*, with:
      - `text` = `System.Activity.Text`;
      - `login` = `System.User.PrincipalName`;
      - `laststore` = `Coalesce(Global.LastStore, "")`;
      - `lastcandidates` = `Coalesce(Global.LastCandidates, "")`;
      - `lastsection` = `Coalesce(Global.LastSection, "")`;
      - `viewas` = `Coalesce(Global.ViewAs, "")`.

      Save the outputs to `Topic.Reply`, `Topic.Status`, `Topic.Store`, `Topic.Candidates`, `Topic.Section` and `Topic.ViewAs`.
   2. **Condition** `!IsBlank(Topic.Store)` (a store reply, or "next store" with a call found): **Set variable** `Global.LastStore` = `Topic.Store`.
   3. **Set variable** `Global.LastCandidates` = `Topic.Candidates`, and **Set variable** `Global.LastSection` = `Topic.Section` (after every reply, so a list is kept for one turn only). Then **Set variable** `Global.ViewAs` = `Topic.ViewAs` (the script sends back the SM an owner is viewing as, blank after "view as me" and for anyone else).
   4. **Message**: `{Topic.Reply}` (insert the variable; type nothing else).
   5. **End current topic**.

   `agent_kit/topic_fallback.yaml` shows the finished topic as the code editor shows it. Copilot Studio fills in the flow id and may name the inputs differently.

## 7. Publish to the pilot

**Channels > Teams and Microsoft 365 Copilot:** publish, then share the agent with the 10 pilot SMs (or a security group holding them).

**After a change of name or icon** (as on 5 Nov 2026):

- **Publish takes longer.** It took 5.5 minutes, against 18 seconds for a content change, while Copilot Studio rebuilt the Teams app (version 1.0.3 to 1.0.4). `publish` waits up to 10 minutes.
- **Installed copies keep the old details.** Microsoft's guidance: "Users who already installed the agent from a shared link or from the Shared with you section of the Microsoft 365 Agent Store don't see changes to an agent's details. Users must reinstall the agent to get the updates." An agent already approved by an admin has to be submitted for approval again.
- **The new greeting needs a new conversation.** Start one, or type "start over".

## 8. Test plan (first build)

1. **Test pane.** Ask each question in `agent_kit/sample_replies.md`. Each reply must match the file character for character, apart from "my calls today", which depends on who you are. Then check:
   - "I'm at Bannerc Lusk", then "and what's missing?": you get the Missing SKUs for LR1621;
   - then "Bannern Atlantis, what's missing?": you get "I couldn't match that to a pilot store";
   - "I'm in Bannern Rush, what is my distribution": "There's no Bannern in Rush on your list" and a numbered list of your Rush stores (or, if you have none there, "None of your stores are in Rush either"); then "1" opens the first store's Distribution tile;
   - an unknown store and "hello there" give the same "couldn't match" reply. They don't produce a greeting or a generated answer. If they do, a topic or boosting is still on.
2. **Evaluation.** Go to **Evaluation > New evaluation > Import**.
   - Upload `agent_kit/evaluation/test_set_01.csv`, then `test_set_02.csv` and `test_set_03.csv`. Each file has columns *Question, Expected response* and at most 100 cases.
   - Add the **Exact match** test method. The pass bar is 100%.
   - The expected responses are the full replies for this week's data, as sent to someone outside the SM directory (whoever runs the evaluation).
   - If a case fails only on formatting (for example, a line break the channel changes), compare one case by hand and tell the builder. Don't loosen the check.
3. **Login.** Ask a pilot SM to try "my calls today": they should see their own calls. Someone outside the directory gets "Calls are listed per SM…".
4. **Logging.** After a few asks, the **Rep Brief Asks** list has one row per message.

## 9. Every week

The whole weekly refresh, in this order. It needs the VPN (field system SQL) and the cached Power BI sign-in, and takes about 10 minutes:

```powershell
py "C:\Users\you\Local\Client\streamlit-semantic-dashboard\scripts\check_datasets.py"   # every Power BI model is still where the code expects it
py tools\deploy_app.py export-logs                          # the app and agent logs, for the tracking page
py tools\build_rep_brief_extract.py --start 2026-11-02      # 14 days from the first day; latest complete scorecard week
py tools\build_golden_set.py
py tools\build_agent_kit.py
py tools\build_app_data.py
py tools\build_lookalike.py
py tools\build_model.py; node tools\build_report.js
py -m pytest tests -q                                       # must all pass
py tools\deploy_agent.py smoke                              # the live script on the synced workbook: all identical
py tools\deploy_app.py check                                # the published app matches the kit; RepBriefFile returns this week's files
```

OneDrive syncs `agent_kit/Rep_Brief_Agent_Data.xlsx` and the app's files in `data/app` in place (same file IDs), so the agent, the flows and the app don't change, and nothing needs publishing. Re-run the evaluation with that week's test sets after any change to the agent, flow or script.

- **Cover for an absent SM.** Add a row to `config/sm_reassignments.csv` (Plan SM, Team, RSM, Covered By, From, Reason). From that date the covering SM gets the calls, the cards, the logins and the scorecard; the scorecard's own filters keep the plan name, so the reconciliation still compares like with like. Robin Cole's Impulse calls are covered by Drew Calder from 27 Oct 2026.
- **A new period.** When the next journey plan arrives, set `PLAN_PATH`, `PLAN_PERIOD` and `PLAN_START` in the builder. Until then the window stops at the loaded plan's last day, and every reply warns once the brief has run out (or is more than 8 days old).
- **Tracking.** The Tier 1 baseline for the pilot and the comparison group (the other Impulse SMs) is frozen in `config/baseline` (27 Oct 2026, W43). Keep it; use `--refreeze-baseline` only if the go-live date moves.
- **Activations.** The scorecard's activation queries read the legacy model, which moved to *Client ROI Activations PFS* on 20 Oct 2026 (the old dataset ID is now a field system model with per-SM targets). The builder and, since 29 Oct 2026, the scorecard app both default to the PFS dataset. `check_datasets.py` (the first step above) fails if a model is renamed or loses the columns the queries use.
- **Logging.** The agent flow writes every question to the *Rep Brief Asks* list after the reply has gone (Source "agent"). Both lists hold only their own rows for anyone given access (`py tools\deploy_app.py permissions`); SMs get access only at go-live (`py tools\deploy_app.py grant-sms --apply`, after approval).

## 10. Cost (Copilot Credits)

These are the Copilot Studio rates checked for this project. Confirm them on the licensing page before you buy.

| Per message | Credits |
|---|---|
| Classic (topic) answer | 1 |
| Agent flow: Run script, Create item, Respond (3 actions at 13 credits per 100 actions) | 0.39 |
| **Total** | **about 1.4** |

The pilot estimate is 10 SMs × 20 messages a day × 22 working days, about 4,400 messages and **about 6,200 credits a month**. Microsoft's cost page says agent flows can be covered for users signed in with a Microsoft 365 Copilot licence; the pilot reps probably don't have one.

## 11. Known limits

- **Text, not cards.**
  - Copilot Studio documents only Power Fx formula cards built in the topic, not cards that arrive from a flow. So replies are text with light Markdown: bold tile headings, bullet lines, 🔴 for problems, and Photo links.
  - The visual summary is the morning Teams card (`teams_card/`) and the Power App.
- **1,600 Run script calls per flow owner per day** (they reset at midnight UTC). That's ample for the pilot (about 200 a day). A full rollout of 60 reps would need a second flow owner, or the lookup moved into the topic.
- **Follow-up memory** lasts for one conversation (`Global.LastStore`); "next store" opens the call it finds. The list just shown (`Global.LastCandidates`, `Global.LastSection`) lasts for one turn. The SM an owner views as (`Global.ViewAs`) lasts until "view as me" or the end of the conversation.
- **Read-only.** Outcomes are logged in the Power App, not through the agent.
- **Weekly data.** Figures are as of the build (the Settings table, *Built At*; also the footer of every brief).
- **Route questions are per SM.** "My calls Thursday", "my scorecard", "next store" and "stores with gaps" need the sign-in to be in the SM directory, or an owner (Settings, *Owners*, from `config/tenant.json` `app.owners`) who has said "view as" and an SM's name; anyone else is told to ask about a store. "Next store" follows the plan's call order; it can't know which calls are already done.

## 12. Files

| File | What it is |
|---|---|
| `agent_kit/RepBriefAnswer.ts` | The Office Script (paste into Excel, step 3) |
| `agent_kit/logo/repAI-mark-192.png`, `agent_kit/logo/repAI-outline-32.png` | The RepAI logo: the agent's icon and Teams colour icon (192 × 192), and the Teams outline icon (32 × 32). Copied on 5 Nov 2026 from the logo set in `Local\Showcase_Video\assets\logos\repAI` |
| `agent_kit/Rep_Brief_Agent_Data.xlsx` | The weekly data workbook (upload, step 3) |
| `agent_kit/topic_fallback.yaml` | The finished Fallback topic, for reference |
| `agent_kit/sample_replies.md` | Replies exactly as the agent sends them |
| `agent_kit/golden_phrases.csv` | The phrases (with expected answers) that every front end must get right: 943 in W43; the count moves with the stores |
| `agent_kit/evaluation/test_set_NN.csv` | Copilot Studio test sets (*Question, Expected response*) |
| `tools/agent_replies.py`, `tools/build_agent_kit.py` | Write the replies and the workbook |
| `tests/test_agent_kit.py`, `tests/office_script_harness.mjs`, `tests/fixtures/excelscript.d.ts` | Run the script in Node against the workbook and type-check it |
