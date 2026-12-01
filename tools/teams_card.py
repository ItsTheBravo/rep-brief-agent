"""The morning Teams card: one Adaptive Card per SM per day, listing the day's planned calls with each store's top
issue. Pure functions; the builder writes the cards and a Power Automate flow posts them (see teams_card/FLOW_GUIDE.md).
"""
from __future__ import annotations

from datetime import date
from typing import Iterable, Mapping

CARD_VERSION = "1.5"   # Teams renders Adaptive Cards 1.5 on desktop and mobile
SCHEMA = "http://adaptivecards.io/schemas/adaptive-card.json"
COLOURS = {2: "Attention", 1: "Default", 0: "Good"}
MAX_CALLS = 15
TAP_HINT = "Tap a call to open its brief"


def greeting_name(sm: str) -> str:
    return str(sm or "").split(" ")[0] or "there"


def store_url(app_url: str, key: str) -> str:
    """The app link that opens on one store (the app reads Param("store"))."""
    return f"{app_url}{'&' if '?' in app_url else '?'}store={key}"


def morning_card(*, sm: str, day: date, calls: Iterable[Mapping], data_note: str, app_url: str = "") -> dict:
    """calls: dicts with Order, Store Name, StoreKey, Top Issue, Severity (in call order). With an app link, each call
    row opens that store's brief and a button opens the app."""
    calls = list(calls)
    shown = calls[:MAX_CALLS]
    body: list[dict] = [
        {"type": "TextBlock", "text": f"Good morning, {greeting_name(sm)}", "weight": "Bolder", "size": "Medium",
         "wrap": True},
        {"type": "TextBlock", "text": f"{day:%a} {day.day} {day:%b} · {len(calls)} call{'s' if len(calls) != 1 else ''} planned",
         "isSubtle": True, "spacing": "None", "wrap": True},
    ]
    for call in shown:
        severity = int(call.get("Severity") or 0)
        row = {
            "type": "ColumnSet", "separator": True, "spacing": "Small",
            "columns": [
                {"type": "Column", "width": "auto",
                 "items": [{"type": "TextBlock", "text": str(call["Order"]), "weight": "Bolder"}]},
                {"type": "Column", "width": "stretch", "items": [
                    {"type": "TextBlock", "text": f"{call['Store Name']} ({call['StoreKey']})", "weight": "Bolder",
                     "wrap": True},
                    {"type": "TextBlock", "text": str(call["Top Issue"]), "color": COLOURS.get(severity, "Default"),
                     "size": "Small", "spacing": "None", "wrap": True},
                ]},
            ],
        }
        if app_url:
            row["selectAction"] = {"type": "Action.OpenUrl", "title": f"Open {call['Store Name']}",
                                   "url": store_url(app_url, str(call["StoreKey"]))}
        body.append(row)
    if len(calls) > len(shown):
        body.append({"type": "TextBlock", "text": f"+{len(calls) - len(shown)} more in the app", "isSubtle": True,
                     "size": "Small", "wrap": True})
    if app_url:
        body.append({"type": "TextBlock", "text": TAP_HINT, "isSubtle": True, "size": "Small", "wrap": True})
    body.append({"type": "TextBlock", "text": f"{data_note} · planned calls can change", "isSubtle": True,
                 "size": "Small", "wrap": True, "separator": True})
    card = {"type": "AdaptiveCard", "$schema": SCHEMA, "version": CARD_VERSION, "body": body}
    if app_url:
        card["actions"] = [{"type": "Action.OpenUrl", "title": "Open Rep Brief", "url": app_url}]
    return card


def day_cards(*, day: date, route_rows: Iterable[Mapping], stores: Mapping[str, Mapping], logins: Mapping[str, str],
              data_note: str, app_url: str = "") -> list[dict]:
    """Every SM with calls on ``day``: their login (blank if unknown) and card. Sorted by SM for stable output."""
    by_sm: dict[str, list[Mapping]] = {}
    for row in route_rows:
        if row["Visit Date"] == day.isoformat():
            by_sm.setdefault(row["SM"], []).append(row)
    out = []
    for sm in sorted(by_sm):
        rows = sorted(by_sm[sm], key=lambda r: int(r["Order In Day"]))
        calls = [{"Order": r["Order In Day"], "StoreKey": r["StoreKey"], "Store Name": stores[r["StoreKey"]]["Store Name"],
                  "Top Issue": stores[r["StoreKey"]]["Top Issue"], "Severity": stores[r["StoreKey"]]["Top Issue Severity"]}
                 for r in rows]
        out.append({"sm": sm, "login": logins.get(sm, ""), "calls": len(calls),
                    "card": morning_card(sm=sm, day=day, calls=calls, data_note=data_note, app_url=app_url)})
    return out
