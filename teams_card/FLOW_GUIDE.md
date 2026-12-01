# Rep Brief: morning card flow

How to build and run the Power Automate cloud flow **Rep Brief - morning card**. Each working day at 07:00 it posts
every SM their planned calls for the day as a Teams card.

## 0. What's deployed

`py tools\deploy_card.py deploy` built the flow in the *Company (default)* environment (id in
`config/tenant.json`, `card_flow`). It follows sections 4 and 5, with three deliberate differences:

| This guide | The deployed flow | Why |
|---|---|---|
| Reads the cards file from a SharePoint library | Reads it from the owner's OneDrive, `/Documents/Client/Rep_Brief/data/cards/` | That folder is where the builder writes the files and OneDrive syncs it, so nothing has to be uploaded |
| Alerts by Office 365 Outlook email | Alerts as a Teams message from the Flow bot to the owner | One connector fewer; the owner sees it next to the cards |
| 07:00 schedule, recipient set by hand | **Test mode:** no schedule; runs only when started by hand. It posts every card to the owner, never to an SM | Agreed: schedule off until go-live |

In test mode the Run panel asks for an optional **Date** (blank = today) and **Only this SM** (blank = everyone).

```powershell
py tools\deploy_card.py run --sm "Alex Archer"    # today's card for one SM, to you; prints each step's result
py tools\deploy_card.py run --date 2026-10-24       # a Saturday: no file, so you get the "no cards file" message
py tools\deploy_card.py runs                        # the latest runs and how many cards were posted
py tools\deploy_card.py deploy --live               # GO-LIVE ONLY: 07:00 Mon-Fri, each card to its SM
```

**Checked on 23 Oct 2026:**

- One run for Alex Archer succeeded: 1 card posted, 7 skipped.
- A run for Saturday 24 Oct ended Cancelled, with the "no cards file" message sent.
- An earlier run, before the inputs reached the flow, posted all 8 of the day's cards. All 8 went to the product owner, checked in the run history.
- The tests in `tests/test_deploy_card.py` cover both modes: test mode can only post to the owner; live mode posts each card to its SM at 07:00 Irish time on weekdays.

**Go-live:** do the checks in section 6 (test 4: the logins), then run `deploy --live`. The Teams admin must allow
**Workflows** (section 2). Monday 26 October is a bank holiday (section 7).

## 1. What it does

- At 07:00 Irish time, Monday to Friday, the flow reads today's cards file from SharePoint.
- The file holds one finished Adaptive Card per SM with calls that day. The weekly builder
  ([build_rep_brief_extract.py](../tools/build_rep_brief_extract.py)) writes it, using
  [teams_card.py](../tools/teams_card.py).
- The flow posts each card to that SM in Teams as the Flow bot. The SM sees it in their chat with **Workflows**.
- The flow does not build or change the cards. It only posts them.

Each file is named after its date, for example `2026-10-22.json`, and looks like this:

```json
{
  "date": "2026-10-22",
  "cards": [
    {"sm": "Alex Archer", "login": "alex.archer@example.com", "calls": 9, "card": {"type": "AdaptiveCard", "version": "1.5", "body": ["..."]}}
  ]
}
```

`login` is the SM's email from field system. It is blank if the builder could not match the SM to a field system user.
The flow skips blank logins.

## 2. What you need first

### Teams admin: allow the Workflows app

- The Teams actions that post cards need the **Workflows** app (formerly Power Automate) to be allowed in the Teams
  admin centre.
- In the Teams admin centre, go to **Teams apps > Manage apps**, search for **Workflows** and check its status is
  **Allowed**.
- Also check that the app permission policy that applies to the SMs allows it. Policy set-ups differ, so check in
  your tenant.

### Connectors

- The flow uses only standard connectors: **SharePoint**, **Microsoft Teams** and **Office 365 Outlook** (for the two
  emails to the data team).
- Microsoft lists Office 365 Outlook as a standard connector. Check in your tenant that your data policy lets one flow
  use it together with SharePoint and Teams.
- If it does not, send the two emails as Teams messages instead: **Microsoft Teams > Post message in a chat or
  channel**, to the data team's channel.

### SharePoint library

- Create a document library called **RepBrief** on a site the Client team owns. Inside it, create a folder called
  **cards**. A file's path is then `/RepBrief/cards/2026-10-22.json`.
- If you use a different library or folder, use that path instead (see step 3 in section 4).
- The flow owner needs read access. Whoever uploads the files needs edit access.
- SMs do not need access to the library. The card itself is sent to them in Teams.

### Flow owner

- The flow runs with its owner's SharePoint, Teams and Outlook connections.
- Add a co-owner from the data team (flow details page, **Co-owners > Edit**). Then someone can fix the flow when the
  owner is away or leaves.

## 3. Publish the cards to SharePoint (by hand for the prototype)

The builder runs once a week. Each run:

- deletes everything in `Rep_Brief\data\cards`;
- writes one file for each day that has planned calls, for 14 days from the build date. The current build covers
  `2026-10-22.json` to `2026-11-04.json`: 10 files, none for weekends.

After each builder run:

1. Open the **RepBrief** library in SharePoint and go into **cards**.
2. Delete all the files in it. Old files for future dates can hold calls that are no longer planned.
3. Upload every file from `Rep_Brief\data\cards`.
4. Check the number of files matches the folder on your PC.

Do this outside 07:00 to 07:15, so the flow does not run half way through.

Each build covers two weeks and the builder runs weekly, so there is a week of slack. If one weekly run is missed, the
cards keep going out from the older build, with older figures. After 14 days with no new build there is no file, and
the flow sends the "no cards file" email every morning.

## 4. Build the flow

Rename each action as soon as you add it, before anything refers to it. The expressions below use these names. Paste
expressions exactly as shown.

To enter an expression: click in the box, select **fx** (Insert expression), paste the expression and select **Add**
(new designer) or **OK** (classic designer).

To change **run after**: select the action, then **Settings > Run after** (new designer) or **... > Configure run
after** (classic designer).

The finished flow:

```text
Recurrence                      07:00, Monday to Friday, Dublin time
Today                           Compose: today's date
Get cards file                  SharePoint: Get file content using path
No file today                   Condition, runs whether Get cards file worked or failed
  True:  Tell data team no file   Office 365 Outlook: Send an email (V2)
         Stop no file             Terminate: Cancelled
  False: (empty)
Post cards                      Scope
  Parse cards                     Parse JSON
  Apply to each                   one loop per card in the file
    Has login                       Condition
      True:  Post morning card        Microsoft Teams: Post card in a chat or channel
      False: (empty)
Failure alert                   Office 365 Outlook: Send an email (V2), only if Post cards failed or timed out
Mark run as failed              Terminate: Failed
```

### Step 1: create the flow and set the schedule

1. In Power Automate (make.powerautomate.com), select **Create > Scheduled cloud flow**.
2. Flow name: `Rep Brief - morning card`. Repeat every **1 Week**, on **Monday to Friday**. Select **Create**.
3. Select the **Recurrence** trigger and set these fields (some are under advanced parameters):

| Field | Value |
|---|---|
| Interval | `1` |
| Frequency | `Week` |
| Time zone | `(UTC+00:00) Dublin, Edinburgh, Lisbon, London` |
| Start time | today at 07:00, with **no `Z` at the end**, for example `2026-10-23T07:00:00` |
| On these days | Monday, Tuesday, Wednesday, Thursday, Friday |
| At these hours | `7` |
| At these minutes | `0` |

- The time zone only applies when **Start time** is filled in.
- A `Z` at the end of the start time means UTC, and then the time zone is ignored.
- With the Dublin time zone the flow follows Irish summer time, so it runs at 07:00 local time all year.

### Step 2: work out today's date

1. Add **Data Operation > Compose**. Rename it `Today`.
2. Inputs (expression):

```text
formatDateTime(convertTimeZone(utcNow(),'UTC','GMT Standard Time'),'yyyy-MM-dd')
```

This gives today's Irish date in the same form as the file names, for example `2026-10-22`. `GMT Standard Time` is the
Windows name for the Dublin and London time zone. It includes summer time.

### Step 3: get today's cards file

1. Add **SharePoint > Get file content using path**. Rename it `Get cards file`.
   - This is the path version of **Get file content**. Plain **Get file content** needs a file identifier, which you
     do not have for a file named by date.
2. Set:

| Field | Value |
|---|---|
| Site Address | the site that holds the RepBrief library |
| File Path | expression `concat('/RepBrief/cards/', outputs('Today'), '.json')` |
| Infer Content Type (advanced) | `Yes` (the default) |

- Not sure of the path? Use the folder button once to pick any file in the **cards** folder. The box then shows the
  real path, for example `/RepBrief/cards/2026-10-22.json`. If your folder sits in the default library it starts with
  `/Shared Documents/`. Copy everything before the file name into the `concat` expression.
- **Infer Content Type = Yes** makes SharePoint return the file as JSON, so Parse JSON can read it directly.

### Step 4: handle "no file today"

If there is no file for today, **Get cards file** fails with status 404. Without this step the run would fail and
look like an error.

1. Add **Control > Condition** directly under **Get cards file**. Rename it `No file today`.
2. Run after: for **Get cards file**, tick **Is successful** and **Has failed**.
3. Set the condition row. Enter both sides as expressions (fx), so it compares true/false rather than text:

| Left | Operator | Right |
|---|---|---|
| `equals(outputs('Get_cards_file')?['statusCode'], 404)` | is equal to | `true` |

4. In **True**, add **Office 365 Outlook > Send an email (V2)**. Rename it `Tell data team no file`.

| Field | Value |
|---|---|
| To | the data team's address |
| Subject | text `Rep Brief: no cards file for `, then expression `outputs('Today')` |
| Body | text: `No cards file was found in /RepBrief/cards for today, so no morning cards were sent. If SMs have calls today, run the builder, upload data\cards and run the flow by hand.` |

5. Still in **True**, under the email, add **Control > Terminate**. Rename it `Stop no file`. Status: **Cancelled**.
6. Leave **False** empty.

If SharePoint fails for another reason, for example no permission (status 403), the condition is false. **Parse
cards** then gets the error instead of a file and fails, and the failure alert in step 6 is sent.

### Step 5: post the cards

1. Add **Control > Scope** under **No file today** (below it, not inside it). Rename it `Post cards`. Leave its run
   after as **Is successful**.
2. Inside **Post cards**, add **Data Operation > Parse JSON**. Rename it `Parse cards`.

| Field | Value |
|---|---|
| Content | expression `body('Get_cards_file')` (the same as the dynamic content **File Content** from Get cards file) |
| Schema | paste the schema from [section 5](#5-parse-json-schema-paste-this) |

3. Under **Parse cards**, still inside the scope, add **Control > Apply to each**. The new designer calls it **For
   each**. Rename it `Apply to each` either way, so that `items('Apply_to_each')` works.
   - Select an output from previous steps: expression `body('Parse_cards')?['cards']` (or the dynamic content
     **cards** from Parse cards).
   - Leave concurrency off. Ten posts take a few seconds.
4. Inside the loop, add **Control > Condition**. Rename it `Has login`. Enter both sides as expressions:

| Left | Operator | Right |
|---|---|---|
| `not(empty(trim(coalesce(items('Apply_to_each')?['login'], ''))))` | is equal to | `true` |

   This skips any SM whose login is blank.

5. In **True** of **Has login**, add **Microsoft Teams > Post card in a chat or channel**. Older screens and Microsoft's
   limits page call it **Post adaptive card in a chat or channel**. Rename it `Post morning card`.

| Field | Value |
|---|---|
| Post as | `Flow bot` |
| Post in | `Chat with Flow bot` |
| Recipient | **while testing: your own email address.** When you go live: expression `items('Apply_to_each')?['login']` |
| Adaptive Card | expression `string(items('Apply_to_each')?['card'])` |

6. Leave **False** of **Has login** empty.

If one post fails, for example because a login is not a Teams user, the loop still posts to the other SMs. The loop and
the scope are then marked as failed, and step 6 sends the alert.

### Step 6: failure alert

1. Under **Post cards** (below it, not inside it), add **Office 365 Outlook > Send an email (V2)**. Rename it
   `Failure alert`.
2. Run after: for **Post cards**, tick **Has failed** and **Has timed out**, and untick **Is successful**.

| Field | Value |
|---|---|
| To | the data team's address |
| Subject | text `Rep Brief morning card failed: `, then expression `outputs('Today')` |
| Body | text `Some or all morning cards were not sent. SharePoint status: `, expression `outputs('Get_cards_file')?['statusCode']`, text ` Run: `, then the run link expression below |

Run link expression:

```text
concat('https://make.powerautomate.com/environments/', workflow()?['tags']?['environmentName'], '/flows/', workflow()?['name'], '/runs/', workflow()?['run']?['name'])
```

The run page shows which SM's post failed and why.

3. Under **Failure alert**, add **Control > Terminate**. Rename it `Mark run as failed`. Status **Failed**, code
   `MorningCardFailed`, message `See the failure alert email.`
   - Without this, the run shows as Succeeded, because the alert step handled the failure.

### Step 7: save

Save the flow. A saved scheduled flow is on, so it will run at the next 07:00 on a weekday. That is safe while
**Recipient** is your own address. Go live only after the tests in section 6.

## 5. Parse JSON schema (paste this)

The same schema is in [flow_parse_schema.json](./flow_parse_schema.json). The tests check that it accepts every file
in `data\cards` and that it matches this copy.

```json
{
  "type": "object",
  "properties": {
    "date": {
      "type": "string"
    },
    "cards": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "sm": {
            "type": "string"
          },
          "login": {
            "type": [
              "string",
              "null"
            ]
          },
          "calls": {
            "type": "integer"
          },
          "card": {
            "type": "object",
            "properties": {
              "type": {
                "type": "string"
              },
              "version": {
                "type": "string"
              },
              "body": {
                "type": "array"
              }
            },
            "required": [
              "type",
              "version",
              "body"
            ]
          }
        },
        "required": [
          "sm",
          "login",
          "calls",
          "card"
        ]
      }
    }
  },
  "required": [
    "date",
    "cards"
  ]
}
```

- It checks the outline only (date, cards, and each card's sm, login, calls and card). It does not restrict what is
  inside the card, so a builder change to the card's look does not break the flow.
- `login` may be text or null. Blank and null logins are both skipped by **Has login**.

## 6. Test plan

Do these in order. Keep **Recipient** set to your own address until test 5.

**Test 1: cards to yourself**

1. Make sure today's file is in `/RepBrief/cards`. Today must be a weekday inside the build window.
2. In **Post morning card**, set **Recipient** to your own address. Save.
3. Select **Test > Manually**, then run the test.
4. Expect one card per SM with calls today (7 to 10 cards) in your chat with Workflows. Run status: Succeeded.
5. Check the cards on desktop and on your phone. Every call row should be there and nothing cut off. Compare them with
   the preview images in this folder.

**Test 2: no file today**

1. Change the **Today** inputs to the plain text `2026-10-24` (a Saturday, so there is no file). Run.
2. Expect the "no cards file" email and no cards. Run status: Cancelled.
3. Put the expression back.

**Test 3: failure alert**

1. In **Parse cards**, add `"missing_on_purpose"` to the last `required` list in the schema, so it reads
   `["date", "cards", "missing_on_purpose"]`. Run.
2. Expect the failure alert email with a run link that opens the run, and no cards. Run status: Failed.
3. Undo the change.

**Test 4: check the logins**

1. For each SM in `Rep_Brief\data\SMDirectory.csv`, search for their **Login** in Teams (**New chat**, **To**). Teams
   should find the right person. You can also check them with **Office 365 Users > Get user profile (V2)** in a
   one-off flow.
2. Take care with these:
   - Jamie Brook (`jamie.brook@example.com`) and Sam Rogers (`sam.rogers@example.com`). Their names
     differ between the journey plan and field system.
   - Robin Cole's field system and Microsoft accounts are disabled. From 27 Oct 2026 Drew Calder covers his Impulse
     calls (`config/sm_reassignments.csv`), so those calls are on Drew's card and no card goes to Robin.

**Test 5: go live**

1. Set **Recipient** to the expression `items('Apply_to_each')?['login']`. Save.
2. Tell the SMs that a card from Workflows will arrive at about 07:00 on working days.
3. On the first morning, check the run history at about 07:10. Ask two SMs to confirm the card arrived on their phone.

Running the flow by hand, or resubmitting a run, posts every card again. Set **Recipient** back to your own address
for any later re-test.

## 7. Known limits

- **Adaptive Card 1.5.** The cards use version 1.5. Teams renders 1.5 on desktop, web and mobile (Microsoft says Teams
  mobile supports up to 1.6). Do not raise the version without testing on a phone.
- **About 28 KB per message.** The Teams connector rejects bigger messages with "Request Entity too large". The
  largest card in the current build is about 6.5 KB (Sam Rogers, Mon 26 Oct, 12 calls). A card lists at most
  15 calls, then "+N more in the app". The tests check every card is under 28,000 bytes.
- **It posts as the Flow bot.** The SM sees the card in a chat with **Workflows**, not from a person. They cannot
  reply to it. The Workflows app has to stay allowed in Teams.
- **Planned calls can change.** The card is a snapshot of the journey plan at the weekly build. Calls added, moved or
  dropped after the build are not shown. The card's footer says so.
- **Figures are as at the build.** The footer gives the distribution week and the build date. Nothing is live.
- **No bank-holiday logic.** The flow posts whatever the plan has. Monday 26 October 2026 is the October bank holiday
  in Ireland, and the current plan has calls for all 10 SMs that day. Check that is intended. If not, delete that
  day's file from SharePoint before 07:00. The flow then sends the "no cards file" email instead of the cards.
- **Timing.** A scheduled run can start a little after 07:00.
- **Owner's connections.** If the owner's account changes or is removed, the connections stop working. The co-owner
  can fix them.
- **Colours.** In Teams' light theme the green used for "Nothing flagged" is pale but readable. The preview images use
  the light theme. Dark mode colours are different.

## 8. Troubleshooting

| What you see | Likely cause | What to do |
|---|---|---|
| **Parse cards** fails, and File Content in the run shows `$content-type` and `$content` | SharePoint returned the file as binary | Set **Infer Content Type** to Yes, or set Content to `json(base64ToString(body('Get_cards_file')?['$content']))` |
| An expression error that mentions `Apply_to_each` | The loop has another name (the new designer calls it For each) | Rename the loop to `Apply to each` |
| **Post morning card** fails for one SM | Their login is not a Teams user, or the account is disabled | Check the login in Teams. Fix it at source and rebuild |
| **Post morning card** fails for everyone and mentions the bot or the app | The Workflows app is blocked | Ask the Teams admin to allow Workflows |
| "Request Entity too large" | A card is over about 28 KB | Should not happen (the tests check size). Check `MAX_CALLS` in teams_card.py |
| The "no cards file" email on a working day | Files not uploaded, or no build for 14 days | Run the builder, upload the files, then run the flow by hand |

## 9. Files

- [FLOW_GUIDE.md](./FLOW_GUIDE.md): this guide.
- [flow_parse_schema.json](./flow_parse_schema.json): the Parse JSON schema.
- [preview_Sam_Rodriguez_2026-10-22.png](./preview_Sam_Rodriguez_2026-10-22.png) and
  [preview_Alex_Archer_2026-10-22.png](./preview_Alex_Archer_2026-10-22.png): two real cards, rendered by the
  official Adaptive Cards renderer with Teams' light host config at phone width (420 px). The "Workflows 07:00" line
  above each card is part of the mock-up, not the card.
- [render_teams_cards.py](../tools/render_teams_cards.py) makes the previews. Run it from `Rep_Brief` with
  `py tools\render_teams_cards.py`. It needs `npm install adaptivecards@3` run once in `%TEMP%\ac_render`, or pass
  `--ac-dir`.
- [test_teams_cards.py](../tests/test_teams_cards.py) checks every card after a build. Run it from `Rep_Brief` with
  `py -m pytest tests\test_teams_cards.py -q -p no:cacheprovider`.
