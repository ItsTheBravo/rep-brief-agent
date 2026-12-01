"""Score an assistant on an evaluation set of real questions, each labelled with its correct answer.

An engine adapter (tools/score_eval.py) answers each case; this module loads the set, compares each answer with the
label, summarises, keeps the results table and spots regressions. Standard library only.

The set is a CSV, one row per question (columns in FIELDS; eval/README.md explains each). A row gives the question
exactly as it was typed, or as the speech recogniser heard it; the state of the conversation when it was asked (the
store it was on, the list just shown and its question, an open call); and the correct answer. Correct answers are
labelled from the written rules and the store list, never from the assistant's own reply, so a change in behaviour
shows up as a failure instead of moving the answer key. A field with alternatives separates them with "|": an expected
status of "nocall|none" passes on either.
"""
from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Iterable

FIELDS = ("ID", "Channel", "Provenance", "Asked As", "Today", "Last Store", "Last Candidates", "Last Section",
          "Call Store", "Question", "Expected Status", "Expected Store", "Expected Section", "Allowed Candidates",
          "Must Include", "Expected Outcome", "Expected Line", "Agreed By Day", "Category", "Rule", "Decided By")
REQUIRED = ("ID", "Channel", "Question", "Expected Status", "Category", "Rule", "Decided By")
OPENS_A_STORE = frozenset({"store", "callstart", "callopen", "callend", "outcome"})   # answers that are about one store
LISTS = frozenset({"candidates", "otherchain"})                                     # answers that offer stores to pick
RESULT_FIELDS = ("Run At", "Engine", "Code", "Data", "Cases", "Passed", "Pass Rate", "Failed", "Note")
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def options(text: str) -> frozenset[str]:
    return frozenset(part.strip() for part in str(text or "").split("|") if part.strip())


@dataclass(frozen=True)
class Case:
    id: str
    channel: str
    question: str
    category: str
    statuses: frozenset[str]
    store: str = ""
    sections: frozenset[str] = frozenset()
    allowed: frozenset[str] = frozenset()
    must_include: str = ""
    outcome: str = ""
    line: int = 0
    agreed_day: str = ""
    asked_as: str = ""
    today: str = ""
    last_store: str = ""
    last_candidates: tuple[str, ...] = ()
    last_section: str = ""
    call_store: str = ""
    row: dict = field(default_factory=dict, compare=False, repr=False)


@dataclass(frozen=True)
class Answer:
    status: str                       # the assistant's status word; "ignore" when it chose not to answer
    store: str = ""
    section: str = ""
    candidates: tuple[str, ...] = ()
    outcome: str = ""
    line: int = 0                     # the checklist line an outcome was logged against
    agreed_by: str = ""               # ISO date


@dataclass(frozen=True)
class Result:
    case: Case
    got: Answer
    problems: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not self.problems


def case_from_row(row: dict) -> Case:
    cell = {name: str(row.get(name) or "").strip() for name in FIELDS}
    day = cell["Agreed By Day"].lower()
    if day and day not in WEEKDAYS:
        raise ValueError(f"{cell['ID']}: Agreed By Day {cell['Agreed By Day']!r} is not a weekday")
    return Case(id=cell["ID"], channel=cell["Channel"], question=str(row.get("Question") or ""),
                category=cell["Category"], statuses=options(cell["Expected Status"]), store=cell["Expected Store"],
                sections=options(cell["Expected Section"]), allowed=options(cell["Allowed Candidates"]),
                must_include=cell["Must Include"], outcome=cell["Expected Outcome"],
                line=int(cell["Expected Line"] or 0), agreed_day=day, asked_as=cell["Asked As"], today=cell["Today"],
                last_store=cell["Last Store"],
                last_candidates=tuple(key.strip() for key in cell["Last Candidates"].split("|") if key.strip()),
                last_section=cell["Last Section"], call_store=cell["Call Store"], row=dict(row))


def load_cases(path: Path) -> list[Case]:
    """Every row of the set, checked: required fields filled, IDs unique. Raises ValueError listing every problem."""
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = [name for name in FIELDS if name not in (reader.fieldnames or ())]
        if missing:
            raise ValueError(f"{path}: missing columns {missing}")
        rows = list(reader)
    problems, seen, cases = [], set(), []
    for number, row in enumerate(rows, start=2):
        empty = [name for name in REQUIRED if not str(row.get(name) or "").strip()]
        if empty:
            problems.append(f"line {number}: empty {empty}")
            continue
        if row["ID"] in seen:
            problems.append(f"line {number}: ID {row['ID']} used twice")
        seen.add(row["ID"])
        try:
            cases.append(case_from_row(row))
        except ValueError as error:
            problems.append(f"line {number}: {error}")
    if problems:
        raise ValueError("; ".join(problems))
    return cases


def check(case: Case, got: Answer) -> list[str]:
    """Why the answer is wrong, one item per reason; an empty list is a pass."""
    if got.status not in case.statuses:
        return [f"status {got.status!r}, expected {'|'.join(sorted(case.statuses))}"]
    problems = []
    if case.store and got.status in OPENS_A_STORE and got.store != case.store:
        problems.append(f"store {got.store or '(none)'}, expected {case.store}")
    if case.sections and got.status == "store" and got.section not in case.sections:
        problems.append(f"section {got.section!r}, expected {'|'.join(sorted(case.sections))}")
    if got.status in LISTS:
        if not got.candidates:
            problems.append("an empty list of stores")
        outside = sorted(set(got.candidates) - case.allowed) if case.allowed else []
        if outside:
            problems.append("listed stores outside the allowed set: " + ", ".join(outside))
        if case.must_include and case.must_include not in got.candidates:
            problems.append(f"the list leaves out {case.must_include}")
    if got.status == "outcome":
        if case.outcome and got.outcome.lower() != case.outcome.lower():
            problems.append(f"outcome {got.outcome!r}, expected {case.outcome!r}")
        if case.line and got.line != case.line:
            problems.append(f"checklist line {got.line}, expected {case.line}")
        if case.agreed_day:
            said = WEEKDAYS[date.fromisoformat(got.agreed_by).weekday()] if got.agreed_by else "(none)"
            if said != case.agreed_day:
                problems.append(f"agreed by {said}, expected {case.agreed_day}")
    return problems


def score(cases: Iterable[Case], answer: Callable[[Case], Answer]) -> list[Result]:
    """Each case answered and checked. An engine that raises fails that case; the run carries on."""
    results = []
    for case in cases:
        try:
            got = answer(case)
        except Exception as error:   # noqa: BLE001 - one broken case must not hide the others
            results.append(Result(case, Answer("error"), (f"{type(error).__name__}: {error}",)))
            continue
        results.append(Result(case, got, tuple(check(case, got))))
    return results


def summary(results: list[Result]) -> dict:
    def by(key: Callable[[Case], str]) -> dict[str, list[int]]:
        out: dict[str, list[int]] = {}
        for result in results:
            tally = out.setdefault(key(result.case), [0, 0])
            tally[0] += result.passed
            tally[1] += 1
        return dict(sorted(out.items()))

    passed = sum(result.passed for result in results)
    return {"cases": len(results), "passed": passed,
            "pass_rate": round(passed / len(results), 4) if results else 0.0,
            "by_channel": by(lambda case: case.channel), "by_category": by(lambda case: case.category),
            "failed": [result.case.id for result in results if not result.passed]}


def fingerprint(paths: Iterable[Path]) -> str:
    """A short hash of the files that decide the answers, so each results row says which code it scored."""
    digest = hashlib.sha256()
    for path in sorted(Path(p) for p in paths):
        digest.update(path.name.encode("utf-8"))
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:12]


def append_results(path: Path, stats: dict, engine: str, code: str, data: str, note: str = "",
                   when: datetime | None = None) -> None:
    """One row per run: aggregates and failed IDs only, never the questions."""
    path = Path(path)
    new = not path.exists()
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        if new:
            writer.writerow(RESULT_FIELDS)
        writer.writerow([(when or datetime.now()).strftime("%Y-%m-%d %H:%M"), engine, code, data, stats["cases"],
                         stats["passed"], f"{stats['pass_rate']:.1%}", " ".join(stats["failed"]), note])


def load_accepted(path: Path) -> set[str]:
    path = Path(path)
    return set(json.loads(path.read_text(encoding="utf-8"))["passing"]) if path.exists() else set()


def save_accepted(path: Path, results: list[Result], note: str = "") -> None:
    Path(path).write_text(json.dumps({"accepted_at": datetime.now().strftime("%Y-%m-%d %H:%M"), "note": note,
                                      "passing": sorted(r.case.id for r in results if r.passed)}, indent=1) + "\n",
                          encoding="utf-8")


def regressions(results: list[Result], accepted: Iterable[str]) -> tuple[list[str], list[str]]:
    """(cases that passed in the accepted baseline and fail now, cases that pass now and didn't then)."""
    accepted = set(accepted)
    passing = {result.case.id for result in results if result.passed}
    known = {result.case.id for result in results}
    return sorted((accepted & known) - passing), sorted(passing - accepted)


def describe(case: Case) -> str:
    parts = ["|".join(sorted(case.statuses))]
    if case.store:
        parts.append(case.store)
    if case.sections:
        parts.append("/".join(sorted(case.sections)))
    if case.must_include:
        parts.append(f"list includes {case.must_include}")
    if case.outcome:
        parts.append(f"{case.line or ''} {case.outcome}".strip() + (f" by {case.agreed_day}" if case.agreed_day else ""))
    return " ".join(parts)


def detail_markdown(results: list[Result], title: str) -> str:
    """Every case with what was expected and what came back. Holds the real questions: keep it private."""
    lines = [f"# {title}", "", "| ID | Channel | Category | Question | Expected | Got | Result |",
             "|---|---|---|---|---|---|---|"]
    for result in results:
        got = result.got
        shown = " ".join(filter(None, [got.status, got.store, got.section, "|".join(got.candidates),
                                       got.outcome]))
        cell = lambda text: str(text).replace("|", "/").replace("\n", " ")   # noqa: E731
        lines.append(f"| {result.case.id} | {cell(result.case.channel)} | {cell(result.case.category)} | "
                     f"{cell(result.case.question)} | {cell(describe(result.case))} | {cell(shown)} | "
                     f"{'pass' if result.passed else 'FAIL: ' + cell('; '.join(result.problems))} |")
    return "\n".join(lines) + "\n"
