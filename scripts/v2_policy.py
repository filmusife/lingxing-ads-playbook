# -*- coding: utf-8 -*-
"""v2_policy.py — Stage-aware, profit-constrained, statistically calibrated decision engine
for Lingxing Ads Playbook v2.

Implements:
- Appendix A configurable rules loader (100% backward-compatible with legacy product_rules.json)
- §1 Product Stage Mode (LAUNCH/GROWTH/PROFIT/DEFEND/STOP_LOSS/CLEARANCE) + PEAK overlay
- §2 Unit contribution margin (CM_unit / CM%), TCPA, and ad-unsustainable zone (< 8% BE / CM <= 0)
- §3 TCPA & CVR_base scaled thresholds + Bayesian smoothed CVR_adj
- §5 Single-lever discipline (E1~E5), unified step-size caps + multi-period planned_path,
     and Global Change Budget Cap (35% / 20% fragile) with deferred next-cycle queue
- §6.3 Core Keyword Battlecard (5~15 target keywords with role & target OR reconciliation)
- §7.5 Budget Reallocation across enabled campaigns + 60-order dayparting sample gate
- §7.8 Action-plan metadata (lever_type, planned_path, expected_effect, verify_date, rollback_rule)
- §7.10 SB/SBV/SD independent health check (14d attribution & NTB separation)
- §10 Historical ledger action-type achievement rate calibration
"""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any


INVISIBLE_UNICODE_RE = re.compile(r"[\ufffc\u200b\u200c\u200d\ufeff\u2060]+")


def strip_invisible_unicode(text: Any) -> str:
    """Remove invisible/object-replacement Unicode artifacts (e.g. U+FFFC, ZWSP, BOM) cleanly."""
    if text is None:
        return ""
    return INVISIBLE_UNICODE_RE.sub("", str(text))


# ---------------------------------------------------------------------------
# BUGFIX-1: Amazon Exact / Negative Exact / Negative Phrase Close-Variant Engine
# ---------------------------------------------------------------------------

IRREGULAR_SINGULAR_MAP: dict[str, str] = {
    "knives": "knife",
    "leaves": "leaf",
    "shelves": "shelf",
    "halves": "half",
    "calves": "calf",
    "loaves": "loaf",
    "wives": "wife",
    "lives": "life",
    "wolves": "wolf",
    "scarves": "scarf",
    "thieves": "thief",
    "teeth": "tooth",
    "feet": "foot",
    "geese": "goose",
    "mice": "mouse",
    "men": "man",
    "women": "woman",
    "children": "child",
    "people": "person",
    "indices": "index",
    "matrices": "matrix",
    "vertices": "vertex",
    "analyses": "analysis",
    "bases": "basis",
    "crises": "crisis",
    "diagnoses": "diagnosis",
    "axes": "axis",
    "tomatoes": "tomato",
    "potatoes": "potato",
    "heroes": "hero",
    "echoes": "echo",
}

_INVARIABLE_S_WORDS: set[str] = {
    "stainless", "wireless", "cordless", "glass", "press", "espresso", "process",
    "access", "excess", "fitness", "business", "mattress", "harness", "compass",
    "citrus", "plus", "focus", "bonus", "status", "radius", "thermos", "apparatus",
    "chassis", "series", "species", "lens", "gas", "bias", "canvas", "christmas",
    "electronics", "ceramics", "plastics", "optics", "acoustics", "hydraulics",
    "basics", "classics", "cosmetics", "athletics", "mechanics", "kitchenics",
    "yes", "this", "his", "its", "has", "was", "does", "goes", "less", "more",
    "shoes", "canoes", "toes", "foes", "aloes", "hooves",
}


def singularize_token(token: str) -> str:
    """Deterministic English morphological singularizer for Amazon Ads close-variant equivalence.

    Amazon Exact Match and Negative Exact Match treat singular and plural forms as equivalent.
    Preserves invariable -ss/-us/-is/-ous/-ics words while normalizing -ies/-es/-ves/-s and irregulars.
    """
    w = strip_invisible_unicode(token).strip().lower()
    w = re.sub(r"^[^a-z0-9\u4e00-\u9fff]+|[^a-z0-9\u4e00-\u9fff]+$", "", w)
    if not w:
        return ""
    if w in IRREGULAR_SINGULAR_MAP:
        return IRREGULAR_SINGULAR_MAP[w]
    if w in _INVARIABLE_S_WORDS or w.isdigit() or len(w) <= 3:
        return w
    # Preserve non-ASCII tokens untouched (e.g., Chinese/Japanese)
    if not w.isascii():
        return w
    # Preserve invariable suffixes (-ss, -us, -is, -ous, -ics, -ness, -less)
    if w.endswith(("ss", "us", "is", "ous", "ics", "ness", "less", "as")):
        return w
    # Consonant + ies -> y (berries -> berry, accessories -> accessory, batteries -> battery)
    if len(w) > 4 and w.endswith("ies") and w[-4] not in "aeiou":
        return w[:-3] + "y"
    # Sibilant + es -> drop es (brushes -> brush, pouches -> pouch, boxes -> box, presses -> press, dishes -> dish)
    if len(w) > 4 and w.endswith(("ches", "shes", "xes", "zes", "sses")):
        return w[:-2]
    # -oes -> -o for long words not in invariable list (e.g., mangoes -> mango)
    if len(w) > 4 and w.endswith("oes") and w not in ("shoes", "canoes"):
        return w[:-2]
    # Standard plural -s (grinders -> grinder, beans -> bean, spices -> spice, makers -> maker, pots -> pot)
    if w.endswith("s"):
        return w[:-1]
    return w


def normalize_close_variant(phrase: str) -> str:
    """Normalize an Amazon keyword / search term into its canonical close-variant key.

    Normalizes case, invisible Unicode (including U+FFFC between words), possessives ('s),
    trailing apostrophes (coffee grinder'), hyphens (coffee-grinder), punctuation, extra whitespace,
    and per-token singular/plural forms.
    """
    raw = INVISIBLE_UNICODE_RE.sub(" ", str(phrase or "")).strip().lower()
    if not raw:
        return ""
    # Normalize curly apostrophes and strip possessive 's before punctuation removal
    raw = raw.replace("\u2019", "'").replace("\u2018", "'").replace("`", "'")
    raw = re.sub(r"'s\b", "", raw)
    # Replace punctuation/hyphens/apostrophes with spaces so 'coffee-grinder' == 'coffee grinder'
    cleaned = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", raw).strip()
    if not cleaned:
        return ""
    tokens = [singularize_token(tok) for tok in cleaned.split()]
    tokens = [t for t in tokens if t]
    return " ".join(tokens)


def is_exact_close_variant_collision(neg_term: str, active_kw: str) -> bool:
    """Return True iff adding Negative_Exact(neg_term) in the same campaign/ad group as active_kw
    will self-block active_kw under Amazon Exact/Negative Exact singular/plural & punctuation equivalence.
    """
    nc = normalize_close_variant(neg_term)
    kc = normalize_close_variant(active_kw)
    if not nc or not kc:
        return False
    return nc == kc


def is_phrase_negative_blocking_kw(neg_phrase: str, active_kw: str) -> bool:
    """Return True iff adding Negative_Phrase(neg_phrase) will self-block active_kw
    (canonical token sequence of neg_phrase appears as a contiguous subsequence of active_kw).
    """
    nc_toks = normalize_close_variant(neg_phrase).split()
    kc_toks = normalize_close_variant(active_kw).split()
    if not nc_toks or not kc_toks or len(nc_toks) > len(kc_toks):
        return False
    n = len(nc_toks)
    for i in range(len(kc_toks) - n + 1):
        if kc_toks[i : i + n] == nc_toks:
            return True
    return False


# ---------------------------------------------------------------------------
# BUGFIX-3: Marketplace-Local Timezone T-1 Cutoff (Zero-Dependency DST-Aware)
# ---------------------------------------------------------------------------

MARKETPLACE_IANA_TZ: dict[str, str] = {
    "US": "America/Los_Angeles",
    "CA": "America/Los_Angeles",
    "MX": "America/Los_Angeles",
    "UK": "Europe/London",
    "GB": "Europe/London",
    "DE": "Europe/Berlin",
    "FR": "Europe/Berlin",
    "IT": "Europe/Berlin",
    "ES": "Europe/Berlin",
    "NL": "Europe/Berlin",
    "SE": "Europe/Berlin",
    "PL": "Europe/Berlin",
    "BE": "Europe/Berlin",
    "JP": "Asia/Tokyo",
    "SG": "Asia/Singapore",
    "AU": "Australia/Sydney",
    "AE": "Asia/Dubai",
    "SA": "Asia/Riyadh",
    "IN": "Asia/Kolkata",
}


def _nth_weekday_of_month(year: int, month: int, weekday: int, n: int) -> date:
    """Return the nth (1-based) occurrence of weekday (Mon=0..Sun=6) in year/month."""
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _last_weekday_of_month(year: int, month: int, weekday: int) -> date:
    """Return the last occurrence of weekday (Mon=0..Sun=6) in year/month."""
    if month == 12:
        nxt = date(year + 1, 1, 1)
    else:
        nxt = date(year, month + 1, 1)
    last_day = nxt - timedelta(days=1)
    offset = (last_day.weekday() - weekday) % 7
    return last_day - timedelta(days=offset)


def _fallback_marketplace_offset_hours(country: str, utc_dt: datetime) -> float:
    """Exact DST-aware UTC offset fallback when system tzdata is unavailable (e.g. Windows without tzdata)."""
    c = (country or "US").strip().upper()
    yr = utc_dt.year
    if c in ("US", "CA", "MX"):
        # US Pacific: PDT (UTC-7) from 2nd Sunday of March 10:00 UTC to 1st Sunday of Nov 09:00 UTC; else PST (UTC-8)
        dst_start = datetime.combine(_nth_weekday_of_month(yr, 3, 6, 2), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=10)
        dst_end = datetime.combine(_nth_weekday_of_month(yr, 11, 6, 1), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=9)
        return -7.0 if (dst_start <= utc_dt < dst_end) else -8.0
    if c in ("UK", "GB"):
        # UK: BST (UTC+1) from last Sunday of March 01:00 UTC to last Sunday of Oct 01:00 UTC; else GMT (UTC+0)
        dst_start = datetime.combine(_last_weekday_of_month(yr, 3, 6), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=1)
        dst_end = datetime.combine(_last_weekday_of_month(yr, 10, 6), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=1)
        return 1.0 if (dst_start <= utc_dt < dst_end) else 0.0
    if c in ("DE", "FR", "IT", "ES", "NL", "SE", "PL", "BE"):
        # Central Europe: CEST (UTC+2) last Sun Mar 01:00 UTC -> last Sun Oct 01:00 UTC; else CET (UTC+1)
        dst_start = datetime.combine(_last_weekday_of_month(yr, 3, 6), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=1)
        dst_end = datetime.combine(_last_weekday_of_month(yr, 10, 6), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=1)
        return 2.0 if (dst_start <= utc_dt < dst_end) else 1.0
    fixed = {"JP": 9.0, "SG": 8.0, "AU": 10.0, "AE": 4.0, "SA": 3.0, "IN": 5.5}
    return fixed.get(c, -8.0)


def parse_timestamp_to_utc(raw_ts: Any, assume_host_tz: bool = True) -> datetime | None:
    """Parse an ISO timestamp string (with or without tz offset / trailing Z) to aware UTC datetime."""
    if raw_ts is None:
        return None
    if isinstance(raw_ts, datetime):
        dt = raw_ts
    else:
        s = str(raw_ts).strip()
        if not s:
            return None
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(s)
        except Exception:
            try:
                dt = datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S")
            except Exception:
                return None
    if dt.tzinfo is None:
        if assume_host_tz:
            host_tz = datetime.now().astimezone().tzinfo or timezone.utc
            dt = dt.replace(tzinfo=host_tz)
        else:
            dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def marketplace_local_datetime(country: str = "US", now_utc: datetime | None = None) -> datetime:
    """Convert an instant (default: current UTC time) into the marketplace's local wall-clock datetime."""
    c = (country or "US").strip().upper()
    if now_utc is None:
        utc_dt = datetime.now(timezone.utc)
    elif now_utc.tzinfo is None:
        utc_dt = now_utc.replace(tzinfo=timezone.utc)
    else:
        utc_dt = now_utc.astimezone(timezone.utc)

    tz_name = MARKETPLACE_IANA_TZ.get(c, "America/Los_Angeles")
    try:
        from zoneinfo import ZoneInfo
        return utc_dt.astimezone(ZoneInfo(tz_name))
    except Exception:
        off_h = _fallback_marketplace_offset_hours(c, utc_dt)
        return utc_dt.astimezone(timezone(timedelta(hours=off_h)))


def marketplace_today_date(country: str = "US", now_utc: datetime | None = None) -> date:
    """Return today's calendar date in the marketplace's local timezone (e.g. America/Los_Angeles for US)."""
    return marketplace_local_datetime(country=country, now_utc=now_utc).date()


def marketplace_yesterday_date(country: str = "US", now_utc: datetime | None = None) -> date:
    """Return the latest completed calendar day (T-1) in the marketplace's local timezone."""
    return marketplace_today_date(country=country, now_utc=now_utc) - timedelta(days=1)


VALID_STAGE_MODES = ("LAUNCH", "GROWTH", "PROFIT", "DEFEND", "STOP_LOSS", "CLEARANCE")
VALID_PEAK_PHASES = ("NONE", "PRE_HEAT", "PEAK_DAY", "POST_COOLDOWN")

DEFAULT_RESTRICTED_TERMS = [
    "weed", "weeds", "marijuana", "cannabis", "thc", "cbd", "bong", "bongs",
    "kief", "herb weed", "kratom", "psilocybin", "shroom", "shrooms",
    "tobacco", "cigarette", "vape", "vaping", "joint roller",
    "blunt grinder", "hash grinder", "hashish", "crack pipe", "meth",
]

DEFAULT_RULE_CONFIG: dict[str, Any] = {
    "mode": "AUTO",
    "peak_mode": "AUTO",
    "launch_acos_multiplier": 1.30,
    "launch_weeks": 6,
    "launch_budget_cap": None,
    "growth_acos_coef": 0.85,
    "profit_acos_coef": 0.68,
    "profit_acos_min": 12.0,
    "profit_acos_max": 35.0,
    "target_net_margin": 10.0,
    "refund_lv1": 12.0,
    "refund_lv2": 15.0,
    "restricted_terms": [],
    "bid_floor_kw": 0.25,
    "bid_floor_kw_fragile": 0.30,
    "bid_floor_asin": 0.36,
    "bid_floor_asin_fragile": 0.42,
    "cvr_prior_k": 20.0,
    "fail_test_clicks_factor": 3.0,
    "fail_test_clicks_min": 15,
    "fail_test_clicks_legacy_floor": 25,
    "change_budget_share": 0.35,
    "change_budget_share_fragile": 0.20,
    "cooldown_days": 5,
    "cooldown_days_bid": 4,
    "cooldown_days_budget": 3,
    "cooldown_days_placement": 5,
    "min_attribution_hold_days": 2,
    "op_log_cooldown_enabled": True,
    "op_log_lookback_days": 14,
    "op_log_ignore_dayparting_auto": True,
    "cb_bleed_7d_tcpa_mult": 1.8,
    "cb_bleed_7d_spend_floor": 12.0,
    "cb_bleed_3d_tcpa_mult": 2.0,
    "cb_bleed_3d_spend_floor": 12.0,
    "cb_bleed_over_acos_mult": 1.6,
    "cb_bleed_over_acos_tcpa_mult": 1.5,
    "cb_bleed_over_acos_spend_floor": 15.0,
    "cb_bleed_cpc_spike_pct": 30.0,
    "cb_bleed_upward_abort_days": 3,
    "daypart_min_orders_30d": 60,
    "daypart_boost_enabled": "AUTO",
    "daypart_boost_max_hours": 6,
    "daypart_boost_max_budget_util": 0.85,
    "daypart_boost_pct_min": 10,
    "daypart_boost_pct_max": 15,
    "harvest_min_clicks_per_kw_day": 5,
    "harvest_new_camp_days": 3,
    "harvest_new_camp_max_kws": 3,
    "harvest_warming_camp_days": 14,
    "harvest_warming_camp_max_kws": 5,
    "harvest_max_new_per_cycle": 5,
    "physical_conflict_mode": "exact_probe_first",
    "strict_domain_conflict_negate": True,
    "conflict_probe_min_clicks": 3,
    "conflict_fail_clicks": 12,
    "conflict_fail_spend_mult": 1.2,
    "conflict_fail_spend_floor": 10.0,
    "indirect_trap_share_pct": 50.0,
    "indirect_watch_share_pct": 35.0,
    "exact_campaign_min_ratio": 0.80,
    "theme_clusters": {},
    "theme_market_cvr": {},
    "harvest_top_organic_rank_cap": 5,
    "harvest_top_organic_share_pct": 65.0,
    "harvest_pending_ttl_days": 14,
    "organic_flywheel_cvr": 5.0,
    "organic_flywheel_adv_share": 75.0,
    "organic_flywheel_orders": 45,
    "organic_flywheel_sessions": 1500,
    "organic_fragile_cvr": 1.0,
    "organic_fragile_adv_share": 90.0,
    "organic_fragile_orders": 15,
    "low_stock_buffer_days": 14,
    "lead_time_days": None,
    "clearance": False,
    "e4_min_imp_7d": 1000,
    "e4_min_clicks_7d": 15,
    "e4_min_spend_7d": 10.0,
    "e4_max_imp_drop_pct": -50.0,
}


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None or val == "" or val == "--" or isinstance(val, bool):
        return default
    try:
        s = str(val).replace("%", "").replace(",", "").replace("$", "").strip()
        fv = float(s)
        if not math.isfinite(fv):
            return default
        return fv
    except Exception:
        return default


def get_effective_low_stock_days(cfg: dict[str, Any] | None) -> float:
    """Effective low-stock warning threshold in days (§7.2 & Appendix A):
    uses max(low_stock_buffer_days, lead_time_days + 7) when lead_time_days is set, else low_stock_buffer_days (default 14)."""
    c = cfg or DEFAULT_RULE_CONFIG
    buf = max(3.0, min(90.0, _safe_float(c.get("low_stock_buffer_days"), 14.0)))
    lt = c.get("lead_time_days")
    if lt is not None:
        lt_v = _safe_float(lt, 0.0)
        if lt_v > 0.0:
            return max(buf, lt_v + 7.0)
    return buf


def resolve_rule_config(rules: dict | None) -> dict[str, Any]:
    """Merge Appendix A defaults with overrides from rules.json (fully compatible with legacy rules)."""
    cfg: dict[str, Any] = {}
    for k_d, v_d in DEFAULT_RULE_CONFIG.items():
        if isinstance(v_d, list):
            cfg[k_d] = list(v_d)
        elif isinstance(v_d, dict):
            cfg[k_d] = dict(v_d)
        else:
            cfg[k_d] = v_d
    if not isinstance(rules, dict):
        return cfg

    # Support both top-level keys and nested "v2_config" / "params" dict in rules.json
    nested = rules.get("v2_config") if isinstance(rules.get("v2_config"), dict) else {}
    params = rules.get("params") if isinstance(rules.get("params"), dict) else {}
    merged_src = {**params, **nested, **rules}

    for k, default_v in DEFAULT_RULE_CONFIG.items():
        if k in merged_src and merged_src[k] is not None:
            v = merged_src[k]
            if k == "restricted_terms":
                if isinstance(v, list):
                    cfg[k] = [str(x).strip().lower() for x in v if str(x).strip()]
            elif k == "theme_clusters":
                if isinstance(v, dict):
                    cleaned_tc: dict[str, list[str]] = {}
                    for ck, cv in v.items():
                        ck_s = strip_invisible_unicode(ck).strip().lower()
                        if not ck_s:
                            continue
                        if isinstance(cv, list):
                            terms_c = [strip_invisible_unicode(x).strip().lower() for x in cv if strip_invisible_unicode(x).strip()]
                        elif isinstance(cv, str) and cv.strip():
                            terms_c = [strip_invisible_unicode(cv).strip().lower()]
                        else:
                            terms_c = []
                        if terms_c:
                            cleaned_tc[ck_s] = terms_c
                    cfg[k] = cleaned_tc
            elif k == "theme_market_cvr":
                if isinstance(v, dict):
                    cleaned_mc: dict[str, float] = {}
                    for ck, cv in v.items():
                        ck_s = strip_invisible_unicode(ck).strip().lower()
                        if not ck_s:
                            continue
                        fv_mc = _safe_float(cv, -1.0)
                        if fv_mc > 0.0:
                            if fv_mc <= 1.0:
                                fv_mc = round(fv_mc * 100.0, 2)
                            cleaned_mc[ck_s] = max(0.5, min(80.0, round(fv_mc, 2)))
                    cfg[k] = cleaned_mc
            elif k in ("mode", "peak_mode", "daypart_boost_enabled"):
                cfg[k] = v
            elif k == "physical_conflict_mode":
                s_pcm = str(v).strip().lower()
                cfg[k] = s_pcm if s_pcm in ("exact_probe_first", "strict_negate") else "exact_probe_first"
            elif k in ("clearance", "strict_domain_conflict_negate", "op_log_cooldown_enabled", "op_log_ignore_dayparting_auto"):
                if isinstance(v, str):
                    cfg[k] = v.strip().lower() not in ("false", "0", "off", "no", "")
                else:
                    cfg[k] = bool(v)
            elif k in ("launch_budget_cap", "lead_time_days"):
                if v not in (None, "", False):
                    fv_opt = _safe_float(v, -1.0)
                    cfg[k] = fv_opt if fv_opt > 0.0 else None
                else:
                    cfg[k] = None
            elif isinstance(default_v, int) and not isinstance(default_v, bool):
                cfg[k] = int(round(_safe_float(v, float(default_v))))
            elif isinstance(default_v, float):
                fv = _safe_float(v, default_v)
                # Normalize percentage shares if user passed 35 instead of 0.35
                if k in ("change_budget_share", "change_budget_share_fragile", "daypart_boost_max_budget_util", "exact_campaign_min_ratio") and fv > 1.0:
                    fv = fv / 100.0
                cfg[k] = fv
            else:
                cfg[k] = v

    # Guard reasonable finite domain bounds against malformed/negative/NaN/Inf overrides
    cfg["launch_acos_multiplier"] = max(0.5, min(3.0, float(cfg["launch_acos_multiplier"])))
    cfg["launch_weeks"] = max(1, min(26, int(cfg["launch_weeks"])))
    cfg["growth_acos_coef"] = max(0.5, min(1.2, float(cfg["growth_acos_coef"])))
    cfg["profit_acos_coef"] = max(0.3, min(1.0, float(cfg["profit_acos_coef"])))
    cfg["profit_acos_min"] = max(8.0, min(50.0, float(cfg["profit_acos_min"])))
    cfg["profit_acos_max"] = max(cfg["profit_acos_min"], min(80.0, float(cfg["profit_acos_max"])))
    cfg["target_net_margin"] = max(0.0, min(50.0, float(cfg["target_net_margin"])))
    cfg["refund_lv1"] = max(3.0, min(50.0, float(cfg["refund_lv1"])))
    cfg["refund_lv2"] = max(cfg["refund_lv1"], min(60.0, float(cfg["refund_lv2"])))
    for fl_k in ("bid_floor_kw", "bid_floor_kw_fragile", "bid_floor_asin", "bid_floor_asin_fragile"):
        cfg[fl_k] = max(0.05, min(5.0, float(cfg[fl_k])))
    cfg["cvr_prior_k"] = max(1.0, min(200.0, float(cfg["cvr_prior_k"])))
    cfg["fail_test_clicks_factor"] = max(1.0, min(10.0, float(cfg["fail_test_clicks_factor"])))
    cfg["fail_test_clicks_min"] = max(5, min(200, int(cfg["fail_test_clicks_min"])))
    cfg["fail_test_clicks_legacy_floor"] = max(5, min(200, int(cfg["fail_test_clicks_legacy_floor"])))

    # Item #2: Tiered cooldown bounds + sensible fallback when user explicitly sets cooldown_days without per-lever keys
    cfg["cooldown_days"] = max(2, min(14, int(cfg["cooldown_days"])))
    explicit_cd = ("cooldown_days" in merged_src and merged_src.get("cooldown_days") is not None)
    if explicit_cd:
        cd_v = cfg["cooldown_days"]
        if merged_src.get("cooldown_days_placement") is None:
            cfg["cooldown_days_placement"] = cd_v
        if merged_src.get("cooldown_days_bid") is None:
            cfg["cooldown_days_bid"] = min(cd_v, 4) if cd_v <= 7 else max(2, int(round(cd_v * 0.8)))
        if merged_src.get("cooldown_days_budget") is None:
            cfg["cooldown_days_budget"] = min(cd_v, 3) if cd_v <= 7 else max(1, int(round(cd_v * 0.6)))
    cfg["cooldown_days_bid"] = max(2, min(14, int(cfg["cooldown_days_bid"])))
    cfg["cooldown_days_budget"] = max(1, min(14, int(cfg["cooldown_days_budget"])))
    cfg["cooldown_days_placement"] = max(2, min(14, int(cfg["cooldown_days_placement"])))
    cfg["min_attribution_hold_days"] = max(1, min(5, int(cfg["min_attribution_hold_days"])))
    # Item #10: Manual op-log cooldown bounds
    cfg["op_log_lookback_days"] = max(3, min(30, int(cfg["op_log_lookback_days"])))
    cfg["cb_bleed_7d_tcpa_mult"] = max(0.8, min(5.0, float(cfg["cb_bleed_7d_tcpa_mult"])))
    cfg["cb_bleed_7d_spend_floor"] = max(3.0, min(100.0, float(cfg["cb_bleed_7d_spend_floor"])))
    cfg["cb_bleed_3d_tcpa_mult"] = max(1.0, min(6.0, float(cfg["cb_bleed_3d_tcpa_mult"])))
    cfg["cb_bleed_3d_spend_floor"] = max(3.0, min(100.0, float(cfg["cb_bleed_3d_spend_floor"])))
    cfg["cb_bleed_over_acos_mult"] = max(1.1, min(4.0, float(cfg["cb_bleed_over_acos_mult"])))
    cfg["cb_bleed_over_acos_tcpa_mult"] = max(0.8, min(5.0, float(cfg["cb_bleed_over_acos_tcpa_mult"])))
    cfg["cb_bleed_over_acos_spend_floor"] = max(5.0, min(150.0, float(cfg["cb_bleed_over_acos_spend_floor"])))
    cfg["cb_bleed_cpc_spike_pct"] = max(10.0, min(100.0, float(cfg["cb_bleed_cpc_spike_pct"])))
    cfg["cb_bleed_upward_abort_days"] = max(2, min(7, int(cfg["cb_bleed_upward_abort_days"])))

    # Item #1: Dayparting boost guardrails
    cfg["daypart_min_orders_30d"] = max(10, min(500, int(cfg["daypart_min_orders_30d"])))
    dp_b_raw = cfg.get("daypart_boost_enabled", "AUTO")
    if isinstance(dp_b_raw, bool):
        cfg["daypart_boost_enabled"] = dp_b_raw
    else:
        dp_s = str(dp_b_raw or "AUTO").strip().upper()
        if dp_s in ("FALSE", "OFF", "0", "NO"):
            cfg["daypart_boost_enabled"] = False
        elif dp_s in ("TRUE", "ON", "1", "YES"):
            cfg["daypart_boost_enabled"] = True
        else:
            cfg["daypart_boost_enabled"] = "AUTO"
    cfg["daypart_boost_max_hours"] = max(1, min(12, int(cfg["daypart_boost_max_hours"])))
    cfg["daypart_boost_max_budget_util"] = max(0.50, min(1.0, float(cfg["daypart_boost_max_budget_util"])))
    cfg["daypart_boost_pct_min"] = max(0, min(30, int(cfg["daypart_boost_pct_min"])))
    cfg["daypart_boost_pct_max"] = max(cfg["daypart_boost_pct_min"], min(35, int(cfg["daypart_boost_pct_max"])))

    # Item #3: Harvest campaign capacity guardrails
    cfg["harvest_min_clicks_per_kw_day"] = max(2, min(20, int(cfg["harvest_min_clicks_per_kw_day"])))
    cfg["harvest_new_camp_days"] = max(1, min(14, int(cfg["harvest_new_camp_days"])))
    cfg["harvest_new_camp_max_kws"] = max(1, min(15, int(cfg["harvest_new_camp_max_kws"])))
    cfg["harvest_warming_camp_days"] = max(cfg["harvest_new_camp_days"], min(30, int(cfg["harvest_warming_camp_days"])))
    cfg["harvest_warming_camp_max_kws"] = max(cfg["harvest_new_camp_max_kws"], min(25, int(cfg["harvest_warming_camp_max_kws"])))
    cfg["harvest_max_new_per_cycle"] = max(1, min(20, int(cfg["harvest_max_new_per_cycle"])))

    # Item #4: Physical conflict exact-probe-first guardrails
    cfg["conflict_probe_min_clicks"] = max(1, min(20, int(cfg["conflict_probe_min_clicks"])))
    cfg["conflict_fail_clicks"] = max(5, min(60, int(cfg["conflict_fail_clicks"])))
    cfg["conflict_fail_spend_mult"] = max(0.5, min(4.0, float(cfg["conflict_fail_spend_mult"])))
    cfg["conflict_fail_spend_floor"] = max(3.0, min(100.0, float(cfg["conflict_fail_spend_floor"])))

    # Item #6: Indirect halo guardrails
    cfg["indirect_trap_share_pct"] = max(20.0, min(95.0, float(cfg["indirect_trap_share_pct"])))
    cfg["indirect_watch_share_pct"] = max(10.0, min(cfg["indirect_trap_share_pct"], float(cfg["indirect_watch_share_pct"])))

    # Item #7: Authoritative SP exact campaign ratio
    cfg["exact_campaign_min_ratio"] = max(0.50, min(1.0, float(cfg["exact_campaign_min_ratio"])))

    # Item #8: 3-layer harvest gate guardrails
    cfg["harvest_top_organic_rank_cap"] = max(1, min(15, int(cfg["harvest_top_organic_rank_cap"])))
    cfg["harvest_top_organic_share_pct"] = max(30.0, min(95.0, float(cfg["harvest_top_organic_share_pct"])))
    cfg["harvest_pending_ttl_days"] = max(5, min(45, int(cfg["harvest_pending_ttl_days"])))

    cfg["low_stock_buffer_days"] = max(3, min(90, int(cfg["low_stock_buffer_days"])))
    cfg["change_budget_share"] = max(0.05, min(1.0, float(cfg["change_budget_share"])))
    cfg["change_budget_share_fragile"] = max(0.05, min(1.0, float(cfg["change_budget_share_fragile"])))
    cfg["organic_flywheel_cvr"] = max(0.5, min(50.0, float(cfg["organic_flywheel_cvr"])))
    cfg["organic_flywheel_adv_share"] = max(10.0, min(100.0, float(cfg["organic_flywheel_adv_share"])))
    cfg["organic_flywheel_orders"] = max(1, min(10000, int(cfg["organic_flywheel_orders"])))
    cfg["organic_flywheel_sessions"] = max(10, min(1000000, int(cfg["organic_flywheel_sessions"])))
    cfg["organic_fragile_cvr"] = max(0.0, min(20.0, float(cfg["organic_fragile_cvr"])))
    cfg["organic_fragile_adv_share"] = max(20.0, min(100.0, float(cfg["organic_fragile_adv_share"])))
    cfg["organic_fragile_orders"] = max(1, min(1000, int(cfg["organic_fragile_orders"])))
    cfg["e4_min_imp_7d"] = max(100, min(50000, int(cfg["e4_min_imp_7d"])))
    cfg["e4_min_clicks_7d"] = max(3, min(200, int(cfg["e4_min_clicks_7d"])))
    cfg["e4_min_spend_7d"] = max(2.0, min(500.0, float(cfg["e4_min_spend_7d"])))
    cfg["e4_max_imp_drop_pct"] = max(-95.0, min(-10.0, float(cfg["e4_max_imp_drop_pct"])))
    return cfg


def is_campaign_wide_cooldown_field(field: str, entity_type: str = "") -> bool:
    """Item #2: Return True ONLY for campaign-wide auction/structural levers (TOS/PP/ROS/strategy/state).

    Explicitly returns False for `budget` / `campaign_budget` (budget edits only lock the BUDGET lever,
    never locking the entire campaign in `locked_campaigns`) and for keyword/target entity edits.
    """
    et = str(entity_type or "").lower().strip()
    if et.startswith(("keyword", "target")) or et == "campaign_budget":
        return False
    f = str(field or "").lower().strip()
    if f in ("budget", "campaign_budget", "bid", "keyword_bid", "target_bid") or f.startswith(("keyword", "target")):
        return False
    if et in ("campaign_tos", "campaign_pp", "campaign_ros", "campaign_strategy", "campaign_state"):
        return True
    if f.startswith("placement"):
        return True
    return f in (
        "tos", "pp", "ros", "placement",
        "bidding_strategy", "strategy", "strategy_state",
        "state", "campaign_state",
        "campaign_tos", "campaign_pp", "campaign_ros", "campaign_strategy",
    )


def get_lever_cooldown_days(
    cfg: dict[str, Any] | None,
    field_or_lever: str = "",
    *,
    explicit_override_days: int | None = None,
) -> int:
    """Item #2: Tiered cooldown duration by lever/field type (budget=3d, bid=4d, placement/strategy=5d).

    100% backward-compatible with legacy `cooldown_days` and CLI `--cooldown-days` overrides.
    """
    c = cfg or DEFAULT_RULE_CONFIG
    fl = str(field_or_lever or "").lower().strip()

    is_budget = fl in (
        "budget", "campaign_budget", "lower_budget", "increase_budget",
        "update_budget", "high_refund_throttle_budget",
    )
    is_bid = fl in (
        "bid", "default_bid", "ad_group_bid", "keyword_bid", "target_bid", "lower_bid", "raise_bid", "increase_bid",
        "update_bid", "throttle_tos_bid", "throttle_cannibalization_bid",
        "elevate_to_tos", "boost_ascender_tos", "compensated_base_bid_floor",
        "anti_drift_base_bid_throttle", "probe_bid_recovery",
    )
    is_placement = fl in (
        "tos", "pp", "ros", "placement", "campaign_tos", "campaign_pp", "campaign_ros",
        "placement_tos_pp_ros", "placement_tos", "placement_pp", "placement_ros",
        "emergency_placement_throttle", "bidding_strategy", "strategy", "campaign_strategy",
        "strategy_state", "update_bidding_strategy", "state", "campaign_state",
    )

    if explicit_override_days is not None:
        ov = max(1, min(14, int(explicit_override_days)))
        if is_budget:
            return min(ov, 3) if ov <= 7 else max(1, int(round(ov * 0.6)))
        if is_bid:
            return min(ov, 4) if ov <= 7 else max(2, int(round(ov * 0.8)))
        return ov

    if is_budget:
        return max(1, min(14, int(_safe_float(c.get("cooldown_days_budget"), 3))))
    if is_bid:
        return max(2, min(14, int(_safe_float(c.get("cooldown_days_bid"), 4))))
    if is_placement:
        return max(2, min(14, int(_safe_float(c.get("cooldown_days_placement"), 5))))
    return max(2, min(14, int(_safe_float(c.get("cooldown_days"), 5))))


def build_restricted_terms_regex(rules: dict | None) -> re.Pattern[str] | None:
    """Compile optional custom restricted_terms from rules.json into a word-boundary regex."""
    cfg = resolve_rule_config(rules)
    custom = cfg.get("restricted_terms") or []
    if not custom:
        return None
    escaped = [re.escape(t).replace(r"\ ", r"\s+") for t in custom if t]
    if not escaped:
        return None
    return re.compile(r"\b(?:" + "|".join(escaped) + r")\b", re.I)


def parse_mode_arg(raw_mode: str | None, peak_flag: bool = False, no_peak_flag: bool = False) -> tuple[str | None, bool | None]:
    """Parse --mode argument supporting e.g. 'PROFIT', 'GROWTH+PEAK', 'AUTO', 'LAUNCH'.

    Returns (stage_mode_or_None_for_auto, explicit_peak_bool_or_None).
    """
    explicit_peak: bool | None = True if peak_flag else (False if no_peak_flag else None)
    if not raw_mode:
        return None, explicit_peak

    s = str(raw_mode).strip().upper()
    if not s or s == "AUTO":
        return None, explicit_peak

    parts = [p.strip() for p in re.split(r"[+,/|\s]+", s) if p.strip()]
    stage: str | None = None
    for p in parts:
        if p == "PEAK":
            explicit_peak = True
        elif p in VALID_STAGE_MODES:
            stage = p
        elif p == "AUTO":
            stage = None
    return stage, explicit_peak


def detect_peak_overlay(
    anchor_date_str: str | None,
    deal_info: dict | None,
    cfg: dict[str, Any],
    explicit_peak: bool | None = None,
) -> tuple[bool, str, str]:
    """Determine PEAK overlay status and phase (PRE_HEAT / PEAK_DAY / POST_COOLDOWN / NONE).

    Uses data window anchor_date (NOT wall-clock time) so historical replays remain deterministic.
    """
    if explicit_peak is False:
        return False, "NONE", "显式关闭大促叠加态 (--no-peak)"

    peak_cfg = cfg.get("peak_mode", "AUTO")
    if peak_cfg is False or str(peak_cfg).upper() == "FALSE" or str(peak_cfg).upper() == "OFF":
        if explicit_peak is not True:
            return False, "NONE", "rules.json 关闭大促叠加态"
    if isinstance(peak_cfg, str) and peak_cfg.upper() in ("PRE_HEAT", "PEAK_DAY", "POST_COOLDOWN"):
        ph = peak_cfg.upper()
        return True, ph, f"rules.json 显式指定大促阶段 {ph}"

    ref_dt = None
    if anchor_date_str:
        try:
            ref_dt = datetime.strptime(str(anchor_date_str)[:10], "%Y-%m-%d").date()
        except Exception:
            ref_dt = None

    in_cal_peak_day = False
    if ref_dt is not None:
        _m, _d = ref_dt.month, ref_dt.day
        in_cal_peak_day = (
            (_m == 11 and _d >= 23) or (_m == 12 and _d <= 2)
            or (_m == 7 and 11 <= _d <= 18)
            or (_m == 10 and 7 <= _d <= 11)
        )

    if explicit_peak is True or peak_cfg is True or str(peak_cfg).upper() == "ON":
        if (
            deal_info
            and deal_info.get("is_deal_transition")
            and not deal_info.get("is_active_deal")
            and not in_cal_peak_day
        ):
            return True, "POST_COOLDOWN", "显式开启 PEAK 且处于大促后冷却过渡期"
        return True, "PEAK_DAY", "显式开启大促叠加态 (PEAK)"

    # Auto-detect from deal_info and anchor_date calendar (BFCM / Prime Day / PBDD)
    if deal_info and deal_info.get("is_active_deal"):
        return True, "PEAK_DAY", f"检测到进行中的秒杀/大促活动 ({deal_info.get('active_deal_window') or deal_info.get('last_deal_date')})"

    if ref_dt is not None:
        m, d = ref_dt.month, ref_dt.day
        # BFCM window: Nov 10 - Nov 22 PRE_HEAT, Nov 23 - Dec 2 PEAK_DAY, Dec 3 - Dec 14 POST_COOLDOWN
        if m == 11 and 10 <= d <= 22:
            return True, "PRE_HEAT", f"数据基准日 {ref_dt.isoformat()} 处于黑五/网一预热期 (大促前 7~14 天)"
        if (m == 11 and d >= 23) or (m == 12 and d <= 2):
            return True, "PEAK_DAY", f"数据基准日 {ref_dt.isoformat()} 处于黑五/网一大促窗口"
        if m == 12 and 3 <= d <= 14:
            return True, "POST_COOLDOWN", f"数据基准日 {ref_dt.isoformat()} 处于黑五/网一大促后 10~14 天回落冷却期"
        # Prime Day window (mid-July): Jul 1-10 PRE_HEAT, Jul 11-18 PEAK_DAY, Jul 19-28 POST_COOLDOWN
        if m == 7 and 1 <= d <= 10:
            return True, "PRE_HEAT", f"数据基准日 {ref_dt.isoformat()} 处于 Prime Day 预热窗口"
        if m == 7 and 11 <= d <= 18:
            return True, "PEAK_DAY", f"数据基准日 {ref_dt.isoformat()} 处于 Prime Day 窗口"
        if m == 7 and 19 <= d <= 28:
            return True, "POST_COOLDOWN", f"数据基准日 {ref_dt.isoformat()} 处于 Prime Day 大促后 10 天回落冷却期"
        # Prime Big Deal Days window (October): Oct 1-6 PRE_HEAT, Oct 7-11 PEAK_DAY, Oct 12-22 POST_COOLDOWN
        if m == 10 and 1 <= d <= 6:
            return True, "PRE_HEAT", f"数据基准日 {ref_dt.isoformat()} 处于 Prime Big Deal Days (秋季大促) 预热窗口"
        if m == 10 and 7 <= d <= 11:
            return True, "PEAK_DAY", f"数据基准日 {ref_dt.isoformat()} 处于 Prime Big Deal Days (秋季大促) 窗口"
        if m == 10 and 12 <= d <= 22:
            return True, "POST_COOLDOWN", f"数据基准日 {ref_dt.isoformat()} 处于 Prime Big Deal Days 大促后 10 天回落冷却期"

    if deal_info and deal_info.get("is_deal_transition"):
        days_since = deal_info.get("days_since_last_deal")
        return True, "POST_COOLDOWN", f"秒杀/大促结束第 {days_since} 天（10~14 天促后回落冷却期）"

    return False, "NONE", "常规非大促期"


def determine_stage_and_targets(
    *,
    raw_mode_arg: str | None,
    peak_flag: bool,
    no_peak_flag: bool,
    rules: dict | None,
    profile: dict | None,
    financial_prof: dict | None,
    traffic_prof: dict | None,
    deal_info: dict | None,
    xydc_map: dict | None,
    shrinkage_signal: bool,
    explicit_target_acos: float | None,
    anchor_date_str: str | None = None,
    portfolio_acos_30d: float = 0.0,
) -> dict[str, Any]:
    """Determine product lifecycle stage mode, PEAK overlay, target ACOS, target TACOS, TCPA,
    and mode-level permissions strictly following §1 and §2."""
    cfg = resolve_rule_config(rules)
    fin = financial_prof or {}
    trf = traffic_prof or {}
    prof = profile or {}

    cli_stage, explicit_peak = parse_mode_arg(raw_mode_arg, peak_flag=peak_flag, no_peak_flag=no_peak_flag)
    rule_stage, rule_peak = parse_mode_arg(str(cfg.get("mode") or ""), False, False)
    forced_stage = cli_stage or rule_stage
    if explicit_peak is None and rule_peak is not None:
        explicit_peak = rule_peak

    peak_overlay, peak_phase, peak_reason = detect_peak_overlay(
        anchor_date_str, deal_info, cfg, explicit_peak=explicit_peak
    )

    total_sales = _safe_float(fin.get("total_sales"))
    avg_price = _safe_float(fin.get("avg_price")) or _safe_float(prof.get("price")) or 25.0
    marginal_be = _safe_float(fin.get("marginal_break_even_acos"))
    true_all_in_be = _safe_float(fin.get("true_all_in_break_even_tacos"))
    pre_ad_contrib = _safe_float(fin.get("pre_ad_net_contribution"))
    refund_rate = _safe_float(fin.get("refund_rate"))
    cogs_is_estimated = bool(fin.get("cogs_is_estimated"))
    cogs_data_missing = bool(fin.get("cogs_data_missing"))

    # Decision Break-Even (CM%) = all-in break-even when sales exist, else marginal BE
    has_fin_sales = total_sales > 0.0
    cm_pct = true_all_in_be if has_fin_sales else marginal_be
    cm_unit = _safe_float(fin.get("cm_unit"))
    if cm_unit == 0.0 and avg_price > 0 and cm_pct != 0.0:
        cm_unit = round(avg_price * cm_pct / 100.0, 2)

    ad_unsustainable_zone = bool(
        has_fin_sales and (pre_ad_contrib <= 0.0 or true_all_in_be < 8.0)
    )
    zero_ad_loss_cb = bool(has_fin_sales and (pre_ad_contrib <= 0.0 or true_all_in_be <= 0.0))

    reviews = int(_safe_float(prof.get("reviews")))
    fulfillable = _safe_float(prof.get("fulfillable"), -1.0)
    dos = _safe_float(prof.get("days_of_supply"), -1.0)
    inv_age_181_plus = _safe_float(prof.get("inv_age_181_plus"), 0.0)
    if inv_age_181_plus <= 0.0:
        inv_age_181_plus = (
            _safe_float(prof.get("inv_age_181_270"), 0.0)
            + _safe_float(prof.get("inv_age_271_365"), 0.0)
            + _safe_float(prof.get("inv_age_365_plus"), 0.0)
        )
    organic_readiness = str(trf.get("organic_readiness") or "ORGANIC_BALANCED")

    # Median organic rank of top xydc keywords (for LAUNCH / PROFIT hints)
    top_or_ranks = sorted(
        int(v["organic_rank"])
        for v in (xydc_map or {}).values()
        if isinstance(v, dict) and v.get("organic_rank") is not None and int(v["organic_rank"]) > 0
    )[:10]
    median_core_or = top_or_ranks[len(top_or_ranks) // 2] if top_or_ranks else None
    best_core_or = top_or_ranks[0] if top_or_ranks else None

    # Stage Auto-Detection (§1.1)
    auto_stage = "GROWTH"
    auto_reasons: list[str] = []
    inv_denom = max(fulfillable, _safe_float(prof.get("available_total"), 0.0))
    if ad_unsustainable_zone:
        auto_stage = "STOP_LOSS"
        if zero_ad_loss_cb:
            auto_reasons.append(f"零广告即亏 (广告前净贡献 ${pre_ad_contrib:.2f} / 全口径保本 {true_all_in_be:.2f}%)")
        else:
            auto_reasons.append(f"全口径保本 {true_all_in_be:.2f}% < 8%（广告不可持续区，须先修价格/成本/费用结构）")
    elif cfg.get("clearance") or (
        inv_denom > 0 and inv_age_181_plus > 0 and (inv_age_181_plus / inv_denom >= 0.50 and dos >= 180)
    ):
        auto_stage = "CLEARANCE"
        if cfg.get("clearance"):
            auto_reasons.append("rules.json 显式声明清仓 (clearance=true)")
        else:
            age_pct = min(100.0, inv_age_181_plus / inv_denom * 100.0)
            auto_reasons.append(f"超180天高库龄清仓特征 (DOS={dos:.0f}天, >180天库龄={int(inv_age_181_plus)}/{int(inv_denom)}件={age_pct:.0f}%)")
    elif reviews < 30 and (prof.get("title") or reviews > 0):
        auto_stage = "LAUNCH"
        auto_reasons.append(f"评论数 {reviews} < 30（新品冷启动/推排名窗口）")
        if median_core_or is not None and median_core_or > 50:
            auto_reasons.append(f"核心词中位自然位 #{median_core_or} > 50")
    elif shrinkage_signal or organic_readiness == "ORGANIC_FRAGILE":
        auto_stage = "DEFEND"
        if shrinkage_signal:
            auto_reasons.append("北极星大盘缩量防线激活")
        if organic_readiness == "ORGANIC_FRAGILE":
            auto_reasons.append("自然承接底盘脆弱 (ORGANIC_FRAGILE)")
    elif organic_readiness == "ORGANIC_FLYWHEEL" and (best_core_or is None or best_core_or <= 10):
        auto_stage = "PROFIT"
        auto_reasons.append(
            f"成熟自然飞轮 (ORGANIC_FLYWHEEL, 自然CVR={_safe_float(trf.get('nature_cvr')):.1f}%"
            + (f", 头部词自然位 #{best_core_or}" if best_core_or else "")
            + ")"
        )
    else:
        auto_stage = "GROWTH"
        auto_reasons.append(
            f"健康均衡成长态 ({organic_readiness}, 全口径保本 {cm_pct:.1f}%"
            + (f", 头部词自然位 #{best_core_or}" if best_core_or else "")
            + ")"
        )

    stage_mode = forced_stage or auto_stage
    stage_source = "user_cli" if cli_stage else ("rules_json" if rule_stage else "auto_detected")
    stage_reason = (
        f"显式指定 {stage_mode}（自动判别参考: {auto_stage} — {'; '.join(auto_reasons)}）"
        if forced_stage
        else "; ".join(auto_reasons)
    )

    # BUGFIX-18 (CE-08): Non-destructive observability alert ONLY — strictly preserves STOP_LOSS > CLEARANCE priority!
    clearance_feature_met = bool(
        cfg.get("clearance")
        or (inv_denom > 0 and inv_age_181_plus > 0 and (inv_age_181_plus / inv_denom >= 0.50 and dos >= 180))
    )
    clearance_stop_loss_overlap_alert = bool(stage_mode == "STOP_LOSS" and clearance_feature_met)
    clearance_stop_loss_overlap_note = ""
    if clearance_stop_loss_overlap_alert:
        age_pct_obs = min(100.0, inv_age_181_plus / inv_denom * 100.0) if inv_denom > 0 else 0.0
        promo_fee_obs = abs(_safe_float(fin.get("promotion_fee"), 0.0))
        tot_sales_obs = _safe_float(fin.get("total_sales"), 0.0)
        ex_promo_be_str = ""
        if promo_fee_obs > 0 and tot_sales_obs > 0:
            ex_promo_be = round((pre_ad_contrib + promo_fee_obs) / tot_sales_obs * 100.0, 2)
            ex_promo_be_str = f"；剔除一次性促销费 ${promo_fee_obs:.2f} 后参考保本={ex_promo_be:.2f}%"
        clearance_stop_loss_overlap_note = (
            f"[CE-08 观测告警·高库龄清仓与STOP_LOSS叠加] 当前保持 STOP_LOSS 优先级不变（未改策略门禁），"
            f"但检测到超180天高库龄清仓特征（>180天={int(inv_age_181_plus)}/{int(inv_denom)}件={age_pct_obs:.1f}%, DOS={dos:.0f}天{ex_promo_be_str}）；"
            f"如确需清仓请由运营人工评估并显式传入 --stage-mode CLEARANCE 或在 rules.json 设置 clearance=true。"
        )

    # Target ACOS & Target TACOS derivation by Stage Mode (§1.1 & §2.1)
    target_net_margin = _safe_float(cfg.get("target_net_margin"), 10.0)
    refund_lv1 = _safe_float(cfg.get("refund_lv1"), 12.0)
    refund_lv2 = _safe_float(cfg.get("refund_lv2"), 15.0)
    critical_refund_lv1 = refund_rate >= refund_lv1
    critical_refund_lv2 = refund_rate >= refund_lv2

    be_ref = cm_pct if cm_pct > 0 else (marginal_be if marginal_be > 0 else 25.0)
    target_acos_note = ""
    investment_or_clearance_note = ""

    if explicit_target_acos is not None:
        target_acos = round(float(explicit_target_acos), 1)
        target_acos_note = f"显式命令行指定 --target-acos {target_acos:.1f}%"
    else:
        rules_ta = rules.get("target_acos") if (rules and rules.get("target_acos") is not None) else None
        if stage_mode == "STOP_LOSS":
            # Do NOT let stale legacy rules.json target_acos defeat STOP_LOSS financial guardrail!
            target_acos = round(max(8.0, min(15.0, cm_pct * 0.85)), 1) if cm_pct >= 8.0 else 8.0
            target_acos_note = (
                f"STOP_LOSS 止损区（全口径保本 {cm_pct:.2f}% < 8% 或零广告即亏）："
                f"不强压无意义 3% 地板，也不虚设 12% 目标；广告仅保留品牌防守与已验证盈利精准词，请优先修复售价/COGS/退货结构"
            )
            if rules_ta is not None:
                target_acos_note += f"（已覆盖 rules.json 静态值 {_safe_float(rules_ta):.1f}%）"
        elif rules_ta is not None:
            target_acos = round(_safe_float(rules_ta, 25.0), 1)
            target_acos_note = f"rules.json 指定初始 target_acos {target_acos:.1f}%"
        elif stage_mode == "LAUNCH":
            mult = _safe_float(cfg.get("launch_acos_multiplier"), 1.30)
            base_be = cm_pct if cm_pct >= 8.0 else (marginal_be if marginal_be >= 8.0 else 25.0)
            target_acos = round(min(80.0, max(15.0, base_be * mult)), 1)
            cap_str = f"${cfg['launch_budget_cap']:.0f}" if cfg.get("launch_budget_cap") else "未设定（请运营在 rules.json 设置 launch_budget_cap）"
            investment_or_clearance_note = (
                f"LAUNCH 投资期允许 ACOS <= BE × {mult:.2f} = {target_acos:.1f}%（默认周期 {cfg['launch_weeks']} 周，累计投资上限: {cap_str}）"
            )
            target_acos_note = investment_or_clearance_note
        elif stage_mode == "GROWTH":
            g_coef = max(0.75, min(1.0, _safe_float(cfg.get("growth_acos_coef"), 0.85)))
            target_acos = round(be_ref * g_coef, 1)
            target_acos_note = f"GROWTH 成长期目标 = 全口径保本 {be_ref:.1f}% × {g_coef:.2f} = {target_acos:.1f}%"
        elif stage_mode == "PROFIT":
            p_coef = _safe_float(cfg.get("profit_acos_coef"), 0.68)
            p_min = _safe_float(cfg.get("profit_acos_min"), 12.0)
            p_max = _safe_float(cfg.get("profit_acos_max"), 35.0)
            base_marg = marginal_be if marginal_be > 0 else be_ref
            target_acos = max(p_min, min(p_max, round(base_marg * p_coef, 1)))
            target_acos_note = f"PROFIT 成熟收割起点 = clamp(边际保本 {base_marg:.1f}% × {p_coef:.2f}, {p_min:.0f}%, {p_max:.0f}%) = {target_acos:.1f}%"
        elif stage_mode == "DEFEND":
            # Do not aggressively compress ACOS during DEFEND; stay near sustainable floor up to BE * 0.85
            cur_ref = portfolio_acos_30d if 8.0 <= portfolio_acos_30d < 200.0 else be_ref * 0.85
            target_acos = round(min(be_ref * 0.85, max(be_ref * 0.78, cur_ref)), 1) if has_fin_sales else round(min(30.0, max(15.0, cur_ref)), 1)
            target_acos_note = f"DEFEND 护盘期以守住单量地板为先，维持可持续 ACOS 参考线 {target_acos:.1f}%"
        else:  # CLEARANCE
            target_acos = round(max(12.0, min(60.0, be_ref)), 1)
            investment_or_clearance_note = (
                f"CLEARANCE 清仓期允许 ACOS 放宽至全口径保本 {target_acos:.1f}%（须满足单件清仓损失 < 长期仓储/移除成本）"
            )
            target_acos_note = investment_or_clearance_note

        # Apply refund LV1 contraction (§2.1 & §2.3)
        if critical_refund_lv1 and stage_mode not in ("STOP_LOSS",):
            target_acos = round(target_acos * 0.82, 1)
            target_acos_note += f"；触发退款一级警戒 ({refund_rate:.1f}% >= {refund_lv1:.0f}%) × 0.82 -> {target_acos:.1f}%"

        # Apply All-In BE × 0.85 hard ceiling (except LAUNCH and CLEARANCE, §2.1)
        # BUGFIX-8: Align strictly with SKILL.md §1.1 (STOP_LOSS / ad_unsustainable_zone when BE < 8.0%;
        # zero_ad_loss_cb ONLY when pre_ad_contrib <= 0 / true_all_in_be <= 0). Eliminate the undocumented
        # [8.0%, 9.41%) cliff where BE >= 8.0% got falsely pushed into STOP_LOSS & zero_ad_loss_cb=True!
        if has_fin_sales and stage_mode not in ("LAUNCH", "CLEARANCE", "STOP_LOSS"):
            if true_all_in_be <= 0.0:
                ad_unsustainable_zone = True
                zero_ad_loss_cb = True
                stage_mode = "STOP_LOSS"
                stage_reason += " -> 触发全口径保本<=0自动转入 STOP_LOSS"
                target_acos = 8.0
                target_acos_note = "全口径真实保本 <= 0，自动转 STOP_LOSS（广告不可持续区），仅做最小防守"
            elif true_all_in_be < 8.0:
                ad_unsustainable_zone = True
                if not forced_stage:
                    stage_mode = "STOP_LOSS"
                    stage_reason += f" -> 全口径真实保本 {true_all_in_be:.2f}% < 8%，转入 STOP_LOSS"
                target_acos = 8.0
                target_acos_note += f"；全口径真实保本 ({true_all_in_be:.2f}%) < 8% 触发广告不可持续区，转 STOP_LOSS（拒绝硬压至 3%）"
            else:
                all_in_cap = max(8.0, math.floor(true_all_in_be * 0.85 * 10.0 + 1e-6) / 10.0)
                if target_acos > all_in_cap:
                    target_acos = all_in_cap
                    target_acos_note += f"；受全口径保本 × 0.85 硬封顶至 {target_acos:.1f}%"

    # Check explicit < 8% even after rules override (unless CLI explicit or LAUNCH/CLEARANCE)
    if (
        explicit_target_acos is None
        and stage_mode not in ("LAUNCH", "CLEARANCE", "STOP_LOSS")
        and target_acos < 8.0
    ):
        if has_fin_sales and true_all_in_be >= 8.0:
            # Refund LV1 haircut or low rule target on a >= 8% BE product: floor at 8.0% without fake STOP_LOSS / zero_ad_loss_cb
            target_acos = 8.0
            target_acos_note += "；按 8.0% 最低可运行目标 ACOS 托底（全口径保本 >= 8%，未触发零广告亏损熔断）"
        else:
            ad_unsustainable_zone = True
            if has_fin_sales and true_all_in_be <= 0.0:
                zero_ad_loss_cb = True
            stage_mode = "STOP_LOSS"
            target_acos = 8.0
            target_acos_note += "；目标 ACOS < 8% 转入广告不可持续区 STOP_LOSS"

    # Target TACOS by Stage Mode (§1.1 & §2.1)
    if stage_mode == "LAUNCH":
        target_tacos = round(max(12.0, cm_pct + 10.0 if cm_pct > 0 else 25.0), 1)
    elif stage_mode == "GROWTH":
        target_tacos = round(max(8.0, cm_pct - 5.0), 1) if cm_pct > 5.0 else round(max(8.0, target_acos * 0.8), 1)
    elif stage_mode == "PROFIT":
        target_tacos = round(max(6.0, cm_pct - target_net_margin), 1) if cm_pct > target_net_margin else round(max(6.0, cm_pct * 0.70), 1)
    elif stage_mode == "DEFEND":
        target_tacos = round(max(8.0, cm_pct * 0.85), 1) if cm_pct > 0 else round(max(8.0, target_acos * 0.80), 1)
    elif stage_mode == "CLEARANCE":
        target_tacos = round(max(10.0, cm_pct), 1) if cm_pct > 0 else 25.0
    else:  # STOP_LOSS
        target_tacos = round(max(0.0, min(8.0, cm_pct)), 1) if cm_pct > 0 else 0.0

    # PEAK_DAY ACOS tolerance multiplier (§7.9: × 1.2 on peak day)
    eval_acos_multiplier = 1.20 if (peak_overlay and peak_phase == "PEAK_DAY") else 1.0
    effective_eval_acos = round(target_acos * eval_acos_multiplier, 1)

    # TCPA = Avg Price × Target ACOS (§2.1, scaling anchor for all thresholds)
    tcpa = max(1.0, round(avg_price * (max(target_acos, 8.0) / 100.0), 2))

    # Stage & Conservative Permissions (§1.1, §2.2, §7.2, §7.9)
    effective_low_stock_days = get_effective_low_stock_days(cfg)
    is_stockout_stage = bool(fulfillable == 0.0)
    is_low_stock_warning = bool(
        not is_stockout_stage
        and ((0.0 < dos < effective_low_stock_days) or (0.0 < fulfillable <= 25.0))
    )
    freeze_expansion = bool(
        stage_mode == "STOP_LOSS"
        or ad_unsustainable_zone
        or zero_ad_loss_cb
        or cogs_is_estimated
        or is_stockout_stage
        or is_low_stock_warning
        or (peak_overlay and peak_phase == "POST_COOLDOWN")
    )
    allow_aggressive_acos_cuts = stage_mode not in ("DEFEND", "LAUNCH") and not (peak_overlay and peak_phase == "PEAK_DAY")
    block_non_p0_neg_and_cuts = bool(peak_overlay and peak_phase == "PEAK_DAY")
    block_shock_recovery = bool(peak_overlay and peak_phase == "POST_COOLDOWN")

    return {
        "stage_mode": stage_mode,
        "stage_source": stage_source,
        "stage_reason": stage_reason,
        "auto_detected_stage": auto_stage,
        "peak_overlay": peak_overlay,
        "peak_phase": peak_phase,
        "peak_reason": peak_reason,
        "mode_display": f"{stage_mode}+PEAK({peak_phase})" if peak_overlay else stage_mode,
        "target_acos": target_acos,
        "effective_eval_acos": effective_eval_acos,
        "target_acos_note": target_acos_note,
        "target_tacos": target_tacos,
        "target_net_margin": target_net_margin,
        "cm_unit": cm_unit,
        "cm_pct": round(cm_pct, 2),
        "marginal_break_even_acos": round(marginal_be, 2),
        "true_all_in_break_even_tacos": round(true_all_in_be, 2),
        "tcpa": tcpa,
        "avg_price": round(avg_price, 2),
        "ad_unsustainable_zone": ad_unsustainable_zone,
        "zero_ad_loss_circuit_breaker": zero_ad_loss_cb,
        "clearance_stop_loss_overlap_alert": clearance_stop_loss_overlap_alert,
        "clearance_stop_loss_overlap_note": clearance_stop_loss_overlap_note,
        "cogs_data_missing": cogs_data_missing,
        "cogs_is_estimated": cogs_is_estimated,
        "critical_refund_lv1": critical_refund_lv1,
        "critical_refund_lv2": critical_refund_lv2,
        "is_low_stock_warning": is_low_stock_warning,
        "effective_low_stock_days": effective_low_stock_days,
        "investment_or_clearance_note": investment_or_clearance_note,
        "permissions": {
            "freeze_expansion": freeze_expansion,
            "allow_aggressive_acos_cuts": allow_aggressive_acos_cuts,
            "block_non_p0_neg_and_cuts": block_non_p0_neg_and_cuts,
            "block_shock_recovery": block_shock_recovery,
            "conservative_only_estimated_cogs": cogs_is_estimated,
            "low_stock_freeze_expansion": is_low_stock_warning,
        },
        "config": cfg,
    }


def calc_smoothed_cvr(orders: float, clicks: float, cvr_base_ratio: float, prior_k: float = 20.0) -> float:
    """Bayesian smoothed CVR (§3.3): CVR_adj = (orders + k * CVR_base) / (clicks + k).
    Returns percentage in [0, 100] (e.g. 11.3 for 11.3%).
    """
    o = max(0.0, float(orders))
    c = max(0.0, float(clicks))
    base = max(0.005, min(0.60, float(cvr_base_ratio)))
    k = max(1.0, float(prior_k))
    return round(((o + k * base) / (c + k)) * 100.0, 2)


def compute_portfolio_base_cvr(camps: list[dict], traffic_prof: dict | None = None) -> float:
    """Estimate baseline ad CVR ratio in (0.01, 0.50) from enabled campaigns or traffic profile."""
    tot_ord = sum(_safe_float(c.get("ord")) for c in camps if c.get("state") == "enabled")
    tot_clk = sum(_safe_float(c.get("clk")) for c in camps if c.get("state") == "enabled")
    if tot_clk >= 15 and tot_ord > 0:
        return max(0.01, min(0.50, tot_ord / tot_clk))
    all_ord = sum(_safe_float(c.get("ord")) for c in camps)
    all_clk = sum(_safe_float(c.get("clk")) for c in camps)
    if all_clk >= 15 and all_ord > 0:
        return max(0.01, min(0.50, all_ord / all_clk))
    ad_cvr_pct = _safe_float((traffic_prof or {}).get("ad_cvr"))
    if ad_cvr_pct > 0:
        return max(0.01, min(0.50, ad_cvr_pct / 100.0))
    return 0.08


def compute_scaled_thresholds(
    tcpa: float,
    cvr_base_ratio: float,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Scale conversion/bleed/circuit-breaker thresholds by TCPA & CVR_base (§3.3),
    preserving legacy fixed values as stricter lower-bound protections."""
    c = cfg or DEFAULT_RULE_CONFIG
    t = max(1.0, float(tcpa))
    cvr_b = max(0.01, min(0.50, float(cvr_base_ratio)))
    k_clicks = _safe_float(c.get("fail_test_clicks_factor"), 3.0)
    min_clicks = int(_safe_float(c.get("fail_test_clicks_min"), 15))
    legacy_clicks = int(_safe_float(c.get("fail_test_clicks_legacy_floor"), 25))

    # Failed test (0 orders in 14d/30d): clicks >= max(legacy 25, max(15, ceil(3/CVR_base))) OR spend >= max($20, 2*TCPA)
    stat_clicks = max(min_clicks, int(math.ceil(k_clicks / cvr_b)))
    fail_test_clicks = max(legacy_clicks, stat_clicks)
    fail_test_spend = max(20.0, round(2.0 * t, 2))

    # Active bleeding (necessary precondition for lowering bids, using 7d conversion + 3d activity)
    active_bleed_spend_7d = max(3.0, round(0.5 * t, 2))
    activity_spend_3d = max(1.50, round(0.20 * t, 2))

    # Moderate vs Severe bleeding (for -15% vs -20% 0-order bid steps)
    severe_bleed_spend = max(15.0, round(1.5 * t, 2))

    # Bleed circuit breaker (penetrates cooldown, configurable via rules.json, §3.2 attribution-lag safe):
    # 7d spend >= max(floor, mult*TCPA) & 0 ord | OR 3d extreme spend >= max(floor, mult*TCPA) & 0 ord
    # OR 7d ACOS >= over_mult * target & spend >= max(over_floor, over_tcpa_mult*TCPA)
    cb_7d_floor = _safe_float(c.get("cb_bleed_7d_spend_floor"), 12.0)
    cb_7d_mult = _safe_float(c.get("cb_bleed_7d_tcpa_mult"), 1.8)
    cb_3d_floor = _safe_float(c.get("cb_bleed_3d_spend_floor"), 12.0)
    cb_3d_mult = _safe_float(c.get("cb_bleed_3d_tcpa_mult"), 2.0)
    cb_over_floor = _safe_float(c.get("cb_bleed_over_acos_spend_floor"), 15.0)
    cb_over_tcpa_mult = _safe_float(c.get("cb_bleed_over_acos_tcpa_mult"), 1.5)
    cb_over_acos_mult = _safe_float(c.get("cb_bleed_over_acos_mult"), 1.6)
    cb_cpc_spike_pct = _safe_float(c.get("cb_bleed_cpc_spike_pct"), 30.0)
    cb_upward_abort_days = int(_safe_float(c.get("cb_bleed_upward_abort_days"), 3))
    min_attr_hold_days = int(_safe_float(c.get("min_attribution_hold_days"), 2))

    cb_bleed_spend_7d = max(cb_7d_floor, round(cb_7d_mult * t, 2))
    cb_bleed_spend_3d = max(cb_3d_floor, round(cb_3d_mult * t, 2))
    cb_bleed_over_acos_spend_7d = max(cb_over_floor, round(cb_over_tcpa_mult * t, 2))
    cb_bleed_low_cpc_clicks = max(15, int(fail_test_clicks * 0.7))
    cb_bleed_low_cpc_spend = max(8.0, round(1.0 * t, 2))
    cb_bleed_upward_0ord_spend_7d = max(10.0, round(1.2 * t, 2))
    cb_bleed_upward_over_acos_spend_7d = max(12.0, round(1.2 * t, 2))

    # Item #4: Physical conflict exact-probe failure thresholds
    conf_probe_min_clicks = int(_safe_float(c.get("conflict_probe_min_clicks"), 3))
    conf_fail_clicks_base = int(_safe_float(c.get("conflict_fail_clicks"), 12))
    conflict_fail_clicks = max(conf_fail_clicks_base, int(round(fail_test_clicks * 0.5)))
    conflict_fail_spend = max(
        _safe_float(c.get("conflict_fail_spend_floor"), 10.0),
        round(_safe_float(c.get("conflict_fail_spend_mult"), 1.2) * t, 2),
    )

    # Minimum spend before non-P0 over-ACOS actions or N-gram phrase negatives
    min_action_spend = max(5.0, round(0.8 * t, 2))
    min_over_acos_spend_30d = max(8.0, round(1.0 * t, 2))
    ngram_bleed_spend = max(10.0, round(1.5 * t, 2))
    ngram_bleed_clicks = max(8, min(fail_test_clicks, int(math.ceil(1.5 / cvr_b))))
    off_amazon_bleed_spend = max(15.0, round(1.0 * t, 2))
    hero_proven_spend = max(10.0, round(1.0 * t, 2))

    return {
        "tcpa": round(t, 2),
        "cvr_base_pct": round(cvr_b * 100.0, 2),
        "cvr_base_ratio": round(cvr_b, 4),
        "cvr_prior_k": float(c.get("cvr_prior_k", 20.0)),
        "fail_test_clicks": fail_test_clicks,
        "fail_test_spend": fail_test_spend,
        "active_bleed_spend_7d": active_bleed_spend_7d,
        "activity_spend_3d": activity_spend_3d,
        "severe_bleed_spend": severe_bleed_spend,
        "cb_bleed_spend_7d": cb_bleed_spend_7d,
        "cb_bleed_spend_3d": cb_bleed_spend_3d,
        "cb_bleed_over_acos_spend_7d": cb_bleed_over_acos_spend_7d,
        "cb_bleed_over_acos_mult": round(cb_over_acos_mult, 2),
        "cb_bleed_cpc_spike_pct": round(cb_cpc_spike_pct, 1),
        "cb_bleed_upward_abort_days": cb_upward_abort_days,
        "min_attribution_hold_days": min_attr_hold_days,
        "cb_bleed_low_cpc_clicks": cb_bleed_low_cpc_clicks,
        "cb_bleed_low_cpc_spend": cb_bleed_low_cpc_spend,
        "cb_bleed_upward_0ord_spend_7d": cb_bleed_upward_0ord_spend_7d,
        "cb_bleed_upward_over_acos_spend_7d": cb_bleed_upward_over_acos_spend_7d,
        "conflict_probe_min_clicks": conf_probe_min_clicks,
        "conflict_fail_clicks": conflict_fail_clicks,
        "conflict_fail_spend": conflict_fail_spend,
        "min_action_spend": min_action_spend,
        "min_over_acos_spend_30d": min_over_acos_spend_30d,
        "ngram_bleed_spend": ngram_bleed_spend,
        "ngram_bleed_clicks": ngram_bleed_clicks,
        "off_amazon_bleed_spend": off_amazon_bleed_spend,
        "hero_proven_spend": hero_proven_spend,
    }


def calc_placement_step(current_pct: float, goal_pct: float, max_up_pp: int = 30) -> tuple[int, str]:
    """Enforce §5.2 unified placement step-size caps and generate multi-period planned_path.

    - Downward: max step = current * 0.70 (rounded to 5pp, guaranteeing effective bid drop <= 30%).
      e.g. 250 -> 175 -> 120 -> 85 -> 60.
    - Upward: max step = +30pp per cycle.
    Returns (next_step_pct, planned_path_str).
    """
    cur = int(round(max(0.0, float(current_pct))))
    goal = int(round(max(0.0, float(goal_pct))))
    if cur == goal:
        return cur, ""

    path = [cur]
    val = cur
    guard = 0
    if goal < cur:
        while val > goal and guard < 12:
            guard += 1
            nxt = int(round((val * 0.70) / 5.0) * 5)
            if nxt >= val:
                nxt = max(goal, val - 5)
            nxt = max(goal, nxt)
            # Snap last small tail <= 5pp directly to goal if effective drop stays <= 30%
            if nxt > goal and (nxt - goal) <= 5 and (100.0 + goal) / (100.0 + val) >= 0.70:
                nxt = goal
            path.append(nxt)
            val = nxt
    else:
        while val < goal and guard < 12:
            guard += 1
            nxt = min(goal, val + max_up_pp)
            path.append(nxt)
            val = nxt

    next_step = path[1] if len(path) >= 2 else goal
    planned_path = " → ".join(f"{x}%" for x in path) if len(path) > 2 else ""
    return next_step, planned_path


_NON_SP_NAME_RE = re.compile(r"(?:^|[-_\s])(?:SBV|SB|SD|HSA)(?:[-_\s]|$)", re.I)
_NON_EXACT_NAME_CONFLICT_TOKENS = (
    "broad", "广泛", "phrase", "词组", "auto", "自动",
    "asin", "竞品", "target", "同类", "关联", "substitute", "research",
)


def is_non_sp_campaign(camp_obj: dict | None, camp_name: str = "") -> bool:
    """Authoritative detector for SB / SBV / SD / HSA campaigns (14d attribution, non-SP)."""
    c = camp_obj or {}
    st = str(c.get("sponsored") or c.get("sponsored_type") or "").strip().lower()
    at = str(c.get("ads_type") or c.get("ad_type") or c.get("campaign_type") or c.get("ad_sponsored_type") or "").strip().lower()
    if st in ("hsa", "sb", "sbv", "sd", "sb2"):
        return True
    if at.startswith(("sb", "hsa", "sd")):
        return True
    if st == "sp" or at == "sp":
        return False
    cn = str(camp_name or c.get("name") or c.get("campaign_name") or "").strip()
    if cn and (
        _NON_SP_NAME_RE.search(cn)
        or any(tok in cn for tok in ("品牌视频", "品牌推广", "展示推广"))
    ):
        return True
    return False


def _norm_kw_match_type(raw_mt: Any) -> str:
    s = str(raw_mt or "").strip().lower()
    if s in ("exact", "精确", "精准"):
        return "exact"
    if s in ("phrase", "词组"):
        return "phrase"
    if s in ("broad", "广泛"):
        return "broad"
    return s


def _row_matches_campaign(row: dict, camp_id: str, camp_name: str, camp_name_low: str) -> bool:
    if camp_id and camp_id not in ("0", "None"):
        rid = str(row.get("campaign_id") or "").strip()
        if rid and rid not in ("0", "None"):
            return rid == camp_id
    rcn = str(row.get("campaign_name") or row.get("campaign") or "").strip()
    if not rcn:
        return False
    return rcn == camp_name or rcn.lower() == camp_name_low


def _classify_sp_exact_from_slices(
    camp_obj: dict | None,
    camp_kws: list[dict],
    camp_targets: list[dict],
    *,
    exact_ratio_threshold: float = 0.80,
) -> dict[str, Any]:
    thr = max(0.50, min(1.0, float(exact_ratio_threshold)))
    c = camp_obj or {}
    cname = str(c.get("name") or c.get("campaign_name") or "").strip()
    cname_low = cname.lower()
    targeting = str(c.get("targeting") or c.get("targeting_type") or "").strip().lower()

    if is_non_sp_campaign(c, cname):
        return {
            "campaign": cname,
            "is_exact_campaign": False,
            "is_pure_exact": False,
            "is_sp": False,
            "exact_ratio": 0.0,
            "enabled_kw_count": 0,
            "enabled_exact_count": 0,
            "paused_kw_count": 0,
            "enabled_target_count": 0,
            "basis": "NON_SP_CAMPAIGN",
        }

    en_kws: list[tuple[str, dict]] = []
    pa_kws: list[tuple[str, dict]] = []
    for k in camp_kws:
        if not isinstance(k, dict):
            continue
        kt = strip_invisible_unicode(k.get("keyword_text") or k.get("targeting_text") or k.get("text") or "").strip()
        if not kt or kt.lower() in ("total", "汇总", "合计"):
            continue
        mt = _norm_kw_match_type(k.get("match_type") or k.get("match"))
        if mt not in ("exact", "phrase", "broad"):
            continue
        st_k = str(k.get("state") or "enabled").strip().lower()
        if st_k == "enabled":
            en_kws.append((mt, k))
        elif st_k == "paused":
            pa_kws.append((mt, k))

    en_targets = [
        t for t in camp_targets
        if isinstance(t, dict)
        and str(t.get("state") or "enabled").strip().lower() == "enabled"
        and str(t.get("targeting_text") or t.get("expression") or t.get("keyword_text") or "").strip().lower() not in ("", "total", "汇总", "合计")
    ]

    # Hard exclude AUTO campaigns
    if targeting == "auto" or (
        not targeting
        and not en_kws
        and ("自动" in cname or bool(re.search(r"(?:^|[-_\s])auto(?:[-_\s]|$)", cname_low)))
    ):
        return {
            "campaign": cname,
            "is_exact_campaign": False,
            "is_pure_exact": False,
            "is_sp": True,
            "exact_ratio": 0.0,
            "enabled_kw_count": len(en_kws),
            "enabled_exact_count": sum(1 for mt, _ in en_kws if mt == "exact"),
            "paused_kw_count": len(pa_kws),
            "enabled_target_count": len(en_targets),
            "basis": "AUTO_CAMPAIGN",
        }

    # Hard exclude pure Product/Category targeting campaigns
    if (en_targets and not en_kws) or targeting in ("targets", "targeting"):
        return {
            "campaign": cname,
            "is_exact_campaign": False,
            "is_pure_exact": False,
            "is_sp": True,
            "exact_ratio": 0.0,
            "enabled_kw_count": len(en_kws),
            "enabled_exact_count": sum(1 for mt, _ in en_kws if mt == "exact"),
            "paused_kw_count": len(pa_kws),
            "enabled_target_count": len(en_targets),
            "basis": "PRODUCT_TARGETING_CAMPAIGN",
        }

    # Primary structural authority: count ENABLED keywords (+ enabled non-auto targets in mixed campaigns);
    # NEVER overridden by campaign name!
    if en_kws:
        ex_cnt = sum(1 for mt, _ in en_kws if mt == "exact")
        total_enabled_entities = len(en_kws) + len(en_targets)
        ratio = round(ex_cnt / total_enabled_entities, 4)
        is_ex = ratio >= thr
        return {
            "campaign": cname,
            "is_exact_campaign": is_ex,
            "is_pure_exact": (ex_cnt == len(en_kws) and len(en_targets) == 0),
            "is_sp": True,
            "exact_ratio": ratio,
            "enabled_kw_count": len(en_kws),
            "enabled_exact_count": ex_cnt,
            "paused_kw_count": len(pa_kws),
            "enabled_target_count": len(en_targets),
            "basis": "ENABLED_KW_RATIO_EXACT" if is_ex else "ENABLED_KW_RATIO_NON_EXACT",
        }

    # 0-enabled-keyword boundary fallback: paused keywords >= threshold -> empty newly created exact name fallback
    if pa_kws:
        pa_ex = sum(1 for mt, _ in pa_kws if mt == "exact")
        pa_ratio = round(pa_ex / len(pa_kws), 4)
        is_ex_pa = pa_ratio >= thr
        return {
            "campaign": cname,
            "is_exact_campaign": is_ex_pa,
            "is_pure_exact": (pa_ex == len(pa_kws)),
            "is_sp": True,
            "exact_ratio": pa_ratio,
            "enabled_kw_count": 0,
            "enabled_exact_count": 0,
            "paused_kw_count": len(pa_kws),
            "enabled_target_count": len(en_targets),
            "basis": "PAUSED_KW_RATIO_FALLBACK" if is_ex_pa else "PAUSED_KW_RATIO_NON_EXACT",
        }

    has_exact_name = ("exact" in cname_low or "prove" in cname_low or "精准" in cname)
    has_non_exact_conflict = any(tok in cname_low or tok in cname for tok in _NON_EXACT_NAME_CONFLICT_TOKENS)
    if has_exact_name and not has_non_exact_conflict:
        return {
            "campaign": cname,
            "is_exact_campaign": True,
            "is_pure_exact": False,
            "is_sp": True,
            "exact_ratio": 0.0,
            "enabled_kw_count": 0,
            "enabled_exact_count": 0,
            "paused_kw_count": 0,
            "enabled_target_count": len(en_targets),
            "basis": "EMPTY_NEW_EXACT_NAME_FALLBACK",
        }

    return {
        "campaign": cname,
        "is_exact_campaign": False,
        "is_pure_exact": False,
        "is_sp": True,
        "exact_ratio": 0.0,
        "enabled_kw_count": 0,
        "enabled_exact_count": 0,
        "paused_kw_count": 0,
        "enabled_target_count": len(en_targets),
        "basis": "NO_KEYWORDS_NON_EXACT",
    }


def classify_sp_exact_campaign(
    camp_obj: dict | None,
    kws: list[dict] | None,
    targets: list[dict] | None = None,
    *,
    exact_ratio_threshold: float = 0.80,
) -> dict[str, Any]:
    """Item #7: Authoritative SP Exact Campaign classifier.

    An SP campaign is an Exact Campaign iff >= 80% (configurable) of its ENABLED keywords are EXACT.
    Hard-excludes non-SP (SB/SBV/SD), Auto, and pure Product/Category Targeting campaigns.
    Only falls back to paused-keyword structure or exact-name heuristics when enabled_kw_count == 0.
    """
    c = camp_obj or {}
    cname = str(c.get("name") or c.get("campaign_name") or "").strip()
    cid = str(c.get("id") or c.get("campaign_id") or "").strip()
    cname_low = cname.lower()
    camp_kws = [k for k in (kws or []) if isinstance(k, dict) and _row_matches_campaign(k, cid, cname, cname_low)]
    camp_targets = [t for t in (targets or []) if isinstance(t, dict) and _row_matches_campaign(t, cid, cname, cname_low)]
    return _classify_sp_exact_from_slices(
        c, camp_kws, camp_targets, exact_ratio_threshold=exact_ratio_threshold
    )


def build_exact_campaign_index(
    camps: list[dict] | None,
    kws: list[dict] | None,
    targets: list[dict] | None = None,
    *,
    exact_ratio_threshold: float = 0.80,
) -> dict[str, dict[str, Any]]:
    """Pre-index authoritative SP Exact Campaign classifications for all campaigns in O(N+M)."""
    kws_by_id: dict[str, list[dict]] = defaultdict(list)
    kws_by_name_low: dict[str, list[dict]] = defaultdict(list)
    for k in (kws or []):
        if not isinstance(k, dict):
            continue
        kid_c = str(k.get("campaign_id") or "").strip()
        kcn = str(k.get("campaign_name") or k.get("campaign") or "").strip().lower()
        if kid_c and kid_c not in ("0", "None"):
            kws_by_id[kid_c].append(k)
        if kcn:
            kws_by_name_low[kcn].append(k)

    tgs_by_id: dict[str, list[dict]] = defaultdict(list)
    tgs_by_name_low: dict[str, list[dict]] = defaultdict(list)
    for t in (targets or []):
        if not isinstance(t, dict):
            continue
        tid_c = str(t.get("campaign_id") or "").strip()
        tcn = str(t.get("campaign_name") or t.get("campaign") or "").strip().lower()
        if tid_c and tid_c not in ("0", "None"):
            tgs_by_id[tid_c].append(t)
        if tcn:
            tgs_by_name_low[tcn].append(t)

    out: dict[str, dict[str, Any]] = {}
    for c in (camps or []):
        if not isinstance(c, dict):
            continue
        cname = str(c.get("name") or c.get("campaign_name") or "").strip()
        if not cname:
            continue
        cid = str(c.get("id") or c.get("campaign_id") or "").strip()
        cname_low = cname.lower()
        c_kws = kws_by_id.get(cid) if (cid and cid not in ("0", "None") and cid in kws_by_id) else kws_by_name_low.get(cname_low, [])
        c_tgs = tgs_by_id.get(cid) if (cid and cid not in ("0", "None") and cid in tgs_by_id) else tgs_by_name_low.get(cname_low, [])
        out[cname] = _classify_sp_exact_from_slices(
            c, c_kws, c_tgs, exact_ratio_threshold=exact_ratio_threshold
        )
    return out


def lookup_exact_campaign_info(
    camp_name: str,
    exact_index: dict[str, dict[str, Any]] | None,
) -> dict[str, Any] | None:
    """Case-tolerant lookup into `build_exact_campaign_index` output."""
    if not camp_name or not isinstance(exact_index, dict):
        return None
    direct = exact_index.get(camp_name)
    if direct is not None:
        return direct
    cl = camp_name.strip().lower()
    for k, v in exact_index.items():
        if str(k).strip().lower() == cl:
            return v
    return None


def is_dedicated_hero_campaign(
    camp_name: str,
    kws: list[dict],
    battlecard_terms: set[str] | None = None,
    *,
    camp_obj: dict | None = None,
    exact_ratio_threshold: float = 0.80,
) -> bool:
    """§5.5 & Item #7: Placement modifiers are campaign-level. A single-keyword TOS strategy is ONLY valid
    when the keyword sits in a dedicated SP exact campaign (exact_ratio >= threshold and 1 <= enabled_kws <= 3,
    or <= 5 battlecard exact keywords). Strictly excludes non-SP campaigns and enforces structure over name."""
    cn = (camp_name or "").strip()
    if not cn:
        return False
    if is_non_sp_campaign(camp_obj, cn):
        return False
    if camp_obj and str(camp_obj.get("targeting") or camp_obj.get("targeting_type") or "").strip().lower() == "auto":
        return False
    cn_low = cn.lower()
    enabled_kws = [
        k for k in (kws or [])
        if isinstance(k, dict)
        and str(k.get("campaign_name") or k.get("campaign") or "").strip().lower() == cn_low
        and str(k.get("state") or "enabled").strip().lower() == "enabled"
        and _norm_kw_match_type(k.get("match_type") or k.get("match")) in ("exact", "phrase", "broad")
    ]
    if not enabled_kws:
        return False
    exact_cnt = sum(1 for k in enabled_kws if _norm_kw_match_type(k.get("match_type") or k.get("match")) == "exact")
    thr = max(0.50, min(1.0, float(exact_ratio_threshold)))
    exact_ratio = exact_cnt / len(enabled_kws)
    if exact_ratio < thr:
        return False
    if 1 <= len(enabled_kws) <= 3:
        return True
    if battlecard_terms and len(enabled_kws) <= 5:
        kw_texts = {
            strip_invisible_unicode(k.get("keyword_text") or k.get("targeting_text") or "").strip().lower()
            for k in enabled_kws
        }
        kw_texts.discard("")
        if kw_texts and kw_texts.issubset(battlecard_terms):
            return True
    return False


def resolve_own_price_band(
    profile: dict | None = None,
    financial_prof: dict | None = None,
) -> tuple[float, float]:
    """Derive (own_price_low, own_price_high) from realized financial ASP and listing price."""
    cands: list[float] = []
    if isinstance(financial_prof, dict):
        fp = _safe_float(financial_prof.get("avg_price"))
        if fp > 0.0:
            cands.append(fp)
    if isinstance(profile, dict):
        lp = _safe_float(profile.get("price") or profile.get("listing_price"))
        if lp > 0.0:
            cands.append(lp)
    if not cands:
        return 0.0, 0.0
    return round(min(cands), 2), round(max(cands), 2)


def _is_non_sp_row(row: dict | None, camp_obj: dict | None = None) -> bool:
    """Return True when a search_terms/keywords row belongs to SB/SBV/HSA/SD (no direct/indirect split)."""
    st = str((row or {}).get("sponsored_type") or (camp_obj or {}).get("sponsored") or (camp_obj or {}).get("sponsored_type") or "").strip().lower()
    if st in ("sb", "sbv", "hsa", "sd"):
        return True
    ast = str((row or {}).get("ad_sponsored_type") or "").strip().lower()
    if ast.startswith(("sb", "sd", "hsa")):
        return True
    if st == "sp":
        return False
    cn_u = str((row or {}).get("campaign_name") or (camp_obj or {}).get("name") or "").upper()
    return any(tok in cn_u for tok in ("-SBV", "-SB", " SBV", " SB ", "-SD", " SD ", "品牌视频", "品牌推广", "展示推广"))


def build_portfolio_query_attribution(
    search_terms: list[dict] | None,
    camps: list[dict] | None = None,
) -> dict[str, dict[str, Any]]:
    """Aggregate portfolio-wide SP direct/indirect and SB/SBV attribution stats per lowercase search query."""
    camp_lu = {
        str(c.get("name") or c.get("campaign_name") or "").strip(): c
        for c in (camps or [])
        if isinstance(c, dict) and (c.get("name") or c.get("campaign_name"))
    }
    out: dict[str, dict[str, Any]] = {}
    for r in (search_terms or []):
        if not isinstance(r, dict):
            continue
        q = strip_invisible_unicode(r.get("query") or "").strip().lower()
        if not q:
            continue
        cn = str(r.get("campaign_name") or "").strip()
        c_obj = camp_lu.get(cn) or {}
        is_non_sp = _is_non_sp_row(r, c_obj)
        is_shared = bool(c_obj.get("is_shared_multi_asin_campaign"))

        sp_v = _safe_float(r.get("spends") or r.get("spend") or r.get("cost"))
        sl_v = _safe_float(r.get("sales"))
        od_v = int(_safe_float(r.get("orders")))
        ck_v = int(_safe_float(r.get("clicks")))
        au_v = int(_safe_float(r.get("ad_units")))
        di_v = int(_safe_float(r.get("direct_orders")))
        in_v = int(_safe_float(r.get("indirect_orders")))
        dsl_v = _safe_float(r.get("direct_sales"))
        isl_v = _safe_float(r.get("indirect_sales"))

        slot = out.get(q)
        if slot is None:
            slot = {
                "sp_rows": 0, "sp_spend": 0.0, "sp_sales": 0.0, "sp_orders": 0, "sp_clicks": 0,
                "sp_direct_orders": 0, "sp_indirect_orders": 0,
                "sp_direct_sales": 0.0, "sp_indirect_sales": 0.0,
                "sp_has_split": False,
                "sb_rows": 0, "sb_spend": 0.0, "sb_sales": 0.0, "sb_orders": 0, "sb_clicks": 0,
                "sb_units": 0, "sb_shared_rows": 0, "sb_non_shared_rows": 0,
                "total_orders": 0, "total_spend": 0.0, "total_sales": 0.0, "total_clicks": 0,
            }
            out[q] = slot

        slot["total_orders"] += od_v
        slot["total_spend"] += sp_v
        slot["total_sales"] += sl_v
        slot["total_clicks"] += ck_v
        if is_non_sp:
            slot["sb_rows"] += 1
            slot["sb_spend"] += sp_v
            slot["sb_sales"] += sl_v
            slot["sb_orders"] += od_v
            slot["sb_clicks"] += ck_v
            slot["sb_units"] += au_v
            if is_shared:
                slot["sb_shared_rows"] += 1
            else:
                slot["sb_non_shared_rows"] += 1
        else:
            slot["sp_rows"] += 1
            slot["sp_spend"] += sp_v
            slot["sp_sales"] += sl_v
            slot["sp_orders"] += od_v
            slot["sp_clicks"] += ck_v
            slot["sp_direct_orders"] += di_v
            slot["sp_indirect_orders"] += in_v
            slot["sp_direct_sales"] += dsl_v
            slot["sp_indirect_sales"] += isl_v
            if di_v + in_v > 0:
                slot["sp_has_split"] = True

    for slot in out.values():
        slot["sb_all_shared"] = bool(slot["sb_rows"] > 0 and slot["sb_non_shared_rows"] == 0)
    return out


STD_INDIRECT_HALO_ADVICE = (
    "①严禁提高本链接下该词竞价/TOS/预算权重（防拉低本品直接CVR污染链接相关性）；"
    "②按本品直接单(direct_orders/direct_sales/direct_acos)重算真实投产与保本竞价；"
    "③核查实际成交SKU，将该词迁移至实际出单ASIN广告组合，本链接泛流仓控价/隔离"
)


def _is_aov_outside_price_band(
    unit_aov: float,
    own_price_low: float,
    own_price_high: float,
    *,
    low_mult: float = 0.72,
    high_mult: float = 1.28,
    allow_multi_unit: bool = True,
) -> bool:
    """Return True iff unit_aov deviates materially outside [own_price_low, own_price_high].

    When `allow_multi_unit=True` (unsplit SB/SBV total AOV), excludes clean 2x~4x multi-unit
    purchases of THIS ASIN. For SP `indirect_aov` (already confirmed non-this-ASIN orders),
    pass `allow_multi_unit=False` so higher-priced cross-SKU items (e.g. $65~$120 vs $30 own)
    are not masked as multi-unit self purchases.
    """
    if unit_aov <= 0.0 or own_price_low <= 0.0 or own_price_high <= 0.0:
        return False
    if unit_aov < own_price_low * low_mult:
        return True
    if unit_aov > own_price_high * high_mult:
        if not allow_multi_unit:
            return True
        is_multi_unit_self = any(
            (own_price_low * 0.85 * k) <= unit_aov <= (own_price_high * 1.12 * k)
            for k in (2, 3, 4)
        )
        if not is_multi_unit_self:
            return True
    return False


def classify_attribution_halo(
    *,
    orders: int,
    direct_orders: int = 0,
    indirect_orders: int = 0,
    sales: float = 0.0,
    direct_sales: float = 0.0,
    indirect_sales: float = 0.0,
    ad_units: int = 0,
    is_non_sp: bool = False,
    is_shared_multi_asin: bool = False,
    port_attr: dict[str, Any] | None = None,
    own_price_low: float = 0.0,
    own_price_high: float = 0.0,
    spend: float = 0.0,
    eval_target_acos: float = 25.0,
    is_strong_relevance: bool = True,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Classify whether search-term / keyword conversions are genuine direct conversions for THIS ASIN
    or a same-store cross-SKU / brand-halo indirect attribution trap (v2.2.7 + Item #6 mixed-indirect upgrade).

    Preserves 100% of existing return keys and adds:
    - `block_weight_boost`: True when raising bid/TOS/budget/Tier-2 sprint would pollute THIS ASIN's relevance
    - `recalc_by_direct`: True when break-even bid & cut exemptions MUST recompute strictly from direct metrics
    - `is_cross_sku_price_mismatch`: True when indirect_aov deviates outside THIS ASIN's price band
    - `indirect_aov`, `indirect_share_pct`, `direct_acos`, `operational_advice`
    """
    od = int(orders or 0)
    di = int(direct_orders or 0)
    ind = int(indirect_orders or 0)
    sl = float(sales or 0.0)
    dsl = float(direct_sales or 0.0)
    isl = float(indirect_sales or 0.0)
    sp_v = max(0.0, float(spend or 0.0))
    au = int(ad_units or 0)
    pa = port_attr if isinstance(port_attr, dict) else {}
    sp_dir_port = int(pa.get("sp_direct_orders") or 0)
    sp_ind_port = int(pa.get("sp_indirect_orders") or 0)
    sp_clk_port = int(pa.get("sp_clicks") or 0)
    aov = round(sl / od, 2) if (od > 0 and sl > 0.0) else 0.0
    has_sp_split = (not is_non_sp) and ((di + ind) > 0)

    rc = cfg if isinstance(cfg, dict) else DEFAULT_RULE_CONFIG
    trap_share_pct = _safe_float(rc.get("indirect_trap_share_pct"), 50.0)
    watch_share_pct = _safe_float(rc.get("indirect_watch_share_pct"), 35.0)
    t_acos = max(1.0, _safe_float(eval_target_acos, 25.0))

    tot_split = di + ind
    ind_share_pct = round((ind / tot_split) * 100.0, 1) if tot_split > 0 else 0.0
    eff_ind_sales = isl if isl > 0.0 else (sl if (di == 0 and ind > 0 and sl > 0.0) else (max(0.0, round(sl - dsl, 2)) if (dsl > 0.0 and sl > dsl) else 0.0))
    indirect_aov = round(eff_ind_sales / ind, 2) if (ind > 0 and eff_ind_sales > 0.0) else 0.0
    is_cross_sku_mismatch = (
        _is_aov_outside_price_band(
            indirect_aov, own_price_low, own_price_high,
            low_mult=0.72, high_mult=1.35, allow_multi_unit=False,
        )
        if (has_sp_split and ind > 0 and indirect_aov > 0.0)
        else False
    )

    # 1. Explicit SP direct/indirect split
    if has_sp_split:
        eff_dir_sales_sp = (
            dsl
            if dsl > 0.0
            else (
                sl
                if ind == 0
                else (
                    max(0.0, round(sl - eff_ind_sales, 2))
                    if (eff_ind_sales > 0.0 and sl >= eff_ind_sales)
                    else round(sl * di / max(1, tot_split), 2)
                )
            )
        )
        direct_acos_sp = (
            round((sp_v / eff_dir_sales_sp) * 100.0, 1)
            if (sp_v > 0.0 and eff_dir_sales_sp > 0.0)
            else (999.0 if (sp_v > 0.0 and di == 0) else 0.0)
        )
        if di == 0 and ind > 0:
            return {
                "status": "PURE_INDIRECT_SP_HALO",
                "block_positive_harvest": True,
                "block_weight_boost": True,
                "recalc_by_direct": True,
                "is_pure_indirect": True,
                "is_sb_halo_suspect": False,
                "is_cross_sku_price_mismatch": is_cross_sku_mismatch,
                "has_sp_split": True,
                "effective_direct_orders": 0,
                "effective_direct_sales": 0.0,
                "aov": aov,
                "indirect_aov": indirect_aov,
                "indirect_share_pct": 100.0,
                "direct_acos": direct_acos_sp,
                "operational_advice": STD_INDIRECT_HALO_ADVICE,
                "reason": (
                    f"SP底层归因证实 direct_orders=0 / indirect_orders={ind}"
                    f"（间接销额 ${float(eff_ind_sales or sl):.2f}，100%跨品/品牌光环间接单，本品实际0直接单）"
                ),
            }

        # Item #6: Mixed direct+indirect high-ratio trap detection (di >= 1 and ind >= 1)
        direct_acos_poor = bool(sp_v > 0.0 and (eff_dir_sales_sp <= 0.0 or direct_acos_sp > t_acos * 1.35))
        high_ind_non_core = bool((not is_strong_relevance) and ind_share_pct >= max(60.0, trap_share_pct))
        if tot_split >= 2 and ind_share_pct >= trap_share_pct and (direct_acos_poor or is_cross_sku_mismatch or high_ind_non_core):
            direct_self_ok = bool(di >= 2 and (sp_v <= 0.0 or (eff_dir_sales_sp > 0.0 and direct_acos_sp <= t_acos * 1.10)))
            trig_bits: list[str] = [f"间接单占比{ind_share_pct:.0f}%({ind}/{tot_split}单≥{trap_share_pct:.0f}%)"]
            if direct_acos_poor:
                d_ac_lbl = f"{direct_acos_sp:.1f}%" if eff_dir_sales_sp > 0 else "--(0直接销额)"
                trig_bits.append(f"直接ACOS={d_ac_lbl}>{t_acos * 1.35:.1f}%")
            if is_cross_sku_mismatch:
                p_band = f"${own_price_low:.2f}" if abs(own_price_low - own_price_high) < 0.01 else f"${own_price_low:.2f}~${own_price_high:.2f}"
                trig_bits.append(f"间接单AOV=${indirect_aov:.2f}显著偏离本品价格带({p_band})，高度疑似同店跨品类成交")
            if high_ind_non_core:
                trig_bits.append("非本品核心强相关词且间接占比≥60%")
            return {
                "status": "HIGH_INDIRECT_DOMINATED",
                "block_positive_harvest": not direct_self_ok,
                "block_weight_boost": True,
                "recalc_by_direct": True,
                "is_pure_indirect": False,
                "is_sb_halo_suspect": False,
                "is_cross_sku_price_mismatch": is_cross_sku_mismatch,
                "has_sp_split": True,
                "effective_direct_orders": di,
                "effective_direct_sales": eff_dir_sales_sp,
                "aov": aov,
                "indirect_aov": indirect_aov,
                "indirect_share_pct": ind_share_pct,
                "direct_acos": direct_acos_sp,
                "operational_advice": STD_INDIRECT_HALO_ADVICE,
                "reason": "高比例间接出单陷阱（" + "；".join(trig_bits) + "）",
            }

        if tot_split >= 2 and ind_share_pct >= watch_share_pct:
            return {
                "status": "MIXED_INDIRECT_WATCH",
                "block_positive_harvest": False,
                "block_weight_boost": False,
                "recalc_by_direct": False,
                "is_pure_indirect": False,
                "is_sb_halo_suspect": False,
                "is_cross_sku_price_mismatch": is_cross_sku_mismatch,
                "has_sp_split": True,
                "effective_direct_orders": di,
                "effective_direct_sales": eff_dir_sales_sp,
                "aov": aov,
                "indirect_aov": indirect_aov,
                "indirect_share_pct": ind_share_pct,
                "direct_acos": direct_acos_sp,
                "operational_advice": "间接单占比较高但本品直接投产健康（疑似同父体变体互带），持续监测直接ACOS与实际成交SKU分布",
                "reason": f"混合间接单观测(direct_orders={di}, indirect_orders={ind}, 间接占比{ind_share_pct:.0f}%)",
            }

        return {
            "status": "DIRECT_VERIFIED",
            "block_positive_harvest": False,
            "block_weight_boost": False,
            "recalc_by_direct": False,
            "is_pure_indirect": False,
            "is_sb_halo_suspect": False,
            "is_cross_sku_price_mismatch": is_cross_sku_mismatch,
            "has_sp_split": True,
            "effective_direct_orders": di,
            "effective_direct_sales": eff_dir_sales_sp,
            "aov": aov,
            "indirect_aov": indirect_aov,
            "indirect_share_pct": ind_share_pct,
            "direct_acos": direct_acos_sp,
            "operational_advice": "",
            "reason": f"SP直接出单验证(direct_orders={di}, indirect_orders={ind})",
        }

    # 2. Non-SP (SB/SBV/HSA) rows with orders (API does not split direct vs indirect)
    if is_non_sp and od > 0:
        if sp_dir_port >= 1:
            return {
                "status": "UNSPLIT_OK",
                "block_positive_harvest": False,
                "block_weight_boost": False,
                "recalc_by_direct": False,
                "is_pure_indirect": False,
                "is_sb_halo_suspect": False,
                "is_cross_sku_price_mismatch": False,
                "has_sp_split": False,
                "effective_direct_orders": od,
                "effective_direct_sales": sl,
                "aov": aov,
                "indirect_aov": 0.0,
                "indirect_share_pct": 0.0,
                "direct_acos": round((sp_v / sl) * 100.0, 1) if (sp_v > 0.0 and sl > 0.0) else 0.0,
                "operational_advice": "",
                "reason": f"SB/SBV出单({od}单)且同词在SP已有本品直接单({sp_dir_port}单)交叉印证",
            }
        suspect_reasons: list[str] = []
        sb_price_mismatch = False
        if sp_ind_port >= 1:
            suspect_reasons.append(f"同词在SP仅产生间接单(SP直接单=0, 间接单={sp_ind_port}, {sp_clk_port}点击)")
        elif sp_clk_port >= 10:
            suspect_reasons.append(f"同词在SP已获{sp_clk_port}点击但本品0直接单")
        if is_shared_multi_asin:
            suspect_reasons.append("来源SB/SBV属多ASIN共享品牌活动，无法证实本品直接成交")
        if own_price_low > 0.0 and own_price_high > 0.0 and sl > 0.0:
            single_unit_price = round(sl / au, 2) if (au >= od and au > 0) else aov
            too_low = aov < (own_price_low * 0.68)
            is_multi_unit_self = (au < od) and any(
                (own_price_low * 0.82 * k) <= aov <= (own_price_high * 1.15 * k)
                for k in (2, 3, 4)
            )
            too_high = (single_unit_price > (own_price_high * 1.22)) and (not is_multi_unit_self)
            if too_low or too_high:
                sb_price_mismatch = True
                p_band = f"${own_price_low:.2f}" if abs(own_price_low - own_price_high) < 0.01 else f"${own_price_low:.2f}~${own_price_high:.2f}"
                suspect_reasons.append(
                    f"SB/SBV折合客单价${single_unit_price:.2f}(AOV=${aov:.2f})显著偏离本品价格带({p_band})"
                )
        if suspect_reasons:
            return {
                "status": "SB_CROSS_SKU_HALO_SUSPECT",
                "block_positive_harvest": True,
                "block_weight_boost": True,
                "recalc_by_direct": True,
                "is_pure_indirect": False,
                "is_sb_halo_suspect": True,
                "is_cross_sku_price_mismatch": sb_price_mismatch,
                "has_sp_split": False,
                "effective_direct_orders": 0,
                "effective_direct_sales": 0.0,
                "aov": aov,
                "indirect_aov": aov,
                "indirect_share_pct": 100.0,
                "direct_acos": 999.0 if sp_v > 0.0 else 0.0,
                "operational_advice": STD_INDIRECT_HALO_ADVICE,
                "reason": "SB/SBV跨品光环疑似（报表不拆直接/间接单：" + "；".join(suspect_reasons) + "）",
            }
        return {
            "status": "UNSPLIT_OK",
            "block_positive_harvest": False,
            "block_weight_boost": False,
            "recalc_by_direct": False,
            "is_pure_indirect": False,
            "is_sb_halo_suspect": False,
            "is_cross_sku_price_mismatch": False,
            "has_sp_split": False,
            "effective_direct_orders": od,
            "effective_direct_sales": sl,
            "aov": aov,
            "indirect_aov": 0.0,
            "indirect_share_pct": 0.0,
            "direct_acos": round((sp_v / sl) * 100.0, 1) if (sp_v > 0.0 and sl > 0.0) else 0.0,
            "operational_advice": "",
            "reason": "",
        }

    # 3. Zero-order row, check if portfolio SP already proved this query is a pure-indirect halo trap
    if od == 0:
        if sp_dir_port == 0 and sp_ind_port >= 1:
            return {
                "status": "PORTFOLIO_INDIRECT_HALO",
                "block_positive_harvest": True,
                "block_weight_boost": True,
                "recalc_by_direct": True,
                "is_pure_indirect": True,
                "is_sb_halo_suspect": False,
                "is_cross_sku_price_mismatch": False,
                "has_sp_split": bool(pa.get("sp_has_split")),
                "effective_direct_orders": 0,
                "effective_direct_sales": 0.0,
                "aov": 0.0,
                "indirect_aov": 0.0,
                "indirect_share_pct": 100.0,
                "direct_acos": 999.0 if sp_v > 0.0 else 0.0,
                "operational_advice": STD_INDIRECT_HALO_ADVICE,
                "reason": f"全组合SP证实该词仅产生跨品间接单(SP直接单=0, 间接单={sp_ind_port})",
            }
        return {
            "status": "NO_ORDERS",
            "block_positive_harvest": False,
            "block_weight_boost": False,
            "recalc_by_direct": False,
            "is_pure_indirect": False,
            "is_sb_halo_suspect": False,
            "is_cross_sku_price_mismatch": False,
            "has_sp_split": False,
            "effective_direct_orders": 0,
            "effective_direct_sales": 0.0,
            "aov": 0.0,
            "indirect_aov": 0.0,
            "indirect_share_pct": 0.0,
            "direct_acos": 0.0,
            "operational_advice": "",
            "reason": "",
        }

    # 4. Legacy SP bundle without direct/indirect columns populated
    return {
        "status": "UNSPLIT_OK",
        "block_positive_harvest": False,
        "block_weight_boost": False,
        "recalc_by_direct": False,
        "is_pure_indirect": False,
        "is_sb_halo_suspect": False,
        "is_cross_sku_price_mismatch": False,
        "has_sp_split": False,
        "effective_direct_orders": od,
        "effective_direct_sales": sl,
        "aov": aov,
        "indirect_aov": 0.0,
        "indirect_share_pct": 0.0,
        "direct_acos": round((sp_v / sl) * 100.0, 1) if (sp_v > 0.0 and sl > 0.0) else 0.0,
        "operational_advice": "",
        "reason": "",
    }


def build_core_keyword_battlecard(
    *,
    xydc_map: dict | None,
    sr_map: dict | None,
    kws: list[dict],
    kws_7d: list[dict] | None,
    kws_14d: list[dict] | None,
    search_terms: list[dict] | None = None,
    camps: list[dict],
    profile: dict,
    rules: dict,
    entity_memory: dict | None,
    prior_expectations: dict | None,
    stage_ctx: dict[str, Any],
    scaled_thresholds: dict[str, Any],
    gen_date_str: str,
    classify_fn,
    firewall_fn,
    get_searchrank_fn,
    compute_rank_deltas_fn,
    financial_prof: dict | None = None,
) -> list[dict[str, Any]]:
    """§6.3 Core Keyword Battlecard: pick 5~15 highest-priority IS core keywords with ABA tier,
    OR/ΔOR, SP/ΔSP, 14d/7d conversion, smoothed CVR_adj, role, target OR, verify window & reconciliation."""
    camp_state = {str(c.get("name") or ""): str(c.get("state") or "enabled").lower() for c in (camps or [])}
    kw_count_by_camp: dict[str, int] = defaultdict(int)
    for k in (kws or []):
        if str(k.get("state") or "enabled").lower() == "enabled":
            kw_count_by_camp[str(k.get("campaign_name") or "")] += 1

    port_attr_bc = build_portfolio_query_attribution(search_terms, camps)
    own_p_low, own_p_high = resolve_own_price_band(profile, financial_prof)

    # Aggregate conversion performance per keyword across 14d (preferred) -> 7d -> 30d
    def _agg_kws(rows: list[dict] | None) -> dict[str, dict]:
        out: dict[str, dict] = defaultdict(lambda: {"spend": 0.0, "sales": 0.0, "direct_sales": 0.0, "indirect_sales": 0.0, "orders": 0, "direct_orders": 0, "indirect_orders": 0, "clicks": 0, "camps": set(), "enabled_camps": set()})
        for r in (rows or []):
            t = strip_invisible_unicode(r.get("keyword_text") or r.get("targeting_text") or "").strip().lower()
            if not t:
                continue
            cn = str(r.get("campaign_name") or "").strip()
            out[t]["spend"] += _safe_float(r.get("spends") or r.get("spend") or r.get("cost"))
            out[t]["sales"] += _safe_float(r.get("sales"))
            out[t]["direct_sales"] += _safe_float(r.get("direct_sales"))
            out[t]["indirect_sales"] += _safe_float(r.get("indirect_sales"))
            out[t]["orders"] += int(_safe_float(r.get("orders")))
            out[t]["direct_orders"] += int(_safe_float(r.get("direct_orders")))
            out[t]["indirect_orders"] += int(_safe_float(r.get("indirect_orders")))
            out[t]["clicks"] += int(_safe_float(r.get("clicks")))
            if cn:
                out[t]["camps"].add(cn)
                if str(r.get("state") or "enabled").lower() == "enabled" and camp_state.get(cn, "enabled") == "enabled":
                    out[t]["enabled_camps"].add(cn)
        return out

    perf_30 = _agg_kws(kws)
    perf_14 = _agg_kws(kws_14d) if kws_14d else {}
    perf_7 = _agg_kws(kws_7d)
    conv_window_lbl = "14d" if kws_14d else "7d"

    # Also aggregate converting non-ASIN search terms as fallback when portfolio relies on Auto/Broad or lacks xydc_ranks
    perf_st: dict[str, dict] = defaultdict(lambda: {"spend": 0.0, "sales": 0.0, "orders": 0, "direct_orders": 0, "indirect_orders": 0, "clicks": 0, "camps": set(), "enabled_camps": set()})
    for sr in (search_terms or []):
        q = strip_invisible_unicode(sr.get("query") or "").strip().lower()
        if not q or re.fullmatch(r"b0[0-9a-z]{8}", q):
            continue
        cn = str(sr.get("campaign_name") or "").strip()
        perf_st[q]["spend"] += _safe_float(sr.get("spends") or sr.get("spend") or sr.get("cost"))
        perf_st[q]["sales"] += _safe_float(sr.get("sales"))
        perf_st[q]["orders"] += int(_safe_float(sr.get("orders")))
        perf_st[q]["direct_orders"] += int(_safe_float(sr.get("direct_orders")))
        perf_st[q]["indirect_orders"] += int(_safe_float(sr.get("indirect_orders")))
        perf_st[q]["clicks"] += int(_safe_float(sr.get("clicks")))
        if cn:
            perf_st[q]["camps"].add(cn)
            if camp_state.get(cn, "enabled") == "enabled":
                perf_st[q]["enabled_camps"].add(cn)

    def _is_term_blocked_by_halo_bc(tl_chk: str) -> bool:
        kw_p = perf_30.get(tl_chk)
        if kw_p and kw_p.get("direct_orders", 0) >= 1:
            return False
        pa_c = port_attr_bc.get(tl_chk)
        if not pa_c:
            # Check keyword-only pure indirect
            if kw_p and kw_p.get("orders", 0) > 0 and kw_p.get("direct_orders", 0) == 0 and kw_p.get("indirect_orders", 0) > 0:
                return True
            return False
        if pa_c["sp_direct_orders"] >= 1:
            return False
        if pa_c["sp_has_split"] and pa_c["sp_indirect_orders"] > 0:
            return True
        if pa_c["sb_orders"] > 0:
            h_sb = classify_attribution_halo(
                orders=pa_c["sb_orders"],
                sales=pa_c["sb_sales"],
                ad_units=pa_c["sb_units"],
                is_non_sp=True,
                is_shared_multi_asin=pa_c["sb_all_shared"],
                port_attr=pa_c,
                own_price_low=own_p_low,
                own_price_high=own_p_high,
            )
            if h_sb["block_positive_harvest"]:
                return True
        return False

    # BUGFIX-18 (CE-14): Deduplicate xydc_map keys after stripping U+FFFC / invisible unicode so ghost rows never double-appear!
    clean_xydc_map: dict[str, dict] = {}
    for raw_k, raw_v in (xydc_map or {}).items():
        ck = strip_invisible_unicode(raw_k).strip().lower()
        if not ck or not isinstance(raw_v, dict):
            continue
        prev_v = clean_xydc_map.get(ck)
        if prev_v is None or _safe_float(raw_v.get("total_traffic")) > _safe_float(prev_v.get("total_traffic")):
            clean_xydc_map[ck] = raw_v
    xydc_map = clean_xydc_map

    prior_targets_map: dict[str, dict] = {}
    if isinstance(prior_expectations, dict):
        for item in (prior_expectations.get("core_keyword_targets") or []):
            if isinstance(item, dict) and item.get("keyword"):
                prior_targets_map[strip_invisible_unicode(item["keyword"]).strip().lower()] = item

    # Gather candidate universe from xydc_map + converting keywords + converting search terms
    cand_terms: set[str] = set()
    for t in (xydc_map or {}).keys():
        tl = str(t).strip().lower()
        if tl:
            cand_terms.add(tl)
    for t, p in perf_30.items():
        if p["orders"] >= 1 or p["spend"] >= 5.0:
            cand_terms.add(t)
    for q, ps in perf_st.items():
        if ps["orders"] >= 2 or (ps["orders"] >= 1 and ps["spend"] >= 3.0):
            cand_terms.add(q)
            if q not in perf_30:
                perf_30[q] = ps

    cvr_base = scaled_thresholds["cvr_base_ratio"]
    prior_k = scaled_thresholds["cvr_prior_k"]
    target_acos = float(stage_ctx["target_acos"])
    stage_mode = stage_ctx["stage_mode"]

    scored: list[tuple[float, dict[str, Any]]] = []
    for tl in cand_terms:
        if re.fullmatch(r"b0[0-9a-z]{8}", tl):
            continue
        fw_hit, _, _ = firewall_fn(tl, profile, rules)
        if fw_hit:
            continue
        bucket, _, is_strong = classify_fn(tl, profile, rules)
        if bucket in ("is_not", "competitor_brand", "asin") or str(bucket).startswith("is_not"):
            continue
        if _is_term_blocked_by_halo_bc(tl):
            continue

        x_info = (xydc_map or {}).get(tl) or {}
        rk = compute_rank_deltas_fn(tl, xydc_map, sr_map, entity_memory, gen_date_str)
        org_rank = rk.get("organic_rank")
        sp_rank = rk.get("sp_rank")
        aba_rank, aba_tier = get_searchrank_fn(tl, sr_map or {})
        tot_trf = _safe_float(x_info.get("total_traffic"))

        p30 = perf_30.get(tl, {"spend": 0.0, "sales": 0.0, "orders": 0, "clicks": 0, "camps": set(), "enabled_camps": set()})
        p_rec = (perf_14.get(tl) if perf_14 else perf_7.get(tl)) or {"spend": 0.0, "sales": 0.0, "orders": 0, "clicks": 0, "camps": set(), "enabled_camps": set()}

        # Must be relevant OR have real orders OR meaningful xydc traffic with strong relevance
        if not is_strong and bucket not in ("brand", "core_feature", "core_or_title") and p30["orders"] < 2:
            continue
        if p30["orders"] == 0 and p30["spend"] < 3.0 and tot_trf < 50.0 and (org_rank is None or org_rank > 50):
            continue

        # Item #6: Check mixed high-indirect dominance for battlecard scoring & role protection
        bc_cfg = stage_ctx.get("config") or DEFAULT_RULE_CONFIG
        bc_eval_acos = float(stage_ctx.get("effective_eval_acos") or target_acos)
        bc_halo = classify_attribution_halo(
            orders=int(p30.get("orders") or 0),
            direct_orders=int(p30.get("direct_orders") or 0),
            indirect_orders=int(p30.get("indirect_orders") or 0),
            sales=_safe_float(p30.get("sales")),
            direct_sales=_safe_float(p30.get("direct_sales")),
            indirect_sales=_safe_float(p30.get("indirect_sales")),
            is_non_sp=False,
            port_attr=port_attr_bc.get(tl),
            own_price_low=own_p_low,
            own_price_high=own_p_high,
            spend=_safe_float(p30.get("spend")),
            eval_target_acos=bc_eval_acos,
            is_strong_relevance=bool(is_strong),
            cfg=bc_cfg,
        )
        bc_high_indirect = bool(bc_halo.get("block_weight_boost"))
        eff_ord_30_bc = int(bc_halo["effective_direct_orders"]) if bc_high_indirect else int(p30["orders"])
        eff_ord_rec_bc = (
            int(p_rec.get("direct_orders") or 0)
            if (bc_high_indirect and (int(p_rec.get("direct_orders") or 0) + int(p_rec.get("indirect_orders") or 0)) > 0)
            else (0 if bc_high_indirect else int(p_rec["orders"]))
        )

        # Importance score (high-indirect terms scored strictly on direct orders!)
        score = 0.0
        score += min(500.0, eff_ord_30_bc * 25.0 + eff_ord_rec_bc * 35.0)
        score += min(300.0, tot_trf * 0.15)
        if aba_tier == "MEGA_HEAD":
            score += 140.0
        elif aba_tier == "CORE_HEAD":
            score += 100.0
        elif aba_tier == "MID_TAIL":
            score += 55.0
        if bucket == "brand":
            score += 90.0
        elif is_strong:
            score += 60.0
        if org_rank is not None:
            if org_rank <= 3:
                score += 80.0
            elif org_rank <= 15:
                score += 110.0  # Highest flywheel leverage!
            elif org_rank <= 45:
                score += 45.0

        enabled_camps = sorted(p30.get("enabled_camps") or [])
        primary_camp = enabled_camps[0] if enabled_camps else (sorted(p30.get("camps") or [])[0] if p30.get("camps") else "--")
        is_dedicated = bool(enabled_camps and any(kw_count_by_camp.get(c_n, 99) <= 3 for c_n in enabled_camps))

        rec_clk = p_rec["clicks"] if p_rec["clicks"] > 0 else p30["clicks"]
        rec_ord = (eff_ord_rec_bc if p_rec["clicks"] > 0 else eff_ord_30_bc) if bc_high_indirect else (p_rec["orders"] if p_rec["clicks"] > 0 else p30["orders"])
        cvr_adj = calc_smoothed_cvr(rec_ord, rec_clk, cvr_base, prior_k)
        rec_acos = (p_rec["spend"] / p_rec["sales"] * 100.0) if p_rec["sales"] > 0 else (999.0 if p_rec["spend"] > 0 else 0.0)
        acos_30 = (p30["spend"] / p30["sales"] * 100.0) if p30["sales"] > 0 else (999.0 if p30["spend"] > 0 else 0.0)

        # Role & Target OR (NEVER assign '冲刺' role to a high-indirect-dominated trap term!)
        if bucket == "brand":
            role = "防守"
            target_or = 1
        elif bc_high_indirect:
            role = "防守"
            target_or = min(15, org_rank) if org_rank is not None else 30
        elif not enabled_camps and org_rank is not None and org_rank <= 45:
            role = "补盲"
            target_or = max(1, min(15, org_rank - 5))
        elif org_rank is not None and org_rank <= 3:
            role = "守位"
            target_or = min(3, org_rank)
        elif org_rank is not None and 4 <= org_rank <= 15:
            role = "冲刺" if stage_mode != "STOP_LOSS" else "防守"
            target_or = max(1, min(3, org_rank - 3))
        elif org_rank is not None and 16 <= org_rank <= 50:
            role = "冲刺" if (stage_mode in ("LAUNCH", "GROWTH") and p30["orders"] >= 1) else "测试"
            target_or = max(5, org_rank - 10)
        else:
            role = "测试" if stage_mode in ("LAUNCH", "GROWTH") else "防守"
            target_or = 30 if stage_mode == "LAUNCH" else 45

        verify_days = 14 if role in ("冲刺", "补盲", "测试") else 7
        prior_t = prior_targets_map.get(tl)
        prior_status = "首期建档"
        if prior_t:
            pt_or = prior_t.get("target_or")
            if org_rank is not None and pt_or is not None:
                if org_rank <= int(pt_or):
                    prior_status = f"达标 (目标<=#{pt_or}, 实测#{org_rank})"
                else:
                    prior_status = f"未达标 (目标<=#{pt_or}, 实测#{org_rank})"
            else:
                prior_status = f"追踪中 (上期目标<=#{pt_or or '--'})"

        scored.append((score, {
            "keyword": tl,
            "bucket": bucket,
            "aba_rank": aba_rank,
            "aba_tier": aba_tier,
            "curr_org_rank": org_rank,
            "delta_or": rk.get("delta_or"),
            "curr_sp_rank": sp_rank,
            "delta_sp": rk.get("delta_sp"),
            "conv_window": conv_window_lbl,
            "spend_recent": round(p_rec["spend"], 2),
            "orders_recent": int(p_rec["orders"]),
            "acos_recent": round(rec_acos, 1),
            "spend_30d": round(p30["spend"], 2),
            "orders_30d": int(p30["orders"]),
            "acos_30d": round(acos_30, 1),
            "cvr_adj_pct": cvr_adj,
            "active_campaign": primary_camp,
            "is_dedicated_campaign": is_dedicated,
            "role": role,
            "target_or": target_or,
            "verify_window_days": verify_days,
            "prior_target_status": prior_status,
            "score": round(score, 1),
        }))

    scored.sort(key=lambda kv: (-kv[0], kv[1]["keyword"]))
    return [item for _, item in scored[:15]]


def build_budget_reallocation(
    *,
    camps: list[dict],
    stage_ctx: dict[str, Any],
    shrinkage_guard: bool,
    is_low_inventory: bool,
    is_stockout: bool,
    locked_campaigns: set[str],
    campaigns_with_other_levers: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """§7.5 Budget Reallocation: rank enabled campaigns by 14d/7d marginal efficiency,
    move budget from ACOS > target*1.3 & non-OOB donors to OOB & ACOS <= target recipients.
    Step caps: donor -30% (floor $10), recipient +50%.
    """
    enabled = [c for c in camps if c.get("state") == "enabled"]
    if not enabled or is_stockout:
        return [], []

    target_acos = float(stage_ctx["effective_eval_acos"])
    freeze_exp = bool(stage_ctx["permissions"]["freeze_expansion"])
    stage_mode = stage_ctx["stage_mode"]

    donors: list[dict[str, Any]] = []
    recipients: list[dict[str, Any]] = []
    report_rows: list[dict[str, Any]] = []

    for c in enabled:
        cn = str(c.get("name") or "")
        budget = _safe_float(c.get("budget"))
        if budget <= 0:
            continue
        # Prefer 14d -> 7d -> 30d marginal efficiency
        if _safe_float(c.get("spend_14d")) >= 5.0:
            eval_win, eval_sp, eval_sl, eval_od, eval_ac = (
                "14d", _safe_float(c["spend_14d"]), _safe_float(c.get("sales_14d")),
                int(_safe_float(c.get("ord_14d"))), _safe_float(c.get("acos_14d")),
            )
        elif _safe_float(c.get("spend_7d")) >= 5.0:
            eval_win, eval_sp, eval_sl, eval_od, eval_ac = (
                "7d", _safe_float(c["spend_7d"]), _safe_float(c.get("sales_7d")),
                int(_safe_float(c.get("ord_7d"))), _safe_float(c.get("acos_7d")),
            )
        else:
            eval_win, eval_sp, eval_sl, eval_od, eval_ac = (
                "30d", _safe_float(c.get("spend")), _safe_float(c.get("sales")),
                int(_safe_float(c.get("ord"))), _safe_float(c.get("acos")),
            )

        raw_tib = _safe_float(c.get("pct_time_in_budget"), 100.0)
        # BUGFIX-6: LingXing API returns -1.0 when time_in_budget is N/A; never treat negative sentinel as OOB!
        tib = 100.0 if raw_tib < 0.0 else raw_tib
        oob_hrs = _safe_float(c.get("avg_over_budget_time"), 0.0)
        sug_bgt = _safe_float(c.get("suggestion_budget"), 0.0)
        is_oob = ((0.0 <= tib < 90.0) or oob_hrs >= 1.0)
        roas_eff = round(eval_sl / eval_sp, 2) if eval_sp > 0 else 0.0

        row = {
            "campaign": cn,
            "eval_window": eval_win,
            "current_budget": round(budget, 2),
            "spend": round(eval_sp, 2),
            "sales": round(eval_sl, 2),
            "orders": eval_od,
            "acos": round(eval_ac, 1),
            "roas": roas_eff,
            "time_in_budget_pct": round(tib, 1),
            "oob_hours": round(oob_hrs, 2),
            "suggested_budget_api": round(sug_bgt, 2),
            "role": "HOLD",
            "recommended_budget": round(budget, 2),
            "delta_usd": 0.0,
            "reason": "效率正常或在单杠杆/冷却锁内保持",
        }

        is_locked_bleed = bool(cn in locked_campaigns and c.get("assessment") == "CIRCUIT_BREAKER_BLEED")
        if (
            (cn in locked_campaigns and not is_locked_bleed)
            or cn in campaigns_with_other_levers
            or c.get("is_shared_multi_asin_campaign")
            or c.get("assessment") == "CIRCUIT_BREAKER_SHOCK"
        ):
            if c.get("assessment") == "CIRCUIT_BREAKER_SHOCK":
                row["reason"] = "活动处于休克断流回踩期(CIRCUIT_BREAKER_SHOCK)，禁止削减日预算"
            elif cn in campaigns_with_other_levers:
                row["reason"] = "本期该活动已调整其他杠杆（单杠杆原则），预算顺延下期"
            elif cn in locked_campaigns:
                row["reason"] = "活动处于冷却观察期内，预算保持不变"
            elif c.get("is_shared_multi_asin_campaign"):
                row["reason"] = "跨组合多品共享品牌广告，禁止单品视角调整预算"
            report_rows.append(row)
            continue

        # Item #6: Check SP campaign direct vs indirect order split to block indirect-dominated OOB expansion
        indirect_expansion_blocked = False
        indirect_block_note = ""
        if not is_non_sp_campaign(c, cn):
            if eval_win == "14d" and (c.get("direct_ord_14d") is not None or c.get("indirect_ord_14d") is not None):
                c_dir_o = int(_safe_float(c.get("direct_ord_14d")))
                c_ind_o = int(_safe_float(c.get("indirect_ord_14d")))
                c_dir_sl = _safe_float(c.get("direct_sales_14d"))
            elif eval_win == "7d" and (c.get("direct_ord_7d") is not None or c.get("indirect_ord_7d") is not None):
                c_dir_o = int(_safe_float(c.get("direct_ord_7d")))
                c_ind_o = int(_safe_float(c.get("indirect_ord_7d")))
                c_dir_sl = _safe_float(c.get("direct_sales_7d"))
            else:
                c_dir_o = int(_safe_float(c.get("direct_ord") if c.get("direct_ord") is not None else c.get("direct_orders")))
                c_ind_o = int(_safe_float(c.get("indirect_ord") if c.get("indirect_ord") is not None else c.get("indirect_orders")))
                c_dir_sl = _safe_float(c.get("direct_sales"))
            c_tot_split = c_dir_o + c_ind_o
            if c_tot_split > 0:
                c_ind_share = round((c_ind_o / c_tot_split) * 100.0, 1)
                est_dir_sl = c_dir_sl if c_dir_sl > 0.0 else (round(eval_sl * c_dir_o / c_tot_split, 2) if (c_dir_o > 0 and eval_sl > 0.0) else 0.0)
                c_dir_acos = round((eval_sp / est_dir_sl) * 100.0, 1) if (eval_sp > 0.0 and est_dir_sl > 0.0) else (999.0 if eval_sp > 0.0 else 0.0)
                trap_share = _safe_float((stage_ctx.get("config") or {}).get("indirect_trap_share_pct"), 50.0)
                if (c_dir_o == 0 and c_ind_o > 0) or (c_ind_share >= trap_share and c_dir_acos > target_acos * 1.25):
                    indirect_expansion_blocked = True
                    dac_lbl = f"{c_dir_acos:.1f}%" if est_dir_sl > 0.0 else "--(0直接单)"
                    indirect_block_note = (
                        f"[间接出单陷阱拦截扩容] 间接单占比 {c_ind_share:.0f}% (直接单={c_dir_o}, 间接单={c_ind_o}, "
                        f"直接ACOS {dac_lbl} > {target_acos * 1.25:.1f}%)，严禁因跨品间接单虚低总ACOS而扩容本链接预算；"
                        "请核查实际成交SKU并将高间接词迁移至对应ASIN广告组合"
                    )

        # Check Recipient: OOB & efficient (ACOS <= target & orders >= 2 & not bleeding & not indirect-dominated)
        if is_oob and not is_locked_bleed and eval_od >= 2 and 0.0 < eval_ac <= target_acos and not freeze_exp and not is_low_inventory:
            if indirect_expansion_blocked:
                row["reason"] = indirect_block_note
            else:
                max_up = round(budget * 1.50, 2)
                target_b = round(min(max_up, max(budget * 1.25, sug_bgt if sug_bgt > budget else budget * 1.30)), 2)
                if target_b > budget + 1.0:
                    row["role"] = "RECIPIENT_INCREASE"
                    row["recommended_budget"] = target_b
                    row["delta_usd"] = round(target_b - budget, 2)
                    row["reason"] = (
                        f"高效受预算约束 ({eval_win} ACOS {eval_ac:.1f}% <= 目标 {target_acos:.1f}%, {eval_od}单, "
                        f"在预算内仅 {tib:.0f}%/断流 {oob_hrs:.1f}h)，扩预算至 ${target_b:.2f} (步长上限 +50%)"
                    )
                    recipients.append(row)
        # Check Donor: High ACOS (> target*1.3) & (non-OOB OR locked CIRCUIT_BREAKER_BLEED) & budget > $10
        elif (
            (not is_oob or is_locked_bleed)
            and eval_sp >= 10.0
            and (eval_od == 0 or eval_ac > target_acos * 1.30)
            and budget > 10.0
            and not (shrinkage_guard and eval_od >= 2 and not is_locked_bleed)
            and not (stage_mode == "LAUNCH" and eval_od >= 2 and not is_locked_bleed)
            and not stage_ctx["permissions"]["block_non_p0_neg_and_cuts"]
        ):
            new_b = max(10.0, round(budget * 0.75, 2))
            new_b = max(10.0, max(round(budget * 0.70, 2), new_b))
            if new_b < budget - 1.0:
                row["role"] = "DONOR_DECREASE"
                row["recommended_budget"] = new_b
                row["delta_usd"] = round(new_b - budget, 2)
                row["_force_bleed_cut"] = is_locked_bleed
                ac_str = f"{eval_ac:.1f}%" if eval_od > 0 else "-- (0单)"
                bleed_prefix = "【失血熔断穿透冷却·预算止血】" if is_locked_bleed else ""
                row["reason"] = (
                    f"{bleed_prefix}低效预算回收 ({eval_win} 花费 ${eval_sp:.1f}, {eval_od}单, ACOS {ac_str} > {target_acos * 1.30:.1f}%, "
                    f"在预算内 {tib:.0f}%)，回收至 ${new_b:.2f} (降幅<=30%, 保底$10)"
                )
                donors.append(row)

        report_rows.append(row)

    # Emit budget actions only when there is clear donor or OOB recipient efficiency gain;
    # keep report_rows (`budget_reallocation.tsv`) 100% consistent with emitted budget_actions!
    allow_unilateral_donor_cuts = bool(recipients or stage_mode in ("STOP_LOSS", "PROFIT", "GROWTH"))
    budget_actions: list[dict[str, Any]] = []
    for rec in recipients:
        budget_actions.append({
            "action_type": "Increase_Budget",
            "campaign": rec["campaign"],
            "target_entity": "DailyBudget",
            "match_type": "budget",
            "current_bid_num": rec["current_budget"],
            "current_value": f"日预算 ${rec['current_budget']:.2f} ({rec['eval_window']} ACOS {rec['acos']:.1f}%, 在预算内 {rec['time_in_budget_pct']:.0f}%)",
            "recommended_value": f"${rec['recommended_budget']:.2f}",
            "reason": f"[预算再分配·高效OOB扩容] {rec['reason']}",
        })
    for don in donors:
        force_bleed = bool(don.pop("_force_bleed_cut", False))
        if allow_unilateral_donor_cuts or force_bleed:
            budget_actions.append({
                "action_type": "Lower_Budget",
                "campaign": don["campaign"],
                "target_entity": "DailyBudget",
                "match_type": "budget",
                "current_bid_num": don["current_budget"],
                "current_value": f"日预算 ${don['current_budget']:.2f} ({don['eval_window']} 花费 ${don['spend']:.1f}, {don['orders']}单)",
                "recommended_value": f"${don['recommended_budget']:.2f}",
                "reason": f"[预算再分配·低效回收] {don['reason']}",
            })
        else:
            orig_reason = don["reason"]
            don["role"] = "HOLD"
            don["recommended_budget"] = don["current_budget"]
            don["delta_usd"] = 0.0
            don["reason"] = f"当前处于 {stage_mode} 阶段且无高效 OOB 承接仓，暂不单边削减日预算（原回收候选：{orig_reason}）"

    report_rows.sort(key=lambda r: (-r["roas"], -r["spend"]))
    return report_rows, budget_actions


def build_brand_display_health(
    *,
    camps: list[dict],
    shared_brand_campaigns: list[dict] | None,
    kws: list[dict],
    profile: dict,
    battlecard: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """§7.10 Independent SB/SBV/SD Health Check:
    - Evaluates 14d attribution separately from SP (never compared directly against SP ACOS)
    - Checks brand-term defense coverage & SBV coverage of Core Keyword Battlecard terms
    - Reports NTB (New-To-Brand) metrics if present, or flags DATA_MISSING: NTB
    - Preserves is_shared_multi_asin_campaign anti-false-pause guard
    """
    brand = str((profile or {}).get("brand") or "").strip().lower()
    battle_terms = {str(b.get("keyword") or "").strip().lower() for b in (battlecard or []) if b.get("keyword")}

    # Collect SB/SBV/SD campaigns from portfolio + cross-portfolio shared list
    seen_ids: set[str] = set()
    bd_rows: list[dict[str, Any]] = []

    def _detect_fmt(c: dict) -> str:
        raw = str(c.get("ad_format") or c.get("sponsored") or c.get("sponsored_type") or "").upper()
        name_u = str(c.get("name") or c.get("campaign_name") or "").upper()
        if "SBV" in raw or "VIDEO" in raw or "SBV" in name_u or "视频" in name_u:
            return "SBV"
        if "SD" in raw or "DISPLAY" in raw or re.search(r"(?:^|[-_])SD(?:[-_]|$)", name_u):
            return "SD"
        if "SB" in raw or "HSA" in raw or "BRAND" in raw or re.search(r"(?:^|[-_])SB(?:[-_]|$)", name_u):
            return "SB"
        return "SP"

    def _add_campaign(c: dict, source: str) -> None:
        fmt = _detect_fmt(c)
        if fmt == "SP":
            return
        cid = str(c.get("id") or c.get("campaign_id") or "")
        cname = str(c.get("name") or c.get("campaign_name") or "").strip()
        dedup_k = cid or cname
        if not dedup_k or dedup_k in seen_ids:
            return
        seen_ids.add(dedup_k)

        sp = _safe_float(c.get("spend_30d") if c.get("spend_30d") is not None else c.get("spend"))
        sl = _safe_float(c.get("sales_30d") if c.get("sales_30d") is not None else c.get("sales"))
        od = int(_safe_float(c.get("orders_30d") if c.get("orders_30d") is not None else c.get("ord")))
        ac = round(sp / sl * 100.0, 1) if sl > 0 else (999.0 if sp > 0 else 0.0)
        ro = round(sl / sp, 2) if sp > 0 else 0.0
        state = str(c.get("state") or "enabled").lower()
        is_shared = bool(c.get("is_shared_multi_asin_campaign"))

        # Check keyword coverage for this campaign
        c_kws = {
            str(k.get("keyword_text") or k.get("targeting_text") or "").strip().lower()
            for k in (kws or [])
            if (k.get("campaign_name") or "") == cname and str(k.get("state") or "enabled").lower() == "enabled"
        }
        brand_covered = bool(brand and any(brand in kt for kt in c_kws)) or (brand and brand in cname.lower())
        battle_hits = sorted(c_kws & battle_terms)

        # MCP-2 (A-02): NTB telemetry check — read real LingXing bn_* fields first (preserve 0 as valid, not None!)
        def _first_present(d: dict, *keys: str):
            for k in keys:
                v = d.get(k)
                if v is not None and str(v).strip() not in ("", "None", "null", "--"):
                    return v
            return None

        ntb_ord = _first_present(c, "bn_orders", "ntb_orders", "new_to_brand_orders", "units_sold_new_to_brand")
        ntb_pct = _first_present(c, "bn_orders_percentage", "ntb_orders_pct", "percent_of_orders_new_to_brand")
        ntb_sales = _first_present(c, "bn_sales", "ntb_sales", "new_to_brand_sales")
        ntb_sales_pct = _first_present(c, "bn_sales_percentage", "ntb_sales_pct")
        branded_search = _first_present(c, "branded_search", "branded_searches")
        dpv_val = _first_present(c, "dpv", "detail_page_views")
        vtr_val = _first_present(c, "vtr")
        vctr_val = _first_present(c, "vctr")
        cost_type_val = str(c.get("cost_type") or "").strip().upper()

        if ntb_ord is not None:
            ntb_ord_i = int(_safe_float(ntb_ord))
            ntb_pct_f = _safe_float(ntb_pct) if ntb_pct is not None else (round(ntb_ord_i / od * 100.0, 1) if od > 0 else 0.0)
            ntb_display = f"{ntb_ord_i}单 ({ntb_pct_f:.1f}%)"
            if ntb_sales is not None:
                ntb_display += f" / 销额${_safe_float(ntb_sales):.2f}"
                if ntb_sales_pct is not None:
                    ntb_display += f"({_safe_float(ntb_sales_pct):.1f}%)"
        else:
            ntb_display = "DATA_MISSING: NTB"

        notes: list[str] = ["归因窗口=14天(不与SP 7天ACOS直接横比)"]
        if cost_type_val == "VCPM":
            notes.append("计费模式=vCPM(含浏览归因，须结合NTB/DPV评估)")
        if dpv_val is not None or branded_search is not None or vtr_val is not None:
            extra_m = []
            if dpv_val is not None:
                extra_m.append(f"DPV={int(_safe_float(dpv_val))}")
            if branded_search is not None:
                extra_m.append(f"品牌搜索={int(_safe_float(branded_search))}")
            if vtr_val is not None:
                extra_m.append(f"VTR={_safe_float(vtr_val):.1f}%")
            if vctr_val is not None:
                extra_m.append(f"vCTR={_safe_float(vctr_val):.1f}%")
            if extra_m:
                notes.append("品牌触达(" + ", ".join(extra_m) + ")")
        if is_shared:
            notes.append(f"多品共享保护({int(_safe_float(c.get('shared_asin_count'), 2))}个ASIN，禁止单品视角误关)")
        if fmt == "SBV":
            notes.append(
                f"核心词作战表覆盖 {len(battle_hits)}/{len(battle_terms)} 词"
                + (f" ({', '.join(battle_hits[:4])})" if battle_hits else "（建议优先覆盖作战表核心词）")
            )
        if brand:
            notes.append("品牌词防守=已覆盖" if brand_covered else "品牌词防守=未覆盖")

        bd_rows.append({
            "campaign": cname,
            "ad_format": fmt,
            "source": source,
            "state": state,
            "attribution_window": "14d",
            "spend_30d": round(sp, 2),
            "sales_30d": round(sl, 2),
            "orders_30d": od,
            "acos_30d": ac,
            "roas_30d": ro,
            "ntb_metrics": ntb_display,
            "brand_defense_covered": brand_covered,
            "battlecard_covered_count": len(battle_hits),
            "battlecard_total": len(battle_terms),
            "is_shared_multi_asin_campaign": is_shared,
            "health_note": "；".join(notes),
        })

    for c in (camps or []):
        _add_campaign(c, "portfolio")
    for sc in (shared_brand_campaigns or []):
        _add_campaign(sc, "cross_portfolio_shared")

    # If zero SB/SBV/SD campaigns exist, emit a diagnostic gap row so the report never omits SB/SD check!
    if not bd_rows:
        bd_rows.append({
            "campaign": "-- (当前无 SB/SBV/SD 在投活动)",
            "ad_format": "NONE",
            "source": "audit_gap",
            "state": "missing",
            "attribution_window": "14d",
            "spend_30d": 0.0,
            "sales_30d": 0.0,
            "orders_30d": 0,
            "acos_30d": 0.0,
            "roas_30d": 0.0,
            "ntb_metrics": "DATA_MISSING: NTB",
            "brand_defense_covered": False,
            "battlecard_covered_count": 0,
            "battlecard_total": len(battle_terms),
            "is_shared_multi_asin_campaign": False,
            "health_note": "未检测到 SB/SBV/SD 活动；若已品牌备案且非 STOP_LOSS 阶段，建议补建品牌词防守及核心词作战表 SBV 视频位",
        })

    return bd_rows


_E1_PREFIX_STRIP_RE = re.compile(r"\[例外\s*E1[^\]]*\]\s*", re.I)


def is_p0_compliance_negative_item(item: dict | None) -> bool:
    """BUGFIX-8 + BUGFIX-12 (N3): Scope E1 (P0_COMPLIANCE_NEGATIVE) strictly to P0 contraband / hard-misfit
    (IS NOT / competitor brand) and safety Remove_Negative actions.

    Always strips any inherited `[例外 E1...]` prefix BEFORE keyword inspection and defaults to False
    when neither explicit `is_p0=True` nor genuine compliance/IS-NOT/self-block evidence is present!
    """
    if not isinstance(item, dict):
        return False
    act = str(item.get("action_type") or "").strip()
    if act == "Remove_Negative":
        return True
    if "is_p0" in item and item.get("is_p0") is not None:
        return bool(item.get("is_p0"))
    raw_rsn = str(item.get("reason") or "")
    rsn = _E1_PREFIX_STRIP_RE.sub("", raw_rsn).strip()
    rsn_low = rsn.lower()
    # Explicit routine-negative signals are never P0 unless is_p0=True was set above
    if act in ("Negative_Exact", "Negative_Phrase", "Negative_Target") and any(
        k in rsn for k in ("移词二阶段闭环隔离", "非独立投放词由宽泛/自动匹配触发", "竞品ASIN商品投放否定", "高耗零单词根词组否定", "极端亏损非核心词根否定")
    ):
        return False
    if any(k in rsn for k in ("违禁", "物理冲突", "硬冲突", "竞品品牌", "IS NOT", "is_not", "防火墙", "自锁", "合规风险", "合规暂停")):
        return True
    if any(k in rsn_low for k in ("firewall", "contraband", "hard_misfit", "competitor_brand", "self_blocking")):
        return True
    return False


def is_campaign_near_dark(
    camp: dict[str, Any] | None,
    *,
    tcpa: float = 0.0,
) -> tuple[bool, str]:
    """Detect whether an enabled campaign is already nearly silent in the recent 7d window
    so non-emergency placement cuts do not push it to permanent zero impressions.

    Returns (is_near_dark, reason).
    """
    c = camp or {}
    imp_7d = int(round(_safe_float(c.get("imp_7d"), 0.0)))
    clk_7d = int(round(_safe_float(c.get("clk_7d"), 0.0)))
    spend_7d = _safe_float(c.get("spend_7d"), 0.0)
    min_live_spend = max(2.0, round(0.5 * max(0.0, _safe_float(tcpa, 0.0)), 2))
    if imp_7d < 200 and clk_7d < 3 and spend_7d < min_live_spend:
        return (
            True,
            f"近7d曝光已极低(曝光{imp_7d}<200/点击{clk_7d}<3/花费${spend_7d:.2f}<${min_live_spend:.2f})，暂缓非紧急降溢价防彻底静音",
        )
    return False, ""


def evaluate_anti_drift_throttle_gate(
    camp: dict[str, Any] | None,
    *,
    eval_target_acos: float,
    tcpa: float = 0.0,
    cfg: dict[str, Any] | None = None,
    mode: str = "E4",
) -> tuple[bool, str]:
    """§5.1 E4/E5 Anti-Starvation & Drift-Risk Gate (v2.2.2).

    Prevents `Anti_Drift_Base_Bid_Throttle` (-15% linked base-bid cut) from firing on
    already low-exposure, low-click, contracted, or recently-recovering campaigns where
    there is no real PP/ROS/OFF flood risk and stacking a base-bid cut on top of a TOS
    cut would silence impressions altogether.

    Returns (allowed: bool, block_reason: str).
    """
    c = camp or {}
    rc = cfg if isinstance(cfg, dict) else DEFAULT_RULE_CONFIG
    target_acos = max(1.0, _safe_float(eval_target_acos, 20.0))
    tcpa_val = max(0.0, _safe_float(tcpa, 0.0))

    imp_7d = int(round(_safe_float(c.get("imp_7d"), 0.0)))
    clk_7d = int(round(_safe_float(c.get("clk_7d"), 0.0)))
    spend_7d = _safe_float(c.get("spend_7d"), 0.0)
    ord_7d = int(round(_safe_float(c.get("ord_7d"), 0.0)))
    acos_7d = _safe_float(c.get("acos_7d"), 0.0)
    ord_3d = int(round(_safe_float(c.get("ord_3d"), 0.0)))
    acos_3d = _safe_float(c.get("acos_3d"), 0.0)
    delta_imp_pct = _safe_float(c.get("delta_imp_pct"), 0.0)
    rp7 = c.get("real_placements_7d") if isinstance(c.get("real_placements_7d"), dict) else {}

    mode_u = str(mode or "E4").strip().upper()

    if mode_u == "E5":
        min_e5_spend = max(8.0, round(1.0 * tcpa_val, 2))
        if imp_7d < 300 or spend_7d < min_e5_spend or delta_imp_pct <= -70.0:
            return (
                False,
                f"近7d整体流量已偏低或萎缩(曝光{imp_7d}/花费${spend_7d:.2f}/ΔImp {delta_imp_pct:+.1f}%)，"
                "仅切最小化站外策略、拦截E5联动降基础竞价防误杀站内曝光",
            )
        if rp7:
            off_7d = rp7.get("OFF") if isinstance(rp7.get("OFF"), dict) else {}
            off_7d_sp = _safe_float(off_7d.get("spend"), 0.0)
            min_off_7d = max(3.0, round(0.5 * tcpa_val, 2))
            if off_7d_sp < min_off_7d:
                return (
                    False,
                    f"近7d站外OFF AMAZON花费已降至${off_7d_sp:.2f}(<${min_off_7d:.2f})，"
                    "仅切最小化站外策略、无须叠加E5降基础竞价",
                )
        return True, ""

    # Default: E4 (Auto / Broad TOS-cut anti-drift gate)
    min_imp_7d = int(rc.get("e4_min_imp_7d", 1000))
    min_clk_7d = int(rc.get("e4_min_clicks_7d", 15))
    min_sp_7d = max(_safe_float(rc.get("e4_min_spend_7d"), 10.0), round(1.5 * tcpa_val, 2))
    max_imp_drop = _safe_float(rc.get("e4_max_imp_drop_pct"), -50.0)

    # Gate 1: Must have sufficient recent 7d delivery volume (never trigger on 30d legacy spend alone)
    if imp_7d < min_imp_7d or clk_7d < min_clk_7d or spend_7d < min_sp_7d:
        return (
            False,
            f"近7d体量不足(曝光{imp_7d}<{min_imp_7d}或点击{clk_7d}<{min_clk_7d}或花费${spend_7d:.2f}<${min_sp_7d:.2f})，"
            "为防压TOS再降基础竞价导致静音断流已拦截E4联动降价",
        )

    # Gate 2: Must not already be in steep impression contraction vs 30d baseline
    if delta_imp_pct <= max_imp_drop:
        return (
            False,
            f"近3d日均曝光已大幅回落({delta_imp_pct:+.1f}% <= {max_imp_drop:.0f}%)，"
            "存在静音断流风险，已拦截E4联动降基础竞价",
        )

    # Gate 3: Do not stack E4 cut when recent 7d or 3d efficiency is already converting cleanly
    if ord_7d >= 1 and 0.0 < acos_7d <= target_acos * 1.15:
        return (
            False,
            f"近7d已出单且投产受控({ord_7d}单, ACOS {acos_7d:.1f}% <= {target_acos * 1.15:.1f}%)，"
            "无须叠加E4联动降基础竞价",
        )
    if ord_3d >= 1 and 0.0 < acos_3d <= target_acos * 1.25:
        return (
            False,
            f"近3d已出单且投产向好({ord_3d}单, ACOS {acos_3d:.1f}% <= {target_acos * 1.25:.1f}%)，"
            "已拦截E4联动降基础竞价",
        )

    # Gate 4: When 7d real placement data exists, require either high active 7d spend or actual PP/ROS bleed
    if rp7:
        pp_7d = rp7.get("PP") if isinstance(rp7.get("PP"), dict) else {}
        ros_7d = rp7.get("ROS") if isinstance(rp7.get("ROS"), dict) else {}
        non_tos_sp = _safe_float(pp_7d.get("spend"), 0.0) + _safe_float(ros_7d.get("spend"), 0.0)
        non_tos_ord = int(round(_safe_float(pp_7d.get("orders"), 0.0) + _safe_float(ros_7d.get("orders"), 0.0)))
        non_tos_sales = _safe_float(pp_7d.get("sales"), 0.0) + _safe_float(ros_7d.get("sales"), 0.0)
        non_tos_acos = (non_tos_sp / non_tos_sales * 100.0) if non_tos_sales > 0 else (999.0 if non_tos_sp > 0 else 0.0)

        high_active_burner = spend_7d >= max(20.0, round(3.0 * tcpa_val, 2))
        non_tos_bleeding = (
            non_tos_sp >= max(5.0, round(1.0 * tcpa_val, 2))
            and (non_tos_ord == 0 or non_tos_acos > target_acos * 1.25)
        )
        if not high_active_burner and not non_tos_bleeding:
            return (
                False,
                f"近7d非顶展(PP/ROS)花费仅${non_tos_sp:.2f}且未出现失血泄洪，"
                "仅单动TOS观察、拦截E4联动降基础竞价",
            )

    return True, ""


def classify_action_lever(action_type: str, item: dict | None = None) -> str:
    """Map an action_type (and optional item context) into §5.1 lever classes + P0/exempt classes."""
    act = (action_type or "").strip()
    if act in ("Pause_Keyword", "Pause_Target", "Negative_Exact", "Negative_Phrase", "Negative_Target", "Remove_Negative"):
        if item is not None and not is_p0_compliance_negative_item(item):
            return "ROUTINE_NEGATIVE"
        return "P0_COMPLIANCE_NEGATIVE"
    if act in ("Stockout_Conserve_Hold", "Low_Inventory_Conserve_Hold", "Top_Rank_Cooldown_Hold", "Rank_Slide_Protection_Hold", "Anti_Double_Damping_Hold", "Defensive_Dominance_Maintain"):
        return "HOLD"
    if act == "Probe_Bid_Recovery":
        return "P0_CIRCUIT_BREAKER"
    if act == "Compensated_Base_Bid_Floor":
        return "EXEMPT_E3_FLOOR"
    if act == "Anti_Drift_Base_Bid_Throttle":
        return "EXEMPT_E4_E5_DRIFT"
    if act in ("Update_Bidding_Strategy", "Archive_Fragmented_Campaign", "Pause_Campaign"):
        return "STRATEGY_STATE"
    if act in ("Placement_TOS_PP_ROS", "Placement_TOS", "Placement_PP", "Placement_ROS", "Emergency_Placement_Throttle"):
        return "PLACEMENT"
    if act in ("Lower_Budget", "Increase_Budget", "Update_Budget", "High_Refund_Throttle_Budget"):
        return "BUDGET"
    if act in ("Dayparting_Boost", "Dayparting_Throttle", "Dayparting_Budget_Pacing"):
        return "SCHEDULE"
    if act in ("Harvest_To_Exact", "Converge_Harvest_To_Exact", "Harvest_ASIN", "Unpause_Keyword", "Unpause_Target", "Probe_Conflict_To_Exact"):
        return "HARVEST"
    return "BID"


_CB_BLEED_EXEMPT_ACTIONS = frozenset({
    "Lower_Bid",
    "Throttle_TOS_Bid",
    "Throttle_Cannibalization_Bid",
    "Lower_Budget",
    "Update_Budget",
    "High_Refund_Throttle_Budget",
    "Update_Bidding_Strategy",
    "Placement_TOS_PP_ROS",
    "Placement_TOS",
    "Placement_PP",
    "Placement_ROS",
    "Emergency_Placement_Throttle",
    "Pause_Keyword",
    "Pause_Target",
    "Pause_Campaign",
})


def is_p0_or_p1_exempt_from_change_budget(item: dict, stage_ctx: dict[str, Any]) -> bool:
    """§5.4: P0/P1 safety, compliance, survival, circuit-breaker, and hold items bypass the global change budget cap."""
    act = str(item.get("action_type") or "")
    lever = classify_action_lever(act, item=item)
    if lever in ("P0_COMPLIANCE_NEGATIVE", "ROUTINE_NEGATIVE", "P0_CIRCUIT_BREAKER", "HOLD", "EXEMPT_E3_FLOOR", "EXEMPT_E4_E5_DRIFT"):
        return True
    if act in ("Emergency_Placement_Throttle", "High_Refund_Throttle_Budget"):
        return True
    if act in _CB_BLEED_EXEMPT_ACTIONS:
        if bool(item.get("is_circuit_breaker_bleed") or item.get("_is_circuit_breaker_bleed")):
            return True
        rsn = str(item.get("reason") or "")
        if any(tok in rsn for tok in ("观察期紧急熔断", "失血熔断穿透冷却", "失血熔断", "CIRCUIT_BREAKER_BLEED", "[例外 E2")):
            return True
    if stage_ctx.get("stage_mode") == "STOP_LOSS" and act in ("Update_Bidding_Strategy", "Lower_Budget"):
        return True
    return False


def attach_action_plan_metadata(
    item: dict,
    *,
    today_dt: datetime,
    stage_ctx: dict[str, Any],
    scaled_thresholds: dict[str, Any],
    planned_path: str = "",
) -> dict:
    """§7.8: Ensure every action carries lever_type, planned_path, expected_effect, verify_date, and rollback_rule."""
    out = dict(item)
    act = str(out.get("action_type") or "")
    lever = classify_action_lever(act, item=out)
    target_acos = float(stage_ctx.get("target_acos", 25.0))
    cb_7d = scaled_thresholds.get("cb_bleed_spend_7d", 15.0)
    cb_3d = scaled_thresholds.get("cb_bleed_spend_3d", 15.0)

    out["lever_type"] = out.get("lever_type") or lever
    out["planned_path"] = str(out.get("planned_path") or planned_path or "")

    # Verify date & expected effect & rollback rule defaults by action family
    # Recompute verify_date whenever missing OR stale (<= today) so inherited/deferred actions never carry expired dates!
    today_ymd = today_dt.strftime("%Y-%m-%d")
    cur_vdate = str(out.get("verify_date") or "").strip()[:10]
    if not cur_vdate or cur_vdate <= today_ymd:
        if act in ("Harvest_To_Exact", "Converge_Harvest_To_Exact", "Harvest_ASIN", "Unpause_Keyword", "Probe_Conflict_To_Exact", "Increase_Budget", "Lower_Budget", "High_Refund_Throttle_Budget"):
            v_days = 7
        elif lever in ("P0_COMPLIANCE_NEGATIVE", "ROUTINE_NEGATIVE"):
            v_days = 3
        elif lever in ("PLACEMENT", "STRATEGY_STATE", "EXEMPT_E3_FLOOR"):
            v_days = 5
        else:
            v_days = 3
        out["verify_date"] = (today_dt + timedelta(days=v_days)).strftime("%Y-%m-%d")

    if not out.get("expected_effect"):
        if lever == "P0_COMPLIANCE_NEGATIVE":
            out["expected_effect"] = "立即阻断违禁/错品/自锁风险，无负向转化损失"
        elif lever == "ROUTINE_NEGATIVE":
            out["expected_effect"] = "阻断低效0单搜索词或完成二阶段移词流量收口，降低宽泛仓无效花费"
        elif act == "Update_Bidding_Strategy":
            out["expected_effect"] = f"拆除提高和降低 2x 放大或站外泄洪，3~5天 CPC 下降 >=10%，ACOS 向 {target_acos:.1f}% 收敛"
        elif lever == "PLACEMENT":
            out["expected_effect"] = f"展位溢价按步长平滑回归，3~5天 CPC 下降 10%~20%，日均曝光跌幅控制在 <50%"
        elif act in ("Lower_Bid", "Throttle_TOS_Bid", "Throttle_Cannibalization_Bid", "Anti_Drift_Base_Bid_Throttle"):
            out["expected_effect"] = f"3~7天 CPC 下降 8%~18%，ACOS 向 {target_acos:.1f}% 收敛，日均曝光保持稳定(ΔImp > -60%)"
        elif act in ("Boost_Ascender_TOS", "Elevate_To_TOS", "Raise_Bid", "Increase_Bid"):
            out["expected_effect"] = f"3~7天顶展份额与曝光提升，自然位 OR 向前推进，7d ACOS 受控在 <= {target_acos * 1.2:.1f}%"
        elif act == "Probe_Bid_Recovery":
            out["expected_effect"] = "3天内恢复有效曝光池（日均曝光回到基线 >=40%），恢复出单流速"
        elif act == "Compensated_Base_Bid_Floor":
            out["expected_effect"] = "下调 TOS 同时保持有效顶展竞价稳定，防止休克断流"
        elif act == "Probe_Conflict_To_Exact":
            out["expected_effect"] = "3~7天在精准观察池低价独立测试市场接纳度，验证是否具备跨界真实直接转化"
        elif act in ("Harvest_To_Exact", "Converge_Harvest_To_Exact", "Harvest_ASIN", "Unpause_Keyword"):
            out["expected_effect"] = f"3~7天精准仓跑出稳定曝光与成交（ACOS <= {target_acos:.1f}%），达标后二阶段隔离源仓"
        elif act in ("Increase_Budget", "Lower_Budget", "High_Refund_Throttle_Budget"):
            out["expected_effect"] = "7天内高效仓 OOB 断流时长下降或低效仓花费收缩，全店贡献利润提升"
        elif lever == "HOLD":
            out["expected_effect"] = "维持稳态观察，避免过度优化或自然权重滑坡"
        else:
            out["expected_effect"] = f"3~7天投产向目标 ACOS {target_acos:.1f}% 收敛且总单量稳定"

    if not out.get("rollback_rule"):
        if lever == "P0_COMPLIANCE_NEGATIVE":
            out["rollback_rule"] = "违禁/硬冲突永久不回滚；移除自锁否定后3天核验在投关键词曝光恢复"
        elif lever == "ROUTINE_NEGATIVE":
            out["rollback_rule"] = "若3~7天监测到精准仓未承接或关联自然位急跌>=5名，立即撤回否定"
        elif act in ("Lower_Bid", "Throttle_TOS_Bid", "Throttle_Cannibalization_Bid", "Placement_TOS_PP_ROS", "Placement_TOS", "Placement_PP", "Placement_ROS", "Emergency_Placement_Throttle"):
            out["rollback_rule"] = "若3天日均曝光跌>=70%(排除假休克)则按倒推公式回踩；若关联自然+广告总单跌>=15%立即回调至改前值"
        elif act in ("Boost_Ascender_TOS", "Elevate_To_TOS", "Raise_Bid", "Increase_Bid", "Increase_Budget", "Probe_Bid_Recovery"):
            out["rollback_rule"] = f"若7天花费>={cb_7d:.0f}美元0单，或3天花费>={cb_3d:.0f}美元0单，或7天ACOS>={target_acos * 2.0:.0f}%，立即回滚至改前值"
        elif act == "Probe_Conflict_To_Exact":
            out["rollback_rule"] = (
                f"若精准观察池累计点击>={scaled_thresholds.get('conflict_fail_clicks', 12)}或花费>="
                f"{scaled_thresholds.get('conflict_fail_spend', 10.0):.0f}美元仍0直接单（或直接ACOS>={target_acos * 1.8:.0f}%），立即暂停并闭环否定源仓"
            )
        elif act in ("Harvest_To_Exact", "Converge_Harvest_To_Exact", "Harvest_ASIN", "Unpause_Keyword"):
            out["rollback_rule"] = f"若精准仓14天累计花费>={scaled_thresholds.get('fail_test_spend', 20.0):.0f}美元0单或CPC暴涨>=+40%，回调竞价或暂停"
        elif lever == "HOLD":
            out["rollback_rule"] = f"观察期内若触发失血熔断(7d>=${cb_7d:.0f} 0单或3d>=${cb_3d:.0f} 0单)或真休克(ΔImp<=-70%)则穿透冷却纠偏"
        else:
            out["rollback_rule"] = "7天验收未达预期且击穿日均销额地板或TACOS护栏时回调至改前值"

    return out


def enforce_single_lever_and_change_budget(
    adjustments: list[dict],
    *,
    camps: list[dict],
    kws: list[dict],
    targets: list[dict],
    stage_ctx: dict[str, Any],
    is_fragile: bool,
    priority_rank_map: dict[str, int],
) -> tuple[list[dict], list[dict], dict[str, Any]]:
    """Enforce §5.1 Single-Lever Discipline (bidirectional!) AND §5.4 Global Change Budget Cap.

    Returns (kept_adjustments, deferred_next_cycle_queue, budget_stats).
    """
    cfg = stage_ctx["config"]
    share_cap = float(cfg["change_budget_share_fragile"] if is_fragile else cfg["change_budget_share"])
    enabled_camps = [c for c in camps if c.get("state") == "enabled"]
    camp_daily_spend = {str(c.get("name") or ""): _safe_float(c.get("spend")) / 30.0 for c in enabled_camps}
    portfolio_daily_spend = sum(camp_daily_spend.values())
    change_budget_cap_usd = round(portfolio_daily_spend * share_cap, 2)

    # Keyword & target 30d daily spend maps for accurate entity-level change budget accounting
    kw_daily_spend: dict[tuple[str, str, str], float] = {}
    for k in (kws or []):
        cn = str(k.get("campaign_name") or "").strip()
        mt = str(k.get("match_type") or "").lower().strip()
        tl = str(k.get("keyword_text") or k.get("targeting_text") or "").strip().lower()
        if cn and tl:
            kw_daily_spend[(cn, mt, tl)] = _safe_float(k.get("spends")) / 30.0

    tg_daily_spend: dict[tuple[str, str], float] = {}
    for t in (targets or []):
        cn = str(t.get("campaign_name") or "").strip()
        raw_t = str(t.get("targeting_text") or t.get("expression") or "").strip().lower()
        sp_d = _safe_float(t.get("spends")) / 30.0
        if cn and raw_t:
            tg_daily_spend[(cn, raw_t)] = sp_d
            m_a = re.search(r"(b0[0-9a-z]{8})", raw_t, re.I)
            if m_a:
                tg_daily_spend[(cn, m_a.group(1).lower())] = sp_d

    # ---- Pass 1: Bidirectional Single-Lever Discipline per Campaign (§5.1) ----
    # Lever hierarchy within a campaign: STRATEGY_STATE > PLACEMENT > BUDGET > BID
    lever_order = {"STRATEGY_STATE": 4, "PLACEMENT": 3, "BUDGET": 2, "BID": 1}
    camp_primary_lever: dict[str, str] = {}
    for item in adjustments:
        cn = str(item.get("campaign") or "").strip()
        lv = classify_action_lever(str(item.get("action_type") or ""))
        if not cn or cn in ("ALL_NON_EXACT", "Portfolio/All_Active_SP") or lv not in lever_order:
            continue
        prev_lv = camp_primary_lever.get(cn)
        if prev_lv is None or lever_order[lv] > lever_order[prev_lv]:
            camp_primary_lever[cn] = lv

    single_lever_kept: list[dict] = []
    deferred_queue: list[dict] = []

    for raw_item in adjustments:
        item = dict(raw_item)
        act = str(item.get("action_type") or "")
        cn = str(item.get("campaign") or "").strip()
        lv = classify_action_lever(act, item=item)
        rsn = str(item.get("reason") or "")

        # Annotate explicit legal exceptions E1~E5 (§5.1) — idempotent across multi-cycle inheritance!
        if lv == "P0_COMPLIANCE_NEGATIVE":
            if "[例外 E1" not in rsn:
                item["reason"] = f"[例外 E1·P0合规/错品] {rsn}"
            single_lever_kept.append(item)
            continue
        if lv == "ROUTINE_NEGATIVE":
            # BUGFIX-8: Routine efficiency / Stage-2 negatives are NOT E1 P0 contraband/misfit!
            # Strip any legacy stale [例外 E1·P0合规/错品] prefix carried over from old entity_memory.
            clean_rsn = re.sub(r"^\[例外\s*E1[^\]]*\]\s*", "", rsn).strip()
            item["reason"] = clean_rsn
            single_lever_kept.append(item)
            continue
        if lv == "P0_CIRCUIT_BREAKER" or act == "Emergency_Placement_Throttle":
            if "[例外 E2" not in rsn:
                item["reason"] = f"[例外 E2·熔断纠偏] {rsn}"
            single_lever_kept.append(item)
            continue
        if lv == "EXEMPT_E3_FLOOR":
            if camp_primary_lever.get(cn) != "PLACEMENT":
                def_item = dict(item)
                def_item["defer_reason"] = f"SINGLE_LEVER_HOLD: 本期 {cn} 未执行展位下调(由 {camp_primary_lever.get(cn)} 主导)，E3 托底随展位顺延下期"
                deferred_queue.append(def_item)
                continue
            if "[例外 E3" not in rsn:
                item["reason"] = f"[例外 E3·降TOS托底再平衡] {rsn}"
            single_lever_kept.append(item)
            continue
        if lv == "EXEMPT_E4_E5_DRIFT":
            is_e5_off = ("站外" in rsn or "OFF AMAZON" in rsn.upper())
            if not is_e5_off and camp_primary_lever.get(cn) != "PLACEMENT":
                def_item = dict(item)
                def_item["defer_reason"] = f"SINGLE_LEVER_HOLD: 本期 {cn} 未执行展位下调(由 {camp_primary_lever.get(cn)} 主导)，E4 防漂移随展位顺延下期"
                deferred_queue.append(def_item)
                continue
            ex_tag = "[例外 E5·站外泄洪微降]" if is_e5_off else "[例外 E4·自动/广泛防漂移]"
            if "[例外 E4" not in rsn and "[例外 E5" not in rsn:
                item["reason"] = f"{ex_tag} {rsn}"
            single_lever_kept.append(item)
            continue
        if lv in ("HOLD", "SCHEDULE", "HARVEST"):
            single_lever_kept.append(item)
            continue

        # Check conflict against primary lever on same campaign
        prim = camp_primary_lever.get(cn)
        if prim and lv in lever_order and lv != prim:
            # Bidirectional single-lever hold / defer!
            if lv == "BID" and prim in ("PLACEMENT", "STRATEGY_STATE"):
                cur_b = _safe_float(item.get("current_bid_num"))
                if cur_b > 0 and act in ("Lower_Bid", "Throttle_TOS_Bid", "Throttle_Cannibalization_Bid"):
                    item["_orig_before_hold"] = dict(raw_item)
                    item["action_type"] = "Anti_Double_Damping_Hold"
                    item["recommended_value"] = f"${cur_b:.2f}"
                    item["reason"] = f"【单杠杆原则拦截】本期该活动已执行 {prim} 杠杆调整，基础竞价保持 ${cur_b:.2f} 观察（原 {act} 顺延至下期）。"
                    single_lever_kept.append(item)
                else:
                    # Upward bid (Boost_Ascender_TOS / Elevate_To_TOS) or budget deferred to next cycle
                    def_item = dict(item)
                    def_item["defer_reason"] = f"SINGLE_LEVER_HOLD: 本期同活动已动 {prim} 杠杆，按单杠杆原则顺延下期"
                    deferred_queue.append(def_item)
            else:
                def_item = dict(item)
                def_item["defer_reason"] = f"SINGLE_LEVER_HOLD: 本期同活动已动 {prim} 杠杆，按单杠杆原则顺延下期"
                deferred_queue.append(def_item)
            continue

        single_lever_kept.append(item)

    # ---- Pass 2: Global Change Budget Cap (§5.4) ----
    if portfolio_daily_spend <= 0.0:
        for it_c in single_lever_kept:
            it_c.pop("_orig_before_hold", None)
        stats = {
            "portfolio_daily_spend_30d": 0.0,
            "change_budget_share_limit_pct": round(share_cap * 100.0, 1),
            "change_budget_cap_usd": 0.0,
            "change_budget_used_usd": 0.0,
            "change_budget_used_pct": 0.0,
            "deferred_count": len(deferred_queue),
            "note": "组合30d日均花费为0，跳过变更预算限额",
        }
        return single_lever_kept, deferred_queue, stats

    def _entity_daily_spend(it: dict) -> tuple[str, float]:
        cn = str(it.get("campaign") or "").strip()
        mt = str(it.get("match_type") or "").lower().strip()
        ent = str(it.get("target_entity") or "").strip().lower()
        lv = classify_action_lever(str(it.get("action_type") or ""))
        if lv in ("PLACEMENT", "BUDGET", "STRATEGY_STATE"):
            return f"CAMP::{cn}", camp_daily_spend.get(cn, 0.0)
        if (cn, mt, ent) in kw_daily_spend:
            return f"KW::{cn}::{mt}::{ent}", kw_daily_spend[(cn, mt, ent)]
        if (cn, ent) in tg_daily_spend:
            return f"TG::{cn}::{ent}", tg_daily_spend[(cn, ent)]
        # New harvest / schedule / unindexed entity: low incremental footprint
        return f"OTHER::{cn}::{mt}::{ent}", 0.0

    p0_p1_items: list[dict] = []
    budgeted_items: list[tuple[int, float, int, dict]] = []
    for idx, it in enumerate(single_lever_kept):
        if is_p0_or_p1_exempt_from_change_budget(it, stage_ctx):
            p0_p1_items.append(it)
        else:
            prio = priority_rank_map.get(str(it.get("action_type") or ""), 50)
            _, sp_d = _entity_daily_spend(it)
            budgeted_items.append((prio, sp_d, idx, it))

    # Highest priority first, then largest entity spend (highest business impact)
    budgeted_items.sort(key=lambda x: (-x[0], -x[1], x[2]))

    used_usd = 0.0
    counted_keys: set[str] = set()
    kept_budgeted: list[tuple[int, dict]] = []
    allow_one_dominance_used = False
    budget_note = "OK"

    for prio, sp_d, orig_idx, it in budgeted_items:
        ek, _ = _entity_daily_spend(it)
        inc = 0.0 if ek in counted_keys else sp_d
        if inc <= 0.0 or (used_usd + inc <= change_budget_cap_usd + 1e-6):
            kept_budgeted.append((orig_idx, it))
            if ek not in counted_keys:
                counted_keys.add(ek)
                used_usd += inc
        elif used_usd == 0.0 and not allow_one_dominance_used:
            # Anti-deadlock for 1~2 campaign portfolios where a single top campaign exceeds 35% of spend
            allow_one_dominance_used = True
            kept_budgeted.append((orig_idx, it))
            counted_keys.add(ek)
            used_usd += inc
            budget_note = "SINGLE_CAMPAIGN_DOMINANCE_ALLOW_ONE"
        else:
            def_it = dict(it)
            def_it.pop("_orig_before_hold", None)
            def_it["defer_reason"] = (
                f"GLOBAL_CHANGE_BUDGET_CAP: 超过本期全局变更预算上限 "
                f"(${change_budget_cap_usd:.2f}/天 = {share_cap*100:.0f}% × ${portfolio_daily_spend:.2f}/天)，顺延下期队列"
            )
            deferred_queue.append(def_it)

    kept_budgeted.sort(key=lambda x: x[0])
    candidate_kept = p0_p1_items + [it for _, it in kept_budgeted]

    # ---- Pass 3: Post-Change-Budget Paired-Exception Integrity Check ----
    # Never execute E3 (Compensated_Base_Bid_Floor), non-E5 E4 (Anti_Drift_Base_Bid_Throttle),
    # or Anti_Double_Damping_Hold if the campaign's parent PLACEMENT/STRATEGY_STATE lever was deferred in Pass 2!
    surviving_placement_camps = {
        str(it.get("campaign") or "").strip()
        for it in candidate_kept
        if classify_action_lever(str(it.get("action_type") or "")) == "PLACEMENT"
    }
    surviving_strategy_camps = {
        str(it.get("campaign") or "").strip()
        for it in candidate_kept
        if classify_action_lever(str(it.get("action_type") or "")) == "STRATEGY_STATE"
    }

    final_kept: list[dict] = []
    for it in candidate_kept:
        act = str(it.get("action_type") or "")
        cn = str(it.get("campaign") or "").strip()
        lv = classify_action_lever(act)
        rsn = str(it.get("reason") or "")
        orig_held = it.pop("_orig_before_hold", None)

        if lv == "EXEMPT_E3_FLOOR" and cn not in surviving_placement_camps:
            def_it = dict(it)
            def_it["defer_reason"] = (
                f"PAIRED_PLACEMENT_DEFERRED: 本期 {cn} 的展位溢价下调因全局变更预算顺延，"
                "E3 托底补偿同步顺延下期（严禁未降TOS却单独抬高基础竞价）"
            )
            deferred_queue.append(def_it)
            continue
        if lv == "EXEMPT_E4_E5_DRIFT":
            is_e5_off = ("站外" in rsn or "OFF AMAZON" in rsn.upper())
            if not is_e5_off and cn not in surviving_placement_camps:
                def_it = dict(it)
                def_it["defer_reason"] = (
                    f"PAIRED_PLACEMENT_DEFERRED: 本期 {cn} 的展位溢价下调因全局变更预算顺延，"
                    "E4 防漂移联动微降同步顺延下期"
                )
                deferred_queue.append(def_it)
                continue
        if act == "Anti_Double_Damping_Hold" and cn not in surviving_placement_camps and cn not in surviving_strategy_camps:
            def_it = dict(orig_held) if isinstance(orig_held, dict) else dict(it)
            def_it["defer_reason"] = (
                f"PAIRED_LEVER_DEFERRED: 本期 {cn} 的主杠杆因全局变更预算顺延，"
                "原关联基础竞价下调同步顺延至下期队列"
            )
            deferred_queue.append(def_it)
            continue

        final_kept.append(it)

    used_pct = round(min(100.0, (used_usd / portfolio_daily_spend * 100.0)), 1) if portfolio_daily_spend > 0 else 0.0
    stats = {
        "portfolio_daily_spend_30d": round(portfolio_daily_spend, 2),
        "change_budget_share_limit_pct": round(share_cap * 100.0, 1),
        "change_budget_cap_usd": change_budget_cap_usd,
        "change_budget_used_usd": round(used_usd, 2),
        "change_budget_used_pct": used_pct,
        "deferred_count": len(deferred_queue),
        "note": budget_note,
    }
    return final_kept, deferred_queue, stats


def compute_ledger_calibration(ledger: list[dict]) -> dict[str, Any]:
    """§10 Continuous Calibration: compute achievement rate by action type across historical ledger entries.
    Flags any action category with < 50% achievement rate across >= 3 tracked adjustments."""
    buckets: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "achieved": 0, "failed": 0, "pending": 0})

    for row in (ledger or []):
        if not isinstance(row, dict):
            continue
        verdict = str(row.get("effect_verdict") or "")
        if any(skip_kw in verdict for skip_kw in ("归档", "DAYPARTING_SNAPSHOT_DRIFT_ARCHIVED", "未匹配")):
            continue

        fld = str(row.get("field") or "").lower().strip()
        direction = str(row.get("adjustment_direction") or "").upper()
        if fld == "bid":
            if direction not in ("UP", "DOWN"):
                raw_old = row.get("old_val")
                if raw_old in (None, ""):
                    raw_old = row.get("old_value")
                raw_new = row.get("new_val")
                if raw_new in (None, ""):
                    raw_new = row.get("new_value")
                if raw_old not in (None, "", "--") and raw_new not in (None, "", "--"):
                    old_num = _safe_float(raw_old, -1.0)
                    new_num = _safe_float(raw_new, -1.0)
                    if old_num >= 0.0 and new_num >= 0.0 and max(old_num, new_num) > 0.0:
                        if new_num > old_num:
                            direction = "UP"
                        elif new_num < old_num:
                            direction = "DOWN"
            cat = "提价" if direction == "UP" else ("降价" if direction == "DOWN" else "竞价调整")
        elif fld in ("tos", "pp", "ros"):
            cat = "溢价调整"
        elif fld == "budget":
            cat = "预算调整"
        elif fld in ("bidding_strategy", "strategy"):
            cat = "竞价策略"
        elif fld == "state":
            cat = "暂停/状态"
        else:
            cat = "其他动作"

        is_achieved = any(ok in verdict for ok in ("见效保持", "投产达标", "稳态运行", "合规意向暂停", "否定拦截生效", "首屏黄金位", "常态冷却"))
        is_failed = any(bad in verdict for bad in ("休克断流", "失血暴冲"))
        if is_achieved:
            buckets[cat]["total"] += 1
            buckets[cat]["achieved"] += 1
        elif is_failed:
            buckets[cat]["total"] += 1
            buckets[cat]["failed"] += 1
        else:
            buckets[cat]["pending"] += 1

    by_category: dict[str, Any] = {}
    calibration_alerts: list[str] = []
    for cat, st in sorted(buckets.items()):
        evaluated = st["total"]
        rate = round((st["achieved"] / evaluated * 100.0), 1) if evaluated > 0 else None
        needs_cal = bool(evaluated >= 3 and rate is not None and rate < 50.0)
        by_category[cat] = {
            "evaluated": evaluated,
            "achieved": st["achieved"],
            "failed": st["failed"],
            "observing": st["pending"],
            "achievement_rate_pct": rate,
            "needs_calibration": needs_cal,
        }
        if needs_cal:
            calibration_alerts.append(
                f"动作类型【{cat}】已追踪 {evaluated} 笔，预期达成率仅 {rate:.1f}% (<50%)，建议在 rules.json 校准对应步长/阈值（需人工确认）"
            )

    return {
        "by_category": by_category,
        "calibration_alerts": calibration_alerts,
    }


# ---------------------------------------------------------------------------
# Item #3 & #4: New Exact Campaign Cold-Start & Budget Capacity Admission Gate
# ---------------------------------------------------------------------------

HARVEST_CAPACITY_ACTIONS = (
    "Harvest_To_Exact",
    "Converge_Harvest_To_Exact",
    "Unpause_Keyword",
    "Probe_Conflict_To_Exact",
)


def _coerce_date(val: Any) -> date | None:
    if val is None or val == "":
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, (int, float)):
        fv = float(val)
        if not math.isfinite(fv) or fv <= 0:
            return None
        if 19900101 <= fv <= 21001231:
            s8 = str(int(fv))
            try:
                return datetime.strptime(s8, "%Y%m%d").date()
            except Exception:
                return None
        if fv >= 1e12:
            fv = fv / 1000.0
        if fv >= 1e9:
            try:
                return datetime.fromtimestamp(fv, tz=timezone.utc).date()
            except Exception:
                return None
        return None
    s = str(val).strip()
    if not s:
        return None
    if re.fullmatch(r"\d{8}", s):
        try:
            return datetime.strptime(s, "%Y%m%d").date()
        except Exception:
            return None
    m_ymd = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if m_ymd:
        try:
            return date(int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3)))
        except Exception:
            return None
    if s.isdigit() and len(s) >= 10:
        return _coerce_date(int(s))
    return None


def estimate_campaign_age_days(
    camp_obj: dict | None,
    ref_date: date | datetime | str | None = None,
) -> tuple[int | None, str]:
    """Item #3: Estimate campaign age in days from creation_date/start_date with graceful legacy fallback.

    Returns `(age_days_or_None, basis)`. Uncreated virtual target campaigns (`camp_obj is None/empty`) return `(0, 'VIRTUAL_NEW_CAMPAIGN')`.
    """
    ref_d = _coerce_date(ref_date) or date.today()
    if not isinstance(camp_obj, dict) or not camp_obj:
        return 0, "VIRTUAL_NEW_CAMPAIGN"

    for dk in ("creation_date", "start_date", "startDate", "created_at"):
        parsed_d = _coerce_date(camp_obj.get(dk))
        if parsed_d is not None:
            return max(0, (ref_d - parsed_d).days), "CREATION_OR_START_DATE"

    sp30 = _safe_float(camp_obj.get("spend") if camp_obj.get("spend") is not None else camp_obj.get("spend_30d"))
    sp7 = _safe_float(camp_obj.get("spend_7d"))
    sp3 = _safe_float(camp_obj.get("spend_3d"))
    im30 = _safe_float(camp_obj.get("imp") if camp_obj.get("imp") is not None else (camp_obj.get("impressions") or camp_obj.get("imp_30d")))
    im7 = _safe_float(camp_obj.get("imp_7d"))
    im3 = _safe_float(camp_obj.get("imp_3d"))

    if sp30 <= 0.0 and im30 <= 0.0:
        return 0, "INFERRED_NEW_ZERO_DELIVERY"
    if sp30 > 0.0 and sp3 > 0.0 and abs(sp30 - sp3) <= 0.05 and (im30 <= 0.0 or im3 >= im30 * 0.95):
        return 3, "INFERRED_NEW_3D_SPEND_EQUAL_30D"
    if sp30 > 0.0 and sp7 > 0.0 and abs(sp30 - sp7) <= 0.05 and (im30 <= 0.0 or im7 >= im30 * 0.95):
        return 7, "INFERRED_WARMING_7D_SPEND_EQUAL_30D"
    return None, "UNKNOWN_MATURE_ASSUMED"


def _extract_harvest_rank_hints(item: dict, battlecard_terms: set[str]) -> dict[str, Any]:
    """Extract numeric sorting hints from explicit keys or text fallback for harvest prioritization."""
    ent_low = strip_invisible_unicode(item.get("target_entity") or "").strip().lower()
    cur_s = str(item.get("current_value") or "")
    rsn_s = str(item.get("reason") or "")
    rec_s = str(item.get("recommended_value") or "")
    blob = f"{cur_s} {rsn_s}"

    eff_ord = item.get("_harvest_orders")
    if eff_ord is None:
        eff_ord = item.get("eff_ord")
    if eff_ord is None:
        eff_ord = item.get("orders")
    if eff_ord is None:
        m_o = re.search(r"(\d+)\s*单", blob)
        eff_ord = int(m_o.group(1)) if m_o else 0
    else:
        eff_ord = int(_safe_float(eff_ord))

    cvr_adj = _safe_float(item.get("_harvest_cvr_adj") if item.get("_harvest_cvr_adj") is not None else item.get("cvr_adj"), 0.0)
    acos_v = item.get("_harvest_acos") if item.get("_harvest_acos") is not None else item.get("acos")
    if acos_v is None:
        m_a = re.search(r"ACOS\s*=?\s*([0-9]+(?:\.[0-9]+)?)%", blob, re.I)
        acos_f = float(m_a.group(1)) if m_a else (999.0 if eff_ord == 0 else 30.0)
    else:
        acos_f = _safe_float(acos_v, 999.0)

    org_r = item.get("_harvest_org_rank") if item.get("_harvest_org_rank") is not None else item.get("organic_rank")
    if org_r is None:
        m_r = re.search(r"自然位#(\d+)", blob)
        org_rank = int(m_r.group(1)) if m_r else 999
    else:
        org_rank = int(_safe_float(org_r, 999))

    rec_bid = 0.0
    m_b = re.search(r"\$([0-9]+(?:\.[0-9]+)?)", rec_s)
    if m_b:
        rec_bid = float(m_b.group(1))
    elif _safe_float(item.get("current_bid_num")) > 0.0:
        rec_bid = _safe_float(item.get("current_bid_num"))

    return {
        "in_battlecard": 1 if (ent_low and ent_low in battlecard_terms) else 0,
        "eff_ord": max(0, eff_ord),
        "cvr_adj": max(0.0, cvr_adj),
        "acos": acos_f,
        "org_rank": org_rank if org_rank > 0 else 999,
        "rec_bid": rec_bid,
    }


def enforce_harvest_campaign_capacity(
    action_rows: list[dict],
    campaigns: list[dict],
    kws: list[dict],
    *,
    ref_date: date | datetime | str | None = None,
    cfg: dict[str, Any] | None = None,
    battlecard_terms: set[str] | None = None,
    existing_budget_increases: set[str] | dict[str, float] | None = None,
) -> tuple[list[dict], list[dict], dict[str, Any]]:
    """Item #3 & #4: Enforce per-campaign cold-start & budget-structure capacity cap on exact-harvest actions.

    Prevents stuffing 10~25 new exact keywords into a Day-1 or budget-tight exact campaign on a single day.
    Priority order within each target campaign:
      1. `Unpause_Keyword` (traffic blackout recovery)
      2. `Harvest_To_Exact` proven direct winners (sorted by battlecard, eff_ord, cvr_adj, low acos)
      3. `Harvest_To_Exact` core battlecard / ranked terms
      4. `Converge_Harvest_To_Exact`
      5. `Probe_Conflict_To_Exact` (lowest priority so conflict probes NEVER crowd out proven winners)

    Overflow rows are cleanly deferred with `defer_reason = 'HARVEST_CAPACITY_CAP: ...'` ready for `next_cycle_queue.tsv`.
    Returns `(kept_rows, deferred_rows, capacity_summary)`.
    """
    rc = cfg if isinstance(cfg, dict) else DEFAULT_RULE_CONFIG
    min_clk_day = max(2, int(_safe_float(rc.get("harvest_min_clicks_per_kw_day"), 5)))
    new_days = max(1, int(_safe_float(rc.get("harvest_new_camp_days"), 3)))
    new_max = max(1, int(_safe_float(rc.get("harvest_new_camp_max_kws"), 3)))
    warm_days = max(new_days, int(_safe_float(rc.get("harvest_warming_camp_days"), 14)))
    warm_max = max(new_max, int(_safe_float(rc.get("harvest_warming_camp_max_kws"), 5)))
    max_per_cycle = max(1, int(_safe_float(rc.get("harvest_max_new_per_cycle"), 5)))
    bc_terms = {strip_invisible_unicode(t).strip().lower() for t in (battlecard_terms or set()) if strip_invisible_unicode(t).strip()}

    camp_lu: dict[str, dict] = {}
    for c in (campaigns or []):
        if isinstance(c, dict):
            cn = str(c.get("name") or c.get("campaign_name") or "").strip()
            if cn:
                camp_lu[cn] = c

    # Count existing enabled keywords per campaign (exact/phrase/broad)
    existing_enabled_kw_cnt: dict[str, int] = defaultdict(int)
    for k in (kws or []):
        if not isinstance(k, dict):
            continue
        if str(k.get("state") or "enabled").strip().lower() != "enabled":
            continue
        cn_k = str(k.get("campaign_name") or k.get("campaign") or "").strip()
        if cn_k:
            existing_enabled_kw_cnt[cn_k] += 1

    # Detect budget increases (either passed explicitly or present in action_rows)
    bgt_inc_map: dict[str, float] = {}
    if isinstance(existing_budget_increases, dict):
        for k_b, v_b in existing_budget_increases.items():
            bgt_inc_map[str(k_b).strip()] = _safe_float(v_b, 0.0)
    elif isinstance(existing_budget_increases, (set, list, tuple)):
        for k_b in existing_budget_increases:
            bgt_inc_map[str(k_b).strip()] = 0.0
    for r_act in (action_rows or []):
        if str(r_act.get("action_type") or "").strip() == "Increase_Budget":
            cn_b = str(r_act.get("campaign") or "").strip()
            if cn_b:
                m_nb = re.search(r"\$([0-9]+(?:\.[0-9]+)?)", str(r_act.get("recommended_value") or ""))
                bgt_inc_map[cn_b] = float(m_nb.group(1)) if m_nb else bgt_inc_map.get(cn_b, 0.0)

    # Group governed harvest rows by destination campaign
    harvest_by_camp: dict[str, list[tuple[int, dict]]] = defaultdict(list)
    for idx, row in enumerate(action_rows or []):
        act = str(row.get("action_type") or "").strip()
        if act in HARVEST_CAPACITY_ACTIONS:
            cn = str(row.get("campaign") or "").strip()
            if cn:
                harvest_by_camp[cn].append((idx, row))

    if not harvest_by_camp:
        return list(action_rows or []), [], {
            "total_candidates": 0,
            "total_admitted": 0,
            "total_deferred": 0,
            "by_campaign": {},
        }

    admitted_indices: set[int] = set()
    admitted_notes: dict[int, str] = {}
    deferred_rows: list[dict] = []
    by_camp_summary: dict[str, dict[str, Any]] = {}
    total_candidates = 0
    total_admitted = 0

    for dest_camp, indexed_rows in harvest_by_camp.items():
        total_candidates += len(indexed_rows)
        camp_obj = camp_lu.get(dest_camp)
        age_days, age_basis = estimate_campaign_age_days(camp_obj, ref_date=ref_date)
        exist_cnt = existing_enabled_kw_cnt.get(dest_camp, 0)
        dest_tos = _safe_float((camp_obj or {}).get("tos") if (camp_obj or {}).get("tos") is not None else (camp_obj or {}).get("placement_top"), 0.0)
        has_bgt_inc = dest_camp in bgt_inc_map

        inc_bgt_val = bgt_inc_map.get(dest_camp, 0.0)
        raw_bgt = _safe_float((camp_obj or {}).get("budget"), 0.0)
        dest_budget = inc_bgt_val if inc_bgt_val > 0.0 else (raw_bgt if raw_bgt > 0.0 else 20.0)

        raw_tib = _safe_float((camp_obj or {}).get("pct_time_in_budget"), 100.0)
        tib = 100.0 if raw_tib < 0.0 else raw_tib
        oob_hrs = _safe_float((camp_obj or {}).get("avg_over_budget_time"), 0.0)
        is_oob_tight = bool(camp_obj and (tib < 85.0 or oob_hrs >= 1.5) and not has_bgt_inc)

        # Estimate expected effective CPC for keywords entering dest_camp
        camp_cpc = _safe_float((camp_obj or {}).get("cpc_7d")) or _safe_float((camp_obj or {}).get("cpc_3d")) or _safe_float((camp_obj or {}).get("cpc"))
        hints_by_idx: dict[int, dict[str, Any]] = {}
        eff_bids: list[float] = []
        for idx_r, row_r in indexed_rows:
            h = _extract_harvest_rank_hints(row_r, bc_terms)
            hints_by_idx[idx_r] = h
            if h["rec_bid"] > 0.0:
                eff_bids.append(round(h["rec_bid"] * (1.0 + dest_tos / 100.0), 2))
        if camp_cpc > 0.0:
            est_cpc = camp_cpc
        elif eff_bids:
            s_eb = sorted(eff_bids)
            est_cpc = s_eb[len(s_eb) // 2]
        else:
            est_cpc = 0.65
        est_cpc = max(0.25, round(est_cpc, 2))

        per_kw_daily_need = max(3.0, round(est_cpc * min_clk_day, 2))
        budget_cap_total = max(1, int(dest_budget // per_kw_daily_need))

        if is_oob_tight:
            phase_code = "OOB_CONSTRAINED"
            phase_cn = "日内超预算受限态"
            total_cap = min(budget_cap_total, exist_cnt)
            new_slots = 0
        elif age_days is not None and age_days <= new_days:
            phase_code = "NEW_COLD_START"
            phase_cn = "新建冷启动初期"
            total_cap = min(budget_cap_total, new_max)
            new_slots = min(new_max, max(0, total_cap - exist_cnt))
        elif age_days is not None and age_days <= warm_days:
            phase_code = "WARMING_STAGE"
            phase_cn = "冷启动成长期"
            total_cap = min(budget_cap_total, warm_max)
            new_slots = min(3, max(0, total_cap - exist_cnt))
        else:
            phase_code = "MATURE_EXACT"
            phase_cn = "成熟精准仓"
            total_cap = budget_cap_total
            new_slots = min(max_per_cycle, max(0, total_cap - exist_cnt))

        # Rank candidates by priority tier
        def _sort_key(pair: tuple[int, dict]) -> tuple:
            idx_r, row_r = pair
            act_r = str(row_r.get("action_type") or "").strip()
            h = hints_by_idx[idx_r]
            if act_r == "Unpause_Keyword":
                tier = 5
            elif act_r == "Harvest_To_Exact" and h["eff_ord"] >= 1:
                tier = 4
            elif act_r == "Harvest_To_Exact" and (h["in_battlecard"] or h["org_rank"] <= 25):
                tier = 3
            elif act_r in ("Harvest_To_Exact", "Converge_Harvest_To_Exact"):
                tier = 2
            else:  # Probe_Conflict_To_Exact (lowest priority)
                tier = 1
            return (-tier, -h["in_battlecard"], -h["eff_ord"], -h["cvr_adj"], h["acos"], h["org_rank"], idx_r)

        ranked = sorted(indexed_rows, key=_sort_key)
        admitted_list = ranked[:new_slots]
        overflow_list = ranked[new_slots:]
        admitted_cnt = len(admitted_list)
        total_admitted += admitted_cnt

        age_disp = f"{age_days}天" if age_days is not None else "成熟期"
        if age_basis == "VIRTUAL_NEW_CAMPAIGN":
            age_disp = "待新建(0天)"

        cap_tag = (
            f" [预算容量校验: 仓龄{age_disp}/日预算${dest_budget:.0f}/预期CPC ${est_cpc:.2f}, "
            f"现有{exist_cnt}词+本期{admitted_cnt}词≤上限{total_cap}词, 保障≥{min_clk_day}次日点击/词]"
        )
        for idx_a, _ in admitted_list:
            admitted_indices.add(idx_a)
            admitted_notes[idx_a] = cap_tag

        for idx_o, row_o in overflow_list:
            def_row = dict(row_o)
            needed_bgt = round((exist_cnt + admitted_cnt + 1) * per_kw_daily_need, 0)
            if is_oob_tight:
                def_row["defer_reason"] = (
                    f"HARVEST_CAPACITY_CAP: 目标精准仓 {dest_camp} 已处日内超预算(在预算内{tib:.0f}%/断流{oob_hrs:.1f}h)且本期未扩预算，"
                    f"暂不继续塞词，顺延下期队列（扩预算至 >=${max(round(dest_budget * 1.3, 0), needed_bgt):.0f} 或新开主题精准仓后释放）"
                )
            else:
                def_row["defer_reason"] = (
                    f"HARVEST_CAPACITY_CAP: 目标精准仓 {dest_camp} 处于{phase_cn}(仓龄{age_disp}, 日预算${dest_budget:.0f}, "
                    f"预期CPC ${est_cpc:.2f}, 每词保底{min_clk_day}点击需${per_kw_daily_need:.1f}/词/天)，"
                    f"现有{exist_cnt}词+本期放行{admitted_cnt}词已达上限{total_cap}词，顺延下期队列（观察期满或扩预算至 >=${needed_bgt:.0f} 后按序释放）"
                )
            deferred_rows.append(def_row)

        by_camp_summary[dest_camp] = {
            "phase": phase_code,
            "age_days": age_days,
            "age_basis": age_basis,
            "budget": round(dest_budget, 2),
            "est_cpc": est_cpc,
            "per_kw_daily_need": per_kw_daily_need,
            "existing_enabled_kws": exist_cnt,
            "total_cap": total_cap,
            "candidates": len(indexed_rows),
            "admitted": admitted_cnt,
            "deferred": len(overflow_list),
            "is_oob_constrained": is_oob_tight,
        }

    kept_rows: list[dict] = []
    for idx, row in enumerate(action_rows or []):
        act = str(row.get("action_type") or "").strip()
        if act in HARVEST_CAPACITY_ACTIONS and str(row.get("campaign") or "").strip() in harvest_by_camp:
            if idx in admitted_indices:
                r_copy = dict(row)
                tag = admitted_notes.get(idx, "")
                if tag and "[预算容量校验:" not in str(r_copy.get("reason") or ""):
                    r_copy["reason"] = f"{str(r_copy.get('reason') or '').rstrip()}{tag}"
                kept_rows.append(r_copy)
        else:
            kept_rows.append(row)

    summary = {
        "total_candidates": total_candidates,
        "total_admitted": total_admitted,
        "total_deferred": len(deferred_rows),
        "by_campaign": by_camp_summary,
    }
    return kept_rows, deferred_rows, summary


# ---------------------------------------------------------------------------
# Item #8: Theme Cluster Efficiency Aggregator & 3-Layer Harvest Gate
# ---------------------------------------------------------------------------

_THEME_STOP_TOKENS: set[str] = {
    "sp", "sb", "sbv", "sd", "hsa", "exact", "prove", "hero", "manual", "auto",
    "broad", "phrase", "asin", "target", "targets", "comp", "competitor", "defense",
    "research", "discovery", "harvest", "brand", "core", "main", "test", "new",
    "old", "us", "uk", "de", "ca", "fr", "it", "es", "jp", "all",
    "for", "with", "and", "the", "of", "in", "to", "a", "an", "on", "by",
    "best", "top", "pro", "plus", "mini", "small", "large", "big", "portable",
    "electric", "automatic", "rechargeable", "cordless", "wireless", "usb",
    "stainless", "steel", "home", "kitchen", "countertop", "set", "kit",
    "maker", "machine", "device", "unit", "tool", "appliance", "appliances",
}
_THEME_CN_STRIP_RE = re.compile(
    r"(?:手动|自动|精准|广泛|词组|出单词|收割|竞品|防御|探索|发现|品牌|视频|展示|核心|主仓|测词|孤岛|拓展|紧密|宽泛|同类|关联)"
)
_SKU_CODE_TOKEN_RE = re.compile(r"^(?:[a-z]{1,4}\d{2,}[a-z0-9]*|\d+[a-z]*|b0[0-9a-z]{8}|dl\d+[a-z]*|sr|bk|wh|sl|gd|rd|bl|gr)$", re.I)
_THEME_SYNONYM_MAP: dict[str, str] = {
    "cocoa": "chocolate",
    "coco": "chocolate",
}


def _canonicalize_theme_tokens(text: str) -> list[str]:
    norm = normalize_close_variant(text)
    if not norm:
        return []
    out: list[str] = []
    for tok in norm.split():
        mapped = _THEME_SYNONYM_MAP.get(tok, tok)
        if mapped:
            out.append(mapped)
    return out


def _extract_campaign_theme_phrase(camp_name: str) -> str:
    """Extract human theme phrase from a campaign name like 'US-MODEL-A-hot chocolate' -> 'hot chocolate'."""
    if not camp_name:
        return ""
    cleaned = _THEME_CN_STRIP_RE.sub(" ", str(camp_name))
    parts = [p.strip() for p in re.split(r"[-_|/]+", cleaned) if p.strip()]
    cand_phrases: list[str] = []
    for p in parts:
        raw_toks = [t for t in re.findall(r"[a-z0-9]+", p.lower()) if t]
        kept = [
            _THEME_SYNONYM_MAP.get(singularize_token(t), singularize_token(t))
            for t in raw_toks
            if t not in _THEME_STOP_TOKENS and not _SKU_CODE_TOKEN_RE.match(t) and len(t) >= 2
        ]
        if kept:
            cand_phrases.append(" ".join(kept))
    if not cand_phrases:
        return ""
    # Prefer longest meaningful segment (typically the trailing theme phrase)
    cand_phrases.sort(key=lambda s: (len(s.split()), len(s)), reverse=True)
    return cand_phrases[0]


def _empty_channel_bucket() -> dict[str, Any]:
    return {
        "clicks": 0,
        "orders": 0,
        "direct_orders": 0,
        "spend": 0.0,
        "sales": 0.0,
        "direct_sales": 0.0,
        "cpc": 0.0,
        "cvr": 0.0,
        "direct_cvr": 0.0,
        "acos": 0.0,
    }


def _finalize_channel_bucket(b: dict[str, Any]) -> None:
    clk = int(b["clicks"])
    od = int(b["orders"])
    dod = int(b["direct_orders"])
    sp = float(b["spend"])
    sl = float(b["sales"])
    b["spend"] = round(sp, 2)
    b["sales"] = round(sl, 2)
    b["direct_sales"] = round(float(b["direct_sales"]), 2)
    b["cpc"] = round(sp / clk, 2) if clk > 0 else 0.0
    b["cvr"] = round((od / clk) * 100.0, 2) if clk > 0 else 0.0
    b["direct_cvr"] = round((dod / clk) * 100.0, 2) if clk > 0 else 0.0
    b["acos"] = round((sp / sl) * 100.0, 1) if sl > 0.0 else (999.0 if sp > 0.0 else 0.0)


def build_theme_cluster_efficiency_map(
    agg_sts: list[dict] | None,
    kws: list[dict] | None,
    camps: list[dict] | None,
    rules: dict | None = None,
    xydc_map: dict | None = None,
    exact_camp_index: dict[str, dict] | None = None,
    xydc_kw_info: dict | None = None,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Item #8②: Aggregate cross-channel efficiency (`sp_exact`, `sp_discovery`, `sb_sbv`) per theme cluster
    and merge optional Xiyou `get_keyword_info` / `rules.json` `theme_market_cvr` (normalized to 0~100%).

    100% zero-cost and gracefully degrades when `xydc_kw_info` or theme SP history is absent.
    """
    rc = cfg if isinstance(cfg, dict) else resolve_rule_config(rules)
    ex_ratio_thr = _safe_float(rc.get("exact_campaign_min_ratio"), 0.80)
    ex_index = exact_camp_index if isinstance(exact_camp_index, dict) else build_exact_campaign_index(camps, kws, exact_ratio_threshold=ex_ratio_thr)

    camp_lu: dict[str, dict] = {}
    sp_tot_clicks = 0
    sp_tot_orders = 0
    has_active_sp_discovery = False
    for c in (camps or []):
        if not isinstance(c, dict):
            continue
        cn = str(c.get("name") or c.get("campaign_name") or "").strip()
        if not cn:
            continue
        camp_lu[cn] = c
        if not is_non_sp_campaign(c, cn):
            if str(c.get("state") or "enabled").strip().lower() == "enabled":
                sp_tot_clicks += int(_safe_float(c.get("clk") if c.get("clk") is not None else c.get("clicks")))
                sp_tot_orders += int(_safe_float(c.get("ord") if c.get("ord") is not None else c.get("orders")))
                ex_info_c = lookup_exact_campaign_info(cn, ex_index) or {}
                if not ex_info_c.get("is_exact_campaign"):
                    has_active_sp_discovery = True

    if sp_tot_clicks >= 15 and sp_tot_orders > 0:
        portfolio_sp_cvr = round(max(1.0, min(50.0, (sp_tot_orders / sp_tot_clicks) * 100.0)), 2)
    else:
        portfolio_sp_cvr = round(compute_portfolio_base_cvr(camps or []) * 100.0, 2)

    # 1. Build cluster alias lookup (Priority 1: rules theme_clusters; Priority 2: SP exact/themed campaign names & their keywords)
    alias_to_cluster: dict[str, str] = {}
    alias_tokens_list: list[tuple[list[str], str]] = []

    def _register_alias(phrase: str, cluster_name: str) -> None:
        toks = _canonicalize_theme_tokens(phrase)
        if not toks:
            return
        key_p = " ".join(toks)
        if key_p not in alias_to_cluster:
            alias_to_cluster[key_p] = cluster_name
            alias_tokens_list.append((toks, cluster_name))

    for cl_name, phrases in (rc.get("theme_clusters") or {}).items():
        cl_norm = str(cl_name).strip().lower()
        if not cl_norm:
            continue
        _register_alias(cl_norm, cl_norm)
        for ph in (phrases or []):
            _register_alias(str(ph), cl_norm)

    # Index themed SP exact campaigns (both enabled and paused so historical exact themes are captured!)
    camp_to_theme: dict[str, str] = {}
    for cn, c_obj in camp_lu.items():
        if is_non_sp_campaign(c_obj, cn):
            continue
        ex_i = lookup_exact_campaign_info(cn, ex_index) or {}
        if not ex_i.get("is_exact_campaign"):
            continue
        theme_p = _extract_campaign_theme_phrase(cn)
        if theme_p:
            camp_to_theme[cn] = theme_p
            _register_alias(theme_p, theme_p)

    # Also register exact keywords inside themed SP exact campaigns as aliases of that campaign's theme
    for k in (kws or []):
        if not isinstance(k, dict):
            continue
        cn_k = str(k.get("campaign_name") or k.get("campaign") or "").strip()
        if cn_k in camp_to_theme:
            kt = strip_invisible_unicode(k.get("keyword_text") or k.get("targeting_text") or "").strip().lower()
            if kt:
                _register_alias(kt, camp_to_theme[cn_k])

    # Longest token sequences match first
    alias_tokens_list.sort(key=lambda kv: (len(kv[0]), len(" ".join(kv[0]))), reverse=True)

    def _resolve_cluster(query_text: str, camp_name_hint: str = "") -> str:
        ql = strip_invisible_unicode(query_text).strip().lower()
        q_toks = _canonicalize_theme_tokens(ql)
        if q_toks:
            q_join = " ".join(q_toks)
            if q_join in alias_to_cluster:
                return alias_to_cluster[q_join]
            q_set = set(q_toks)
            for a_toks, cl_n in alias_tokens_list:
                n_a = len(a_toks)
                if n_a <= len(q_toks):
                    # Contiguous subsequence match first
                    for i in range(len(q_toks) - n_a + 1):
                        if q_toks[i : i + n_a] == a_toks:
                            return cl_n
                if n_a >= 2 and set(a_toks).issubset(q_set):
                    return cl_n
        if camp_name_hint and camp_name_hint in camp_to_theme:
            return camp_to_theme[camp_name_hint]
        # Priority 3 fallback: distinctive non-generic tokens (up to 2)
        dist = [t for t in q_toks if t not in _THEME_STOP_TOKENS and len(t) >= 3 and not t.isdigit()]
        if len(dist) >= 2:
            return " ".join(dist[:2])
        if len(dist) == 1:
            return dist[0]
        return " ".join(q_toks[:2]) if q_toks else ""

    # 2. Parse optional xydc_kw_info (supports both {"keywords": {kw: {...}}} and flat {kw: {...}})
    query_market_cvr: dict[str, float] = {}
    kw_info_src: dict[str, Any] = {}
    if isinstance(xydc_kw_info, dict):
        if isinstance(xydc_kw_info.get("keywords"), dict):
            kw_info_src = xydc_kw_info["keywords"]
        else:
            kw_info_src = {k: v for k, v in xydc_kw_info.items() if isinstance(v, dict)}
    for raw_k, info_v in kw_info_src.items():
        if not isinstance(info_v, dict):
            continue
        kl = strip_invisible_unicode(info_v.get("keyword") or raw_k).strip().lower()
        if not kl:
            continue
        m_cvr_raw = None
        for ck in ("market_cvr", "purchaseRate", "purchase_rate", "conversionRate", "conversion_rate", "cvr"):
            if info_v.get(ck) is not None and str(info_v.get(ck)).strip() not in ("", "--", "None", "null"):
                m_cvr_raw = _safe_float(info_v.get(ck), -1.0)
                if m_cvr_raw > 0.0:
                    break
        if m_cvr_raw is not None and m_cvr_raw > 0.0:
            if m_cvr_raw <= 1.0:
                m_cvr_raw = round(m_cvr_raw * 100.0, 2)
            query_market_cvr[kl] = max(0.5, min(80.0, round(m_cvr_raw, 2)))

    # 3. Aggregate per-cluster channel metrics + per-query SP stats
    clusters: dict[str, dict[str, Any]] = {}
    query_to_cluster: dict[str, str] = {}
    query_sp_stats: dict[str, dict[str, Any]] = {}

    def _get_cluster_slot(cl_name: str) -> dict[str, Any]:
        slot = clusters.get(cl_name)
        if slot is None:
            slot = {
                "sp_exact": _empty_channel_bucket(),
                "sp_discovery": _empty_channel_bucket(),
                "sb_sbv": _empty_channel_bucket(),
                "market_cvr": None,
                "_market_cvr_vals": [],
                "keywords": set(),
                "campaigns": set(),
            }
            clusters[cl_name] = slot
        return slot

    def _add_to_bucket(b: dict[str, Any], clk: int, od: int, dod: int, sp: float, sl: float, dsl: float) -> None:
        b["clicks"] += clk
        b["orders"] += od
        b["direct_orders"] += dod
        b["spend"] += sp
        b["sales"] += sl
        b["direct_sales"] += dsl

    def _add_query_sp(ql: str, clk: int, od: int, dod: int, sp: float, sl: float, dsl: float) -> None:
        slot = query_sp_stats.get(ql)
        if slot is None:
            slot = _empty_channel_bucket()
            query_sp_stats[ql] = slot
        _add_to_bucket(slot, clk, od, dod, sp, sl, dsl)

    # 3a. Aggregate SP Exact from `kws` (authoritative keyword-level exact stats; avoid double-counting with agg_sts)
    sp_exact_camps_seen_in_kws: set[str] = set()
    for k in (kws or []):
        if not isinstance(k, dict):
            continue
        kt = strip_invisible_unicode(k.get("keyword_text") or k.get("targeting_text") or "").strip().lower()
        if not kt:
            continue
        cn_k = str(k.get("campaign_name") or k.get("campaign") or "").strip()
        c_obj_k = camp_lu.get(cn_k) or {}
        if is_non_sp_campaign(c_obj_k, cn_k):
            continue
        mt_k = _norm_kw_match_type(k.get("match_type") or k.get("match"))
        ex_i_k = lookup_exact_campaign_info(cn_k, ex_index) or {}
        is_ex_row = bool(ex_i_k.get("is_exact_campaign") or mt_k == "exact")
        if not is_ex_row:
            continue
        sp_exact_camps_seen_in_kws.add(cn_k)
        cl = _resolve_cluster(kt, camp_name_hint=cn_k)
        if not cl:
            continue
        query_to_cluster[kt] = cl
        clk = int(_safe_float(k.get("clicks")))
        od = int(_safe_float(k.get("orders")))
        di = int(_safe_float(k.get("direct_orders")))
        ind = int(_safe_float(k.get("indirect_orders")))
        eff_di = di if (di + ind) > 0 else od
        sp = _safe_float(k.get("spends") if k.get("spends") is not None else (k.get("spend") or k.get("cost")))
        sl = _safe_float(k.get("sales"))
        dsl = _safe_float(k.get("direct_sales")) or (sl if ind == 0 else round(sl * eff_di / max(1, di + ind), 2))
        c_slot = _get_cluster_slot(cl)
        _add_to_bucket(c_slot["sp_exact"], clk, od, eff_di, sp, sl, dsl)
        c_slot["keywords"].add(kt)
        if cn_k:
            c_slot["campaigns"].add(cn_k)
        _add_query_sp(kt, clk, od, eff_di, sp, sl, dsl)

    # 3b. Aggregate Discovery & SB/SBV (and fallback SP Exact if absent from kws) from `agg_sts`
    for r in (agg_sts or []):
        if not isinstance(r, dict):
            continue
        ql = strip_invisible_unicode(r.get("ql") or r.get("query") or "").strip().lower()
        if not ql or re.fullmatch(r"b0[0-9a-z]{8}", ql):
            continue
        cn_r = str(r.get("campaign_name") or "").strip()
        c_obj_r = camp_lu.get(cn_r) or {}
        non_sp = bool(r.get("is_non_sp")) or is_non_sp_campaign(c_obj_r, cn_r)
        cl = _resolve_cluster(ql, camp_name_hint=cn_r)
        if not cl:
            continue
        query_to_cluster[ql] = cl
        clk = int(_safe_float(r.get("clicks")))
        od = int(_safe_float(r.get("orders")))
        di = int(_safe_float(r.get("direct_orders")))
        ind = int(_safe_float(r.get("indirect_orders")))
        eff_di = di if ((not non_sp) and (di + ind) > 0) else (0 if non_sp else od)
        sp = _safe_float(r.get("spends") if r.get("spends") is not None else (r.get("spend") or r.get("cost")))
        sl = _safe_float(r.get("sales"))
        dsl = _safe_float(r.get("direct_sales")) if not non_sp else 0.0
        if not non_sp and dsl <= 0.0 and eff_di > 0:
            dsl = sl if ind == 0 else round(sl * eff_di / max(1, di + ind), 2)

        c_slot = _get_cluster_slot(cl)
        c_slot["keywords"].add(ql)
        if cn_r:
            c_slot["campaigns"].add(cn_r)

        if non_sp:
            _add_to_bucket(c_slot["sb_sbv"], clk, od, 0, sp, sl, 0.0)
        else:
            ex_i_r = lookup_exact_campaign_info(cn_r, ex_index) or {}
            if ex_i_r.get("is_exact_campaign"):
                if cn_r not in sp_exact_camps_seen_in_kws:
                    _add_to_bucket(c_slot["sp_exact"], clk, od, eff_di, sp, sl, dsl)
                    _add_query_sp(ql, clk, od, eff_di, sp, sl, dsl)
            else:
                has_active_sp_discovery = True
                _add_to_bucket(c_slot["sp_discovery"], clk, od, eff_di, sp, sl, dsl)
                _add_query_sp(ql, clk, od, eff_di, sp, sl, dsl)

    # 3c. Attach market_cvr to clusters & finalize all buckets
    for ql, mcvr in query_market_cvr.items():
        cl_m = query_to_cluster.get(ql) or _resolve_cluster(ql)
        if cl_m:
            query_to_cluster.setdefault(ql, cl_m)
            _get_cluster_slot(cl_m)["_market_cvr_vals"].append(mcvr)

    static_theme_cvr = rc.get("theme_market_cvr") or {}
    for cl_name, cl_data in clusters.items():
        _finalize_channel_bucket(cl_data["sp_exact"])
        _finalize_channel_bucket(cl_data["sp_discovery"])
        _finalize_channel_bucket(cl_data["sb_sbv"])
        vals = cl_data.pop("_market_cvr_vals", [])
        if cl_name in static_theme_cvr:
            cl_data["market_cvr"] = float(static_theme_cvr[cl_name])
        else:
            # Check normalized key match in static_theme_cvr
            matched_static = None
            cl_toks_s = set(_canonicalize_theme_tokens(cl_name))
            for sk, sv in static_theme_cvr.items():
                sk_toks = set(_canonicalize_theme_tokens(sk))
                if sk_toks and (sk_toks == cl_toks_s or sk_toks.issubset(cl_toks_s)):
                    matched_static = float(sv)
                    break
            if matched_static is not None:
                cl_data["market_cvr"] = matched_static
            elif vals:
                cl_data["market_cvr"] = round(sum(vals) / len(vals), 2)
        cl_data["keywords"] = sorted(cl_data["keywords"])
        cl_data["campaigns"] = sorted(cl_data["campaigns"])

    for q_sp in query_sp_stats.values():
        _finalize_channel_bucket(q_sp)

    return {
        "clusters": clusters,
        "query_to_cluster": query_to_cluster,
        "query_market_cvr": query_market_cvr,
        "query_sp_stats": query_sp_stats,
        "portfolio_sp_cvr": portfolio_sp_cvr,
        "has_active_sp_discovery": has_active_sp_discovery,
        "cluster_aliases": alias_to_cluster,
    }


def evaluate_harvest_three_layer_gate(
    *,
    query: str,
    orig_is_non_sp: bool = False,
    orig_orders: int = 0,
    orig_clicks: int = 0,
    orig_spend: float = 0.0,
    orig_sales: float = 0.0,
    orig_cpc: float = 0.0,
    expected_exact_cpc: float = 0.0,
    eval_target_acos: float = 25.0,
    avg_price: float = 25.0,
    stage_mode: str = "GROWTH",
    org_rank: int | None = None,
    delta_or: int | None = None,
    organic_share_pct: float | None = None,
    sbv_rank: int | None = None,
    theme_eff_map: dict[str, Any] | None = None,
    port_attr: dict[str, Any] | None = None,
    scaled_thresholds: dict[str, Any] | None = None,
    cfg: dict[str, Any] | None = None,
    source_context: str = "branch_d",
) -> dict[str, Any]:
    """Item #8: Unified 3-Layer Business Verification Gate for SP Exact Harvesting / Unpausing / Blindspots.

    - Layer 1 (`L1_CROSS_TYPE_SBV`): Blocks cross-type SB/SBV/SD (14d attribution) -> SP Exact harvesting
      unless THIS query has real SP direct conversion proof (gracefully bypassed if portfolio has 0 SP discovery).
    - Layer 2 (`L2_THEME_CLUSTER_SP_INEFFICIENT` / `L2_LOW_MARKET_CVR`): Evaluates theme-cluster SP Exact &
      SP Discovery efficiency vs portfolio SP baseline, plus optional Xiyou/rules `market_cvr` break-even CPC check.
    - Layer 3 (`L3_TOP_ORGANIC_ALREADY_COVERED`): Prevents forcing high-CPC SP Exact on terms already holding
      stable Top-5 organic rank + high organic share (>=65%) that are profitably covered by low-cost discovery/SBV.

    Returns `{"allowed": bool, "blocked_layer": str, "reason": str, "cluster": str, "metrics": dict}`.
    """
    ql = strip_invisible_unicode(query).strip().lower()
    rc = cfg if isinstance(cfg, dict) else DEFAULT_RULE_CONFIG
    st = scaled_thresholds if isinstance(scaled_thresholds, dict) else {}
    te = theme_eff_map if isinstance(theme_eff_map, dict) else {}
    pa = port_attr if isinstance(port_attr, dict) else {}

    t_acos = max(1.0, _safe_float(eval_target_acos, 25.0))
    prior_k = _safe_float(st.get("cvr_prior_k"), _safe_float(rc.get("cvr_prior_k"), 20.0))
    fail_clicks = int(_safe_float(st.get("fail_test_clicks"), 25))
    portfolio_sp_cvr = _safe_float(te.get("portfolio_sp_cvr"), _safe_float(st.get("cvr_base_pct"), 8.0))
    has_sp_disc = bool(te.get("has_active_sp_discovery", True))

    # Resolve cluster for query
    clusters = te.get("clusters") if isinstance(te.get("clusters"), dict) else {}
    q_to_cl = te.get("query_to_cluster") if isinstance(te.get("query_to_cluster"), dict) else {}
    cl_aliases = te.get("cluster_aliases") if isinstance(te.get("cluster_aliases"), dict) else {}
    cluster = q_to_cl.get(ql, "")
    if not cluster and ql and cl_aliases:
        q_toks = _canonicalize_theme_tokens(ql)
        q_join = " ".join(q_toks)
        if q_join in cl_aliases:
            cluster = cl_aliases[q_join]
        else:
            q_set = set(q_toks)
            for al_k, cl_v in sorted(cl_aliases.items(), key=lambda kv: len(kv[0]), reverse=True):
                a_toks = al_k.split()
                if a_toks and (al_k in q_join or (len(a_toks) >= 2 and set(a_toks).issubset(q_set))):
                    cluster = cl_v
                    break
    cl_data = clusters.get(cluster) if cluster else None

    # Gather SP direct proof for this query (merge query_sp_stats + port_attr)
    q_sp_lu = (te.get("query_sp_stats") or {}).get(ql) or {}
    sp_clk = max(int(_safe_float(q_sp_lu.get("clicks"))), int(_safe_float(pa.get("sp_clicks"))))
    sp_dir_ord = max(int(_safe_float(q_sp_lu.get("direct_orders"))), int(_safe_float(pa.get("sp_direct_orders"))))
    if sp_dir_ord == 0 and not pa.get("sp_has_split") and int(_safe_float(pa.get("sp_orders"))) > 0:
        sp_dir_ord = int(_safe_float(pa.get("sp_orders")))
    sp_spend = max(_safe_float(q_sp_lu.get("spend")), _safe_float(pa.get("sp_spend")))
    sp_dir_sales = max(_safe_float(q_sp_lu.get("direct_sales")), _safe_float(pa.get("sp_direct_sales")))
    if sp_dir_sales <= 0.0 and sp_dir_ord > 0:
        sp_dir_sales = max(_safe_float(q_sp_lu.get("sales")), _safe_float(pa.get("sp_sales")))
    sp_cvr_adj = calc_smoothed_cvr(sp_dir_ord, sp_clk, max(0.01, portfolio_sp_cvr / 100.0), prior_k) if sp_clk > 0 else 0.0
    sp_acos = round((sp_spend / sp_dir_sales) * 100.0, 1) if (sp_spend > 0.0 and sp_dir_sales > 0.0) else (999.0 if sp_spend > 0.0 else 0.0)

    metrics: dict[str, Any] = {
        "cluster": cluster,
        "portfolio_sp_cvr": portfolio_sp_cvr,
        "sp_clicks": sp_clk,
        "sp_direct_orders": sp_dir_ord,
        "sp_cvr_adj": sp_cvr_adj,
        "sp_acos": sp_acos,
        "org_rank": org_rank,
        "organic_share_pct": organic_share_pct,
    }

    # ---- Layer 1: Cross-Ad-Type Gate (SB/SBV/SD 14d != SP 7d Exact) ----
    if orig_is_non_sp and has_sp_disc:
        min_sp_cvr = max(5.0, round(portfolio_sp_cvr * 0.65, 2))
        has_sp_proof = (
            sp_dir_ord >= 1
            and sp_cvr_adj >= min_sp_cvr
            and (sp_spend <= 0.0 or sp_acos <= t_acos * 1.15)
        )
        if not has_sp_proof:
            sp_desc = (
                f"同词SP侧直接单={sp_dir_ord}/{sp_clk}点击(平滑CVR {sp_cvr_adj:.1f}% vs 门槛 {min_sp_cvr:.1f}%, SP ACOS {sp_acos:.1f}%)"
                if sp_clk > 0
                else "同词在SP渠道尚无任何本品直接转化交叉印证"
            )
            return {
                "allowed": False,
                "blocked_layer": "L1_CROSS_TYPE_SBV",
                "reason": (
                    f"[L1跨广告类型门禁拦截] 源仓为SB/SBV/SD(14天归因)，不可直接当作SP精准(7天归因)转化效率搬运；"
                    f"{sp_desc}，建议继续由SBV承接观察、待SP侧验证直接转化后再开精准仓"
                ),
                "cluster": cluster,
                "metrics": metrics,
            }

    # ---- Layer 2: Theme Cluster SP Efficiency & Optional Market CVR Gate ----
    if cl_data:
        sp_ex = cl_data.get("sp_exact") or {}
        sp_di = cl_data.get("sp_discovery") or {}
        ex_clk = int(_safe_float(sp_ex.get("clicks")))
        ex_od = int(_safe_float(sp_ex.get("orders")))
        ex_cvr = _safe_float(sp_ex.get("cvr"))
        ex_acos = _safe_float(sp_ex.get("acos"))
        ex_cpc = _safe_float(sp_ex.get("cpc"))
        di_clk = int(_safe_float(sp_di.get("clicks")))
        di_od = int(_safe_float(sp_di.get("orders")))
        di_cvr = _safe_float(sp_di.get("cvr"))
        di_acos = _safe_float(sp_di.get("acos"))
        di_cpc = _safe_float(sp_di.get("cpc"))
        metrics.update({
            "cluster_sp_exact_clicks": ex_clk,
            "cluster_sp_exact_cvr": ex_cvr,
            "cluster_sp_exact_acos": ex_acos,
            "cluster_sp_exact_cpc": ex_cpc,
            "cluster_sp_disc_clicks": di_clk,
            "cluster_sp_disc_cvr": di_cvr,
            "cluster_sp_disc_acos": di_acos,
        })

        min_ex_clk = max(20, min(fail_clicks, 25))
        cvr_floor_ex = min(round(portfolio_sp_cvr * 0.60, 2), 6.0)
        ex_low_cvr_bleed = (
            ex_clk >= min_ex_clk
            and ex_cvr < cvr_floor_ex
            and (ex_od == 0 or ex_acos > t_acos * 1.15 or (orig_is_non_sp and ex_acos > t_acos * 1.05))
        )
        ex_worse_than_disc = (
            ex_clk >= min_ex_clk
            and di_clk >= 10
            and di_cpc > 0.0
            and ex_cpc > di_cpc * 1.20
            and ex_cvr <= di_cvr
            and ex_acos > t_acos
        )
        if ex_low_cvr_bleed or ex_worse_than_disc:
            return {
                "allowed": False,
                "blocked_layer": "L2_THEME_CLUSTER_SP_INEFFICIENT",
                "reason": (
                    f"[L2主题仓效率对比拦截] 词群 '{cluster}' 同主题SP精准仓已有{ex_clk}点击实测仅"
                    f"CVR {ex_cvr:.2f}% (全盘SP基准 {portfolio_sp_cvr:.1f}%) / ACOS {ex_acos:.1f}% / CPC ${ex_cpc:.2f}，"
                    "证明该主题词群单独铺SP精准经济性不足，阻断继续向SP精准仓扩词"
                ),
                "cluster": cluster,
                "metrics": metrics,
            }

        disc_inefficient = (
            di_clk >= 15
            and di_cvr < round(portfolio_sp_cvr * 0.55, 2)
            and (di_od == 0 or di_acos > t_acos * 1.30)
            and (orig_is_non_sp or orig_orders == 0)
        )
        if disc_inefficient:
            return {
                "allowed": False,
                "blocked_layer": "L2_THEME_CLUSTER_SP_INEFFICIENT",
                "reason": (
                    f"[L2主题词群SP低效拦截] 词群 '{cluster}' 在SP发现仓已有{di_clk}点击仅CVR {di_cvr:.2f}% / "
                    f"ACOS {di_acos:.1f}%（显著弱于全盘SP基准 {portfolio_sp_cvr:.1f}%），暂不单独建SP精准仓"
                ),
                "cluster": cluster,
                "metrics": metrics,
            }

    # L2B: Optional Xiyou / rules.json market_cvr economic gate (gracefully skipped when absent)
    q_mcvr_lu = te.get("query_market_cvr") if isinstance(te.get("query_market_cvr"), dict) else {}
    market_cvr = q_mcvr_lu.get(ql)
    if market_cvr is None and cl_data:
        market_cvr = cl_data.get("market_cvr")
    if market_cvr is not None and _safe_float(market_cvr) > 0.0:
        mcvr_f = _safe_float(market_cvr)
        be_cpc_market = round((t_acos / 100.0) * max(1.0, _safe_float(avg_price, 25.0)) * (mcvr_f / 100.0), 2)
        ref_exact_cpc = expected_exact_cpc if expected_exact_cpc > 0.0 else orig_cpc
        metrics["market_cvr"] = mcvr_f
        metrics["market_be_cpc"] = be_cpc_market
        if mcvr_f < max(7.0, round(portfolio_sp_cvr * 0.50, 2)) and ref_exact_cpc > 0.0 and be_cpc_market < ref_exact_cpc:
            return {
                "allowed": False,
                "blocked_layer": "L2_LOW_MARKET_CVR",
                "reason": (
                    f"[L2市场CVR经济性拦截] 词群 '{cluster or ql}' 市场基准CVR仅 {mcvr_f:.1f}% "
                    f"(低于全盘SP基准 {portfolio_sp_cvr:.1f}%)，按目标ACOS {t_acos:.1f}% 推算保本CPC仅 ${be_cpc_market:.2f} "
                    f"< 预期SP精准CPC ${ref_exact_cpc:.2f}，不建议单铺SP精准仓"
                ),
                "cluster": cluster,
                "metrics": metrics,
            }

    # ---- Layer 3: Top-5 Stable Organic + High Organic Share Guard ----
    top_or_cap = int(_safe_float(rc.get("harvest_top_organic_rank_cap"), 5))
    top_org_share = _safe_float(rc.get("harvest_top_organic_share_pct"), 65.0)
    if (
        org_rank is not None
        and 1 <= int(org_rank) <= top_or_cap
        and organic_share_pct is not None
        and float(organic_share_pct) >= top_org_share
        and (delta_or is None or int(delta_or) > -3)
        and str(stage_mode or "").upper() != "LAUNCH"
    ):
        orig_acos = round((orig_spend / orig_sales) * 100.0, 1) if (orig_spend > 0.0 and orig_sales > 0.0) else 999.0
        pa_sp_ord = int(_safe_float(pa.get("sp_direct_orders"))) or (int(_safe_float(pa.get("sp_orders"))) if not pa.get("sp_has_split") else 0)
        pa_sb_ord = int(_safe_float(pa.get("sb_orders")))
        pa_sp_acos = round((_safe_float(pa.get("sp_spend")) / _safe_float(pa.get("sp_sales"))) * 100.0, 1) if _safe_float(pa.get("sp_sales")) > 0.0 else 999.0
        pa_sb_acos = round((_safe_float(pa.get("sb_spend")) / _safe_float(pa.get("sb_sales"))) * 100.0, 1) if _safe_float(pa.get("sb_sales")) > 0.0 else 999.0
        covered_profitably = (
            (orig_orders >= 1 and orig_acos <= t_acos)
            or (pa_sp_ord >= 1 and pa_sp_acos <= t_acos)
            or (pa_sb_ord >= 1 and pa_sb_acos <= t_acos)
            or (sbv_rank is not None and int(sbv_rank) <= 10)
        )
        would_inflate_cpc = bool(expected_exact_cpc > 0.0 and orig_cpc > 0.0 and expected_exact_cpc > orig_cpc * 1.15)
        ctx_low = str(source_context or "branch_d").strip().lower()

        if ctx_low in ("branch_c_else_throttle", "branch_c_else_elevate") and orig_orders == 0:
            return {
                "allowed": False,
                "blocked_layer": "L3_TOP_ORGANIC_ALREADY_COVERED",
                "reason": (
                    f"[L3自然稳占拦截] 该词自然位已稳居 #{org_rank}(≤#{top_or_cap}) 且自然流量占比高达 {organic_share_pct:.1f}% "
                    f"(≥{top_org_share:.0f}%，无滑坡)，宽泛仓0单耗损不应误判为盲区硬开SP精准抬高CPC"
                ),
                "cluster": cluster,
                "metrics": metrics,
            }
        if ctx_low == "blindspot" and (covered_profitably or float(organic_share_pct) >= max(75.0, top_org_share)):
            return {
                "allowed": False,
                "blocked_layer": "L3_TOP_ORGANIC_ALREADY_COVERED",
                "reason": (
                    f"[L3自然稳占·非真实盲区] 自然位已稳居 #{org_rank}、自然占比 {organic_share_pct:.1f}%"
                    + ("且低价宽泛/SBV已盈利覆盖" if covered_profitably else "")
                    + "，硬铺高价SP精准反而抬CPC稀释AdCVR，豁免盲区建仓"
                ),
                "cluster": cluster,
                "metrics": metrics,
            }
        exact_much_cheaper = bool(expected_exact_cpc > 0.0 and orig_cpc > 0.0 and expected_exact_cpc <= orig_cpc * 0.85)
        if covered_profitably and not exact_much_cheaper:
            return {
                "allowed": False,
                "blocked_layer": "L3_TOP_ORGANIC_ALREADY_COVERED",
                "reason": (
                    f"[L3自然稳占+低价已覆盖拦截] 自然位已稳居 #{org_rank}（自然占比 {organic_share_pct:.1f}%≥{top_org_share:.0f}%，未滑坡），"
                    f"且低价探索/SBV已盈利承接；另开SP精准预计抬升CPC并稀释AdCVR，保持现有低价覆盖"
                ),
                "cluster": cluster,
                "metrics": metrics,
            }

    return {
        "allowed": True,
        "blocked_layer": "",
        "reason": "",
        "cluster": cluster,
        "metrics": metrics,
    }


# ---------------------------------------------------------------------------
# Item #10: Manual Operation-Log Cooldown & Dayparting Auto-Edit Classifier
# ---------------------------------------------------------------------------

_OP_LOG_AUTO_MODULES: frozenset[str] = frozenset({
    "ruleengine",
    "timingtactics",
    "timingtask",
    "timingtasknew",
    "grabposition",
    "stepbudget",
    "customset",
})

_OP_LOG_MANUAL_BASE_BID_RE = re.compile(
    r"(?:timing_base_value|分时基准|基准竞价|分时基础竞价|基础竞价基准)",
    re.IGNORECASE,
)

_OP_LOG_AUTO_SOURCE_RE = re.compile(
    r"(?:分时|定时|调价策略|自动规则|规则引擎|智能调价|智能规则|自动调价|卡位策略|自动卡位|"
    r"阶梯预算|预算规则|自动化规则|AI调价|AI托管|领星规则|策略执行|任务执行|"
    r"(?<![a-z])daypart(?:ing)?(?![a-z])|(?<![a-z])schedul(?:e|ed|ing)(?![a-z])|"
    r"(?<![a-z])timing_?strateg(?:y|ies)(?![a-z])|(?<![a-z])timing_?tactic(?:s)?(?![a-z])|"
    r"(?<![a-z])timing_?task(?:new)?(?![a-z])|(?<![a-z])auto_?rule(?:s)?(?![a-z])|"
    r"(?<![a-z])automation(?![a-z])|(?<![a-z])rule_?engine(?![a-z])|"
    r"(?<![a-z])grab_?position(?![a-z])|(?<![a-z])step_?budget(?![a-z])|"
    r"(?<![a-z])bid_?rule(?![a-z])|(?<![a-z])smart_?bid(?![a-z])|"
    r"(?<![a-z])ai_?bid(?![a-z])|(?<![a-z])autopilot(?![a-z]))",
    re.IGNORECASE,
)

_OP_LOG_OOB_NOISE_RE = re.compile(
    r"^(?:在预算内|超预算|超出预算|预算已用尽|恢复预算|out\s*of\s*budget|in\s*budget|budget\s*exhausted)$",
    re.IGNORECASE,
)

_OP_LOG_ARROW_SPLIT_RE = re.compile(
    r"\s*(?:-->|->|=>|→|修改为|调整为|变更为|改为|\bto\b)\s*",
    re.IGNORECASE,
)

_OP_LOG_PREFIX_FROM_RE = re.compile(r"^(?:由|从|from)\s+", re.IGNORECASE)

_OP_LOG_VALID_SUCCESS_CODES: frozenset[str] = frozenset({"", "SUCCESS", "1", "0", "200"})


def _flatten_op_log_text(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return val
    if isinstance(val, list):
        return " ".join(_flatten_op_log_text(x) for x in val if x is not None)
    if isinstance(val, dict):
        return " ".join(f"{k}:{_flatten_op_log_text(v)}" for k, v in val.items() if v is not None)
    return str(val)


def is_automated_dayparting_or_rule_op_log(row: dict) -> bool:
    """Item #10: Detect automated LingXing dayparting / scheduled / rule-engine / AI bid-strategy logs.

    Explicitly preserves:
    - Manual edits to dayparting base bid (`timing_base_value` / `分时基准` / `基准竞价`)
    - Genuine Seller Central logs (`亚马逊日志` / `亚马逊或其他工具` / `Amazon` / `Seller Central`)
    - LingXing manual UI / bulk edits (`WebPage` / `手动` / `人工` / `批量` / human username)
    - Never inspects `campaigns_name` / `expression` / `searchtext` so campaign names containing '分时' don't false-positive.
    """
    if not isinstance(row, dict):
        return False

    logs_blob = " ".join(
        _flatten_op_log_text(row.get(k))
        for k in ("new_logs", "old_logs", "operate_desc", "remark", "api_url", "method", "operate_type")
    )
    # Explicit manual edit of dayparting base bid template is a genuine manual change!
    if _OP_LOG_MANUAL_BASE_BID_RE.search(logs_blob):
        return False

    mod_raw = str(row.get("module_name") or row.get("module") or "").strip().lower()
    if mod_raw in _OP_LOG_AUTO_MODULES:
        return True

    prov_blob = " ".join(
        _flatten_op_log_text(row.get(k))
        for k in (
            "module_name", "module", "from_source", "source", "operate_source",
            "operator", "user_name", "operate_user", "method", "remark",
            "api_url", "operate_desc", "new_logs", "old_logs",
        )
    )
    if not prov_blob.strip():
        return False
    return bool(_OP_LOG_AUTO_SOURCE_RE.search(prov_blob))


def _parse_op_log_datetime(val: Any, *, convert_cst_to_pst: bool = False) -> datetime | None:
    if val is None or val == "":
        return None
    if isinstance(val, datetime):
        dt_v = val
        if dt_v.tzinfo is not None:
            if convert_cst_to_pst:
                dt_v = dt_v.astimezone(timezone(timedelta(hours=-8)))
            return dt_v.replace(tzinfo=None)
        return (dt_v - timedelta(hours=16)) if convert_cst_to_pst else dt_v
    if isinstance(val, date):
        return datetime(val.year, val.month, val.day)
    if isinstance(val, (int, float)):
        fv = float(val)
        if not math.isfinite(fv) or fv <= 0:
            return None
        if fv >= 1e12:
            fv = fv / 1000.0
        if fv >= 1e9:
            try:
                tz_target = timezone(timedelta(hours=-8)) if convert_cst_to_pst else timezone.utc
                return datetime.fromtimestamp(fv, tz=tz_target).replace(tzinfo=None)
            except Exception:
                return None
        return None

    s = str(val).strip()
    if not s:
        return None
    has_explicit_cst = bool(re.search(r"\+08:?00$", s))
    has_explicit_tz = bool(re.search(r"(?:Z|[+-]\d{2}:?\d{2})$", s, re.I))
    if has_explicit_tz:
        iso_s = re.sub(r"Z$", "+00:00", s, flags=re.I).replace("/", "-")
        try:
            dt_tz = datetime.fromisoformat(iso_s)
            if convert_cst_to_pst or has_explicit_cst:
                dt_tz = dt_tz.astimezone(timezone(timedelta(hours=-8)))
            return dt_tz.replace(tzinfo=None)
        except Exception:
            pass

    s_norm = s.replace("T", " ").replace("/", "-")
    s_norm = re.sub(r"\.\d+$", "", s_norm)
    for fmt, slen, has_time in (
        ("%Y-%m-%d %H:%M:%S", 19, True),
        ("%Y-%m-%d %H:%M", 16, True),
        ("%Y-%m-%d", 10, False),
    ):
        try:
            parsed = datetime.strptime(s_norm[:slen], fmt)
            if convert_cst_to_pst and has_time:
                parsed = parsed - timedelta(hours=16)
            return parsed
        except Exception:
            continue
    return None


def _clean_op_id(val: Any) -> str:
    s = str(val or "").strip()
    return "" if s.lower() in ("", "none", "null", "0") else s


def _detect_op_object_kind(row: dict) -> str:
    op_obj = str(row.get("operate_object") or "").strip().lower()
    r_type = str(row.get("type") or "").strip().lower()
    api_url = str(row.get("api_url") or "").strip()
    ent_raw = str(row.get("entity_type") or "").strip()

    # Hard-drop negatives and unsupported entities
    if (
        "neg" in op_obj
        or "neg" in r_type
        or "否定" in api_url
        or "否定" in ent_raw
    ):
        return ""
    if op_obj in ("product_ad", "audience", "profile", "portfolio") or r_type in ("productads", "product_ad", "audiences"):
        return ""

    if op_obj == "keyword" or r_type in ("keywords", "keyword", "spkeywords") or ("关键词" in api_url and "否定" not in api_url):
        return "keyword"
    if op_obj == "product_target" or r_type in ("targets", "producttargets", "product_target", "sptargets") or "商品投放" in api_url:
        return "product_target"
    if op_obj == "auto_target" or r_type in ("autotargets", "auto_target") or "自动投放" in api_url:
        return "auto_target"
    if op_obj == "ad_group" or r_type in ("adgroups", "ad_group", "spadgroups") or ("广告组" in api_url and "否定" not in api_url):
        return "ad_group"
    if op_obj == "campaign" or r_type in ("campaigns", "campaign", "spcampaigns") or "广告活动" in api_url:
        return "campaign"
    return ""


def _norm_op_match_type(row: dict, obj_kind: str) -> str:
    for k in ("match_type", "match", "entity_type"):
        raw = str(row.get(k) or "").strip()
        if not raw:
            continue
        rl = raw.lower()
        if rl in ("exact", "精准", "精准匹配") or "精准" in raw:
            return "exact"
        if rl in ("phrase", "词组", "词组匹配") or "词组" in raw:
            return "phrase"
        if rl in ("broad", "广泛", "广泛匹配") or "广泛" in raw:
            return "broad"
        if rl in ("target", "asin", "asinsameas", "product_target", "商品投放"):
            return "target"
        if rl in ("auto", "自动", "自动投放") and obj_kind == "auto_target":
            return "auto"
    if obj_kind == "auto_target":
        return "auto"
    if obj_kind == "product_target":
        return "target"
    return ""


def _normalize_op_state(raw: Any) -> str | None:
    s = str(raw or "").strip()
    if not s:
        return None
    sl = s.lower()
    if sl in ("enabled", "enable", "active", "开启", "启用", "已开启", "已启用"):
        return "enabled"
    if sl in ("paused", "pause", "暂停", "已暂停"):
        return "paused"
    if sl in ("archived", "archive", "deleted", "delete", "removed", "归档", "已归档", "删除", "移除"):
        return "archived"
    if sl in ("created", "create", "新增", "创建"):
        return "created"
    return None


def _normalize_op_strategy(raw: Any) -> str | None:
    s = str(raw or "").strip()
    if not s:
        return None
    sl = s.lower()
    if any(t in sl for t in ("down only", "legacy_for_sales", "downonly")) or ("只降低" in s or "仅降低" in s):
        return "Down Only"
    if any(t in sl for t in ("up & down", "up and down", "auto_for_sales", "upanddown")) or ("提高和降低" in s or "提高与降低" in s):
        return "Up & Down"
    if any(t in sl for t in ("fixed", "manual")) or ("固定" in s):
        return "Fixed"
    return None


def _parse_op_numeric(raw: Any) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        fv = float(raw)
        return fv if math.isfinite(fv) else None
    s = str(raw).strip()
    if not s:
        return None
    m = re.search(r"[-+]?\d+(?:,\d{3})*(?:\.\d+)?", s)
    if not m:
        return None
    try:
        fv = float(m.group(0).replace(",", ""))
        if not math.isfinite(fv):
            return None
        return round(fv, 2) if abs(fv - round(fv, 2)) < 1e-6 else round(fv, 4)
    except Exception:
        return None


def _coerce_log_container(raw: Any) -> Any:
    if raw is None:
        return []
    if isinstance(raw, (list, dict)):
        return raw
    s = str(raw).strip()
    if not s:
        return []
    if (s.startswith("[") and s.endswith("]")) or (s.startswith("{") and s.endswith("}")):
        try:
            parsed = json.loads(s)
            if isinstance(parsed, (list, dict)):
                return parsed
        except Exception:
            pass
    return [s]


def _split_label_val(entry: str) -> tuple[str, str]:
    s = str(entry or "").strip()
    if not s:
        return "", ""
    # Split on first Chinese or ASCII colon that is NOT part of a timestamp (HH:MM)
    m = re.match(r"^([^:：]{1,40}?)\s*[:：]\s*(.+)$", s)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return "", s


def _extract_op_log_raw_pairs(row: dict) -> list[tuple[str, Any, Any, str]]:
    """Extract normalized (label_hint, old_raw, new_raw, raw_desc) tuples across all LingXing log shapes."""
    pairs: list[tuple[str, Any, Any, str]] = []
    op_type_hint = str(row.get("operate_type") or row.get("field") or "").strip()

    old_c = _coerce_log_container(row.get("old_logs"))
    new_c = _coerce_log_container(row.get("new_logs"))

    # Shape C: structured dict old_logs / new_logs
    if isinstance(old_c, dict) or isinstance(new_c, dict):
        od = old_c if isinstance(old_c, dict) else {}
        nd = new_c if isinstance(new_c, dict) else {}
        for k in list(dict.fromkeys(list(od.keys()) + list(nd.keys()))):
            ov, nv = od.get(k), nd.get(k)
            if ov is not None or nv is not None:
                pairs.append((str(k), ov, nv, f"{k}: {ov} -> {nv}"))
        return pairs

    old_list = old_c if isinstance(old_c, list) else []
    new_list = new_c if isinstance(new_c, list) else []

    # Shape C2: list of structured dicts [{"field": "bid", "old": 0.76, "new": 0.66}]
    if any(isinstance(x, dict) for x in new_list):
        for item in new_list:
            if not isinstance(item, dict):
                continue
            fk = str(item.get("field") or item.get("name") or item.get("key") or op_type_hint or "").strip()
            ov = item.get("old") if "old" in item else item.get("old_value", item.get("before"))
            nv = item.get("new") if "new" in item else item.get("new_value", item.get("after", item.get("value")))
            if ov is not None or nv is not None:
                pairs.append((fk, ov, nv, f"{fk}: {ov} -> {nv}"))
        if pairs:
            return pairs

    # Shape B inside new_list items: single string containing arrow / transition (e.g. "竞价: $0.76 -> $0.66")
    old_strs = [str(x).strip() for x in old_list if str(x or "").strip()]
    new_strs = [str(x).strip() for x in new_list if str(x or "").strip()]

    arrow_pairs: list[tuple[str, Any, Any, str]] = []
    remaining_new: list[str] = []
    for ns in new_strs:
        lbl, rhs = _split_label_val(ns)
        parts = _OP_LOG_ARROW_SPLIT_RE.split(rhs, maxsplit=1)
        if len(parts) == 2 and parts[0].strip() and parts[1].strip():
            lhs_clean = _OP_LOG_PREFIX_FROM_RE.sub("", parts[0].strip()).strip()
            rhs_clean = parts[1].strip()
            # Handle inline label inside lhs (e.g. "关键词竞价由 $0.76" -> label="关键词竞价", old="$0.76")
            if not lbl:
                m_inl = re.match(r"^([^\d$¥￥]+?)\s*(?:由|从|from)\s+(.+)$", parts[0].strip(), re.IGNORECASE)
                if m_inl:
                    lbl = m_inl.group(1).strip()
                    lhs_clean = m_inl.group(2).strip()
            arrow_pairs.append((lbl or op_type_hint, lhs_clean, rhs_clean, ns))
        else:
            remaining_new.append(ns)

    if arrow_pairs:
        pairs.extend(arrow_pairs)

    # Shape A: real LingXing parallel old_logs / new_logs lists (e.g. ["每日预算 : 65.0"] vs ["每日预算 : 45.5"])
    if remaining_new or (old_strs and not arrow_pairs):
        old_by_lbl: dict[str, str] = {}
        old_unlabeled: list[str] = []
        for os_item in old_strs:
            ol, ov = _split_label_val(os_item)
            if ol:
                old_by_lbl[ol.lower()] = ov
            else:
                old_unlabeled.append(ov)

        new_by_lbl: list[tuple[str, str, str]] = []
        new_unlabeled: list[str] = []
        for ns_item in remaining_new:
            nl, nv = _split_label_val(ns_item)
            if nl:
                new_by_lbl.append((nl, nv, ns_item))
            else:
                new_unlabeled.append(nv)

        for nl, nv, ns_raw in new_by_lbl:
            ov = old_by_lbl.get(nl.lower())
            desc = f"{nl}: {ov} -> {nv}" if ov is not None else ns_raw
            pairs.append((nl, ov, nv, desc))

        if new_unlabeled:
            for idx_u, nv in enumerate(new_unlabeled):
                ov = old_unlabeled[idx_u] if idx_u < len(old_unlabeled) else None
                desc = f"{ov} -> {nv}" if ov is not None else nv
                pairs.append((op_type_hint, ov, nv, desc))

    if pairs:
        return pairs

    # Shape D: top-level old_value / new_value
    if row.get("old_value") is not None or row.get("new_value") is not None:
        ov, nv = row.get("old_value"), row.get("new_value")
        desc = str(row.get("operate_desc") or f"{op_type_hint}: {ov} -> {nv}").strip()
        pairs.append((op_type_hint, ov, nv, desc))
        return pairs

    # Shape B2: operate_desc free-text fallback (e.g. "竞价: 0.76 -> 0.66" or "由 0.76 修改为 0.66")
    desc_raw = str(row.get("operate_desc") or "").strip()
    if desc_raw:
        for seg in re.split(r"[;；\n]+", desc_raw):
            seg_s = seg.strip()
            if not seg_s:
                continue
            lbl, rhs = _split_label_val(seg_s)
            parts = _OP_LOG_ARROW_SPLIT_RE.split(rhs, maxsplit=1)
            if len(parts) == 2 and parts[0].strip() and parts[1].strip():
                lhs_clean = _OP_LOG_PREFIX_FROM_RE.sub("", parts[0].strip()).strip()
                if not lbl:
                    m_inl = re.match(r"^([^\d$¥￥]+?)\s*(?:由|从|from)\s+(.+)$", parts[0].strip(), re.IGNORECASE)
                    if m_inl:
                        lbl = m_inl.group(1).strip()
                        lhs_clean = m_inl.group(2).strip()
                pairs.append((lbl or op_type_hint, lhs_clean, parts[1].strip(), seg_s))

    return pairs


def _resolve_op_field_and_values(
    obj_kind: str,
    label_hint: str,
    old_raw: Any,
    new_raw: Any,
    row: dict,
) -> tuple[str, str, Any, Any] | None:
    """Resolve (field, entity_type, normalized_old, normalized_new) or return None for noise/no-op."""
    old_s = str(old_raw or "").strip()
    new_s = str(new_raw or "").strip()

    # Drop OOB / budget-status alert noise (e.g. ['在预算内'] -> ['超预算'])
    if (old_s and _OP_LOG_OOB_NOISE_RE.match(old_s)) or (new_s and _OP_LOG_OOB_NOISE_RE.match(new_s)):
        return None

    lbl = str(label_hint or "").strip()
    lbl_low = lbl.lower()
    op_type = str(row.get("operate_type") or "").strip().lower()
    combined_lbl = f"{lbl_low} {op_type}".strip()

    # ---- Keyword / Product Target / Auto Target ----
    if obj_kind in ("keyword", "product_target", "auto_target"):
        # State change?
        st_new = _normalize_op_state(new_raw)
        st_old = _normalize_op_state(old_raw)
        if (
            any(t in combined_lbl for t in ("状态", "state", "status", "archived", "created"))
            or (st_new is not None and (st_old is not None or old_raw is None))
        ):
            if st_new is None:
                return None
            if st_old is not None and st_old == st_new:
                return None
            et = "keyword_state" if obj_kind == "keyword" else "target_state"
            return "state", et, st_old, st_new

        # Bid change
        if (
            any(t in combined_lbl for t in ("竞价", "出价", "bid", "cpc", "bidding"))
            or (not lbl_low and _parse_op_numeric(new_raw) is not None)
        ):
            nv = _parse_op_numeric(new_raw)
            ov = _parse_op_numeric(old_raw)
            if nv is None or nv <= 0.0:
                return None
            if ov is not None and abs(ov - nv) < 1e-6:
                return None
            et = "keyword_bid" if obj_kind == "keyword" else "target_bid"
            return "bid", et, ov, nv
        return None

    # ---- Ad Group ----
    if obj_kind == "ad_group":
        st_new = _normalize_op_state(new_raw)
        st_old = _normalize_op_state(old_raw)
        if (
            any(t in combined_lbl for t in ("状态", "state", "status", "archived", "created"))
            or (st_new is not None and (st_old is not None or old_raw is None))
        ):
            if st_new is None or (st_old is not None and st_old == st_new):
                return None
            return "state", "ad_group_state", st_old, st_new

        if (
            any(t in combined_lbl for t in ("默认竞价", "竞价", "出价", "default_bid", "defaultbid", "bid"))
            or (not lbl_low and _parse_op_numeric(new_raw) is not None)
        ):
            nv = _parse_op_numeric(new_raw)
            ov = _parse_op_numeric(old_raw)
            if nv is None or nv <= 0.0:
                return None
            if ov is not None and abs(ov - nv) < 1e-6:
                return None
            return "default_bid", "ad_group_bid", ov, nv
        return None

    # ---- Campaign ----
    if obj_kind == "campaign":
        # 1. Placement TOS / PP / ROS
        is_tos = any(t in lbl for t in ("搜索结果顶部", "首页顶部", "顶部")) or any(
            t in lbl_low for t in ("placementtop", "top of search", "top_of_search", "tos")
        )
        is_pp = any(t in lbl for t in ("商品页面", "商品详情页", "产品页面")) or any(
            t in lbl_low for t in ("placementdetailpage", "product pages", "product_pages", "detailpage")
        ) or lbl_low == "pp"
        is_ros = any(t in lbl for t in ("其余位置", "其他位置")) or any(
            t in lbl_low for t in ("rest of search", "rest_of_search", "placementrest")
        ) or lbl_low == "ros"

        if is_tos or is_pp or is_ros:
            fld = "tos" if is_tos else ("pp" if is_pp else "ros")
            nv = _parse_op_numeric(new_raw)
            ov = _parse_op_numeric(old_raw)
            if nv is None or nv < 0.0:
                return None
            if ov is not None and abs(ov - nv) < 1e-6:
                return None
            return fld, "campaign_placement", ov, nv

        # 2. Bidding strategy
        strat_new = _normalize_op_strategy(new_raw)
        strat_old = _normalize_op_strategy(old_raw)
        if any(t in combined_lbl for t in ("竞价策略", "bidding_strategy", "strategy", "动态竞价")) or strat_new is not None:
            if strat_new is None:
                return None
            if strat_old is not None and strat_old == strat_new:
                return None
            return "bidding_strategy", "campaign_strategy", strat_old, strat_new

        # 3. Daily budget
        if any(t in combined_lbl for t in ("每日预算", "日预算", "预算", "budget", "daily_budget")):
            nv = _parse_op_numeric(new_raw)
            ov = _parse_op_numeric(old_raw)
            if nv is None or nv <= 0.0:
                return None
            if ov is not None and abs(ov - nv) < 1e-6:
                return None
            return "budget", "campaign_budget", ov, nv

        # 4. Campaign state
        st_new = _normalize_op_state(new_raw)
        st_old = _normalize_op_state(old_raw)
        if (
            any(t in combined_lbl for t in ("状态", "state", "status", "archived", "created"))
            or (st_new is not None and (st_old is not None or old_raw is None))
        ):
            if st_new is None or (st_old is not None and st_old == st_new):
                return None
            return "state", "campaign_state", st_old, st_new

    return None


def parse_op_log_change_events(
    rows: list[dict],
    *,
    ignore_dayparting_auto: bool = True,
    lookback_days: int = 14,
    ref_now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Item #10: Parse raw `sp_change_op_logs.json` / `ad_op_logs.json` rows into normalized,
    chronologically ascending change event dicts for cooldown protection & ledger calibration.
    """
    if not rows:
        return []

    if ref_now is not None:
        ref_dt = ref_now.replace(tzinfo=None) if ref_now.tzinfo is not None else ref_now
    else:
        ref_dt = datetime.now()
    lb_days = max(1, int(_safe_float(lookback_days, 14)))
    cutoff_dt = ref_dt - timedelta(days=lb_days)

    events: list[dict[str, Any]] = []
    seen_dedup: set[tuple[str, str, str, str, str, str]] = set()

    for row in rows:
        if not isinstance(row, dict):
            continue
        code_s = str(row.get("code") or "SUCCESS").strip().upper()
        if code_s not in _OP_LOG_VALID_SUCCESS_CODES:
            continue

        obj_kind = _detect_op_object_kind(row)
        if not obj_kind:
            continue

        is_dp_auto = is_automated_dayparting_or_rule_op_log(row)
        if ignore_dayparting_auto and is_dp_auto:
            continue

        local_raw = str(row.get("local_time") or "").strip()
        created_raw = str(row.get("created_at") or "").strip()
        dt_ev = _parse_op_log_datetime(local_raw, convert_cst_to_pst=False)
        if dt_ev is None:
            dt_ev = _parse_op_log_datetime(created_raw, convert_cst_to_pst=True)
        if dt_ev is None:
            continue
        if dt_ev < cutoff_dt:
            continue

        raw_pairs = _extract_op_log_raw_pairs(row)
        if not raw_pairs:
            continue

        camp_name = strip_invisible_unicode(
            row.get("campaigns_name") or row.get("campaign_name") or row.get("campaign") or ""
        ).strip()
        camp_id = _clean_op_id(row.get("campaignId") or row.get("campaign_id"))
        kw_id = _clean_op_id(
            row.get("keywordId") or row.get("keyword_id") or (row.get("typeid") if obj_kind == "keyword" else "")
        )
        tg_id = _clean_op_id(
            row.get("targetId") or row.get("target_id") or (row.get("typeid") if obj_kind in ("product_target", "auto_target") else "")
        )
        if obj_kind == "campaign":
            ent_text = camp_name or strip_invisible_unicode(row.get("expression") or row.get("searchtext") or "").strip()
            if not camp_name:
                camp_name = ent_text
        elif obj_kind == "ad_group":
            ent_text = strip_invisible_unicode(
                row.get("ad_groups_name") or row.get("ad_group_name") or row.get("expression") or row.get("searchtext") or ""
            ).strip()
        else:
            ent_text = strip_invisible_unicode(
                row.get("keyword_text") or row.get("expression") or row.get("searchtext") or row.get("target_text") or ""
            ).strip()

        mt_norm = _norm_op_match_type(row, obj_kind)
        operator = str(
            row.get("operate_user")
            or row.get("user_name")
            or row.get("operator")
            or row.get("from_source")
            or row.get("source")
            or ""
        ).strip()
        row_id_s = _clean_op_id(row.get("id"))
        changed_iso = dt_ev.isoformat(timespec="seconds")
        changed_ymd = dt_ev.strftime("%Y-%m-%d")

        for lbl_hint, ov_raw, nv_raw, raw_desc in raw_pairs:
            resolved = _resolve_op_field_and_values(obj_kind, lbl_hint, ov_raw, nv_raw, row)
            if resolved is None:
                continue
            fld, ent_type, norm_old, norm_new = resolved

            dedup_key = (
                row_id_s or changed_iso,
                camp_name.lower(),
                ent_type,
                ent_text.lower(),
                fld,
                f"{norm_old}->{norm_new}",
            )
            if dedup_key in seen_dedup:
                continue
            seen_dedup.add(dedup_key)

            events.append({
                "changed_at": changed_iso,
                "changed_date": changed_ymd,
                "local_time": local_raw,
                "created_at": created_raw,
                "campaign": camp_name,
                "campaign_id": camp_id,
                "entity_type": ent_type,
                "entity_text": ent_text,
                "match_type": mt_norm,
                "keyword_id": kw_id,
                "target_id": tg_id,
                "field": fld,
                "old_val": norm_old,
                "new_val": norm_new,
                "operator": operator,
                "is_dayparting_auto": is_dp_auto,
                "raw_desc": raw_desc,
                "source": "OP_LOG_STANDARD_AUTO" if is_dp_auto else "OP_LOG_STANDARD_MANUAL",
                "_sort_id": row_id_s,
            })

    events.sort(key=lambda e: (e["changed_at"], e["_sort_id"], e["campaign"], e["entity_text"], e["field"]))
    for e in events:
        e.pop("_sort_id", None)
    return events


def _format_op_log_val(field: str, val: Any) -> str:
    if val is None:
        return "?"
    if field in ("bid", "default_bid", "budget") and isinstance(val, (int, float)):
        return f"${float(val):.2f}"
    if field in ("tos", "pp", "ros") and isinstance(val, (int, float)):
        fv = float(val)
        return f"{int(round(fv))}%" if abs(fv - round(fv)) < 1e-6 else f"{fv:.1f}%"
    return str(val)


def _op_log_verb_label(field: str) -> str:
    if field in ("bid", "default_bid"):
        return "手动调价"
    if field == "budget":
        return "手动调预算"
    if field in ("tos", "pp", "ros"):
        return "手动调展位"
    if field == "bidding_strategy":
        return "手动改竞价策略"
    if field == "state":
        return "手动改状态"
    return "手动修改"


def aggregate_manual_op_log_events(events: list[dict]) -> list[dict[str, Any]]:
    """Item #10: Collapse chronological manual change events for the same
    `(campaign, entity_type, entity_text_lower, match_type_lower, field)` into a single canonical
    summary carrying `first_old_val`, `latest_new_val`, `first_changed_at`, `latest_changed_at`,
    `edit_count`, and human-readable `trajectory`.
    """
    if not events:
        return []

    grouped: dict[tuple[str, str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for ev in events:
        if not isinstance(ev, dict):
            continue
        gk = (
            str(ev.get("campaign") or "").strip().lower(),
            str(ev.get("entity_type") or "").strip(),
            str(ev.get("entity_text") or "").strip().lower(),
            str(ev.get("match_type") or "").strip().lower(),
            str(ev.get("field") or "").strip(),
        )
        grouped[gk].append(ev)

    summaries: list[dict[str, Any]] = []
    for _gk, evs in grouped.items():
        evs_sorted = sorted(evs, key=lambda x: str(x.get("changed_at") or ""))
        first_ev = evs_sorted[0]
        last_ev = evs_sorted[-1]
        fld = str(last_ev.get("field") or "")

        camp_name = ""
        camp_id = ""
        ent_text = ""
        mt_norm = ""
        kw_id = ""
        tg_id = ""
        operators: list[str] = []
        for e in evs_sorted:
            if e.get("campaign"):
                camp_name = str(e["campaign"])
            if e.get("campaign_id"):
                camp_id = str(e["campaign_id"])
            if e.get("entity_text"):
                ent_text = str(e["entity_text"])
            if e.get("match_type"):
                mt_norm = str(e["match_type"])
            if e.get("keyword_id"):
                kw_id = str(e["keyword_id"])
            if e.get("target_id"):
                tg_id = str(e["target_id"])
            op = str(e.get("operator") or "").strip()
            if op and op not in operators:
                operators.append(op)

        first_old = first_ev.get("old_val")
        latest_new = last_ev.get("new_val")
        edit_count = len(evs_sorted)

        # Build concise trajectory chain: "$0.76 → $0.66 → $0.64 → $0.62 → $0.56 (4次手动调价)"
        chain_vals: list[str] = []
        if first_old is not None:
            chain_vals.append(_format_op_log_val(fld, first_old))
        for e in evs_sorted:
            chain_vals.append(_format_op_log_val(fld, e.get("new_val")))
        verb = _op_log_verb_label(fld)
        trajectory = f"{' → '.join(chain_vals)} ({edit_count}次{verb})"

        latest_changed_at = str(last_ev.get("changed_at") or "")
        summaries.append({
            "campaign": camp_name,
            "campaign_id": camp_id,
            "entity_type": str(last_ev.get("entity_type") or ""),
            "entity_text": ent_text,
            "match_type": mt_norm,
            "keyword_id": kw_id,
            "target_id": tg_id,
            "field": fld,
            "first_old_val": first_old,
            "latest_new_val": latest_new,
            "first_changed_at": str(first_ev.get("changed_at") or ""),
            "latest_changed_at": latest_changed_at,
            "latest_changed_date": str(last_ev.get("changed_date") or latest_changed_at[:10]),
            "edit_count": edit_count,
            "trajectory": trajectory,
            "operators": operators,
            "latest_operator": str(last_ev.get("operator") or ""),
            "source": str(last_ev.get("source") or "OP_LOG_STANDARD_MANUAL"),
        })

    summaries.sort(
        key=lambda s: (s["latest_changed_at"], s["campaign"].lower(), s["entity_text"].lower(), s["field"]),
        reverse=True,
    )
    return summaries
