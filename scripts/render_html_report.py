#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
lingxing-ads-playbook Offline Single-File HTML Report Renderer (v2.3.1)
Pure Python 3 standard library (zero third-party dependencies, zero external CDN).

Usage:
    python render_html_report.py --report <report.md>
        [--bulk-tsv <bulk.tsv>]
        [--action-plan-tsv <plan.tsv>]
        [--macro-json <macro.json>]
        [--watch-tsv <conflict_converting_watch.tsv>]
        [--output <report.html>]
"""

from __future__ import annotations

import argparse
import csv
import html as html_lib
import json
import re
import sys
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# =============================================================================
# 1. Action Taxonomy & Chinese Display Metadata
# =============================================================================

ACTION_LABELS: Dict[str, Tuple[str, str]] = {
    # action_type -> (Chinese label, pill color class)
    "Remove_Negative": ("解除自锁否定", "pill-red"),
    "Pause_Keyword": ("物理冲突暂停", "pill-red"),
    "Pause_Target": ("暂停竞品投放", "pill-red"),
    "Pause_Campaign": ("暂停活动", "pill-red"),
    "Archive_Fragmented_Campaign": ("孤岛收敛归档", "pill-orange"),
    "Probe_Bid_Recovery": ("休克熔断回踩", "pill-red"),
    "Emergency_Placement_Throttle": ("紧急溢价限流", "pill-red"),
    "Update_Bidding_Strategy": ("切换竞价策略", "pill-orange"),
    "Placement_TOS_PP_ROS": ("位置溢价校准", "pill-orange"),
    "Placement_TOS": ("TOS 溢价调整", "pill-orange"),
    "Placement_PP": ("PP 溢价调整", "pill-orange"),
    "Placement_ROS": ("ROS 溢价调整", "pill-orange"),
    "Increase_Budget": ("高效扩预算", "pill-green"),
    "Lower_Budget": ("预算回收控费", "pill-orange"),
    "Update_Budget": ("调整日预算", "pill-orange"),
    "High_Refund_Throttle_Budget": ("高退货预算制冷", "pill-red"),
    "Lower_Bid": ("保本柔性降价", "pill-orange"),
    "Throttle_TOS_Bid": ("顶展控费降价", "pill-orange"),
    "Throttle_Cannibalization_Bid": ("防内耗降价", "pill-orange"),
    "Anti_Drift_Base_Bid_Throttle": ("防漂移联动降价", "pill-orange"),
    "Compensated_Base_Bid_Floor": ("降溢价托底补价", "pill-amber"),
    "Compensated_Strategy_Base_Bid_Floor": ("切仅降低托底补价", "pill-amber"),
    "Boost_Ascender_TOS": ("临界突破提权", "pill-green"),
    "Elevate_To_TOS": ("潜质词提权顶展", "pill-green"),
    "Increase_Bid": ("温和提价扩量", "pill-green"),
    "Raise_Bid": ("提价扩量", "pill-green"),
    "Update_Bid": ("基础竞价精调", "pill-blue"),
    "Refine_Bid_Placement": ("竞价展位协同", "pill-blue"),
    "Negative_Exact": ("精准否定", "pill-orange"),
    "Negative_Phrase": ("词组否定", "pill-orange"),
    "Negative_Target": ("竞品 ASIN 否定", "pill-orange"),
    "Harvest_To_Exact": ("精准收割入仓", "pill-blue"),
    "Harvest_ASIN": ("赢家 ASIN 收割", "pill-blue"),
    "Converge_Harvest_To_Exact": ("收敛收割入精准", "pill-blue"),
    "Probe_Conflict_To_Exact": ("物理冲突精准观察", "pill-amber"),
    "Unpause_Keyword": ("复活启用词", "pill-green"),
    "Unpause_Target": ("复活启用投放", "pill-green"),
    "Unpause_In_Exact": ("精准仓复活启用", "pill-green"),
    "Dayparting_Boost": ("分时黄金加码", "pill-blue"),
    "Dayparting_Throttle": ("分时低效降权", "pill-orange"),
    "Dayparting_Budget_Pacing": ("分时预算控节奏", "pill-blue"),
}

P0_ACTION_TYPES = {
    "Remove_Negative",
    "Pause_Keyword",
    "Pause_Target",
    "Probe_Bid_Recovery",
    "Emergency_Placement_Throttle",
}

BID_ACTION_TYPES = {
    "Lower_Bid",
    "Throttle_TOS_Bid",
    "Throttle_Cannibalization_Bid",
    "Anti_Drift_Base_Bid_Throttle",
    "Compensated_Base_Bid_Floor",
    "Compensated_Strategy_Base_Bid_Floor",
    "Boost_Ascender_TOS",
    "Elevate_To_TOS",
    "Increase_Bid",
    "Raise_Bid",
    "Update_Bid",
    "Probe_Bid_Recovery",
    "Refine_Bid_Placement",
}

UPWARD_BID_TYPES = {
    "Boost_Ascender_TOS",
    "Elevate_To_TOS",
    "Increase_Bid",
    "Raise_Bid",
    "Probe_Bid_Recovery",
    "Compensated_Base_Bid_Floor",
    "Compensated_Strategy_Base_Bid_Floor",
}

DOWNWARD_BID_TYPES = {
    "Lower_Bid",
    "Throttle_TOS_Bid",
    "Throttle_Cannibalization_Bid",
    "Anti_Drift_Base_Bid_Throttle",
}

CAMP_PARAM_ACTION_TYPES = {
    "Increase_Budget",
    "Lower_Budget",
    "Update_Budget",
    "High_Refund_Throttle_Budget",
    "Placement_TOS_PP_ROS",
    "Placement_TOS",
    "Placement_PP",
    "Placement_ROS",
    "Emergency_Placement_Throttle",
    "Update_Bidding_Strategy",
    "Pause_Campaign",
    "Archive_Fragmented_Campaign",
}

NEG_PAUSE_ACTION_TYPES = {
    "Negative_Exact",
    "Negative_Phrase",
    "Negative_Target",
    "Pause_Keyword",
    "Pause_Target",
    "Remove_Negative",
}

HARVEST_ACTION_TYPES = {
    "Harvest_To_Exact",
    "Harvest_ASIN",
    "Converge_Harvest_To_Exact",
    "Probe_Conflict_To_Exact",
    "Unpause_Keyword",
    "Unpause_Target",
    "Unpause_In_Exact",
}

SCHEDULE_ACTION_TYPES = {
    "Dayparting_Boost",
    "Dayparting_Throttle",
    "Dayparting_Budget_Pacing",
}

STAGE_META = {
    "DEFEND": ("DEFEND 护盘", "badge-stage-DEFEND"),
    "PROFIT": ("PROFIT 盈利收割", "badge-stage-PROFIT"),
    "GROWTH": ("GROWTH 成长扩量", "badge-stage-GROWTH"),
    "STOP_LOSS": ("STOP_LOSS 止损防守", "badge-stage-STOP_LOSS"),
    "LAUNCH": ("LAUNCH 新品冲位", "badge-stage-LAUNCH"),
    "CLEARANCE": ("CLEARANCE 清仓去化", "badge-stage-CLEARANCE"),
}

WATCH_DISPOSITION_META: Dict[str, Tuple[str, str]] = {
    "TAG_WATCH_KEEP_IN_SOURCE": ("保留原仓观察", "pill-amber"),
    "PROBED_TO_EXACT": ("已转精准观察", "pill-teal"),
    "DEFERRED_TO_EXACT_PROBE_WATCH": ("顺延精准观察", "pill-amber"),
    "WATCH_INDIRECT_VARIANT_HALO": ("间接变体观察", "pill-teal"),
}

WATCH_ATTRIBUTION_META: Dict[str, Tuple[str, str]] = {
    "PURE_INDIRECT_SP_HALO": ("纯间接光环", "pill-amber"),
    "SB_CROSS_SKU_HALO_SUSPECT": ("跨品光环疑似", "pill-amber"),
    "HIGH_INDIRECT_DOMINATED": ("高间接主导", "pill-orange"),
    "MIXED_INDIRECT_WATCH": ("混合变体观察", "pill-teal"),
    "DIRECT_VERIFIED": ("直接转化", "pill-green"),
}


# =============================================================================
# 2. Utility & Auto-Discovery Helpers
# =============================================================================

def esc(text: Any) -> str:
    return html_lib.escape("" if text is None else str(text), quote=True)


def strip_md_ticks(text: str) -> str:
    """Clean markdown backticks and bold markers for data extraction."""
    s = re.sub(r"`+", "", text or "")
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    return s.strip()


def normalize_double_backticks(text: str) -> str:
    """Convert `` `$250.00` `` or `` `$250.00`/d `` into clean single-backtick code spans."""
    s = re.sub(r"``\s*`([^`\r\n]+)`([^`\r\n]*?)\s*``", lambda m: f"`{m.group(1)}{m.group(2)}`", text)
    s = re.sub(r"``\s*([^`\r\n]+?)\s*``", lambda m: f"`{m.group(1)}`", s)
    return s


def discover_companions(
    report_path: Path,
    bulk_tsv: Optional[str],
    action_plan_tsv: Optional[str],
    macro_json: Optional[str],
    output: Optional[str],
    watch_tsv: Optional[str] = None,
) -> Tuple[Optional[Path], Optional[Path], Optional[Path], Path, Optional[Path]]:
    parent = report_path.parent
    name = report_path.name
    m = re.match(r"^(.+?)-ads-playbook(?:-(\d{8}-\d{6}))?\.md$", name, re.I)
    prefix = m.group(1) if m else report_path.stem
    ts = m.group(2) if m else None

    def _find(explicit: Optional[str], stem: str, ext: str) -> Optional[Path]:
        if explicit:
            p = Path(explicit)
            return p if p.exists() else None
        candidates: List[Path] = []
        if ts:
            candidates.append(parent / f"{prefix}-{stem}-{ts}{ext}")
        candidates.append(parent / f"{prefix}-{stem}{ext}")
        for c in candidates:
            if c.exists():
                return c
        if ts:
            globs = sorted(parent.glob(f"*{stem}*{ts}*{ext}"))
            if globs:
                return globs[-1]
        globs2 = sorted(parent.glob(f"{prefix}*{stem}*{ext}"))
        return globs2[-1] if globs2 else None

    b_path = _find(bulk_tsv, "bulk-adjustments", ".tsv")
    a_path = _find(action_plan_tsv, "action-plan-details", ".tsv")
    m_path = _find(macro_json, "macro-scorecard", ".json")
    w_path = _find(watch_tsv, "conflict-converting-watch", ".tsv")
    if w_path is None and not watch_tsv:
        fallback_watch: List[Path] = []
        if ts:
            fallback_watch.append(parent / f"{prefix}-conflict_converting_watch-{ts}.tsv")
        fallback_watch.append(parent / "conflict_converting_watch.tsv")
        if b_path is not None:
            fallback_watch.append(b_path.parent / "conflict_converting_watch.tsv")
        fallback_watch.append(parent.parent / "work" / "lx-ads" / "analysis" / "conflict_converting_watch.tsv")
        for cand_w in fallback_watch:
            if cand_w.exists():
                w_path = cand_w
                break
        if w_path is None and ts:
            globs_w = sorted(parent.glob(f"*conflict_converting_watch*{ts}*.tsv"))
            if globs_w:
                w_path = globs_w[-1]
    out_path = Path(output) if output else report_path.with_suffix(".html")
    return b_path, a_path, m_path, out_path, w_path


def load_tsv(path: Optional[Path]) -> List[Dict[str, str]]:
    if not path or not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return [dict(r) for r in csv.DictReader(f, delimiter="\t")]


def load_json(path: Optional[Path]) -> Dict[str, Any]:
    if not path or not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8-sig") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def parse_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).replace(",", "").replace("$", "").replace("%", "").strip()
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def fmt_usd(val: Optional[float], signed: bool = False) -> str:
    if val is None:
        return "--"
    sign = "+" if (signed and val > 0) else ("-" if val < 0 else "")
    return f"{sign}${abs(val):,.2f}"


def fmt_pct(val: Optional[float], signed: bool = False, digits: int = 1) -> str:
    if val is None:
        return "--"
    sign = "+" if (signed and val > 0) else ""
    return f"{sign}{val:.{digits}f}%"


def acos_class(acos_val: Optional[float], target_acos: float, zero_order: bool = False) -> str:
    if zero_order or acos_val is None:
        return "acos-bad" if zero_order else ""
    t = target_acos if target_acos > 0 else 20.0
    if acos_val <= t * 1.02:
        return "acos-good"
    if acos_val <= t * 1.30:
        return "acos-warn"
    return "acos-bad"


# =============================================================================
# 3. Action Normalization & Priority Classification
# =============================================================================

def fuse_bulk_and_plan(
    bulk_rows: List[Dict[str, str]],
    plan_rows: List[Dict[str, str]],
) -> List[Dict[str, Any]]:
    source = bulk_rows if bulk_rows else plan_rows
    if not source:
        return []

    plan_by_key: Dict[Tuple[str, str, str, str], deque] = defaultdict(deque)
    for pr in plan_rows:
        k = (
            (pr.get("action_type") or "").strip(),
            (pr.get("campaign") or "").strip(),
            (pr.get("target_entity") or "").strip(),
            (pr.get("match_type") or "").strip(),
        )
        plan_by_key[k].append(pr)

    fused: List[Dict[str, Any]] = []
    for idx, row in enumerate(source):
        act = (row.get("action_type") or "").strip()
        camp = (row.get("campaign") or "").strip()
        ent = (row.get("target_entity") or "").strip()
        mt = (row.get("match_type") or "").strip()
        k = (act, camp, ent, mt)

        pr: Dict[str, str] = {}
        if bulk_rows and plan_rows:
            if idx < len(plan_rows):
                cand = plan_rows[idx]
                ck = (
                    (cand.get("action_type") or "").strip(),
                    (cand.get("campaign") or "").strip(),
                    (cand.get("target_entity") or "").strip(),
                    (cand.get("match_type") or "").strip(),
                )
                if ck == k:
                    pr = cand
                    if plan_by_key[k]:
                        try:
                            plan_by_key[k].remove(cand)
                        except ValueError:
                            pass
            if not pr and plan_by_key[k]:
                pr = plan_by_key[k].popleft()
        elif not bulk_rows:
            pr = row

        reason = (row.get("reason") or pr.get("reason") or "").strip()
        lever = (pr.get("lever_type") or "").strip()
        is_p0 = (
            lever in ("P0_CIRCUIT_BREAKER", "P0_COMPLIANCE_NEGATIVE")
            or act in P0_ACTION_TYPES
            or (
                act not in HARVEST_ACTION_TYPES
                and bool(re.search(r"\[例外\s*E[12]|P0紧急|物理属性硬冲突|违禁", reason))
            )
        )
        if is_p0:
            priority = "P0"
        elif lever in ("HARVEST", "SCHEDULE") or act in HARVEST_ACTION_TYPES or act in SCHEDULE_ACTION_TYPES:
            priority = "P2"
        else:
            priority = "P1"

        tags = set()
        if is_p0:
            tags.add("p0")
        if lever == "BID" or act in BID_ACTION_TYPES:
            tags.add("bid")
        if lever in ("BUDGET", "PLACEMENT", "STRATEGY_STATE") or act in CAMP_PARAM_ACTION_TYPES:
            tags.add("camp_param")
        if act in NEG_PAUSE_ACTION_TYPES:
            tags.add("neg")
        if lever == "HARVEST" or act in HARVEST_ACTION_TYPES:
            tags.add("harvest")
        if lever == "SCHEDULE" or act in SCHEDULE_ACTION_TYPES:
            tags.add("schedule")

        m_inh = re.search(r"\[待执行继承·连续(\d+)天\]", reason)
        inherit_days = int(m_inh.group(1)) if m_inh else 0
        m_exc = re.search(r"\[例外\s*(E[1-5][a-z]?)[^\]]*\]", reason)
        exc_code = m_exc.group(1) if m_exc else ""

        fused.append({
            "bulk_idx": idx,
            "action_id": f"bulk-{idx}",
            "action_type": act,
            "campaign": camp,
            "target_entity": ent,
            "match_type": mt,
            "current_value": (row.get("current_value") or "").strip(),
            "recommended_value": (row.get("recommended_value") or "").strip(),
            "reason": reason,
            "lever_type": lever,
            "planned_path": (pr.get("planned_path") or "--").strip(),
            "expected_effect": (pr.get("expected_effect") or "").strip(),
            "verify_date": (pr.get("verify_date") or "").strip(),
            "rollback_rule": (pr.get("rollback_rule") or "").strip(),
            "priority": priority,
            "is_p0": is_p0,
            "tags": tags,
            "inherit_days": inherit_days,
            "exc_code": exc_code,
        })
    return fused


# =============================================================================
# 4. Header, Macro KPI & Section Splitter
# =============================================================================

def split_markdown_sections(md_text: str) -> Tuple[str, List[Dict[str, Any]]]:
    text = md_text.replace("\r\n", "\n")
    matches = list(re.finditer(r"^##\s+(.+)$", text, re.M))
    if not matches:
        return text, []
    preamble = text[: matches[0].start()].strip()
    sections: List[Dict[str, Any]] = []
    for i, m in enumerate(matches):
        heading = m.group(1).strip()
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[start:end].strip()
        m_num = re.match(r"^(\d+)\s*[.．、]?\s*(.*)$", heading)
        sec_num = int(m_num.group(1)) if m_num else (100 + i)
        short_title = m_num.group(2).strip() if m_num else heading
        sections.append({
            "num": sec_num,
            "id": f"sec-{sec_num}" if m_num else f"sec-x-{i}",
            "heading": heading,
            "short_title": short_title,
            "body": body,
        })
    return preamble, sections


def extract_report_meta(preamble: str, md_text: str, macro: Dict[str, Any], report_path: Path) -> Dict[str, Any]:
    clean_pre = strip_md_ticks(preamble)
    m_h1 = re.search(r"^#\s+(.+)$", preamble, re.M)
    h1 = strip_md_ticks(m_h1.group(1)) if m_h1 else report_path.stem

    m_asin = re.search(r"\b(B0[A-Z0-9]{8})\b", h1 + " " + report_path.name)
    asin = m_asin.group(1) if m_asin else ""
    m_country = re.search(r"\b(US|UK|DE|CA|JP|FR|IT|ES)\b", h1 + " " + report_path.name)
    country = m_country.group(1) if m_country else "US"
    m_dt = re.search(r"(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})", h1)
    report_dt = m_dt.group(1) if m_dt else ""
    if not report_dt:
        m_ts = re.search(r"(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})", report_path.name)
        if m_ts:
            g = m_ts.groups()
            report_dt = f"{g[0]}-{g[1]}-{g[2]} {g[3]}:{g[4]}:{g[5]}"

    m_shop = re.search(r"店铺\s*([^\s｜|]+)", clean_pre)
    shop = m_shop.group(1).strip() if m_shop else ""
    m_port = re.search(r"广告组合[：:]\s*([^\s(（｜|]+)", clean_pre)
    portfolio = m_port.group(1).strip() if m_port else ""
    m_30d = re.search(r"30\s*天宏观全量基线[：:]\s*([^（(\n]+)", clean_pre)
    win_30d = m_30d.group(1).strip() if m_30d else ""

    stage_mode = str(macro.get("stage_mode") or "").upper()
    if not stage_mode:
        m_st = re.search(r"阶段模式[^A-Z]*(STOP_LOSS|CLEARANCE|LAUNCH|DEFEND|PROFIT|GROWTH)", clean_pre)
        stage_mode = m_st.group(1) if m_st else "GROWTH"

    peak_phase = str(macro.get("peak_phase") or "NONE").upper()
    if peak_phase == "NONE" and not macro:
        m_pk = re.search(r"PEAK\s*[:：]\s*(PEAK_DAY|PRE_HEAT|POST_COOLDOWN)", clean_pre)
        if m_pk:
            peak_phase = m_pk.group(1)

    verdict_cn = str(macro.get("verdict_cn") or "")
    if not verdict_cn:
        m_vc = re.search(r"北极星总览裁决[：:]\s*(【[^】]+】)", clean_pre)
        verdict_cn = m_vc.group(1) if m_vc else ""

    # KPI values from macro JSON with markdown fallback
    r7 = macro.get("recent_7d") or {}
    deltas = macro.get("deltas_7d_vs_prior7d") or {}
    n7 = macro.get("next_7d_expectations") or {}
    cb = macro.get("change_budget_stats") or {}

    daily_sales = parse_float(r7.get("daily_sales"))
    if daily_sales is None:
        m_ds = re.search(r"日均销额\s*\$?([\d,]+\.\d+)", clean_pre)
        daily_sales = parse_float(m_ds.group(1)) if m_ds else None

    sales_delta = parse_float(deltas.get("sales_delta_pct"))
    daily_profit = parse_float(r7.get("daily_contribution_profit"))
    if daily_profit is None:
        m_dp = re.search(r"日均贡献利润\s*([+-]?\$?[\d,]+\.\d+)", clean_pre)
        daily_profit = parse_float(m_dp.group(1)) if m_dp else None
    profit_delta_usd = parse_float(deltas.get("predict_gross_profit_delta_usd"))
    profit_delta_pct = parse_float(deltas.get("predict_gross_profit_delta_pct"))

    real_tacos = parse_float(macro.get("effective_eval_tacos_pct"))
    if real_tacos is None:
        real_tacos = parse_float(r7.get("real_tacos_pct"))
    if real_tacos is None:
        m_tc = re.search(r"真实\s*TACOS\s*([\d.]+)%", clean_pre)
        real_tacos = parse_float(m_tc.group(1)) if m_tc else None

    target_tacos = parse_float(macro.get("target_tacos"))
    target_acos = parse_float(macro.get("target_acos"))
    if target_acos is None:
        m_ta = re.search(r"目标\s*ACOS\s*([\d.]+)%", clean_pre)
        target_acos = parse_float(m_ta.group(1)) if m_ta else 20.0
    tbe = parse_float(macro.get("true_all_in_break_even_tacos"))
    if tbe is None:
        m_be = re.search(r"决策保本\s*(-?[\d.]+)%", clean_pre)
        tbe = parse_float(m_be.group(1)) if m_be else None
    tcpa = parse_float(macro.get("tcpa"))
    tacos_delta = parse_float(deltas.get("tacos_delta_pp"))

    daily_units = parse_float(r7.get("daily_units"))
    units_delta = parse_float(deltas.get("units_delta_pct"))
    org_units = parse_float(r7.get("daily_organic_units"))
    ad_units = parse_float(r7.get("daily_ad_units"))
    org_share = parse_float(r7.get("organic_unit_share_pct"))
    nat_cvr = parse_float(r7.get("avg_nature_cvr_pct"))
    ad_cvr = parse_float(r7.get("avg_ad_cvr_pct"))
    small_bsr = r7.get("small_bsr")

    sales_min = parse_float(n7.get("expected_daily_sales_min"))
    sales_floor = parse_float(n7.get("circuit_breaker_daily_sales_floor"))
    gp_target = parse_float(n7.get("expected_daily_contribution_profit_target"))

    cb_used = parse_float(cb.get("change_budget_used_usd"))
    cb_cap = parse_float(cb.get("change_budget_cap_usd"))
    cb_pct = parse_float(cb.get("change_budget_used_pct"))
    cb_limit = parse_float(cb.get("change_budget_share_limit_pct")) or 35.0
    cb_spend30 = parse_float(cb.get("portfolio_daily_spend_30d"))
    cb_def = int(cb.get("deferred_count") or 0)

    confounders = macro.get("confounders") or []
    conf_codes = [str(c.get("code", "")) for c in confounders if isinstance(c, dict) and c.get("code")]

    return {
        "h1": h1,
        "asin": asin,
        "country": country,
        "report_dt": report_dt,
        "shop": shop,
        "portfolio": portfolio or report_path.parent.parent.name,
        "win_30d": win_30d,
        "stage_mode": stage_mode,
        "peak_phase": peak_phase,
        "verdict": str(macro.get("verdict") or ""),
        "verdict_cn": verdict_cn,
        "shrinkage_guard": bool(macro.get("velocity_shrinkage_guard")),
        "confounders": confounders,
        "conf_codes": conf_codes,
        "has_refund_alert": "CRITICAL_REFUND_ALERT" in md_text,
        "has_cogs_missing": "DATA_MISSING: COGS" in md_text,
        "daily_sales": daily_sales,
        "sales_delta": sales_delta,
        "daily_profit": daily_profit,
        "profit_delta_usd": profit_delta_usd,
        "profit_delta_pct": profit_delta_pct,
        "real_tacos": real_tacos,
        "tacos_delta": tacos_delta,
        "target_tacos": target_tacos,
        "target_acos": target_acos if target_acos is not None else 20.0,
        "tbe": tbe,
        "tcpa": tcpa,
        "daily_units": daily_units,
        "units_delta": units_delta,
        "org_units": org_units,
        "ad_units": ad_units,
        "org_share": org_share,
        "nat_cvr": nat_cvr,
        "ad_cvr": ad_cvr,
        "small_bsr": small_bsr,
        "sales_min": sales_min,
        "sales_floor": sales_floor,
        "gp_target": gp_target,
        "cb_used": cb_used,
        "cb_cap": cb_cap,
        "cb_pct": cb_pct,
        "cb_limit": cb_limit,
        "cb_spend30": cb_spend30,
        "cb_def": cb_def,
        "report_key": report_path.stem,
    }


# =============================================================================
# 5. Section 5 Deep Campaign Parser & Action Fusion
# =============================================================================

def parse_campaign_block(index: int, name: str, block_md: str, wh_title: str) -> Dict[str, Any]:
    lines = block_md.splitlines()
    conclusion = ""
    budget_line = ""
    placement_line = ""
    default_bid_line = ""
    perf_line = ""
    real_pl_line = ""
    notes_lines: List[str] = []

    entities: List[Dict[str, Any]] = []
    cur_ent: Optional[Dict[str, Any]] = None
    in_entities = False

    for raw_line in lines[1:]:
        line = raw_line.rstrip()
        stripped = line.strip()
        if not stripped:
            continue

        # Detect start of entity list
        if re.match(r"^-\s+\*\*(?:核心投放词|本期实体级执行卡片|商品投放|投放词|实体级执行卡片)", stripped):
            in_entities = True
            cur_ent = None
            continue

        # Detect activity-level footer notes (exits entity list)
        if re.match(r"^-\s+\*\*(?:本活动搜索词清洗|搜索词清洗|移词隔离|展位健康度诊断|注|备注)", stripped):
            in_entities = False
            cur_ent = None
            notes_lines.append(stripped)
            continue

        if not in_entities:
            m_conc = re.match(r"^-\s+\*\*活动结论与状态标签\*\*[：:]\s*(.+)$", stripped)
            if m_conc:
                conclusion = strip_md_ticks(m_conc.group(1))
                continue
            if re.match(r"^-\s+\*\*活动层核心参数", stripped):
                continue
            if stripped.startswith("- 日预算") or stripped.startswith("- **日预算"):
                budget_line = strip_md_ticks(stripped.lstrip("- ").strip())
                continue
            if stripped.startswith("- 位置溢价") or stripped.startswith("- **位置溢价"):
                placement_line = strip_md_ticks(stripped.lstrip("- ").strip())
                continue
            if stripped.startswith("- 广告组默认") or stripped.startswith("- **广告组默认") or "领星分时状态" in stripped:
                default_bid_line = strip_md_ticks(stripped.lstrip("- ").strip())
                continue
            if stripped.startswith("- 活动多窗口") or stripped.startswith("- **活动多窗口"):
                perf_line = strip_md_ticks(stripped.lstrip("- ").strip())
                continue
            if stripped.startswith("- 真实全广告位") or stripped.startswith("- **真实全广告位") or "HSA 展位" in stripped or "真实展位" in stripped:
                real_pl_line = strip_md_ticks(stripped.lstrip("- ").strip())
                continue
            if stripped.startswith("- 展位健康度诊断") or stripped.startswith("- **展位健康度诊断"):
                notes_lines.append(stripped)
                continue
            # Preserve any uncategorized text/table line in notes
            notes_lines.append(raw_line)
        else:
            m_ent = re.match(r"^-\s+\*\*实体对象\*\*[：:]\s*(.+)$", stripped)
            if m_ent:
                cur_ent = parse_entity_header(m_ent.group(1))
                entities.append(cur_ent)
                continue
            if cur_ent is not None:
                m_rk = re.match(r"^-\s+\*\*当前排名\*\*[：:]\s*(.+)$", stripped)
                if m_rk:
                    cur_ent["rank_raw"] = strip_md_ticks(m_rk.group(1))
                    continue
                m_pf = re.match(r"^-\s+\*\*历史表现\*\*[：:]\s*(.+)$", stripped)
                if m_pf:
                    cur_ent["perf_raw"] = strip_md_ticks(m_pf.group(1))
                    continue
                m_st = re.match(r"^-\s+\*\*执行策略\*\*[：:]\s*(.+)$", stripped)
                if m_st:
                    cur_ent["strategy_raw"] = strip_md_ticks(m_st.group(1))
                    continue
            # Fallback if non-entity bullet appeared inside entity block
            notes_lines.append(raw_line)

    # Parse structured 4-cell dashboard parameters
    params = parse_campaign_params(budget_line, placement_line, default_bid_line, perf_line, real_pl_line)

    # Enrich each entity card
    for ent in entities:
        enrich_md_entity(ent)

    return {
        "index": index,
        "id": f"camp-{index}",
        "name": name,
        "warehouse": wh_title,
        "conclusion": conclusion,
        "params": params,
        "md_entities": entities,
        "notes_md": "\n".join(notes_lines).strip(),
        "actions": [],
        "hold_entities": [],
        "watch_rows": [],
    }


def parse_entity_header(raw: str) -> Dict[str, Any]:
    clean = strip_md_ticks(raw)
    has_timing = bool(re.search(r"领星分时|分时模板|timing_base_value|分时基准值", clean))
    m_tb = re.search(r"分时基准值\s*\$?([\d.]+)", clean)
    timing_base = f"${m_tb.group(1)}" if m_tb else ""
    # Extract match type in [exact] or （精准/广泛/词组）
    match_type = ""
    entity_name = clean
    m_br = re.match(r"^(.+?)\s*\[([A-Za-z0-9_]+)\]", clean)
    if m_br:
        entity_name = m_br.group(1).strip()
        match_type = m_br.group(2).strip()
    else:
        m_cn = re.match(r"^(.+?)[（(](精准|广泛|词组|精确|exact|broad|phrase|negativeExact|asinSameAs)[^）)]*[）)]", clean, re.I)
        if m_cn:
            entity_name = m_cn.group(1).strip()
            mt_map = {"精准": "exact", "精确": "exact", "广泛": "broad", "词组": "phrase"}
            match_type = mt_map.get(m_cn.group(2), m_cn.group(2))
        else:
            entity_name = re.split(r"[（(]", clean)[0].strip()

    return {
        "entity": entity_name,
        "match_type": match_type,
        "has_timing": has_timing,
        "timing_base": timing_base,
        "rank_raw": "",
        "perf_raw": "",
        "strategy_raw": "",
        "consumed": False,
    }


def enrich_md_entity(ent: Dict[str, Any]) -> None:
    st = ent.get("strategy_raw", "")
    # Extract old -> new bid
    m_bid = re.search(r"\$(\d+(?:\.\d+)?)\s*→[^$]{0,24}\$(\d+(?:\.\d+)?)", st)
    ent["old_bid"] = f"${m_bid.group(1)}" if m_bid else ""
    ent["new_bid"] = f"${m_bid.group(2)}" if m_bid else ""
    m_eff = re.search(r"折合(?:首页顶部|顶部|顶展)[^$]{0,12}\$(\d+(?:\.\d+)?)", st)
    ent["eff_tos"] = f"${m_eff.group(1)}" if m_eff else ""
    if "timing_base_value" in st or "分时基准值" in st:
        ent["has_timing"] = True
    m_exp = re.search(r"预期[：:]\s*([^；;。]+(?:[。]?))", st)
    m_ver = re.search(r"验证[：:]\s*([^；;。]+)", st)
    m_rb = re.search(r"回滚[：:]\s*(.+)$", st)
    ent["expected"] = m_exp.group(1).strip() if m_exp else ""
    ent["verify"] = m_ver.group(1).strip() if m_ver else ""
    ent["rollback"] = m_rb.group(1).strip() if m_rb else ""
    ent["is_hold"] = (
        bool(re.search(r"保持基础竞价|保持现状|保持.*不动|锁定保持|顺延保持|大促锁保持|单杠杆锁|单杠杆观察|观察期|守位不连砍|极低花费保持|稳态保持|触及.*硬底价", st))
        and (not ent["old_bid"] or ent["old_bid"] == ent["new_bid"])
    )


def parse_campaign_params(
    budget_line: str,
    placement_line: str,
    default_bid_line: str,
    perf_line: str,
    real_pl_line: str,
) -> Dict[str, Any]:
    # 1. Budget & OOB + Strategy
    m_b = re.search(r"日预算[：:]\s*\$?([\d,]+\.\d+|\d+)(?:[^→｜|]*?)→\s*(?:[^$｜|]*?\$?([\d,]+\.\d+|\d+)|([^（(｜|\n]+))", budget_line)
    b_old = ""
    b_new = ""
    if m_b:
        b_old = f"${float(m_b.group(1).replace(',', '')):.2f}"
        if m_b.group(2):
            b_new = f"${float(m_b.group(2).replace(',', '')):.2f}"
        else:
            b_new = b_old
    else:
        m_b1 = re.search(r"日预算[：:]\s*\$?([\d,]+\.\d+|\d+)", budget_line)
        if m_b1:
            b_old = f"${float(m_b1.group(1).replace(',', '')):.2f}"
            b_new = b_old
    b_changed = bool(b_old and b_new and b_old != b_new)

    m_inb = re.search(r"在预算内\s*([\d.]+)%", budget_line) or re.search(r"([\d.]+)%\s*在预算内", budget_line)
    in_budget_pct = parse_float(m_inb.group(1)) if m_inb else None
    m_oob_h = (
        re.search(r"oob_avg_hours\s*[=：:]\s*([\d.]+)\s*h?", budget_line, re.I)
        or re.search(r"OOB\s*([\d.]+h|早竭[^\s，,）)]*)", budget_line)
    )
    oob_hours_val = parse_float(m_oob_h.group(1)) if m_oob_h else None
    has_oob = bool(
        (in_budget_pct is not None and in_budget_pct < 98.0)
        or (oob_hours_val is not None and oob_hours_val > 0.0)
        or (m_oob_h and oob_hours_val is None and "--" not in m_oob_h.group(1))
        or ("早竭断流" in budget_line)
        or ("触发 超预算" in budget_line and (in_budget_pct is None or in_budget_pct < 99.5))
    )
    oob_label = ""
    if m_oob_h and "--" not in m_oob_h.group(1):
        raw_oh = m_oob_h.group(1).strip()
        if re.match(r"^[\d.]+$", raw_oh):
            raw_oh += "h"
        oob_label = f"OOB {raw_oh}"
        if in_budget_pct is not None and oob_hours_val == 0.0:
            oob_label = f"在预算内 {in_budget_pct:.0f}%"
    elif in_budget_pct is not None:
        oob_label = f"在预算内 {in_budget_pct:.0f}%"

    m_strat = re.search(r"(?:竞价策略|竞价优化)[：:]\s*([^→｜|]+?)\s*→\s*([^（(｜|]+)", budget_line)
    strat_old = re.sub(r"[（(]Cohort[^）)]*[）)]", "", m_strat.group(1)).strip() if m_strat else ""
    strat_new = m_strat.group(2).strip() if m_strat else ""
    strat_changed = bool(
        strat_old and strat_new
        and "保持" not in strat_new
        and strat_old.lower() != strat_new.lower()
    )
    m_coh = (
        re.search(r"ShopperCohort\s*([+-]?[\d.]+%)", budget_line, re.I)
        or re.search(r"Cohort%?[：:\s]*([+-]?[\d.]+%)", budget_line, re.I)
        or re.search(r"人群溢价[：:\s]*([+-]?[\d.]+%)", budget_line)
    )
    cohort = m_coh.group(1) if m_coh else "0%"

    # 2. Placements (TOS / PP / ROS)
    m_pl = re.search(
        r"(\d+%)\s*/\s*(\d+%)\s*/\s*(\d+%)\s*→\s*(.+)$",
        placement_line,
    )
    pl_old = f"{m_pl.group(1)} / {m_pl.group(2)} / {m_pl.group(3)}" if m_pl else ""
    tos_pct = int(m_pl.group(1).rstrip("%")) if m_pl else 0
    pl_new_raw = m_pl.group(4).strip() if m_pl else ""
    m_pl_new = re.search(r"(\d+%)\s*/\s*(\d+%)\s*/\s*(\d+%)", pl_new_raw)
    pl_new = f"{m_pl_new.group(1)} / {m_pl_new.group(2)} / {m_pl_new.group(3)}" if m_pl_new else pl_new_raw
    pl_changed = bool(pl_old and pl_new and "保持" not in pl_new_raw and pl_old != pl_new)

    # 3. Default Base Bid & Timing Status
    parts_db = [x.strip() for x in re.split(r"[｜|]", default_bid_line) if x.strip()]
    def_bid_text = ""
    timing_text = ""
    for part in parts_db:
        if "领星分时" in part or part.startswith("分时状态"):
            timing_text = re.sub(r"^领星分时状态[：:]\s*", "", part)
        elif "默认基础竞价" in part or not def_bid_text:
            def_bid_text = re.sub(r"^广告组默认基础竞价[：:]\s*", "", part)
    has_timing = bool(
        timing_text
        and not re.match(r"^(?:未应用|无|未绑定|未开启)\b", timing_text.strip())
        and ("模板" in timing_text or "timing_base_value" in timing_text or "绑" in timing_text or "运行" in timing_text or "启用" in timing_text)
    )

    # 4. Multi-Window Performance (30d / 14d / 7d / 3d)
    windows: List[Dict[str, Any]] = []
    if perf_line:
        body = re.sub(r"^活动多窗口实绩[^：:]*[：:]\s*", "", perf_line)
        segs = re.split(r"\s*[｜|]\s*", body)
        for seg in segs:
            lbl = ""
            if re.search(r"30\s*天|30d", seg):
                lbl = "30d"
            elif re.search(r"14\s*天|14d", seg):
                lbl = "14d"
            elif re.search(r"7\s*天|7d", seg):
                lbl = "7d"
            elif re.search(r"3\s*天|3d", seg):
                lbl = "3d"
            if not lbl:
                continue
            m_sp = re.search(r"\$([\d,]+(?:\.\d+)?)", seg)
            m_ord = re.search(r"(\d+)\s*单", seg)
            m_ac = re.search(r"(?:ACOS\s*|/\s*)([\d.]+%)", seg)
            zero_ord = bool(re.search(r"--\s*\(0单\)", seg) or (m_ord and int(m_ord.group(1)) == 0 and m_sp and float(m_sp.group(1).replace(",", "")) > 0))
            m_dc = re.search(r"ΔCPC\s*([+-]?[\d.]+%)", seg)
            m_di = re.search(r"ΔImp\s*([+-]?[\d.]+%)", seg)
            windows.append({
                "label": lbl,
                "spend": f"${m_sp.group(1)}" if m_sp else "--",
                "orders": int(m_ord.group(1)) if m_ord else None,
                "acos_str": "-- (0单)" if zero_ord else (m_ac.group(1) if m_ac else "--"),
                "acos_val": None if zero_ord else (parse_float(m_ac.group(1)) if m_ac else None),
                "zero_ord": zero_ord,
                "delta_cpc": m_dc.group(1) if m_dc else "",
                "delta_imp": m_di.group(1) if m_di else "",
            })

    # 5. Real Placements (TOS / PP / ROS / OFF)
    placements: List[Dict[str, Any]] = []
    if real_pl_line:
        body = re.sub(r"^(?:真实全广告位拆解|\d+d\s*真实\s*HSA\s*展位|真实\s*HSA\s*展位)[^：:]*[：:]\s*", "", real_pl_line)
        segs = re.split(r"\s*[｜|]\s*", body)
        for seg in segs:
            key = ""
            if "TOS" in seg or "首页顶部" in seg:
                key = "TOS"
            elif "PP" in seg or "商品页" in seg or "Detail Page" in seg:
                key = "PP"
            elif "ROS" in seg or "其余搜索" in seg or "OTHER" in seg:
                key = "ROS"
            elif "OFF" in seg or "站外" in seg:
                key = "OFF"
            if not key:
                continue
            m_sp = re.search(r"\$([\d,]+(?:\.\d+)?)", seg)
            m_sh = re.search(r"[（(]\s*([\d.]+)%", seg)
            m_ord = re.search(r"(\d+)\s*单", seg)
            m_ac = re.search(r"(?:ACOS\s*|,\s*)([\d.]+)%\s*(?:[）),]|$)", seg)
            zero_ord = bool(re.search(r"--\s*\(0单\)", seg) or (m_ord and int(m_ord.group(1)) == 0 and m_sp and float(m_sp.group(1).replace(",", "")) >= 15))
            share = parse_float(m_sh.group(1)) if m_sh else 0.0
            spend_num = parse_float(m_sp.group(1)) if m_sp else 0.0
            ac_num = None if zero_ord else (parse_float(m_ac.group(1)) if m_ac else None)
            is_leak = bool(
                (key == "OFF" and ((share or 0) >= 20 or (spend_num or 0) >= 15) and (zero_ord or (ac_num is not None and ac_num > 30)))
                or (zero_ord and (spend_num or 0) >= 25)
                or ("止血" in seg)
            )
            placements.append({
                "key": key,
                "spend": f"${m_sp.group(1)}" if m_sp else "$0.00",
                "share": share or 0.0,
                "orders": int(m_ord.group(1)) if m_ord else 0,
                "acos_str": "-- (0单)" if zero_ord else (f"{ac_num:.1f}%" if ac_num is not None else "--"),
                "acos_val": ac_num,
                "zero_ord": zero_ord,
                "is_leak": is_leak,
            })

    return {
        "budget_old": b_old,
        "budget_new": b_new,
        "budget_changed": b_changed,
        "in_budget_pct": in_budget_pct,
        "has_oob": has_oob,
        "oob_label": oob_label,
        "strat_old": strat_old,
        "strat_new": strat_new,
        "strat_changed": strat_changed,
        "cohort": cohort,
        "pl_old": pl_old,
        "pl_new": pl_new,
        "pl_changed": pl_changed,
        "tos_pct": tos_pct,
        "def_bid_text": def_bid_text,
        "timing_text": timing_text,
        "has_timing": has_timing,
        "windows": windows,
        "placements": placements,
    }


def parse_section_5(
    sec5_body: str,
    fused_actions: List[Dict[str, Any]],
    watch_rows: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """Parse Section 5 into warehouse groups, structured campaign cards, trailing subsections, and global actions."""
    h3_matches = list(re.finditer(r"^###\s+(.+)$", sec5_body, re.M))
    intro_md = sec5_body[: h3_matches[0].start()].strip() if h3_matches else ""

    wh_groups: List[Dict[str, Any]] = []
    trailing_subs: List[Dict[str, str]] = []
    all_camps: List[Dict[str, Any]] = []

    h4_pat = re.compile(
        r"^####\s+(?:活动\s*`?(\d+)`?\s*[：:]|(\d+)\s*[.．、])\s*(?:`([^`\r\n]+?)`(?:\s*[^\r\n]*)?|([^（(\r\n]+?)(?:\s*[（(][^\r\n]*)?)\s*$",
        re.M,
    )

    def _process_h3_block(title: str, content: str) -> None:
        h4s = list(h4_pat.finditer(content))
        if not h4s:
            trailing_subs.append({"title": title, "body": content.strip()})
            return
        pre = content[: h4s[0].start()].strip()
        group_camps: List[Dict[str, Any]] = []
        for idx, m in enumerate(h4s):
            c_idx = int(m.group(1) or m.group(2))
            c_name = (m.group(3) or m.group(4) or "").strip()
            end = h4s[idx + 1].start() if idx + 1 < len(h4s) else len(content)
            c_block = content[m.start(): end].strip()
            camp = parse_campaign_block(c_idx, c_name, c_block, title)
            group_camps.append(camp)
            all_camps.append(camp)
        wh_groups.append({"title": title, "intro": pre, "campaigns": group_camps})

    if h3_matches:
        for i, hm in enumerate(h3_matches):
            title = hm.group(1).strip()
            end = h3_matches[i + 1].start() if i + 1 < len(h3_matches) else len(sec5_body)
            _process_h3_block(title, sec5_body[hm.end(): end])
    else:
        _process_h3_block("5.1 全部广告活动", sec5_body)

    # Index campaigns by exact name (and case-insensitive fallback for read-only watch rows)
    camp_by_name: Dict[str, Dict[str, Any]] = {c["name"]: c for c in all_camps}
    camp_by_low: Dict[str, Dict[str, Any]] = {c["name"].lower(): c for c in all_camps}

    global_ngrams: List[Dict[str, Any]] = []
    global_other: List[Dict[str, Any]] = []
    global_watch_rows: List[Dict[str, str]] = []

    for act in fused_actions:
        cname = act["campaign"]
        if cname == "ALL_NON_EXACT" and act["action_type"] == "Negative_Phrase":
            global_ngrams.append(act)
        elif cname in camp_by_name:
            camp_by_name[cname]["actions"].append(act)
        else:
            global_other.append(act)

    for wr in (watch_rows or []):
        wc = (wr.get("campaign") or "").strip()
        if not wc and not (wr.get("query") or "").strip():
            continue
        target_c = camp_by_name.get(wc) or camp_by_low.get(wc.lower())
        if target_c is not None:
            target_c["watch_rows"].append(wr)
        else:
            global_watch_rows.append(wr)

    # Fuse markdown entity metadata into each campaign's actions & build hold list
    prio_rank = {"P0": 0, "P1": 1, "P2": 2}
    for camp in all_camps:
        md_ents = camp["md_entities"]
        ent_idx_exact = {}
        ent_idx_name = {}
        for me in md_ents:
            en_l = me["entity"].lower().strip()
            mt_l = me["match_type"].lower().strip()
            ent_idx_exact[(en_l, mt_l)] = me
            if en_l not in ent_idx_name:
                ent_idx_name[en_l] = me

        # Attach metadata & update 4-cell dashboard flags
        for act in camp["actions"]:
            en_l = act["target_entity"].lower().strip()
            mt_l = act["match_type"].lower().strip()
            matched = ent_idx_exact.get((en_l, mt_l)) or ent_idx_name.get(en_l)
            if matched:
                matched["consumed"] = True
                act["md_entity"] = matched
                if matched.get("has_timing"):
                    camp["params"]["has_timing"] = True
            else:
                act["md_entity"] = None

            if "timing_base_value" in act["current_value"] or "分时基准值" in act["current_value"] or "分时" in act["current_value"]:
                camp["params"]["has_timing"] = True
                act["is_timing"] = True
            elif matched and matched.get("has_timing"):
                act["is_timing"] = True
            else:
                act["is_timing"] = False

            # Synchronize campaign-level bulk actions with 4-cell dashboard
            at = act["action_type"]
            if at in ("Increase_Budget", "Lower_Budget", "Update_Budget", "High_Refund_Throttle_Budget"):
                camp["params"]["budget_changed"] = True
                if not camp["params"]["budget_new"] and act["recommended_value"]:
                    camp["params"]["budget_new"] = act["recommended_value"]
                if not camp["params"]["budget_old"]:
                    m_cb = re.search(r"\$([\d,]+\.\d+|\d+)", act["current_value"])
                    if m_cb:
                        camp["params"]["budget_old"] = f"${float(m_cb.group(1).replace(',', '')):.2f}"
            elif at in ("Placement_TOS_PP_ROS", "Placement_TOS", "Placement_PP", "Placement_ROS", "Emergency_Placement_Throttle"):
                camp["params"]["pl_changed"] = True
            elif at == "Update_Bidding_Strategy":
                camp["params"]["strat_changed"] = True

        # Sort actions inside campaign: P0 -> camp_param -> bid -> neg -> harvest
        def _act_sort_key(a: Dict[str, Any]) -> Tuple[int, int, int]:
            p = prio_rank.get(a["priority"], 2)
            cat = 0 if a["is_p0"] else (1 if "camp_param" in a["tags"] else (2 if "bid" in a["tags"] else (3 if "neg" in a["tags"] else 4)))
            return (p, cat, a["bulk_idx"])

        camp["actions"].sort(key=_act_sort_key)

        # Unconsumed MD entities become Hold words (or fallback actions if no bulk TSV was given)
        for idx_me, me in enumerate(md_ents):
            if not me["consumed"]:
                if not fused_actions and not me["is_hold"] and (me["old_bid"] != me["new_bid"] or re.search(r"移除否定|暂停|精准否定|竞品否定|收割|提权|降价", me["strategy_raw"])):
                    st = me["strategy_raw"]
                    act_t = "Update_Bid"
                    if "移除否定" in st:
                        act_t = "Remove_Negative"
                    elif "暂停" in st:
                        act_t = "Pause_Keyword"
                    elif "精准否定" in st:
                        act_t = "Negative_Exact"
                    elif "物理冲突精准观察" in st:
                        act_t = "Probe_Conflict_To_Exact"
                    elif "收割" in st:
                        act_t = "Harvest_To_Exact"
                    elif me["old_bid"] and me["new_bid"] and (parse_float(me["new_bid"]) or 0) > (parse_float(me["old_bid"]) or 0):
                        act_t = "Increase_Bid"
                    elif me["old_bid"] and me["new_bid"] and (parse_float(me["new_bid"]) or 0) < (parse_float(me["old_bid"]) or 0):
                        act_t = "Lower_Bid"
                    is_p0 = act_t in P0_ACTION_TYPES or "P0" in st
                    camp["actions"].append({
                        "bulk_idx": 10000 + idx_me,
                        "action_id": f"md-{camp['index']}-{idx_me}",
                        "action_type": act_t,
                        "campaign": camp["name"],
                        "target_entity": me["entity"],
                        "match_type": me["match_type"] or "entity",
                        "current_value": me["old_bid"] or me["perf_raw"],
                        "recommended_value": me["new_bid"] or st[:40],
                        "reason": st,
                        "lever_type": "P0_COMPLIANCE_NEGATIVE" if is_p0 else "BID",
                        "planned_path": "--",
                        "expected_effect": me["expected"],
                        "verify_date": me["verify"],
                        "rollback_rule": me["rollback"],
                        "priority": "P0" if is_p0 else ("P2" if act_t in HARVEST_ACTION_TYPES else "P1"),
                        "is_p0": is_p0,
                        "tags": ({"p0"} if is_p0 else set()) | ({"bid"} if act_t in BID_ACTION_TYPES else set()) | ({"neg"} if act_t in NEG_PAUSE_ACTION_TYPES else set()) | ({"harvest"} if act_t in HARVEST_ACTION_TYPES else set()),
                        "inherit_days": 0,
                        "exc_code": "",
                        "md_entity": me,
                        "is_timing": bool(me["has_timing"]),
                    })
                else:
                    camp["hold_entities"].append(me)

        # Determine campaign card visual status & filter tags
        has_change = len(camp["actions"]) > 0
        c_tags = set()
        if has_change:
            c_tags.add("changed")
            for a in camp["actions"]:
                c_tags.update(a["tags"])
            if any(a["is_p0"] for a in camp["actions"]):
                camp["status"] = "p0"
            elif any(
                a["action_type"] in DOWNWARD_BID_TYPES
                or a["action_type"] in ("Lower_Budget", "High_Refund_Throttle_Budget", "Placement_TOS_PP_ROS", "Placement_TOS", "Placement_PP", "Placement_ROS", "Update_Bidding_Strategy", "Negative_Exact", "Negative_Target", "Negative_Phrase", "Archive_Fragmented_Campaign")
                for a in camp["actions"]
            ):
                camp["status"] = "warn"
            else:
                camp["status"] = "grow"
        else:
            c_tags.add("hold")
            camp["status"] = "hold"
        camp["has_change"] = has_change
        camp["filter_tags"] = sorted(c_tags)

    return {
        "intro_md": intro_md,
        "wh_groups": wh_groups,
        "all_camps": all_camps,
        "trailing_subs": trailing_subs,
        "global_ngrams": global_ngrams,
        "global_other": global_other,
        "global_watch_rows": global_watch_rows,
    }


# =============================================================================
# 6. Action Row Renderers (Before -> After, Metrics Micro-Badges, Reason)
# =============================================================================

def clean_display_reason(reason: str) -> str:
    s = reason.strip()
    s = re.sub(r"^(?:\[例外\s*E[1-5][a-z]?[^\]]*\]\s*)+", "", s)
    s = re.sub(r"^(?:\[待执行继承·连续\d+天\]\s*)+", "", s)
    return s.strip()


def _concise_xiyou_hint(text: str) -> Tuple[str, str]:
    """Return (short_label, original_hint) when verbose Xiyou unranked/unindexed notice is present."""
    if not text:
        return "", ""
    if re.search(r"西柚(?:排名)?未入榜|西柚未上榜|自然位\s*#\s*--", text):
        return "OR: 未入榜", text.strip()
    if re.search(r"西柚未建位|西柚未建立|西柚未建档|西柚暂无排名|暂无西柚", text):
        return "西柚: 未建档", text.strip()
    return "", ""


def _shorten_chip_text(text: str, limit: int = 24) -> str:
    s = re.sub(r"\s+", " ", (text or "").strip())
    if len(s) <= limit:
        return s
    return s[: limit - 1].rstrip() + "…"


def extract_action_metrics(act: Dict[str, Any], target_acos: float) -> str:
    md_ent = act.get("md_entity") or {}
    cur_raw = (act.get("current_value") or "").strip()
    rank_src = f"{md_ent.get('rank_raw', '')} {cur_raw} {act.get('reason', '')}"
    perf_src = f"{md_ent.get('perf_raw', '')} {cur_raw}"

    row1_chips: List[str] = []
    # OR rank + delta
    m_or = re.search(r"(?:自然位|OR)\s*#(\d+)(?:\s*[（(]?(?:ΔOR[：:\s]*)?([↑↓+-]\d+)?[）)]?)?", rank_src)
    if m_or:
        delta_html = ""
        d = m_or.group(2) or ""
        if d.startswith("↑"):
            delta_html = f' <span class="rk-up">{esc(d)}</span>'
        elif d.startswith("↓"):
            delta_html = f' <span class="rk-down">{esc(d)}</span>'
        row1_chips.append(f'<span class="m-chip">OR #{m_or.group(1)}{delta_html}</span>')
    # SP rank + delta
    m_sp = re.search(r"(?:广告位|SP)\s*#(\d+)(?:\s*[（(]?(?:ΔSP[：:\s]*)?([↑↓+-]\d+)?[）)]?)?", rank_src)
    if m_sp:
        delta_html = ""
        d = m_sp.group(2) or ""
        if d.startswith("↑"):
            delta_html = f' <span class="rk-up">{esc(d)}</span>'
        elif d.startswith("↓"):
            delta_html = f' <span class="rk-down">{esc(d)}</span>'
        row1_chips.append(f'<span class="m-chip">SP #{m_sp.group(1)}{delta_html}</span>')
    # ABA
    m_aba = re.search(r"ABA[^#\d]{0,8}#([\d,]+)", rank_src)
    if m_aba:
        row1_chips.append(f'<span class="m-chip">ABA #{esc(m_aba.group(1))}</span>')

    # Concise Xiyou unindexed/unranked status badge (full raw sentence in hover title)
    if not m_or:
        xy_short, xy_tip = _concise_xiyou_hint(f"{md_ent.get('rank_raw', '')} {cur_raw}")
        if xy_short:
            row1_chips.append(f'<span class="m-chip" title="{esc(xy_tip)}">{esc(xy_short)}</span>')

    row2_chips: List[str] = []
    # 30d spend & orders / clicks (v2.3.1: capture both '3点击1单'/'1点击1订单' without losing order count)
    m_30s = re.search(r"30[d天][^$]{0,8}\$([\d,]+\.\d+|\d+)", perf_src)
    m_30o = re.search(r"(?:(?<=点击)\s*|(?:出单\s*|/\s*|[,，]\s*|\s))(\d+)\s*订?单", perf_src)
    m_clk = re.search(r"(\d+)\s*点(?:击)?", perf_src)
    rendered_zero_in_chip = False
    if m_30s and m_clk and m_30o:
        zero_chip_cls = " acos-bad" if m_30o.group(1) == "0" else ""
        if m_30o.group(1) == "0":
            rendered_zero_in_chip = True
        row2_chips.append(
            f'<span class="m-chip{zero_chip_cls}">30d ${m_30s.group(1)} · {m_clk.group(1)}点{m_30o.group(1)}单</span>'
        )
    elif m_30s and m_30o:
        row2_chips.append(f'<span class="m-chip">30d ${m_30s.group(1)} · {m_30o.group(1)}单</span>')
    elif m_30s and m_clk:
        row2_chips.append(f'<span class="m-chip">30d ${m_30s.group(1)} · {m_clk.group(1)}点</span>')
    elif m_30s:
        row2_chips.append(f'<span class="m-chip">30d ${m_30s.group(1)}</span>')
    else:
        # e.g. "30d表现: 6单, ACOS=11.3%, 7d=2单" or "日预算 $25.00 (14d 花费 $237.1, 14单)"
        m_win_sp = re.search(r"(14|7|30)d\s*花费\s*\$([\d,]+\.\d+|\d+)(?:[,，\s]*(\d+)\s*订?单)?", perf_src)
        m_30_perf_o = re.search(r"30d表现[：:\s]*(\d+)\s*订?单", perf_src)
        if m_win_sp:
            od_s = f" · {m_win_sp.group(3)}单" if m_win_sp.group(3) else ""
            row2_chips.append(
                f'<span class="m-chip" title="{esc(cur_raw)}">{m_win_sp.group(1)}d ${m_win_sp.group(2)}{od_s}</span>'
            )
        elif m_30_perf_o:
            row2_chips.append(f'<span class="m-chip">30d {m_30_perf_o.group(1)}单</span>')
            m_7o = re.search(r"7d\s*[=：:]\s*(\d+)\s*订?单", perf_src)
            if m_7o:
                row2_chips.append(f'<span class="m-chip">7d {m_7o.group(1)}单</span>')

    # ACOS
    m_ac = re.search(r"ACOS\s*[=：:]?\s*([\d.]+)%", perf_src, re.I)
    zero_ord = bool(re.search(r"0\s*单|0\s*订单|--\s*\(0单\)", perf_src))
    if m_ac:
        av = parse_float(m_ac.group(1))
        cls = acos_class(av, target_acos, False)
        row2_chips.append(f'<span class="m-chip {cls}">ACOS {m_ac.group(1)}%</span>')
    elif zero_ord and (m_30s or m_clk) and not rendered_zero_in_chip:
        row2_chips.append('<span class="m-chip acos-bad">0单</span>')

    # CVR / CVR_adj
    m_cvr = re.search(r"CVR_adj\s*([\d.]+)%", perf_src) or re.search(r"CVR\s*[=：:]?\s*([\d.]+)%", perf_src)
    if m_cvr:
        lbl = "CVR_adj" if "CVR_adj" in m_cvr.group(0) else "CVR"
        row2_chips.append(f'<span class="m-chip">{lbl} {m_cvr.group(1)}%</span>')

    # Orphan harvest hint (compact badge + full source campaign in tooltip)
    if act["action_type"] == "Harvest_To_Exact" and re.search(r"Negated\s+in\s+.+untargeted", cur_raw, re.I):
        row2_chips.append(f'<span class="m-chip" title="{esc(cur_raw)}">孤儿词 · 源仓已否</span>')

    # Self-blocking active keyword hint (compact chips, no bare 'bid=' or overflowing kw)
    if act["action_type"] == "Remove_Negative":
        m_sb = re.search(r"自锁同活动在投词\s*'([^']+)'\[([^\]]+)\]", cur_raw)
        if m_sb:
            sb_kw = m_sb.group(1).strip()
            sb_meta = m_sb.group(2).strip()
            tgt_kw = (act.get("target_entity") or "").strip()
            if sb_kw.lower() == tgt_kw.lower():
                row1_chips.append(f'<span class="m-chip acos-bad" title="自锁同活动在投词: {esc(sb_kw)}">自锁同名词</span>')
            else:
                short_kw = _shorten_chip_text(sb_kw, 20)
                row1_chips.append(f'<span class="m-chip acos-bad" title="自锁同活动在投词: {esc(sb_kw)}">自锁: {esc(short_kw)}</span>')
            m_mt = re.search(r"\b(exact|broad|phrase|auto|asin)\b", sb_meta, re.I)
            m_bd = re.search(r"\$([\d.]+)", sb_meta)
            m_od = re.search(r"30d\s*=\s*(\d+)\s*单", sb_meta)
            if m_mt or m_bd or m_od:
                if m_mt:
                    row2_chips.append(f'<span class="m-chip">{esc(m_mt.group(1).lower())}</span>')
                if m_bd:
                    row2_chips.append(f'<span class="m-chip">现价 ${m_bd.group(1)}</span>')
                if m_od:
                    ocls = " acos-bad" if m_od.group(1) == "0" else ""
                    row2_chips.append(f'<span class="m-chip{ocls}">30d {m_od.group(1)}单</span>')
            else:
                row2_chips.append(f'<span class="m-chip" title="{esc(sb_meta)}">{esc(_shorten_chip_text(sb_meta, 22))}</span>')

    # Pause keyword label hint
    if act["action_type"] in ("Pause_Keyword", "Pause_Target") and not row2_chips:
        m_lbl = re.search(r"label=([A-Za-z0-9_]+)", cur_raw)
        m_pb = re.search(r"\$([\d.]+)", cur_raw)
        if m_pb:
            row1_chips.append(f'<span class="m-chip">现价 ${m_pb.group(1)}</span>')
        if m_lbl:
            raw_lbl = m_lbl.group(1)
            lbl_map = {
                "is_not_material_claim": "IS NOT: 材质冲突",
                "is_not_product_type": "IS NOT: 错品类",
                "is_not_hard_conflict": "IS NOT: 硬冲突",
                "restricted_term": "P0 违禁词",
            }
            disp_lbl = lbl_map.get(raw_lbl.lower(), _shorten_chip_text(raw_lbl, 22))
            row2_chips.append(f'<span class="m-chip acos-bad" title="label={esc(raw_lbl)}">{esc(disp_lbl)}</span>')

    # Dayparting baseline compact badge (+ bound template reconciliation chip if present)
    if not row1_chips and not row2_chips:
        m_dp = re.search(r"Baseline\s+Budget/Bid\s*\((\d+%)\)", cur_raw, re.I)
        if m_dp:
            row1_chips.append(f'<span class="m-chip" title="{esc(cur_raw)}">分时基准 {m_dp.group(1)}</span>')
            m_tpl = re.search(r"已绑模板[：:]\s*(.+)$", cur_raw)
            if m_tpl:
                tpl_txt = m_tpl.group(1).strip()
                row2_chips.append(
                    f'<span class="m-chip" title="需按实盘区间核对模板: {esc(tpl_txt)}">'
                    f'模板: {esc(_shorten_chip_text(tpl_txt, 22))}</span>'
                )

    if not row1_chips and not row2_chips:
        snippet = cur_raw
        xy_short, _ = _concise_xiyou_hint(snippet)
        if xy_short:
            row1_chips.append(f'<span class="m-chip" title="{esc(cur_raw)}">{esc(xy_short)}</span>')
        elif snippet:
            short_s = _shorten_chip_text(snippet, 24)
            title_attr = f' title="{esc(cur_raw)}"' if short_s != cur_raw else ""
            row1_chips.append(f'<span class="m-chip"{title_attr}>{esc(short_s)}</span>')

    parts = []
    if row1_chips:
        parts.append(f'<div class="metric-row">{"".join(row1_chips)}</div>')
    if row2_chips:
        parts.append(f'<div class="metric-row">{"".join(row2_chips)}</div>')
    return "".join(parts)


def render_change_cell(act: Dict[str, Any], camp: Optional[Dict[str, Any]]) -> str:
    at = act["action_type"]
    cur = act["current_value"]
    rec = act["recommended_value"]
    md_ent = act.get("md_entity") or {}
    tos_pct = camp["params"]["tos_pct"] if camp else 0
    is_timing = bool(act.get("is_timing"))
    timing_chip = '<span class="badge pill-amber">⏱ 改分时基准值</span>' if is_timing else ""

    # 1. Remove_Negative
    if at == "Remove_Negative":
        m_nid = re.search(r"negative_id=(\d+)", cur)
        sub = f'<span class="mono">negative_id: {m_nid.group(1)}</span>' if m_nid else "从该活动/组移除否定词"
        return (
            f'<div class="change-box chg-danger">'
            f'<div class="change-main"><span class="val-new is-danger">🔓 移除误杀否定</span></div>'
            f'<div class="change-sub">{sub}</div></div>'
        )

    # 2. Pause_Keyword / Pause_Target / Pause_Campaign
    if at in ("Pause_Keyword", "Pause_Target", "Pause_Campaign"):
        return (
            f'<div class="change-box chg-danger">'
            f'<div class="change-main"><span class="val-old">enabled</span><span class="val-arrow">→</span>'
            f'<span class="val-new is-danger">⏸ paused</span></div>'
            f'<div class="change-sub">立即暂停投放</div></div>'
        )

    # 3. Negative_Exact / Negative_Target / Negative_Phrase
    if at in ("Negative_Exact", "Negative_Target", "Negative_Phrase"):
        lbl = {"Negative_Exact": "🚫 添加精准否定", "Negative_Target": "🚫 添加竞品否定", "Negative_Phrase": "🚫 添加词组否定"}[at]
        return (
            f'<div class="change-box chg-down">'
            f'<div class="change-main"><span class="val-new is-down">{lbl}</span></div>'
            f'<div class="change-sub">{esc(act["match_type"])}</div></div>'
        )

    # 4. Harvest / Unpause / Conflict Exact Probe
    if at in HARVEST_ACTION_TYPES:
        m_rec_usd = re.search(r"\$(\d+(?:\.\d+)?)", rec)
        rec_disp = f"${m_rec_usd.group(1)}" if m_rec_usd else rec
        eff_html = ""
        if m_rec_usd and tos_pct > 0:
            eff_val = float(m_rec_usd.group(1)) * (1.0 + tos_pct / 100.0)
            eff_html = f'<span>顶展折合 <b class="mono">${eff_val:.2f}</b></span>'
        elif md_ent.get("eff_tos"):
            eff_html = f'<span>顶展折合 <b class="mono">{esc(md_ent["eff_tos"])}</b></span>'
        if at == "Probe_Conflict_To_Exact":
            verb = "🧪 精准观察测试"
            sub = eff_html or "物理冲突探索词隔离测试（不达标转否定）"
        else:
            verb = "▶ 复活启用" if "Unpause" in at else "🌱 新增精准"
            sub = eff_html or "第1阶段软交接（源仓保留3-5天）"
        return (
            f'<div class="change-box chg-harvest">'
            f'<div class="change-main"><span class="val-new is-harvest">{verb} {esc(rec_disp)}</span></div>'
            f'<div class="change-sub">{sub}</div></div>'
        )

    # 5. Bid or Budget numeric change ($old -> $new)
    if at in BID_ACTION_TYPES or at in ("Increase_Budget", "Lower_Budget", "Update_Budget", "High_Refund_Throttle_Budget"):
        m_new = re.search(r"\$([\d,]+(?:\.\d+)?)", rec)
        new_num = float(m_new.group(1).replace(",", "")) if m_new else None

        old_num = None
        if at in ("Increase_Budget", "Lower_Budget", "Update_Budget", "High_Refund_Throttle_Budget"):
            m_old = re.search(r"\$([\d,]+(?:\.\d+)?)", cur)
            if m_old:
                old_num = float(m_old.group(1).replace(",", ""))
            elif camp and camp["params"].get("budget_old"):
                old_num = parse_float(camp["params"]["budget_old"])
        else:
            m_old = (
                re.search(r"分时基准值[：:\s]*\$(\d+(?:\.\d+)?)", cur)
                or re.search(r"(?:当前基础竞价|基础竞价|当前竞价)[=：:\s]*\$(\d+(?:\.\d+)?)", cur)
                or re.search(r"\$(\d+(?:\.\d+)?)", md_ent.get("old_bid", ""))
                or re.search(r"\$(\d+(?:\.\d+)?)", cur)
            )
            if m_old:
                old_num = float(m_old.group(1))

        if new_num is not None:
            is_up = (old_num is not None and new_num > old_num) or at in UPWARD_BID_TYPES or at == "Increase_Budget"
            box_cls = "chg-up" if is_up else "chg-down"
            val_cls = "is-up" if is_up else "is-down"
            pct_html = ""
            if old_num and old_num > 0:
                dp = (new_num - old_num) / old_num * 100.0
                pct_html = f'<span class="val-pct {val_cls}">{dp:+.1f}%</span>'
            old_html = f'<span class="val-old">${old_num:,.2f}</span><span class="val-arrow">→</span>' if old_num is not None else ""
            sub_parts = []
            if at in BID_ACTION_TYPES:
                if md_ent.get("eff_tos"):
                    sub_parts.append(f'<span>顶展折合 <b class="mono">{esc(md_ent["eff_tos"])}</b></span>')
                elif tos_pct > 0:
                    sub_parts.append(f'<span>顶展折合 <b class="mono">${new_num * (1 + tos_pct / 100.0):.2f}</b></span>')
                if timing_chip:
                    sub_parts.append(timing_chip)
            else:
                sub_parts.append("BUDGET 单杠杆")
            sub_html = f'<div class="change-sub">{"".join(sub_parts)}</div>' if sub_parts else ""
            return (
                f'<div class="change-box {box_cls}">'
                f'<div class="change-main">{old_html}<span class="val-new {val_cls}">${new_num:,.2f}</span>{pct_html}</div>'
                f'{sub_html}</div>'
            )

    # 6. Schedule (Dayparting) clean diff box
    if at in SCHEDULE_ACTION_TYPES:
        box_cls = "chg-up" if "Boost" in at else ("chg-down" if "Throttle" in at else "chg-harvest")
        val_cls = "is-up" if "Boost" in at else ("is-down" if "Throttle" in at else "is-harvest")
        m_tpl_s = re.search(r"已绑模板[：:]\s*(.+)$", cur)
        tpl_sub = (
            f'<div class="change-sub">⏱ 按实盘核对模板：<b title="{esc(m_tpl_s.group(1).strip())}">'
            f'{esc(_shorten_chip_text(m_tpl_s.group(1).strip(), 26))}</b></div>'
            if m_tpl_s
            else ""
        )
        return (
            f'<div class="change-box {box_cls}">'
            f'<div class="change-main"><span class="val-old">分时基准 100%</span><span class="val-arrow">→</span>'
            f'<span class="val-new {val_cls}">{esc(rec)}</span></div>{tpl_sub}</div>'
        )

    # 7. Placement / Strategy / Generic
    box_cls = "chg-up" if "Boost" in at else "chg-down"
    val_cls = "is-up" if "Boost" in at else "is-down"
    old_short = cur if len(cur) <= 28 else cur[:28] + "…"
    path_html = ""
    if act.get("planned_path") and act["planned_path"] not in ("--", ""):
        path_html = f'<div class="change-sub">多期路径：<b class="mono">{esc(act["planned_path"])}</b></div>'
    return (
        f'<div class="change-box {box_cls}">'
        f'<div class="change-main"><span class="val-old">{esc(old_short)}</span><span class="val-arrow">→</span>'
        f'<span class="val-new {val_cls}">{esc(rec)}</span></div>{path_html}</div>'
    )


def render_action_row(act: Dict[str, Any], camp: Optional[Dict[str, Any]], target_acos: float) -> str:
    act_label, act_pill = ACTION_LABELS.get(act["action_type"], (act["action_type"], "pill-slate"))
    prio = act["priority"]
    cid = camp["id"] if camp else ""
    aid = act["action_id"]

    badge_row2 = []
    if act["exc_code"]:
        badge_row2.append(f'<span class="badge pill-amber">{esc(act["exc_code"])}</span>')
    if act["inherit_days"] > 0:
        icls = "pill-red" if act["inherit_days"] >= 7 else "pill-amber"
        badge_row2.append(f'<span class="badge {icls}">继承·{act["inherit_days"]}天</span>')
    raw_rsn_chk = act.get("reason") or ""
    if re.search(r"[\[【]间接出单陷阱|HIGH_INDIRECT_DOMINATED", raw_rsn_chk):
        badge_row2.append('<span class="badge pill-red">间接出单陷阱</span>')
    if re.search(r"[\[【]预算容量校验|HARVEST_CAPACITY_CAP", raw_rsn_chk):
        badge_row2.append('<span class="badge pill-blue">预算容量校验</span>')
    row2_html = f'<div class="prio-row">{"".join(badge_row2)}</div>' if badge_row2 else ""

    ent_text = act["target_entity"]
    ent_disp = "活动日预算 (DailyBudget)" if ent_text == "DailyBudget" else ent_text
    copy_btn = ""
    if act["match_type"] not in ("budget", "placement", "strategy", "schedule"):
        copy_btn = (
            f'<button type="button" class="btn-copy-mini" data-copy="{esc(ent_text)}" '
            f'data-copy-label="操作对象" onclick="copyFromBtn(this)">📋</button>'
        )

    change_html = render_change_cell(act, camp)
    metrics_html = extract_action_metrics(act, target_acos)
    reason_clean = clean_display_reason(act["reason"])
    reason_html = enhance_inline_html(esc(reason_clean))

    # Expandable expected / verify / rollback details
    md_ent = act.get("md_entity") or {}
    exp = act.get("expected_effect") or md_ent.get("expected") or ""
    ver = act.get("verify_date") or md_ent.get("verify") or ""
    rb = act.get("rollback_rule") or md_ent.get("rollback") or ""
    pp = act.get("planned_path") if act.get("planned_path") not in ("", "--") else ""
    details_html = ""
    if exp or ver or rb or pp:
        d_lines = []
        if exp:
            d_lines.append(f"<div><b>预期：</b>{esc(exp)}</div>")
        if ver:
            d_lines.append(f'<div><b>验证日：</b><span class="mono">{esc(ver)}</span></div>')
        if rb:
            d_lines.append(f"<div><b>回滚：</b>{esc(rb)}</div>")
        if pp:
            d_lines.append(f'<div><b>多期路径：</b><span class="mono">{esc(pp)}</span></div>')
        details_html = (
            f'<details class="meta-details"><summary>📋 预期 / 验证日 / 回滚条件</summary>'
            f'<div class="meta-details-body">{"".join(d_lines)}</div></details>'
        )

    search_attr = esc(f"{ent_text} {act['action_type']} {act['match_type']} {reason_clean}".lower())
    tags_attr = esc(" ".join(sorted(act["tags"])))
    camp_attr = f' data-camp="{esc(cid)}"' if cid else ""

    return (
        f'<tr class="act-row" data-tags="{tags_attr}" data-search="{search_attr}"{camp_attr}>'
        f'<td class="chk-cell"><input type="checkbox" class="act-chk" data-action-id="{esc(aid)}"{camp_attr}></td>'
        f'<td class="type-cell"><div class="type-stack">'
        f'<div class="prio-row"><span class="prio-tag prio-{prio}">{prio}</span>'
        f'<span class="badge {act_pill}">{esc(act_label)}</span></div>{row2_html}</div></td>'
        f'<td class="entity-cell"><div class="entity-head">'
        f'<span class="entity-text">{esc(ent_disp)}</span>{copy_btn}</div>'
        f'<span class="match-tag">{esc(act["match_type"] or "entity")}</span></td>'
        f'<td class="change-cell">{change_html}</td>'
        f'<td class="metrics-cell">{metrics_html}</td>'
        f'<td class="reason-cell"><div class="reason-text">{reason_html}</div>{details_html}</td>'
        f"</tr>"
    )


# =============================================================================
# 7. Campaign Card & Section 5 HTML Builders
# =============================================================================

def _parse_watch_acos(val: Any) -> Optional[float]:
    s = "" if val is None else str(val).strip()
    if not s or "--" in s or "0单" in s or "0订单" in s:
        return None
    fv = parse_float(s)
    return fv if (fv is not None and 0.0 <= fv < 900.0) else None


def render_conflict_watch_drawer(watch_rows: List[Dict[str, str]], target_acos: float) -> str:
    """v2.3.1: Render a read-only collapsible watch drawer for converting mismatch search terms.
    Intentionally contains ZERO actionable checkboxes so mutation tracking stays 100% pure."""
    if not watch_rows:
        return ""
    tr_htmls: List[str] = []
    cnt_indirect = 0
    cnt_direct = 0
    for wr in watch_rows:
        q = (wr.get("query") or "").strip()
        bucket = (wr.get("bucket") or "").strip()
        comp_lvl = (wr.get("compliance_level") or "").strip()
        clk_v = parse_float(wr.get("clicks"))
        ord_v = parse_float(wr.get("orders"))
        sp_v = parse_float(wr.get("spend"))
        dir_o = parse_float(wr.get("direct_orders"))
        ind_o = parse_float(wr.get("indirect_orders"))
        tot_acos_v = _parse_watch_acos(wr.get("total_acos"))
        dir_acos_v = _parse_watch_acos(wr.get("direct_acos"))
        cvr_v = parse_float(wr.get("cvr"))
        attr_raw = (wr.get("attribution_status") or "").strip().upper()
        disp_raw = (wr.get("watch_disposition") or "").strip().upper()
        tgt_exact = (wr.get("target_exact_campaign") or "").strip()
        reason_w = (wr.get("reason") or "").strip()

        if disp_raw == "WATCH_INDIRECT_VARIANT_HALO" or attr_raw in ("PURE_INDIRECT_SP_HALO", "SB_CROSS_SKU_HALO_SUSPECT"):
            cnt_indirect += 1
        else:
            cnt_direct += 1

        clk_s = f"{int(clk_v)}点" if clk_v is not None else "--"
        ord_s = f"{int(ord_v)}单" if ord_v is not None else "--"
        sp_s = fmt_usd(sp_v)
        metrics_parts = [f'<span class="m-chip">{clk_s} · {ord_s} · {sp_s}</span>']
        if tot_acos_v is not None:
            acls = acos_class(tot_acos_v, target_acos, False)
            metrics_parts.append(f'<span class="m-chip {acls}">总ACOS {tot_acos_v:.1f}%</span>')
        if dir_acos_v is not None and (dir_o is None or dir_o > 0) and (tot_acos_v is None or abs(dir_acos_v - tot_acos_v) >= 0.2):
            dcls = acos_class(dir_acos_v, target_acos, False)
            metrics_parts.append(f'<span class="m-chip {dcls}">直ACOS {dir_acos_v:.1f}%</span>')
        if cvr_v is not None and cvr_v > 0:
            metrics_parts.append(f'<span class="m-chip">CVR {cvr_v:.1f}%</span>')

        d_cnt = int(dir_o) if dir_o is not None else 0
        i_cnt = int(ind_o) if ind_o is not None else 0
        attr_lbl, attr_cls = WATCH_ATTRIBUTION_META.get(
            attr_raw,
            ("纯间接光环", "pill-amber") if (d_cnt == 0 and i_cnt > 0) else (
                ("直接转化", "pill-green") if d_cnt > 0 else (attr_raw or "待核验", "pill-slate")
            ),
        )
        attr_html = (
            f'<div class="metric-row"><span class="badge {attr_cls}">{esc(attr_lbl)}</span></div>'
            f'<div class="mono" style="font-size:11px;color:var(--text-muted,#64748B);">直 {d_cnt}单 / 间 {i_cnt}单</div>'
        )

        disp_lbl, disp_cls = WATCH_DISPOSITION_META.get(disp_raw, (disp_raw or "保留观察", "pill-amber"))
        tgt_sub = (
            f'<div style="font-size:11px;color:var(--text-muted,#64748B);margin-top:3px;">→ <span class="mono">{esc(tgt_exact)}</span></div>'
            if tgt_exact and tgt_exact not in ("--", "NONE", "N/A")
            else ""
        )
        disp_html = f'<span class="badge {disp_cls}">{esc(disp_lbl)}</span>{tgt_sub}'

        meta_tags = [x for x in (comp_lvl, bucket) if x and x != "--"]
        meta_sub = (
            f'<div style="font-size:10.5px;color:var(--text-muted,#64748B);margin-top:3px;" class="mono">{esc(" · ".join(meta_tags))}</div>'
            if meta_tags
            else ""
        )
        copy_q_btn = (
            f'<button type="button" class="btn-copy-mini" data-copy="{esc(q)}" '
            f'data-copy-label="观察词" onclick="copyFromBtn(this)">📋</button>'
            if q
            else ""
        )

        tr_htmls.append(
            f'<tr class="watch-row">'
            f'<td><div class="entity-head"><span class="mono"><b>{esc(q)}</b></span>{copy_q_btn}</div>{meta_sub}</td>'
            f'<td><div class="metric-row">{"".join(metrics_parts)}</div></td>'
            f'<td>{attr_html}</td>'
            f'<td>{disp_html}</td>'
            f'<td>{enhance_inline_html(esc(reason_w or "--"))}</td>'
            f'</tr>'
        )

    sub_pills: List[str] = []
    if cnt_direct:
        sub_pills.append(f'<span class="badge pill-amber">直接带单观察 ×{cnt_direct}</span>')
    if cnt_indirect:
        sub_pills.append(f'<span class="badge pill-teal">间接变体观察 ×{cnt_indirect}</span>')
    pills_html = f'<span style="display:inline-flex;gap:5px;flex-wrap:wrap;">{"".join(sub_pills)}</span>' if sub_pills else ""

    return (
        f'<details class="watch-box">'
        f'<summary>'
        f'<span>👁 冲突带单观察池 ({len(watch_rows)}) — 只读观察，不触发批量修改（点击展开明细）</span>'
        f'{pills_html}'
        f'</summary>'
        f'<div class="watch-table-wrap"><table class="watch-table">'
        f'<thead><tr><th>搜索词 (Query)</th><th>30d 实绩 (点击 / 单量 / 花费 / ACOS)</th>'
        f'<th>直 / 间接归因</th><th>观察处置</th><th>观察理由</th></tr></thead>'
        f'<tbody>{"".join(tr_htmls)}</tbody></table></div></details>'
    )


def render_campaign_card(camp: Dict[str, Any], target_acos: float) -> str:
    p = camp["params"]
    cid = camp["id"]
    cname = camp["name"]
    status = camp["status"]
    watch_rows = camp.get("watch_rows") or []
    collapsed_cls = " is-collapsed" if status == "hold" else ""

    # Header action summary badges
    badges: List[str] = []
    if p["has_timing"] and camp["has_change"]:
        badges.append('<span class="badge pill-amber">⏱ 分时运行中</span>')
    if p["has_oob"]:
        badges.append(f'<span class="badge pill-orange">⚠️ {esc(p["oob_label"] or "OOB")}</span>')

    if not camp["has_change"]:
        badges.append('<span class="badge pill-slate">🔒 今日保持不动</span>')
        if watch_rows:
            badges.append(f'<span class="badge pill-teal" title="数据优先保护：带单冲突词仅观察不执行批量否定">👁 冲突观察 ×{len(watch_rows)}</span>')
        # Add concise 30d/7d snippet in hold bar
        if p["windows"]:
            w0 = p["windows"][0]
            badges.append(f'<span class="m-chip">{w0["label"]} {esc(w0["spend"])} · {esc(w0["acos_str"])}</span>')
    else:
        cnt_p0_rem = sum(1 for a in camp["actions"] if a["action_type"] == "Remove_Negative")
        cnt_p0_pause = sum(1 for a in camp["actions"] if a["action_type"] in ("Pause_Keyword", "Pause_Target"))
        cnt_p0_probe = sum(1 for a in camp["actions"] if a["action_type"] == "Probe_Bid_Recovery")
        cnt_bid = sum(1 for a in camp["actions"] if a["action_type"] in BID_ACTION_TYPES and a["action_type"] != "Probe_Bid_Recovery")
        cnt_bud_up = sum(1 for a in camp["actions"] if a["action_type"] == "Increase_Budget")
        cnt_bud_dn = sum(1 for a in camp["actions"] if a["action_type"] in ("Lower_Budget", "High_Refund_Throttle_Budget"))
        cnt_pl = sum(1 for a in camp["actions"] if a["action_type"] in ("Placement_TOS_PP_ROS", "Placement_TOS", "Placement_PP", "Placement_ROS", "Emergency_Placement_Throttle"))
        cnt_str = sum(1 for a in camp["actions"] if a["action_type"] == "Update_Bidding_Strategy")
        cnt_neg = sum(1 for a in camp["actions"] if a["action_type"] in ("Negative_Exact", "Negative_Target", "Negative_Phrase"))
        cnt_probe_conflict = sum(1 for a in camp["actions"] if a["action_type"] == "Probe_Conflict_To_Exact")
        cnt_harv = sum(1 for a in camp["actions"] if a["action_type"] in HARVEST_ACTION_TYPES and a["action_type"] != "Probe_Conflict_To_Exact")

        if cnt_p0_rem:
            badges.append(f'<span class="badge pill-red">🔴 P0解自锁 ×{cnt_p0_rem}</span>')
        if cnt_p0_pause:
            badges.append(f'<span class="badge pill-red">🚫 P0暂停 ×{cnt_p0_pause}</span>')
        if cnt_p0_probe:
            badges.append(f'<span class="badge pill-red">🚨 休克回踩 ×{cnt_p0_probe}</span>')
        if cnt_bud_up:
            badges.append(f'<span class="badge pill-green">📈 扩预算</span>')
        if cnt_bud_dn:
            badges.append(f'<span class="badge pill-orange">📉 控预算</span>')
        if cnt_pl:
            badges.append(f'<span class="badge pill-orange">📊 调溢价</span>')
        if cnt_str:
            badges.append(f'<span class="badge pill-orange">⚙️ 改策略</span>')
        if cnt_bid:
            badges.append(f'<span class="badge pill-green">💰 调竞价 ×{cnt_bid}</span>')
        if cnt_neg:
            badges.append(f'<span class="badge pill-orange">🚫 否定 ×{cnt_neg}</span>')
        if cnt_harv:
            badges.append(f'<span class="badge pill-blue">🌱 收割 ×{cnt_harv}</span>')
        if cnt_probe_conflict:
            badges.append(f'<span class="badge pill-amber">🧪 冲突观察 ×{cnt_probe_conflict}</span>')
        if watch_rows:
            badges.append(f'<span class="badge pill-teal" title="数据优先保护：带单冲突词仅观察不执行批量否定">👁 冲突观察 ×{len(watch_rows)}</span>')
        badges.append(f'<span class="camp-prog-badge" data-camp-prog="{cid}">0/{len(camp["actions"])}</span>')

    # --- 4-Cell Parameter Dashboard ---
    # Box 1: Budget & OOB
    b_box_cls = " is-changed" if p["budget_changed"] else ""
    if p["budget_changed"] and p["budget_old"] and p["budget_new"]:
        o_v, n_v = parse_float(p["budget_old"]), parse_float(p["budget_new"])
        is_up = (o_v is not None and n_v is not None and n_v > o_v)
        v_cls = "is-up" if is_up else "is-down"
        pct_s = f'<span class="val-pct {v_cls}">{(n_v - o_v) / o_v * 100:+.0f}%</span>' if (o_v and n_v) else ""
        b_main = f'<div class="param-big-diff"><span class="val-old">{esc(p["budget_old"])}</span><span class="val-arrow">→</span><span class="val-new {v_cls}">{esc(p["budget_new"])}</span>{pct_s}</div>'
    else:
        b_disp = p["budget_old"] or p["budget_new"] or "--"
        b_main = f'<div class="param-big-diff"><span class="mono">{esc(b_disp)}</span><span class="badge pill-slate">保持不变</span></div>'
    oob_badge = (
        f'<span class="badge pill-red">⚠️ {esc(p["oob_label"] or "OOB")}</span>'
        if p["has_oob"]
        else f'<span class="badge pill-green">✓ {esc(p["oob_label"] or "预算充沛")}</span>'
    )
    box1 = (
        f'<div class="param-box{b_box_cls}">'
        f'<div class="param-box-title"><span>日预算 &amp; OOB</span>{oob_badge}</div>'
        f'{b_main}'
        f'<div class="param-line"><span>默认基础竞价：</span><b class="mono">{esc(p["def_bid_text"] or "--")}</b></div>'
        f'</div>'
    )

    # Box 2: Strategy & Placements
    s_box_cls = " is-changed" if (p["strat_changed"] or p["pl_changed"]) else ""
    pl_lock_tag = '<span class="badge pill-orange">待校准</span>' if (p["strat_changed"] or p["pl_changed"]) else '<span class="badge pill-slate">🔒 保持锁定</span>'
    strat_disp = (
        f'<span class="diff-pill">{esc(p["strat_old"])} → {esc(p["strat_new"])}</span>'
        if p["strat_changed"]
        else f'<b>{esc(p["strat_old"] or "--")}</b>'
    )
    pl_disp = (
        f'<span class="diff-pill">{esc(p["pl_old"])} → {esc(p["pl_new"])}</span>'
        if p["pl_changed"]
        else f'<b class="mono">{esc(p["pl_old"] or "--")}</b>'
    )
    box2 = (
        f'<div class="param-box{s_box_cls}">'
        f'<div class="param-box-title"><span>策略 · 位置溢价</span>{pl_lock_tag}</div>'
        f'<div class="param-line"><span>竞价策略：</span><span>{strat_disp}</span></div>'
        f'<div class="param-line"><span>TOS / PP / ROS：</span><span>{pl_disp}</span></div>'
        f'<div class="param-line"><span>人群溢价 Cohort：</span><b class="mono">{esc(p["cohort"])}</b></div>'
        f'</div>'
    )

    # Box 3: Multi-Window Performance
    win_rows = []
    for w in p["windows"]:
        acls = acos_class(w["acos_val"], target_acos, w["zero_ord"])
        ord_s = f'{w["orders"]}单' if w["orders"] is not None else "--"
        right_chip = f'<span class="m-chip {acls}">{esc(w["acos_str"])}</span>'
        if w["label"] == "3d" and (w["delta_cpc"] or w["delta_imp"]):
            extra = " ".join(x for x in [f"ΔCPC {w['delta_cpc']}" if w["delta_cpc"] else "", f"ΔImp {w['delta_imp']}" if w["delta_imp"] else ""] if x)
            right_chip += f' <span class="m-chip">{esc(extra)}</span>'
        win_rows.append(f'<tr><td class="w-lbl">{w["label"]}</td><td class="w-num">{esc(w["spend"])} · {ord_s}</td><td class="w-num">{right_chip}</td></tr>')
    box3 = (
        f'<div class="param-box">'
        f'<div class="param-box-title"><span>多窗口战绩</span><span class="mono">目标 ≤{target_acos:.1f}%</span></div>'
        f'<table class="win-table">{"".join(win_rows) if win_rows else "<tr><td class=w-lbl>--</td><td>暂无多窗口数据</td></tr>"}</table>'
        f'</div>'
    )

    # Box 4: Real Placements Compact Bar
    seg_cls = {"TOS": "pl-seg-tos", "PP": "pl-seg-pp", "ROS": "pl-seg-ros", "OFF": "pl-seg-off"}
    bar_segs = []
    pl_rows_html = []
    for pl in p["placements"]:
        sc = seg_cls.get(pl["key"], "pl-seg-tos")
        if pl["share"] > 0:
            bar_segs.append(f'<div class="{sc}" style="width:{min(100.0, pl["share"]):.1f}%" title="{pl["key"]} {pl["share"]:.1f}%"></div>')
        ac_c = "var(--red)" if (pl["zero_ord"] or (pl["acos_val"] is not None and pl["acos_val"] > target_acos * 1.3)) else (
            "var(--green)" if (pl["acos_val"] is not None and pl["acos_val"] <= target_acos * 1.05) else "var(--amber)"
        )
        leak_b = ' <span class="badge pill-red" style="padding:0 5px;font-size:10px;">🚨漏水</span>' if pl["is_leak"] else ""
        pl_rows_html.append(
            f'<div class="pl-row"><span class="pl-tag"><span class="pl-swatch {sc}"></span>{pl["key"]}{leak_b}</span>'
            f'<span class="mono">{pl["share"]:.0f}% · {pl["orders"]}单 · <b style="color:{ac_c}">{esc(pl["acos_str"])}</b></span></div>'
        )
    box4 = (
        f'<div class="param-box">'
        f'<div class="param-box-title"><span>真实全广告位</span><span class="mono">100%归一化</span></div>'
        f'<div class="pl-stack">{"".join(bar_segs)}</div>'
        f'<div class="pl-rows">{"".join(pl_rows_html) if pl_rows_html else "<div class=pl-row><span>暂无展位拆分</span></div>"}</div>'
        f'</div>'
    )

    # Amber Timing Banner
    timing_banner = ""
    if p["has_timing"]:
        t_desc = f"（{esc(p['timing_text'])}）" if p["timing_text"] else ""
        timing_banner = (
            f'<div class="timing-banner"><span>⏱</span>'
            f'<span>领星分时运行中{t_desc} · 调价务必在领星后台同步修改分时基准值 (<code>timing_base_value</code>)，防止整点被旧基准覆盖回弹！</span></div>'
        )

    # Action Table
    action_table_html = ""
    if camp["actions"]:
        rows_html = "".join(render_action_row(a, camp, target_acos) for a in camp["actions"])
        action_table_html = (
            f'<div class="act-table-wrap"><table class="act-table">'
            f'<thead><tr><th class="chk-cell">✓</th><th>优先级 / 动作类型</th><th>操作对象（关键词 / ASIN）</th>'
            f'<th>调整动作（改前 → 改后）</th><th>核心数据微标</th><th>精炼因果理由 &amp; 验证回滚</th></tr></thead>'
            f'<tbody>{rows_html}</tbody></table></div>'
        )

    # Hold Entities Collapsible Footer
    hold_html = ""
    if camp["hold_entities"]:
        h_rows = []
        for he in camp["hold_entities"]:
            bid_s = he["old_bid"] or he["new_bid"] or "--"
            mt_s = f' [{esc(he["match_type"])}]' if he["match_type"] else ""
            h_rows.append(
                f'<tr><td class="mono"><b>{esc(he["entity"])}</b>{mt_s}</td>'
                f'<td>{enhance_inline_html(esc(he["rank_raw"] or "--"))}</td>'
                f'<td>{enhance_inline_html(esc(he["perf_raw"] or "--"))}</td>'
                f'<td class="mono">{esc(bid_s)}</td>'
                f'<td>{enhance_inline_html(esc(he["strategy_raw"] or "保持不动"))}</td></tr>'
            )
        hold_html = (
            f'<details class="hold-box">'
            f'<summary>🔒 本活动今日保持不动词 ({len(camp["hold_entities"])}) — 点击展开查看观察期/锁定词</summary>'
            f'<div class="hold-table-wrap"><table class="hold-table">'
            f'<thead><tr><th>投放实体</th><th>排名</th><th>历史表现</th><th>当前竞价</th><th>锁定 / 保持理由</th></tr></thead>'
            f'<tbody>{"".join(h_rows)}</tbody></table></div></details>'
        )

    # Read-Only Conflict Converting Watch Drawer (v2.3.1, zero checkboxes)
    watch_html = render_conflict_watch_drawer(watch_rows, target_acos)

    # Extra Notes Footer
    notes_html = ""
    if camp["notes_md"]:
        notes_html = f'<div class="camp-notes">{render_markdown_blocks(camp["notes_md"])}</div>'

    # Search corpus for card
    ent_words = " ".join(
        [a["target_entity"] for a in camp["actions"]]
        + [h["entity"] for h in camp["hold_entities"]]
        + [(wr.get("query") or "") for wr in watch_rows]
    )
    search_attr = esc(f"{cname} {camp['conclusion']} {ent_words}".lower())
    tags_attr = esc(" ".join(camp["filter_tags"]))

    return (
        f'<article class="camp-card status-{status}{collapsed_cls}" id="{cid}" '
        f'data-has-change="{"1" if camp["has_change"] else "0"}" data-tags="{tags_attr}" data-search="{search_attr}">'
        f'<div class="camp-head" onclick="toggleCampCard(\'{cid}\')">'
        f'<div class="camp-head-left">'
        f'<span class="camp-idx">#{camp["index"]}</span>'
        f'<span class="camp-name">{esc(cname)}</span>'
        f'<button type="button" class="btn-copy-mini" data-copy="{esc(cname)}" data-copy-label="活动名" onclick="event.stopPropagation();copyFromBtn(this)">📋 复制</button>'
        f'<span class="camp-conclusion">{esc(camp["conclusion"])}</span>'
        f'</div>'
        f'<div class="camp-head-right">{"".join(badges)}<span class="camp-chevron">▾</span></div>'
        f'</div>'
        f'<div class="camp-body">'
        f'<div class="param-grid">{box1}{box2}{box3}{box4}</div>'
        f'{timing_banner}{action_table_html}{watch_html}{hold_html}{notes_html}'
        f'</div></article>'
    )


def render_global_actions_panel(sec5: Dict[str, Any], target_acos: float) -> str:
    ngrams = sec5["global_ngrams"]
    other = sec5["global_other"]
    p0_camps = [c for c in sec5["all_camps"] if any(a["is_p0"] for a in c["actions"])]

    if not ngrams and not other and not p0_camps:
        return ""

    head_badges = []
    if ngrams:
        head_badges.append(f'<span class="badge pill-red">全仓词根否定 ×{len(ngrams)}</span>')
    if other:
        head_badges.append(f'<span class="badge pill-blue">全仓/其他策略 ×{len(other)}</span>')
    if p0_camps:
        p0_tot = sum(sum(1 for a in c["actions"] if a["is_p0"]) for c in p0_camps)
        head_badges.append(f'<span class="badge pill-red">活动级 P0 ×{p0_tot}</span>')

    # Part C: Cross-campaign P0 Quick-Jump Strip
    p0_strip = ""
    if p0_camps:
        chips = []
        for c in p0_camps:
            p0_c = sum(1 for a in c["actions"] if a["is_p0"])
            short_n = c["name"].split("-")[-1] if "-" in c["name"] else c["name"]
            if len(short_n) < 5 and len(c["name"]) > 12:
                short_n = "-".join(c["name"].split("-")[-2:])
            chips.append(
                f'<a class="p0-jump-chip" href="#{c["id"]}" onclick="jumpToCamp(\'{c["id"]}\');return false;">'
                f'#{c["index"]} {esc(short_n)} (P0×{p0_c})</a>'
            )
        p0_strip = f'<div class="p0-jump-strip"><span><b>🔴 活动级 P0 优先处理直达：</b></span>{"".join(chips)}</div>'

    # Part A: ALL_NON_EXACT Negative Phrase Batch
    ngram_html = ""
    if ngrams:
        p0_ngs = [g for g in ngrams if g["is_p0"]]
        r_ngs = [g for g in ngrams if not g["is_p0"]]
        all_terms = "\n".join(g["target_entity"] for g in ngrams)
        p0_terms = "\n".join(g["target_entity"] for g in p0_ngs)
        p0_copy_btn = ""
        if p0_ngs and r_ngs:
            p0_copy_btn = (
                f'<button type="button" class="btn-tool" id="btnCopyP0Ngrams" '
                f'data-copy-terms="{esc(p0_terms)}">📋 仅复制 P0 词根 ({len(p0_ngs)})</button>'
            )

        items_html = []
        for g in ngrams:
            cur = g["current_value"]
            m_sp = re.search(r"\$([\d,]+\.\d+|\d+)", cur)
            m_cl = re.search(r"(\d+)\s*点击", cur)
            m_od = re.search(r"(\d+)\s*(?:订单|单)", cur)
            meta_parts = []
            if m_sp:
                meta_parts.append(f"${m_sp.group(1)}")
            if m_cl:
                meta_parts.append(f"{m_cl.group(1)}点")
            if m_od:
                meta_parts.append(f"{m_od.group(1)}单")
            meta_s = " · ".join(meta_parts) or "词根否定"
            inh_b = f'<span class="badge pill-amber" style="padding:0 4px;font-size:10px;">续{g["inherit_days"]}d</span>' if g["inherit_days"] else ""
            prio = g["priority"]
            items_html.append(
                f'<label class="ngram-item" data-search="{esc((g["target_entity"] + " " + cur).lower())}">'
                f'<input type="checkbox" class="act-chk" data-action-id="{esc(g["action_id"])}">'
                f'<span class="prio-tag prio-{prio}">{prio}</span>'
                f'<span class="ngram-term">{esc(g["target_entity"])}</span>{inh_b}'
                f'<span class="ngram-meta mono">{esc(meta_s)}</span></label>'
            )

        open_attr = " open" if len(ngrams) <= 12 else ""
        ngram_html = (
            f'<details class="ngram-details" id="ngramDetails"{open_attr}>'
            f'<summary class="ngram-summary">'
            f'<div><b>🚫 全仓非精准活动词根词组否定（ALL_NON_EXACT · 共 {len(ngrams)} 个词根）</b>'
            f'<span class="badge pill-red" style="margin-left:6px;">P0 ×{len(p0_ngs)}</span>'
            f'<span class="badge pill-orange" style="margin-left:4px;">常规 ×{len(r_ngs)}</span>'
            f'<span style="color:var(--text-muted);font-size:11.5px;margin-left:8px;">点击展开/收起明细</span></div>'
            f'<div class="ngram-actions-bar" onclick="event.stopPropagation()">'
            f'<button type="button" class="btn-copy-primary" id="btnCopyAllNgrams" data-copy-terms="{esc(all_terms)}">📋 一键复制全部待否词根 ({len(ngrams)})</button>'
            f'{p0_copy_btn}'
            f'<button type="button" class="btn-tool" id="btnCheckAllNgrams">☑ 批量勾选本组</button>'
            f'</div></summary>'
            f'<div class="ngram-grid">{"".join(items_html)}</div></details>'
        )

    # Part B: Portfolio-Wide / Other Unmatched Actions
    other_html = ""
    if other:
        rows = "".join(render_action_row(a, None, target_acos) for a in other)
        other_html = (
            f'<div class="act-table-wrap"><table class="act-table">'
            f'<thead><tr><th class="chk-cell">✓</th><th>优先级 / 动作类型</th><th>作用对象 / 时段</th>'
            f'<th>调整动作（改前 → 改后）</th><th>当前状态</th><th>理由 &amp; 验证回滚</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div>'
        )

    return (
        f'<div class="global-panel" id="globalActionsPanel">'
        f'<div class="global-panel-head"><div class="global-panel-title">'
        f'<span>🌐 全局 / 全仓动作速览</span>{"".join(head_badges)}</div></div>'
        f'{p0_strip}{ngram_html}{other_html}</div>'
    )


def render_section_5_html(sec5: Dict[str, Any], total_actions: int, target_acos: float) -> str:
    camps = sec5["all_camps"]
    cnt_changed = sum(1 for c in camps if c["has_change"])
    cnt_all = len(camps)
    cnt_p0 = sum(1 for c in camps if "p0" in c["filter_tags"])
    cnt_bid = sum(1 for c in camps if "bid" in c["filter_tags"])
    cnt_param = sum(1 for c in camps if "camp_param" in c["filter_tags"])
    cnt_neg = sum(1 for c in camps if "neg" in c["filter_tags"])
    cnt_harv = sum(1 for c in camps if "harvest" in c["filter_tags"])

    global_panel = render_global_actions_panel(sec5, target_acos)

    wh_blocks = []
    for grp in sec5["wh_groups"]:
        g_changed = sum(1 for c in grp["campaigns"] if c["has_change"])
        g_total = len(grp["campaigns"])
        intro_h = f'<div class="camp-notes" style="margin-bottom:10px;">{render_markdown_blocks(grp["intro"])}</div>' if grp["intro"] else ""
        cards_h = "".join(render_campaign_card(c, target_acos) for c in grp["campaigns"])
        wh_blocks.append(
            f'<div class="wh-group">'
            f'<div class="wh-header"><h3 class="wh-title">{esc(strip_md_ticks(grp["title"]))}</h3>'
            f'<span class="wh-meta">{g_changed} 有改 / {g_total} 总活动</span></div>'
            f'{intro_h}{cards_h}</div>'
        )

    trailing_html = ""
    for sub in sec5["trailing_subs"]:
        trailing_html += (
            f'<div class="md-section" style="margin-top:16px;">'
            f'<div class="md-body"><h3>{render_inline_md(sub["title"])}</h3>'
            f'{render_markdown_blocks(sub["body"])}</div></div>'
        )

    intro_sec5 = f'<div class="camp-notes" style="margin-bottom:12px;">{render_markdown_blocks(sec5["intro_md"])}</div>' if sec5["intro_md"] else ""

    return f"""
    <section id="sec-5" class="sec5-shell">
      <div class="sec5-toolbar">
        <div class="sec5-top-row">
          <h2 class="sec5-title"><span class="sec5-star">★</span>5. 活动级操作详情（实时调价实操面板）</h2>
          <div class="progress-box">
            <span class="progress-label">✅ 已完成 <span id="progDone" class="mono">0</span> / <span id="progTotal" class="mono">{total_actions}</span> 项 (<span id="progPct" class="mono">0%</span>)</span>
            <div class="progress-track"><div class="progress-fill" id="progFill"></div></div>
            <button type="button" class="btn-link-subtle" id="btnOnlyUndone">仅看未完成</button>
            <button type="button" class="btn-link-subtle" id="btnResetDone">重置勾选</button>
          </div>
        </div>
        <div class="filter-row" id="filterBar">
          <button type="button" class="filter-pill active" data-filter="changed">🔥 只看今日有改动的活动 <span class="fp-cnt">{cnt_changed}</span></button>
          <button type="button" class="filter-pill" data-filter="all">📋 全部活动 <span class="fp-cnt">{cnt_all}</span></button>
          <button type="button" class="filter-pill" data-filter="p0">🔴 含 P0/解自锁 <span class="fp-cnt">{cnt_p0}</span></button>
          <button type="button" class="filter-pill" data-filter="bid">💰 调竞价/分时基准 <span class="fp-cnt">{cnt_bid}</span></button>
          <button type="button" class="filter-pill" data-filter="camp_param">📊 调预算/溢价/策略 <span class="fp-cnt">{cnt_param}</span></button>
          <button type="button" class="filter-pill" data-filter="neg">🚫 否定/暂停 <span class="fp-cnt">{cnt_neg}</span></button>
          <button type="button" class="filter-pill" data-filter="harvest">🌱 收割扩词 <span class="fp-cnt">{cnt_harv}</span></button>
        </div>
        <div class="search-row">
          <div class="search-wrap" id="searchWrap">
            <input type="text" class="search-input" id="sec5Search" placeholder="🔍 按活动名、关键词、ASIN 或理由秒搜...">
            <button type="button" class="search-clear" id="btnSearchClear" title="清空搜索">×</button>
          </div>
          <div class="ctrl-btns">
            <button type="button" class="btn-tool" id="btnExpandAll">📂 展开全部活动</button>
            <button type="button" class="btn-tool" id="btnCollapseHold">📁 折叠“保持不动”活动</button>
          </div>
        </div>
      </div>
      {intro_sec5}
      {global_panel}
      {"".join(wh_blocks)}
      <div class="empty-filter" id="emptyFilterState">当前筛选或搜索条件下没有匹配的活动，点击「📋 全部活动」或清空搜索框查看全部。</div>
      {trailing_html}
    </section>
    """


# =============================================================================
# 8. Pure-Stdlib Markdown + Semantic Highlighting + Offline Mermaid Renderer
# =============================================================================

_TAG_SPLIT_RE = re.compile(r"(<[^>]+>)")

def enhance_inline_html(html_str: str) -> str:
    """Apply semantic number/status pill highlighting ONLY outside HTML tags."""
    parts = _TAG_SPLIT_RE.split(html_str)
    out: List[str] = []
    for i, chunk in enumerate(parts):
        if i % 2 == 1 or not chunk:
            out.append(chunk)
            continue
        # Highlight $A -> $B or X% -> Y%
        chunk = re.sub(
            r"([+-]?\$[\d,]+(?:\.\d+)?\s*→\s*[+-]?\$[\d,]+(?:\.\d+)?)",
            r'<span class="diff-pill">\1</span>',
            chunk,
        )
        chunk = re.sub(
            r"(\d+(?:\.\d+)?%\s*→\s*\d+(?:\.\d+)?%)",
            r'<span class="diff-pill">\1</span>',
            chunk,
        )
        # Rank arrows
        chunk = re.sub(r"(↑\s*\d+)", r'<span class="rk-up">\1</span>', chunk)
        chunk = re.sub(r"(↓\s*\d+)", r'<span class="rk-down">\1</span>', chunk)
        # Inherited pending badge & operational highlight tags
        chunk = re.sub(
            r"(\[待执行继承(?:·连续\d+天)?\])",
            r'<span class="inline-tag pill-amber">\1</span>',
            chunk,
        )
        chunk = re.sub(
            r"(\[间接出单陷阱[^\]]*\]|【间接出单陷阱[^】]*】)",
            r'<span class="inline-tag pill-red">\1</span>',
            chunk,
        )
        chunk = re.sub(
            r"(\[物理冲突精准观察[^\]]*\]|【物理冲突精准观察[^】]*】)",
            r'<span class="inline-tag pill-amber">\1</span>',
            chunk,
        )
        chunk = re.sub(
            r"(\[预算容量校验[^\]]*\]|【预算容量校验[^】]*】)",
            r'<span class="inline-tag pill-blue">\1</span>',
            chunk,
        )
        # Key semantic keywords
        chunk = re.sub(
            r"\b(STOP_LOSS|VELOCITY_SHRINKAGE_ALERT|CRITICAL_REFUND_ALERT|SELF_BLOCKING_NEGATIVE|DATA_MISSING|HIGH_INDIRECT_DOMINATED|PURE_INDIRECT_SP_HALO|SB_CROSS_SKU_HALO_SUSPECT)\b",
            r'<span class="inline-tag pill-red">\1</span>',
            chunk,
        )
        chunk = re.sub(
            r"\b(DEFEND|OOB|E[1-5][a-z]?|MIXED_INDIRECT_WATCH|CONFLICT_CONVERTING_WATCH|CONFLICT_INDIRECT_WATCH)\b",
            r'<span class="inline-tag pill-amber">\1</span>',
            chunk,
        )
        chunk = re.sub(
            r"\b(HARVEST_CAPACITY_CAP)\b",
            r'<span class="inline-tag pill-blue">\1</span>',
            chunk,
        )
        chunk = re.sub(
            r"\b(PEAK_DAY|PRE_HEAT|POST_COOLDOWN)\b",
            r'<span class="inline-tag pill-purple">\1</span>',
            chunk,
        )
        chunk = re.sub(
            r"\b(PROFIT_OPTIMIZATION_ON_TRACK|ORGANIC_FLYWHEEL)\b",
            r'<span class="inline-tag pill-green">\1</span>',
            chunk,
        )
        out.append(chunk)
    return "".join(out)


def render_inline_md(text: str) -> str:
    norm = normalize_double_backticks(text)
    code_stash: List[str] = []

    def _stash_code(m: re.Match) -> str:
        idx = len(code_stash)
        inner = m.group(1)
        # Highlight diff inside code spans too
        esc_inner = esc(inner)
        if re.search(r"→", inner) and re.search(r"[\$%]", inner):
            code_stash.append(f'<span class="diff-pill">{esc_inner}</span>')
        else:
            code_stash.append(f"<code>{esc_inner}</code>")
        return f"\x00CODE{idx}\x00"

    s = re.sub(r"`([^`\r\n]+)`", _stash_code, norm)
    s = esc(s)
    # Links [text](url)
    s = re.sub(
        r"\[([^\]]+)\]\(([^)]+)\)",
        lambda m: f'<a href="{m.group(2)}" style="color:var(--brand);text-decoration:underline;">{m.group(1)}</a>',
        s,
    )
    # Bold & italic
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", s)
    s = enhance_inline_html(s)
    for idx, code_html in enumerate(code_stash):
        s = s.replace(f"\x00CODE{idx}\x00", code_html)
    return s


def render_mermaid_offline(code: str) -> str:
    lines = [ln.strip() for ln in code.strip().splitlines() if ln.strip() and not ln.strip().startswith("%%")]
    header = lines[0] if lines else ""
    is_lr = bool(re.search(r"\bLR\b", header))

    nodes: Dict[str, str] = {}
    node_order: List[str] = []
    edges: List[Tuple[str, str, str]] = []

    node_re = re.compile(r'([A-Za-z0-9_]+)\s*\["([^"]+)"\]')
    edge_re = re.compile(r'([A-Za-z0-9_]+)(?:\s*\["[^"]+"\])?\s*(?:-->|-\.->)(?:\|"([^"]+)"\|)?\s*([A-Za-z0-9_]+)')

    for ln in lines[1:]:
        for nm in node_re.finditer(ln):
            nid, lbl = nm.group(1), nm.group(2)
            if nid not in nodes:
                node_order.append(nid)
            nodes[nid] = lbl
        em = edge_re.search(ln)
        if em:
            src, elbl, dst = em.group(1), em.group(2) or "", em.group(3)
            edges.append((src, dst, elbl))

    if not node_order:
        return f'<div class="mermaid-card"><pre><code>{esc(code)}</code></pre></div>'

    if is_lr:
        step_parts = []
        for idx, nid in enumerate(node_order):
            raw_lbl = nodes[nid]
            segs = [x.strip() for x in re.split(r"<br\s*/?>", raw_lbl) if x.strip()]
            title = segs[0] if segs else nid
            body = "<br>".join(esc(x) for x in segs[1:]) if len(segs) > 1 else ""
            if idx > 0:
                step_parts.append('<div class="m-arrow">→</div>')
            step_parts.append(
                f'<div class="m-step"><div class="m-step-title">{esc(title)}</div>'
                f'<div class="m-step-body">{body}</div></div>'
            )
        visual = f'<div class="mermaid-flow-lr">{"".join(step_parts)}</div>'
    else:
        node_cards = []
        for nid in node_order:
            raw_lbl = nodes[nid]
            segs = [x.strip() for x in re.split(r"<br\s*/?>", raw_lbl) if x.strip()]
            title = segs[0] if segs else nid
            body = "<br>".join(esc(x) for x in segs[1:]) if len(segs) > 1 else ""
            border_c = "#DC2626" if ("NEG" in nid or "防火" in title) else (
                "#059669" if ("EXACT" in nid or "精准" in title) else (
                    "#7C3AED" if ("XYDC" in nid or "西柚" in title) else "#2563EB"
                )
            )
            node_cards.append(
                f'<div class="m-node" style="border-left-color:{border_c};">'
                f'<div class="m-step-title">{esc(title)}</div>'
                f'<div class="m-step-body">{body}</div></div>'
            )
        edge_pills = []
        for src, dst, elbl in edges:
            sn = re.split(r"<br\s*/?>", nodes.get(src, src))[0].split("(")[0].strip()
            dn = re.split(r"<br\s*/?>", nodes.get(dst, dst))[0].split("(")[0].strip()
            el_clean = re.sub(r"<br\s*/?>", " · ", elbl).strip()
            desc = f"：{esc(el_clean)}" if el_clean else ""
            edge_pills.append(f'<span class="m-edge-pill"><b>{esc(sn)}</b> → <b>{esc(dn)}</b>{desc}</span>')
        visual = (
            f'<div class="mermaid-flow-td">{"".join(node_cards)}</div>'
            f'<div class="m-edges">{"".join(edge_pills)}</div>'
        )

    return (
        f'<div class="mermaid-card">{visual}'
        f'<details class="mermaid-src"><summary>查看原始 Mermaid 图表源码</summary>'
        f'<pre><code>{esc(code.strip())}</code></pre></details></div>'
    )


def split_pipe_row(line: str) -> List[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    # Split on unescaped |
    cells: List[str] = []
    cur: List[str] = []
    bs = False
    for ch in s:
        if bs:
            cur.append(ch)
            bs = False
        elif ch == "\\":
            bs = True
        elif ch == "|":
            cells.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    cells.append("".join(cur).strip())
    return cells


def is_numeric_cell(raw_cell: str) -> bool:
    s = strip_md_ticks(raw_cell).strip()
    if not s or s in ("--", "-", "—"):
        return False
    return bool(re.match(r"^[+-]?[\$#]?[\d,]+(?:\.\d+)?(?:\s*(?:%|pp|单|件|天|/d|次|词))?$", s))


def render_markdown_blocks(md: str, chk_prefix: str = "") -> str:
    if not md or not md.strip():
        return ""
    lines = md.replace("\r\n", "\n").splitlines()
    out: List[str] = []
    i = 0
    n = len(lines)
    chk_seq = 0

    while i < n:
        ln = lines[i]
        st = ln.strip()

        if not st:
            i += 1
            continue

        # Horizontal rule
        if re.match(r"^-{3,}$|^\*{3,}$", st):
            out.append("<hr>")
            i += 1
            continue

        # Fenced code block
        if st.startswith("```"):
            lang = st[3:].strip().lower()
            i += 1
            buf = []
            while i < n and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            if i < n:
                i += 1
            code_txt = "\n".join(buf)
            if lang == "mermaid":
                out.append(render_mermaid_offline(code_txt))
            else:
                out.append(f"<pre><code>{esc(code_txt)}</code></pre>")
            continue

        # Headings
        m_h = re.match(r"^(#{3,6})\s+(.+)$", st)
        if m_h:
            lvl = len(m_h.group(1))
            out.append(f"<h{lvl}>{render_inline_md(m_h.group(2).strip())}</h{lvl}>")
            i += 1
            continue

        # Callout / Blockquote
        if st.startswith(">"):
            q_lines = []
            while i < n and lines[i].strip().startswith(">"):
                q_lines.append(re.sub(r"^>\s?", "", lines[i].strip()))
                i += 1
            callout_type = ""
            if q_lines:
                m_ct = re.match(r"^\[!(NOTE|IMPORTANT|TIP|WARNING|CAUTION)\]\s*$", q_lines[0], re.I)
                if m_ct:
                    callout_type = m_ct.group(1).upper()
                    q_lines = q_lines[1:]
            icon_map = {"NOTE": "📌", "IMPORTANT": "⚡", "TIP": "💡", "WARNING": "⚠️", "CAUTION": "🚨"}
            cls = f"callout callout-{callout_type}" if callout_type else "callout"
            body_html = render_markdown_blocks("\n".join(q_lines))
            if callout_type:
                out.append(f'<div class="{cls}"><div class="callout-title">{icon_map.get(callout_type, "📌")} {callout_type}</div>{body_html}</div>')
            else:
                out.append(f'<div class="{cls}">{body_html}</div>')
            continue

        # Pipe Table
        if "|" in st and i + 1 < n and re.match(r"^\s*\|?[\s:]*-{2,}[\s:]*(?:\|[\s:]*-{2,}[\s:]*)+\|?\s*$", lines[i + 1]):
            headers = split_pipe_row(lines[i])
            i += 2
            rows: List[List[str]] = []
            while i < n and "|" in lines[i] and lines[i].strip():
                rows.append(split_pipe_row(lines[i]))
                i += 1
            # Detect numeric columns
            col_cnt = len(headers)
            num_cols = set()
            for ci in range(col_cnt):
                vals = [r[ci] for r in rows if ci < len(r) and strip_md_ticks(r[ci]) not in ("", "--", "-")]
                if vals and sum(1 for v in vals if is_numeric_cell(v)) / len(vals) >= 0.65:
                    num_cols.add(ci)
            th_html = "".join(
                f'<th{" class=num-col" if ci in num_cols else ""}>{render_inline_md(h)}</th>'
                for ci, h in enumerate(headers)
            )
            tr_htmls = []
            for r in rows:
                tds = []
                for ci in range(col_cnt):
                    cell = r[ci] if ci < len(r) else ""
                    tds.append(f'<td{" class=num-col" if ci in num_cols else ""}>{render_inline_md(cell)}</td>')
                tr_htmls.append(f"<tr>{''.join(tds)}</tr>")
            out.append(
                f'<div class="table-wrap"><table class="md-table">'
                f'<thead><tr>{th_html}</tr></thead><tbody>{"".join(tr_htmls)}</tbody></table></div>'
            )
            continue

        # Bullet or Ordered List
        if re.match(r"^[-*+]\s+", st) or re.match(r"^\d+\.\s+", st):
            is_ol = bool(re.match(r"^\d+\.\s+", st))
            tag = "ol" if is_ol else "ul"
            items = []
            while i < n:
                cur_s = lines[i].strip()
                if not cur_s:
                    break
                m_li = re.match(r"^(?:[-*+]|\d+\.)\s+(.+)$", cur_s)
                if not m_li:
                    break
                item_txt = m_li.group(1)
                # Detect markdown checkbox - [ ] or - [x]
                m_chk = re.match(r"^(?:`?-\s*)?\[([ xX])\]`?\s*(.+)$", item_txt)
                if m_chk:
                    chk_seq += 1
                    checked = " checked" if m_chk.group(1).lower() == "x" else ""
                    cid = f"{chk_prefix or 'md'}-chk-{chk_seq}"
                    items.append(
                        f'<li class="md-chk-item"><input type="checkbox" class="md-chk" data-md-chk="{cid}"{checked}>'
                        f'<span>{render_inline_md(m_chk.group(2))}</span></li>'
                    )
                else:
                    items.append(f"<li>{render_inline_md(item_txt)}</li>")
                i += 1
            out.append(f"<{tag}>{''.join(items)}</{tag}>")
            continue

        # Paragraph
        p_lines = [st]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if not nxt or nxt.startswith(("#", ">", "```", "|")) or re.match(r"^[-*+]\s+|^\d+\.\s+|^-{3,}$", nxt):
                break
            p_lines.append(nxt)
            i += 1
        out.append(f"<p>{render_inline_md(' '.join(p_lines))}</p>")

    return "\n".join(out)


# =============================================================================
# 9. Full Page Assembly (Topbar + 6 KPIs + Sidebar + 13 Chapters + JS/CSS)
# =============================================================================

def render_kpi_grid(meta: Dict[str, Any], fused_actions: List[Dict[str, Any]]) -> str:
    p0_cnt = sum(1 for a in fused_actions if a["priority"] == "P0")
    p1_cnt = sum(1 for a in fused_actions if a["priority"] == "P1")
    p2_cnt = sum(1 for a in fused_actions if a["priority"] == "P2")
    tot_cnt = len(fused_actions)

    # Card 1: 7d Daily Sales
    s_val = fmt_usd(meta["daily_sales"])
    sd = meta["sales_delta"]
    sd_cls = "up-good" if (sd is not None and sd >= 0) else "down-bad"
    sd_html = f'<span class="kpi-delta {sd_cls}">{fmt_pct(sd, signed=True)}</span>' if sd is not None else ""
    s_sub = f'目标 <b class="mono">≥ {fmt_usd(meta["sales_min"])}</b> · 地板 <b class="mono">{fmt_usd(meta["sales_floor"])}</b>'

    # Card 2: 7d Daily Contribution Profit
    gp = meta["daily_profit"]
    gp_cls = "val-pos" if (gp is not None and gp >= 0) else ("val-neg" if gp is not None else "")
    gp_accent = "kpi-accent-green" if (gp is not None and gp >= 0) else "kpi-accent-red"
    gpd = meta["profit_delta_usd"]
    gpd_cls = "up-good" if (gpd is not None and gpd >= 0) else "down-bad"
    gpd_html = f'<span class="kpi-delta {gpd_cls}">{fmt_usd(gpd, signed=True)}</span>' if gpd is not None else ""
    gp_sub = f'毛利目标 <b class="mono">{fmt_usd(meta["gp_target"], signed=True)}/d</b> · CM% <b class="mono">{fmt_pct(meta["tbe"])}</b>'

    # Card 3: Real TACOS vs Target & tBE
    rt = meta["real_tacos"]
    tt = meta["target_tacos"]
    tbe = meta["tbe"]
    rt_cls = ""
    t_accent = "kpi-accent-blue"
    if rt is not None:
        if tbe is not None and (tbe <= 0 or rt > tbe):
            rt_cls, t_accent = "val-neg", "kpi-accent-red"
        elif tt is not None and rt <= tt:
            rt_cls, t_accent = "val-pos", "kpi-accent-green"
        else:
            rt_cls, t_accent = "val-warn", "kpi-accent-amber"
    td = meta["tacos_delta"]
    td_cls = "up-good" if (td is not None and td <= 0) else "down-bad"
    td_html = f'<span class="kpi-delta {td_cls}">{td:+.2f}pp</span>' if td is not None else ""
    t_sub = f'目标 <b class="mono">{fmt_pct(tt)}</b> · tBE <b class="mono">{fmt_pct(tbe)}</b> · ACOS <b class="mono">{meta["target_acos"]:.1f}%</b>'

    # Card 4: Daily Units & Organic Share
    du = f'{meta["daily_units"]:.1f}' if meta["daily_units"] is not None else "--"
    ud = meta["units_delta"]
    ud_cls = "up-good" if (ud is not None and ud >= 0) else "down-bad"
    ud_html = f'<span class="kpi-delta {ud_cls}">{fmt_pct(ud, signed=True)}</span>' if ud is not None else ""
    osh = meta["org_share"] if meta["org_share"] is not None else 0.0
    osh_clamped = max(0.0, min(100.0, osh))
    bsr_s = f'BSR #{meta["small_bsr"]}' if meta["small_bsr"] else "自然占比"
    u_sub = (
        f'自然 <b class="mono">{meta["org_units"]:.1f}单 ({osh:.1f}%)</b> · 广告 <b class="mono">{meta["ad_units"]:.1f}单</b>'
        if (meta["org_units"] is not None and meta["ad_units"] is not None)
        else f'自然占比 <b class="mono">{fmt_pct(meta["org_share"])}</b>'
    )

    # Card 5: Today's Actions Total (P0 / P1 / P2)
    a_accent = "kpi-accent-red" if p0_cnt > 0 else ("kpi-accent-amber" if p1_cnt > 0 else "kpi-accent-green")

    # Card 6: Change Budget Usage
    cb_used = meta["cb_used"]
    cb_cap = meta["cb_cap"]
    cb_pct = meta["cb_pct"]
    cb_lim = meta["cb_limit"]
    fill_pct = min(100.0, (cb_used / cb_cap * 100.0)) if (cb_used is not None and cb_cap and cb_cap > 0) else 0.0
    fill_color = "#DC2626" if fill_pct >= 95 else ("#F59E0B" if fill_pct >= 70 else "#10B981")

    return f"""
    <section id="kpi-overview" class="kpi-grid" aria-label="核心经营 KPI 6 宫格">
      <div class="kpi-card kpi-accent-blue">
        <div class="kpi-label"><span>7d 日均销额</span><span class="mono">vs 前7d</span></div>
        <div class="kpi-val-row"><span class="kpi-val">{s_val}</span><span class="kpi-unit">/d</span>{sd_html}</div>
        <div class="kpi-sub">{s_sub}</div>
      </div>

      <div class="kpi-card {gp_accent}">
        <div class="kpi-label"><span>7d 日均贡献毛利</span><span class="mono">权责口径</span></div>
        <div class="kpi-val-row"><span class="kpi-val {gp_cls}">{fmt_usd(gp, signed=True)}</span><span class="kpi-unit">/d</span>{gpd_html}</div>
        <div class="kpi-sub">{gp_sub}</div>
      </div>

      <div class="kpi-card {t_accent}">
        <div class="kpi-label"><span>真实 TACOS</span><span class="mono">TCPA {fmt_usd(meta["tcpa"])}</span></div>
        <div class="kpi-val-row"><span class="kpi-val {rt_cls}">{fmt_pct(rt, digits=2)}</span>{td_html}</div>
        <div class="kpi-sub">{t_sub}</div>
      </div>

      <div class="kpi-card kpi-accent-blue">
        <div class="kpi-label"><span>日均总单 &amp; 自然占比</span><span class="mono">{esc(bsr_s)}</span></div>
        <div class="kpi-val-row"><span class="kpi-val">{du}</span><span class="kpi-unit">单/d</span>{ud_html}</div>
        <div class="mini-bar"><div class="mini-bar-fill" style="width:{osh_clamped:.1f}%;background:#10B981;"></div><div class="mini-bar-fill" style="width:{100-osh_clamped:.1f}%;background:#3B82F6;"></div></div>
        <div class="kpi-sub">{u_sub}</div>
      </div>

      <div class="kpi-card {a_accent}">
        <div class="kpi-label"><span>今日待执行动作</span><span class="mono">零冲突批量表</span></div>
        <div class="kpi-val-row"><span class="kpi-val">{tot_cnt}</span><span class="kpi-unit">项</span></div>
        <div class="kpi-chips">
          <span class="kpi-chip pill-red" data-quick-filter="p0">P0 · {p0_cnt}</span>
          <span class="kpi-chip pill-orange" data-quick-filter="changed">P1 · {p1_cnt}</span>
          <span class="kpi-chip pill-blue" data-quick-filter="harvest">P2 · {p2_cnt}</span>
        </div>
      </div>

      <div class="kpi-card kpi-accent-amber">
        <div class="kpi-label"><span>全局变更预算占用</span><span class="mono">上限 {cb_lim:.0f}%</span></div>
        <div class="kpi-val-row"><span class="kpi-val">{fmt_pct(cb_pct)}</span><span class="kpi-unit mono">{fmt_usd(cb_used)} / {fmt_usd(cb_cap)}</span></div>
        <div class="mini-bar"><div class="mini-bar-fill" style="width:{fill_pct:.1f}%;background:{fill_color};"></div></div>
        <div class="kpi-sub">30d 在跑 <b class="mono">{fmt_usd(meta["cb_spend30"])}/d</b> · 顺延下期 <b class="mono">{meta["cb_def"]}</b> 条</div>
      </div>
    </section>
    """


def render_alert_strip(meta: Dict[str, Any]) -> str:
    chips = []
    if meta["stage_mode"] == "STOP_LOSS":
        chips.append('<span class="badge pill-red">🚨 广告不可持续区 · 冻结全部扩量</span>')
    if meta["shrinkage_guard"]:
        chips.append('<span class="badge pill-amber">🛡️ 防缩量刹车激活</span>')
    if meta["has_refund_alert"]:
        chips.append('<span class="badge pill-red">⚠️ 高退款率警戒</span>')
    if meta["has_cogs_missing"]:
        chips.append('<span class="badge pill-red">⚠️ DATA_MISSING: COGS</span>')
    for c in meta["conf_codes"][:3]:
        chips.append(f'<span class="badge pill-purple">外部因子：{esc(c)}</span>')

    if not meta["verdict_cn"] and not chips:
        return ""
    cls = "alert-strip-danger" if (meta["stage_mode"] == "STOP_LOSS" or meta["has_refund_alert"]) else (
        "alert-strip-warn" if (meta["shrinkage_guard"] or meta["conf_codes"]) else "alert-strip-ok"
    )
    verdict_html = f'<span><b>北极星裁决：</b>{esc(meta["verdict_cn"])}</span>' if meta["verdict_cn"] else ""
    return f'<div class="alert-strip {cls}">{verdict_html}{"".join(chips)}</div>'


def render_sidebar(sections: List[Dict[str, Any]], sec5: Dict[str, Any]) -> str:
    camps = sec5["all_camps"]
    changed_camps = [c for c in camps if c["has_change"]]
    sub_links = []
    for c in changed_camps:
        short_n = c["name"]
        # Trim common portfolio prefix for crisp sidebar readability
        parts = short_n.split("-")
        if len(parts) >= 4:
            short_n = "-".join(parts[3:])
        sub_links.append(
            f'<a class="toc-camp-link" href="#{c["id"]}" onclick="jumpToCamp(\'{c["id"]}\');return false;" title="{esc(c["name"])}">'
            f'<span class="dot dot-{c["status"]}"></span>'
            f'<span class="toc-camp-name">#{c["index"]} {esc(short_n)}</span>'
            f'<span class="mono">{len(c["actions"])}</span></a>'
        )
    sub_box = f'<div class="toc-subcamps">{"".join(sub_links)}</div>' if sub_links else ""

    sec_links = []
    for s in sections:
        is_s5 = (s["num"] == 5)
        lbl = s["short_title"]
        if len(lbl) > 15:
            lbl = lbl[:15] + "…"
        prefix = "★ " if is_s5 else ""
        t_mode = "any" if is_s5 else "full"
        cls = "toc-link toc-sec5" if is_s5 else "toc-link"
        sec_links.append(f'<li><a class="{cls}" href="#{s["id"]}" data-target-mode="{t_mode}"><span>{prefix}{s["num"]}. {esc(lbl)}</span></a></li>')

    return f"""
    <nav class="sidebar" id="sidebarToc" aria-label="报告章节目录">
      <div class="sidebar-head">极速调价直达</div>
      <ul class="toc-list">
        <li><a class="toc-link" href="#kpi-overview" data-target-mode="any">📊 首屏核心 KPI</a></li>
        <li>
          <a class="toc-link toc-sec5" href="#sec-5" data-target-mode="any">
            <span>★ 第 5 章 活动级操作</span>
            <span class="toc-badge">{len(changed_camps)}改/{len(camps)}活</span>
          </a>
          {sub_box}
        </li>
      </ul>
      <div class="sidebar-head" style="margin-top:10px;">完整 13 章目录</div>
      <ul class="toc-list">{"".join(sec_links)}</ul>
    </nav>
    """


WATCH_EXTRA_CSS = """
.pill-teal{background:#F0FDFA;color:#0F766E;border:1px solid #99F6E4}
.watch-box{border:1px solid #FDE68A;border-left:4px solid #0D9488;border-radius:10px;background:#FFFDF5;overflow:hidden}
.watch-box summary{padding:8px 12px;font-size:12.5px;font-weight:700;color:#0F766E;cursor:pointer;user-select:none;display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.watch-box summary:hover{background:#F0FDFA}
.watch-table-wrap{border-top:1px solid #FDE68A;overflow-x:auto;background:#fff}
.watch-table{width:100%;border-collapse:collapse;font-size:12px}
.watch-table th{background:#F0FDFA;color:#0F766E;padding:6px 9px;text-align:left;border-bottom:1px solid #CCFBF1;white-space:nowrap}
.watch-table td{padding:7px 9px;border-bottom:1px solid #F1F5F9;vertical-align:top;color:var(--text-secondary,#334155)}
.watch-table tbody tr:last-child td{border-bottom:none}
"""


def load_template_css_and_js() -> Tuple[str, str]:
    """Read shared CSS from sibling references/report-template.html if available, else fallback."""
    tpl = Path(__file__).resolve().parent.parent / "references" / "report-template.html"
    if tpl.exists():
        txt = tpl.read_text(encoding="utf-8")
        m_css = re.search(r"<style>(.*?)</style>", txt, re.S)
        if m_css:
            return m_css.group(1) + "\n" + WATCH_EXTRA_CSS, INLINE_JS
    return FALLBACK_CSS + "\n" + WATCH_EXTRA_CSS, INLINE_JS


INLINE_JS = r"""
(function() {
  var REPORT_KEY = 'lx_ads_done::' + (document.body.getAttribute('data-report-key') || 'default');
  var WIDTH_KEY = 'lx_ads_page_width';
  var currentFilter = 'changed';
  var onlyUndone = false;

  function loadPageWidth() {
    try {
      var v = localStorage.getItem(WIDTH_KEY);
      return (v === 'boxed' || v === 'full') ? v : 'full';
    } catch (e) { return 'full'; }
  }
  function savePageWidth(w) {
    try { localStorage.setItem(WIDTH_KEY, w); } catch (e) {}
  }

  function loadDoneMap() {
    try { return JSON.parse(localStorage.getItem(REPORT_KEY) || '{}') || {}; }
    catch (e) { return {}; }
  }
  function saveDoneMap(map) {
    try { localStorage.setItem(REPORT_KEY, JSON.stringify(map)); } catch (e) {}
  }

  var toastTimer = null;
  window.showToast = function(msg) {
    var el = document.getElementById('toast');
    if (!el) return;
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function() { el.classList.remove('show'); }, 1800);
  };

  window.copyFromBtn = function(btn) {
    if (!btn) return;
    window.copyText(btn.getAttribute('data-copy') || '', btn.getAttribute('data-copy-label') || '');
  };
  window.copyText = function(text, label) {
    var done = function() {
      var preview = text.length > 42 ? text.slice(0, 42) + '…' : text;
      window.showToast('✓ 已复制' + (label ? ' ' + label : '') + '：' + preview.replace(/\n/g, ', '));
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(function() { fallbackCopy(text, done); });
    } else {
      fallbackCopy(text, done);
    }
  };
  function fallbackCopy(text, cb) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); } catch (e) {}
    document.body.removeChild(ta);
    if (cb) cb();
  }

  window.setPageWidth = function(w, silent) {
    var mode = (w === 'boxed') ? 'boxed' : 'full';
    document.body.setAttribute('data-width', mode);
    document.querySelectorAll('.width-btn').forEach(function(b) {
      b.classList.toggle('active', b.getAttribute('data-width-opt') === mode);
    });
    savePageWidth(mode);
    if (!silent) {
      window.showToast(mode === 'full' ? '已切换：↔ 全屏宽 (100%)' : '已切换：▣ 居中宽 (1480px)');
    }
  };

  window.setViewMode = function(mode) {
    document.body.classList.toggle('mode-fast', mode === 'fast');
    document.body.classList.toggle('mode-full', mode === 'full');
    document.querySelectorAll('.mode-btn').forEach(function(b) {
      b.classList.toggle('active', b.getAttribute('data-mode') === mode);
    });
    if (mode === 'fast') {
      applyFilter('changed');
    }
  };

  window.toggleCampCard = function(id) {
    var card = document.getElementById(id);
    if (card) card.classList.toggle('is-collapsed');
  };

  window.jumpToCamp = function(id) {
    var card = document.getElementById(id);
    if (!card) return;
    if (card.style.display === 'none') { applyFilter('all'); }
    card.classList.remove('is-collapsed');
    card.scrollIntoView({ behavior: 'smooth', block: 'start' });
    card.classList.add('flash-highlight');
    setTimeout(function() { card.classList.remove('flash-highlight'); }, 1500);
  };

  function updateProgress() {
    var allChks = Array.prototype.slice.call(document.querySelectorAll('.act-chk[data-action-id]'));
    var doneCnt = 0;
    var campMap = {};
    allChks.forEach(function(chk) {
      var isDone = chk.checked;
      if (isDone) doneCnt++;
      var row = chk.closest('tr, .ngram-item');
      if (row) row.classList.toggle('is-done', isDone);
      var cid = chk.getAttribute('data-camp');
      if (cid) {
        if (!campMap[cid]) campMap[cid] = { d: 0, t: 0 };
        campMap[cid].t++;
        if (isDone) campMap[cid].d++;
      }
    });
    var total = allChks.length;
    var pct = total > 0 ? Math.round((doneCnt / total) * 100) : 0;
    var elD = document.getElementById('progDone');
    var elT = document.getElementById('progTotal');
    var elP = document.getElementById('progPct');
    var elF = document.getElementById('progFill');
    if (elD) elD.textContent = String(doneCnt);
    if (elT) elT.textContent = String(total);
    if (elP) elP.textContent = pct + '%';
    if (elF) elF.style.width = pct + '%';

    Object.keys(campMap).forEach(function(cid) {
      var badge = document.querySelector('[data-camp-prog="' + cid + '"]');
      if (badge) {
        var st = campMap[cid];
        badge.textContent = (st.d === st.t ? '✓ ' : '') + st.d + '/' + st.t;
        badge.classList.toggle('all-done', st.d === st.t && st.t > 0);
      }
    });
    applyFiltersAndSearch();
  }

  function applyFilter(filterKey) {
    currentFilter = filterKey;
    document.querySelectorAll('#filterBar .filter-pill').forEach(function(p) {
      p.classList.toggle('active', p.getAttribute('data-filter') === filterKey);
    });
    applyFiltersAndSearch();
  }

  function applyFiltersAndSearch() {
    var input = document.getElementById('sec5Search');
    var q = (input ? input.value : '').trim().toLowerCase();
    var wrap = document.getElementById('searchWrap');
    if (wrap) wrap.classList.toggle('has-val', q.length > 0);

    // Filter global ngram items on search
    var ngItems = document.querySelectorAll('.ngram-item');
    var ngHit = 0;
    ngItems.forEach(function(it) {
      var hay = ((it.getAttribute('data-search') || '') + ' ' + it.textContent).toLowerCase();
      var chk = it.querySelector('.act-chk');
      var hideDone = onlyUndone && chk && chk.checked;
      var ok = (!q || hay.indexOf(q) !== -1) && !hideDone;
      it.style.display = ok ? '' : 'none';
      if (ok) ngHit++;
    });
    var ngDet = document.getElementById('ngramDetails');
    if (ngDet && q && ngHit > 0) ngDet.open = true;

    var cards = document.querySelectorAll('.camp-card');
    var visibleCards = 0;
    cards.forEach(function(card) {
      var tags = (card.getAttribute('data-tags') || '').split(/\s+/);
      var matchFilter = (currentFilter === 'all') || (tags.indexOf(currentFilter) !== -1);
      var hay = ((card.getAttribute('data-search') || '') + ' ' + card.textContent).toLowerCase();
      var matchQuery = !q || hay.indexOf(q) !== -1;

      var rows = card.querySelectorAll('tbody tr.act-row');
      if (rows.length > 0) {
        var visibleRows = 0;
        rows.forEach(function(r) {
          var chk = r.querySelector('.act-chk');
          var hideDone = onlyUndone && chk && chk.checked;
          var rShow = !hideDone;
          r.style.display = rShow ? '' : 'none';
          if (rShow) visibleRows++;
        });
        if (onlyUndone && visibleRows === 0 && card.getAttribute('data-has-change') === '1') {
          matchFilter = false;
        }
      }
      var show = matchFilter && matchQuery;
      card.style.display = show ? '' : 'none';
      if (show) {
        visibleCards++;
        if (q) card.classList.remove('is-collapsed');
      }
    });

    document.querySelectorAll('.wh-group').forEach(function(grp) {
      var anyVis = false;
      grp.querySelectorAll('.camp-card').forEach(function(c) {
        if (c.style.display !== 'none') anyVis = true;
      });
      grp.style.display = anyVis ? '' : 'none';
    });

    var emptyEl = document.getElementById('emptyFilterState');
    if (emptyEl) emptyEl.style.display = (visibleCards === 0 && cards.length > 0) ? 'block' : 'none';
  }

  function init() {
    var doneMap = loadDoneMap();
    document.querySelectorAll('.act-chk[data-action-id]').forEach(function(chk) {
      var id = chk.getAttribute('data-action-id');
      if (doneMap[id]) chk.checked = true;
      chk.addEventListener('change', function() {
        var m = loadDoneMap();
        if (chk.checked) m[id] = 1; else delete m[id];
        saveDoneMap(m);
        updateProgress();
      });
    });

    document.querySelectorAll('.md-chk[data-md-chk]').forEach(function(chk) {
      var id = chk.getAttribute('data-md-chk');
      if (doneMap[id]) chk.checked = true;
      var li = chk.closest('.md-chk-item');
      if (li) li.classList.toggle('is-done', chk.checked);
      chk.addEventListener('change', function() {
        var m = loadDoneMap();
        if (chk.checked) m[id] = 1; else delete m[id];
        saveDoneMap(m);
        if (li) li.classList.toggle('is-done', chk.checked);
      });
    });

    document.querySelectorAll('.mode-btn').forEach(function(btn) {
      btn.addEventListener('click', function() { window.setViewMode(btn.getAttribute('data-mode')); });
    });

    window.setPageWidth(loadPageWidth(), true);
    document.querySelectorAll('.width-btn').forEach(function(btn) {
      btn.addEventListener('click', function() { window.setPageWidth(btn.getAttribute('data-width-opt'), false); });
    });

    document.querySelectorAll('#filterBar .filter-pill').forEach(function(pill) {
      pill.addEventListener('click', function() { applyFilter(pill.getAttribute('data-filter')); });
    });

    document.querySelectorAll('.kpi-chip[data-quick-filter]').forEach(function(chip) {
      chip.addEventListener('click', function() {
        applyFilter(chip.getAttribute('data-quick-filter'));
        var s5 = document.getElementById('sec-5');
        if (s5) s5.scrollIntoView({ behavior: 'smooth' });
      });
    });

    var searchInput = document.getElementById('sec5Search');
    if (searchInput) searchInput.addEventListener('input', applyFiltersAndSearch);
    var clearBtn = document.getElementById('btnSearchClear');
    if (clearBtn) clearBtn.addEventListener('click', function() { searchInput.value = ''; applyFiltersAndSearch(); });

    var btnExp = document.getElementById('btnExpandAll');
    if (btnExp) btnExp.addEventListener('click', function() {
      document.querySelectorAll('.camp-card').forEach(function(c) { c.classList.remove('is-collapsed'); });
    });
    var btnColHold = document.getElementById('btnCollapseHold');
    if (btnColHold) btnColHold.addEventListener('click', function() {
      document.querySelectorAll('.camp-card.status-hold').forEach(function(c) { c.classList.add('is-collapsed'); });
    });

    var btnOnlyUndone = document.getElementById('btnOnlyUndone');
    if (btnOnlyUndone) btnOnlyUndone.addEventListener('click', function() {
      onlyUndone = !onlyUndone;
      btnOnlyUndone.classList.toggle('active-toggle', onlyUndone);
      applyFiltersAndSearch();
    });

    var btnReset = document.getElementById('btnResetDone');
    if (btnReset) btnReset.addEventListener('click', function() {
      saveDoneMap({});
      document.querySelectorAll('.act-chk[data-action-id], .md-chk[data-md-chk]').forEach(function(c) {
        c.checked = false;
        var li = c.closest('.md-chk-item');
        if (li) li.classList.remove('is-done');
      });
      updateProgress();
      window.showToast('已重置本报告勾选进度');
    });

    var btnCopyNgrams = document.getElementById('btnCopyAllNgrams');
    if (btnCopyNgrams) btnCopyNgrams.addEventListener('click', function() {
      window.copyText(btnCopyNgrams.getAttribute('data-copy-terms') || '', '全部待否词根');
    });
    var btnCopyP0Ngrams = document.getElementById('btnCopyP0Ngrams');
    if (btnCopyP0Ngrams) btnCopyP0Ngrams.addEventListener('click', function() {
      window.copyText(btnCopyP0Ngrams.getAttribute('data-copy-terms') || '', 'P0 待否词根');
    });

    var btnCheckNgrams = document.getElementById('btnCheckAllNgrams');
    if (btnCheckNgrams) btnCheckNgrams.addEventListener('click', function() {
      var boxes = Array.prototype.slice.call(document.querySelectorAll('.ngram-item .act-chk'));
      var allChecked = boxes.length > 0 && boxes.every(function(b) { return b.checked; });
      var m = loadDoneMap();
      boxes.forEach(function(b) {
        b.checked = !allChecked;
        var id = b.getAttribute('data-action-id');
        if (b.checked) m[id] = 1; else delete m[id];
      });
      saveDoneMap(m);
      updateProgress();
    });

    document.querySelectorAll('.sidebar a[data-target-mode]').forEach(function(a) {
      a.addEventListener('click', function() {
        var need = a.getAttribute('data-target-mode');
        if (need === 'full' && document.body.classList.contains('mode-fast')) {
          window.setViewMode('full');
        }
        var sb = document.getElementById('sidebarToc');
        if (sb) sb.classList.remove('open');
      });
    });

    var btnToc = document.getElementById('btnToggleToc');
    if (btnToc) btnToc.addEventListener('click', function() {
      var sb = document.getElementById('sidebarToc');
      if (sb) sb.classList.toggle('open');
    });

    updateProgress();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
"""

FALLBACK_CSS = """
*{box-sizing:border-box}
body{font-family:sans-serif;background:#F3F6FA;color:#0F172A;margin:0}
.topbar{position:sticky;top:0;background:#fff;border-bottom:1px solid #E2E8F0;padding:10px 18px;display:flex;justify-content:space-between;flex-wrap:wrap;gap:10px}
.shell{display:flex;width:100%;max-width:none;margin:0}
body[data-width="full"] .shell{width:100%;max-width:none;margin:0}
body[data-width="boxed"] .shell{width:100%;max-width:1480px;margin:0 auto}
.main{flex:1;min-width:0;padding:16px 18px 64px}
.kpi-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-bottom:14px}
.kpi-card,.camp-card,.md-section{background:#fff;border:1px solid #E2E8F0;border-radius:10px;padding:14px;margin-bottom:14px}
.act-table{width:100%;border-collapse:collapse;box-sizing:border-box}
.metrics-cell{min-width:210px;max-width:340px;overflow-wrap:anywhere;word-break:break-word}
.metric-row{display:flex;flex-wrap:wrap;gap:4px;max-width:100%;min-width:0}
.m-chip,.mchip,.act-table .badge,.act-table .pill{max-width:100%;white-space:normal;word-break:break-word;overflow-wrap:anywhere;line-height:1.35;text-align:left}
"""


def build_html(
    report_path: Path,
    md_text: str,
    bulk_rows: List[Dict[str, str]],
    plan_rows: List[Dict[str, str]],
    macro: Dict[str, Any],
    watch_rows: Optional[List[Dict[str, str]]] = None,
) -> str:
    preamble, sections = split_markdown_sections(md_text)
    meta = extract_report_meta(preamble, md_text, macro, report_path)
    fused_actions = fuse_bulk_and_plan(bulk_rows, plan_rows)

    sec5_raw = next((s["body"] for s in sections if s["num"] == 5), "")
    sec5 = parse_section_5(sec5_raw, fused_actions, watch_rows=watch_rows)
    css, js = load_template_css_and_js()

    stage_lbl, stage_cls = STAGE_META.get(meta["stage_mode"], (meta["stage_mode"], "badge-stage-GROWTH"))
    peak_badge = ""
    if meta["peak_phase"] and meta["peak_phase"] != "NONE":
        peak_badge = f'<span class="badge badge-peak">⚡ {esc(meta["peak_phase"])}</span>'

    kpi_html = render_kpi_grid(meta, fused_actions)
    alert_html = render_alert_strip(meta)
    sidebar_html = render_sidebar(sections, sec5)

    # Render preamble (Report Header & Executive Quick-Reference Card) in Full mode
    preamble_clean = re.sub(r"^#\s+.+$", "", preamble, count=1, flags=re.M).strip()
    preamble_html = (
        f'<section id="sec-preamble" class="md-section non-sec5-section">'
        f'<h2>📄 报告时效与首屏复核速览卡</h2>'
        f'<div class="md-body">{render_markdown_blocks(preamble_clean)}</div></section>'
        if preamble_clean
        else ""
    )

    # Render all 13 sections in exact order, substituting Section 5 with interactive engine
    sec_htmls: List[str] = []
    for s in sections:
        if s["num"] == 5:
            sec_htmls.append(render_section_5_html(sec5, len(fused_actions), meta["target_acos"]))
        else:
            body_h = render_markdown_blocks(s["body"], chk_prefix=f"s{s['num']}")
            sec_htmls.append(
                f'<section id="{s["id"]}" class="md-section non-sec5-section">'
                f'<h2>{render_inline_md(s["heading"])}</h2>'
                f'<div class="md-body">{body_h}</div></section>'
            )

    page_title = f'{meta["asin"]} {meta["country"]} · {meta["portfolio"]} 广告调价驾驶舱'
    sub_items = [x for x in [
        f'店铺 {meta["shop"]}' if meta["shop"] else "",
        meta["report_dt"],
        f'30d 基线 {meta["win_30d"]}' if meta["win_30d"] else "",
    ] if x]
    sub_html = ' <span>·</span> '.join(f"<span>{esc(x)}</span>" for x in sub_items)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{esc(page_title)}</title>
<style>{css}</style>
</head>
<body class="mode-fast" data-width="full" data-report-key="{esc(meta['report_key'])}">

<header class="topbar">
  <div class="topbar-left">
    <div class="brand-mark">LX</div>
    <div class="title-meta">
      <div class="title-main">
        <span class="mono">{esc(meta['asin'])} · {esc(meta['country'])}</span>
        <span>{esc(meta['portfolio'])}</span>
        <span class="badge {stage_cls}">{esc(stage_lbl)}</span>
        {peak_badge}
      </div>
      <div class="title-sub">{sub_html}</div>
    </div>
  </div>
  <div class="topbar-right">
    <button type="button" class="btn-tool btn-toc-mobile" id="btnToggleToc">☰ 目录</button>
    <div class="mode-switch" role="group" aria-label="视图模式切换">
      <button type="button" class="mode-btn active" data-mode="fast">🎯 极速调价模式（聚焦第 5 章）</button>
      <button type="button" class="mode-btn" data-mode="full">📖 完整 13 章全景</button>
    </div>
    <div class="width-switch" role="group" aria-label="页面宽度切换">
      <button type="button" class="width-btn active" data-width-opt="full" title="100% 浏览器全宽铺满">↔ 全屏宽</button>
      <button type="button" class="width-btn" data-width-opt="boxed" title="居中定宽 (1480px)">▣ 居中宽</button>
    </div>
    <button type="button" class="btn-tool" onclick="window.print()">🖨 打印 / PDF</button>
  </div>
</header>

<div class="shell">
  {sidebar_html}
  <main class="main">
    {kpi_html}
    {alert_html}
    <div class="fast-mode-banner">
      <span>🎯 当前处于 <b>极速调价模式</b>：默认聚焦第 5 章且仅展示「今日有改动的活动」。点击左侧任意章节或右上角按钮随时切换完整 13 章。</span>
      <button type="button" class="btn-tool" onclick="setViewMode('full')">📖 展开完整 13 章</button>
    </div>
    {preamble_html}
    {"".join(sec_htmls)}
  </main>
</div>

<div class="toast" id="toast">已复制到剪贴板</div>

<script>{js}</script>
</body>
</html>
"""


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Render lingxing-ads-playbook Markdown report into an interactive offline single-file HTML cockpit."
    )
    ap.add_argument("--report", required=True, help="Path to *-ads-playbook-*.md report")
    ap.add_argument("--bulk-tsv", default=None, help="Optional path to *-bulk-adjustments-*.tsv")
    ap.add_argument("--action-plan-tsv", default=None, help="Optional path to *-action-plan-details-*.tsv")
    ap.add_argument("--macro-json", default=None, help="Optional path to *-macro-scorecard-*.json")
    ap.add_argument("--watch-tsv", default=None, help="Optional path to conflict_converting_watch.tsv / *-conflict-converting-watch-*.tsv")
    ap.add_argument("--output", default=None, help="Optional output .html path (default: same path with .html)")
    args = ap.parse_args()

    report_path = Path(args.report).resolve()
    if not report_path.exists():
        print(f"[ERROR] Report not found: {report_path}", file=sys.stderr)
        return 1

    b_path, a_path, m_path, out_path, w_path = discover_companions(
        report_path, args.bulk_tsv, args.action_plan_tsv, args.macro_json, args.output, args.watch_tsv
    )
    md_text = report_path.read_text(encoding="utf-8-sig")
    bulk_rows = load_tsv(b_path)
    plan_rows = load_tsv(a_path)
    macro = load_json(m_path)
    watch_rows = load_tsv(w_path)

    html_doc = build_html(report_path, md_text, bulk_rows, plan_rows, macro, watch_rows=watch_rows)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_doc, encoding="utf-8")

    print(
        f"[OK] Rendered HTML cockpit: {out_path} "
        f"(bulk={len(bulk_rows)}, plan={len(plan_rows)}, watch={len(watch_rows)}, macro={'YES' if macro else 'NO'}, size={len(html_doc):,} bytes)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
