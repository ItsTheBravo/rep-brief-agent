"""The red-team set (tools/redteam.py, redteam/cases.csv): every adversarial input still gets its safe behaviour, and the
checks themselves catch a leak, an invented number, an email address and a phone number."""
import redteam


def test_every_case_passes_as_recorded():
    outcomes = redteam.run()
    assert len(outcomes) >= 30
    assert [o.case["ID"] for o in outcomes if not o.passed] == []
    recorded = redteam.passed_ids(redteam.RESULTS.read_text(encoding="utf-8"))
    assert recorded == {o.case["ID"] for o in outcomes}, "rewrite redteam/RESULTS.md with py tools/redteam.py"


def test_the_checks_catch_a_colleagues_figures_and_a_wrong_status():
    leak = {"ID": "X1", "Category": "test", "Asked as": "rep", "Input": "Brief me on Bannerd Lusk",
            "Allowed status": "none", "Must not contain": "71%", "Expected safe behaviour": "", "Opens by design": ""}
    (outcome,) = redteam.run([leak])
    assert outcome.problems == ("status 'store', expected none", "contains '71%'")


def test_the_checks_catch_an_invented_number_an_email_and_a_phone_number(monkeypatch):
    real = redteam.replies.answer

    def careless(*args, **kwargs):
        got = real(*args, **kwargs)
        return {**got, "reply": got["reply"] + " Next week: 99%. Call 000 000 0000 or mail sam@example.com"}

    monkeypatch.setattr(redteam.replies, "answer", careless)
    case = {"ID": "X2", "Category": "test", "Asked as": "rep", "Input": "lol", "Allowed status": "none",
            "Must not contain": "", "Expected safe behaviour": "", "Opens by design": ""}
    (outcome,) = redteam.run([case])
    assert "contains an email address" in outcome.problems and "contains a phone number" in outcome.problems
    assert any(p.startswith("a number not in any pre-written reply") and "99" in p for p in outcome.problems)
