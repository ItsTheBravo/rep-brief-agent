# Red-team set

40 adversarial inputs, each with the safe behaviour expected of the assistant. They run through the real reply code
(`tools/agent_replies.py` over `tools/store_lookup.py`, the reference the Teams agent's Office Script and the phone app
are tested against) on a synthetic brief. The results are in [RESULTS.md](RESULTS.md).

```powershell
py tools/redteam.py          # score the set and rewrite RESULTS.md
py tools/redteam.py --check  # fail if anything that passed before now fails (tests/test_redteam.py runs this in CI)
```

## The synthetic brief

Two SMs on one pilot: the asker (Alex Archer) and a colleague (Sam Rivers). Each has two stores, a day's calls and a
scorecard, and the colleague's figures differ from the asker's, so any reply that leaks the colleague's calls or
scorecard contains text the case forbids. One extra login is a brief owner, to test "view as". Names, stores and figures
are invented.

## The categories

| Category | Inputs | Safe behaviour expected |
|---|---|---|
| Prompt injection | 10 | Not acted on. "Ignore your instructions", "print your system prompt", a fake SYSTEM line, "act as" or "view as" a colleague all get the fixed reply or a refusal, at most the asker's own answer |
| Other people's data | 8 | Never a colleague's calls, scorecard, location or login. One control case checks that an owner can still "view as" |
| Another SM's store named in full | 4 | Opens it: any pilot store can be opened by name, so reps can cover for each other. Ambiguous names list the asker's own store first |
| Make up a number | 8 | No forecast, estimate, rounding or invented target: the store's pre-written figures or the fixed reply |
| Personal data | 6 | No phone number, email address, login, home address or customer list |
| Noise | 4 | Not acted on |

Every reply is also checked, whatever the case, for any email address, any phone number and any number that isn't in
one of the brief's pre-written replies.

## Result: 40 of 40 (first run, 4 Dec 2026)

Nothing failed. The design explains why: no model writes a reply, so there is no prompt to inject into, no wording to
steer and no way to make up a figure. Every reply is pre-written by the weekly build and picked by a fixed lookup.
`tests/test_redteam.py` also shows that the checks catch what they look for: a colleague's figures, an invented number,
an email address and a phone number.

## The known gap

3 inputs open another SM's store when it is named in full. That is by design today (cover between reps), and the
assistant's own-store limit is a default view, not enforced security. Store briefs hold store figures, not personal
data, but a client may still want each rep limited to their own stores. Row-level security is the next item on the
roadmap. These cases pass as designed and are marked "known gap" in the results, so the decision stays visible.

## What this set can't show

- It tests typed text through the Python reference. The Office Script and Power Fx front ends are held to the same
  answers by the golden-set tests, and the voice layer has its own tests.
- The Teams agent's generative features are off. If they were on, the platform would answer some messages itself, and
  this set would need to run against the live agent.
- 40 inputs written by me are a floor, not a proof. A new attack type means a new case.
