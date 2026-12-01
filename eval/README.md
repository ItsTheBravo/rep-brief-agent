# Evaluation on real questions

The assistant is scored automatically on 100 real inputs, each labelled with its correct answer, whenever its code or
phrase list changes. The full set names real stores and reps, so it stays private. This folder holds the method, an
anonymised sample ([sample_anonymised.csv](sample_anonymised.csv), 30 of the 100) and the results. The scoring module is
[tools/eval_scoring.py](../tools/eval_scoring.py), the same file the private projects run, with its tests in
[tests/test_eval_scoring.py](../tests/test_eval_scoring.py).

## Where the 100 inputs came from

All come from the assistant's own logs, recorded during testing, across its two client versions and the offline voice
proof of concept ([voice-assistant-live](https://github.com/ItsTheBravo/voice-assistant-live)).

| Source | Inputs |
|---|---|
| Version A, typed into the Teams agent (question log, 25 and 26 Nov 2026): 17 by the owner while testing, 1 by a login outside the pilot | 18 |
| Version B, typed into the phone app (7) and the Teams agent (1) by the owner while testing (question log, 6 to 9 Nov 2026) | 8 |
| Version B, spoken to the voice proof of concept in test sessions (turn logs, 8 to 10 Nov 2026), exactly as its speech recogniser heard them: 32 scripted demo lines played into it repeatedly, 41 one-offs (questions, misheard commands such as "End coin" for "end call", and background chatter) and 1 line repeated on an open call | 74 |

Every distinct input is in, except button taps, a "#test" entry and two near-duplicate spoken variants left out to keep
the set at 100.

## How each answer was labelled

- From the written rules (the phrase list, the word map and the lookup rules in the build's SOP) and the store list,
  never from the assistant's reply, so a change in behaviour shows up as a failure instead of moving the answer key.
- 12 inputs the rules didn't settle were decided by the owner before scoring, in nine decisions. For example, a
  misheard store name passes if the right store opens or is in the "which store did you mean?" list, and background
  chatter must be left alone.
- Each input keeps the state of the conversation it was asked in: the store open, the list just shown, an open call.

## How it is scored

- Typed questions go through the reference answer function, the one the live agent's Office Script and the phone app
  are tested against case for case. Spoken inputs go through the voice layer around the same answers.
- An answer passes when:
  - its status is one of those allowed (for an outcome said with no call open, "no call open" or "not understood");
  - for an answer about one store, it is the right store and, where labelled, the right section;
  - a list to pick from names only allowed stores and includes the one meant;
  - an outcome has the right checklist line, outcome and agreed-by day.
- The stores are frozen at the build the questions were asked on. The phrase list, word map and code are always the
  current ones, and the lookup is rebuilt from them exactly as the weekly build does (a test checks this against each
  new build). So only a change to the code or config can move the score.
- A test runs with the rest of the suite before every weekly publish and fails if any input that passed in the accepted
  baseline fails. Each recorded run adds a row to a results table: the date, a hash of the code and config scored, the
  data, inputs, passes, pass rate and the IDs that failed. The table never holds a question.

## Results: first run, 1 December 2026

| Set | Inputs | Passed | Pass rate |
|---|---|---|---|
| Version A, typed | 18 | 15 | 83.3% |
| Version B, typed | 8 | 8 | 100% |
| Version B, spoken | 74 | 68 | 91.9% |
| **All** | **100** | **91** | **91%** |

| Category | Inputs | Passed |
|---|---|---|
| Call command misheard | 13 | 12 |
| Chatter or noise | 13 | 9 |
| Rep-level question (calls, KPIs, league table, next call) | 13 | 13 |
| Call command | 10 | 10 |
| Store by name | 10 | 10 |
| Store name abbreviated or misheard | 8 | 8 |
| Outcome said with no call open | 7 | 6 |
| Follow-up on the open store | 6 | 4 |
| Help and greetings | 6 | 5 |
| Chain not in that place | 3 | 3 |
| Out of scope | 3 | 3 |
| Pick from a list | 3 | 3 |
| Place with several stores | 3 | 3 |
| Another rep's store | 2 | 2 |

What failed:

- **3 typed questions** got the fixed "not understood" reply where the asker meant the store already open. "Share of
  shelf" isn't in the phrase list, although space share is one of the store's KPIs; "top 3 products last visit" wasn't
  taken as a follow-up; "what else can you tell me" wasn't taken as a request for help. Each failed safe: the fixed reply,
  not a guess.
- **6 spoken inputs** were answered when they should have been left alone or refused: 4 pieces of background chatter
  (answered with one of the rep's own stores, or the open store's priorities or talking points), a garbled outcome with
  no call open (answered with the day's calls), and the recogniser's echo "Start call, end call, end call" with no store
  open (answered "that isn't one of your stores", with no figures).
- None of the 100 answers opened another rep's store.

The weakest area is chatter: 9 of 13 chatter or noise inputs were correctly left alone.

## The anonymised sample

[sample_anonymised.csv](sample_anonymised.csv) holds 30 of the 100: all 9 failures and at least one input from every
category. Store, town, chain and rep names are placeholders (`[chain A]`, `[town 1]`, `[rep]`), and misheard names say so
(`[chain B, misheard]`). Columns: ID, version, channel, who it was asked as, the conversation state, category, the
question, the correct answer, the result, and whether the written rules or the owner decided the answer.

## Run it

In the private projects, `py tools/score_eval.py` scores the set and records the run, `--accept` makes a reviewed
change's passes the new baseline, and the test runs with the rest of the suite. In this copy,
`py -m pytest -q tests/test_eval_scoring.py` checks the scorer's rules and runs a small demo through the real lookup on
synthetic stores, which reproduces one of the real misses ("share of shelf").
