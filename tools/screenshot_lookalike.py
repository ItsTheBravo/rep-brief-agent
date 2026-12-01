"""Capture phone-size (390 x 844) screenshots of the Power App look-alike for review.

Uses the installed Microsoft Edge through Playwright (no browser download):

    py tools/screenshot_lookalike.py
"""
from __future__ import annotations

import json
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "prototypes" / "powerapp_lookalike.html"
BRIEF = ROOT / "data" / "brief.json"
OUT = ROOT / "prototypes" / "screenshots"
VIEWPORT = {"width": 390, "height": 844}


def ask(page, text):
    page.fill("#ask-input", text)
    page.press("#ask-input", "Enter")
    page.wait_for_timeout(150)
    return page.locator(".msg.app").last


def main() -> None:
    brief = json.loads(BRIEF.read_text(encoding="utf-8"))
    alex = "Alex Archer"
    with_priorities = next(s for s in brief["stores"] if s["sm"] == alex
                           and any(t["section"] == "Priorities" and t["lines"] for t in s["tiles"]))
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.png"):
        old.unlink()
    errors: list[str] = []
    shots = []

    def shot(page, name):
        page.wait_for_timeout(120)
        page.screenshot(path=OUT / name)
        shots.append(name)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport=VIEWPORT, device_scale_factor=2, is_mobile=True, has_touch=True)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(PAGE.as_uri())
        page.wait_for_selector(".msg.app")
        shot(page, "01_opener.png")

        reply = ask(page, "I'm at Bannerc Lusk, what do I need to know?")
        shot(page, "02_birch_lusk_brief.png")
        reply.locator(".tile[data-section=KPIs]").evaluate("t => t.scrollIntoView({block: 'start'})")
        shot(page, "03_birch_lusk_kpis.png")
        reply.locator(".tile[data-section=Talk]").evaluate("t => t.scrollIntoView({block: 'start'})")
        shot(page, "04_birch_lusk_talking_points.png")

        ask(page, "I'm in Bannern Rush, what is my distribution")
        shot(page, "05_pine_rush_asks_which_store.png")

        reply = ask(page, f"{with_priorities['key']} what are my priorities")
        line = reply.locator(".tile[data-section=Priorities] .line").first
        line.locator(".log-outcome").click()
        line.locator(".outcome .chip", has_text="Agreed").click()
        line.locator("input[aria-label=Note]").fill("Manager to order Monday")
        line.evaluate("l => l.scrollIntoView({block: 'start'})")
        shot(page, "06_log_outcome.png")
        line.locator(".save").click()
        shot(page, "07_outcome_logged.png")

        ask(page, "my calls today")
        shot(page, "08_todays_calls.png")

        page.click("#log-button")
        shot(page, "09_pilot_log.png")
        browser.close()
    if errors:
        raise SystemExit("Page errors: " + "; ".join(errors))
    print(f"Wrote {len(shots)} screenshots to {OUT}")


if __name__ == "__main__":
    main()
