# Rep brief assistant

A field-rep assistant for field sales managers. A rep types or dictates a store name ("I'm at Bannerc Lusk,
what's missing?") and gets that store's brief from this week's build: distribution gaps, last visit, KPIs against bonus
pass lines, talking points. It runs as a Copilot Studio agent in Teams, a Power App on the phone, and a morning Teams
card. This is an anonymised copy of a real work project: client, chain, brand, rep and colleague names are placeholders
(chains are tree names such as Bannerc and Bannerd; brands are BRANDD and Brand Spirit B to F; PFS is the previous
field-visit system), tenant identifiers are blank, and there is no real data.

**Status:** built for 21 field reps across two client teams and published in the organisation's Microsoft 365
tenant, where it is in testing: as of 4 Dec 2026 it has not been shared with the reps. See [docs/DESIGN.md](docs/DESIGN.md)
for the limits.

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
| Time to get a store brief | 0.8 minutes with the assistant against 7.2 without (timed with 5 reps; see the note below) |

Usage (users, briefs, questions, outcomes) is measured from the logs by `tools/usage_report.py`; no usage figures
are published here.

Note: the timing comes from a small benchmark of five reps, so treat it as indicative, not a population average.

## How it's tested

220 tests pass in this copy; 79 are skipped because they need the private weekly extract, tenant configuration or the
original names (listed in `tests/needs_private_inputs.txt`). In the original project the full suite passes (551 on 26 Nov
2026), and the Office Script matched Python on 5,614 cases.

```powershell
py -m pip install pytest pandas openpyxl
py -m pytest -q
```

## Evaluation on real questions

100 real inputs from the assistant's logs during testing (26 typed, 74 spoken to the voice proof of concept), each
labelled with its correct answer from the written rules, are scored automatically whenever the code or phrase list
changes. First run, 1 Dec 2026: 91 of 100. The misses were 3 typed questions answered "not understood" and 6 spoken
inputs, mostly background chatter, answered when they should have been left alone. Method, results and an anonymised
sample: [eval/README.md](eval/README.md).

## Adoption and compliance

- `tools/usage_report.py` turns the exported Asks and Outcomes logs into the adoption measures defined in `config/kpi_dictionary.csv` (questions asked, answered straight away, briefs opened, outcomes logged, active users per week). It counts users without printing logins, and calculates time saved only from per-lookup minutes you have measured.
- [docs/ASSISTANT_GOVERNANCE_CHECKLIST.md](docs/ASSISTANT_GOVERNANCE_CHECKLIST.md): a reusable GDPR and EU AI Act checklist for deploying an assistant like this one (data map, DPIA triggers, an AI Act decision path, controls and evidence). A template to complete, not an assessment of any particular system, and not legal advice.

## What it proves

A deterministic, auditable alternative to a free-text AI assistant for numbers that must be exact: single-source rules,
a reconciliation gate on every build, a golden set of phrases (including dictation slips) that every front end must pass,
and honest handling of failure, with a fixed error reply and never a made-up answer.
