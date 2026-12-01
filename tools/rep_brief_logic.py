"""Pure rules for the Client Rep Brief extract: dates, names, expected range, gaps, priorities and wording.

Everything here is deterministic and free of I/O so it can be unit-tested. The build script supplies data pulled
with the scorecard app's own code; this module only turns those facts into brief lines.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Iterable

# Default tile order. On each store the tiles with a red flag move up (tile_order); "Before" always leads.
SECTIONS = ("Before", "Priorities", "LastVisit", "KPIs", "Talk", "Distribution", "Activations", "Offers", "Missing")
SECTION_ORDER = {name: number for number, name in enumerate(SECTIONS, start=1)}
TILE_TITLES = {"Before": "Before you go in", "Priorities": "Priorities", "LastVisit": "Last visit",
               "KPIs": "KPIs at this store", "Talk": "Talking points", "Distribution": "Distribution",
               "Activations": "Energy activations", "Offers": "Offers", "Missing": "Missing SKUs"}
SEVERITY_OK, SEVERITY_INFO, SEVERITY_PROBLEM = 0, 1, 2
TIERS = (1, 2, 3)
COOLER_BY_TIER = {1: "8ft and below", 2: "12ft", 3: "16ft+"}
TIER_RANGE = {1: "must stock", 2: f"{COOLER_BY_TIER[2]} cooler range", 3: f"{COOLER_BY_TIER[3]} cooler range"}
NO_AUDIT = "No audit result in the last 4 weeks"
FASCIA_NAMES = {
    "BANNERC": "Bannerc", "BANNERG": "Bannerg", "Bannerq": "Bannerq", "BANNERD": "Bannerd", "BANNERJ": "Bannerj",
    "BANNERM": "Bannerm", "BANNERK": "Bannerk", "BANNERH": "Bannerh", "BANNERF": "Bannerf", "BANNERL": "Bannerl",
    "BANNERO": "Bannero", "bannere": "bannere", "BANNERN": "Bannern", "BANNERI": "Banneri", "BANNERA": "Bannera",
}
OFFERS_PLACEHOLDER = "Close sheet not loaded yet"
FREQUENCY_DAYS = {"TWICE WEEKLY": 4, "WEEKLY": 7, "BI-WEEKLY": 14, "FORTNIGHTLY": 14, "3 WEEKLY": 21, "MONTHLY": 28}
WHS_FASCIAS = frozenset({"BANNERC", "BANNERD", "BANNERF"})   # the WHS KPI's stores (kpi_rules.csv rule text)
NOTE_MAX = 160
NOTE_VISITS = 3          # a note is shown only if it was left at one of the store's last three completed visits
QUIET_NOTES = frozenset({"na", "n/a", "none", "no", "nothing", "-", ".", "ok", "n a"})
SPACE_DROP_SHARE = 0.5   # Client facings at or below half the previous count...
SPACE_DROP_MIN = 10      # ...from at least 10 facings is flagged for a check
PEER_MIN_STORES = 3      # fewer comparable stores than this and the peer clause is left out
NAMES_SHOWN = 2
# Lines a rep can log an outcome against: the asks in these tiles. Rules in INFO_RULES are facts to read, not asks.
OUTCOME_SECTIONS = ("Before", "Priorities", "Missing")
INFO_RULES = frozenset({"note", "visit"})
OUTCOME_CHOICES = ("Fixed", "Agreed", "Refused", "Wholesaler out of stock", "Not now")
LOOKS_WRONG = "Looks wrong"   # the outcome a "This looks wrong" report is logged with (any tile)


def can_log_outcome(section: str, rule: str) -> bool:
    return section in OUTCOME_SECTIONS and rule not in INFO_RULES


def plan_date(period_start: date, week: int, day: int) -> date:
    """Journey-plan Week (1-based) and Day (1 = Monday) to a calendar date within the period."""
    if week < 1 or day < 1 or day > 7:
        raise ValueError(f"Invalid journey-plan week/day: {week}/{day}")
    return period_start + timedelta(days=7 * (week - 1) + (day - 1))


def window_dates(start: date, days: int) -> tuple[date, date]:
    if days < 1:
        raise ValueError("The window needs at least one day.")
    return start, start + timedelta(days=days - 1)


def display_name(raw_name: str, badge: str = "") -> str:
    """First comma segment of the journey-plan name, with the fascia in its usual casing ("Bannerq Rush" -> "Bannerq Rush")."""
    text = " ".join(str(raw_name or "").split(",")[0].split())
    upper = text.upper()
    for fascia in sorted(FASCIA_NAMES, key=len, reverse=True):
        if upper == fascia or upper.startswith(fascia + " "):
            return FASCIA_NAMES[fascia] + text[len(fascia):]
    return text


_SIZE_RE = re.compile(r"^(\d+(?:\.\d+)?)(ML|CL|L|G)$")
_KEEP_UPPER = {"PMP", "NAS", "RTD", "FSDU", "LAMA", "XGS", "Bannerq", "NRB"}


def product_label(name: str) -> str:
    """Readable product name from the model's upper-case label ("RIVALBRAND SPORT RASPBERRY 500ML" ->
    "Rivalbrand Sport Raspberry 500ml"); mixed-case names are left as they are."""
    text = " ".join(str(name or "").split())
    if text != text.upper():
        return text
    words = []
    for token in text.split(" "):
        size = _SIZE_RE.match(token)
        if size:
            words.append(size.group(1) + size.group(2).lower())
        elif token in _KEEP_UPPER or token.startswith(("€", "-")) or not any(ch.isalpha() for ch in token):
            words.append(token)
        elif token == "X":
            words.append("x")
        else:
            words.append(token.capitalize())
    return " ".join(words)


def day_label(value: date) -> str:
    return f"{value:%a} {value.day} {value:%b}"


def tier_label(tier: int | None) -> str:
    return f"Tier {tier}" if tier else "Tier 1 (no cooler answer)"


def expected_tiers(store_tier: int | None) -> tuple[int, ...]:
    """The cumulative core range: a store without a cooler-size answer is measured on Tier 1 only."""
    if store_tier is None:
        return (1,)
    if store_tier not in TIERS:
        raise ValueError(f"Unknown store tier {store_tier!r}")
    return tuple(tier for tier in TIERS if tier <= store_tier)


@dataclass(frozen=True)
class SkuResult:
    product: str
    tier: int
    available: float
    possible: float
    source: str

    @property
    def status(self) -> str:
        if self.possible <= 0:
            return "Not checked"
        return "In stock" if self.available > 0 else "Missing"


@dataclass(frozen=True)
class BranddStatus:
    licensed: bool
    flavours: dict[str, bool] = field(default_factory=dict)
    last_capture: date | None = None

    @property
    def missing(self) -> list[str]:
        return [name for name, stocked in self.flavours.items() if not stocked] if self.licensed else []


@dataclass(frozen=True)
class Install:
    feature: str
    installed_on: date
    units: float
    source: str


@dataclass(frozen=True)
class RouteActivations:
    """The SM's energy installs across the route and their campaign target (rep level, same on every store)."""
    installed: float
    target: float | None


@dataclass(frozen=True)
class VisitRecord:
    """One scheduled call in field system: Complete, Incomplete or Not Made."""
    ref: str
    on: date
    status: str
    by: str = ""
    minutes: int | None = None
    note: str = ""


@dataclass(frozen=True)
class OrderRecord:
    """The cases-ordered answers at one visit (Yes/No, number of cases, wholesaler)."""
    ref: str
    on: date
    ordered: bool | None
    cases: float | None = None
    supplier: str = ""


@dataclass(frozen=True)
class PosRecord:
    """A POS placement recorded at a visit, with the photo the rep took."""
    on: date
    item: str
    units: float
    kind: str = "New"
    photo: str = ""


@dataclass(frozen=True)
class SpaceReading:
    on: date
    client: float
    total: float

    @property
    def correct(self) -> bool:
        """The scorecard's Capture Check (sql_source.correct_share_captures): Client below total, total above 0."""
        return self.total > 0 and self.client < self.total

    @property
    def share(self) -> float | None:
        return self.client / self.total if self.correct else None


@dataclass(frozen=True)
class FeatureAnswer:
    """A Yes to "Have you performed a relay on this visit?" (relay) or "...reset Presentation Stock..." (presentation)."""
    on: date
    question: str


@dataclass
class VisitHistory:
    as_of: date
    since: date
    visits: list[VisitRecord] = field(default_factory=list)
    orders: list[OrderRecord] = field(default_factory=list)
    pos: list[PosRecord] = field(default_factory=list)
    space: list[SpaceReading] = field(default_factory=list)
    features: list[FeatureAnswer] = field(default_factory=list)
    quarter_start: date | None = None


@dataclass(frozen=True)
class AuditChange:
    """SKU answers at the store's latest field system audit against the audit before it (expected range only)."""
    previous_on: date | None
    latest_on: date | None
    recovered: tuple[str, ...] = ()
    new_missing: tuple[str, ...] = ()
    still_missing: tuple[str, ...] = ()


@dataclass(frozen=True)
class KpiRule:
    """A KPI part from kpi_rules.csv (the quarterly bonus rules): part code, label and pass line."""
    part: str
    label: str
    threshold: float | None
    rule_text: str = ""


@dataclass(frozen=True)
class PeerStats:
    """Other audited pilot-route stores of the same fascia, and how many of them have every Tier 1 line in stock."""
    fascia: str
    stores: int
    full_tier1: int


@dataclass(frozen=True)
class RouteKpis:
    """The SM's route-level KPI position (same on every store of the SM)."""
    tier: dict[int, tuple[int, int]]
    space: tuple[float, float] | None = None
    relays: int | None = None
    whs_stores: int = 0


@dataclass
class StoreFacts:
    key: str
    name: str
    badge: str
    frequency: str
    next_visit: date
    visits_in_window: int
    store_tier: int | None
    cooler_size: str | None
    expected: dict[int, list[str]]
    results: list[SkuResult]
    audit_note: str
    brandd: BranddStatus
    installs: list[Install]
    sm: str = ""
    history: VisitHistory | None = None
    change: AuditChange | None = None
    peers: PeerStats | None = None
    kpi_rules: dict[str, KpiRule] = field(default_factory=dict)
    route_kpis: RouteKpis | None = None
    in_scorecard: bool = True

    @property
    def fascia_key(self) -> str:
        return " ".join(str(self.badge or "").upper().split())

    @property
    def is_whs(self) -> bool:
        return self.fascia_key in WHS_FASCIAS


def tier_counts(store: StoreFacts) -> dict[int, tuple[int, int]]:
    """In stock / checked per tier, over the store's expected range only."""
    counts: dict[int, tuple[int, int]] = {}
    expected = {(tier, product) for tier, products in store.expected.items() for product in products}
    for result in store.results:
        if (result.tier, result.product) not in expected or result.possible <= 0:
            continue
        found, checked = counts.get(result.tier, (0, 0))
        counts[result.tier] = (found + (1 if result.available > 0 else 0), checked + 1)
    return counts


def missing_skus(store: StoreFacts) -> list[SkuResult]:
    expected = {(tier, product) for tier, products in store.expected.items() for product in products}
    rows = [result for result in store.results if (result.tier, result.product) in expected and result.status == "Missing"]
    return sorted(rows, key=lambda row: (row.tier, row.product))


def unchecked_count(store: StoreFacts) -> int:
    checked = {(row.tier, row.product) for row in store.results if row.possible > 0}
    return sum(1 for tier, products in store.expected.items() for product in products if (tier, product) not in checked)


def plural(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


def priority_lines(store: StoreFacts, limit: int = 3) -> list[tuple[str, str]]:
    """Fixed rule order: Tier 1 gaps, Tier 2/3 gaps, BRANDD gaps (licensed stores), offers. Returns (rule, text)."""
    missing = missing_skus(store)
    lines: list[tuple[str, str]] = []
    tier1 = [row for row in missing if row.tier == 1]
    if tier1:
        lines.append(("P1 Tier 1 gaps", f"Fix {plural(len(tier1), 'Tier 1 gap')} (must stock in every store)"))
    for tier in (2, 3):
        rows = [row for row in missing if row.tier == tier]
        if rows:
            lines.append((f"P2 Tier {tier} gaps",
                          f"Fix {plural(len(rows), f'Tier {tier} gap')} ({COOLER_BY_TIER[tier]} cooler range)"))
    if store.brandd.missing:
        lines.append(("P3 BRANDD gaps", f"BRANDD missing: {', '.join(name.title() for name in store.brandd.missing)} "
                                      "(licensed store)"))
    return [(rule, f"{number} · {text}") for number, (rule, text) in enumerate(lines[:limit], start=1)]


def problem_count(store: StoreFacts) -> int:
    return len(missing_skus(store)) + len(store.brandd.missing)


def store_summary(store: StoreFacts) -> str:
    fixes = problem_count(store)
    head = f"{fixes} to fix" if fixes else "Nothing to fix"
    tier = tier_label(store.store_tier)
    cooler = f" ({store.cooler_size})" if store.cooler_size else ""
    return f"{head} · {tier}{cooler} · {store.frequency.title()}"


def expected_total(store: StoreFacts) -> int:
    return sum(len(products) for products in store.expected.values())


def visit_note(store: StoreFacts) -> str:
    """Store header, line 1: when the next call is, how often the store is called and calls in the window."""
    return (f"Next visit {day_label(store.next_visit)} · {store.frequency.title()} · "
            f"{plural(store.visits_in_window, 'call')} planned")


def range_note(store: StoreFacts) -> str:
    """Store header, line 2: the tier and cooler behind the expected range."""
    cooler = f" · {store.cooler_size} cooler" if store.cooler_size else ""
    return f"{tier_label(store.store_tier)}{cooler} · {plural(expected_total(store), 'SKU')} expected"


def _units(value: float) -> str:
    return f"{value:g}"


def route_line(route: RouteActivations) -> tuple[str, int]:
    if route.target is None:
        return f"Your route: {_units(route.installed)} installed (no target set)", SEVERITY_INFO
    behind = route.installed < route.target
    return (f"Your route: {_units(route.installed)} installed vs target {_units(route.target)}",
            SEVERITY_INFO if behind else SEVERITY_OK)


def frequency_days(frequency: str) -> int:
    return FREQUENCY_DAYS.get(" ".join(str(frequency or "").upper().split()), 7)


def ago(on: date, as_of: date) -> str:
    days = (as_of - on).days
    if days <= 0:
        return "today"
    if days == 1:
        return "yesterday"
    return f"{days} days ago" if days < 14 else f"{days // 7} weeks ago"


def first_name(name: str) -> str:
    return str(name or "").split(" ")[0]


def clean_note(text: str) -> str:
    """A visit note as typed, on one line; placeholders such as "Na" count as no note."""
    note = " ".join(str(text or "").split())
    if note.lower().strip(" .!?") in QUIET_NOTES or not note.strip(" .!?-"):
        return ""
    return note if len(note) <= NOTE_MAX else note[:NOTE_MAX - 1].rstrip() + "…"


def name_list(names: Iterable[str], shown: int = NAMES_SHOWN) -> str:
    items = list(names)
    head = ", ".join(items[:shown])
    return head + (f" +{len(items) - shown} more" if len(items) > shown else "")


def pct(value: float, places: int = 0) -> str:
    return f"{100 * value:.{places}f}%"


def to_fix(found: int, checked: int, threshold: float) -> int:
    """SKUs still to find for found/checked to reach the pass line (0 once there)."""
    return max(0, math.ceil(threshold * checked - found - 1e-9))


def pos_label(item: str) -> str:
    """"CEL022 BRANDX FSDU" -> "Brandx FSDU (CEL022)"."""
    match = re.match(r"^([A-Z]{3}\d{3})\s+(.+)$", " ".join(str(item or "").upper().split()))
    return f"{product_label(match.group(2))} ({match.group(1)})" if match else product_label(item)


def fascia_label(store: "StoreFacts") -> str:
    return FASCIA_NAMES.get(store.fascia_key, str(store.badge or "").title())


@dataclass(frozen=True)
class LastVisit:
    last: VisitRecord | None
    since: tuple[VisitRecord, ...]
    order: OrderRecord | None
    last_order: OrderRecord | None
    installs: tuple[PosRecord, ...]
    space_now: SpaceReading | None
    space_prev: SpaceReading | None
    space_valid: SpaceReading | None
    note: VisitRecord | None
    relay: FeatureAnswer | None
    presentation: FeatureAnswer | None

    @property
    def space_dropped(self) -> bool:
        now, prev = self.space_now, self.space_prev
        return bool(now and prev and now.correct and prev.client >= SPACE_DROP_MIN
                    and now.client <= SPACE_DROP_SHARE * prev.client)


def last_visit(history: VisitHistory) -> LastVisit:
    """What field system holds for the store up to the brief date. Every pick is the latest by date (then visit
    reference), so the same history always gives the same answer."""
    as_of = history.as_of
    visits = sorted((v for v in history.visits if v.on <= as_of), key=lambda v: (v.on, v.ref))
    complete = [v for v in visits if v.status == "Complete"]
    last = complete[-1] if complete else None
    since = tuple(v for v in visits if v.status != "Complete" and v.on < as_of
                  and (last is None or (v.on, v.ref) > (last.on, last.ref)))
    orders = sorted((o for o in history.orders if o.on <= as_of), key=lambda o: (o.on, o.ref))
    order = next((o for o in reversed(orders) if last is not None and o.ref == last.ref), None)
    last_order = next((o for o in reversed(orders) if o.ordered and o.cases), None)
    pos = sorted((p for p in history.pos if p.on <= as_of), key=lambda p: (p.on, p.item))
    installs = tuple(p for p in pos if p.on == pos[-1].on) if pos else ()
    readings = [r for r in history.space if r.on <= as_of]
    readings.sort(key=lambda r: r.on)
    space_now = readings[-1] if readings else None
    space_prev = next((r for r in reversed(readings) if space_now is not None and r.on < space_now.on and r.correct), None)
    space_valid = next((r for r in reversed(readings) if r.correct), None)
    note = next((v for v in reversed(complete[-NOTE_VISITS:]) if clean_note(v.note)), None)

    def latest_yes(question: str) -> FeatureAnswer | None:
        answers = sorted((f for f in history.features if f.question == question and f.on <= as_of
                          and (history.quarter_start is None or f.on >= history.quarter_start)), key=lambda f: f.on)
        return answers[-1] if answers else None

    return LastVisit(last, since, order, last_order, installs, space_now, space_prev, space_valid, note,
                     latest_yes("relay"), latest_yes("presentation"))


def is_overdue(store: "StoreFacts", visit: LastVisit) -> bool:
    """No completed call for more than twice the store's call frequency."""
    if store.history is None or visit.last is None:
        return False
    return (store.history.as_of - visit.last.on).days > 2 * frequency_days(store.frequency)


def _supplier(order: OrderRecord) -> str:
    return f" · {order.supplier}" if order.supplier else ""


def space_line(visit: LastVisit) -> tuple[str, int, str] | None:
    now, prev = visit.space_now, visit.space_prev
    if now is None:
        return None
    if not now.correct:
        return (f"Space count looks wrong ({now.client:g} of {now.total:g} facings, {day_label(now.on)}): re-count",
                SEVERITY_INFO, "space-check")
    text = f"Space: {now.client:g} of {now.total:g} facings ({pct(now.share, 1)})"
    if prev is None:
        return f"{text} · {day_label(now.on)}", SEVERITY_INFO, "space"
    if visit.space_dropped:
        return f"{text} · down from {prev.client:g}: check the cooler", SEVERITY_PROBLEM, "space-drop"
    change = (f"up from {prev.client:g}" if now.client > prev.client else
              f"down from {prev.client:g}" if now.client < prev.client else "no change")
    return f"{text} · {change}", SEVERITY_INFO, "space"


def last_visit_tile(store: "StoreFacts") -> tuple[str, str, int]:
    if store.history is None:
        return "Not loaded", "Visit history isn't in this build", SEVERITY_INFO
    visit = last_visit(store.history)
    if visit.last is None:
        return "No visit", f"No completed visit in field system (records from {day_label(store.history.since)})", SEVERITY_PROBLEM
    parts = [ago(visit.last.on, store.history.as_of)]
    if visit.last.by:
        parts.append(visit.last.by)
    if visit.last.minutes:
        parts.append(f"{visit.last.minutes} min in store")
    severity = SEVERITY_PROBLEM if visit.since or is_overdue(store, visit) or visit.space_dropped else SEVERITY_OK
    return day_label(visit.last.on), " · ".join(parts), severity


def last_visit_lines(store: "StoreFacts") -> list[tuple[str, int, str, str]]:
    """(text, severity, rule, link) under the Last visit tile; link is a photo URL for installs."""
    if store.history is None:
        return []
    visit = last_visit(store.history)
    out: list[tuple[str, int, str, str]] = []
    if visit.since:
        calls = " · ".join(f"{day_label(v.on)} {v.status.lower()}" for v in visit.since)
        out.append((f"Since then: {calls}", SEVERITY_PROBLEM, "missed-calls", ""))
    elif is_overdue(store, visit):
        out.append((f"Overdue: {store.frequency.lower()} store, last completed visit {ago(visit.last.on, store.history.as_of)}",
                    SEVERITY_PROBLEM, "overdue", ""))
    if visit.order is not None:
        if visit.order.ordered and visit.order.cases:
            out.append((f"Order: {visit.order.cases:g} cases{_supplier(visit.order)}", SEVERITY_INFO, "order", ""))
        elif visit.order.ordered is False:
            out.append(("Order: none taken", SEVERITY_INFO, "order", ""))
    if visit.last_order is not None and (visit.order is None or visit.order.ref != visit.last_order.ref):
        out.append((f"Last order: {day_label(visit.last_order.on)} · {visit.last_order.cases:g} cases{_supplier(visit.last_order)}",
                    SEVERITY_INFO, "last-order", ""))
    for install in visit.installs:
        units = "" if install.units == 1 else f" × {install.units:g}"
        kind = "" if install.kind.upper() == "NEW" else f" ({install.kind.lower()})"
        out.append((f"Installed: {pos_label(install.item)}{units}{kind} · {day_label(install.on)}", SEVERITY_INFO, "pos",
                    install.photo))
    space = space_line(visit)
    if space:
        out.append((*space, ""))
    if visit.note is not None:
        out.append((f"Note, {day_label(visit.note.on)} ({first_name(visit.note.by)}): {clean_note(visit.note.note)}",
                    SEVERITY_INFO, "note", ""))
    return out


def kpi_lines(store: "StoreFacts") -> list[tuple[str, int, str, str]]:
    """This store against the quarter's pass lines (kpi_rules.csv), then the SM's route position."""
    rules = store.kpi_rules
    counts = tier_counts(store)
    out: list[tuple[str, int, str, str]] = []
    for tier in sorted(counts):
        found, checked = counts[tier]
        rule = rules.get(f"DIST_T{tier}")
        figure = f"Tier {tier}: {pct(found / checked)} ({found} of {checked})"
        if rule is None or rule.threshold is None:
            out.append((figure, SEVERITY_OK if found == checked else SEVERITY_INFO, f"DIST_T{tier}", ""))
            continue
        need = to_fix(found, checked, rule.threshold)
        out.append((f"{figure} · line {pct(rule.threshold)} · {need} to fix" if need else
                    f"{figure} · on target (line {pct(rule.threshold)})",
                    SEVERITY_PROBLEM if need else SEVERITY_OK, f"DIST_T{tier}", ""))
    visit = last_visit(store.history) if store.history is not None else None
    if visit is not None and visit.space_now is not None:
        reading, rule = visit.space_valid, rules.get("SPACE_EXIT")
        if reading is None:
            out.append(("Space: no valid count yet", SEVERITY_INFO, "SPACE_EXIT", ""))
        elif rule is None or rule.threshold is None:
            out.append((f"Space: {pct(reading.share, 1)} of main cooler", SEVERITY_OK, "SPACE_EXIT", ""))
        else:
            need = max(0, math.ceil(rule.threshold * reading.total - reading.client - 1e-9))
            figure = f"Space: {pct(reading.share, 1)} ({reading.client:g} of {reading.total:g})"
            out.append((f"{figure} · line {pct(rule.threshold)} · {need} more facings" if need else
                        f"{figure} · on target (line {pct(rule.threshold)})",
                        SEVERITY_PROBLEM if need else SEVERITY_OK, "SPACE_EXIT", ""))
    if store.brandd.licensed and store.brandd.flavours:
        stocked = sum(1 for ok in store.brandd.flavours.values() if ok)
        out.append((f"BRANDD: {stocked} of {len(store.brandd.flavours)} flavours (part of Future Stars)",
                    SEVERITY_INFO if store.brandd.missing else SEVERITY_OK, "XGS_FS", ""))
    if store.is_whs and visit is not None and store.history.quarter_start is not None:
        for question, label, part in (("relay", "Relay", "WHS_RELAY"), ("presentation", "Presentation stock reset", "WHS_QOS")):
            answer = visit.relay if question == "relay" else visit.presentation
            out.append((f"{label}: done {day_label(answer.on)} this quarter" if answer else
                        f"{label}: none recorded this quarter", SEVERITY_OK if answer else SEVERITY_INFO, part, ""))
    route = store.route_kpis
    if route is not None and 1 in route.tier:
        found, checked = route.tier[1]
        rule = rules.get("DIST_T1")
        text = f"Your route Tier 1: {pct(found / checked, 1)}"
        severity = SEVERITY_OK
        if rule is not None and rule.threshold is not None:
            need = to_fix(found, checked, rule.threshold)
            text += f" · {need} to fix for {pct(rule.threshold)}" if need else f" · on target (line {pct(rule.threshold)})"
            severity = SEVERITY_INFO if need else SEVERITY_OK
        gaps = counts.get(1, (0, 0))[1] - counts.get(1, (0, 0))[0]
        if gaps and checked and store.in_scorecard:
            text += f" · this store's {gaps} would take it to {pct((found + gaps) / checked, 1)}"
        out.append((text, severity, "route-DIST_T1", ""))
    if store.is_whs and route is not None and route.relays is not None:
        rule = rules.get("WHS_RELAY")
        target = f" of {rule.threshold:g}" if rule is not None and rule.threshold else ""
        out.append((f"Your route relays this quarter: {route.relays}{target} WHS stores", SEVERITY_INFO
                    if rule is not None and rule.threshold and route.relays < rule.threshold else SEVERITY_OK,
                    "route-WHS_RELAY", ""))
    return out


KPI_SCORED = ("DIST_T1", "DIST_T2", "DIST_T3", "SPACE_EXIT")


def scorecard_lines(route: RouteKpis, rules: dict[str, KpiRule], energy: RouteActivations | None = None
                    ) -> list[tuple[str, int, str]]:
    """"My scorecard": the SM's route (scorecard stores only) against the quarter's pass lines, then energy installs.
    (text, severity, rule) in a fixed order: tiers, space, relays, energy."""
    out: list[tuple[str, int, str]] = []
    for tier in sorted(route.tier):
        found, checked = route.tier[tier]
        if not checked:
            continue
        rule = rules.get(f"DIST_T{tier}")
        figure = f"Tier {tier}: {pct(found / checked, 1)} ({found} of {checked})"
        if rule is None or rule.threshold is None:
            out.append((figure, SEVERITY_INFO, f"DIST_T{tier}"))
            continue
        need = to_fix(found, checked, rule.threshold)
        out.append((f"{figure} · line {pct(rule.threshold)} · {need} to fix" if need else
                    f"{figure} · on target (line {pct(rule.threshold)})",
                    SEVERITY_PROBLEM if need else SEVERITY_OK, f"DIST_T{tier}"))
    if route.space:
        client, total = route.space
        rule = rules.get("SPACE_EXIT")
        figure = f"Space: {pct(client / total, 1)} ({client:g} of {total:g} facings)"
        if rule is None or rule.threshold is None:
            out.append((figure, SEVERITY_INFO, "SPACE_EXIT"))
        else:
            need = max(0, math.ceil(rule.threshold * total - client - 1e-9))
            out.append((f"{figure} · line {pct(rule.threshold)} · {need} more facings" if need else
                        f"{figure} · on target (line {pct(rule.threshold)})",
                        SEVERITY_PROBLEM if need else SEVERITY_OK, "SPACE_EXIT"))
    if route.relays is not None and route.whs_stores:
        rule = rules.get("WHS_RELAY")
        if rule is None or not rule.threshold:
            out.append((f"Relays this quarter: {route.relays} ({plural(route.whs_stores, 'WHS store')})",
                        SEVERITY_INFO, "WHS_RELAY"))
        else:
            need = max(0, math.ceil(rule.threshold - route.relays))
            figure = f"Relays this quarter: {route.relays} of {rule.threshold:g} ({plural(route.whs_stores, 'WHS store')})"
            out.append((f"{figure} · {need} to go" if need else f"{figure} · on target",
                        SEVERITY_INFO if need else SEVERITY_OK, "WHS_RELAY"))
    if energy is not None:
        if energy.target is None:
            out.append((f"Energy installs: {_units(energy.installed)} (no target set)", SEVERITY_INFO, "energy"))
        else:
            out.append((f"Energy installs: {_units(energy.installed)} vs target {_units(energy.target)}",
                        SEVERITY_INFO if energy.installed < energy.target else SEVERITY_OK, "energy"))
    return out


def gap_note(missing: list[str]) -> str:
    """"3 Tier 1 gaps: A, B +1 more" for the stores-with-gaps list."""
    return f"{plural(len(missing), 'Tier 1 gap')}: {name_list(missing)}" if missing else ""


def kpi_tile(store: "StoreFacts") -> tuple[str, str, int]:
    lines = kpi_lines(store)
    scored = [line for line in lines if line[2] in KPI_SCORED and "line " in line[0]]
    if not scored:
        if lines and not store.kpi_rules:
            return "No pass lines", "Bonus rules not loaded in this build", SEVERITY_INFO
        return "No figures", "No audit or valid space count yet", SEVERITY_INFO
    hits = sum(1 for line in scored if line[1] == SEVERITY_OK)
    return (f"{hits} of {len(scored)} on target", "Against this quarter's bonus pass lines",
            SEVERITY_OK if hits == len(scored) else SEVERITY_PROBLEM)


NEEDLE_RANK = ("visit", "space-drop", "new-gaps", "tier1", "space-check", "note", "relay", "brandd", "range", "no-audit")


def needles(store: "StoreFacts") -> list[tuple[str, str, int]]:
    """Every rule that fires for the store as (rule, text, severity), problems first, then the fixed rule rank."""
    found: list[tuple[str, str, int]] = []
    visit = last_visit(store.history) if store.history is not None else None
    if visit is not None:
        as_of = store.history.as_of
        if visit.last is None:
            found.append(("visit", f"No completed visit in field system (records from {day_label(store.history.since)})",
                          SEVERITY_PROBLEM))
        elif visit.since:
            found.append(("visit", f"Last completed visit {day_label(visit.last.on)} ({ago(visit.last.on, as_of)}); "
                                   f"{plural(len(visit.since), 'call')} since not completed", SEVERITY_PROBLEM))
        elif is_overdue(store, visit):
            found.append(("visit", f"Last completed visit {day_label(visit.last.on)} ({ago(visit.last.on, as_of)}): "
                                   f"overdue for a {store.frequency.lower()} store", SEVERITY_PROBLEM))
        if visit.space_dropped:
            found.append(("space-drop", f"Space fell from {visit.space_prev.client:g} to {visit.space_now.client:g} "
                                        f"facings on {day_label(visit.space_now.on)}: check the cooler", SEVERITY_PROBLEM))
        elif visit.space_now is not None and not visit.space_now.correct:
            found.append(("space-check", f"Last space count looks wrong ({visit.space_now.client:g} of "
                                         f"{visit.space_now.total:g} facings): re-count", SEVERITY_INFO))
        if visit.note is not None:
            found.append(("note", f"Last note ({day_label(visit.note.on)}): {clean_note(visit.note.note)}", SEVERITY_INFO))
        if store.is_whs and store.history.quarter_start is not None and visit.relay is None:
            found.append(("relay", "No relay recorded here this quarter (WHS store)", SEVERITY_INFO))
    missing = missing_skus(store)
    change = store.change
    if change is not None and change.new_missing and change.previous_on is not None:
        tier1_new = {row.product for row in missing if row.tier == 1} & set(change.new_missing)
        found.append(("new-gaps", f"{plural(len(change.new_missing), 'line')} newly missing since "
                                  f"{day_label(change.previous_on)}: {name_list(change.new_missing)}",
                      SEVERITY_PROBLEM if tier1_new else SEVERITY_INFO))
    tier1 = [row.product for row in missing if row.tier == 1]
    if tier1:
        found.append(("tier1", f"{plural(len(tier1), 'must-stock line')} missing: {name_list(tier1)}", SEVERITY_PROBLEM))
    if store.brandd.missing:
        found.append(("brandd", f"BRANDD missing: {name_list(name.title() for name in store.brandd.missing)}", SEVERITY_INFO))
    extra = [row.product for row in missing if row.tier > 1]
    if extra:
        cooler = f" {store.cooler_size}" if store.cooler_size else ""
        found.append(("range", f"{plural(len(extra), 'extra-range line')} missing for the{cooler} cooler", SEVERITY_INFO))
    if not tier_counts(store):
        found.append(("no-audit", f"{NO_AUDIT}: check the full range", SEVERITY_INFO))
    rank = {rule: number for number, rule in enumerate(NEEDLE_RANK)}
    return sorted(found, key=lambda needle: (-needle[2], rank[needle[0]]))


def before_lines(store: "StoreFacts", limit: int = 3) -> list[tuple[str, str, int]]:
    return [needle for needle in needles(store) if needle[2] > SEVERITY_OK][:limit]


def top_issue(store: "StoreFacts") -> tuple[str, int]:
    top = before_lines(store, 1)
    return (top[0][1], top[0][2]) if top else ("Nothing flagged", SEVERITY_OK)


def talking_points(store: "StoreFacts", limit: int = 3) -> list[tuple[str, str]]:
    """Fixed sentence templates filled with the store's own figures, for the conversation with the manager."""
    points: list[tuple[str, str]] = []
    counts = tier_counts(store)
    missing = missing_skus(store)
    if 1 in counts:
        found, checked = counts[1]
        peer = ""
        if store.peers is not None and store.peers.stores >= PEER_MIN_STORES:
            peer = (f"; {store.peers.full_tier1} of {store.peers.stores} other {fascia_label(store)} stores on our pilot "
                    f"routes stock all {checked}")
        gaps = [row.product for row in missing if row.tier == 1]
        points.append(("talk-range", f"You stock {found} of our {checked} must-stock lines{peer}. Missing: {name_list(gaps, 3)}."
                       if gaps else f"You stock all {checked} of our must-stock lines{peer}."))
    visit = last_visit(store.history) if store.history is not None else None
    if visit is not None and visit.space_now is not None and visit.space_now.correct and not visit.space_dropped:
        now, prev = visit.space_now, visit.space_prev
        change = ""
        if prev is not None:
            change = (f", up from {prev.client:g} at the last count" if now.client > prev.client else
                      f", down from {prev.client:g} at the last count" if now.client < prev.client else
                      ", the same as at the last count")
        points.append(("talk-space", f"Client has {now.client:g} of your {now.total:g} cooler facings "
                                     f"({pct(now.share, 1)}){change}."))
    for tier in (2, 3):
        if tier in counts and counts[tier][0] < counts[tier][1]:
            found, checked = counts[tier]
            names = [row.product for row in missing if row.tier == tier]
            points.append((f"talk-tier{tier}", f"For a {store.cooler_size or COOLER_BY_TIER[tier]} cooler you have {found} "
                                               f"of {checked} lines in the {COOLER_BY_TIER[tier]} range; "
                                               f"{name_list(names)} would complete it."))
    if store.brandd.licensed and store.brandd.missing:
        stocked = sum(1 for ok in store.brandd.flavours.values() if ok)
        points.append(("talk-brandd", f"BRANDD: you have {stocked} of {len(store.brandd.flavours)} flavours; adding "
                                        f"{name_list(name.title() for name in store.brandd.missing)} completes the range."))
    return points[:limit]


def since_audit_line(store: "StoreFacts") -> tuple[str, int, str, str] | None:
    change = store.change
    if change is None or change.previous_on is None:
        return None
    parts = []
    if change.recovered:
        parts.append(f"{len(change.recovered)} back in")
    if change.new_missing:
        parts.append(f"{len(change.new_missing)} newly missing")
    return (f"Since the audit on {day_label(change.previous_on)}: " + (" · ".join(parts) if parts else "no change"),
            SEVERITY_PROBLEM if change.new_missing else SEVERITY_OK, "since-audit", "")


def tile_order(tiles: list[dict]) -> dict[str, int]:
    """Before you go in leads; then tiles flagged red, then the rest, each group in the default order."""
    rest = sorted((t for t in tiles if t["Section"] != "Before"),
                  key=lambda t: (0 if t["Severity"] == SEVERITY_PROBLEM else 1, SECTION_ORDER[t["Section"]]))
    order = {"Before": 1}
    order.update({t["Section"]: number for number, t in enumerate(rest, start=2)})
    return order


def route_kpis(stores: Iterable["StoreFacts"]) -> RouteKpis:
    """Tier counts over the SM's route stores, summed facings over their latest valid space counts, and WHS stores
    with a relay this quarter."""
    tiers: dict[int, tuple[int, int]] = {}
    client = total = 0.0
    relays = whs = 0
    any_history = False
    for store in stores:
        for tier, (found, checked) in tier_counts(store).items():
            have = tiers.get(tier, (0, 0))
            tiers[tier] = (have[0] + found, have[1] + checked)
        if store.history is None:
            continue
        any_history = True
        visit = last_visit(store.history)
        if visit.space_valid is not None:
            client += visit.space_valid.client
            total += visit.space_valid.total
        if store.is_whs:
            whs += 1
            relays += 1 if visit.relay is not None else 0
    return RouteKpis(tier=tiers, space=(client, total) if total else None,
                     relays=relays if any_history else None, whs_stores=whs)


def store_tiles(store: StoreFacts) -> list[dict]:
    """One summary per tile, in display order: a title, a headline figure, a caption and the tile's severity."""
    counts = tier_counts(store)
    found = sum(value[0] for value in counts.values())
    checked = sum(value[1] for value in counts.values())
    missing = missing_skus(store)
    priorities = priority_lines(store)
    tiles: list[dict] = []

    def tile(section: str, headline: str, caption: str, severity: int) -> None:
        tiles.append({"StoreKey": store.key, "Section": section, "Section Order": SECTION_ORDER[section],
                      "Title": TILE_TITLES[section], "Headline": headline, "Caption": caption, "Severity": severity})

    top = before_lines(store)
    if top:
        tile("Before", "1 thing" if len(top) == 1 else f"{len(top)} things", "Most important first",
             max(needle[2] for needle in top))
    else:
        tile("Before", "All clear", "Nothing flagged at this store", SEVERITY_OK)
    tile("LastVisit", *last_visit_tile(store))
    tile("KPIs", *kpi_tile(store))
    points = talking_points(store)
    if points:
        tile("Talk", "1 point" if len(points) == 1 else f"{len(points)} points", "From this store's own figures",
             SEVERITY_OK)
    else:
        tile("Talk", "Nothing yet", "No audit or valid space count to talk to", SEVERITY_INFO)

    if priorities:
        caption = "Top action" if len(priorities) == 1 else f"Top {len(priorities)} actions, most important first"
        tile("Priorities", f"{problem_count(store)} to fix", caption, SEVERITY_PROBLEM)
    elif not checked:
        tile("Priorities", "No audit", f"{NO_AUDIT}: check the full range", SEVERITY_INFO)
    else:
        tile("Priorities", "Nothing to fix", "Expected range in stock at the last audit", SEVERITY_OK)

    if checked:
        tile("Distribution", f"{round(100 * found / checked)}%", f"{found} of {checked} expected SKUs in stock",
             SEVERITY_INFO if found < checked else SEVERITY_OK)
    else:
        tile("Distribution", "No audit", f"{NO_AUDIT}: check the full range", SEVERITY_INFO)

    units = sum(install.units for install in store.installs)
    if store.installs:
        tile("Activations", f"{_units(units)} installed", "Energy campaign, at this store", SEVERITY_OK)
    else:
        tile("Activations", "0 installed", "No energy activation recorded here this campaign", SEVERITY_INFO)

    tile("Offers", "Not loaded", OFFERS_PLACEHOLDER, SEVERITY_INFO)

    gaps = len(missing) + len(store.brandd.missing)
    if gaps:
        parts = [f"{sum(1 for row in missing if row.tier == tier)} Tier {tier}" for tier in TIERS
                 if any(row.tier == tier for row in missing)]
        if store.brandd.missing:
            parts.append(f"{len(store.brandd.missing)} BRANDD")
        tile("Missing", plural(gaps, "SKU"), " · ".join(parts), SEVERITY_PROBLEM)
    elif not checked:
        tile("Missing", "No audit", NO_AUDIT, SEVERITY_INFO)
    else:
        tile("Missing", "Nothing missing", "Expected range in stock at the last audit", SEVERITY_OK)
    tiles.sort(key=lambda t: t["Section Order"])
    order = tile_order(tiles)
    for t in tiles:
        t["Tile Order"] = order[t["Section"]]
    return tiles


def brief_lines(store: StoreFacts, *, route: RouteActivations) -> list[dict]:
    """The detail lines under each tile, in tile and line order. Severity 2 marks a problem (red marker); Rule names
    the rule behind the line and Link holds a photo URL where there is one. Offers has no lines until the close sheet
    is loaded; a tile with nothing to list has no lines."""
    lines: list[dict] = []

    def add(section: str, text: str, severity: int, rule: str, link: str = "") -> None:
        order = sum(1 for line in lines if line["Section"] == section) + 1
        lines.append({"StoreKey": store.key, "Section": section, "Section Order": SECTION_ORDER[section],
                      "Line Order": order, "Text": text, "Severity": severity, "Rule": rule, "Link": link})

    for rule, text, severity in before_lines(store):
        add("Before", text, severity, rule)
    for text, severity, rule, link in last_visit_lines(store):
        add("LastVisit", text, severity, rule, link)
    for text, severity, rule, link in kpi_lines(store):
        add("KPIs", text, severity, rule, link)
    for rule, text in talking_points(store):
        add("Talk", text, SEVERITY_INFO, rule)

    for rule, text in priority_lines(store):
        add("Priorities", text, SEVERITY_PROBLEM, rule)

    counts = tier_counts(store)
    for tier in sorted(counts):
        found, checked = counts[tier]
        add("Distribution", f"Tier {tier} ({TIER_RANGE[tier]}): {found} of {checked}",
            SEVERITY_INFO if found < checked else SEVERITY_OK, f"tier-{tier}")
    unchecked = unchecked_count(store)
    if counts and unchecked:
        add("Distribution", f"{plural(unchecked, 'expected SKU')} not checked at the last audit", SEVERITY_INFO,
            "not-checked")
    if store.brandd.licensed:
        stocked = [name.title() for name, ok in store.brandd.flavours.items() if ok]
        when = f" · last capture {day_label(store.brandd.last_capture)}" if store.brandd.last_capture else \
            " · no capture recorded"
        add("Distribution", f"BRANDD (licensed): {len(stocked)} of {len(store.brandd.flavours)} flavours{when}",
            SEVERITY_INFO if store.brandd.missing else SEVERITY_OK, "brandd")
    since = since_audit_line(store)
    if since:
        add("Distribution", *since)
    add("Distribution", store.audit_note, SEVERITY_OK, "last-audit")

    by_feature: dict[str, list[Install]] = {}
    for install in sorted(store.installs, key=lambda row: (row.installed_on, row.feature)):
        by_feature.setdefault(install.feature, []).append(install)
    for feature, rows in sorted(by_feature.items(), key=lambda item: (item[1][0].installed_on, item[0])):
        units = sum(row.units for row in rows)
        shown = "" if units == 1 else f" × {_units(units)}"
        if len(rows) == 1:
            add("Activations", f"{feature}{shown} · {day_label(rows[0].installed_on)}", SEVERITY_OK,
                f"install-{rows[0].source}")
        else:
            add("Activations", f"{feature}{shown} · {day_label(rows[0].installed_on)} – {day_label(rows[-1].installed_on)} "
                               f"({len(rows)} installs)", SEVERITY_OK,
                "install-" + "+".join(sorted({row.source for row in rows})))
    text, severity = route_line(route)
    add("Activations", text, severity, "route-target")

    new = set(store.change.new_missing) if store.change else set()
    running = set(store.change.still_missing) if store.change else set()
    for row in missing_skus(store):
        flag = " · new" if row.product in new else " · 2 audits running" if row.product in running else ""
        add("Missing", f"{row.product} · Tier {row.tier}{flag}", SEVERITY_PROBLEM, f"gap-tier-{row.tier}")
    for name in store.brandd.missing:
        add("Missing", f"BRANDD {name.title()} 330ml · licensed store", SEVERITY_PROBLEM, "gap-brandd")
    lines.sort(key=lambda line: (line["Section Order"], line["Line Order"]))
    return lines


def route_label(next_visit: date, name: str) -> str:
    return f"{day_label(next_visit)} · {name}"


def route_sort(next_visit: date, order_in_day: int, sm_number: int = 0) -> int:
    """Date, then SM, then call order: unique across the pilot and in visit order within each SM's route."""
    return int(next_visit.strftime("%Y%m%d")) * 100000 + int(sm_number) * 1000 + int(order_in_day)


def check_unique(values: Iterable[str], what: str) -> None:
    seen: set[str] = set()
    dupes = sorted({value for value in values if value in seen or seen.add(value)})
    if dupes:
        raise ValueError(f"Duplicate {what}: {', '.join(dupes[:5])}")
