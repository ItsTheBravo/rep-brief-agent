"""Render morning Teams cards (data/cards/<date>.json) to PNG previews with the official Adaptive Cards renderer.

The `adaptivecards` npm package (v3) is read from a local folder and inlined into a standalone HTML page, so the
page makes no network requests. The page is opened in Microsoft Edge through Playwright with a Teams light host
config, in a 420 px column to match a phone. The script exits with code 1 if the renderer reports problems,
any text is clipped, or the page tries to fetch anything.

One-off setup, outside the repo (NODE_OPTIONS=--use-system-ca if npm hits the corporate TLS proxy):
    mkdir %TEMP%\\ac_render & cd /d %TEMP%\\ac_render & npm install adaptivecards@3

Usage (from Rep_Brief):
    py tools\\render_teams_cards.py                    # earliest date: busiest SM plus Alex Archer
    py tools\\render_teams_cards.py --date 2026-10-26 --sm "Jamie Brook" --sm "Dana Dale"
    py tools\\render_teams_cards.py --ac-dir D:\\somewhere\\ac_render  # or set AC_RENDER_DIR
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
CARDS_DIR = ROOT / "data" / "cards"
OUT_DIR = ROOT / "teams_card"
ALSO = "Alex Archer"
DIST_JS = Path("node_modules") / "adaptivecards" / "dist" / "adaptivecards.min.js"

# Teams light host config, from microsoft/AdaptiveCards samples/HostConfig/microsoft-teams-light.json (MIT licence);
# the sample's factSet "warp" typo is corrected to "wrap".
_TEXT = {
    "default": {"default": "#ff252424", "subtle": "#bf252424"},
    "dark": {"default": "#252424", "subtle": "#bf252424"},
    "light": {"default": "#ffffff", "subtle": "#fff3f2f1"},
    "accent": {"default": "#6264a7", "subtle": "#8b8cc7"},
    "good": {"default": "#92c353", "subtle": "#e592c353"},
    "warning": {"default": "#f8d22a", "subtle": "#e5f8d22a"},
    "attention": {"default": "#c4314b", "subtle": "#e5c4314b"},
}
_FONT_SIZES = {"small": 12, "default": 14, "medium": 14, "large": 18, "extraLarge": 24}
_FONT_WEIGHTS = {"lighter": 200, "default": 400, "bolder": 600}
TEAMS_LIGHT = {
    "choiceSetInputValueSeparator": ",",
    "supportsInteractivity": True,
    "spacing": {"small": 8, "default": 12, "medium": 16, "large": 20, "extraLarge": 24, "padding": 16},
    "separator": {"lineThickness": 1, "lineColor": "#EEEEEE"},
    "imageSizes": {"small": 32, "medium": 52, "large": 100},
    "fontTypes": {
        "default": {"fontFamily": "'Segoe UI', Tahoma, Geneva, Verdana, sans-serif", "fontSizes": _FONT_SIZES,
                    "fontWeights": _FONT_WEIGHTS},
        "monospace": {"fontFamily": "'Courier New', Courier, monospace", "fontSizes": _FONT_SIZES,
                      "fontWeights": _FONT_WEIGHTS},
    },
    "textStyles": {"heading": {"fontType": "default", "size": "large", "weight": "bolder", "color": "default",
                               "isSubtle": False}},
    "textBlock": {"headingLevel": 2},
    "containerStyles": {
        "default": {"foregroundColors": _TEXT, "borderColor": "#CCCCCC", "backgroundColor": "#ffffff"},
        "emphasis": {"foregroundColors": _TEXT, "borderColor": "#666666", "backgroundColor": "#fff9f8f7"},
        "accent": {"foregroundColors": _TEXT, "borderColor": "#62A8F7", "backgroundColor": "#C7DEF9"},
        "good": {"foregroundColors": _TEXT, "borderColor": "#69E569", "backgroundColor": "#CCFFCC"},
        "attention": {"foregroundColors": _TEXT, "borderColor": "#FF764C", "backgroundColor": "#FFC5B2"},
        "warning": {"foregroundColors": _TEXT, "borderColor": "#FFBC51", "backgroundColor": "#FFE2B2"},
    },
    "actions": {"maxActions": 6, "spacing": "Default", "buttonSpacing": 8,
                "showCard": {"actionMode": "Inline", "inlineTopMargin": 16, "style": "emphasis"},
                "preExpandSingleShowCardAction": False, "actionsOrientation": "Horizontal", "actionAlignment": "Left"},
    "adaptiveCard": {"allowCustomStyle": False},
    "imageSet": {"imageSize": "Medium", "maxImageHeight": 100},
    "factSet": {"title": {"size": "Default", "color": "Default", "isSubtle": False, "weight": "Bolder", "wrap": True},
                "value": {"size": "Default", "color": "Default", "isSubtle": False, "weight": "Default", "wrap": True},
                "spacing": 16},
}

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Rep Brief morning card preview</title>
<style>
html, body { margin: 0; background: #f5f5f5; }
#frame { display: inline-block; padding: 12px; background: #f5f5f5; }
#column { width: @@WIDTH@@px; }
.sender { font: 12px 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; color: #616161; margin: 0 0 4px 2px; }
.sender b { color: #242424; font-weight: 600; margin-right: 8px; }
#card { background: #ffffff; border-radius: 6px; box-shadow: 0 1px 2px rgba(0, 0, 0, 0.14); overflow: hidden; }
@@CSS@@
</style>
<script>@@ADAPTIVECARDS_JS@@</script>
</head>
<body>
<div id="frame"><div id="column"><div class="sender"><b>Workflows</b>07:00</div><div id="card"></div></div></div>
<script>
(function () {
  var out = { parseIssues: [], validationIssues: [], error: null };
  try {
    var card = new AdaptiveCards.AdaptiveCard();
    card.hostConfig = new AdaptiveCards.HostConfig(@@HOST_CONFIG@@);
    card.onExecuteAction = function () {};
    var context = new AdaptiveCards.SerializationContext();
    card.parse(@@CARD@@, context);
    for (var i = 0; i < context.eventCount; i++) { out.parseIssues.push(context.getEventAt(i).message); }
    var results = card.validateProperties();
    for (var j = 0; j < results.validationEvents.length; j++) {
      out.validationIssues.push(results.validationEvents[j].message);
    }
    var element = card.render();
    if (!element) { throw new Error("render() returned nothing"); }
    document.getElementById("card").appendChild(element);
  } catch (e) {
    out.error = String((e && e.stack) || e);
  }
  window.__render = out;
})();
</script>
</body>
</html>
"""

CHECK_DOM = """() => {
  const blocks = [...document.querySelectorAll('#card .ac-textBlock')];
  return {
    cards: document.querySelectorAll('#card .ac-adaptiveCard').length,
    columnSets: document.querySelectorAll('#card .ac-columnSet').length,
    textBlocks: blocks.length,
    clipped: blocks.filter(b => b.scrollWidth > b.clientWidth + 1 || b.scrollHeight > b.clientHeight + 1)
                   .map(b => b.innerText),
  };
}"""


def find_dist(ac_dir: Path) -> Path:
    """Accept the npm folder, the package folder, its dist folder or the .js file itself."""
    for candidate in (ac_dir, ac_dir / DIST_JS, ac_dir / "dist" / DIST_JS.name, ac_dir / DIST_JS.name):
        if candidate.is_file():
            return candidate
    raise SystemExit(f"adaptivecards.min.js not found under {ac_dir}. Run 'npm install adaptivecards@3' there, "
                     "or pass --ac-dir / set AC_RENDER_DIR.")


def json_for_script(value) -> str:
    return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c")


def build_page(card: dict, js: str, css: str, width: int) -> str:
    js = re.sub(r"</(script)", r"<\\/\1", js, flags=re.IGNORECASE)
    if "<!--" in js:
        raise SystemExit("adaptivecards.min.js contains '<!--'; it cannot be inlined safely")
    page = PAGE.replace("@@WIDTH@@", str(width)).replace("@@CSS@@", css.replace("</", "<\\/"))
    page = page.replace("@@HOST_CONFIG@@", json_for_script(TEAMS_LIGHT)).replace("@@CARD@@", json_for_script(card))
    return page.replace("@@ADAPTIVECARDS_JS@@", js)  # last, so placeholders inside the library are never touched


def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", re.sub(r"['\u2019]", "", text)).strip("_")


def pick(doc: dict, wanted: list[str]) -> list[dict]:
    by_sm = {entry["sm"]: entry for entry in doc["cards"]}
    if wanted:
        missing = [sm for sm in wanted if sm not in by_sm]
        if missing:
            raise SystemExit(f"No card on {doc['date']} for: {', '.join(missing)}. On that day: {', '.join(by_sm)}")
        return [by_sm[sm] for sm in wanted]
    # Busiest SM; on a tie prefer someone other than ALSO, who is rendered anyway.
    busiest = min(doc["cards"], key=lambda entry: (-entry["calls"], entry["sm"] == ALSO, entry["sm"]))
    return [busiest] + ([by_sm[ALSO]] if ALSO in by_sm and busiest["sm"] != ALSO else [])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--ac-dir", type=Path,
                        default=Path(os.environ.get("AC_RENDER_DIR") or Path(os.environ["TEMP"]) / "ac_render"),
                        help="folder where 'npm install adaptivecards@3' was run (default: AC_RENDER_DIR or %%TEMP%%\\ac_render)")
    parser.add_argument("--date", help="cards file date, YYYY-MM-DD (default: the earliest file in data/cards)")
    parser.add_argument("--sm", action="append", default=[], help="SM to render (repeatable)")
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    parser.add_argument("--width", type=int, default=420, help="card column width in CSS pixels")
    args = parser.parse_args()

    files = sorted(CARDS_DIR.glob("*.json"))
    if not files:
        raise SystemExit(f"No cards in {CARDS_DIR}: run tools/build_rep_brief_extract.py first")
    path = CARDS_DIR / f"{args.date}.json" if args.date else files[0]
    if not path.is_file():
        raise SystemExit(f"{path} not found. Dates available: {', '.join(p.stem for p in files)}")
    doc = json.loads(path.read_text(encoding="utf-8"))
    chosen = pick(doc, args.sm)

    js_path = find_dist(args.ac_dir)
    js = js_path.read_text(encoding="utf-8")
    css_path = js_path.with_name("adaptivecards.css")
    css = css_path.read_text(encoding="utf-8") if css_path.is_file() else ""
    args.out.mkdir(parents=True, exist_ok=True)
    print(f"Renderer: {js_path}")

    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": args.width + 64, "height": 900}, device_scale_factor=2)
        requested: list[str] = []
        context.route("**/*", lambda route: (requested.append(route.request.url), route.abort()))
        for entry in chosen:
            page = context.new_page()
            page_errors: list[str] = []
            page.on("pageerror", lambda error, sink=page_errors: sink.append(str(error)))
            page.on("console", lambda message, sink=page_errors: sink.append(message.text)
                    if message.type == "error" else None)
            page.set_content(build_page(entry["card"], js, css, args.width), wait_until="load")
            page.evaluate("document.fonts.ready.then(() => true)")
            result = page.evaluate("window.__render")
            dom = page.evaluate(CHECK_DOM)
            png = args.out / f"preview_{slug(entry['sm'])}_{doc['date']}.png"
            page.locator("#frame").screenshot(path=str(png))
            page.close()

            expected_rows = sum(1 for element in entry["card"]["body"] if element["type"] == "ColumnSet")
            issues = [*page_errors, *(result or {}).get("parseIssues", []), *(result or {}).get("validationIssues", [])]
            if not result or result.get("error"):
                issues.append(f"render error: {(result or {}).get('error')}")
            if dom["cards"] != 1 or dom["columnSets"] != expected_rows:
                issues.append(f"rendered {dom['cards']} card(s) and {dom['columnSets']} call rows, "
                              f"expected 1 and {expected_rows}")
            issues += [f"clipped text: {text!r}" for text in dom["clipped"]]
            problems += [f"{entry['sm']}: {issue}" for issue in issues]
            print(f"{png}  ({entry['sm']}, {entry['calls']} calls, {dom['columnSets']} rows, "
                  f"{dom['textBlocks']} text blocks, {png.stat().st_size:,} bytes)")
        browser.close()
    problems += [f"blocked network request: {url}" for url in requested]
    for problem in problems:
        print(f"PROBLEM {problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
