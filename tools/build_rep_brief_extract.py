"""Build the Client Rep Brief prototype extract (static files) with the scorecard app's own code.

    py tools\\build_rep_brief_extract.py --start 2026-10-27

Defaults: the 10 Impulse SMs under Casey Moore, a 14-day window (cut at the end of the loaded journey plan) and
the latest complete scorecard week. config/sm_reassignments.csv moves an absent SM's plan rows to the SM covering them;
the scorecard's own filters keep the plan names, so the reconciliation still compares like with like.

The scorecard app is imported read-only; nothing in it is changed. Power BI calls use auth.get_token() from the
shared cache and stop before any interactive sign-in. Model files are written to Rep_Brief\\data only after the
store-level figures reconcile with the scorecard's own results for the same week and stores.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import json
import re
import shutil
import sys
import time
import warnings
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable

import pandas as pd
import requests

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA = ROOT / "data"
APP_DIR = Path(r"C:\Users\you\Local\Client\streamlit-semantic-dashboard")
PLAN_PATH = Path(r"C:\Users\you\OneDrive - Company\Documents\Client\ROI Distribution Model"
                 r"\Data\Reference\JourneyPlans\P12 2026.xlsx")
TERRITORIES_PATH = PLAN_PATH.parents[1] / "Client_Territories.xlsx"
WORKSPACE_ID = "00000000-0000-0000-0000-000000000000"
# The legacy (PFS-era) activations model the scorecard's activation queries were written for. It moved to "Client ROI
# Activations PFS" on 20 Oct 2026, when the old dataset id was republished as a field system model with new columns.
ACTIVATIONS_DATASET_ID = "00000000-0000-0000-0000-000000000000"
CHANNEL = "Convenience"
PLAN_PERIOD = "P12 2026"
PLAN_START = date(2026, 11, 9)  # Client P12 = ISO weeks 46-49 (the model's Client calendar)
CAMPAIGN = "ENERGY"
STORE_SKU = "store_sku"
VISIT_SKU = "visit_sku"
PILOT_RSM = "Casey Moore"
PILOT_TEAM = "IMPULSE"
HISTORY_SINCE = date(2026, 4, 1)        # first Client visit in field system (1 Apr 2026)
VISIT_TABLE_SINCE = date(2026, 9, 21)   # Visit.csv and the tracking baseline start with the field system weeks
AUDIT_WEEKS_BACK = 8                    # how far back to look for the audit before the latest one
KPI_RULES_PATH = Path(r"C:\Users\you\Local\Client\Quarterly_KPIs\cache\scratch_inputs\kpi_rules.csv")
CONFIG = ROOT / "config"
REASSIGNMENTS_PATH = CONFIG / "sm_reassignments.csv"
TENANT_PATH = CONFIG / "tenant.json"
RELAY_QUESTION = "Q0000000102"          # Have you performed a relay on this visit?
PRESENTATION_QUESTION = "Q0000000116"   # Have you reset Presentation Stock during this visit?

sys.path.insert(0, str(APP_DIR))
sys.path.insert(0, str(HERE))
import auth  # noqa: E402
import availability_source as av  # noqa: E402
import carry_forward as cf  # noqa: E402
import data_layer as d  # noqa: E402
import journey_plan as jp  # noqa: E402
import brandd as m_brandd  # noqa: E402
import sql_source as sq  # noqa: E402
import store_tiers as st  # noqa: E402

import rep_brief_logic as logic  # noqa: E402
import reassignments as ra  # noqa: E402
import store_lookup as lookup  # noqa: E402
import teams_card  # noqa: E402

# Store x SKU grain for the app's own query builders (runtime only; the app's files are not edited).
av.GROUP_COLUMNS[STORE_SKU] = (av.STORE_KEY, "'d_Products'[Section]", "'d_Products'[Brand]", "'d_Products'[Product]",
                               "'d_Products'[Tier]")
av.GROUP_COLUMNS[VISIT_SKU] = (av.STORE_KEY, "'f_Availability'[Visit_Ref]", "'f_Availability'[Visit_YearWeek]",
                               "'d_Products'[Product]", "'d_Products'[Tier]")
cf.GROUP_KEYS[STORE_SKU] = ["Pfs", "Section", "Brand", "Product", "Tier"]


def log(message: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {message}", flush=True)


POWER_BI_RETRY_WAITS = (5, 15, 45)   # seconds before each retry of a dropped Power BI connection


def retry_dropped_connections(function):
    """The scorecard retries Power BI's 5xx answers but not a dropped connection (one reset kills a 3-minute build).
    At build time a dropped connection is retried too; an HTTP answer (a query error included) never is."""
    @functools.wraps(function)
    def call(*args, **kwargs):
        for wait in (*POWER_BI_RETRY_WAITS, None):
            try:
                return function(*args, **kwargs)
            except RuntimeError as error:
                cause = error.__cause__
                if (wait is None or not isinstance(cause, requests.RequestException)
                        or isinstance(cause, requests.HTTPError)):
                    raise
                log(f"Power BI connection dropped ({cause.__class__.__name__}); retrying in {wait}s")
                time.sleep(wait)
    return call


d.execute_dax_query = retry_dropped_connections(d.execute_dax_query)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def norm(value) -> str:
    return " ".join(str(value or "").upper().split())


def tier_number(value) -> int | None:
    match = re.fullmatch(r"TIER\s+([123])", norm(value))
    return int(match.group(1)) if match else None


def read_plan() -> pd.DataFrame:
    raw = pd.read_excel(PLAN_PATH, sheet_name="Journey Plan", dtype=object)
    raw["_row"] = range(len(raw))
    return raw


def pilot_sms(raw: pd.DataFrame, rsm: str, team: str) -> list[str]:
    rows = raw[(raw["RSM"].map(norm) == norm(rsm)) & (raw["TEAM"].map(norm) == norm(team))]
    if rows.empty:
        raise SystemExit(f"No {team} journey-plan rows under RSM {rsm!r} in {PLAN_PATH.name}.")
    return sorted({str(sm).strip() for sm in rows["SM"]})


def default_app_url() -> str:
    """The published app's play link from config/tenant.json (blank if the app isn't deployed)."""
    try:
        url = json.loads(TENANT_PATH.read_text(encoding="utf-8"))["app"]["play_url"]
    except (OSError, KeyError, TypeError, ValueError):
        return ""
    return f"{url}&hidenavbar=true" if url else ""


def load_route(raw: pd.DataFrame, sms: list[str], team: str, start: date, end: date) -> tuple[pd.DataFrame, dict]:
    """The SMs' calls in the window from the journey plan (their rows for the team, wherever the RSM)."""
    blank = raw["Week"].isna() | raw["Day"].isna()
    wanted = {norm(sm) for sm in sms}
    mine = raw[raw["SM"].map(norm).isin(wanted) & (raw["TEAM"].map(norm) == norm(team))]
    absent = sorted(wanted - set(mine["SM"].map(norm)))
    if absent:
        raise SystemExit(f"No {team} journey-plan rows for: {', '.join(absent)}")
    if (mine["Week"].isna() | mine["Day"].isna()).any():
        raise SystemExit("Some of the SMs' journey-plan rows have no Week or Day; fix the plan before building.")
    mine = mine.assign(**{"Visit Date": [logic.plan_date(PLAN_START, int(w), int(dd)) for w, dd in zip(mine["Week"], mine["Day"])]})
    window = mine[(mine["Visit Date"] >= start) & (mine["Visit Date"] <= end)].sort_values(["Visit Date", "_row"]).copy()
    window["Order In Day"] = window.groupby(["SM", "Visit Date"]).cumcount() + 1
    window["StoreKey"] = window["Code"].map(jp.normalize_code)
    window["Pfs"] = window["PFS REF"].map(jp.normalize_pfs)
    window["SM"] = window["SM"].astype(str).str.strip()
    info = {"plan_rows": int(len(raw)), "plan_rows_without_week_or_day": int(blank.sum()),
            "sm_rows_in_period": int(len(mine)), "calls_in_window": int(len(window)),
            "calls_in_window_by_sm": {sm: int(n) for sm, n in window.groupby("SM").size().items()}}
    return window, info


def build_config() -> "d.PowerBIConfig":
    return d.PowerBIConfig(workspace_id=WORKSPACE_ID, core_dataset_id=d.DEFAULT_CONVENIENCE_DATASET_ID,
                           journey_plan_path=str(PLAN_PATH), activations_dataset_id=ACTIVATIONS_DATASET_ID)


def expected_range(token: str, config) -> dict[int, list[str]]:
    products = d._execute_metadata_query(dax_query=av.PRODUCT_ATTRIBUTES_QUERY, access_token=token, workspace_id=WORKSPACE_ID,
                                         dataset_id=config.availability_dataset_id, verify_ssl=config.verify_ssl)
    products = d._canonical_model_labels(products)
    excluded = {norm(name) for name in av.TIER_EXCLUDED_PRODUCTS}
    keep = products[(products["Section"].map(norm) == "DRINK NOW") & ~products["Product"].map(norm).isin(excluded)]
    ranges: dict[int, list[str]] = defaultdict(list)
    for product, tier in zip(keep["Product"], keep["Tier"]):
        number = tier_number(tier)
        if number:
            ranges[number].append(str(product))
    return {tier: sorted(set(ranges[tier])) for tier in logic.TIERS}


def store_sku_results(token: str, config, filters, universe, blocks, week: str) -> tuple[pd.DataFrame, dict, list]:
    """Store x SKU stocked / checked for the week, built exactly as data_layer._availability_frame builds the tier
    figures (field system answers in the 4-week window, incomplete audits set aside with their stand-ins, PFS results
    for store x products with no field system answer, tier blocks), but kept at store x SKU grain."""
    diagnostics: list = []
    sm_values = list(filters.sm)
    partitions = d._new_tier_block_partitions(blocks)
    carry, notes = d._carry_forward_context(access_token=token, config=config, channel_name=CHANNEL, weeks=[week])
    diagnostics.extend(notes)
    if carry is None:
        raise SystemExit("The scorecard's PFS carry-forward context is unavailable: " + "; ".join(n.get("message", "") for n in notes))
    incomplete = carry.incomplete
    store_filters = {"rtm": (), "rbm": (), "rsm": [], "sm": tuple(sm_values), "badges": ()}
    model_store_filters = {key: value for key, value in store_filters.items() if key != "sm"}
    model_store_filters["store_codes"] = d._sm_store_codes(universe, sm_values)
    table_kwargs = dict(channel_name=CHANNEL, sections=["Drink Now"], tiers=(), products=[], store_filters=model_store_filters,
                        tier_scoped=True, brand_scoped=False, window_weeks=d._distribution_window_weeks(universe),
                        excluded_visits=tuple(sorted(incomplete.visits)))
    tables = av.filter_tables(**table_kwargs, weeks=[week], store_universe=universe.lr_codes)
    counts = d._execute_partitioned_query(access_token=token, config=config, dataset_id=config.availability_dataset_id,
                                          queries=[av.availability_counts_query(STORE_SKU, tables + extra) for extra in partitions])
    frames = []
    if not counts.empty:
        frames.append(counts.assign(Source="field system"))
    if incomplete.stand_ins:
        labels = d._stand_in_labels(access_token=token, config=config, channel_name=CHANNEL, counts=counts, carry=carry,
                                    weeks={stand_in.week for stand_in in incomplete.stand_ins})
        stand_in = d._stand_in_counts(access_token=token, config=config, incomplete=incomplete, group_by=STORE_SKU,
                                      partitions=partitions, table_kwargs=table_kwargs, plan_stores=universe.stores, labels=labels)
        if not stand_in.empty:
            frames.append(stand_in.assign(Source="field system (stand-in for an incomplete audit)"))
    pairs = jp.store_code_pairs(universe.stores)
    pfs_by_lr = {code: pfs for pfs, code in pairs}
    lr_by_pfs = {pfs: code for pfs, code in pairs}
    rm = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if not rm.empty:
        rm["LR"] = rm[av.STORE_KEY_NAME].map(jp.normalize_code)
        rm["Pfs"] = rm["LR"].map(pfs_by_lr).fillna("")
    complement_kwargs = dict(sections=["Drink Now"], tiers=(), products=[], store_filters=store_filters, tier_scoped=True,
                             eligible={n: blocks.eligible_pfs_refs(n) for n in st.RESTRICTED_TIERS},
                             last_audit=carry.last_audit,
                             window_days=d.DISTRIBUTION_WINDOW_DAYS if carry.last_audit is not None else None)
    pfs, _ = cf.complement_counts(carry.snapshot, carry.population, carry.covered, group_by=STORE_SKU, **complement_kwargs)
    if not pfs.empty:
        pfs = pfs.assign(Source="PFS", LR=pfs["Pfs"].map(jp.normalize_pfs).map(lr_by_pfs).fillna(""),
                         Pfs=pfs["Pfs"].map(jp.normalize_pfs))
    columns = ["YearWeek", "LR", "Pfs", "Section", "Brand", "Product", "Tier", "Available", "Possible", "Source"]
    combined = pd.concat([frame[columns] for frame in (rm, pfs) if not frame.empty], ignore_index=True)
    combined = combined[pd.to_numeric(combined["YearWeek"], errors="coerce") == av.year_week(week)].copy()
    combined["Available"] = pd.to_numeric(combined["Available"], errors="coerce").fillna(0.0)
    combined["Possible"] = pd.to_numeric(combined["Possible"], errors="coerce").fillna(0.0)
    context = {"carry": carry, "incomplete_visits": len(incomplete.visits), "stand_ins": len(incomplete.stand_ins)}
    return combined, context, diagnostics


def bootcamp_store_sku_results(token: str, config, blocks, week: str, codes: list[str], pfs_by_code: dict) -> pd.DataFrame:
    """Route stores the scorecard leaves out of its universe (Bootcamp RBM): the same field system rules (4-week
    window, incomplete audits set aside with the scorecard's own check, tier blocks) but no PFS fallback, because the
    scorecard never builds a carry-forward for them."""
    if not codes:
        return pd.DataFrame()
    raw = d._execute_metadata_query(
        dax_query=av.audited_surveys_query(CHANNEL, [week], codes, window_weeks=d.DISTRIBUTION_WINDOW_WEEKS),
        access_token=token, workspace_id=WORKSPACE_ID, dataset_id=config.availability_dataset_id, verify_ssl=config.verify_ssl)
    incomplete = d._incomplete_visits(raw)
    table_kwargs = dict(channel_name=CHANNEL, sections=["Drink Now"], tiers=(), products=[], store_filters={"store_codes": codes},
                        tier_scoped=True, brand_scoped=False, window_weeks=d.DISTRIBUTION_WINDOW_WEEKS,
                        excluded_visits=tuple(sorted(incomplete)))
    tables = av.filter_tables(**table_kwargs, weeks=[week], store_universe=codes)
    counts = d._execute_partitioned_query(access_token=token, config=config, dataset_id=config.availability_dataset_id,
                                          queries=[av.availability_counts_query(STORE_SKU, tables + extra)
                                                   for extra in d._new_tier_block_partitions(blocks)])
    if counts.empty:
        return counts
    counts["LR"] = counts[av.STORE_KEY_NAME].map(jp.normalize_code)
    counts["Pfs"] = counts["LR"].map(pfs_by_code).fillna("")
    counts["Source"] = "field system (Bootcamp store, outside the scorecard)"
    counts = counts[pd.to_numeric(counts["YearWeek"], errors="coerce") == av.year_week(week)].copy()
    counts["Available"] = pd.to_numeric(counts["Available"], errors="coerce").fillna(0.0)
    counts["Possible"] = pd.to_numeric(counts["Possible"], errors="coerce").fillna(0.0)
    return counts[["YearWeek", "LR", "Pfs", "Section", "Brand", "Product", "Tier", "Available", "Possible", "Source"]]


def reconcile_distribution(token: str, config, filters, blocks, week: str, combined: pd.DataFrame) -> dict:
    reference = d._availability_frame(access_token=token, config=config, filters=filters, channel_name=CHANNEL, weeks=[week],
                                      group_by="tier", section_override="Drink Now", tier_blocks=blocks)
    ref = reference[pd.to_numeric(reference["YearWeek"], errors="coerce") == av.year_week(week)]
    mine = combined.groupby("Tier")[["Available", "Possible"]].sum()
    rows, ok = [], True
    for tier, available, possible in zip(ref["Tier"], ref["Available"], ref["Possible"]):
        got = mine.loc[tier] if tier in mine.index else pd.Series({"Available": 0.0, "Possible": 0.0})
        match = abs(float(got["Available"]) - float(available)) < 1e-9 and abs(float(got["Possible"]) - float(possible)) < 1e-9
        ok &= match
        rows.append({"tier": str(tier), "scorecard_available": float(available), "scorecard_possible": float(possible),
                     "extract_available": float(got["Available"]), "extract_possible": float(got["Possible"]),
                     "scorecard_pct": round(float(available) / float(possible), 6) if possible else None, "match": bool(match)})
    extra = sorted(set(mine.index) - set(ref["Tier"]))
    if extra:
        ok = False
    return {"check": "W-tier distribution for the SM's stores equals data_layer._availability_frame(group_by='tier')",
            "rows": rows, "tiers_only_in_extract": [str(t) for t in extra], "passed": bool(ok)}


def brandd_per_store(*, legacy, legacy_checks, checks, stores, as_of: date) -> tuple[set, dict]:
    """brandd.off_licence_snapshot's own rules, kept per store: the off-licence universe and each store's latest
    positive capture as of the week end."""
    base = legacy[legacy["channel"].isin(m_brandd.LEGACY_CHANNELS[CHANNEL])]
    new = checks[checks["visit_date"] <= as_of] if not checks.empty else checks
    new_captures = m_brandd._field_system_captures(new)
    inferred = set(new_captures["key"])
    field = stores[m_brandd._in_channel(stores["badge"], CHANNEL)] if not stores.empty else stores
    if not field.empty:
        field = field.assign(key=m_brandd._key(field["lr_code"], field["store_id"], "id:"))
        recorded_yes = set(field.loc[field["off_licence"] == "YES", "key"])
        recorded_no = set(field.loc[field["off_licence"] == "NO", "key"]) - inferred - recorded_yes
    else:
        recorded_yes, recorded_no = set(), set()
    universe = (set(base["key"]) | recorded_yes | inferred) - recorded_no
    old = legacy_checks[legacy_checks["visit_date"] <= as_of] if not legacy_checks.empty else legacy_checks
    frames = [frame for frame in (old, new_captures) if not frame.empty]
    latest: dict = {}
    if frames:
        captures = pd.concat(frames, ignore_index=True)
        captures = captures[captures["key"].isin(universe)]
        last = captures.sort_values(["visit_date", "start_datetime"], kind="stable").drop_duplicates("key", keep="last")
        latest = {row["key"]: row for _, row in last.iterrows()}
    return universe, latest


def brandd_section(token: str, config, week_end: date, week: str) -> tuple[set, dict, dict, list]:
    diagnostics: list = []
    legacy, legacy_checks, facts_error = d._brandd_inputs(access_token=token, config=config, dataset_id=config.convenience_dataset_id)
    filters = d.DashboardFilters(channels=(CHANNEL,), week=(week,))
    checks = d._sql_visits(sq.load_brandd_checks, config=config, filters=filters, channel_name=CHANNEL,
                           metric="Distribution %", diagnostics=diagnostics, by_store=True)
    stores = sq.load_store_off_licence()
    snapshot = m_brandd.off_licence_snapshot(legacy=legacy, legacy_checks=legacy_checks, checks=checks, stores=stores,
                                         channel_name=CHANNEL, as_of=week_end)
    universe, latest = brandd_per_store(legacy=legacy, legacy_checks=legacy_checks, checks=checks, stores=stores, as_of=week_end)
    stocked = {flavour: sum(1 for row in latest.values() if bool(row[flavour])) for flavour in m_brandd.FLAVOURS}
    passed = len(universe) == snapshot.universe and stocked == snapshot.stocked
    reconciliation = {"check": "BRANDD per-store universe and flavour counts equal brandd.off_licence_snapshot (channel)",
                      "scorecard_universe": snapshot.universe, "extract_universe": len(universe),
                      "scorecard_stocked": snapshot.stocked, "extract_stocked": stocked, "legacy_facts_error": facts_error,
                      "sql_extract": sq.extract_info(checks), "passed": bool(passed)}
    return universe, latest, reconciliation, diagnostics


def activations_section(token: str, config, route_lr_by_sm: dict[str, set[str]], week: str, pfs_by_lr: dict,
                        plan_names: dict[str, tuple[str, ...]]) -> tuple[dict, dict, list, pd.DataFrame]:
    """Energy campaign installs on the route stores (legacy model before the cutover, field system POS after) and each
    SM's campaign target, as the scorecard counts them (a covering SM gets the target of the plan names they cover).
    Also returns the POS placements (with photos)."""
    route_lr = set().union(*route_lr_by_sm.values())
    diagnostics: list = []
    cutover = d._new_source_cutover(config)
    cutover_monday = sq.iso_week_start(cutover)
    week_end = sq.iso_week_end(week)
    codes = d._activation_feature_codes(access_token=token, config=config, campaign=CAMPAIGN, year=week_end.year)
    installs: dict[str, list[logic.Install]] = defaultdict(list)
    query = """
EVALUATE
CALCULATETABLE(
    SELECTCOLUMNS('f_Activations', "Store_ID", 'f_Activations'[Store_ID], "Date", 'f_Activations'[Date],
        "Activations", 'f_Activations'[Activations], "Code", 'f_Activations'[Activation Code]),
    'f_Activations'[Year] = "%d"
)""" % week_end.year
    legacy = d.execute_dax_query(access_token=token, workspace_id=WORKSPACE_ID, dataset_id=config.activations_dataset_id,
                                 dax_query=query, verify_ssl=config.verify_ssl)
    lr_by_pfs = {pfs: lr for lr, pfs in pfs_by_lr.items()}
    if not legacy.empty:
        legacy["Pfs"] = legacy["Store_ID"].astype(str).str.extract(r"^(S\d+)", expand=False).map(jp.normalize_pfs)
        legacy["LR"] = legacy["Pfs"].map(lr_by_pfs)
        legacy["Day"] = pd.to_datetime(legacy["Date"]).dt.date
        legacy["Code"] = legacy["Code"].astype(str).str.strip().str.upper()
        keep = legacy[legacy["Code"].isin(codes) & (legacy["Day"] < cutover_monday) & legacy["LR"].isin(route_lr)]
        for row in keep.itertuples():
            installs[row.LR].append(logic.Install(codes[row.Code], row.Day, float(row.Activations or 0), "legacy"))
    filters = d.DashboardFilters(channels=(CHANNEL,), week=(week,))
    pos = d._sql_visits(sq.load_pos_placements, config=config, filters=filters, channel_name=CHANNEL,
                        metric="Activations Count", diagnostics=diagnostics)
    if not pos.empty:
        weeks = {f"W{n} {week_end.year}" for n in range(int(cutover.split()[0][1:]), int(week.split()[0][1:]) + 1)}
        window = pos[pos["visit_date"].map(sq.iso_week_label).isin(weeks) & pos["code"].isin(set(codes))]
        window = window[window["new_maintained"].fillna("").str.upper() != "MAINTAINED"]
        window = window[window["lr_code"].map(jp.normalize_code).isin(route_lr)]
        for row in window.itertuples():
            installs[jp.normalize_code(row.lr_code)].append(
                logic.Install(codes[row.code], row.visit_date, float(row.installed or 0), "field-system"))
    rep_weeks = tuple(f"W{n} {week_end.year}" for n in range(1, int(cutover.split()[0][1:])))
    targets: dict[str, float | None] = {}
    per_sm: dict[str, dict] = {}
    for sm in sorted(route_lr_by_sm):
        rep = d._activations_rows(access_token=token, config=config, channel_name=CHANNEL,
                                  filters=d.DashboardFilters(channels=(CHANNEL,), sm=plan_names.get(sm, (sm,)), week=rep_weeks))
        targets[sm] = float(pd.to_numeric(rep.get("target_value"), errors="coerce").sum()) if not rep.empty else None
        mine = route_lr_by_sm[sm]
        per_sm[sm] = {"rep_target": targets[sm],
                      "rep_legacy_installs_before_cutover": float(pd.to_numeric(rep.get("value"), errors="coerce").sum())
                      if not rep.empty else None,
                      "route_installs": float(sum(i.units for lr in mine for i in installs.get(lr, []))),
                      "route_stores_with_install": sum(1 for lr in mine if installs.get(lr))}
    summary = {"campaign": CAMPAIGN, "codes": len(codes), "by_sm": per_sm,
               "route_installs": float(sum(i.units for rows in installs.values() for i in rows)),
               "pos_extract": sq.extract_info(pos), "cutover": cutover}
    return dict(installs), summary, diagnostics, pos


def latest_rm_audits(token: str, config, week: str, sm_codes: list[str], incomplete_visits: int) -> dict[str, int]:
    """Week of each store's latest complete field system audit in the 4-week window (incomplete audits set aside with
    the scorecard's own check)."""
    raw = d._execute_metadata_query(
        dax_query=av.audited_surveys_query(CHANNEL, [week], sm_codes, window_weeks=d.DISTRIBUTION_WINDOW_WEEKS),
        access_token=token, workspace_id=WORKSPACE_ID, dataset_id=config.availability_dataset_id, verify_ssl=config.verify_ssl)
    latest: dict[str, int] = {}
    if raw.empty:
        return latest
    incomplete = d._incomplete_visits(raw)
    raw = raw[~raw["Visit_Ref"].astype(str).str.strip().isin(incomplete)]
    for code, visit_week in zip(raw[av.STORE_KEY_NAME].map(jp.normalize_code), pd.to_numeric(raw["Visit_YearWeek"], errors="coerce")):
        if code and pd.notna(visit_week):
            latest[code] = max(latest.get(code, 0), int(visit_week))
    return latest


def sql_config() -> "sq.SqlSourceConfig":
    return sq.SqlSourceConfig.from_env()


def sql_frame(sql: str) -> pd.DataFrame:
    """A live field system query through the scorecard's own runner (timeouts, VPN message); nothing is cached."""
    return sq._query_frame(sql, sql_config())


def sm_directory(sms: list[str]) -> pd.DataFrame:
    """Each pilot SM's login, from the field system user list (journey-plan name, or the override in
    config/sm_directory_overrides.csv where field system spells the name differently). Active users come first."""
    overrides = {}
    path = CONFIG / "sm_directory_overrides.csv"
    if path.exists():
        table = pd.read_csv(path, keep_default_na=False, dtype=str)
        overrides = {norm(row["Plan Name"]): row["field system Name"].strip() for _, row in table.iterrows()}
    rm_names = {sm: overrides.get(norm(sm), sm) for sm in sms}
    listed = ", ".join("N'" + name.replace("'", "''") + "'" for name in sorted(set(rm_names.values())))
    users = sql_frame(f"SELECT [Name], [Email], [IsActive] FROM [dbo].[User] "
                      f"WHERE REPLACE([Name], NCHAR(8217), '''') IN ({listed})")
    users["Key"] = users["Name"].astype(str).str.replace("’", "'").map(norm)
    users["Rank"] = (~users["IsActive"].astype(bool)).astype(int) * 2 + (~users["Email"].astype(str).str.lower()
                                                                          .str.endswith("@agency-int.com")).astype(int)
    rows = []
    for sm in sms:
        found = users[users["Key"] == norm(rm_names[sm])].sort_values(["Rank", "Email"])
        best = found.iloc[0] if not found.empty else None
        rows.append({"SM": sm, "field system Name": rm_names[sm],
                     "Login": str(best["Email"]).strip().lower() if best is not None else "",
                     "Login Status": ("Active" if bool(best["IsActive"]) else "Inactive in field system") if best is not None
                     else "Not found in field system"})
    return pd.DataFrame(rows)


def load_kpi_rules(team: str) -> tuple[str, dict[str, "logic.KpiRule"], pd.DataFrame]:
    """The latest quarter's KPI parts for the team from kpi_rules.csv (the quarterly bonus rules)."""
    table = pd.read_csv(KPI_RULES_PATH, keep_default_na=False, na_values=[""])
    quarter = str(table["quarter_key"].max())
    rows = table[(table["quarter_key"] == quarter) & (table["team"].map(norm) == norm(team))].copy()
    rules = {}
    for row in rows.itertuples():
        threshold = pd.to_numeric(row.threshold, errors="coerce")
        rules[row.part_code] = logic.KpiRule(row.part_code, f"{row.kpi_name}: {row.part_name}",
                                             None if pd.isna(threshold) else float(threshold), str(row.rule_text))
    return quarter, rules, rows


def quarter_start(quarter_key: str) -> date:
    """Client quarters are 13 ISO weeks (Q3 2026 = 29 Jun to 27 Sep 2026)."""
    year, number = quarter_key.split("-Q")
    return date.fromisocalendar(int(year), 13 * (int(number) - 1) + 1, 1)


def sql_codes(codes: Iterable[str]) -> str:
    return ", ".join("'" + code.replace("'", "''") + "'" for code in sorted(codes))


def load_visits(codes: set[str]) -> pd.DataFrame:
    """Every scheduled Client call at the stores since field system started (any owner, active or not), with the
    status, the rep's name, minutes in store and the visit note."""
    sql = f"""
SELECT v.[Id] AS Visit_ID, v.[Name] AS Visit_Ref, UPPER(LTRIM(RTRIM(s.[LR_Code__c]))) AS LR_Code,
       v.[OMNIISG1__Start_Date_Time__c] AS Start_DateTime, CAST(v.[OMNIISG1__Start_Date_Time__c] AS DATE) AS Visit_Date,
       v.[OMNIISG1__Visit_Status__c] AS Status, v.[OMNIISG1__Owner_Name__c] AS Owner,
       v.[OMNIISG1__Duration__c] AS Minutes, v.[OMNIISG1__Current_Visit_Notes__c] AS Note
FROM [dbo].[OMNIISG1__Visit__c] v
INNER JOIN [dbo].[OMNIISG1__Store__c] s ON s.[Id] = v.[OMNIISG1__Store__c]
WHERE v.[IsDeleted] = 0
  AND v.[OMNIISG1__Start_Date_Time__c] >= '{HISTORY_SINCE:%Y%m%d}'
  AND v.[OMNIISG1__Visit_Status__c] IN ({sq._sql_list(sq.SCHEDULED_STATUSES)})
  AND v.[OMNIISG1__Project__c] IN ({sq._sql_list(sq.CLIENT_PROJECT_IDS)})
  AND UPPER(LTRIM(RTRIM(s.[LR_Code__c]))) IN ({sql_codes(codes)})"""
    frame = sql_frame(sql)
    frame["Visit_Date"] = pd.to_datetime(frame["Visit_Date"]).dt.date
    frame["Start_DateTime"] = pd.to_datetime(frame["Start_DateTime"])
    return frame.sort_values(["LR_Code", "Start_DateTime", "Visit_Ref"]).reset_index(drop=True)


def load_feature_answers(since: date) -> pd.DataFrame:
    """Yes answers to the relay and presentation-stock questions since the quarter started."""
    sql = f"""
WITH {sq._visit_scope_cte(since)},
{sq._visit_answers_cte((RELAY_QUESTION, PRESENTATION_QUESTION))}
SELECT va.[Visit_ID], va.[Question], va.[Answer_Text], fv.[Visit_Date], UPPER(LTRIM(RTRIM(s.[LR_Code__c]))) AS LR_Code
FROM Visit_Answers va
INNER JOIN Filtered_Visits fv ON fv.[Visit_ID] = va.[Visit_ID]
LEFT JOIN [dbo].[OMNIISG1__Store__c] s ON s.[Id] = fv.[Store_ID]
WHERE va.[Answer_Text] = 'Yes'"""
    frame = sql_frame(sql)
    frame["Visit_Date"] = pd.to_datetime(frame["Visit_Date"]).dt.date
    frame["Question"] = frame["Question"].map({RELAY_QUESTION: "relay", PRESENTATION_QUESTION: "presentation"})
    return frame


def supplier_label(text) -> str:
    words = " ".join(str(text or "").split()).split(" ")
    return " ".join(word.capitalize() if word.isalpha() and len(word) > 3 else word for word in words if word)


def audit_visits(token: str, config, week: str, codes: list[str]) -> pd.DataFrame:
    """Each store's complete field system audits week by week over the last AUDIT_WEEKS_BACK weeks (incomplete ones
    set aside with the scorecard's own check): LR, Visit_Ref, Visit_YearWeek."""
    year_week = av.year_week(week)
    weeks = [week]
    for _ in range(AUDIT_WEEKS_BACK):
        year_week = av.previous_year_week(year_week)
        weeks.append(av.week_label(year_week))
    raw = d._execute_metadata_query(dax_query=av.audited_surveys_query(CHANNEL, weeks, codes, window_weeks=1),
                                    access_token=token, workspace_id=WORKSPACE_ID, dataset_id=config.availability_dataset_id,
                                    verify_ssl=config.verify_ssl)
    if raw.empty:
        return pd.DataFrame(columns=["LR", "Visit_Ref", "Visit_YearWeek"])
    incomplete = d._incomplete_visits(raw)
    raw = raw[~raw["Visit_Ref"].astype(str).str.strip().isin(incomplete)].copy()
    raw["LR"] = raw[av.STORE_KEY_NAME].map(jp.normalize_code)
    raw["Visit_Ref"] = raw["Visit_Ref"].astype(str).str.strip()
    raw["Visit_YearWeek"] = pd.to_numeric(raw["Visit_YearWeek"], errors="coerce").astype("Int64")
    return raw[["LR", "Visit_Ref", "Visit_YearWeek"]].dropna().drop_duplicates().sort_values(["LR", "Visit_YearWeek", "Visit_Ref"])


def visit_answers(token: str, config, wanted: list[tuple[str, str, int]]) -> dict[str, dict[str, tuple[float, float]]]:
    """SKU answers (available, possible) at the given audits (store, Visit_Ref, Visit_YearWeek), keyed by Visit_Ref
    then product label."""
    by_week: dict[int, set[str]] = defaultdict(set)
    for lr, _, visit_week in wanted:
        by_week[int(visit_week)].add(lr)
    refs = {ref for _, ref, _ in wanted}
    answers: dict[str, dict[str, tuple[float, float]]] = defaultdict(dict)
    for visit_week, codes in sorted(by_week.items()):
        tables = av.filter_tables(channel_name=CHANNEL, weeks=[av.week_label(visit_week)], sections=["Drink Now"],
                                  tier_scoped=True, store_filters={"store_codes": sorted(codes)}, window_weeks=1)
        frame = d._execute_metadata_query(dax_query=av.availability_counts_query(VISIT_SKU, tables), access_token=token,
                                          workspace_id=WORKSPACE_ID, dataset_id=config.availability_dataset_id,
                                          verify_ssl=config.verify_ssl)
        for row in frame.itertuples(index=False):
            ref = str(getattr(row, "Visit_Ref")).strip()
            if ref in refs:
                answers[ref][logic.product_label(row.Product)] = (float(row.Available or 0), float(row.Possible or 0))
    return dict(answers)


def audit_changes(token: str, config, audits: pd.DataFrame, snapshot_weeks: dict[str, int],
                  expected_by_lr: dict[str, dict[int, list[str]]], visit_dates: dict[str, date]) -> tuple[dict, dict]:
    """The store's latest audit against the audit before it, over its expected range. Only stores whose latest audit
    is the one behind this week's figures get a comparison."""
    latest, previous = {}, {}
    for lr, rows in audits.groupby("LR"):
        rows = rows.sort_values(["Visit_YearWeek", "Visit_Ref"])
        last = rows.iloc[-1]
        if snapshot_weeks.get(lr) != int(last["Visit_YearWeek"]):
            continue
        latest[lr] = (last["Visit_Ref"], int(last["Visit_YearWeek"]))
        earlier = rows[rows["Visit_YearWeek"] < last["Visit_YearWeek"]]
        if not earlier.empty:
            previous[lr] = (earlier.iloc[-1]["Visit_Ref"], int(earlier.iloc[-1]["Visit_YearWeek"]))
    wanted = [(lr, ref, week) for lr, (ref, week) in latest.items()] + [(lr, ref, week) for lr, (ref, week) in previous.items()]
    answers = visit_answers(token, config, wanted) if wanted else {}
    changes, stats = {}, {"stores_with_latest_audit": len(latest), "stores_with_previous_audit": len(previous)}
    for lr, (ref, visit_week) in latest.items():
        now = answers.get(ref, {})
        if lr not in previous:
            changes[lr] = logic.AuditChange(None, visit_dates.get(ref, av._week_monday(visit_week)))
            continue
        before_ref, before_week = previous[lr]
        before = answers.get(before_ref, {})
        recovered, new_missing, still = [], [], []
        for tier in sorted(expected_by_lr.get(lr, {})):
            for product in expected_by_lr[lr][tier]:
                a, b = now.get(product), before.get(product)
                if not a or not b or a[1] <= 0 or b[1] <= 0:
                    continue
                if a[0] > 0 and b[0] <= 0:
                    recovered.append(product)
                elif a[0] <= 0 and b[0] > 0:
                    new_missing.append(product)
                elif a[0] <= 0 and b[0] <= 0:
                    still.append(product)
        changes[lr] = logic.AuditChange(visit_dates.get(before_ref, av._week_monday(before_week)),
                                        visit_dates.get(ref, av._week_monday(visit_week)),
                                        tuple(recovered), tuple(new_missing), tuple(still))
    return changes, stats


def unique_names(calls: pd.DataFrame) -> dict[str, str]:
    """Display names that are unique across the pilot: a clash gets the next part of the plan name, then the LR code."""
    names = {row["StoreKey"]: logic.display_name(row["Name"], row["Badge"]) for row in calls.to_dict("records")}
    raw = {row["StoreKey"]: str(row["Name"]) for row in calls.to_dict("records")}
    counts = pd.Series(list(names.values())).value_counts()
    for key, name in list(names.items()):
        if counts.get(name, 0) > 1:
            parts = [part.strip() for part in raw[key].split(",") if part.strip()]
            extra = parts[1].title() if len(parts) > 1 else ""
            names[key] = f"{name} {extra}".strip() if extra else name
    counts = pd.Series(list(names.values())).value_counts()
    return {key: (f"{name} ({key})" if counts.get(name, 0) > 1 else name) for key, name in names.items()}


def _or(value, default):
    """value, or default when it is blank: None, "", NaN or pandas' NA (which can't be used with `or`; field system
    first sent an NA in a POS row on 25 Nov 2026)."""
    return default if value is None or (not isinstance(value, str) and pd.isna(value)) or value == "" else value


def build_histories(codes: set[str], as_of: date, q_start: date, visits: pd.DataFrame, orders: pd.DataFrame,
                    pos: pd.DataFrame, space: pd.DataFrame, features: pd.DataFrame) -> dict[str, "logic.VisitHistory"]:
    ref_by_id = dict(zip(visits["Visit_ID"], visits["Visit_Ref"]))
    out = {code: logic.VisitHistory(as_of=as_of, since=HISTORY_SINCE, quarter_start=q_start) for code in codes}
    for row in visits.itertuples(index=False):
        if row.LR_Code in out:
            minutes = None if pd.isna(row.Minutes) else int(row.Minutes)
            out[row.LR_Code].visits.append(logic.VisitRecord(row.Visit_Ref, row.Visit_Date, str(row.Status), str(_or(row.Owner, "")),
                                                             minutes, "" if pd.isna(row.Note) else str(row.Note)))
    if not orders.empty:
        frame = orders.assign(lr=orders["lr_code"].map(jp.normalize_code))
        frame = frame[frame["lr"].isin(codes)]
        for visit_id, rows in frame.groupby("visit_id", sort=True):
            flags = set(rows["cases_ordered_flag"].dropna().astype(str).str.strip().str.title())
            ordered = True if "Yes" in flags else False if "No" in flags else None
            cases = float(pd.to_numeric(rows["cases_ordered"], errors="coerce").fillna(0).sum())
            suppliers = sorted({supplier_label(s) for s in rows["supplier"].dropna() if str(s).strip()})
            first = rows.iloc[0]
            out[first["lr"]].orders.append(logic.OrderRecord(ref_by_id.get(visit_id, str(visit_id)), first["visit_date"], ordered,
                                                             cases or None, " / ".join(suppliers)))
    if not pos.empty:
        frame = pos.assign(lr=pos["lr_code"].map(jp.normalize_code))
        for row in frame[frame["lr"].isin(codes)].sort_values(["start_datetime", "item"]).itertuples(index=False):
            out[row.lr].pos.append(logic.PosRecord(row.visit_date, str(row.item), float(_or(row.installed, 0)),
                                                   str(_or(row.new_maintained, "New")), str(_or(row.photo_link, ""))))
    if not space.empty:
        frame = space.assign(lr=space["lr_code"].map(jp.normalize_code))
        for row in frame[frame["lr"].isin(codes)].sort_values("start_datetime").itertuples(index=False):
            out[row.lr].space.append(logic.SpaceReading(row.visit_date, float(_or(row.client_facings, 0)),
                                                        float(_or(row.total_facings, 0))))
    for row in features[features["LR_Code"].isin(codes)].itertuples(index=False):
        out[row.LR_Code].features.append(logic.FeatureAnswer(row.Visit_Date, row.Question))
    return out


def week_span(year_week: int) -> str:
    monday = av._week_monday(year_week)
    return f"W{year_week % 100} ({monday.day} {monday:%b}–{(monday + timedelta(days=6)).day} {(monday + timedelta(days=6)):%b})"


# --- tracking: a frozen Tier 1 baseline for the pilot and a comparison group ------------------------------------------
BASELINE_DIR = CONFIG / "baseline"
BASELINE_STORE_SKU = BASELINE_DIR / "BaselineStoreSKU.csv"
BASELINE_INFO = BASELINE_DIR / "BaselineInfo.csv"


def comparison_sms(raw: pd.DataFrame, rsm: str, team: str, exclude: Iterable[str] = ()) -> dict[str, str]:
    """The team's SMs under the other RSMs (the comparison group): SM -> RSM. Pilot SMs are never in it, even when
    they also have plan rows under another RSM."""
    skip = {norm(sm) for sm in exclude}
    rows = raw[(raw["TEAM"].map(norm) == norm(team)) & (raw["RSM"].map(norm) != norm(rsm)) & ~raw["SM"].map(norm).isin(skip)]
    return {str(sm).strip(): str(r).strip() for sm, r in sorted(zip(rows["SM"], rows["RSM"]))}


def store_owner(universe, names_by_sm: dict[str, tuple[str, ...]]) -> dict[str, str]:
    """LR code -> SM, from the scorecard's own journey-plan universe (the plan names of a covering SM)."""
    owner: dict[str, str] = {}
    for sm in sorted(names_by_sm):
        for code in d._sm_store_codes(universe, names_by_sm[sm]):
            owner.setdefault(jp.normalize_code(code), sm)
    return owner


def tier1_store_sku(combined: pd.DataFrame, owner: dict[str, str], group: str) -> pd.DataFrame:
    """Tier 1 store x SKU results (Available, Possible summed as the scorecard sums them) for the group's stores."""
    rows = combined[(combined["Tier"].map(tier_number) == 1) & combined["LR"].isin(owner)]
    rows = rows.assign(Group=group, SM=rows["LR"].map(owner), StoreKey=rows["LR"])
    return (rows.groupby(["Group", "SM", "StoreKey", "Product"], as_index=False)[["Available", "Possible"]].sum()
            .sort_values(["Group", "SM", "StoreKey", "Product"]).reset_index(drop=True))


def calls_by_store(codes: set[str], since: date, until: date) -> pd.DataFrame:
    """Scheduled Client calls at the stores by status (field system, anyone's) from ``since`` to the day before
    ``until``: LR, Status, Calls."""
    if since >= until or not codes:
        return pd.DataFrame(columns=["LR", "Status", "Calls"])
    lr = "UPPER(LTRIM(RTRIM(s.[LR_Code__c])))"
    return sql_frame(f"""
SELECT {lr} AS LR, v.[OMNIISG1__Visit_Status__c] AS Status, COUNT(*) AS Calls
FROM [dbo].[OMNIISG1__Visit__c] v
INNER JOIN [dbo].[OMNIISG1__Store__c] s ON s.[Id] = v.[OMNIISG1__Store__c]
WHERE v.[IsDeleted] = 0
  AND v.[OMNIISG1__Start_Date_Time__c] >= '{since:%Y%m%d}' AND v.[OMNIISG1__Start_Date_Time__c] < '{until:%Y%m%d}'
  AND v.[OMNIISG1__Visit_Status__c] IN ({sq._sql_list(sq.SCHEDULED_STATUSES)})
  AND v.[OMNIISG1__Project__c] IN ({sq._sql_list(sq.CLIENT_PROJECT_IDS)})
  AND {lr} IN ({sql_codes(codes)})
GROUP BY {lr}, v.[OMNIISG1__Visit_Status__c]""")


def calls_per_sm(calls: pd.DataFrame, owner: dict[str, str]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = defaultdict(dict)
    for row in calls.itertuples(index=False):
        sm = owner.get(str(row.LR))
        if sm:
            out[sm][str(row.Status)] = out[sm].get(str(row.Status), 0) + int(row.Calls)
    return dict(out)


def tracking_rows(baseline: pd.DataFrame, info: dict, now: pd.DataFrame, week: str, calls: dict[str, dict[str, int]],
                  rsm_by_sm: dict[str, str]) -> list[dict]:
    """One row per SM in the frozen baseline: Tier 1 on the baseline stores then and now, the baseline gaps since
    closed, and calls since the freeze. Stores are matched on the store, whoever owns them now."""
    now_by = (now.drop_duplicates(["StoreKey", "Product"]).set_index(["StoreKey", "Product"])[["Available", "Possible"]])
    rows = []
    for (group, sm), base in baseline.groupby(["Group", "SM"], sort=True):
        keys = pd.MultiIndex.from_frame(base[["StoreKey", "Product"]])
        current = now_by.reindex(keys)
        checked_now = current["Possible"].fillna(0) > 0
        gaps = (base["Possible"].to_numpy() > 0) & (base["Available"].to_numpy() <= 0)
        rechecked = gaps & checked_now.to_numpy()
        closed = rechecked & (current["Available"].fillna(0).to_numpy() > 0)
        found_now, possible_now = float(current["Available"].fillna(0).sum()), float(current["Possible"].fillna(0).sum())
        found_then, possible_then = float(base["Available"].sum()), float(base["Possible"].sum())
        status = calls.get(sm, {})
        made = sum(status.values())
        rows.append({
            "Group": group, "SM": sm, "RSM": rsm_by_sm.get(sm, ""), "Stores": int(base["StoreKey"].nunique()),
            "Baseline Week": info["Data Week"], "Baseline Found": found_then, "Baseline Checked": possible_then,
            "Baseline Tier 1": round(found_then / possible_then, 6) if possible_then else None,
            "Week": week, "Found": found_now, "Checked": possible_now,
            "Tier 1": round(found_now / possible_now, 6) if possible_now else None,
            "Change": (round(found_now / possible_now - found_then / possible_then, 6)
                       if possible_now and possible_then else None),
            "Baseline Gaps": int(gaps.sum()), "Gaps Rechecked": int(rechecked.sum()), "Gaps Closed": int(closed.sum()),
            "Gap Closure": round(closed.sum() / rechecked.sum(), 6) if rechecked.sum() else None,
            "Calls Since": info["Frozen On"], "Calls": made, "Complete": int(status.get("Complete", 0)),
            "Incomplete": int(status.get("Incomplete", 0)), "Not Made": int(status.get("Not Made", 0)),
            "Completion": round(status.get("Complete", 0) / made, 6) if made else None,
        })
    return rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rsm", default=PILOT_RSM, help="pilot group: the team's SMs under this RSM")
    parser.add_argument("--team", default=PILOT_TEAM)
    parser.add_argument("--sm", action="append", help="build for these SMs instead (repeatable)")
    parser.add_argument("--start", default=date.today().isoformat())
    parser.add_argument("--days", type=int, default=14)
    parser.add_argument("--week", default="", help="scorecard week, e.g. \"W43 2026\" (default: the latest complete week)")
    parser.add_argument("--app-url", default=None,
                        help="Rep Brief link for the morning card (default: the app in config/tenant.json; \"\" for none)")
    parser.add_argument("--no-comparison", action="store_true", help="skip the comparison group (tracking)")
    parser.add_argument("--refreeze-baseline", action="store_true",
                        help="replace the frozen tracking baseline in config/baseline with this build's figures")
    args = parser.parse_args()
    plan = read_plan()
    plan_end = ra.plan_end_date(plan, PLAN_START)
    first_day = date.fromisoformat(args.start)
    if first_day > plan_end:
        raise SystemExit(f"The {PLAN_PERIOD} journey plan ends {plan_end:%a %d %b %Y}; add the next period's plan "
                         f"(PLAN_PATH, PLAN_PERIOD, PLAN_START) before building from {first_day}.")
    start, end = logic.window_dates(first_day, args.days)
    end = min(end, plan_end)   # no calls exist past the loaded plan
    week = args.week or d.latest_complete_week_label(start)
    week_end = av.week_end(av.year_week(week))
    app_url = default_app_url() if args.app_url is None else args.app_url
    DATA.mkdir(parents=True, exist_ok=True)

    plan, plan_names, reassigned = ra.apply(plan, ra.read_table(REASSIGNMENTS_PATH), args.team, start)
    covered_by = {norm(row["plan_sm"]): row["covered_by"] for row in reassigned}
    sms = sorted({covered_by.get(norm(sm), sm) for sm in args.sm}) if args.sm else pilot_sms(plan, args.rsm, args.team)
    # The scorecard's own journey-plan universe still lists the plan names, so its filters use them.
    scorecard_sms = sorted({name for sm in sms for name in plan_names.get(sm, (sm,))})
    sm_number = {sm: number for number, sm in enumerate(sms, start=1)}
    pilot = f"{len(sms)} {args.team.title()} SMs" + ("" if args.sm else f" under {args.rsm}")
    log(f"Pilot: {pilot}; {start} to {end}; plan {PLAN_PERIOD} (ends {plan_end}); week {week}")
    for row in reassigned:
        log(f"Reassigned: {row['plan_sm']}'s {row['plan_rows']} plan rows to {row['covered_by']} (from {row['from']})")
    route, route_info = load_route(plan, sms, args.team, start, end)
    config = build_config()
    universe = d._store_universe(config, CHANNEL)
    if universe is None:
        raise SystemExit("The scorecard's journey-plan loader could not read the P11 plan.")
    log("Power BI token (silent only)")
    token_result = auth.get_token(allow_interactive=False)
    token = token_result["access_token"]
    filters = d.DashboardFilters(channels=(CHANNEL,), sm=tuple(scorecard_sms), week=(week,))

    log("Store tiers (cooler size, as of week end)")
    blocks, block_notes = d._store_tier_blocks(access_token=token, config=config, filters=filters, channel_name=CHANNEL)
    if blocks is None:
        raise SystemExit("Store tiers unavailable: " + "; ".join(n.get("message", "") for n in block_notes))
    tier_by_lr = {jp.normalize_code(blocks.lr_codes.get(store)): (tier, blocks.sizes.get(store))
                  for store, tier in blocks.tiers.items() if blocks.lr_codes.get(store)}

    log("Expected range (Drink Now tiers)")
    expected = expected_range(token, config)
    log("Store x SKU distribution (scorecard rules)")
    combined, context, dist_notes = store_sku_results(token, config, filters, universe, blocks, week)
    log("Reconciling distribution with the scorecard")
    recon_dist = reconcile_distribution(token, config, filters, blocks, week, combined)
    pilot_owner = store_owner(universe, {sm: plan_names.get(sm, (sm,)) for sm in sms})
    tracked = tier1_store_sku(combined, pilot_owner, "Pilot")
    cmp_rsm = {} if args.sm or args.no_comparison else comparison_sms(
        plan, args.rsm, args.team, exclude=[*sms, *(name for names in plan_names.values() for name in names)])
    recon_cmp, cmp_owner = None, {}
    if cmp_rsm:
        log(f"Comparison group: {len(cmp_rsm)} {args.team.title()} SMs under the other RSMs (Tier 1, scorecard rules)")
        cmp_names = {sm: plan_names.get(sm, (sm,)) for sm in cmp_rsm}
        cmp_filters = d.DashboardFilters(channels=(CHANNEL,), week=(week,),
                                         sm=tuple(sorted({name for names in cmp_names.values() for name in names})))
        cmp_blocks, cmp_notes = d._store_tier_blocks(access_token=token, config=config, filters=cmp_filters,
                                                     channel_name=CHANNEL)
        if cmp_blocks is None:
            raise SystemExit("Comparison store tiers unavailable: " + "; ".join(n.get("message", "") for n in cmp_notes))
        cmp_combined, _, _ = store_sku_results(token, config, cmp_filters, universe, cmp_blocks, week)
        recon_cmp = reconcile_distribution(token, config, cmp_filters, cmp_blocks, week, cmp_combined)
        cmp_owner = store_owner(universe, cmp_names)
        tracked = pd.concat([tracked, tier1_store_sku(cmp_combined, cmp_owner, "Comparison")], ignore_index=True)
    log("BRANDD (off-licence universe)")
    universe_brandd, latest_brandd, recon_brandd, notes_brandd = brandd_section(token, config, week_end, week)

    pairs = jp.store_code_pairs(universe.stores)
    pfs_by_lr = {code: pfs for pfs, code in pairs}
    route_lr = set(route["StoreKey"])
    plan_uniques = pd.read_excel(PLAN_PATH, sheet_name=jp.UNIVERSE_SHEET, dtype=object)
    plan_uniques["LR"] = plan_uniques["Code"].map(jp.normalize_code)
    bootcamp_lr = set(plan_uniques.loc[plan_uniques["RBM"].map(norm).isin(jp.EXCLUDED_RBMS), "LR"])
    outside = sorted(lr for lr in route_lr if lr not in set(universe.stores["LR_Code"].map(jp.normalize_code)))
    route_bootcamp = [lr for lr in outside if lr in bootcamp_lr]
    route_other = [lr for lr in outside if lr not in bootcamp_lr]
    route_pfs = dict(zip(route["StoreKey"], route["Pfs"]))
    log(f"Route stores outside the scorecard universe: {len(route_bootcamp)} Bootcamp, {len(route_other)} other")
    extra = bootcamp_store_sku_results(token, config, blocks, week, outside, route_pfs)
    if not extra.empty:
        extra.loc[extra["LR"].isin(route_other), "Source"] = "field system (outside the scorecard universe)"
        combined = pd.concat([combined, extra], ignore_index=True)
    pfs_by_lr.update({lr: route_pfs[lr] for lr in outside})

    first_calls = route.sort_values(["Visit Date", "SM", "Order In Day"]).drop_duplicates("StoreKey")
    calls_by_sm = {sm: set(route.loc[route["SM"] == sm, "StoreKey"]) for sm in sms}
    log("Activations (energy campaign installs, each SM's target)")
    installs, act_summary, act_notes, pos = activations_section(token, config, calls_by_sm, week, pfs_by_lr, plan_names)
    rm_weeks = latest_rm_audits(token, config, week, sorted(route_lr), context["incomplete_visits"])

    log("Bonus rules (kpi_rules.csv)")
    quarter_key, kpi_rules, kpi_rule_rows = load_kpi_rules(args.team)
    q_start = quarter_start(quarter_key)
    log("SM directory (field system users)")
    directory = sm_directory(sms)
    directory["Covering"] = directory["SM"].map(
        lambda s: ", ".join(name for name in plan_names.get(s, ()) if norm(name) != norm(s)))
    logins = dict(zip(directory["SM"], directory["Login"]))
    log("Visit history, notes, orders, space and relays (field system SQL, live)")
    visits = load_visits(route_lr)
    orders = sq._standardize_visit_frame(sql_frame(sq.orders_sql(HISTORY_SINCE)), ("cases_ordered",))
    orders["supplier"] = orders["supplier"].astype("string").str.strip()
    space = sq._standardize_visit_frame(sql_frame(sq.share_of_space_sql(HISTORY_SINCE)), ("total_facings", "client_facings"))
    features = load_feature_answers(q_start)
    histories = build_histories(route_lr, start, q_start, visits, orders, pos, space, features)

    log("Previous audits (changes since the last audit)")
    expected_by_lr = {lr: {t: [logic.product_label(p) for p in expected[t]]
                           for t in logic.expected_tiers(tier_by_lr.get(lr, (None, None))[0])} for lr in route_lr}
    audits = audit_visits(token, config, week, sorted(route_lr))
    visit_dates = dict(zip(visits["Visit_Ref"], visits["Visit_Date"]))
    changes, change_stats = audit_changes(token, config, audits, rm_weeks, expected_by_lr, visit_dates)

    plan_stores = universe.stores.assign(LR=universe.stores["LR_Code"].map(jp.normalize_code)).drop_duplicates("LR").set_index("LR")
    territories = pd.read_excel(TERRITORIES_PATH, dtype=object)
    territories["LR"] = territories["Vendor CODE"].map(jp.normalize_code)
    territories = territories.drop_duplicates("LR").set_index("LR")
    data_note = (f"Distribution {week} (to {logic.day_label(week_end)}) · visits to {logic.day_label(start)} · "
                 f"tiers as of {logic.day_label(blocks.as_of)} · plan {PLAN_PERIOD} · built {date.today():%d %b %Y}")
    names = unique_names(first_calls)

    facts_by_lr: dict[str, logic.StoreFacts] = {}
    meta: dict[str, dict] = {}
    by_store = {code: frame for code, frame in combined.groupby("LR")}
    sku_out = []
    for call in first_calls.to_dict("records"):
        lr = call["StoreKey"]
        tier, size = tier_by_lr.get(lr, (None, None))
        exp = {t: expected[t] for t in logic.expected_tiers(tier)}
        rows = by_store.get(lr, pd.DataFrame(columns=combined.columns))
        results = []
        for row in rows.itertuples():
            number = tier_number(row.Tier)
            if number:
                results.append(logic.SkuResult(logic.product_label(row.Product), number, float(row.Available), float(row.Possible), row.Source))
                sku_out.append({"StoreKey": lr, "Pfs": row.Pfs, "Product": row.Product, "Tier": number,
                                "Available": float(row.Available), "Possible": float(row.Possible), "Source": row.Source})
        exp = {t: [logic.product_label(p) for p in products] for t, products in exp.items()}
        sources = set(rows["Source"]) if not rows.empty else set()
        pfs_ref = pfs_by_lr.get(lr, "")
        if any(source.startswith("field system") for source in sources) and lr in rm_weeks:
            note = f"Last audit: field system {week_span(rm_weeks[lr])}"
            if "PFS" in sources:
                note += "; some SKUs from the last PFS audit"
        elif "PFS" in sources and context["carry"].last_audit and context["carry"].last_audit.get(pfs_ref):
            note = f"Last audit: PFS {logic.day_label(context['carry'].last_audit[pfs_ref])}"
        elif sources:
            note = "Last audit: " + ", ".join(sorted(sources))
        else:
            note = "No audit in the last 4 weeks"
        if lr in route_bootcamp:
            note += " · Bootcamp store (not in the weekly scorecard)"
        elif lr in route_other:
            note += " · not in the weekly scorecard"
        licensed = lr in universe_brandd
        capture = latest_brandd.get(lr)
        flavours = {f: bool(capture[f]) if capture is not None else False for f in m_brandd.FLAVOURS} if licensed else {}
        status_brandd = logic.BranddStatus(licensed, flavours, capture["visit_date"] if capture is not None else None)
        visits_in_window = int((route["StoreKey"] == lr).sum())
        facts = logic.StoreFacts(key=lr, name=names[lr], badge=str(call["Badge"]), frequency=str(call["Freq"]),
                                 next_visit=call["Visit Date"], visits_in_window=visits_in_window, store_tier=tier,
                                 cooler_size=size, expected=exp, results=results, audit_note=note, brandd=status_brandd,
                                 installs=sorted(installs.get(lr, []), key=lambda i: i.installed_on), sm=call["SM"],
                                 history=histories.get(lr), change=changes.get(lr), kpi_rules=kpi_rules,
                                 in_scorecard=lr not in outside)
        facts_by_lr[lr] = facts
        meta[lr] = {"call": call, "pfs": pfs_ref, "tier": tier, "size": size, "licensed": licensed}

    # Route roll-ups count scorecard stores only, as the scorecard and the bonus do (Bootcamp stores are left out).
    route_kpi_by_sm = {sm: logic.route_kpis([f for f in facts_by_lr.values() if f.sm == sm and f.in_scorecard]) for sm in sms}
    tier1 = {lr: logic.tier_counts(f).get(1) for lr, f in facts_by_lr.items()}
    for lr, facts in facts_by_lr.items():
        others = [o for o, f in facts_by_lr.items() if o != lr and f.fascia_key == facts.fascia_key and tier1[o]]
        facts.peers = logic.PeerStats(facts.fascia_key, len(others), sum(1 for o in others if tier1[o][0] == tier1[o][1]))
        facts.route_kpis = route_kpi_by_sm[facts.sm]

    stores_out, lines_out, tiles_out, json_stores, kpi_out = [], [], [], [], []
    for lr, facts in facts_by_lr.items():
        call, sm = meta[lr]["call"], facts.sm
        by_sm = act_summary["by_sm"][sm]
        lines = logic.brief_lines(facts, route=logic.RouteActivations(by_sm["route_installs"], by_sm["rep_target"]))
        tiles = logic.store_tiles(facts)
        lines_out.extend(lines)
        tiles_out.extend(tiles)
        issue, issue_severity = logic.top_issue(facts)
        visit = logic.last_visit(facts.history) if facts.history is not None else None
        last = visit.last if visit is not None else None
        counts = logic.tier_counts(facts)
        plan = plan_stores.loc[lr] if lr in plan_stores.index else None
        terr = territories.loc[lr] if lr in territories.index else None
        stores_out.append({
            "StoreKey": lr, "Store Name": facts.name, "Badge": str(call["Badge"]).title(), "Fascia": logic.fascia_label(facts),
            "WHS": "Yes" if facts.is_whs else "No", "Team": str(call["TEAM"]),
            "Region": av.region_for_rsm(call["RSM"]) or "", "RSM": str(call["RSM"]), "RTM": str(call["RTM"]),
            "SM": sm, "SM Login": logins.get(sm, ""), "Pfs": meta[lr]["pfs"],
            "Store Tier": logic.tier_label(meta[lr]["tier"]), "Cooler Size": meta[lr]["size"] or "",
            "Expected SKUs": logic.expected_total(facts), "Licensed": "Yes" if meta[lr]["licensed"] else "No",
            "Frequency": str(call["Freq"]).title(), "Next Visit": facts.next_visit.isoformat(),
            "Visits In Window": facts.visits_in_window, "Route Label": logic.route_label(facts.next_visit, facts.name),
            "Route Sort": logic.route_sort(facts.next_visit, int(call["Order In Day"]), sm_number[sm]),
            "Summary": logic.store_summary(facts), "Problems": logic.problem_count(facts),
            "Tier 1 Gaps": sum(1 for r in logic.missing_skus(facts) if r.tier == 1),
            "Tier 1 Missing": "; ".join(r.product for r in logic.missing_skus(facts) if r.tier == 1),
            "Top Issue": issue, "Top Issue Severity": issue_severity,
            "Last Visit": last.on.isoformat() if last else "", "Last Visit By": last.by if last else "",
            "Days Since Visit": (start - last.on).days if last else None,
            "Visit Note": logic.visit_note(facts), "Range Note": logic.range_note(facts),
            "In Territories File": "Yes" if terr is not None else "No",
            "Scorecard Store": "No (Bootcamp)" if lr in route_bootcamp else "No (outside the universe)" if lr in route_other else "Yes",
        })
        reading = visit.space_valid if visit is not None else None
        kpi_out.append({
            "StoreKey": lr, "SM": sm,
            **{f"T{t} {k}": (counts[t][i] if t in counts else None) for t in logic.TIERS for i, k in enumerate(("Found", "Checked"))},
            "Space Client": reading.client if reading else None, "Space Total": reading.total if reading else None,
            "Space Date": reading.on.isoformat() if reading else "",
            "Relay This Quarter": visit.relay.on.isoformat() if visit is not None and visit.relay else "",
            "Presentation This Quarter": visit.presentation.on.isoformat() if visit is not None and visit.presentation else "",
            "Brandd Stocked": sum(1 for ok in facts.brandd.flavours.values() if ok) if facts.brandd.licensed else None,
            "Brandd Flavours": len(facts.brandd.flavours) if facts.brandd.licensed else None,
            "Previous Audit": facts.change.previous_on.isoformat() if facts.change and facts.change.previous_on else "",
            "Gaps Closed": len(facts.change.recovered) if facts.change and facts.change.previous_on else None,
            "Gaps Still Open": len(facts.change.still_missing) if facts.change and facts.change.previous_on else None,
            "New Gaps": len(facts.change.new_missing) if facts.change and facts.change.previous_on else None,
        })
        json_stores.append({"key": lr, "name": facts.name, "sm": sm, "sm_login": logins.get(sm, ""),
                            "label": logic.route_label(facts.next_visit, facts.name), "next_visit": facts.next_visit.isoformat(),
                            "visits": facts.visits_in_window, "summary": logic.store_summary(facts),
                            "problems": logic.problem_count(facts), "top_issue": issue, "top_issue_severity": issue_severity,
                            "tier1_missing": [r.product for r in logic.missing_skus(facts) if r.tier == 1],
                            "gap_note": logic.gap_note([r.product for r in logic.missing_skus(facts) if r.tier == 1]),
                            "visit_note": logic.visit_note(facts), "range_note": logic.range_note(facts),
                            "route_sort": stores_out[-1]["Route Sort"],
                            "tiles": [{"section": t["Section"], "title": t["Title"], "headline": t["Headline"],
                                       "caption": t["Caption"], "severity": t["Severity"], "order": t["Tile Order"],
                                       "lines": [{"text": l["Text"], "severity": l["Severity"], "rule": l["Rule"], "link": l["Link"]}
                                                 for l in lines if l["Section"] == t["Section"]]}
                                      for t in tiles]})

    stores_df = pd.DataFrame(stores_out).sort_values("Route Sort")
    logic.check_unique(stores_df["Route Label"], "route labels")
    logic.check_unique(stores_df["Route Sort"].astype(str), "route sort keys")
    route_out = route.assign(**{"Visit Date": route["Visit Date"].map(date.isoformat)})[
        ["StoreKey", "Visit Date", "Week", "Day", "Freq", "SM", "Order In Day"]].rename(columns={"Freq": "Frequency"})
    route_out = route_out.sort_values(["Visit Date", "SM", "Order In Day"])
    section_df = pd.DataFrame({"Section Order": list(logic.SECTION_ORDER.values()), "Section": list(logic.SECTION_ORDER),
                               "Title": [logic.TILE_TITLES[section] for section in logic.SECTION_ORDER]})

    route_kpi_rows, baseline_rows = [], []
    rm_name = dict(zip(directory["SM"], directory["field system Name"]))
    own_visits = visits[(visits["Visit_Date"] >= VISIT_TABLE_SINCE) & (visits["Visit_Date"] <= start)]
    for sm in sms:
        rk = route_kpi_by_sm[sm]
        for tier, (found, checked) in sorted(rk.tier.items()):
            rule = kpi_rules.get(f"DIST_T{tier}")
            route_kpi_rows.append({"SM": sm, "KPI": f"Tier {tier}", "Found": found, "Checked": checked,
                                   "Value": round(found / checked, 6) if checked else None,
                                   "Pass Line": rule.threshold if rule else None,
                                   "To Fix": logic.to_fix(found, checked, rule.threshold) if rule and rule.threshold else None})
        if rk.space:
            rule = kpi_rules.get("SPACE_EXIT")
            route_kpi_rows.append({"SM": sm, "KPI": "Space", "Found": rk.space[0], "Checked": rk.space[1],
                                   "Value": round(rk.space[0] / rk.space[1], 6), "Pass Line": rule.threshold if rule else None,
                                   "To Fix": None})
        if rk.relays is not None:
            rule = kpi_rules.get("WHS_RELAY")
            route_kpi_rows.append({"SM": sm, "KPI": "Relays", "Found": rk.relays, "Checked": rk.whs_stores,
                                   "Value": None, "Pass Line": rule.threshold if rule else None,
                                   "To Fix": max(0, int(rule.threshold) - rk.relays) if rule and rule.threshold else None})
        mine = [f for f in facts_by_lr.values() if f.sm == sm]
        calls = own_visits[own_visits["Owner"].astype(str).map(norm) == norm(rm_name.get(sm, sm))]
        status = calls["Status"].value_counts()
        closed = sum(len(f.change.recovered) for f in mine if f.change and f.change.previous_on)
        still = sum(len(f.change.still_missing) for f in mine if f.change and f.change.previous_on)
        t1 = rk.tier.get(1, (0, 0))
        rule = kpi_rules.get("DIST_T1")
        baseline_rows.append({
            "SM": sm, "Stores": len(mine), "Calls Planned": int((route["SM"] == sm).sum()),
            "Calls Since": VISIT_TABLE_SINCE.isoformat(), "Complete": int(status.get("Complete", 0)),
            "Incomplete": int(status.get("Incomplete", 0)), "Not Made": int(status.get("Not Made", 0)),
            "Completion": round(status.get("Complete", 0) / len(calls), 6) if len(calls) else None,
            "Tier 1 Found": t1[0], "Tier 1 Checked": t1[1], "Tier 1": round(t1[0] / t1[1], 6) if t1[1] else None,
            "Tier 1 To Fix": logic.to_fix(t1[0], t1[1], rule.threshold) if rule and rule.threshold and t1[1] else None,
            "Gaps Closed": closed, "Gaps Still Open": still,
            "Gap Closure": round(closed / (closed + still), 6) if closed + still else None,
            "Space": round(rk.space[0] / rk.space[1], 6) if rk.space else None,
            "Relays": rk.relays, "WHS Stores": rk.whs_stores,
        })
    directory = directory.assign(
        **{"SM Number": directory["SM"].map(sm_number),
           "Stores": directory["SM"].map(lambda s: sum(1 for f in facts_by_lr.values() if f.sm == s)),
           "Calls": directory["SM"].map(lambda s: int((route["SM"] == s).sum())),
           "Energy Installs": directory["SM"].map(lambda s: act_summary["by_sm"][s]["route_installs"]),
           "Energy Target": directory["SM"].map(lambda s: act_summary["by_sm"][s]["rep_target"])})

    word_map_rows = pd.read_csv(CONFIG / "word_map.csv", keep_default_na=False, dtype=str)
    word_map = dict(zip(word_map_rows["Heard"].map(lookup.normalise), word_map_rows["Meant"].map(lookup.normalise)))
    aliases = lookup.alias_table(stores_df[["StoreKey", "Store Name", "Badge"]].to_dict("records"), word_map)
    intents = lookup.intent_table(pd.read_csv(CONFIG / "intents.csv", keep_default_na=False, dtype=str).to_dict("records"),
                                  word_map)

    reconciliation = {"distribution": recon_dist, "brandd": recon_brandd, "pilot_sms": sms, "scorecard_sms": scorecard_sms,
                      "reassignments": reassigned, "comparison_distribution": recon_cmp,
                      "comparison_sms": sorted(cmp_rsm), "route_stores": len(route_lr),
                      "route_stores_in_scorecard_universe": len(route_lr) - len(outside),
                      "route_stores_bootcamp": route_bootcamp, "route_stores_outside_universe_other": route_other,
                      "sm_directory": directory[["SM", "Login Status"]].to_dict("records"),
                      "audit_changes": change_stats}
    reconciliation["passed"] = bool(recon_dist["passed"] and recon_brandd["passed"]
                                    and (recon_cmp is None or recon_cmp["passed"]))
    (DATA / "reconciliation.json").write_text(json.dumps(reconciliation, indent=2, default=str), encoding="utf-8")
    if not reconciliation["passed"]:
        log("RECONCILIATION FAILED: model files not written. See data\\reconciliation.json")
        return 1

    build = {"Data Week": week, "Week End": week_end.isoformat(), "Plan Period": PLAN_PERIOD, "Window Start": start.isoformat(),
             "Window End": end.isoformat(), "Plan End": plan_end.isoformat(),
             "Built At": datetime.now().isoformat(timespec="seconds"), "Pilot": pilot,
             "SMs": len(sms), "Stores": len(stores_df), "Calls": int(len(route)), "KPI Quarter": quarter_key,
             "Quarter Start": q_start.isoformat(), "Data As At": f"{week.split()[0]} · to {week_end.day} {week_end:%b}",
             "Data Note": data_note,
             "Source Summary": f"{week.split()[0]} scorecard rules: field system audits (4-week window) else last PFS audit; "
                               "cooler-size tiers; BRANDD off-licence captures; energy campaign installs (legacy + field system "
                               "POS); field system visits, notes, orders, space and relays (live SQL at build time); bonus "
                               "pass lines from kpi_rules.csv. Static files; no live BI."}
    if args.refreeze_baseline or not BASELINE_STORE_SKU.exists():
        BASELINE_DIR.mkdir(exist_ok=True)
        tracked.to_csv(BASELINE_STORE_SKU, index=False, encoding="utf-8")
        pd.DataFrame([{"Frozen At": build["Built At"], "Frozen On": start.isoformat(), "Data Week": week, "Pilot": pilot,
                       "Pilot SMs": int((tracked["Group"] == "Pilot").groupby(tracked["SM"]).any().sum()),
                       "Comparison SMs": int((tracked["Group"] == "Comparison").groupby(tracked["SM"]).any().sum()),
                       "Rows": len(tracked)}]).to_csv(BASELINE_INFO, index=False, encoding="utf-8")
        log(f"Tracking baseline frozen: {len(tracked)} Tier 1 store x SKU rows ({week}) in {BASELINE_DIR}")
    baseline = pd.read_csv(BASELINE_STORE_SKU, keep_default_na=False, dtype={"StoreKey": str, "Product": str})
    baseline_info = pd.read_csv(BASELINE_INFO, keep_default_na=False, dtype=str).iloc[0].to_dict()
    baseline_owner = dict(zip(baseline["StoreKey"], baseline["SM"]))
    since_freeze = calls_per_sm(calls_by_store(set(baseline_owner), date.fromisoformat(baseline_info["Frozen On"]), start),
                                baseline_owner)
    rsm_of = {**{sm: args.rsm for sm in sms}, **cmp_rsm}
    tracking = tracking_rows(baseline, baseline_info, tracked, week, since_freeze, rsm_of)
    visit_out = visits[visits["Visit_Date"] >= VISIT_TABLE_SINCE].assign(
        StoreKey=lambda f: f["LR_Code"], **{"Store SM": lambda f: f["LR_Code"].map(lambda k: facts_by_lr[k].sm)},
        **{"Has Note": lambda f: f["Note"].map(lambda n: "Yes" if logic.clean_note(n if isinstance(n, str) else "") else "No")})
    visit_out = visit_out.rename(columns={"Visit_Ref": "Visit Ref", "Visit_Date": "Visit Date", "Owner": "By"})[
        ["StoreKey", "Visit Ref", "Visit Date", "Status", "By", "Minutes", "Has Note", "Store SM"]]

    outputs = {
        "Store.csv": stores_df, "Route.csv": route_out, "BriefLine.csv": pd.DataFrame(lines_out),
        "Tile.csv": pd.DataFrame(tiles_out), "Section.csv": section_df, "BuildInfo.csv": pd.DataFrame([build]),
        "StoreSKU.csv": pd.DataFrame(sku_out).sort_values(["StoreKey", "Tier", "Product"]),
        "StoreKPI.csv": pd.DataFrame(kpi_out).sort_values("StoreKey"), "RouteKPI.csv": pd.DataFrame(route_kpi_rows),
        "KPIRule.csv": kpi_rule_rows, "SMDirectory.csv": directory, "Visit.csv": visit_out.sort_values(["StoreKey", "Visit Date", "Visit Ref"]),
        "TrackingBaseline.csv": pd.DataFrame(baseline_rows), "TrackingWeekly.csv": pd.DataFrame(tracking),
        "Alias.csv": pd.DataFrame(aliases),
        "Intent.csv": pd.DataFrame(intents), "WordMap.csv": word_map_rows,
    }
    for name, frame in outputs.items():
        frame.to_csv(DATA / name, index=False, encoding="utf-8")
    shutil.copyfile(CONFIG / "kpi_dictionary.csv", DATA / "KPIDictionary.csv")
    # Pilot logs (Power App / agent write-back, exported from SharePoint). Empty templates until the pilot runs; an
    # export dropped into data\ is kept.
    for log_name in ("OutcomeLog.csv", "OpenLog.csv"):
        if not (DATA / log_name).exists():
            shutil.copyfile(CONFIG / log_name.replace(".csv", ".template.csv"), DATA / log_name)

    cards_dir = DATA / "cards"
    cards_dir.mkdir(exist_ok=True)
    for old in cards_dir.glob("*.json"):
        old.unlink()
    card_stores = stores_df.set_index("StoreKey")[["Store Name", "Top Issue", "Top Issue Severity"]].to_dict("index")
    route_rows = route_out.to_dict("records")
    day = start
    while day <= end:
        cards = teams_card.day_cards(day=day, route_rows=route_rows, stores=card_stores, logins=logins, data_note=data_note,
                                     app_url=app_url)
        if cards:
            (cards_dir / f"{day.isoformat()}.json").write_text(
                json.dumps({"date": day.isoformat(), "cards": cards}, indent=2, ensure_ascii=False), encoding="utf-8")
        day += timedelta(days=1)

    status = {"sms": len(sms), "stores": len(stores_df), "calls": int(len(route)),
              "stores_with_tier1_gaps": int((stores_df["Tier 1 Gaps"] > 0).sum()),
              "stores_with_a_red_needle": int((stores_df["Top Issue Severity"] == logic.SEVERITY_PROBLEM).sum()),
              "data_as_at": build["Data As At"]}
    order = {row["StoreKey"]: row["Route Sort"] for row in stores_out}
    json_stores.sort(key=lambda store: order[store["key"]])
    sm_json = []
    for row in directory.to_dict("records"):
        by_sm = act_summary["by_sm"][row["SM"]]
        scorecard = logic.scorecard_lines(route_kpi_by_sm[row["SM"]], kpi_rules,
                                          logic.RouteActivations(by_sm["route_installs"], by_sm["rep_target"]))
        sm_json.append({"sm": row["SM"], "login": row["Login"], "login_status": row["Login Status"], "number": row["SM Number"],
                        "stores": row["Stores"], "calls": row["Calls"], "covering": row["Covering"],
                        "scorecard": [{"text": text, "severity": severity, "rule": rule} for text, severity, rule in scorecard],
                        "route_kpis": [r for r in route_kpi_rows if r["SM"] == row["SM"]]})
    brief = {"build": build, "status": status, "sms": sm_json, "stores": json_stores,
             "route": [{"key": r["StoreKey"], "date": r["Visit Date"], "sm": r["SM"], "order": int(r["Order In Day"])}
                       for r in route_rows],
             "lookup": {"aliases": aliases, "intents": intents, "word_map": word_map}}
    (DATA / "brief.json").write_text(json.dumps(brief, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    manifest = {
        "built_at": build["Built At"], "pilot": pilot, "sms": sms, "scorecard_sms": scorecard_sms, "reassignments": reassigned,
        "window": [start.isoformat(), end.isoformat()], "plan_end": plan_end.isoformat(), "week": week, "app_url": app_url,
        "scorecard_app": str(APP_DIR), "auth_source": token_result.get("auth_source"),
        "inputs": {"journey_plan": {"path": str(PLAN_PATH), "sha256": sha256(PLAN_PATH)},
                   "territories": {"path": str(TERRITORIES_PATH), "sha256": sha256(TERRITORIES_PATH)},
                   "kpi_rules": {"path": str(KPI_RULES_PATH), "sha256": sha256(KPI_RULES_PATH), "quarter": quarter_key},
                   "config": {p.name: sha256(p) for p in sorted(CONFIG.glob("*.csv"))},
                   "baseline": {p.name: sha256(p) for p in sorted(BASELINE_DIR.glob("*.csv"))},
                   "datasets": {"availability": config.availability_dataset_id, "convenience": config.convenience_dataset_id,
                                "activations": config.activations_dataset_id, "brandd": config.brandd_dataset_id},
                   "sql": {"server": sql_config().server, "database": sql_config().database,
                           "visits": len(visits), "orders": len(orders), "space": len(space), "feature_yes": len(features)}},
        "route": route_info, "expected_range_counts": {f"Tier {t}": len(v) for t, v in expected.items()},
        "store_tiers": blocks.summary(), "incomplete_visits": context["incomplete_visits"], "stand_ins": context["stand_ins"],
        "activations": act_summary, "audit_changes": change_stats, "status": status, "outputs": {},
        "tracking": {"baseline": baseline_info, "comparison_sms": cmp_rsm, "rows": len(tracking)},
        "diagnostics": [*block_notes, *dist_notes, *notes_brandd, *act_notes],
    }
    for name in [*outputs, "KPIDictionary.csv", "brief.json", "reconciliation.json"]:
        manifest["outputs"][name] = {"sha256": sha256(DATA / name), "bytes": (DATA / name).stat().st_size}
    manifest["outputs"]["cards"] = sorted(p.name for p in cards_dir.glob("*.json"))
    (DATA / "build_manifest.json").write_text(json.dumps(manifest, indent=2, default=str), encoding="utf-8")
    log(f"Done: {status}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
