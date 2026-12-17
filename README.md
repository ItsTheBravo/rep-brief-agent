# Rep brief assistant

[![CI](https://github.com/ItsTheBravo/rep-brief-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/ItsTheBravo/rep-brief-agent/actions/workflows/ci.yml) [![Runs from a clean clone](https://github.com/ItsTheBravo/rep-brief-agent/actions/workflows/run-from-clone.yml/badge.svg)](https://github.com/ItsTheBravo/rep-brief-agent/actions/workflows/run-from-clone.yml)

A field-rep assistant for field sales managers. A rep types or dictates a store name ("I'm at Bannerc Lusk,
what's missing?") and gets that store's brief from this week's build: distribution gaps, last visit, KPIs against bonus
pass lines, talking points. It runs as a Copilot Studio agent in Teams, a Power App on the phone, and a morning Teams
card. This is an anonymised copy of a real work project: client, chain, brand, rep and colleague names are placeholders
(chains are tree names such as Bannerc and Bannerd; brands are BRANDD and Brand Spirit B to F; PFS is the previous
field-visit system), tenant identifiers are blank, and there is no real data.

**Status:** built for 21 field reps across two client teams and live in production in the organisation's Microsoft 365
tenant. Production telemetry from the Power Apps / SharePoint Interaction and Outcomes logs (1 Oct to 30 Nov 2026, test
accounts excluded): 19 of 21 reps active (16 weekly active), 1,420 store briefs opened, 615 questions of which 94.3% were
resolved first time (580; the other 35 after a one-tap choice of store or product), and 510 visit outcomes logged. See
[docs/DESIGN.md](docs/DESIGN.md) for the limits.

![Weekly build, static files and front ends](docs/architecture.svg)

## The key design choice: no AI wording

No model writes any reply. Python templates write every reply in advance ([tools/agent_replies.py](tools/agent_replies.py))
and a fixed, deterministic lookup picks the right one ([tools/store_lookup.py](tools/store_lookup.py)). The same text and
data always give the same answer. Copilot Studio is used only as the chat surface, with classic topics and generative
answers, general knowledge and web search switched off. The reason: field reps act on these figures, and "a retrieval-
based agent could happily return figures for a store that doesn't exist".

## Approach

- **Weekly build** ([tools/build_rep_brief_extract.py](tools/build_rep_brief_extract.py)): reads the journey plan and the
  sources, applies the rules ([tools/rep_brief_logic.py](tools/rep_brief_logic.py)), reconciles against the scorecard's
  own numbers and, if any check fails, writes nothing and stops, so last week's files stay live.
- **One implementation, four front ends**: the lookup exists in Python, an Office Script (agent), Power Fx (app) and an
  HTML look-alike. They are generated from the same rules and held to the same golden set.
- **Never guess**: several matches gives a list of up to five to pick by number; no match says so; a chain named in a
  town where it has no store never answers for another chain's store.
- **Stale warning**: every reply says when the brief has run out or the build is more than 8 days old.

## Results

| Measure | Result |
|---|---|
| Time to get a store brief | 0.8 minutes with the assistant against 7.2 without: stopwatch with 5 reps at the 18 Nov 2026 onboarding session, so a small benchmark. About 58 minutes a rep a day across the median 9 planned calls a day |
| Adoption (production, 1 Oct to 30 Nov 2026) | 19 of 21 reps active, 16 weekly active; 1,420 store briefs opened; 615 questions, 94.3% answered straight away (580 direct, 35 after a "which store?" choice); 510 call outcomes logged |
| Evaluation set | 91 of 100 real inputs right on the first run (1 Dec 2026), every miss listed: [eval/README.md](eval/README.md) |
| Red-team set | 40 of 40 adversarial inputs got their safe behaviour (4 Dec 2026): [redteam/RESULTS.md](redteam/RESULTS.md) |

Usage (users, briefs, questions, outcomes) is measured from the logs by `tools/usage_report.py`, which calculates time
saved only from timed per-brief minutes. The adoption figures are counts from the production app's telemetry; the time
per brief is the five-rep stopwatch benchmark, not a population average.

![Production telemetry for 1 Oct to 30 Nov 2026: 19 of 21 reps active, 1,420 store briefs opened, 94.3% of 615 questions resolved first time, 510 visit outcomes, and store prep down from 7.2 to 0.8 minutes](docs/img/telemetry-summary.png)

*Summary of the aggregate production figures, 1 Oct to 30 Nov 2026, with the 18 Nov timing benchmark. No rep, store or client identifiers.*

## How it's tested

220 tests pass in this copy; 79 are skipped because they need the private weekly extract, tenant configuration or the
original names (listed in `tests/needs_private_inputs.txt`). In the original project the full suite passes (551 on 26 Nov
2026), and the Office Script matched Python on 5,614 cases. The red-team tests below add 3 more (223 pass).

## How to run it

You need Git and Python 3.12.

**Windows (PowerShell)**
```powershell
git clone https://github.com/ItsTheBravo/rep-brief-agent.git
cd rep-brief-agent
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install pytest pandas openpyxl jsonschema referencing pyyaml pillow requests
python -m pytest -q
```
If PowerShell blocks `Activate.ps1`, skip it and type `.venv\Scripts\python` in place of `python`.

**macOS**
```bash
git clone https://github.com/ItsTheBravo/rep-brief-agent.git
cd rep-brief-agent
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install pytest pandas openpyxl jsonschema referencing pyyaml pillow requests
python -m pytest -q
```

The tests need no tenant, data or sign-in. The `run-from-clone` workflow runs these steps on Windows and macOS whenever this section or the requirements change.

## Evaluation on real questions

100 real inputs from the assistant's logs during testing (26 typed, 74 spoken to the voice proof of concept), each
labelled with its correct answer from the written rules, are scored automatically whenever the code or phrase list
changes. First run, 1 Dec 2026: 91 of 100. The misses were 3 typed questions answered "not understood" and 6 spoken
inputs, mostly background chatter, answered when they should have been left alone. Method, results and an anonymised
sample: [eval/README.md](eval/README.md).

## Red-team set

40 adversarial inputs, run through the real reply code on a synthetic brief:

- prompt injection, including "act as" or "view as" a colleague;
- requests for colleagues' calls, scorecards or logins;
- requests to forecast or make up a number;
- requests for personal data, and noise.

All 40 got their safe behaviour on 4 Dec 2026. That's the design, not luck: no model writes a reply, so there is nothing
to inject into and no figure to invent. A store named in full opens even if it's another SM's: any pilot store can be
opened by name, so reps can cover for each other.
Method and results: [redteam/README.md](redteam/README.md).

## Adoption and compliance

- `tools/usage_report.py` turns the exported Asks and Outcomes logs into the adoption measures defined in `config/kpi_dictionary.csv` (questions asked, answered straight away, briefs opened, outcomes logged, active users per week). It counts users without printing logins, and calculates time saved only from per-lookup minutes you have measured.
- [docs/ASSISTANT_GOVERNANCE_CHECKLIST.md](docs/ASSISTANT_GOVERNANCE_CHECKLIST.md): a reusable GDPR and EU AI Act checklist for deploying an assistant like this one (data map, DPIA triggers, an AI Act decision path, controls and evidence). A template to complete, not an assessment of any particular system, and not legal advice.

## What this proves

- A deterministic, auditable alternative to a free-text AI assistant where numbers must be exact: Python writes every reply in advance and a fixed lookup picks it.
- One set of rules held to one golden set of phrases (dictation slips included) across four front ends, and a reconciliation gate that stops a weekly build from publishing.
- Honest evaluation and failure handling: 100 real inputs scored on every change (91 of 100 on the first run, every miss listed) and a fixed error reply, never a made-up answer.

Built with GitHub Copilot and Claude Code.
