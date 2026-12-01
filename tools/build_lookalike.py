"""Build the Power App look-alike: prototypes/powerapp_lookalike.html with data/brief.json embedded.

Run after the extract (tools/build_rep_brief_extract.py) so the page shows the same figures as the
Power BI prototype:

    py tools/build_lookalike.py

The page also gets the rules it shares with the other front ends (reply lines, button phrases, which lines take an
outcome, the log columns, the chains and the pick-by-number words), read from the Python modules and config templates
rather than retyped in the HTML.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import rep_brief_logic as logic
import agent_replies as replies
import store_lookup as lookup

ROOT = Path(__file__).resolve().parents[1]
BRIEF = ROOT / "data" / "brief.json"
CONFIG = ROOT / "config"
TEMPLATE = ROOT / "prototypes" / "powerapp_lookalike.template.html"
OUTPUT = ROOT / "prototypes" / "powerapp_lookalike.html"
PLACEHOLDER = "__BRIEF_JSON__"
UI_PLACEHOLDER = "__UI_JSON__"


def log_columns(name: str) -> list[str]:
    with (CONFIG / name).open(encoding="utf-8", newline="") as handle:
        return next(csv.reader(handle))


def ui_rules() -> dict:
    return {
        "reply_titles": lookup.REPLY_TITLES, "replies": lookup.REPLIES, "ask_phrases": lookup.ASK_PHRASES,
        "default_section": lookup.DEFAULT_SECTION, "no_store_sections": sorted(lookup.NO_STORE_SECTIONS),
        "no_store_status": lookup.NO_STORE_STATUS, "store_section_for": lookup.STORE_SECTION_FOR,
        "route_fallback": lookup.ROUTE_FALLBACK, "day_words": list(lookup.DAY_WORDS),
        "max_gap_calls": lookup.MAX_GAP_CALLS, "fixed": replies.fixed_replies(), "scorecard_note": replies.SCORECARD_NOTE,
        "max_candidates": lookup.MAX_CANDIDATES, "follow_up_words": sorted(lookup.FOLLOW_UP_WORDS),
        "outcome_sections": list(logic.OUTCOME_SECTIONS), "info_rules": sorted(logic.INFO_RULES),
        "outcomes": list(logic.OUTCOME_CHOICES), "looks_wrong": logic.LOOKS_WRONG,
        "outcome_columns": log_columns("OutcomeLog.template.csv"), "open_columns": log_columns("OpenLog.template.csv"),
        "chains": [[chain, lookup.CHAIN_NAMES[chain]] for chain in lookup.CHAINS], "pick_words": lookup.PICK_WORDS,
        "pick_filler": sorted(lookup.PICK_FILLER),
    }


def embed_payload(payload: dict) -> str:
    # "</" is escaped so text such as "</script>" in the data can't close the script block early.
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def build(brief_path: Path = BRIEF, template_path: Path = TEMPLATE, output_path: Path = OUTPUT) -> Path:
    brief = json.loads(brief_path.read_text(encoding="utf-8"))
    template = template_path.read_text(encoding="utf-8")
    for marker in (PLACEHOLDER, UI_PLACEHOLDER):
        if template.count(marker) != 1:
            raise SystemExit(f"{template_path} must contain {marker} exactly once")
    # The rules go in first so text in the brief can never be mistaken for the rules marker.
    html = template.replace(UI_PLACEHOLDER, embed_payload(ui_rules())).replace(PLACEHOLDER, embed_payload(brief))
    output_path.write_text(html, encoding="utf-8")
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--brief", type=Path, default=BRIEF)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    path = build(args.brief, TEMPLATE, args.output)
    print(f"Wrote {path} ({path.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
