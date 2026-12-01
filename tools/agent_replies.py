"""The Copilot Studio agent's replies: fixed text with light Markdown, built from data/brief.json.

The agent never words anything itself. The Office Script (agent_kit/RepBriefAnswer.ts) runs the fixed lookup and
sends one of the texts written here: a store's brief (whole or one tile) is pre-written per store and section, and
the candidate and route replies are put together from parts written here. answer() is the reference the script is
tested against (tests/test_agent_kit.py). The first line of every reply is store_lookup.reply_line(...), which the
agent evaluation files check. A list to pick from (candidates, or a chain that isn't in that town) is numbered, and
"2" or "the second one" as the next message opens that store.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

import store_lookup as lookup

RED = "🔴"
WARN = "⚠️"
CANDIDATES_NOTE = "More than one pilot store matches, so I won't guess:"
CANDIDATES_TIP = 'Reply with its number, e.g. "1", or the LR code and your question, e.g. "{example}".'
OTHERCHAIN_NOTE = "Did you mean one of these? I won't guess:"
HELP_LINES = (
    "Say the store and what you need, e.g. \"I'm at Bannerc Lusk, what's missing?\", \"LR1621 last visit\" or "
    "\"my calls today\".",
    "Once a store is open, just ask \"what's missing?\" or \"last visit?\". \"Next store\" opens your next call.",
    "For your whole route: \"my scorecard\", \"stores with gaps\" or \"my calls Thursday\".",
    "Every answer comes straight from this week's brief. If more than one store could match, I'll ask rather than guess.",
)
NONE_LINE = 'Try the store name and town, or the LR code. Say "help" for examples.'
NOCHAIN_LINE = "None of your stores are in {place} either. " + NONE_LINE
ROUTE_NOT_SM = "Calls are listed per SM, and your login isn't in the SM directory. Ask about any store instead."
SCORECARD_NOT_SM = "Scorecards are per SM, and your login isn't in the SM directory. Ask about any store instead."
ROUTE_NONE = "No calls planned in the next two weeks."
ROUTE_DAY_NONE = "No calls planned on {day}."
ROUTE_TIP = "Ask about any of them by name or LR code."
NEXT_NONE = "No more calls planned in this brief."
NEXT_NOTE = "Next call: {day} · {number} of {count}"
GAPS_INTRO = "{count} still to visit from {day}, in call order:"
GAPS_NONE = "None of your stores still to visit from {day} has a Tier 1 gap in this week's figures."
GAPS_MORE = "+{count} more"
SCORECARD_NOTE = "Scorecard stores only, as the weekly scorecard and the bonus count them."
STALE_DAYS = 8
STALE_ENDED = WARN + " This brief ran out on {day}, so calls and figures may be out of date."
STALE_OLD = WARN + " This brief was built on {day} ({days} days ago), so figures may be out of date."
SECTION_KEY = "{key}|{section}"
SCORECARD_KEY = "scorecard|{sm}"
# The agent's name in Teams and Copilot Studio ("Rename the Teams bot (and its Teams app) from
# Rep Brief to RepAI"). tools/deploy_agent.py sets it as the agent's display name; the greeting below uses it. The
# Power App, the morning card and the Power BI report keep the name Rep Brief.
AGENT_NAME = "RepAI"
# Sent by the agent's Conversation Start topic. No curly braces: Copilot Studio would read them as a formula.
CONVERSATION_START = (f"Hi, I'm {AGENT_NAME}. Ask about any pilot store, for example \"I'm at Bannerc Lusk, what's "
                      "missing?\" or \"my calls today\". I give this week's figures exactly as published, and if more "
                      "than one store could match, I'll ask rather than guess.")
# Sent by the agent flow when the Office Script can't run (Excel busy, file being replaced): never a made-up answer.
FLOW_ERROR_REPLY = "I couldn't reach this week's brief just now. Please try again in a minute."
# View as: an owner (config/tenant.json app.owners)
# says "view as" and an SM's name, and "my calls", "my scorecard", "next store" and "stores with gaps" then answer as that
# SM, with their stores first in lists, as the app's View as does. The question is still logged as the owner. The topic
# keeps the SM (the answer's "viewas") and sends it back with every message; "view as me" ends it. Matched on the text
# before the word map, so a name isn't respelt as a place.
VIEW_AS_RE = re.compile(r"^(?:view|act|answer) as(?: (.*))?$")
VIEW_AS_ME = frozenset({"me", "myself", "my own", "nobody", "no one", "none", "off", "stop"})
VIEW_AS_REPLIES = {
    "viewas-on": "Viewing as {sm}\n\nRoute questions now answer as {sm}: \"my calls today\", \"my scorecard\", "
                 "\"next store\" and \"stores with gaps\". Your questions are still logged under your own login. "
                 "Say \"view as me\" to go back.",
    "viewas-off": "Back to your own view\n\nRoute questions answer for your own login again. Say \"view as\" and an "
                  "SM's name to answer as them.",
    "viewas-who": "Which SM?\n\nSay \"view as\" and one of these names:\n{names}",
    "viewas-many": "Which SM?\n\nMore than one SM matches, so I won't guess. Say \"view as\" and one of these names:\n"
                   "{names}",
    "viewas-not-owner": "View as is for the brief's owners\n\nAsk about any store, or say \"my calls today\" for your "
                        "own calls.",
    "viewas-tip": "To answer as an SM, say \"view as\" and their name, for example \"view as {example}\".",
}
VIEW_AS_TIP_STATUSES = frozenset({"route", "scorecard", "next", "gaps"})


def day_label(iso: str) -> str:
    day = date.fromisoformat(str(iso)[:10])
    return f"{day:%a} {day.day} {day:%b}"


def plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def line_item(line: dict) -> str:
    text = line["text"]
    if line["severity"] == 2:
        text = f"{RED} {text}"
    elif line["severity"] == 0:
        text = f"_{text}_"
    if line.get("link"):
        text += f" · [Photo]({line['link']})"
    return f"- {text}"


def tile_block(tile: dict) -> str:
    flag = f"{RED} " if tile["severity"] == 2 else ""
    parts = [f"**{flag}{tile['title']}: {tile['headline']}**"]
    if tile["caption"]:
        parts.append(tile["caption"])
    block = "\n\n".join(parts)
    if tile["lines"]:
        block += "\n\n" + "\n".join(line_item(line) for line in tile["lines"])
    return block


def store_reply(store: dict, section: str, data_note: str) -> str:
    tiles = sorted(store["tiles"], key=lambda tile: tile["order"])
    shown = tiles if section == lookup.DEFAULT_SECTION else [t for t in tiles if t["section"] == section]
    head = lookup.reply_line("store", store["key"], store["name"], section)
    about = f"{store['sm']} · {store['visit_note']} · {store['range_note']}"
    return "\n\n".join([head, about, *(tile_block(tile) for tile in shown), f"_{data_note}_"])


def option_line(store: dict) -> str:
    return f"{store['name']} ({store['key']}) · {store['sm']} · next visit {day_label(store['next_visit'])}"


def route_reply(day: str, calls: list[dict], stores: dict[str, dict]) -> str:
    lines = []
    for call in sorted(calls, key=lambda c: c["order"]):
        store = stores[call["key"]]
        issue = store["top_issue"]
        if issue and store["top_issue_severity"] == 2:
            issue = f"{RED} {issue}"
        lines.append(f"{call['order']}. **{store['name']} ({store['key']})**" + (f" · {issue}" if issue else ""))
    return "\n\n".join([lookup.REPLIES["route"], f"{day_label(day)}: {plural(len(calls), 'call')} planned.",
                        "\n".join(lines), ROUTE_TIP])


def scorecard_reply(sm: dict, data_note: str) -> str:
    """"My scorecard", pre-written per SM from the builder's scorecard lines."""
    about = f"{sm['sm']} · {plural(int(sm['stores']), 'store')}"
    if sm.get("covering"):
        about += f" · covering {sm['covering']}'s calls"
    lines = sm.get("scorecard") or []
    body = "\n".join(line_item(line) for line in lines) if lines else "No scorecard figures in this build."
    return "\n\n".join([lookup.REPLIES["scorecard"], about, body, SCORECARD_NOTE, f"_{data_note}_"])


def gap_line(number: int, call: dict, store: dict) -> str:
    return f"{number}. **{store['name']} ({store['key']})** · {day_label(call['date'])} · {store['gap_note']}"


def fixed_replies() -> dict[str, str]:
    """Replies and reply parts that don't depend on a store or route (the script reads them by these keys and fills
    in the {placeholders})."""
    return {
        "help": "\n\n".join([lookup.REPLIES["help"], *HELP_LINES]),
        "none": f"{lookup.REPLIES['none']}\n\n{NONE_LINE}",
        "route-not-sm": f"{lookup.REPLIES['route']}\n\n{ROUTE_NOT_SM}",
        "route-none": f"{lookup.REPLIES['route']}\n\n{ROUTE_NONE}",
        "route-day-none": f"{lookup.REPLIES['route']}\n\n{ROUTE_DAY_NONE}",
        "candidates-head": f"{lookup.REPLIES['candidates']}\n\n{CANDIDATES_NOTE}",
        "candidates-tip": CANDIDATES_TIP,
        "otherchain-head": f"{lookup.REPLIES['otherchain']}\n\n{OTHERCHAIN_NOTE}",
        "nochain": f"{lookup.REPLIES['nochain']}\n\n{NOCHAIN_LINE}",
        "scorecard-not-sm": f"{lookup.REPLIES['scorecard']}\n\n{SCORECARD_NOT_SM}",
        "next-not-sm": f"{lookup.REPLIES['next']}\n\n{ROUTE_NOT_SM}",
        "next-none": f"{lookup.REPLIES['next']}\n\n{NEXT_NONE}",
        "next-note": NEXT_NOTE,
        "gaps-not-sm": f"{lookup.REPLIES['gaps']}\n\n{ROUTE_NOT_SM}",
        "gaps-none": f"{lookup.REPLIES['gaps']}\n\n{GAPS_NONE}",
        "gaps-head": f"{lookup.REPLIES['gaps']}\n\n{GAPS_INTRO}",
        "gaps-more": GAPS_MORE,
        "route-tip": ROUTE_TIP,
        "stale-ended": STALE_ENDED,
        "stale-old": STALE_OLD,
    }


@dataclass
class AgentData:
    tables: lookup.LookupTables
    stores: dict[str, dict]
    replies: dict[str, str]
    routes: dict[tuple[str, str], str]
    logins: dict[str, str]
    built_at: str
    calls: dict[str, list[dict]] = field(default_factory=dict)   # SM -> planned calls (key, date, order)
    window_start: str = ""
    window_end: str = ""
    owners: frozenset[str] = frozenset()   # logins (lower case) that can "view as" an SM


def agent_data(brief: dict, owners=()) -> AgentData:
    stores = {store["key"]: store for store in brief["stores"]}
    found = brief["lookup"]
    tables = lookup.LookupTables(
        {key: {"Store Name": s["name"], "SM": s["sm"], "Route Sort": s["route_sort"]} for key, s in stores.items()},
        found["aliases"], found["intents"], found["word_map"])
    note = brief["build"]["Data Note"]
    replies = {**fixed_replies(), **VIEW_AS_REPLIES}
    for store in brief["stores"]:
        for section in lookup.REPLY_TITLES:
            replies[SECTION_KEY.format(key=store["key"], section=section)] = store_reply(store, section, note)
    for sm in brief["sms"]:
        replies[SCORECARD_KEY.format(sm=sm["sm"])] = scorecard_reply(sm, note)
    by_day: dict[tuple[str, str], list[dict]] = {}
    calls: dict[str, list[dict]] = {}
    for call in brief["route"]:
        by_day.setdefault((call["sm"], call["date"]), []).append(call)
        calls.setdefault(call["sm"], []).append({"key": call["key"], "date": call["date"], "order": int(call["order"])})
    routes = {key: route_reply(key[1], day_calls, stores) for key, day_calls in sorted(by_day.items())}
    logins = {sm["login"].lower(): sm["sm"] for sm in brief["sms"] if sm.get("login")}
    build = brief["build"]
    return AgentData(tables, stores, replies, routes, logins, build["Built At"], calls, build["Window Start"],
                     build["Window End"], frozenset(str(login).strip().lower() for login in owners if str(login).strip()))


def stale_warning(data: AgentData, today: str) -> str:
    """A warning when the brief's window has ended or it was built more than STALE_DAYS ago ("" otherwise)."""
    if today > data.window_end:
        return data.replies["stale-ended"].replace("{day}", day_label(data.window_end))
    age = (date.fromisoformat(today) - date.fromisoformat(data.built_at[:10])).days
    if age > STALE_DAYS:
        return data.replies["stale-old"].replace("{day}", day_label(data.built_at)).replace("{days}", str(age))
    return ""


def with_note(reply: str, note: str) -> str:
    """The note as the reply's second paragraph (the first line stays the reply line)."""
    if not note:
        return reply
    head, _, rest = reply.partition("\n\n")
    return "\n\n".join(part for part in (head, note, rest) if part)


def view_as_names(names: list[str]) -> str:
    return "\n".join(f"- {name}" for name in names)


def view_as_command(data: AgentData, target: str, owner: bool, viewing: str) -> tuple[str, str]:
    """The reply to "view as <target>" and who is viewed from then on. target is normalise()d text."""
    sms = list(dict.fromkeys(data.logins.values()))
    if not owner:
        return data.replies["viewas-not-owner"], ""
    if target in VIEW_AS_ME:
        return data.replies["viewas-off"], ""
    found = [sm for sm in sms if target and f" {target} " in f" {lookup.normalise(sm)} "]
    if len(found) == 1:
        return data.replies["viewas-on"].replace("{sm}", found[0]), found[0]
    template = data.replies["viewas-many"] if found else data.replies["viewas-who"]
    return template.replace("{names}", view_as_names(found or sms)), viewing


def answer(data: AgentData, text: str, login: str = "", last_store: str = "", today: str = "",
           last_candidates: str = "", last_section: str = "", view_as: str = "") -> dict:
    """What the agent replies to one message: the reference for agent_kit/RepBriefAnswer.ts. today is the rep's date
    (ISO); without it the brief's first day is used. last_candidates ("LR1|LR2", the list just shown) and last_section
    let "2" or "the second one" pick from that list. view_as is the SM an owner is viewing as (the last answer's
    "viewas"); for anyone else it is ignored. "sm" in the answer is always the asker's own SM, for the question log."""
    today = today or data.window_start
    asker = str(login or "").strip().lower()
    own_sm = data.logins.get(asker, "")
    owner = asker in data.owners
    viewing = view_as if owner and view_as in data.logins.values() else ""
    command = VIEW_AS_RE.match(lookup.normalise(text))
    if command:
        reply, viewing = view_as_command(data, (command.group(1) or "").strip(), owner, viewing)
        return {"status": "viewas", "store": "", "section": "", "candidates": "",
                "reply": with_note(reply, stale_warning(data, today)), "sm": own_sm, "build": data.built_at,
                "viewas": viewing}
    sm = viewing or own_sm
    listed = tuple(key for key in str(last_candidates or "").split("|") if key)
    found = lookup.resolve(text, data.tables, sm, last_store, listed, str(last_section or ""))
    store, section, note = found.store, found.section, ""

    def named_chain(template: str) -> str:
        return (template.replace("{chain}", lookup.CHAIN_NAMES[found.chain])
                .replace("{place}", lookup.place_name(found.matched)))

    if found.status == "store":
        reply = data.replies[SECTION_KEY.format(key=found.store, section=found.section)]
    elif found.status in ("candidates", "otherchain"):
        numbered = "\n".join(f"{n}. {option_line(data.stores[key])}" for n, key in enumerate(found.candidates, start=1))
        example = f"{found.candidates[0]} {lookup.ASK_PHRASES[found.section]}"
        head = (data.replies["candidates-head"] if found.status == "candidates"
                else named_chain(data.replies["otherchain-head"]))
        reply = "\n\n".join([head, numbered, data.replies["candidates-tip"].replace("{example}", example)])
    elif found.status == "nochain":
        reply = named_chain(data.replies["nochain"])
    elif found.status == "route":
        if not sm:
            reply = data.replies["route-not-sm"]
        elif found.day in ("", "today"):
            days = sorted(day for route_sm, day in data.routes if route_sm == sm and day >= today)
            reply = data.routes[(sm, days[0])] if days else data.replies["route-none"]
        else:
            day = lookup.day_date(found.day, date.fromisoformat(today)).isoformat()
            reply = data.routes.get((sm, day)) or data.replies["route-day-none"].replace("{day}", day_label(day))
    elif found.status == "scorecard":
        reply = data.replies.get(SCORECARD_KEY.format(sm=sm), "") if sm else ""
        reply = reply or data.replies["scorecard-not-sm"]
    elif found.status == "next":
        picked = lookup.next_call(data.calls.get(sm, []), last_store, today) if sm else None
        if not sm:
            reply = data.replies["next-not-sm"]
        elif picked is None:
            reply = data.replies["next-none"]
        else:
            call, number, count = picked
            store, section = call["key"], lookup.DEFAULT_SECTION
            reply = data.replies[SECTION_KEY.format(key=store, section=section)]
            note = (data.replies["next-note"].replace("{day}", day_label(call["date"]))
                    .replace("{number}", str(number)).replace("{count}", str(count)))
    elif found.status == "gaps":
        gaps = {key: len(s.get("tier1_missing") or []) for key, s in data.stores.items()}
        rows = lookup.gap_calls(data.calls.get(sm, []), gaps, today) if sm else []
        if not sm:
            reply = data.replies["gaps-not-sm"]
        elif not rows:
            reply = data.replies["gaps-none"].replace("{day}", day_label(today))
        else:
            shown = rows[:lookup.MAX_GAP_CALLS]
            lines = [gap_line(n, call, data.stores[call["key"]]) for n, call in enumerate(shown, start=1)]
            if len(rows) > len(shown):
                lines.append(data.replies["gaps-more"].replace("{count}", str(len(rows) - len(shown))))
            head = data.replies["gaps-head"].replace("{count}", plural(len(rows), "store")).replace("{day}", day_label(today))
            reply = "\n\n".join([head, "\n".join(lines), data.replies["route-tip"]])
    else:
        reply = data.replies[found.status]
    if owner and not sm and found.status in VIEW_AS_TIP_STATUSES:
        first = next(iter(data.logins.values()), "")
        reply += "\n\n" + data.replies["viewas-tip"].replace("{example}", first.split(" ")[0])
    reply = with_note(with_note(reply, note), stale_warning(data, today))
    return {"status": found.status, "store": store, "section": section,
            "candidates": "|".join(found.candidates), "reply": reply, "sm": own_sm, "build": data.built_at,
            "viewas": viewing}
