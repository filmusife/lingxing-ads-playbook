# -*- coding: utf-8 -*-
"""Xiyou Dongcha (西柚洞察) MCP client for Amazon keyword, rank & deal/price intelligence."""

from __future__ import annotations

import json
import os
import re
import threading
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

DEFAULT_XYDC_URL = "https://mcp.xydc.com/mcp"

_STATE_LOCK = threading.Lock()
_EXHAUSTED_ACCOUNTS: set[str] = set()
_ACTIVE_ACCOUNT_NAME: str | None = None
_PREFLIGHT_DONE: bool = False

_FAILOVER_HTTP_CODES = {401, 402, 403, 429}
_FAILOVER_KEYWORDS = (
    "monthly_exhausted",
    "weekly_exhausted",
    "account_disabled",
    "insufficient",
    "quota",
    "credit",
    "exhausted",
    "limit exceeded",
    "rate limit",
    "too many requests",
    "payment required",
    "unauthorized",
    "forbidden",
    "not enough",
    "token invalid",
    "token expired",
    "额度",
    "积分",
    "余额不足",
    "配额",
    "超限",
    "受限",
    "已用完",
    "已耗尽",
    "停用",
    "无权限",
    "限流",
    "不足",
)


def reset_xydc_failover_state() -> None:
    """Reset in-process failover state (useful for tests or manual refresh)."""
    global _ACTIVE_ACCOUNT_NAME, _PREFLIGHT_DONE
    with _STATE_LOCK:
        _EXHAUSTED_ACCOUNTS.clear()
        _ACTIVE_ACCOUNT_NAME = None
        _PREFLIGHT_DONE = False


def _gemini_home() -> Path:
    return Path(os.environ.get("GEMINI_HOME") or (Path.home() / ".gemini"))


def _format_bearer(token: str) -> str:
    tok = token.strip()
    if not tok:
        return ""
    return tok if tok.lower().startswith("bearer ") else f"Bearer {tok}"


def resolve_xydc_configs() -> list[dict[str, str]]:
    """Resolve all configured xydc-mcp accounts in priority order (primary first, then backups)."""
    default_url = os.environ.get("XYDC_MCP_URL") or DEFAULT_XYDC_URL
    accounts: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def _add(name: str, url: str, auth: str) -> None:
        auth_norm = _format_bearer(auth)
        url_norm = (url or default_url).strip() or DEFAULT_XYDC_URL
        if not auth_norm:
            return
        key = (url_norm, auth_norm)
        if key in seen:
            return
        seen.add(key)
        accounts.append({"name": name, "url": url_norm, "auth": auth_norm})

    # 1. Environment variables (single or multi-token)
    multi_env = os.environ.get("XYDC_MCP_TOKENS") or ""
    if multi_env.strip():
        parts = [p.strip() for p in re.split(r"[,;\r\n]+", multi_env) if p.strip()]
        for idx, tok in enumerate(parts, start=1):
            label = "env:xydc-mcp" if idx == 1 else f"env:xydc-mcp-{idx}"
            _add(label, default_url, tok)

    for env_key, label in (
        ("XYDC_MCP_TOKEN", "env:xydc-mcp"),
        ("XYDC_MCP_KEY", "env:xydc-mcp"),
        ("XYDC_MCP_TOKEN_BACKUP", "env:xydc-mcp-backup"),
        ("XYDC_MCP_TOKEN_2", "env:xydc-mcp-2"),
        ("XYDC_MCP_TOKEN_3", "env:xydc-mcp-3"),
    ):
        val = os.environ.get(env_key) or ""
        if val.strip():
            _add(label, default_url, val)

    # 2. mcp_config.json (primary exact names first, then any xydc*/xiyou* backup servers)
    paths = [
        _gemini_home() / "config" / "mcp_config.json",
        Path.cwd() / ".gemini" / "mcp_config.json",
    ]
    primary_names = ("xydc-mcp", "xydc", "xiyou")
    for p in paths:
        if not p.exists():
            continue
        try:
            cfg = json.loads(p.read_text(encoding="utf-8"))
            servers = cfg.get("mcpServers") or cfg.get("mcp_servers") or {}
            if not isinstance(servers, dict):
                continue

            # Primary first
            for pname in primary_names:
                srv = servers.get(pname)
                if isinstance(srv, dict):
                    srv_url = srv.get("url") or srv.get("serverUrl") or default_url
                    headers = srv.get("headers") or {}
                    auth = headers.get("Authorization") or headers.get("authorization") or ""
                    _add(pname, srv_url, auth)

            # Backup servers (e.g., xydc-mcp-backup, xydc-mcp-2, xiyou-backup)
            backup_keys = sorted(
                k for k in servers.keys()
                if k not in primary_names
                and (k.lower().startswith("xydc") or k.lower().startswith("xiyou"))
            )
            for bname in backup_keys:
                srv = servers.get(bname)
                if isinstance(srv, dict):
                    srv_url = srv.get("url") or srv.get("serverUrl") or default_url
                    headers = srv.get("headers") or {}
                    auth = headers.get("Authorization") or headers.get("authorization") or ""
                    _add(bname, srv_url, auth)
        except Exception:
            pass

    return accounts


def resolve_xydc_config() -> dict[str, str]:
    """Resolve the currently active endpoint URL and Authorization token for xydc-mcp."""
    accounts = resolve_xydc_configs()
    if not accounts:
        url = os.environ.get("XYDC_MCP_URL") or DEFAULT_XYDC_URL
        return {"name": "xydc-mcp", "url": url, "auth": ""}
    with _STATE_LOCK:
        if _ACTIVE_ACCOUNT_NAME:
            for acc in accounts:
                if acc["name"] == _ACTIVE_ACCOUNT_NAME and acc["name"] not in _EXHAUSTED_ACCOUNTS:
                    return acc
        for acc in accounts:
            if acc["name"] not in _EXHAUSTED_ACCOUNTS:
                return acc
    return accounts[0]


def _single_xydc_call(
    cfg: dict[str, str],
    tool_name: str,
    arguments: dict,
    timeout: int = 40,
) -> tuple[dict[str, Any], int | None, bool]:
    """Execute one raw JSON-RPC call against a specific xydc account config."""
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": tool_name,
            "arguments": arguments,
        },
    }

    req = urllib.request.Request(
        cfg["url"],
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": cfg["auth"],
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "application/json, text/event-stream",
        },
        method="POST",
    )

    http_status: int | None = 200
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            http_status = getattr(resp, "status", 200)
            body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        http_status = exc.code
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="ignore")[:500]
        except Exception:
            pass
        return (
            {"error": f"HTTP {exc.code} calling xydc-mcp {tool_name}: {exc.reason}", "raw": err_body},
            http_status,
            True,
        )
    except Exception as exc:
        return ({"error": f"Network error calling xydc-mcp {tool_name}: {exc}"}, None, False)

    trimmed = body.strip()
    if trimmed.startswith("data:"):
        lines = [l[5:].strip() for l in trimmed.splitlines() if l.strip().startswith("data:")]
        trimmed = "".join(lines)

    try:
        res = json.loads(trimmed)
    except Exception as exc:
        return ({"error": f"xydc-mcp returned non-JSON: {exc}", "raw": trimmed[:300]}, http_status, False)

    if res.get("error"):
        return ({"error": res["error"]}, http_status, True)

    result_obj = res.get("result") if isinstance(res.get("result"), dict) else {}
    is_mcp_error = bool(result_obj.get("isError"))
    content = result_obj.get("content", [])
    if content and isinstance(content, list) and isinstance(content[0], dict):
        text = content[0].get("text", "")
        if text:
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    return (parsed, http_status, is_mcp_error)
                return ({"data": parsed}, http_status, is_mcp_error)
            except Exception:
                return ({"raw": text}, http_status, is_mcp_error)

    return (result_obj or {}, http_status, is_mcp_error)


def _is_failover_error(
    parsed: dict[str, Any],
    http_status: int | None,
    is_mcp_error: bool,
) -> tuple[bool, str]:
    """Determine whether a response indicates quota exhaustion, rate-limit, or auth failure."""
    if http_status in _FAILOVER_HTTP_CODES:
        return (True, f"HTTP {http_status}")

    if not isinstance(parsed, dict):
        return (False, "")

    # Check status/code fields inside unwrapped JSON payload
    for code_key in ("status", "code", "statusCode", "httpStatus"):
        val = parsed.get(code_key)
        try:
            if val is not None and int(val) in _FAILOVER_HTTP_CODES:
                return (True, f"payload {code_key}={val}")
        except (TypeError, ValueError):
            pass

    data_obj = parsed.get("data") if isinstance(parsed.get("data"), dict) else {}
    if data_obj:
        if data_obj.get("callable") is False:
            restr = data_obj.get("restrictions") or []
            return (True, f"callable=False restrictions={restr}")
        if str(data_obj.get("accountStatus") or "").upper() == "DISABLED":
            return (True, "accountStatus=DISABLED")

    # Inspect error / message text if error flag or non-200 status is present
    payload_status = parsed.get("status")
    has_error_signal = (
        is_mcp_error
        or ("error" in parsed)
        or (isinstance(payload_status, int) and payload_status >= 400)
        or (parsed.get("success") is False)
        or ("raw" in parsed and "data" not in parsed)
    )
    if has_error_signal:
        fragments = [
            str(parsed.get("error") or ""),
            str(parsed.get("message") or ""),
            str(parsed.get("msg") or ""),
            str(parsed.get("raw") or ""),
            str(data_obj.get("message") or ""),
            str(data_obj.get("restrictions") or ""),
        ]
        haystack = " ".join(fragments).lower()
        for kw in _FAILOVER_KEYWORDS:
            if kw in haystack:
                return (True, f"matched '{kw}'")

    return (False, "")


def check_account_quota(cfg: dict[str, str], timeout: int = 15) -> dict[str, Any]:
    """Call the free get_account_credit_quota tool (0 credits) for a specific account."""
    parsed, http_status, is_mcp_error = _single_xydc_call(
        cfg,
        "get_account_credit_quota",
        {
            "user_task": "查询西柚洞察 MCP 账号剩余额度",
            "intent_summary": "检查该账号当前是否可调用及剩余周/月额度",
        },
        timeout=timeout,
    )
    should_failover, reason = _is_failover_error(parsed, http_status, is_mcp_error)
    data = parsed.get("data") if isinstance(parsed.get("data"), dict) else {}
    callable_flag = data.get("callable")
    total_avail = data.get("totalAvailable")
    if not should_failover and callable_flag is True and isinstance(total_avail, (int, float)) and total_avail <= 0:
        should_failover = True
        reason = f"totalAvailable={total_avail}"
    return {
        "name": cfg.get("name", "xydc-mcp"),
        "ok": (not should_failover) and bool(data) and (callable_flag is not False),
        "reason": reason,
        "callable": callable_flag,
        "total_available": total_avail,
        "max_single_call": data.get("maxSingleCall"),
        "weekly": data.get("weekly") or {},
        "monthly": data.get("monthly") or {},
        "restrictions": data.get("restrictions") or [],
        "raw_response": parsed,
    }


def _preflight_select_account(accounts: list[dict[str, str]]) -> None:
    """Once per process (when >1 accounts configured), use free quota check to skip already-exhausted accounts."""
    global _ACTIVE_ACCOUNT_NAME, _PREFLIGHT_DONE
    if len(accounts) <= 1:
        return
    with _STATE_LOCK:
        if _PREFLIGHT_DONE:
            return
        _PREFLIGHT_DONE = True

    for acc in accounts:
        info = check_account_quota(acc)
        if info["ok"]:
            with _STATE_LOCK:
                _ACTIVE_ACCOUNT_NAME = acc["name"]
            if acc["name"] != accounts[0]["name"]:
                print(
                    f"[xydc-mcp] Pre-flight selected backup account '{acc['name']}' "
                    f"(available={info.get('total_available')})"
                )
            return
        with _STATE_LOCK:
            _EXHAUSTED_ACCOUNTS.add(acc["name"])
        print(
            f"[xydc-mcp] Pre-flight skipping account '{acc['name']}' "
            f"(reason={info.get('reason') or 'unavailable'})"
        )


def call_xydc_tool(tool_name: str, arguments: dict, timeout: int = 40) -> dict[str, Any]:
    """Direct JSON-RPC call to xydc-mcp endpoint with automatic multi-account quota failover."""
    global _ACTIVE_ACCOUNT_NAME
    accounts = resolve_xydc_configs()
    if not accounts:
        return {"error": "Missing xydc-mcp authorization token in config"}

    if tool_name != "get_account_credit_quota" and len(accounts) > 1:
        _preflight_select_account(accounts)

    with _STATE_LOCK:
        active_name = _ACTIVE_ACCOUNT_NAME
        exhausted_snapshot = set(_EXHAUSTED_ACCOUNTS)

    # Build candidate order: active account first, then remaining non-exhausted accounts
    candidates = [a for a in accounts if a["name"] not in exhausted_snapshot]
    if not candidates:
        # All accounts marked exhausted; try full list as last resort in case quota just reset
        candidates = list(accounts)
    elif active_name:
        candidates.sort(key=lambda a: 0 if a["name"] == active_name else 1)

    last_res: dict[str, Any] = {"error": f"No available xydc-mcp account for {tool_name}"}
    for idx, acc in enumerate(candidates):
        parsed, http_status, is_mcp_error = _single_xydc_call(acc, tool_name, arguments, timeout=timeout)
        should_failover, reason = _is_failover_error(parsed, http_status, is_mcp_error)

        if should_failover and idx < len(candidates) - 1:
            next_acc = candidates[idx + 1]
            with _STATE_LOCK:
                _EXHAUSTED_ACCOUNTS.add(acc["name"])
                _ACTIVE_ACCOUNT_NAME = next_acc["name"]
            print(
                f"[xydc-mcp] Account '{acc['name']}' quota/auth limited ({reason}); "
                f"auto-switching to '{next_acc['name']}' and retrying {tool_name}"
            )
            last_res = parsed
            continue

        if not should_failover:
            with _STATE_LOCK:
                _ACTIVE_ACCOUNT_NAME = acc["name"]
        return parsed

    return last_res


def _safe_float(x: Any) -> float:
    if x is None:
        return 0.0
    s = str(x).strip().replace("$", "").replace(",", "").replace("%", "")
    if not s or s == "--":
        return 0.0
    try:
        return float(s)
    except Exception:
        return 0.0


_BSR_SUPPORTED_COUNTRIES = {"US", "CA", "MX", "BR", "UK", "DE", "FR", "IT", "ES", "JP"}
_INVISIBLE_CHARS_RE = None


def _strip_invisible(text: str) -> str:
    return (
        str(text or "")
        .replace("\ufffc", "")
        .replace("\u200b", "")
        .replace("\u200c", "")
        .replace("\u200d", "")
        .replace("\ufeff", "")
        .strip()
    )


def fetch_asin_keyword_ranks(
    asin: str,
    country: str = "US",
    max_keywords: int = 1000,
    user_task: str | None = None,
) -> dict[str, dict]:
    """Fetch ASIN keyword ranks and traffic distribution from xydc-mcp (MCP-4 + B1-02).

    Supports page_size up to 10000, strips U+FFFC invisible tokens on ingest,
    and parses zero-cost sbv/ac/oor/sor ranks + trafficRatio/searchTermZh/searchTermDiffState.
    Returns a normalized dictionary keyed by clean lowercase search term.
    """
    page_size = max(1, min(int(max_keywords or 1000), 10000))
    args = {
        "asin": asin,
        "country": country.upper(),
        "page": 1,
        "page_size": page_size,
        "sort_field": "traffic",
        "sort_order": "desc",
        "user_task": user_task or f"拉取 ASIN {asin} 在 {country} 的自然排名与广告排名分布",
        "intent_summary": "查询关键词自然位与广告位双轨排名及获流比",
    }

    res = call_xydc_tool("get_asin_keywords", args)
    if not res or "error" in res:
        err_msg = res.get("error") if isinstance(res, dict) else "Unknown error"
        print(f"[xydc-mcp] Warning: Could not fetch ranks for {asin}: {err_msg}")
        return {}

    data_block = res.get("data", {}) if isinstance(res.get("data"), dict) else {}
    raw_list = data_block.get("list", [])
    if not raw_list and isinstance(res.get("list"), list):
        raw_list = res.get("list", [])

    rank_map: dict[str, dict] = {}
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        term = _strip_invisible(item.get("searchTerm") or "").lower()
        if not term:
            continue

        ranks = item.get("ranks", []) or []

        def _pos(p_code: str) -> dict | None:
            return next((r for r in ranks if isinstance(r, dict) and r.get("position") == p_code), None)

        def _rank_val(info: dict | None):
            if not info:
                return None
            return info.get("totalRank") if info.get("totalRank") is not None else info.get("rank")

        or_info = _pos("or")
        sp_info = _pos("sp")
        sb_info = _pos("sb")
        sbv_info = _pos("sbv")
        ac_info = _pos("ac")
        oor_info = _pos("oor")
        sor_info = _pos("sor")

        traf_block = item.get("trafficSummary", {}) or {}
        traf = traf_block.get("traffic", {}) or {}
        traf_ratio = traf_block.get("trafficRatio", {}) or {}
        acq_rate = traf_block.get("trafficAcquisitionRate", {}) or {}
        tot_traf = _safe_float(traf.get("total"))

        rec = {
            "search_term": term,
            "search_term_zh": str(item.get("searchTermZh") or "").strip(),
            "diff_state": str(item.get("searchTermDiffState") or "").strip(),
            "organic_rank": _rank_val(or_info),
            "organic_page": or_info.get("page") if or_info else None,
            "sp_rank": _rank_val(sp_info),
            "sp_page": sp_info.get("page") if sp_info else None,
            "sb_rank": _rank_val(sb_info),
            "sb_page": sb_info.get("page") if sb_info else None,
            "sbv_rank": _rank_val(sbv_info),
            "sbv_page": sbv_info.get("page") if sbv_info else None,
            "ac_rank": _rank_val(ac_info),
            "ac_page": ac_info.get("page") if ac_info else None,
            "oor_rank": _rank_val(oor_info),
            "sor_rank": _rank_val(sor_info),
            "organic_traffic": _safe_float(traf.get("organic")),
            "ad_traffic": _safe_float(traf.get("advertising")),
            "total_traffic": tot_traf,
            "organic_traffic_ratio": _safe_float(traf_ratio.get("organic")),
            "ad_traffic_ratio": _safe_float(traf_ratio.get("advertising")),
            "organic_rate": _safe_float(acq_rate.get("organic")),
            "ad_rate": _safe_float(acq_rate.get("advertising")),
            "organic_growth": _safe_float(traf.get("organicGrowthRate")),
            "ad_growth": _safe_float(traf.get("advertisingGrowthRate")),
        }
        # Deduplicate cleaned term keys (e.g. '\ufffccoffee bean grinder' vs 'coffee bean grinder'): keep higher traffic row
        prev = rank_map.get(term)
        if prev is None or tot_traf > prev.get("total_traffic", 0.0):
            rank_map[term] = rec

    return rank_map


def fetch_asin_deal_trends(
    asin: str,
    country: str = "US",
    days: int = 30,
    anchor_date: str | None = None,
) -> dict:
    """Fetch ASIN daily deal, coupon, and price promotion trends from xydc-mcp (get_asin_info_trends).

    Properly sorts trend days chronologically and distinguishes an active in-flight deal
    (diff_days == 0 relative to anchor_date) from a post-deal cooldown transition (1 <= diff_days <= 10).
    """
    if anchor_date:
        try:
            anchor_dt = datetime.strptime(anchor_date[:10], "%Y-%m-%d").date()
        except Exception:
            anchor_dt = date.today() - timedelta(days=1)
    else:
        anchor_dt = date.today() - timedelta(days=1)

    end_date = anchor_dt.isoformat()
    start_date = (anchor_dt - timedelta(days=max(1, days - 1))).isoformat()
    args = {
        "asin": asin,
        "country": country.upper(),
        "start_date": start_date,
        "end_date": end_date,
        "user_task": f"查询商品 {asin} 近期秒杀、Deal、优惠券及价格变动日趋势",
        "intent_summary": "查询价格、Deal及促销变动日趋势，识别当前是否处于秒杀期或秒杀结束后冷却期",
    }
    res = call_xydc_tool("get_asin_info_trends", args)
    if not res or "error" in res:
        return {}

    data_block = res.get("data", {}) if isinstance(res.get("data"), dict) else {}
    raw_trends = data_block.get("trends", [])
    if not raw_trends and isinstance(res.get("trends"), list):
        raw_trends = res.get("trends", [])

    # Sort strictly in ascending chronological order so [-1] is guaranteed to be the latest date
    sorted_trends = sorted(
        [t for t in raw_trends if isinstance(t, dict) and t.get("date")],
        key=lambda t: str(t.get("date"))[:10],
    )

    deal_days = []
    coupon_days = []
    prime_days = []
    promo_days = []
    price_series = []
    rating_series = []

    for t in sorted_trends:
        d_str = str(t.get("date", ""))[:10]
        p_dist = t.get("priceDistribution", {}) or {}
        deal_val = str(p_dist.get("deal") or "").strip()
        coupon_val = p_dist.get("coupon") or []
        prime_val = str(p_dist.get("prime") or "").strip()
        promo_val = p_dist.get("promotion") or []
        display_price = str(p_dist.get("display") or "").strip()
        strikethrough_price = str(p_dist.get("strikethrough") or "").strip()
        subscribe_price = str(p_dist.get("subscribe") or "").strip()
        disp_num = _safe_float(display_price)
        if disp_num > 0:
            price_series.append({
                "date": d_str,
                "price": disp_num,
                "strikethrough": _safe_float(strikethrough_price) if strikethrough_price else None,
                "subscribe": _safe_float(subscribe_price) if subscribe_price else None,
            })

        # B1-01 (Zero-cost observational telemetry: stars & ratings; does NOT alter strategy/bid thresholds)
        raw_stars = t.get("stars")
        raw_ratings = t.get("ratings")
        if raw_stars is not None or raw_ratings is not None:
            rating_series.append({
                "date": d_str,
                "stars": round(_safe_float(raw_stars), 2) if raw_stars is not None else None,
                "ratings": int(_safe_float(raw_ratings)) if raw_ratings is not None else None,
            })

        if deal_val:
            deal_days.append({"date": d_str, "deal_price": deal_val, "display_price": display_price})
        if coupon_val:
            coupon_days.append({"date": d_str, "coupon": coupon_val, "display_price": display_price})
        if prime_val:
            prime_days.append({"date": d_str, "prime_price": prime_val, "display_price": display_price})
        if promo_val:
            promo_days.append({"date": d_str, "promotion": promo_val, "display_price": display_price})

    has_deal_history = bool(deal_days or prime_days or coupon_days or promo_days)
    major_promo_dates = sorted({x["date"] for x in (deal_days + prime_days) if x.get("date")})
    last_deal_date = major_promo_dates[-1] if major_promo_dates else None

    is_active_deal = False
    is_deal_transition = False
    days_since_deal = None
    if last_deal_date:
        try:
            d_obj = datetime.strptime(last_deal_date, "%Y-%m-%d").date()
            diff_days = max(0, (anchor_dt - d_obj).days)
            days_since_deal = diff_days
            if diff_days == 0:
                is_active_deal = True
                is_deal_transition = False
            elif 1 <= diff_days <= 10:
                is_active_deal = False
                is_deal_transition = True
        except Exception:
            pass

    price_summary: dict[str, Any] = {}
    if price_series:
        prices = [p["price"] for p in price_series]
        recent_7 = [p["price"] for p in price_series[-7:]]
        prior_7 = [p["price"] for p in price_series[-14:-7]]
        avg_r7 = sum(recent_7) / len(recent_7) if recent_7 else prices[-1]
        avg_p7 = sum(prior_7) / len(prior_7) if prior_7 else avg_r7
        price_delta_pct = round(((avg_r7 - avg_p7) / avg_p7) * 100.0, 2) if avg_p7 > 0 else 0.0
        latest_strikethrough = next((p["strikethrough"] for p in reversed(price_series) if p.get("strikethrough")), None)
        latest_subscribe = next((p["subscribe"] for p in reversed(price_series) if p.get("subscribe")), None)
        price_summary = {
            "latest_price": prices[-1],
            "latest_strikethrough_price": latest_strikethrough,
            "latest_subscribe_price": latest_subscribe,
            "min_price_30d": min(prices),
            "max_price_30d": max(prices),
            "avg_price_recent_7d": round(avg_r7, 2),
            "avg_price_prior_7d": round(avg_p7, 2),
            "price_delta_7d_pct": price_delta_pct,
        }

    rating_summary: dict[str, Any] = {}
    if rating_series:
        stars_pts = [r["stars"] for r in rating_series if r.get("stars") is not None and r["stars"] > 0]
        cnt_pts = [r["ratings"] for r in rating_series if r.get("ratings") is not None]
        if stars_pts or cnt_pts:
            rating_summary = {
                "latest_date": rating_series[-1]["date"],
                "latest_stars": stars_pts[-1] if stars_pts else None,
                "earliest_stars": stars_pts[0] if stars_pts else None,
                "stars_delta": round(stars_pts[-1] - stars_pts[0], 2) if len(stars_pts) >= 2 else 0.0,
                "latest_ratings": cnt_pts[-1] if cnt_pts else None,
                "earliest_ratings": cnt_pts[0] if cnt_pts else None,
                "ratings_delta": (cnt_pts[-1] - cnt_pts[0]) if len(cnt_pts) >= 2 else 0,
                "days_observed": len(rating_series),
            }

    return {
        "asin": asin,
        "country": country.upper(),
        "anchor_date": end_date,
        "query_window": f"{start_date} - {end_date}",
        "has_deal_history": has_deal_history,
        "is_active_deal": is_active_deal,
        "is_deal_transition": is_deal_transition,
        "days_since_last_deal": days_since_deal,
        "last_deal_date": last_deal_date,
        "deal_days": deal_days,
        "coupon_days": coupon_days,
        "prime_days": prime_days,
        "promotion_days": promo_days,
        "price_summary": price_summary,
        "rating_summary": rating_summary,
    }


def fetch_asin_traffic_intelligence(
    asin: str,
    country: str = "US",
    competitor_asins: list[str] | None = None,
    anchor_date: str | None = None,
    days: int = 14,
) -> dict[str, Any]:
    """Fetch comprehensive ASIN & competitor traffic, parent variation ad split, keyword indexation trend,
    and daily BSR trend from xydc-mcp (get_asin_traffic, get_parent_asin_ad_overview,
    get_asin_keyword_count_trends, get_asin_bsr_trends).
    """
    asin_up = asin.strip().upper()
    ctry = country.strip().upper()
    if anchor_date:
        try:
            anchor_dt = datetime.strptime(anchor_date[:10], "%Y-%m-%d").date()
        except Exception:
            anchor_dt = date.today() - timedelta(days=1)
    else:
        anchor_dt = date.today() - timedelta(days=1)

    end_date = anchor_dt.isoformat()
    start_date = (anchor_dt - timedelta(days=max(7, days - 1))).isoformat()
    user_task = f"深度诊断 ASIN {asin_up} 在 {ctry} 站点的自然流量、广告流量结构、竞品护城河及排名趋势"

    comp_clean: list[str] = []
    seen_asins = {asin_up}
    for c_asin in (competitor_asins or []):
        ca = str(c_asin or "").strip().upper()
        if len(ca) == 10 and ca.startswith("B0") and ca not in seen_asins:
            seen_asins.add(ca)
            comp_clean.append(ca)
        if len(comp_clean) >= 8:
            break

    batch_asins = [asin_up] + comp_clean
    result: dict[str, Any] = {
        "asin": asin_up,
        "country": ctry,
        "anchor_date": end_date,
        "trend_window": f"{start_date} - {end_date}",
        "self_traffic_7d": {},
        "competitor_traffic_7d": {},
        "parent_ad_overview_7d": {},
        "keyword_count_trend": {},
        "bsr_trend": {},
    }

    def _pick(d: dict[str, Any], *keys: str) -> Any:
        for k in keys:
            if d.get(k) is not None:
                return d.get(k)
        return None

    # 1. get_asin_traffic (Main ASIN + up to 8 top competitor ASINs in one batched call)
    traf_res = call_xydc_tool("get_asin_traffic", {
        "asins": batch_asins,
        "country": ctry,
        "user_task": user_task,
        "intent_summary": "查询本品与核心对标竞品近7天自然流量得分、广告流量得分、流量占比及环比增速",
    })
    if isinstance(traf_res, dict) and "error" not in traf_res:
        t_data = traf_res.get("data", {}) if isinstance(traf_res.get("data"), dict) else {}
        entities = t_data.get("entities", []) if isinstance(t_data.get("entities"), list) else []
        for ent in entities:
            if not isinstance(ent, dict):
                continue
            e_asin = str(ent.get("asin") or "").strip().upper()
            if not e_asin:
                continue
            parsed_ent = {
                "asin": e_asin,
                "total_traffic_score": _safe_float(_pick(ent, "totalTraffic", "totalTrafficScore")),
                "prev_7d_total_traffic_score": _safe_float(
                    _pick(ent, "previous7DaysTotalTraffic", "previous7DaysTotalTrafficScore")
                ),
                "total_growth_pct": round(
                    _safe_float(_pick(ent, "totalTrafficGrowthRate", "totalTrafficScoreGrowthRate")) * 100.0, 2
                ),
                "organic_traffic_score": _safe_float(_pick(ent, "organicTraffic", "organicTrafficScore")),
                "prev_7d_organic_traffic_score": _safe_float(
                    _pick(ent, "previous7DaysOrganicTraffic", "previous7DaysOrganicTrafficScore")
                ),
                "organic_growth_pct": round(
                    _safe_float(_pick(ent, "organicTrafficGrowthRate", "organicTrafficScoreGrowthRate")) * 100.0, 2
                ),
                "organic_share_pct": round(
                    _safe_float(_pick(ent, "organicTrafficRatio", "organicTrafficScoreRatio")) * 100.0, 2
                ),
                "organic_keyword_count": int(
                    _safe_float(_pick(ent, "organicSearchTermCount", "organicKeywordCount"))
                ),
                "ad_traffic_score": _safe_float(_pick(ent, "advertisingTraffic", "advertisingTrafficScore")),
                "prev_7d_ad_traffic_score": _safe_float(
                    _pick(ent, "previous7DaysAdvertisingTraffic", "previous7DaysAdvertisingTrafficScore")
                ),
                "ad_growth_pct": round(
                    _safe_float(_pick(ent, "advertisingTrafficGrowthRate", "advertisingTrafficScoreGrowthRate")) * 100.0,
                    2,
                ),
                "ad_share_pct": round(
                    _safe_float(_pick(ent, "advertisingTrafficRatio", "advertisingTrafficScoreRatio")) * 100.0, 2
                ),
                "ad_keyword_count": int(
                    _safe_float(_pick(ent, "advertisingSearchTermCount", "advertisingKeywordCount"))
                ),
            }
            if e_asin == asin_up:
                result["self_traffic_7d"] = parsed_ent
            else:
                result["competitor_traffic_7d"][e_asin] = parsed_ent

    # 2. get_parent_asin_ad_overview (Parent ASIN variations & Organic/SP/SB/SBV 4-channel split)
    parent_res = call_xydc_tool("get_parent_asin_ad_overview", {
        "asin": asin_up,
        "country": ctry,
        "top_n": 5,
        "user_task": user_task,
        "intent_summary": "查询父体变体结构及近7天自然搜索与SP/SB/SBV四渠道流量得分结构占比",
    })
    if isinstance(parent_res, dict) and "error" not in parent_res:
        p_data = parent_res.get("data", {}) if isinstance(parent_res.get("data"), dict) else {}
        scope = p_data.get("scope", {}) if isinstance(p_data.get("scope"), dict) else {}
        raw_dist = _pick(p_data, "trafficDistribution", "trafficScoreDistribution") or []
        ch_dist = {}
        for item in raw_dist:
            if isinstance(item, dict) and item.get("source"):
                ch_dist[str(item["source"])] = {
                    "traffic_score": _safe_float(_pick(item, "traffic", "trafficScore")),
                    "share_pct": round(
                        _safe_float(_pick(item, "shareOfTotalTraffic", "shareOfTotalScore", "ratio")) * 100.0, 2
                    ),
                }
        tier_dist = {}
        for item in (_pick(p_data, "keywordTiers", "keywordTierDistribution") or []):
            if isinstance(item, dict) and item.get("tier"):
                tier_dist[str(item["tier"])] = {
                    "traffic_score": _safe_float(_pick(item, "traffic", "trafficScore")),
                    "share_pct": round(
                        _safe_float(_pick(item, "ratio", "shareOfTotalTraffic", "shareOfTotalScore")) * 100.0, 2
                    ),
                }
        variations = []
        for item in (p_data.get("topVariations") or []):
            if isinstance(item, dict) and item.get("asin"):
                variations.append({
                    "asin": str(item.get("asin")).upper(),
                    "ad_traffic_score": _safe_float(_pick(item, "traffic", "trafficScore")),
                    "share_of_ad_score_pct": round(
                        _safe_float(_pick(item, "shareOfAdTraffic", "shareOfAdScore", "ratio")) * 100.0, 2
                    ),
                })
        if scope or ch_dist or tier_dist or variations:
            result["parent_ad_overview_7d"] = {
                "parent_asin": scope.get("parentAsin"),
                "total_variation_count": int(_safe_float(scope.get("totalVariationCount"))),
                "included_variation_asins": scope.get("includedVariationAsins") or [],
                "advertised_variation_count": int(_safe_float(p_data.get("advertisedVariationCount"))),
                "campaign_count_detected": int(_safe_float(p_data.get("campaignCount"))),
                "keyword_count_detected": int(_safe_float(p_data.get("keywordCount"))),
                "period": p_data.get("period") or {},
                "channel_distribution": ch_dist,
                "keyword_tier_distribution": tier_dist,
                "top_variations": variations,
                "top_campaigns_by_type": p_data.get("topCampaignsByType") or [],
            }

    # 3. get_asin_keyword_count_trends (14d daily indexed organic vs ad keyword count & position breakdown)
    kw_cnt_res = call_xydc_tool("get_asin_keyword_count_trends", {
        "asins": [asin_up],
        "country": ctry,
        "start_date": start_date,
        "end_date": end_date,
        "user_task": user_task,
        "intent_summary": "查询近14天每日收录自然关键词数、广告关键词数及头部/腰部/长尾词结构趋势",
    })
    if isinstance(kw_cnt_res, dict) and "error" not in kw_cnt_res:
        kc_data = kw_cnt_res.get("data", {}) if isinstance(kw_cnt_res.get("data"), dict) else {}
        kc_entities = kc_data.get("entities", []) if isinstance(kc_data.get("entities"), list) else []
        if kc_entities and isinstance(kc_entities[0], dict):
            raw_kc_trends = sorted(
                [
                    t for t in (kc_entities[0].get("trends") or [])
                    if isinstance(t, dict) and isinstance(t.get("cycleDate"), dict)
                ],
                key=lambda t: str(t["cycleDate"].get("startDate") or ""),
            )
            daily_kc = []
            for t in raw_kc_trends:
                d_str = str(t["cycleDate"].get("startDate") or "")[:10]
                sum_map = {
                    str(x.get("position")): int(_safe_float(x.get("count")))
                    for x in (t.get("summary") or []) if isinstance(x, dict)
                }
                pos_map = {
                    str(x.get("position")): int(_safe_float(x.get("count")))
                    for x in (t.get("positions") or []) if isinstance(x, dict)
                }
                tier_map = {
                    str(x.get("tier")): int(_safe_float(x.get("count")))
                    for x in (t.get("rankTier") or []) if isinstance(x, dict)
                }
                daily_kc.append({
                    "date": d_str,
                    "organic_count": sum_map.get("organic", pos_map.get("or", 0)),
                    "advertising_count": sum_map.get("advertising", pos_map.get("sp", 0)),
                    "or_count": pos_map.get("or", 0),
                    "sp_count": pos_map.get("sp", 0),
                    "sb_count": pos_map.get("sb", 0),
                    "sbv_count": pos_map.get("sbv", 0),
                    "ac_count": pos_map.get("ac", 0),
                    "oor_count": pos_map.get("oor", 0),
                    "sor_count": pos_map.get("sor", 0),
                    "head_count": tier_map.get("head", 0),
                    "mid_tail_count": tier_map.get("midTail", 0),
                    "long_tail_count": tier_map.get("longTail", 0),
                    "organic_acq_rate_tier": t.get("organicTrafficAcquisitionRateTier") or [],
                })
            if daily_kc:
                r7 = daily_kc[-7:]
                p7 = daily_kc[-14:-7]
                avg_org_r7 = round(sum(x["organic_count"] for x in r7) / len(r7), 1)
                avg_org_p7 = round(sum(x["organic_count"] for x in p7) / len(p7), 1) if p7 else avg_org_r7
                avg_ad_r7 = round(sum(x["advertising_count"] for x in r7) / len(r7), 1)
                avg_ad_p7 = round(sum(x["advertising_count"] for x in p7) / len(p7), 1) if p7 else avg_ad_r7
                org_delta_pct = round(((avg_org_r7 - avg_org_p7) / avg_org_p7) * 100.0, 2) if avg_org_p7 > 0 else 0.0
                ad_delta_pct = round(((avg_ad_r7 - avg_ad_p7) / avg_ad_p7) * 100.0, 2) if avg_ad_p7 > 0 else 0.0
                result["keyword_count_trend"] = {
                    "latest_date": daily_kc[-1]["date"],
                    "latest_snapshot": daily_kc[-1],
                    "recent_7d_avg_organic_keywords": avg_org_r7,
                    "prior_7d_avg_organic_keywords": avg_org_p7,
                    "organic_keywords_delta_pct": org_delta_pct,
                    "recent_7d_avg_ad_keywords": avg_ad_r7,
                    "prior_7d_avg_ad_keywords": avg_ad_p7,
                    "ad_keywords_delta_pct": ad_delta_pct,
                    "daily_series": daily_kc,
                }

    # 4. get_asin_bsr_trends (14d daily BSR category rank trajectory; only supported on US/CA/UK/DE/FR/IT/ES/JP)
    bsr_res = (
        call_xydc_tool("get_asin_bsr_trends", {
            "asin": asin_up,
            "country": ctry,
            "start_date": start_date,
            "end_date": end_date,
            "user_task": user_task,
            "intent_summary": "查询近14天大类与小类 BSR 排名每日走势",
        })
        if ctry in _BSR_SUPPORTED_COUNTRIES
        else {}
    )
    if isinstance(bsr_res, dict) and "error" not in bsr_res:
        b_data = bsr_res.get("data", {}) if isinstance(bsr_res.get("data"), dict) else {}
        cat_tree = b_data.get("categoryTree") or []
        cat_map = {
            str(c.get("categoryId")): {
                "name": str(c.get("name") or ""),
                "is_root": bool(c.get("root")),
            }
            for c in cat_tree if isinstance(c, dict) and c.get("categoryId")
        }
        raw_b_trends = sorted(
            [t for t in (b_data.get("trends") or []) if isinstance(t, dict) and t.get("date")],
            key=lambda t: str(t.get("date"))[:10],
        )
        by_cat: dict[str, list[tuple[str, int]]] = {}
        for t in raw_b_trends:
            d_str = str(t.get("date"))[:10]
            for v in (t.get("values") or []):
                if isinstance(v, dict) and v.get("categoryId") and v.get("rank") is not None:
                    cid = str(v["categoryId"])
                    rk = int(_safe_float(v["rank"]))
                    if rk > 0:
                        by_cat.setdefault(cid, []).append((d_str, rk))
        cat_summaries = []
        for cid, pts in by_cat.items():
            c_meta = cat_map.get(cid, {"name": cid, "is_root": False})
            r7_pts = [rk for _, rk in pts[-7:]]
            p7_pts = [rk for _, rk in pts[-14:-7]]
            avg_r7 = round(sum(r7_pts) / len(r7_pts), 1) if r7_pts else pts[-1][1]
            avg_p7 = round(sum(p7_pts) / len(p7_pts), 1) if p7_pts else avg_r7
            cat_summaries.append({
                "category_id": cid,
                "category_name": c_meta["name"],
                "is_root": c_meta["is_root"],
                "latest_date": pts[-1][0],
                "latest_rank": pts[-1][1],
                "best_rank_14d": min(rk for _, rk in pts),
                "recent_7d_avg_rank": avg_r7,
                "prior_7d_avg_rank": avg_p7,
                "rank_change_7d": round(avg_r7 - avg_p7, 1),  # negative means rank improved (moved closer to #1)
            })
        cat_summaries.sort(key=lambda x: (1 if x["is_root"] else 0, x["latest_rank"]))
        if cat_summaries:
            result["bsr_trend"] = {
                "leaf_category": next((c for c in cat_summaries if not c["is_root"]), cat_summaries[0]),
                "root_category": next((c for c in cat_summaries if c["is_root"]), None),
                "categories": cat_summaries,
            }

    return result


def _parse_optional_pct(raw: Any) -> float | None:
    """Normalize a rate/percentage field to 0~100% float, returning None when absent or <= 0."""
    if raw is None or isinstance(raw, bool):
        return None
    s = str(raw).strip()
    if not s or s in ("--", "None", "null", "N/A"):
        return None
    has_pct = s.endswith("%")
    s_num = s.replace("%", "").replace(",", "").replace("$", "").strip()
    try:
        v = float(s_num)
    except Exception:
        return None
    if v <= 0.0 or v != v:
        return None
    if has_pct:
        return round(v, 2) if v <= 100.0 else None
    if v <= 1.0:
        return round(v * 100.0, 2)
    return round(v, 2) if v <= 100.0 else None


def _parse_optional_pos_float(raw: Any) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    s = str(raw).strip().replace("$", "").replace(",", "").replace("%", "")
    if not s or s in ("--", "None", "null", "N/A"):
        return None
    try:
        v = float(s)
    except Exception:
        return None
    if v <= 0.0 or v != v:
        return None
    return round(v, 4)


def _parse_optional_pos_int(raw: Any) -> int | None:
    v = _parse_optional_pos_float(raw)
    if v is None:
        return None
    iv = int(round(v))
    return iv if iv > 0 else None


def _pick_nested(obj: dict[str, Any], keys: tuple[str, ...]) -> Any:
    """Lookup candidate keys at top level first, then one level deep inside nested metric dicts."""
    for k in keys:
        if obj.get(k) is not None and str(obj.get(k)).strip() not in ("", "--"):
            return obj.get(k)
    for sub_k in (
        "metrics",
        "searchMetrics",
        "keywordMetrics",
        "conversion",
        "purchase",
        "cpc",
        "bid",
        "bidRange",
        "ppcBid",
        "aba",
        "price",
        "priceInfo",
        "priceDistribution",
        "summary",
        "overview",
        "data",
    ):
        sub = obj.get(sub_k)
        if isinstance(sub, dict):
            for k in keys:
                if sub.get(k) is not None and str(sub.get(k)).strip() not in ("", "--"):
                    return sub.get(k)
    return None


def _parse_keyword_info_response(res: dict[str, Any], fallback_kw: str | None = None) -> dict[str, dict[str, Any]]:
    """Extract normalized keyword market info entries from a get_keyword_info response."""
    if not isinstance(res, dict) or "error" in res:
        return {}
    data_block = res.get("data")
    raw_items: list[dict[str, Any]] = []
    if isinstance(data_block, list):
        raw_items = [x for x in data_block if isinstance(x, dict)]
    elif isinstance(data_block, dict):
        for list_key in ("list", "keywords", "items", "records", "entities"):
            cand = data_block.get(list_key)
            if isinstance(cand, list):
                raw_items = [x for x in cand if isinstance(x, dict)]
                break
        if not raw_items:
            # Handle single keyword object or dict keyed by keyword string
            if any(k in data_block for k in ("keyword", "searchTerm", "search_term", "purchaseRate", "conversionRate", "searchVolume")):
                raw_items = [data_block]
            else:
                for k_str, v_obj in data_block.items():
                    if isinstance(v_obj, dict):
                        item_copy = dict(v_obj)
                        item_copy.setdefault("keyword", k_str)
                        raw_items.append(item_copy)
    elif isinstance(res.get("list"), list):
        raw_items = [x for x in res["list"] if isinstance(x, dict)]
    elif isinstance(res.get("keywords"), list):
        raw_items = [x for x in res["keywords"] if isinstance(x, dict)]

    parsed: dict[str, dict[str, Any]] = {}
    for item in raw_items:
        kw_raw = (
            item.get("keyword")
            or item.get("searchTerm")
            or item.get("search_term")
            or item.get("word")
            or item.get("query")
            or fallback_kw
            or ""
        )
        kw_low = _strip_invisible(str(kw_raw)).lower()
        if not kw_low:
            continue

        market_cvr = _parse_optional_pct(
            _pick_nested(
                item,
                (
                    "purchaseRate",
                    "purchase_rate",
                    "conversionRate",
                    "conversion_rate",
                    "marketCvr",
                    "market_cvr",
                    "cvr",
                    "avgConversionRate",
                    "avg_conversion_rate",
                    "purchaseConversionRate",
                    "orderRate",
                    "order_rate",
                ),
            )
        )
        search_vol = _parse_optional_pos_int(
            _pick_nested(
                item,
                (
                    "monthlySearches",
                    "monthly_searches",
                    "monthlySearchVolume",
                    "searchVolume",
                    "search_volume",
                    "exactSearchVolume",
                    "searches",
                    "searchCount",
                ),
            )
        )
        cpc_raw = _pick_nested(
            item,
            (
                "cpc",
                "avgCpc",
                "avg_cpc",
                "exactBid",
                "suggestedBid",
                "suggested_bid",
                "ppcBid",
                "bid",
                "exact",
                "median",
                "mid",
            ),
        )
        cpc_val = _parse_optional_pos_float(cpc_raw)
        if cpc_val is not None:
            cpc_val = round(cpc_val, 2)
        click_conc = _parse_optional_pct(
            _pick_nested(
                item,
                (
                    "clickConcentration",
                    "click_concentration",
                    "top3ClickShare",
                    "top3_click_share",
                    "clickShareTop3",
                    "monopolyClickRate",
                ),
            )
        )
        aba_rank = _parse_optional_pos_int(
            _pick_nested(
                item,
                (
                    "abaRank",
                    "aba_rank",
                    "searchFrequencyRank",
                    "search_frequency_rank",
                    "searchRank",
                    "rank",
                ),
            )
        )
        avg_price_raw = _pick_nested(
            item,
            (
                "avgPrice",
                "avg_price",
                "medianPrice",
                "median_price",
                "averagePrice",
                "average_price",
                "meanPrice",
                "marketPrice",
                "market_price",
                "sellingPrice",
                "selling_price",
            ),
        )
        avg_price_val = _parse_optional_pos_float(avg_price_raw)
        if avg_price_val is None:
            for p_sub_k in ("price", "priceInfo", "priceDistribution"):
                p_sub = item.get(p_sub_k)
                if isinstance(p_sub, dict):
                    for pk in ("avgPrice", "avg_price", "medianPrice", "median_price", "avg", "median", "mid", "display", "value"):
                        cand_p = _parse_optional_pos_float(p_sub.get(pk))
                        if cand_p is not None:
                            avg_price_val = cand_p
                            break
                elif p_sub_k == "price":
                    cand_p = _parse_optional_pos_float(p_sub)
                    if cand_p is not None:
                        avg_price_val = cand_p
                if avg_price_val is not None:
                    break
        if avg_price_val is not None:
            avg_price_val = round(avg_price_val, 2)
        parsed[kw_low] = {
            "keyword": kw_low,
            "market_cvr": market_cvr,
            "search_volume": search_vol,
            "monthly_searches": search_vol,
            "cpc": cpc_val,
            "avg_price": avg_price_val,
            "click_concentration": click_conc,
            "aba_rank": aba_rank,
            "source": "xydc_get_keyword_info",
        }
    return parsed


def fetch_keyword_market_info(
    keywords: list[str],
    country: str = "US",
    max_keywords: int = 12,
    anchor_date: str | None = None,
    user_task: str | None = None,
    timeout: int = 40,
) -> dict[str, Any]:
    """Fetch optional keyword-level market CVR / search volume / CPC from xydc-mcp `get_keyword_info`.

    Credit-safe (1 Credit/keyword; NEVER invokes 500-credit `generate_category_insight_resource`).
    Deduplicates and caps input to `max_keywords` (default 12, hard ceiling 20), gracefully degrades
    per keyword on API/network/quota failures without raising, and normalizes `market_cvr` to 0~100%.

    Returns:
      {
        "fetched_at": "<YYYY-MM-DD>",
        "country": "<COUNTRY>",
        "keywords": {
          "<kw_lower>": {
            "keyword": "<kw_lower>",
            "market_cvr": float | None,
            "search_volume": int | None,
            "monthly_searches": int | None,
            "cpc": float | None,
            "avg_price": float | None,
            "click_concentration": float | None,
            "aba_rank": int | None,
            "source": "xydc_get_keyword_info",
          }
        }
      }
      or `{}` if no keywords were queried / all calls failed.
    """
    ctry = (country or "US").strip().upper()
    cap = max(0, min(int(max_keywords or 12), 20))
    if cap == 0 or not keywords:
        return {}

    clean_kws: list[str] = []
    seen: set[str] = set()
    for raw_kw in keywords:
        kw_clean = re.sub(r"\s+", " ", _strip_invisible(str(raw_kw or ""))).strip().lower()
        if not kw_clean or len(kw_clean) < 2 or kw_clean in seen:
            continue
        if re.fullmatch(r"b0[0-9a-z]{8}", kw_clean):
            continue
        seen.add(kw_clean)
        clean_kws.append(kw_clean)
        if len(clean_kws) >= cap:
            break

    if not clean_kws:
        return {}

    fetched_ymd = (anchor_date or date.today().isoformat())[:10]
    task_str = user_task or f"查询 {ctry} 站点候选核心词市场转化率(CVR)与搜索体量用于精准收割经济性校验"
    intent_str = "批量获取候选词市场转化率、月搜索量、参考CPC与点击集中度"

    kw_map: dict[str, dict[str, Any]] = {}
    try:
        # 1. Try single batched call first (1 Credit/keyword, minimum HTTP roundtrips)
        batch_res = call_xydc_tool(
            "get_keyword_info",
            {
                "country": ctry,
                "keywords": clean_kws,
                "user_task": task_str,
                "intent_summary": intent_str,
            },
            timeout=timeout,
        )
        if isinstance(batch_res, dict) and "error" not in batch_res:
            kw_map.update(_parse_keyword_info_response(batch_res))
        else:
            err_msg = str((batch_res or {}).get("error") or "")
            # If auth token is completely missing or all accounts exhausted, skip per-keyword retries
            is_fatal_auth = "Missing xydc-mcp" in err_msg or _is_failover_error(
                batch_res if isinstance(batch_res, dict) else {}, None, True
            )[0]
            if is_fatal_auth or len(clean_kws) <= 1:
                if err_msg:
                    print(f"[xydc-mcp] Optional get_keyword_info skipped: {err_msg}")
            else:
                # Graceful per-keyword fallback so one bad term does not discard the whole batch
                for kw in clean_kws:
                    try:
                        single_res = call_xydc_tool(
                            "get_keyword_info",
                            {
                                "country": ctry,
                                "keywords": [kw],
                                "user_task": task_str,
                                "intent_summary": intent_str,
                            },
                            timeout=timeout,
                        )
                        if isinstance(single_res, dict) and "error" not in single_res:
                            kw_map.update(_parse_keyword_info_response(single_res, fallback_kw=kw))
                        elif isinstance(single_res, dict):
                            should_stop, _ = _is_failover_error(single_res, None, True)
                            if should_stop:
                                break
                    except Exception:
                        continue
    except Exception as exc:
        print(f"[xydc-mcp] Optional get_keyword_info degraded gracefully: {exc}")

    if not kw_map:
        return {}

    return {
        "fetched_at": fetched_ymd,
        "country": ctry,
        "keywords": kw_map,
    }


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Usage: python xydc_client.py --check-quota | <ASIN> [COUNTRY]")
        sys.exit(1)

    if sys.argv[1] in ("--check-quota", "--quota"):
        cfgs = resolve_xydc_configs()
        if not cfgs:
            print("[xydc-mcp] No xydc-mcp accounts configured.")
            sys.exit(1)
        for acc in cfgs:
            q = check_account_quota(acc)
            wk = q.get("weekly") or {}
            mo = q.get("monthly") or {}
            print(
                f"  [{q['name']}] ok={q['ok']} callable={q['callable']} "
                f"totalAvailable={q['total_available']} maxSingleCall={q['max_single_call']} "
                f"weekly={wk.get('remaining')}/{wk.get('limit')} (reset {wk.get('resetTime')}) "
                f"monthly={mo.get('remaining')}/{mo.get('limit')} restrictions={q['restrictions']}"
            )
        sys.exit(0)

    asin_arg = sys.argv[1]
    country_arg = sys.argv[2] if len(sys.argv) > 2 else "US"
    res = fetch_asin_keyword_ranks(asin_arg, country=country_arg)
    print(f"Total ranks mapped for {asin_arg}: {len(res)}")
    for k in list(res.keys())[:10]:
        v = res[k]
        print(
            f"  {k:30s} | OR: {str(v['organic_rank']):4s} (p{str(v['organic_page'])}) "
            f"| SP: {str(v['sp_rank']):4s} (p{str(v['sp_page'])}) "
            f"| OrTraf: {v['organic_traffic']} | AdTraf: {v['ad_traffic']}"
        )
