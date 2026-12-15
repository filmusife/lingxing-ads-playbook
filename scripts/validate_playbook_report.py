#!/usr/bin/env python3
"""
validate_playbook_report.py — Hard quality gate for Lingxing Ads Playbook reports & bulk TSVs.

Usage:
  python validate_playbook_report.py --report <playbook.md> [--analysis-dir <analysis_dir>] [--bulk-tsv <bulk_adjustments.tsv>] [--strict-goal-card] [--render-html] [--html-output <out.html>] [--json]

Exit codes:
  0 — PASS (zero violations)
  1 — FAIL (prints exact file, line number, rule code, and violation details)
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v2_policy as v2p


EXPECTED_BULK_HEADER = [
    "action_type",
    "campaign",
    "target_entity",
    "match_type",
    "current_value",
    "recommended_value",
    "reason",
]

REQUIRED_SUBSECTIONS: list[tuple[str, re.Pattern[str], str]] = [
    ("0.0", re.compile(r"^#{3,4}\s+0\.0(?:\b|\s|\.|：|:)"), "### 0.0 阶段模式判定与本期目标卡"),
    ("0.2", re.compile(r"^#{3,4}\s+0\.2(?:\b|\s|\.|：|:)"), "### 0.2 竞品竞争力与西柚流量护城河评估表"),
    ("0.3", re.compile(r"^#{3,4}\s+0\.3(?:\b|\s|\.|：|:)"), "### 0.3 真实财务利润核算与保本锚定"),
    ("0.4", re.compile(r"^#{3,4}\s+0\.4(?:\b|\s|\.|：|:)"), "### 0.4 北极星总览预期闭环对账卡"),
    ("1.3", re.compile(r"^#{3,4}\s+1\.3(?:\b|\s|\.|：|:)"), "### 1.3 24小时与周度分时转化画像"),
    ("1.4", re.compile(r"^#{3,4}\s+1\.4(?:\b|\s|\.|：|:)"), "### 1.4 秒杀、优惠券与日常价格异动排查"),
    ("1.8", re.compile(r"^#{3,4}\s+1\.8(?:\b|\s|\.|：|:)"), "### 1.8 多维广告位指纹与真实广告位验证"),
    ("1.9.1", re.compile(r"^#{3,5}\s+1\.9\.1(?:\b|\s|\.|：|:)"), "#### 1.9.1 本品流量得分、父体四渠道与14d趋势"),
    ("1.9.2", re.compile(r"^#{3,5}\s+1\.9\.2(?:\b|\s|\.|：|:)"), "#### 1.9.2 自然排名 vs 广告排名双轨协同五阶矩阵"),
    ("1.9.3", re.compile(r"^#{3,5}\s+1\.9\.3(?:\b|\s|\.|：|:)"), "#### 1.9.3 Tier 5 自然流量盲区高潜拓词清单"),
    ("2.1", re.compile(r"^#{3,4}\s+2\.1(?:\b|\s|\.|：|:)"), "### 2.1 跨期实调动作效果对账总表"),
    ("2.2", re.compile(r"^#{3,4}\s+2\.2(?:\b|\s|\.|：|:)"), "### 2.2 核心实体全量历史记忆与建议继承复盘"),
]

# Single-lever classification for v2 bulk conflict gate (excluding E1~E5, holds, harvests, schedules)
LEVER_CLASS_MAP: dict[str, str] = {
    "Update_Bidding_Strategy": "STRATEGY_STATE",
    "Archive_Fragmented_Campaign": "STRATEGY_STATE",
    "Pause_Campaign": "STRATEGY_STATE",
    "Placement_TOS_PP_ROS": "PLACEMENT",
    "Placement_TOS": "PLACEMENT",
    "Placement_PP": "PLACEMENT",
    "Placement_ROS": "PLACEMENT",
    "Lower_Budget": "BUDGET",
    "Increase_Budget": "BUDGET",
    "Update_Budget": "BUDGET",
    "High_Refund_Throttle_Budget": "BUDGET",
    "Lower_Bid": "BID",
    "Raise_Bid": "BID",
    "Increase_Bid": "BID",
    "Update_Bid": "BID",
    "Throttle_TOS_Bid": "BID",
    "Throttle_Cannibalization_Bid": "BID",
    "Elevate_To_TOS": "BID",
    "Boost_Ascender_TOS": "BID",
}
PLACEMENT_STEP_ACTIONS = {
    "Placement_TOS_PP_ROS",
    "Placement_TOS",
    "Placement_PP",
    "Placement_ROS",
    "Emergency_Placement_Throttle",
}
PLACEMENT_SLOT_RE = re.compile(r"\b(TOS|PP|ROS)\s*=\s*(\d+)%", re.IGNORECASE)

# Actions whose recommended_value MUST be a pure USD dollar value ($X.XX)
PURE_USD_ACTIONS = {
    "Lower_Bid",
    "Raise_Bid",
    "Increase_Bid",
    "Update_Bid",
    "Throttle_TOS_Bid",
    "Throttle_Cannibalization_Bid",
    "Anti_Drift_Base_Bid_Throttle",
    "Compensated_Base_Bid_Floor",
    "Probe_Bid_Recovery",
    "Elevate_To_TOS",
    "Boost_Ascender_TOS",
    "Harvest_To_Exact",
    "Converge_Harvest_To_Exact",
    "Harvest_ASIN",
    "High_Refund_Throttle_Budget",
    "Update_Budget",
    "Lower_Budget",
    "Increase_Budget",
    "Anti_Double_Damping_Hold",
    "Top_Rank_Cooldown_Hold",
    "Stockout_Conserve_Hold",
    "Low_Inventory_Conserve_Hold",
    "Rank_Slide_Protection_Hold",
    "Defensive_Dominance_Maintain",
}

NON_USD_ACTIONS = {
    "Placement_TOS_PP_ROS",
    "Placement_TOS",
    "Placement_PP",
    "Placement_ROS",
    "Emergency_Placement_Throttle",
    "Update_Bidding_Strategy",
    "Archive_Fragmented_Campaign",
    "Pause_Keyword",
    "Pause_Target",
    "Pause_Campaign",
    "Unpause_Keyword",
    "Unpause_Target",
    "Negative_Exact",
    "Negative_Phrase",
    "Negative_Target",
    "Remove_Negative",
    "Dayparting_Budget_Pacing",
    "Dayparting_Boost",
    "Dayparting_Throttle",
}

PURE_USD_RE = re.compile(r"^\$(\d+(?:\.\d{1,2})?)$")
POSITIVE_ACTION_RE = re.compile(
    r"(?:Unpause|Harvest|Boost|Elevate|Raise_Bid|Increase_Bid|Probe_Bid_Recovery|Recover)",
    re.IGNORECASE,
)
PROHIBITED_TERMS_RE = re.compile(
    r"\b(?:weed|weeds|marijuana|cannabis|thc|cbd|bong|bongs|kief|kratom|hashish|psilocybin|shroom|shrooms|crack\s+pipe|meth)\b",
    re.IGNORECASE,
)

# Formatting & sentinel regexes
FENCE_OPEN_RE = re.compile(r"^\s*(?:>\s*)*(`{3,}|~{3,})(.*)$")
BARE_DOLLAR_RE = re.compile(r"(?<!\\)\$\s*[+-]?\d[\d,.]*")
LATEX_ARROW_RE = re.compile(r"\\(?:to|rightarrow|longrightarrow|Rightarrow)\b")
BARE_BID_RE = re.compile(r"(?<![A-Za-z0-9_./\\-])(?:BID|bid)(?![A-Za-z0-9_./\\-])")
SENTINEL_RE = re.compile(
    r"(?<![0-9])(?:99999999(?:\.\d+)?%?|9999(?:\.0+)?%|999\.0%)(?![0-9])"
)
META_RULE_EXEMPTION_RE = re.compile(r"(?:严禁|禁止|杜绝|清洗|拦截|不得出现)")
MD_LINK_TARGET_RE = re.compile(r"\]\([^)]*\)")


def strip_inline_code_preserve_len(line: str) -> str:
    """
    Mask CommonMark inline code spans (matching exact N-backtick opener & closer)
    with spaces of equal length so column positions remain intact.
    Unclosed backticks are intentionally NOT masked because they expose raw `$` to KaTeX.
    """
    n = len(line)
    chars = list(line)
    i = 0
    while i < n:
        if line[i] == "`":
            j = i
            while j < n and line[j] == "`":
                j += 1
            tick_len = j - i
            # Search forward for exact matching run of `tick_len` backticks
            k = j
            closed = False
            while k < n:
                if line[k] == "`":
                    m = k
                    while m < n and line[m] == "`":
                        m += 1
                    if (m - k) == tick_len:
                        for p in range(i, m):
                            chars[p] = " "
                        i = m
                        closed = True
                        break
                    k = m
                else:
                    k += 1
            if not closed:
                i = j
        else:
            i += 1
    return "".join(chars)


def make_violation(
    file_path: Path,
    line: int,
    rule: str,
    message: str,
    snippet: str = "",
) -> dict[str, Any]:
    return {
        "file": str(file_path),
        "line": line,
        "rule": rule,
        "message": message,
        "snippet": snippet.strip()[:160],
    }


def validate_report_markdown(report_path: Path, legacy_v1: bool = False) -> tuple[list[dict[str, Any]], str]:
    violations: list[dict[str, Any]] = []
    text = report_path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()

    if not lines:
        violations.append(make_violation(report_path, 1, "EMPTY_REPORT", "报告文件为空"))
        return violations, ""

    # 1. Check outer triple-backtick code fence wrapping
    first_nonempty_idx = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    last_nonempty_idx = next((i for i in range(len(lines) - 1, -1, -1) if lines[i].strip()), None)
    if first_nonempty_idx is not None and re.match(r"^\s*`{3,}", lines[first_nonempty_idx]):
        violations.append(
            make_violation(
                report_path,
                first_nonempty_idx + 1,
                "OUTER_CODE_FENCE",
                "报告首行严禁包裹在外层三反引号代码围栏 (```) 中",
                lines[first_nonempty_idx],
            )
        )

    in_fence = False
    fence_marker = ""
    fence_open_line = 0
    non_fenced_lines: list[str] = []

    h2_found: dict[int, int] = {}
    h2_sequence: list[tuple[int, int]] = []
    sub_found: dict[str, int] = {}
    has_exec_card = False

    h2_patterns = {
        sec_num: re.compile(rf"^##\s+{sec_num}(?:\.\s*|\s+|：|:)")
        for sec_num in range(13)
    }

    for idx, raw_line in enumerate(lines, 1):
        m_fence = FENCE_OPEN_RE.match(raw_line)
        if m_fence:
            ticks = m_fence.group(1)
            rest = m_fence.group(2).strip()
            if not in_fence:
                in_fence = True
                fence_marker = ticks
                fence_open_line = idx
                non_fenced_lines.append("")
                continue
            elif (
                ticks[0] == fence_marker[0]
                and len(ticks) >= len(fence_marker)
                and not rest
            ):
                in_fence = False
                fence_marker = ""
                non_fenced_lines.append("")
                continue

        if in_fence:
            non_fenced_lines.append("")
            continue

        non_fenced_lines.append(raw_line)
        stripped = raw_line.strip()

        # Check Executive Quick-Reference Card
        if "首屏复核速览卡" in stripped:
            has_exec_card = True

        # Check H2 sections ## 0. .. ## 12.
        if stripped.startswith("## ") and not stripped.startswith("### "):
            for sec_num, pat in h2_patterns.items():
                if pat.match(stripped):
                    if sec_num not in h2_found:
                        h2_found[sec_num] = idx
                    h2_sequence.append((sec_num, idx))
                    break

        # Check mandatory subsections
        if stripped.startswith("###"):
            for sub_key, sub_pat, _ in REQUIRED_SUBSECTIONS:
                if sub_pat.match(stripped) and sub_key not in sub_found:
                    sub_found[sub_key] = idx

        # 2. Formatting & sentinel checks on non-fenced lines
        masked_line = strip_inline_code_preserve_len(raw_line)

        # 2a. Bare unescaped $ currency amounts (KaTeX crash prevention)
        for m_dlr in BARE_DOLLAR_RE.finditer(masked_line):
            violations.append(
                make_violation(
                    report_path,
                    idx,
                    "BARE_DOLLAR_AMOUNT",
                    f"检测到未用反引号包裹或未转义的裸美元符号 '{m_dlr.group(0).strip()}'（易触发 KaTeX 渲染崩溃，请改为 `{m_dlr.group(0).strip()}`）",
                    raw_line,
                )
            )

        # 2b. LaTeX arrow escapes \to / \rightarrow
        for m_arr in LATEX_ARROW_RE.finditer(masked_line):
            violations.append(
                make_violation(
                    report_path,
                    idx,
                    "LATEX_ARROW_ESCAPE",
                    f"检测到 LaTeX 转义箭头 '{m_arr.group(0)}'（请统一使用 Unicode 箭头 '→'）",
                    raw_line,
                )
            )

        # 2c. User-facing bare BID / bid (ignoring inline code and link URLs/paths)
        masked_no_links = MD_LINK_TARGET_RE.sub("]( )", masked_line)
        for m_bid in BARE_BID_RE.finditer(masked_no_links):
            violations.append(
                make_violation(
                    report_path,
                    idx,
                    "BARE_BID_TERM",
                    f"检测到面向用户的裸词 '{m_bid.group(0)}'（对外一律写「基础竞价」或「默认基础竞价」）",
                    raw_line,
                )
            )

        # 2d. Extreme sentinel leaks (99999999 / 9999% / 9999.0% / 999.0%)
        # Checked on raw_line (even inside backtick table cells!) unless explicitly stating prohibition/sanitization rule
        if not META_RULE_EXEMPTION_RE.search(raw_line):
            for m_sen in SENTINEL_RE.finditer(raw_line):
                violations.append(
                    make_violation(
                        report_path,
                        idx,
                        "SENTINEL_LEAK",
                        f"检测到泄漏的 0 单极值哨兵 '{m_sen.group(0)}'（面向人类报告 0 订单有花费 ACOS 必须展示为 '-- (0单)'）",
                        raw_line,
                    )
                )

    if in_fence:
        # Check if the unclosed fence actually wrapped the whole file
        msg = f"第 {fence_open_line} 行开启的三反引号代码围栏 (```) 未闭合"
        if last_nonempty_idx is not None and fence_open_line <= 3:
            msg += "（疑似外层代码围栏包裹整份报告）"
        violations.append(
            make_violation(
                report_path,
                fence_open_line,
                "UNCLOSED_CODE_FENCE",
                msg,
                lines[fence_open_line - 1],
            )
        )

    # Verify Executive Card
    if not has_exec_card:
        violations.append(
            make_violation(
                report_path,
                1,
                "MISSING_EXEC_CARD",
                "缺少首屏『首屏复核速览卡（Executive Quick-Reference Card）』区块",
            )
        )

    # Verify 13 H2 sections (## 0. through ## 12.)
    for sec_num in range(13):
        if sec_num not in h2_found:
            violations.append(
                make_violation(
                    report_path,
                    1,
                    "MISSING_H2_SECTION",
                    f"缺少必选一级章节 '## {sec_num}.'（必须完整保留 ## 0. 至 ## 12. 全部 13 个章节，且不可包裹在代码块内）",
                )
            )

    # Verify H2 ascending order
    prev_sec = -1
    for sec_num, line_no in h2_sequence:
        if sec_num < prev_sec:
            violations.append(
                make_violation(
                    report_path,
                    line_no,
                    "OUT_OF_ORDER_H2_SECTION",
                    f"一级章节顺序错乱：'## {sec_num}.' 出现在 '## {prev_sec}.' 之后",
                    lines[line_no - 1],
                )
            )
        prev_sec = max(prev_sec, sec_num)

    # Verify mandatory subsections
    for sub_key, _, sub_desc in REQUIRED_SUBSECTIONS:
        if legacy_v1 and sub_key == "0.0":
            continue
        if sub_key not in sub_found:
            violations.append(
                make_violation(
                    report_path,
                    1,
                    "MISSING_SUBSECTION",
                    f"缺少必选关键子章节 '{sub_desc}'（编号 {sub_key}）",
                )
            )

    return violations, "\n".join(non_fenced_lines)


def _load_custom_restricted_re(rules_path: Path | None) -> re.Pattern[str] | None:
    if not rules_path or not rules_path.exists():
        return None
    try:
        data = json.loads(rules_path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    terms: list[Any] = []
    for src_d in (
        data.get("params") if isinstance(data.get("params"), dict) else {},
        data.get("v2_config") if isinstance(data.get("v2_config"), dict) else {},
        data,
    ):
        rt = src_d.get("restricted_terms")
        if isinstance(rt, list):
            terms.extend(rt)
    parts: list[str] = []
    for t in terms:
        s = str(t or "").strip()
        if s:
            esc = re.escape(s).replace(r"\ ", r"\s+")
            parts.append(rf"\b{esc}\b")
    if not parts:
        return None
    return re.compile("|".join(parts), re.IGNORECASE)


def _load_enabled_keywords_for_negative_guard(
    keywords_tsv: Path | None,
) -> tuple[dict[str, list[tuple[str, str]]], list[tuple[str, str, str]]]:
    """BUGFIX-1: Load enabled keywords from keywords.tsv keyed by campaign_low -> [(match_low, text)],
    plus enabled non-exact (broad/phrase) keywords [(campaign, match_low, text)] for ALL_NON_EXACT checks.
    """
    by_camp: dict[str, list[tuple[str, str]]] = {}
    non_exact: list[tuple[str, str, str]] = []
    if not keywords_tsv or not keywords_tsv.exists():
        return by_camp, non_exact
    try:
        with keywords_tsv.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh, delimiter="\t")
            for row in reader:
                state = str(row.get("state") or "").strip().lower()
                if state != "enabled":
                    continue
                camp = str(row.get("campaign") or "").strip()
                mt = str(row.get("match") or row.get("match_type") or "").strip().lower()
                txt = v2p.strip_invisible_unicode(row.get("text") or row.get("keyword") or "").strip()
                if not camp or not txt:
                    continue
                by_camp.setdefault(camp.lower(), []).append((mt, txt))
                if mt in ("broad", "phrase"):
                    non_exact.append((camp, mt, txt))
    except Exception:
        return {}, []
    return by_camp, non_exact


def validate_goal_card_00(report_path: Path, non_fenced_text: str) -> list[dict[str, Any]]:
    """BUGFIX-18 (CE-14): Check ### 0.0 stage target card contains non-empty sales floor and profit target.
    Emits advisory warnings by default (100% backward-compatible with existing reports) or hard violations
    when `--strict-goal-card` is enabled.
    """
    issues: list[dict[str, Any]] = []
    m_start = re.search(r"^###\s+0\.0\b[^\n]*$", non_fenced_text, re.M)
    if not m_start:
        return issues
    rest = non_fenced_text[m_start.end():]
    m_next = re.search(r"^##(?:#)?\s+\d+(?:\.\d+)?\b", rest, re.M)
    sec_text = rest[: m_next.start()] if m_next else rest[:4000]
    sec_line = non_fenced_text[: m_start.start()].count("\n") + 1

    has_sales_floor = bool(
        re.search(r"(?:地板|熔断|sales_floor|circuit_breaker|销额下限|日均销额下限)", sec_text, re.I)
        and re.search(r"(?:\$|USD|¥)\s*-?\d", sec_text, re.I)
    )
    has_profit_target = bool(
        re.search(r"(?:贡献毛利目标|利润目标|毛利目标|日均毛利|gp_target|contribution_profit_target)", sec_text, re.I)
        and re.search(r"(?:\$|USD|¥|￥)\s*-?\d|[+-]\s*`?\$?\d", sec_text, re.I)
    )
    if not has_sales_floor:
        issues.append(
            make_violation(
                report_path,
                sec_line,
                "GOAL_CARD_MISSING_SALES_FLOOR",
                "### 0.0 阶段目标卡缺少非空日均销额熔断地板（应从 macro_scorecard.json / summary.txt 回填 circuit_breaker_daily_sales_floor）",
                "### 0.0",
            )
        )
    if not has_profit_target:
        issues.append(
            make_violation(
                report_path,
                sec_line,
                "GOAL_CARD_MISSING_PROFIT_TARGET",
                "### 0.0 阶段目标卡缺少非空日均贡献毛利目标（应从 macro_scorecard.json / summary.txt 回填 expected_daily_contribution_profit_target）",
                "### 0.0",
            )
        )
    return issues


def _load_pure_indirect_halo_terms(
    analysis_dir: Path | None,
    keywords_tsv: Path | None = None,
) -> dict[str, str]:
    """Return {entity_low: evidence_str} for search terms proven to have 0 direct orders
    (pure SP indirect brand halo or SB/SBV cross-SKU halo suspect) across the portfolio."""
    if analysis_dir is None or not analysis_dir.exists():
        return {}
    kw_direct_pos: set[str] = set()
    kw_p = keywords_tsv if (keywords_tsv and keywords_tsv.exists()) else (analysis_dir / "keywords.tsv")
    if kw_p.exists():
        try:
            with kw_p.open("r", encoding="utf-8", errors="replace", newline="") as fk:
                for row in csv.DictReader(fk, delimiter="\t"):
                    kt = v2p.strip_invisible_unicode(row.get("keyword") or row.get("keyword_text") or row.get("text") or "").strip().lower()
                    if not kt:
                        continue
                    try:
                        d_ord = int(float(row.get("direct_ord") or row.get("direct_orders") or 0))
                    except Exception:
                        d_ord = 0
                    if d_ord >= 1:
                        kw_direct_pos.add(kt)
        except Exception:
            pass

    st_tsv = analysis_dir / "search_terms.tsv"
    sp_dir_by_q: dict[str, int] = {}
    sp_ind_by_q: dict[str, int] = {}
    halo_flag_by_q: dict[str, str] = {}
    loaded_from_tsv = False
    if st_tsv.exists():
        try:
            with st_tsv.open("r", encoding="utf-8", errors="replace", newline="") as fs:
                reader = csv.DictReader(fs, delimiter="\t")
                fnames = set(reader.fieldnames or [])
                if {"direct_ord", "indirect_ord", "attribution_flag"}.issubset(fnames):
                    loaded_from_tsv = True
                    for row in reader:
                        q = v2p.strip_invisible_unicode(row.get("query") or "").strip().lower()
                        if not q:
                            continue
                        try:
                            d_o = int(float(row.get("direct_ord") or 0))
                            i_o = int(float(row.get("indirect_ord") or 0))
                        except Exception:
                            d_o, i_o = 0, 0
                        sp_dir_by_q[q] = sp_dir_by_q.get(q, 0) + d_o
                        sp_ind_by_q[q] = sp_ind_by_q.get(q, 0) + i_o
                        aflag = str(row.get("attribution_flag") or "").strip().upper()
                        if aflag in ("PURE_INDIRECT_SP_HALO", "SB_CROSS_SKU_HALO_SUSPECT"):
                            halo_flag_by_q[q] = aflag
        except Exception:
            pass

    # Fallback to raw parent search_terms.json if search_terms.tsv is legacy 17-column
    if not loaded_from_tsv:
        raw_st = analysis_dir.parent / "search_terms.json"
        if raw_st.exists():
            try:
                raw_obj = json.loads(raw_st.read_text(encoding="utf-8", errors="replace"))
                rows = raw_obj if isinstance(raw_obj, list) else (
                    (raw_obj.get("data") or {}).get("list") if isinstance(raw_obj, dict) and isinstance(raw_obj.get("data"), dict)
                    else (raw_obj.get("list") if isinstance(raw_obj, dict) else [])
                ) or []
                for r in rows:
                    if not isinstance(r, dict):
                        continue
                    q = v2p.strip_invisible_unicode(r.get("query") or "").strip().lower()
                    if not q:
                        continue
                    st_t = str(r.get("sponsored_type") or "").strip().lower()
                    if st_t in ("sb", "sbv", "hsa", "sd"):
                        continue
                    try:
                        d_o = int(float(r.get("direct_orders") or 0))
                        i_o = int(float(r.get("indirect_orders") or 0))
                    except Exception:
                        d_o, i_o = 0, 0
                    sp_dir_by_q[q] = sp_dir_by_q.get(q, 0) + d_o
                    sp_ind_by_q[q] = sp_ind_by_q.get(q, 0) + i_o
            except Exception:
                pass

    blocked: dict[str, str] = {}
    all_qs = set(sp_dir_by_q.keys()) | set(sp_ind_by_q.keys()) | set(halo_flag_by_q.keys())
    for q in all_qs:
        if q in kw_direct_pos or sp_dir_by_q.get(q, 0) >= 1:
            continue
        ind_o = sp_ind_by_q.get(q, 0)
        af = halo_flag_by_q.get(q, "")
        if ind_o >= 1:
            blocked[q] = f"SP direct_orders=0 / indirect_orders={ind_o}（100%纯间接品牌光环单）"
        elif af == "SB_CROSS_SKU_HALO_SUSPECT":
            blocked[q] = "SB/SBV跨品光环疑似（本品0直接单且客单价/SP交叉核验异常）"
    return blocked


def validate_bulk_tsv(
    bulk_path: Path,
    rules_path: Path | None = None,
    keywords_tsv: Path | None = None,
    analysis_dir: Path | None = None,
    legacy_v1: bool = False,
) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    raw_lines = bulk_path.read_text(encoding="utf-8", errors="replace").splitlines()
    if not raw_lines:
        violations.append(
            make_violation(bulk_path, 1, "BULK_EMPTY", "bulk_adjustments.tsv 文件为空")
        )
        return violations

    header_cols = raw_lines[0].split("\t")
    if header_cols != EXPECTED_BULK_HEADER:
        violations.append(
            make_violation(
                bulk_path,
                1,
                "BULK_HEADER_INVALID",
                f"表头必须严格为 7 列 {EXPECTED_BULK_HEADER}，实际为 {len(header_cols)} 列: {header_cols}",
                raw_lines[0],
            )
        )

    custom_restricted_re = _load_custom_restricted_re(rules_path)
    enabled_kws_by_camp, enabled_non_exact_kws = _load_enabled_keywords_for_negative_guard(keywords_tsv)
    pure_indirect_halo_map = {} if legacy_v1 else _load_pure_indirect_halo_terms(analysis_dir, keywords_tsv=keywords_tsv)
    seen_exact_action_keys: dict[tuple[str, str, str, str], int] = {}
    seen_entity_keys: dict[tuple[str, str, str], tuple[int, str]] = {}
    camp_levers: dict[str, dict[str, tuple[int, str]]] = {}
    placement_camps_in_bulk: set[str] = set()
    paired_exempt_rows: list[tuple[int, str, str, str, str]] = []

    for idx, raw_line in enumerate(raw_lines[1:], 2):
        if not raw_line.strip():
            continue
        cols = raw_line.split("\t")
        if len(cols) != 7:
            violations.append(
                make_violation(
                    bulk_path,
                    idx,
                    "BULK_COLUMN_COUNT",
                    f"严格要求 7 列（无内嵌制表符），当前行实测为 {len(cols)} 列",
                    raw_line,
                )
            )
            continue

        action_type, campaign, target_entity, match_type, current_value, recommended_value, reason = [
            c.strip() for c in cols
        ]

        # Non-empty core columns
        for col_name, col_val in (
            ("action_type", action_type),
            ("campaign", campaign),
            ("target_entity", target_entity),
            ("match_type", match_type),
            ("recommended_value", recommended_value),
        ):
            if not col_val:
                violations.append(
                    make_violation(
                        bulk_path,
                        idx,
                        "BULK_EMPTY_FIELD",
                        f"必填列 '{col_name}' 不能为空",
                        raw_line,
                    )
                )

        # Sentinel check in bulk TSV
        for m_sen in SENTINEL_RE.finditer(raw_line):
            violations.append(
                make_violation(
                    bulk_path,
                    idx,
                    "BULK_SENTINEL_LEAK",
                    f"批量表中存在未清洗的极值哨兵 '{m_sen.group(0)}'",
                    raw_line,
                )
            )

        # Pure USD numeric check for bid/budget actions
        is_bid_or_budget_action = (
            action_type in PURE_USD_ACTIONS
            or (
                action_type not in NON_USD_ACTIONS
                and match_type not in ("schedule", "placement", "strategy", "campaign", "negativeExact", "negativePhrase")
                and any(
                    kw in action_type
                    for kw in ("Bid", "Budget", "Throttle", "Elevate", "Boost", "Harvest", "Probe")
                )
            )
        )
        if is_bid_or_budget_action:
            m_usd = PURE_USD_RE.match(recommended_value)
            if not m_usd:
                violations.append(
                    make_violation(
                        bulk_path,
                        idx,
                        "BULK_NON_NUMERIC_USD",
                        f"竞价/预算类动作 '{action_type}' 的 recommended_value 必须为纯美元绝对数值（如 $0.44），严禁文本占位符: '{recommended_value}'",
                        raw_line,
                    )
                )
            elif float(m_usd.group(1)) <= 0:
                violations.append(
                    make_violation(
                        bulk_path,
                        idx,
                        "BULK_NON_POSITIVE_USD",
                        f"竞价/预算类动作 '{action_type}' 的 recommended_value 必须大于 $0.00，实际为 '{recommended_value}'",
                        raw_line,
                    )
                )
        elif action_type in ("Unpause_Keyword", "Unpause_Target") and "bid=" in recommended_value.lower():
            if not re.match(r"^state=enabled\s*\(bid=\$\d+(?:\.\d{1,2})?\)$", recommended_value):
                violations.append(
                    make_violation(
                        bulk_path,
                        idx,
                        "BULK_INVALID_UNPAUSE_VALUE",
                        f"复活类动作 '{action_type}' 的 recommended_value 格式不规范: '{recommended_value}'",
                        raw_line,
                    )
                )

        # Duplicate / conflict check
        norm_camp = campaign.lower()
        norm_mt = match_type.lower()
        norm_ent = target_entity.lower()
        norm_act = action_type.lower()

        exact_key = (norm_camp, norm_mt, norm_ent, norm_act)
        if exact_key in seen_exact_action_keys:
            prev_ln = seen_exact_action_keys[exact_key]
            violations.append(
                make_violation(
                    bulk_path,
                    idx,
                    "BULK_DUPLICATE_ACTION",
                    f"与第 {prev_ln} 行存在重复的 (campaign, match_type, target_entity, action_type) 记录: ({campaign}, {match_type}, {target_entity}, {action_type})",
                    raw_line,
                )
            )
        else:
            seen_exact_action_keys[exact_key] = idx

        entity_key = (norm_camp, norm_mt, norm_ent)
        if entity_key in seen_entity_keys:
            prev_ln, prev_act = seen_entity_keys[entity_key]
            if prev_act.lower() != norm_act:
                violations.append(
                    make_violation(
                        bulk_path,
                        idx,
                        "BULK_ENTITY_CONFLICT",
                        f"同一 (campaign, match_type, target_entity) 与第 {prev_ln} 行动作 '{prev_act}' 发生冲突（当前动作 '{action_type}'）",
                        raw_line,
                    )
                )
        else:
            seen_entity_keys[entity_key] = (idx, action_type)

        # BUGFIX-1 Hard Quality Gate: Negative_Exact / Negative_Phrase MUST NOT self-block an active enabled keyword
        # in the same campaign via Amazon singular/plural/punctuation close-variant equivalence!
        if action_type == "Negative_Exact" and enabled_kws_by_camp:
            same_camp_kws = enabled_kws_by_camp.get(norm_camp, [])
            for kw_mt, kw_txt in same_camp_kws:
                if v2p.is_exact_close_variant_collision(target_entity, kw_txt):
                    violations.append(
                        make_violation(
                            bulk_path,
                            idx,
                            "BULK_NEGATIVE_BLOCKS_ACTIVE_KEYWORD",
                            f"活动 '{campaign}' 中 Negative_Exact '{target_entity}' 与同活动启用关键词 '{kw_txt}' [{kw_mt}] 构成单复数/标点近义等价自锁（亚马逊 Exact 与 Negative Exact 对单复数视为同一词组，添加后将导致在投词曝光归零）",
                            raw_line,
                        )
                    )
                    break
        elif action_type == "Negative_Phrase" and (enabled_non_exact_kws or enabled_kws_by_camp):
            is_prohib_np = bool(PROHIBITED_TERMS_RE.search(target_entity) or (custom_restricted_re and custom_restricted_re.search(target_entity)))
            if not is_prohib_np:
                if norm_camp == "all_non_exact":
                    for kw_c, kw_mt, kw_txt in enabled_non_exact_kws:
                        if v2p.is_phrase_negative_blocking_kw(target_entity, kw_txt):
                            violations.append(
                                make_violation(
                                    bulk_path,
                                    idx,
                                    "BULK_NEGATIVE_BLOCKS_ACTIVE_KEYWORD",
                                    f"ALL_NON_EXACT 词组否定 Negative_Phrase '{target_entity}' 命中启用非精准活动 '{kw_c}' 在投关键词 '{kw_txt}' [{kw_mt}] 的词干/单复数，将误杀在投词流量",
                                    raw_line,
                                )
                            )
                            break
                else:
                    for kw_mt, kw_txt in enabled_kws_by_camp.get(norm_camp, []):
                        if v2p.is_phrase_negative_blocking_kw(target_entity, kw_txt):
                            violations.append(
                                make_violation(
                                    bulk_path,
                                    idx,
                                    "BULK_NEGATIVE_BLOCKS_ACTIVE_KEYWORD",
                                    f"活动 '{campaign}' 词组否定 Negative_Phrase '{target_entity}' 命中同活动启用关键词 '{kw_txt}' [{kw_mt}] 的词干/单复数，将误杀在投词流量",
                                    raw_line,
                                )
                            )
                            break

        # Pure-indirect brand-halo / SBV cross-SKU harvest guard (v2.2.7)
        if pure_indirect_halo_map and action_type in ("Harvest_To_Exact", "Converge_Harvest_To_Exact", "Harvest_ASIN", "Unpause_Keyword"):
            halo_ev = pure_indirect_halo_map.get(v2p.strip_invisible_unicode(norm_ent).strip())
            if halo_ev:
                violations.append(
                    make_violation(
                        bulk_path,
                        idx,
                        "BULK_HARVEST_PURE_INDIRECT_HALO",
                        f"严禁将纯间接品牌光环/跨品疑似词 '{target_entity}' 通过 {action_type} 收割或复活进精准仓 '{campaign}'（底层归因：{halo_ev}）",
                        raw_line,
                    )
                )

        # Contraband / prohibited term firewall on positive actions (default + custom rules.json restricted_terms)
        if POSITIVE_ACTION_RE.search(action_type):
            m_prohib = PROHIBITED_TERMS_RE.search(target_entity)
            if m_prohib:
                violations.append(
                    make_violation(
                        bulk_path,
                        idx,
                        "BULK_PROHIBITED_POSITIVE_TERM",
                        f"正向推荐动作 '{action_type}' 严禁包含违禁词 '{m_prohib.group(0)}' (target_entity='{target_entity}')",
                        raw_line,
                    )
                )
            elif custom_restricted_re:
                m_cust = custom_restricted_re.search(target_entity)
                if m_cust:
                    violations.append(
                        make_violation(
                            bulk_path,
                            idx,
                            "BULK_PROHIBITED_POSITIVE_TERM",
                            f"正向推荐动作 '{action_type}' 命中 rules.json 自定义敏感词 '{m_cust.group(0)}' (target_entity='{target_entity}')",
                            raw_line,
                        )
                    )

        # v2 Single-Lever Discipline check per campaign
        if norm_camp not in ("all_non_exact", "portfolio/all_active_sp"):
            lv_cls = LEVER_CLASS_MAP.get(action_type)
            if lv_cls:
                prev_map = camp_levers.setdefault(norm_camp, {})
                for other_lv, (other_ln, other_act) in prev_map.items():
                    if other_lv != lv_cls:
                        violations.append(
                            make_violation(
                                bulk_path,
                                idx,
                                "BULK_SINGLE_LEVER_CONFLICT",
                                f"活动 '{campaign}' 违反单杠杆原则：第 {other_ln} 行已动 {other_lv} ({other_act})，第 {idx} 行又动 {lv_cls} ({action_type})",
                                raw_line,
                            )
                        )
                prev_map.setdefault(lv_cls, (idx, action_type))

        # Track placement campaigns (specifically TOS decreases!) & paired E3/E4 rows for orphan integrity validation
        if action_type in PLACEMENT_STEP_ACTIONS:
            cur_slots_chk = {m.group(1).upper(): int(m.group(2)) for m in PLACEMENT_SLOT_RE.finditer(current_value)}
            rec_slots_chk = {m.group(1).upper(): int(m.group(2)) for m in PLACEMENT_SLOT_RE.finditer(recommended_value)}
            tos_was_cut = (
                "TOS" in cur_slots_chk and "TOS" in rec_slots_chk and rec_slots_chk["TOS"] < cur_slots_chk["TOS"]
            )
            any_slot_cut = any(
                sk in cur_slots_chk and rec_slots_chk[sk] < cur_slots_chk[sk]
                for sk in rec_slots_chk
            )
            if tos_was_cut or (not cur_slots_chk and action_type == "Emergency_Placement_Throttle"):
                placement_camps_in_bulk.add(norm_camp)
            elif any_slot_cut and action_type == "Placement_TOS_PP_ROS":
                # Auto/Broad E4 anti-drift can also trigger when PP/ROS/TOS is reduced on that campaign
                placement_camps_in_bulk.add(f"ANYCUT::{norm_camp}")
        elif action_type == "Compensated_Base_Bid_Floor":
            paired_exempt_rows.append((idx, norm_camp, campaign, action_type, raw_line))
        elif action_type == "Anti_Drift_Base_Bid_Throttle":
            if "站外" not in reason and "OFF AMAZON" not in reason.upper():
                paired_exempt_rows.append((idx, norm_camp, campaign, action_type, raw_line))

        # v2 Placement step-size cap check (down effective drop <= 30% [mult >= 0.69], up <= +30pp)
        if action_type in PLACEMENT_STEP_ACTIONS:
            cur_slots = {m.group(1).upper(): int(m.group(2)) for m in PLACEMENT_SLOT_RE.finditer(current_value)}
            rec_slots = {m.group(1).upper(): int(m.group(2)) for m in PLACEMENT_SLOT_RE.finditer(recommended_value)}
            for slot_k, rec_v in rec_slots.items():
                if slot_k not in cur_slots:
                    continue
                cur_v = cur_slots[slot_k]
                if rec_v < cur_v and (cur_v - rec_v) > 5:
                    eff_ratio = (100.0 + rec_v) / (100.0 + cur_v)
                    if eff_ratio < 0.685:
                        violations.append(
                            make_violation(
                                bulk_path,
                                idx,
                                "BULK_PLACEMENT_STEP_EXCEEDED",
                                f"广告位溢价单期下调超步长上限 ({slot_k}: {cur_v}% → {rec_v}%，有效系数比 {eff_ratio:.2f} < 0.70，单期降幅超30%)",
                                raw_line,
                            )
                        )
                elif rec_v > cur_v and (rec_v - cur_v) > 30:
                    violations.append(
                        make_violation(
                            bulk_path,
                            idx,
                            "BULK_PLACEMENT_STEP_EXCEEDED",
                            f"广告位溢价单期上调超步长上限 ({slot_k}: {cur_v}% → {rec_v}%，+{rec_v - cur_v}pp > +30pp)",
                            raw_line,
                        )
                    )

    # Post-pass: verify paired E3/E4 exceptions actually have a qualifying placement reduction on the same campaign
    for idx_ex, nc_ex, c_ex, act_ex, raw_ex in paired_exempt_rows:
        has_valid_pair = (
            nc_ex in placement_camps_in_bulk
            or (act_ex == "Anti_Drift_Base_Bid_Throttle" and f"ANYCUT::{nc_ex}" in placement_camps_in_bulk)
        )
        if not has_valid_pair:
            violations.append(
                make_violation(
                    bulk_path,
                    idx_ex,
                    "BULK_ORPHAN_EXEMPT_ACTION",
                    f"活动 '{c_ex}' 出现孤立的配套例外动作 '{act_ex}'，但本批量表中并无该活动的展位溢价下调动作（严禁未降TOS却单独执行托底提价或E4联动降价）",
                    raw_ex,
                )
            )

    return violations


HOUR_RANGE_RE = re.compile(r"(?<!\d)(\d{1,2}):00\s*[-–~至]\s*(\d{1,2}):(59|00)(?!\d)")
SINGLE_HOUR_RE = re.compile(r"(?<!\d)(\d{1,2}):00(?!\d)")
DAYPARTING_THROTTLE_LINE_RE = re.compile(
    r"(?:Dayparting_Throttle|Bleeding\s+Hours|Bid\s+Throttle|夜间限流|低谷限流|凌晨限流|分时限流|分时降权|降权控费|限流模板|低谷降权|低谷压低|压低凌晨|夜间低谷|限流|降权)",
    re.IGNORECASE,
)
DAYPARTING_PEAK_CONTEXT_RE = re.compile(
    r"(?:高峰|晚峰|早峰|黄金|加码|提价|溢价|断流|OOB|早竭|续航|放量|爆发|Peak|Boost|Budget_Pacing)",
    re.IGNORECASE,
)
DAYPARTING_CONTRAST_EXEMPT_RE = re.compile(
    r"(?:严禁|禁止|不得|不要|不可|不能|切勿|勿|而非|而不是|并非|旧模板|旧区间|原区间|已转好|明显转好|恢复基准|过渡时段|过渡段|概念分区|示例|仅作参考|非流血|误伤|视情况|如后续|若后续|备选|观察后)"
)
CLAUSE_DELIM_RE = re.compile(r"[。；;|，,\n]")
LEGACY_TEMPLATE_KEEP_RE = re.compile(
    r"(?:维持|沿用|保留|保持)(?:原|原有|现有)?分时模板|(?:维持|沿用)(?:原|原有)模板"
)
LEGACY_TEMPLATE_NEGATION_RE = re.compile(r"(?:严禁|禁止|不得|不要|不可|不能|切勿|勿|而非|而不是|并非|打破)")


def _parse_hour_window_expr(text: str) -> set[int]:
    """Extract set of hour integers (0..23) from range expressions ('00:00-01:59', '22:00-01:59', '00:00-05:00') or single hours ('00:00')."""
    hours: set[int] = set()
    if not text:
        return hours
    consumed_spans: list[tuple[int, int]] = []
    for m in HOUR_RANGE_RE.finditer(text):
        h1 = int(m.group(1))
        h2 = int(m.group(2))
        m2 = m.group(3)
        if not (0 <= h1 <= 23 and 0 <= h2 <= 24):
            continue
        if h2 == 24 and m2 != "00":
            continue
        consumed_spans.append((m.start(), m.end()))
        if m2 == "59":
            if h1 <= h2:
                hours.update(range(h1, h2 + 1))
            else:
                hours.update(range(h1, 24))
                hours.update(range(0, h2 + 1))
        else:
            if h2 == 24:
                hours.update(range(h1, 24))
            elif h1 < h2:
                hours.update(range(h1, h2))
            elif h1 == h2:
                hours.add(h1)
            else:
                hours.update(range(h1, 24))
                hours.update(range(0, h2))

    # Mask consumed spans before scanning standalone HH:00 tokens
    chars = list(text)
    for s_idx, e_idx in consumed_spans:
        for pos in range(s_idx, e_idx):
            chars[pos] = " "
    rem = "".join(chars)
    for m in SINGLE_HOUR_RE.finditer(rem):
        h = int(m.group(1))
        if 0 <= h <= 23:
            hours.add(h)
    return hours


def _format_hour_ranges_val(hours: set[int] | list[int]) -> str:
    uniq = sorted({int(h) for h in (hours or []) if 0 <= int(h) <= 23})
    if not uniq:
        return ""
    ranges: list[str] = []
    start = prev = uniq[0]
    for h in uniq[1:]:
        if h == prev + 1:
            prev = h
        else:
            ranges.append(f"{start:02d}:00-{prev:02d}:59")
            start = prev = h
    ranges.append(f"{start:02d}:00-{prev:02d}:59")
    return ", ".join(ranges)


def _load_dayparting_analysis_truth(analysis_dir: Path | None) -> dict[str, Any] | None:
    if not analysis_dir:
        return None
    dp_path = analysis_dir / "dayparting_analysis.tsv"
    if not dp_path.exists():
        return None
    truth: dict[str, Any] = {
        "path": dp_path,
        "all_hours": set(),
        "bleed_class_hours": set(),
        "peak_class_hours": set(),
        "steady_class_hours": set(),
        "actionable_bleed_hours": set(),
        "actionable_boost_hours": set(),
        "actionable_pacing_hours": set(),
        "gate_skipped": False,
        "is_legacy_unreconciled": False,
    }
    try:
        with dp_path.open("r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.DictReader(f, delimiter="\t")
            for row in reader:
                hw = str(row.get("hour_window") or "").strip()
                cls = str(row.get("classification") or "").strip().upper()
                rec = str(row.get("recommendation") or "").strip()
                rec_low = rec.lower()
                hrs = _parse_hour_window_expr(hw)
                if not hrs:
                    continue
                truth["all_hours"].update(hrs)
                if "+15%~+25%" in rec or "-20%~-30%" in rec:
                    truth["is_legacy_unreconciled"] = True
                if "skip dayparting" in rec_low:
                    truth["gate_skipped"] = True
                if cls == "BLEEDING_OFFPEAK_HOUR":
                    truth["bleed_class_hours"].update(hrs)
                    if "throttle" in rec_low and "skip" not in rec_low and "paused" not in rec_low:
                        truth["actionable_bleed_hours"].update(hrs)
                elif cls == "PEAK_GOLDEN_HOUR":
                    truth["peak_class_hours"].update(hrs)
                    if ("neutral hold" in rec_low or "+0%" in rec_low or "pacing" in rec_low) and "skip" not in rec_low:
                        truth["actionable_pacing_hours"].update(hrs)
                    elif ("+15%" in rec_low or "boost" in rec_low) and "skip" not in rec_low and "frozen" not in rec_low:
                        truth["actionable_boost_hours"].update(hrs)
                elif cls == "STEADY_TRANSITION_HOUR":
                    truth["steady_class_hours"].update(hrs)
    except Exception:
        return None
    return truth if truth["all_hours"] else None


def validate_dayparting_consistency(
    report_path: Path | None,
    non_fenced_report_text: str,
    bulk_path: Path | None,
    analysis_dir: Path | None,
    *,
    legacy_v1: bool = False,
) -> list[dict[str, Any]]:
    """Enforce single-source-of-truth dayparting consistency across dayparting_analysis.tsv, bulk_adjustments.tsv, and report."""
    violations: list[dict[str, Any]] = []
    dp_truth = _load_dayparting_analysis_truth(analysis_dir)

    bulk_throttle_rows: list[tuple[int, str, set[int], str, str]] = []
    bulk_boost_rows: list[tuple[int, str, set[int], str, str]] = []
    bulk_pacing_rows: list[tuple[int, str, set[int], str, str]] = []

    if bulk_path and bulk_path.exists():
        raw_lines = bulk_path.read_text(encoding="utf-8", errors="replace").splitlines()
        for idx, raw_line in enumerate(raw_lines, 1):
            if idx == 1 or not raw_line.strip():
                continue
            cols = raw_line.split("\t")
            if len(cols) != 7:
                continue
            act, _camp, ent, _mt, _cur, rec, _rsn = [c.strip() for c in cols]
            if act not in ("Dayparting_Throttle", "Dayparting_Boost", "Dayparting_Budget_Pacing"):
                continue
            hrs = _parse_hour_window_expr(ent)
            entry = (idx, ent, hrs, rec, raw_line)
            if act == "Dayparting_Throttle":
                bulk_throttle_rows.append(entry)
            elif act == "Dayparting_Boost":
                bulk_boost_rows.append(entry)
            else:
                bulk_pacing_rows.append(entry)

    bulk_throttle_hrs = set().union(*(r[2] for r in bulk_throttle_rows)) if bulk_throttle_rows else set()
    bulk_boost_hrs = set().union(*(r[2] for r in bulk_boost_rows)) if bulk_boost_rows else set()
    bulk_pacing_hrs = set().union(*(r[2] for r in bulk_pacing_rows)) if bulk_pacing_rows else set()
    all_bulk_dp_rows = bulk_throttle_rows + bulk_boost_rows + bulk_pacing_rows

    # 1. Internal overlap conflicts inside bulk_adjustments.tsv
    if bulk_path and all_bulk_dp_rows:
        overlap_tb = bulk_throttle_hrs & (bulk_boost_hrs | bulk_pacing_hrs)
        if overlap_tb:
            violations.append(
                make_violation(
                    bulk_path,
                    bulk_throttle_rows[0][0],
                    "BULK_DAYPARTING_OVERLAP_CONFLICT",
                    f"批量表分时指令存在同小时互相矛盾：[{_format_hour_ranges_val(overlap_tb)}] 同时出现在降权 (Dayparting_Throttle) 与高峰加码/控节奏行中",
                    bulk_throttle_rows[0][4],
                )
            )
        overlap_bp = bulk_boost_hrs & bulk_pacing_hrs
        if overlap_bp:
            violations.append(
                make_violation(
                    bulk_path,
                    bulk_boost_rows[0][0],
                    "BULK_DAYPARTING_OVERLAP_CONFLICT",
                    f"批量表分时指令存在同小时互相矛盾：[{_format_hour_ranges_val(overlap_bp)}] 同时出现在加码 (Dayparting_Boost) 与平价续航 (Dayparting_Budget_Pacing) 中",
                    bulk_boost_rows[0][4],
                )
            )

    # 2. Cross-check bulk_adjustments.tsv against dayparting_analysis.tsv single source of truth
    if dp_truth and bulk_path and not legacy_v1:
        if dp_truth["gate_skipped"] and all_bulk_dp_rows:
            violations.append(
                make_violation(
                    bulk_path,
                    all_bulk_dp_rows[0][0],
                    "BULK_DAYPARTING_GATE_VIOLATION",
                    "dayparting_analysis.tsv 已标记未达 60 单分时样本门槛 (Skip dayparting)，但 bulk_adjustments.tsv 仍输出了分时调价行",
                    all_bulk_dp_rows[0][4],
                )
            )
        else:
            # Check throttle hours never swallow STEADY/PEAK hours (e.g., 00:00-05:59 when 02:00-05:59 are steady)
            extra_throttle = bulk_throttle_hrs - dp_truth["bleed_class_hours"]
            if extra_throttle and bulk_throttle_rows:
                violations.append(
                    make_violation(
                        bulk_path,
                        bulk_throttle_rows[0][0],
                        "BULK_DAYPARTING_VS_ANALYSIS_MISMATCH",
                        f"Dayparting_Throttle 限流区间 [{_format_hour_ranges_val(bulk_throttle_hrs)}] 包含 dayparting_analysis.tsv 中的非流血/已转好时段 [{_format_hour_ranges_val(extra_throttle)}]（实盘流血区间应为 [{_format_hour_ranges_val(dp_truth['actionable_bleed_hours'])}]）",
                        bulk_throttle_rows[0][4],
                    )
                )
            elif not dp_truth["is_legacy_unreconciled"] and bulk_throttle_hrs != dp_truth["actionable_bleed_hours"]:
                ln_t = bulk_throttle_rows[0][0] if bulk_throttle_rows else 1
                snip_t = bulk_throttle_rows[0][4] if bulk_throttle_rows else ""
                violations.append(
                    make_violation(
                        bulk_path,
                        ln_t,
                        "BULK_DAYPARTING_VS_ANALYSIS_MISMATCH",
                        f"Dayparting_Throttle 区间 [{_format_hour_ranges_val(bulk_throttle_hrs) or '无'}] 与 dayparting_analysis.tsv 实盘流血降权区间 [{_format_hour_ranges_val(dp_truth['actionable_bleed_hours']) or '无'}] 不一致",
                        snip_t,
                    )
                )

            extra_boost = bulk_boost_hrs - dp_truth["peak_class_hours"]
            if extra_boost and bulk_boost_rows:
                violations.append(
                    make_violation(
                        bulk_path,
                        bulk_boost_rows[0][0],
                        "BULK_DAYPARTING_VS_ANALYSIS_MISMATCH",
                        f"Dayparting_Boost 加码区间 [{_format_hour_ranges_val(bulk_boost_hrs)}] 包含非高峰时段 [{_format_hour_ranges_val(extra_boost)}]",
                        bulk_boost_rows[0][4],
                    )
                )
            elif not dp_truth["is_legacy_unreconciled"] and bulk_boost_hrs != dp_truth["actionable_boost_hours"]:
                ln_b = bulk_boost_rows[0][0] if bulk_boost_rows else 1
                snip_b = bulk_boost_rows[0][4] if bulk_boost_rows else ""
                violations.append(
                    make_violation(
                        bulk_path,
                        ln_b,
                        "BULK_DAYPARTING_VS_ANALYSIS_MISMATCH",
                        f"Dayparting_Boost 区间 [{_format_hour_ranges_val(bulk_boost_hrs) or '无'}] 与 dayparting_analysis.tsv 实盘加码区间 [{_format_hour_ranges_val(dp_truth['actionable_boost_hours']) or '无'}] 不一致",
                        snip_b,
                    )
                )

            extra_pacing = bulk_pacing_hrs - dp_truth["peak_class_hours"]
            if extra_pacing and bulk_pacing_rows:
                violations.append(
                    make_violation(
                        bulk_path,
                        bulk_pacing_rows[0][0],
                        "BULK_DAYPARTING_VS_ANALYSIS_MISMATCH",
                        f"Dayparting_Budget_Pacing 控节奏区间 [{_format_hour_ranges_val(bulk_pacing_hrs)}] 包含非高峰时段 [{_format_hour_ranges_val(extra_pacing)}]",
                        bulk_pacing_rows[0][4],
                    )
                )
            elif not dp_truth["is_legacy_unreconciled"] and bulk_pacing_hrs != dp_truth["actionable_pacing_hours"]:
                ln_p = bulk_pacing_rows[0][0] if bulk_pacing_rows else 1
                snip_p = bulk_pacing_rows[0][4] if bulk_pacing_rows else ""
                violations.append(
                    make_violation(
                        bulk_path,
                        ln_p,
                        "BULK_DAYPARTING_VS_ANALYSIS_MISMATCH",
                        f"Dayparting_Budget_Pacing 区间 [{_format_hour_ranges_val(bulk_pacing_hrs) or '无'}] 与 dayparting_analysis.tsv 实盘早竭防御区间 [{_format_hour_ranges_val(dp_truth['actionable_pacing_hours']) or '无'}] 不一致",
                        snip_p,
                    )
                )

    # 3. Cross-check Markdown report text against canonical bulk/analysis dayparting windows
    if report_path and report_path.exists() and not legacy_v1:
        expected_bleed_hrs = (
            dp_truth["actionable_bleed_hours"]
            if (dp_truth and not dp_truth["is_legacy_unreconciled"])
            else bulk_throttle_hrs
        )

        # 3a. Verify canonical closed HH:00-HH:59 windows from bulk_adjustments.tsv appear in report text
        for act_label, rows_grp in (
            ("Dayparting_Throttle", bulk_throttle_rows),
            ("Dayparting_Boost", bulk_boost_rows),
            ("Dayparting_Budget_Pacing", bulk_pacing_rows),
        ):
            for _ln, ent, _hrs, _rec, raw_ln in rows_grp:
                for m_win in re.finditer(r"(\d{2}:00)-(\d{2}:59)", ent):
                    w_start, w_end = m_win.group(1), m_win.group(2)
                    win_pat = re.compile(rf"{re.escape(w_start)}\s*[-–~至]\s*{re.escape(w_end)}")
                    if not win_pat.search(non_fenced_report_text):
                        violations.append(
                            make_violation(
                                report_path,
                                1,
                                "REPORT_MISSING_DAYPARTING_WINDOW",
                                f"批量表 {act_label} 的实盘标准时段 '{w_start}-{w_end}' 未出现在报告正文中（请统一使用精确到 :59 的闭区间并与批量表 100% 一致）",
                                raw_ln,
                            )
                        )

        # 3b. Scan non-fenced report lines for unverified "维持原模板" or conflicting multi-hour throttle ranges
        if expected_bleed_hrs or all_bulk_dp_rows:
            rep_lines = report_path.read_text(encoding="utf-8", errors="replace").splitlines()
            in_fence = False
            fence_char = ""
            fence_len = 0
            for idx_r, raw_r in enumerate(rep_lines, 1):
                m_f = FENCE_OPEN_RE.match(raw_r)
                if m_f:
                    mk = m_f.group(1)
                    rest_f = m_f.group(2).strip()
                    if not in_fence:
                        in_fence = True
                        fence_char = mk[0]
                        fence_len = len(mk)
                    elif mk[0] == fence_char and len(mk) >= fence_len and not rest_f:
                        in_fence = False
                        fence_char = ""
                        fence_len = 0
                    continue
                if in_fence:
                    continue

                # Block uncritical "维持原模板 / 沿用原分时模板" when active dayparting throttle exists
                if expected_bleed_hrs and LEGACY_TEMPLATE_KEEP_RE.search(raw_r) and not LEGACY_TEMPLATE_NEGATION_RE.search(raw_r):
                    violations.append(
                        make_violation(
                            report_path,
                            idx_r,
                            "REPORT_UNVERIFIED_LEGACY_TEMPLATE_KEEP",
                            f"检测到笼统“维持/沿用原模板”表述（领星接口仅返回模板名、不含内部小时细则，严禁脱离 24h 实盘数据直接维持原模板，须要求后台按实盘区间 [{_format_hour_ranges_val(expected_bleed_hrs)}] 核对收敛）",
                            raw_r,
                        )
                    )

                # Block multi-hour throttle directives that swallow non-bleeding/recovered hours (e.g. 00:00-05:59 vs 00:00-01:59)
                if expected_bleed_hrs and DAYPARTING_THROTTLE_LINE_RE.search(raw_r):
                    is_explicit_throttle_row = bool(
                        re.search(r"(?:Dayparting_Throttle|Bleeding\s+Hours|Bid\s+Throttle)", raw_r, re.IGNORECASE)
                    )
                    for m_hr in HOUR_RANGE_RE.finditer(raw_r):
                        rng_txt = m_hr.group(0)
                        r_hrs = _parse_hour_window_expr(rng_txt)
                        if len(r_hrs) <= 1:
                            continue
                        # Inspect immediate clause around the matched time range to avoid blaming peak/OOB mentions on the same line
                        c_start = 0
                        for m_d in CLAUSE_DELIM_RE.finditer(raw_r, 0, m_hr.start()):
                            c_start = m_d.end()
                        m_d_end = CLAUSE_DELIM_RE.search(raw_r, m_hr.end())
                        c_end = m_d_end.start() if m_d_end else len(raw_r)
                        clause_txt = raw_r[c_start:c_end]
                        if DAYPARTING_CONTRAST_EXEMPT_RE.search(clause_txt) or DAYPARTING_PEAK_CONTEXT_RE.search(clause_txt):
                            continue
                        if not is_explicit_throttle_row and not DAYPARTING_THROTTLE_LINE_RE.search(clause_txt):
                            continue
                        non_bleed_overlap = r_hrs - expected_bleed_hrs
                        if dp_truth:
                            confirmed_non_bleed = non_bleed_overlap & (
                                dp_truth["steady_class_hours"] | dp_truth["peak_class_hours"]
                            )
                        else:
                            confirmed_non_bleed = non_bleed_overlap
                        if confirmed_non_bleed:
                            violations.append(
                                make_violation(
                                    report_path,
                                    idx_r,
                                    "REPORT_DAYPARTING_THROTTLE_CONFLICT",
                                    f"报告分时限流/降权时段 '{rng_txt}' 包含了实盘非流血/已转好时段 [{_format_hour_ranges_val(confirmed_non_bleed)}]，与实盘流血区间 [{_format_hour_ranges_val(expected_bleed_hrs)}] 口径打架",
                                    raw_r,
                                )
                            )

    return violations


def validate_three_way_consistency(
    report_path: Path,
    non_fenced_report_text: str,
    analysis_dir: Path,
) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    campaigns_tsv = analysis_dir / "campaigns.tsv"
    if not campaigns_tsv.exists():
        violations.append(
            make_violation(
                campaigns_tsv,
                1,
                "MISSING_CAMPAIGNS_TSV",
                f"analysis-dir 下未找到 campaigns.tsv: {campaigns_tsv}",
            )
        )
        return violations

    with campaigns_tsv.open("r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        all_camps: list[tuple[int, str, str]] = []
        for row_idx, row in enumerate(reader, 2):
            c_name = (row.get("name") or row.get("campaign_name") or row.get("campaign") or "").strip()
            c_state = (row.get("state") or "").strip().lower()
            if not c_name or c_name.lower() in ("none", "total", "汇总", "合计"):
                continue
            all_camps.append((row_idx, c_name, c_state))

    # Mask longer campaign names first so shorter campaign names (e.g. "*-coffee grinder" vs
    # "*-coffee grinder electric" or "*-手动-广泛" vs "*-手动-广泛-出单词") cannot falsely match
    # substrings inside longer campaign names!
    working_text = non_fenced_report_text
    camps_sorted_by_len = sorted(all_camps, key=lambda x: len(x[1]), reverse=True)
    present_campaigns: set[str] = set()

    for _, c_name, _ in camps_sorted_by_len:
        # Match c_name when not immediately attached to alphanumeric/hyphen/underscore/CJK characters
        pat = re.compile(
            rf"(?<![A-Za-z0-9_\u4e00-\u9fff-]){re.escape(c_name)}(?![A-Za-z0-9_\u4e00-\u9fff-])"
        )
        if pat.search(working_text):
            present_campaigns.add(c_name)
            working_text = pat.sub(lambda m: "\x00" * len(m.group(0)), working_text)

    for row_idx, c_name, c_state in all_camps:
        if c_state == "enabled" and c_name not in present_campaigns:
            violations.append(
                make_violation(
                    report_path,
                    1,
                    "MISSING_ENABLED_CAMPAIGN",
                    f"campaigns.tsv 第 {row_idx} 行的启用活动 (state=enabled) 完整名称未出现在报告正文中（防漏活动或后缀缩写串流）: '{c_name}'",
                    c_name,
                )
            )

    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate Lingxing Ads Playbook Markdown report and bulk_adjustments.tsv against hard quality gates."
    )
    parser.add_argument("--report", required=True, help="Path to playbook Markdown report (.md)")
    parser.add_argument(
        "--analysis-dir",
        default=None,
        help="Optional path to analysis output directory containing campaigns.tsv / bulk_adjustments.tsv",
    )
    parser.add_argument(
        "--bulk-tsv",
        default=None,
        help="Optional path to bulk_adjustments.tsv (auto-detected from --analysis-dir if omitted)",
    )
    parser.add_argument(
        "--keywords-tsv",
        default=None,
        help="Optional path to keywords.tsv (auto-detected from --analysis-dir if omitted; enables active-keyword negative self-blocking gate)",
    )
    parser.add_argument(
        "--rules",
        default=None,
        help="Optional path to product_rules.json / rules.json (for custom restricted_terms validation)",
    )
    parser.add_argument(
        "--legacy-v1",
        action="store_true",
        help="Validate legacy pre-v2 report without mandatory ### 0.0 subsection",
    )
    parser.add_argument(
        "--strict-goal-card",
        action="store_true",
        help="Promote missing ### 0.0 sales floor / profit target from WARN to hard FAIL violation",
    )
    parser.add_argument(
        "--render-html",
        action="store_true",
        help="When validation passes (0 violations), render companion offline .html cockpit via render_html_report.py",
    )
    parser.add_argument(
        "--html-output",
        default=None,
        help="Optional output .html path when --render-html is enabled (default: same stem as --report with .html)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit validation result as structured JSON",
    )
    args = parser.parse_args(argv)

    report_path = Path(args.report)
    analysis_dir = Path(args.analysis_dir) if args.analysis_dir else None
    bulk_path = Path(args.bulk_tsv) if args.bulk_tsv else None
    keywords_path = Path(args.keywords_tsv) if args.keywords_tsv else None
    rules_path = Path(args.rules) if args.rules else None

    if bulk_path is None and analysis_dir is not None:
        candidate_bulk = analysis_dir / "bulk_adjustments.tsv"
        if candidate_bulk.exists():
            bulk_path = candidate_bulk
    if keywords_path is None and analysis_dir is not None:
        candidate_kws = analysis_dir / "keywords.tsv"
        if candidate_kws.exists():
            keywords_path = candidate_kws

    all_violations: list[dict[str, Any]] = []
    all_warnings: list[dict[str, Any]] = []
    non_fenced_text = ""

    if not report_path.exists():
        all_violations.append(
            make_violation(report_path, 1, "REPORT_NOT_FOUND", f"报告文件不存在: {report_path}")
        )
    else:
        rep_violations, non_fenced_text = validate_report_markdown(report_path, legacy_v1=args.legacy_v1)
        all_violations.extend(rep_violations)
        if not args.legacy_v1:
            gc_issues = validate_goal_card_00(report_path, non_fenced_text)
            if args.strict_goal_card:
                all_violations.extend(gc_issues)
            else:
                all_warnings.extend(gc_issues)

    if bulk_path is not None:
        if not bulk_path.exists():
            all_violations.append(
                make_violation(bulk_path, 1, "BULK_NOT_FOUND", f"批量表文件不存在: {bulk_path}")
            )
        else:
            all_violations.extend(
                validate_bulk_tsv(
                    bulk_path,
                    rules_path=rules_path,
                    keywords_tsv=keywords_path,
                    analysis_dir=analysis_dir,
                    legacy_v1=args.legacy_v1,
                )
            )
    elif analysis_dir is not None:
        # --analysis-dir was provided, so bulk_adjustments.tsv is expected inside it
        missing_bulk = analysis_dir / "bulk_adjustments.tsv"
        all_violations.append(
            make_violation(
                missing_bulk,
                1,
                "BULK_NOT_FOUND",
                f"analysis-dir 下未找到 bulk_adjustments.tsv: {missing_bulk}",
            )
        )

    if analysis_dir is not None:
        if not analysis_dir.exists():
            all_violations.append(
                make_violation(
                    analysis_dir,
                    1,
                    "ANALYSIS_DIR_NOT_FOUND",
                    f"analysis-dir 目录不存在: {analysis_dir}",
                )
            )
        elif report_path.exists():
            all_violations.extend(
                validate_three_way_consistency(report_path, non_fenced_text, analysis_dir)
            )

    if (bulk_path is not None and bulk_path.exists()) or (analysis_dir is not None and analysis_dir.exists()):
        all_violations.extend(
            validate_dayparting_consistency(
                report_path=report_path if report_path.exists() else None,
                non_fenced_report_text=non_fenced_text,
                bulk_path=bulk_path if (bulk_path is not None and bulk_path.exists()) else None,
                analysis_dir=analysis_dir if (analysis_dir is not None and analysis_dir.exists()) else None,
                legacy_v1=args.legacy_v1,
            )
        )

    passed = len(all_violations) == 0
    result = {
        "passed": passed,
        "status": "PASS" if passed else "FAIL",
        "report": str(report_path),
        "analysis_dir": str(analysis_dir) if analysis_dir else None,
        "bulk_tsv": str(bulk_path) if bulk_path else None,
        "violation_count": len(all_violations),
        "violations": all_violations,
        "warning_count": len(all_warnings),
        "warnings": all_warnings,
    }

    html_rendered = False
    html_output_path: Path | None = None
    html_error: str | None = None
    if args.render_html:
        if passed:
            renderer_script = Path(__file__).resolve().parent / "render_html_report.py"
            html_output_path = (
                Path(args.html_output).resolve()
                if args.html_output
                else report_path.resolve().with_suffix(".html")
            )
            if not renderer_script.exists():
                html_error = f"render_html_report.py not found next to validator: {renderer_script}"
            else:
                cmd = [sys.executable, str(renderer_script), "--report", str(report_path)]
                if bulk_path is not None and bulk_path.exists():
                    cmd.extend(["--bulk-tsv", str(bulk_path)])
                if args.html_output:
                    cmd.extend(["--output", str(html_output_path)])
                env = dict(os.environ)
                env["PYTHONIOENCODING"] = "utf-8"
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=env,
                )
                if proc.returncode == 0 and html_output_path.exists():
                    html_rendered = True
                else:
                    detail = (proc.stderr or proc.stdout or "").strip()
                    html_error = f"renderer exited rc={proc.returncode}" + (f": {detail}" if detail else "")
            result["html_rendered"] = html_rendered
            result["html_output"] = str(html_output_path) if html_rendered else None
            if html_error:
                result["html_error"] = html_error
        else:
            result["html_rendered"] = False
            result["html_skipped_reason"] = "validation_failed"

    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        if passed:
            checked = [f"report={report_path.name}"]
            if bulk_path:
                checked.append(f"bulk_tsv={bulk_path.name}")
            if analysis_dir:
                checked.append(f"analysis_dir={analysis_dir}")
            warn_s = f", {len(all_warnings)} warning(s)" if all_warnings else ""
            print(f"[PASS] Playbook report validation succeeded with 0 violations{warn_s} ({', '.join(checked)}).")
            for w in all_warnings:
                print(f"  - [WARN:{w['rule']}] {w['file']}:{w['line']} — {w['message']}")
            if args.render_html:
                if html_rendered and html_output_path is not None:
                    print(f"[HTML] Rendered: {html_output_path}")
                else:
                    print(f"[HTML] Render failed: {html_error}", file=sys.stderr)
        else:
            print(f"[FAIL] Playbook report validation failed with {len(all_violations)} violation(s):")
            for v in all_violations:
                loc = f"{v['file']}:{v['line']}"
                print(f"  - [{v['rule']}] {loc} — {v['message']}")
                if v.get("snippet"):
                    print(f"      > {v['snippet']}")
            if args.render_html:
                print("[HTML] Skipped rendering because report validation failed (fix violations first).")

    if not passed:
        return 1
    if args.render_html and not html_rendered:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
