# -*- coding: utf-8 -*-
"""Fetch Lingxing listing, stock, multi-window ads reports, real placement reports,
daily USD product performance, operation logs, dayparting, and profit intelligence for one ASIN + country."""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lx_client as lx
import v2_policy as v2p

COUNTRY_ALIASES = {
    "美国": "US", "usa": "US", "us": "US", "amazon.com": "US",
    "英国": "UK", "gb": "UK", "uk": "UK", "amazon.co.uk": "UK",
    "德国": "DE", "de": "DE",
    "法国": "FR", "fr": "FR",
    "意大利": "IT", "it": "IT",
    "西班牙": "ES", "es": "ES",
    "日本": "JP", "jp": "JP",
    "加拿大": "CA", "ca": "CA",
    "墨西哥": "MX", "mx": "MX",
    "澳洲": "AU", "澳大利亚": "AU", "au": "AU",
    "巴西": "BR", "br": "BR",
    "荷兰": "NL", "nl": "NL",
    "瑞典": "SE", "se": "SE",
    "波兰": "PL", "pl": "PL",
    "土耳其": "TR", "tr": "TR",
}

DEFAULT_CONCURRENCY = 6


def save(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def normalize_country(raw: str) -> str:
    key = (raw or "").strip()
    return COUNTRY_ALIASES.get(key.lower(), key.upper())


def report_window(days: int, country: str = "US", now_utc: datetime | None = None) -> str:
    """BUGFIX-3: Compute report window ending at T-1 in the marketplace's local timezone (never host UTC+8)."""
    end = v2p.marketplace_yesterday_date(country=country, now_utc=now_utc)
    start = end - timedelta(days=days - 1)
    return f"{start.isoformat()} - {end.isoformat()}"


def get_multi_windows(macro_days: int = 30, country: str = "US", now_utc: datetime | None = None) -> dict[str, str]:
    """Calculate date windows for macro 30d baseline, 14d/7d conversion windows, and 3d micro slice
    (all ending T-1 in the marketplace's local timezone, e.g. America/Los_Angeles for US)."""
    yesterday = v2p.marketplace_yesterday_date(country=country, now_utc=now_utc)
    return {
        "macro_30d": f"{(yesterday - timedelta(days=macro_days - 1)).isoformat()} - {yesterday.isoformat()}",
        "recent_14d": f"{(yesterday - timedelta(days=13)).isoformat()} - {yesterday.isoformat()}",
        "recent_7d": f"{(yesterday - timedelta(days=6)).isoformat()} - {yesterday.isoformat()}",
        "recent_3d": f"{(yesterday - timedelta(days=2)).isoformat()} - {yesterday.isoformat()}",
    }


def split_window(window: str) -> tuple[str, str] | None:
    parts = [p.strip() for p in (window or "").split(" - ")]
    if len(parts) < 2 or not parts[0] or not parts[1]:
        return None
    return parts[0], parts[1]


# ==============================================================================
# PARALLEL FETCH ENGINE
# ==============================================================================

@dataclass
class FetchSpec:
    """One independent endpoint pull: what to call, where to save it, is it fatal if it fails."""
    key: str
    filename: str
    fetch: Callable[[], list[dict]]
    required: bool = False


def dedup_entity_rows(rows: list[dict], id_field: str) -> list[dict]:
    """BUGFIX-18 (N5): Deduplicate paginated report rows sharing the same entity ID
    (e.g. targets.json overlapping page boundary target_id duplicates), preserving summary/total rows without IDs.
    """
    if not isinstance(rows, list):
        return rows
    out: list[dict] = []
    seen: dict[str, int] = {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        eid = str(r.get(id_field) or "").strip()
        if not eid or eid in ("0", "None", "null"):
            out.append(r)
            continue
        if eid in seen:
            prev_idx = seen[eid]
            prev_r = out[prev_idx]
            # Prefer enabled state or higher spend/impressions if duplicate row differs
            new_score = (
                1 if str(r.get("state") or "").lower().strip() == "enabled" else 0,
                _safe_num(r.get("spends")),
                _safe_num(r.get("impressions")),
            )
            prev_score = (
                1 if str(prev_r.get("state") or "").lower().strip() == "enabled" else 0,
                _safe_num(prev_r.get("spends")),
                _safe_num(prev_r.get("impressions")),
            )
            if new_score > prev_score:
                out[prev_idx] = r
            continue
        seen[eid] = len(out)
        out.append(r)
    return out


_SPEC_DEDUP_ID_FIELDS = {
    "targets": "target_id",
    "targets_14d": "target_id",
    "targets_7d": "target_id",
    "targets_3d": "target_id",
    "keywords": "keyword_id",
    "keywords_14d": "keyword_id",
    "keywords_7d": "keyword_id",
    "keywords_3d": "keyword_id",
    "campaigns": "campaign_id",
    "campaigns_14d": "campaign_id",
    "campaigns_7d": "campaign_id",
    "campaigns_3d": "campaign_id",
}


def run_specs(specs: list[FetchSpec], outdir: Path, max_workers: int = DEFAULT_CONCURRENCY) -> dict[str, int]:
    """Run independent endpoint pulls concurrently, then save each result in the main thread."""
    counts: dict[str, int] = {}
    if not specs:
        return counts

    workers = max(1, min(max_workers, len(specs)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [(spec, pool.submit(spec.fetch)) for spec in specs]
        for spec, fut in futures:
            try:
                rows = fut.result()
            except Exception as exc:
                if spec.required:
                    raise
                print(f"Warning: could not fetch {spec.key}: {exc}", file=sys.stderr)
                continue
            dedup_id = _SPEC_DEDUP_ID_FIELDS.get(spec.key)
            if dedup_id and isinstance(rows, list):
                rows = dedup_entity_rows(rows, dedup_id)
            save(outdir / spec.filename, rows)
            counts[spec.key] = len(rows) if isinstance(rows, list) else 1
    return counts


def shops_for_country(country: str) -> list[dict]:
    payload = lx.action("ad_auth_shops", {})
    return [
        row for row in lx.rows(payload)
        if str(row.get("country") or "").upper() == country
        and row.get("real_status") not in (0, "0", False)
    ]


def listing_lookup(sid: Any, asin: str) -> list[dict]:
    last = None
    for pvi in ("0", ""):
        payload = lx.action("erp_listing", {
            "offset": 0,
            "length": 20,
            "pvi_ids": pvi,
            "sids": str(sid),
            "search_field": "asin",
            "search_value": [asin],
            "exact_search": "1",
        })
        last = payload
        found = lx.rows(payload)
        if found:
            return found
    return lx.rows(last) if last else []


def infer_shop_hint_from_portfolio(portfolio: str | None) -> str | None:
    """Infer shop alias hint encoded in portfolio naming conventions (e.g., DL2507US -> dilu, -Q- / QF -> quafe, GD -> gdor)."""
    if not portfolio:
        return None
    p = portfolio.strip().upper()
    if re.search(r"(?:^|[-_])DL\d*", p) or "DILU" in p:
        return "dilu"
    if re.search(r"(?:^|[-_])(?:QF\d*|Q)(?:[-_]|$)", p) or "QUAFE" in p:
        return "quafe"
    if re.search(r"(?:^|[-_])GD\d*", p) or "GDOR" in p:
        return "gdor"
    return None


def base_report_params(profile_id: str, window: str, extra: dict | None = None) -> dict:
    params = {
        "report_date": window,
        "profile_ids": [str(profile_id)],
        "page": 1,
        "length": 100,
        "sort_field": "spends",
        "sort_type": "desc",
    }
    if extra:
        params.update(extra)
    return params


def resolve_portfolio_id(portfolio: str, profile_id: str, window: str) -> str | None:
    """Resolve a portfolio name to its id, falling back to the campaign report."""
    pf_text = portfolio.strip()
    if pf_text.isdigit():
        return pf_text
    needle = pf_text.lower()

    try:
        pfs = lx.paginate("ad_portfolio_report_shop", base_report_params(profile_id, window))
    except Exception:
        pfs = []
    names = [(str(p.get("name") or p.get("portfolio_name") or "").strip(), p) for p in pfs]
    for exact in (True, False):
        for pname, p in names:
            hit = (needle == pname.lower()) if exact else (needle in pname.lower())
            if pname and hit:
                return str(p.get("portfolio_id") or p.get("key"))

    try:
        campaigns = lx.paginate("ad_campaign_report", base_report_params(profile_id, window))
    except Exception:
        return None
    for c in campaigns:
        c_pname = str(c.get("portfolio_name") or "").strip().lower()
        if c_pname and needle in c_pname and c.get("portfolio_id"):
            return str(c["portfolio_id"])
    return None


def _probe_shop_sales_usd(sid: Any, asin: str, window: str | None) -> float:
    bounds = split_window(window or report_window(30))
    if not bounds:
        return 0.0
    try:
        res = lx.action("query_product_performance_asin_lists", {
            "sids": str(sid),
            "search_field": "asin",
            "search_value": [asin],
            "start_date": bounds[0],
            "end_date": bounds[1],
            "currency_code": "USD",
            "offset": 0,
            "length": 5,
        })
        rows = lx.rows(res)
        if rows:
            return float(rows[0].get("amount") or rows[0].get("sales_amount") or 0.0)
    except Exception:
        pass
    return 0.0


def resolve_shop(
    asin: str,
    country: str,
    shop: str | None,
    portfolio: str | None = None,
    window: str | None = None,
) -> dict:
    all_country_shops = shops_for_country(country)
    if not all_country_shops:
        raise lx.LingxingError(f"No Lingxing ads shops for country {country}")

    candidates = list(all_country_shops)
    if shop:
        needle = shop.strip().lower()
        matched = [r for r in candidates if needle in str(r.get("alias") or "").lower()]
        if matched:
            candidates = matched

    hits: list[tuple[dict, dict]] = []
    for row in candidates:
        items = listing_lookup(row.get("sid"), asin)
        if items:
            # Prefer non-deleted FBA listing row when multiple SKUs share the ASIN in one shop
            best_item = sorted(
                items,
                key=lambda it: (
                    1 if str(it.get("status") or "") == "1" else 0,
                    1 if str(it.get("fulfillment_channel_type") or "").upper() == "FBA" else 0,
                    float(it.get("afn_fulfillable_quantity") or 0),
                ),
                reverse=True,
            )[0]
            hits.append((row, best_item))

    # Also check all country shops to detect cross-shop shared ASINs even if --shop was passed
    shared_shop_aliases: list[str] = []
    if len(all_country_shops) > 1:
        if shop:
            for row in all_country_shops:
                alias = str(row.get("alias") or "")
                if any(row.get("sid") == h[0].get("sid") for h in hits):
                    shared_shop_aliases.append(alias)
                else:
                    try:
                        if listing_lookup(row.get("sid"), asin):
                            shared_shop_aliases.append(alias)
                    except Exception:
                        pass
        else:
            shared_shop_aliases = [str(h[0].get("alias") or "") for h in hits]

    if len(hits) == 1:
        shop_row, listing = hits[0]
        return {
            "shop": shop_row,
            "listing": listing,
            "candidates": len(candidates),
            "shared_shops": shared_shop_aliases,
        }

    if len(hits) > 1:
        if shop:
            shop_row, listing = hits[0]
            return {
                "shop": shop_row,
                "listing": listing,
                "candidates": len(hits),
                "shared_shops": shared_shop_aliases,
                "note": "multiple hits, used explicit --shop match",
            }

        win = window or report_window(30)
        # Disambiguate 1: Which shop actually owns the requested portfolio?
        if portfolio:
            for s_row, l_row in hits:
                pf_id = resolve_portfolio_id(portfolio, str(s_row.get("profile_id")), win)
                if pf_id:
                    return {
                        "shop": s_row,
                        "listing": l_row,
                        "candidates": len(hits),
                        "shared_shops": shared_shop_aliases,
                        "resolved_portfolio_id": pf_id,
                        "note": f"multi-shop ASIN {shared_shop_aliases}; matched portfolio owner {s_row.get('alias')}",
                    }
            # Disambiguate 2: Portfolio name hint (DL -> dilu, QF/-Q- -> quafe, GD -> gdor)
            hint = infer_shop_hint_from_portfolio(portfolio)
            if hint:
                hint_hits = [h for h in hits if hint in str(h[0].get("alias") or "").lower()]
                if len(hint_hits) == 1:
                    s_row, l_row = hint_hits[0]
                    return {
                        "shop": s_row,
                        "listing": l_row,
                        "candidates": len(hits),
                        "shared_shops": shared_shop_aliases,
                        "note": f"multi-shop ASIN {shared_shop_aliases}; matched portfolio shop hint '{hint}' -> {s_row.get('alias')}",
                    }

        # Disambiguate 3: Pick shop with highest active 30d USD sales on this ASIN
        scored_hits = []
        for s_row, l_row in hits:
            sales_usd = _probe_shop_sales_usd(s_row.get("sid"), asin, win)
            fba_qty = float(l_row.get("afn_fulfillable_quantity") or 0.0)
            scored_hits.append((sales_usd, fba_qty, s_row, l_row))
        scored_hits.sort(key=lambda x: (x[0], x[1]), reverse=True)
        if scored_hits[0][0] > 0 or scored_hits[0][1] > 0:
            _, _, s_row, l_row = scored_hits[0]
            return {
                "shop": s_row,
                "listing": l_row,
                "candidates": len(hits),
                "shared_shops": shared_shop_aliases,
                "note": f"multi-shop ASIN {shared_shop_aliases}; auto-selected primary revenue shop {s_row.get('alias')}",
            }

        aliases = [str(h[0].get("alias")) for h in hits]
        raise lx.LingxingError(
            f"ASIN {asin} exists in multiple {country} shops: {aliases}. Pass --shop."
        )

    if shop and candidates:
        return {
            "shop": candidates[0],
            "listing": None,
            "candidates": len(candidates),
            "shared_shops": shared_shop_aliases,
            "note": "listing miss, used named shop",
        }

    # Fallback when listing not in erp_listing (e.g. archived/cross-shop brand ads) but portfolio owner exists
    if portfolio:
        win = window or report_window(30)
        hint = infer_shop_hint_from_portfolio(portfolio)
        ordered = sorted(
            candidates,
            key=lambda r: (0 if (hint and hint in str(r.get("alias") or "").lower()) else 1),
        )
        for s_row in ordered:
            pf_id = resolve_portfolio_id(portfolio, str(s_row.get("profile_id")), win)
            if pf_id:
                return {
                    "shop": s_row,
                    "listing": None,
                    "candidates": len(candidates),
                    "shared_shops": shared_shop_aliases,
                    "resolved_portfolio_id": pf_id,
                    "note": f"listing miss, matched portfolio owner {s_row.get('alias')}",
                }

    aliases = [str(r.get("alias")) for r in candidates]
    raise lx.LingxingError(
        f"ASIN {asin} not found via erp_listing in {country} shops {aliases}. Pass --shop if it is advertised."
    )


def probe_campaign_count(profile_id: str, window: str, extra: dict | None = None) -> int:
    """One cheap single-page call to decide whether the SKU filter is too narrow."""
    params = base_report_params(profile_id, window, extra)
    params["length"] = 20
    rows = lx.rows(lx.action("ad_campaign_report", params))
    return len([r for r in rows if r.get("name") or r.get("campaign_id")])


def _fetch_sp_placement_rows(profile_id: str, window: str, portfolio_id: str | None = None) -> list[dict]:
    """Fetch ground-truth SP campaign placement performance (TOS / Detail Page / Other / Off-Amazon)."""
    params: dict[str, Any] = {
        "profile_id": str(profile_id),
        "report_date": window,
        "page": 1,
        "length": 100,
    }
    if portfolio_id:
        params["portfolio_id"] = [str(portfolio_id)]
    rows = lx.paginate("get_sp_campaign_placement_report", params, max_pages=15)
    # Drop summary rows that have no campaign_id/campaign_name
    return [r for r in rows if r.get("campaign_id") or r.get("campaign_name")]


def build_report_specs(
    profile_id: str,
    windows: dict[str, str],
    sku: str | None = None,
    asin: str | None = None,
    portfolio_id: str | None = None,
) -> list[FetchSpec]:
    """Describe every ads report pull as data so they can run in parallel."""
    pid = str(profile_id)
    w30 = windows["macro_30d"]
    w14 = windows.get("recent_14d")
    w7 = windows["recent_7d"]
    w3 = windows["recent_3d"]

    sku_extra = {"sku": [sku]} if sku else {}
    pid_int = int(pid) if pid.isdigit() else pid

    def paginated(tool_id: str, params: dict, max_pages: int = 20) -> Callable[[], list[dict]]:
        return lambda: lx.paginate(tool_id, params, max_pages=max_pages)

    camp_extra = dict(sku_extra)
    if portfolio_id:
        camp_extra["portfolio_id"] = str(portfolio_id)

    grp_extra = {"with_ring": 0, **sku_extra}
    if portfolio_id:
        grp_extra["portfolio_id"] = [str(portfolio_id)]

    # MCP-4 (A-04): ad_campaign_keyword_report schema does NOT accept `sku`; pass portfolio_id only
    kw_extra: dict[str, Any] = {}
    if portfolio_id:
        kw_extra["portfolio_id"] = [str(portfolio_id)]

    st_extra = {"length": 100, "with_translation": 1, **({"sku": sku} if sku else {})}
    if portfolio_id:
        st_extra["portfolio_id"] = [str(portfolio_id)]

    tg_extra = {"with_ring": 0, "length": "100"}
    if portfolio_id:
        tg_extra["portfolio_id"] = [str(portfolio_id)]

    prod_params: dict[str, Any] = {
        "report_date": w30,
        "profile_id": pid_int,
        "page": 1,
        "length": 100,
        "sort_field": "spends",
        "sort_type": "desc",
        "with_ring": False,
    }
    if portfolio_id:
        prod_params["portfolio_id"] = [str(portfolio_id)]

    specs = [
        ("campaigns", "campaign_report.json", "ad_campaign_report", base_report_params(pid, w30, camp_extra), 20, True),
        ("campaigns_7d", "campaign_report_7d.json", "ad_campaign_report", base_report_params(pid, w7, camp_extra), 20, False),
        ("campaigns_3d", "campaign_report_3d.json", "ad_campaign_report", base_report_params(pid, w3, camp_extra), 20, False),
        ("groups", "ad_groups.json", "ad_campaign_group_report", base_report_params(pid, w30, grp_extra), 20, True),
        ("keywords", "keywords.json", "ad_campaign_keyword_report", base_report_params(pid, w30, kw_extra), 20, True),
        ("keywords_7d", "keywords_7d.json", "ad_campaign_keyword_report", base_report_params(pid, w7, kw_extra), 20, False),
        ("keywords_3d", "keywords_3d.json", "ad_campaign_keyword_report", base_report_params(pid, w3, kw_extra), 20, False),
        ("search_terms", "search_terms.json", "ad_campaign_search_term_report", base_report_params(pid, w30, st_extra), 40, True),
        ("search_terms_7d", "search_terms_7d.json", "ad_campaign_search_term_report", base_report_params(pid, w7, st_extra), 25, False),
        ("targets", "targets.json", "ad_campaign_targeting_report", base_report_params(pid, w30, tg_extra), 20, True),
        ("targets_7d", "targets_7d.json", "ad_campaign_targeting_report", base_report_params(pid, w7, tg_extra), 20, False),
        ("targets_3d", "targets_3d.json", "ad_campaign_targeting_report", base_report_params(pid, w3, tg_extra), 20, False),
        ("product_ads", "product_ads.json", "ad_campaign_product_report", prod_params, 15, True),
        ("portfolios", "portfolios.json", "ad_portfolio_report_shop", base_report_params(pid, w30), 20, True),
    ]
    if w14:
        specs.extend([
            ("campaigns_14d", "campaign_report_14d.json", "ad_campaign_report", base_report_params(pid, w14, camp_extra), 20, False),
            ("keywords_14d", "keywords_14d.json", "ad_campaign_keyword_report", base_report_params(pid, w14, kw_extra), 20, False),
            ("search_terms_14d", "search_terms_14d.json", "ad_campaign_search_term_report", base_report_params(pid, w14, st_extra), 30, False),
            ("targets_14d", "targets_14d.json", "ad_campaign_targeting_report", base_report_params(pid, w14, tg_extra), 20, False),
        ])
    out = [
        FetchSpec(key=key, filename=fname, fetch=paginated(tool, params, pages), required=req)
        for key, fname, tool, params, pages, req in specs
    ]

    # Real SP Campaign Placement Reports (30d macro + 7d fresh)
    out.append(FetchSpec(
        key="placement_report",
        filename="placement_report.json",
        fetch=lambda: _fetch_sp_placement_rows(pid, w30, portfolio_id),
        required=False,
    ))
    out.append(FetchSpec(
        key="placement_report_7d",
        filename="placement_report_7d.json",
        fetch=lambda: _fetch_sp_placement_rows(pid, w7, portfolio_id),
        required=False,
    ))

    # Keyword Analysis (ABA search rank / search volume) — MCP-4 (A-05): asin/msku either-or required & <=31d span clamp
    bounds = split_window(w30)
    asin_clean = str(asin).strip() if asin else ""
    sku_clean = str(sku).strip() if sku else ""
    if bounds and (asin_clean or sku_clean):
        ka_start, ka_end = bounds[0], bounds[1]
        try:
            d_s = datetime.strptime(ka_start[:10], "%Y-%m-%d").date()
            d_e = datetime.strptime(ka_end[:10], "%Y-%m-%d").date()
            if (d_e - d_s).days > 30:
                ka_start = (d_e - timedelta(days=30)).isoformat()
        except Exception:
            pass
        ka_params: dict[str, Any] = {
            "start_date": ka_start,
            "end_date": ka_end,
            "profile_id": pid_int,
            "limit": 100,
        }
        if asin_clean:
            ka_params["asin"] = [asin_clean]
        else:
            ka_params["msku"] = [sku_clean]
        out.append(FetchSpec(
            key="keyword_analysis",
            filename="keyword_analysis.json",
            fetch=paginated("advertising_ad_analyze_keyword", ka_params, 20),
        ))
    return out


def _fetch_operate_logs(sid: str, sku: str | None, asin: str, start_date: str, end_date: str) -> list[dict]:
    """Fetch Listing & operational logs (price edits, copy edits, inventory/ad events) to isolate non-ad confounders."""
    combined: list[dict] = []
    try:
        res_a = lx.action("analytics_log_list_v2", {
            "start_date": start_date,
            "end_date": end_date,
            "summary_type": "asin",
            "search_field": "asin",
            "search_value": [asin],
            "sids": [str(sid)],
            "page_size": 100,
            "offset": 0,
        })
        for row in lx.rows(res_a):
            combined.append({"source": "analytics_log_list_v2", "payload": row})
    except Exception:
        pass

    if sku:
        try:
            res_s = lx.action("sales_operate_log_list", {
                "store_id": str(sid),
                "msku": str(sku),
                "operate_time_start": f"{start_date} 00:00:00",
                "operate_time_end": f"{end_date} 23:59:59",
                "offset": 0,
                "length": 50,
            })
            for row in lx.rows(res_s):
                combined.append({"source": "sales_operate_log_list", "payload": row})
        except Exception:
            pass
    return combined


def build_advanced_specs(sid: str, sku: str | None, asin: str, window: str) -> list[FetchSpec]:
    """Dayparting (hourly/weekly), USD product traffic performance (summary + daily), operation logs, and real profit."""
    bounds = split_window(window)
    if not bounds:
        return []
    start_date, end_date = bounds

    def single(tool_id: str, params: dict) -> Callable[[], list[dict]]:
        return lambda: lx.rows(lx.action(tool_id, params))

    specs: list[FetchSpec] = []
    if sku:
        for key, fname, group in (
            ("hourly_dayparting", "order_analysis_hourly.json", "hourly"),
            ("weekly_dayparting", "order_analysis_weekly.json", "weekly"),
        ):
            specs.append(FetchSpec(key=key, filename=fname, fetch=single("advertising_order_analysis_list", {
                "sid": str(sid),
                "sku": [sku],
                "start_date": start_date,
                "end_date": end_date,
                "group_type": group,
            })))

    # 30-day aggregate ASIN performance in explicit USD (fixes previous CNY default!)
    specs.append(FetchSpec(
        key="product_performance",
        filename="product_performance.json",
        fetch=single("query_product_performance_asin_lists", {
            "sids": str(sid),
            "search_field": "asin",
            "search_value": [asin],
            "start_date": start_date,
            "end_date": end_date,
            "currency_code": "USD",
            "summary_field": "asin",
            "offset": 0,
            "length": 10,
        }),
    ))

    # Daily USD ASIN trajectory (7d vs prior-7d sales, organic orders, sessions, Buy Box %, price, BSR, SB/SBV/SD costs)
    specs.append(FetchSpec(
        key="product_performance_daily",
        filename="product_performance_daily.json",
        fetch=single("query_product_performance_asin_lists", {
            "sids": str(sid),
            "search_field": "asin",
            "search_value": [asin],
            "start_date": start_date,
            "end_date": end_date,
            "date_view_type": "day",
            "date_view_order_type": 1,
            "currency_code": "USD",
            "summary_field": "asin",
            "offset": 0,
            "length": 120,
        }),
    ))

    # Real financial order profit (returns one row per store in `sids`, allowing both store-exact and cross-shop P&L)
    specs.append(FetchSpec(
        key="order_profit",
        filename="order_profit.json",
        fetch=single("query_order_profit_list", {
            "start_date": start_date,
            "end_date": end_date,
            "currency_type": "USD",
            "summary_field": "asin",
            "turn_on_summary": "0",
            "sort_type": "desc",
            "length": "20",
            "offset": "0",
            "source_service": "mcp",
            "external_service_mark": 1,
            "search_field": "asin",
            "search_value": [asin],
        }),
    ))

    # Listing & operational logs (price changes, title/copy edits, ad/stock events)
    specs.append(FetchSpec(
        key="operate_logs",
        filename="operate_logs.json",
        fetch=lambda: _fetch_operate_logs(sid, sku, asin, start_date, end_date),
    ))
    return specs


def filter_asin_campaigns(product_ads: list[dict], asin: str) -> set[str]:
    names = set()
    needle = asin.strip().upper()
    for row in product_ads:
        row_asin = str(row.get("asin") or row.get("advertised_asin") or "").upper()
        if needle and needle == row_asin:
            if row.get("campaign_name"):
                names.add(row["campaign_name"])
            if row.get("campaign_id"):
                names.add(str(row["campaign_id"]))
    return names


def log_fetch_history(db_dir: str | None, outdir: Path, meta: dict) -> None:
    db_root = Path(db_dir) if db_dir else None
    if db_root is None:
        for candidate in (Path("db"), outdir.parent / "db", outdir.parent.parent / "db"):
            if candidate.exists():
                db_root = candidate
                break
    if db_root is None or not db_root.exists():
        return
    daily_rec_dir = db_root / "daily_records"
    try:
        daily_rec_dir.mkdir(parents=True, exist_ok=True)
        log_line = json.dumps({
            "fetched_at": meta["fetched_at"],
            "asin": meta["asin"],
            "country": meta["country"],
            "sid": meta.get("sid"),
            "shop_alias": meta.get("shop_alias"),
            "portfolio_id": meta["portfolio_id"],
            "outdir": str(outdir),
            "counts": meta["counts"],
        }, ensure_ascii=False)
        with open(daily_rec_dir / "fetch_history.jsonl", "a", encoding="utf-8") as f:
            f.write(log_line + "\n")
    except Exception:
        pass


def _select_store_profit_row(prof_data: Any, sid: str) -> dict:
    if isinstance(prof_data, dict):
        return prof_data
    if not isinstance(prof_data, list) or not prof_data:
        return {}
    sid_str = str(sid or "").strip()
    if sid_str:
        for r in prof_data:
            if not isinstance(r, dict):
                continue
            r_sids = [str(x) for x in (r.get("sids") or [])]
            if sid_str in r_sids or str(r.get("sid") or "") == sid_str:
                return r
    return prof_data[0] if isinstance(prof_data[0], dict) else {}


def probe_deal_and_promotions(
    asin: str,
    country: str,
    sid: str,
    msku: str | None,
    window: str,
    outdir: Path,
    days: int = 30,
) -> dict:
    """Probe Deal / Lightning Deal / Promotion & Price markers across xydc-mcp and LingXing-MCP."""
    bounds = split_window(window)
    start_date, end_date = bounds if bounds else ("", "")

    deal_info: dict[str, Any] = {
        "asin": asin,
        "country": country,
        "anchor_date": end_date,
        "has_deal_history": False,
        "is_active_deal": False,
        "is_deal_transition": False,
        "days_since_last_deal": None,
        "last_deal_date": None,
        "deal_days": [],
        "coupon_days": [],
        "prime_days": [],
        "promotion_days": [],
        "price_summary": {},
        "rating_summary": {},
        "sec_kill_records": [],
        "prime_discount_records": [],
        "coupon_records": [],
        "promotional_listing_records": [],
        "financial_promotions": {
            "promotion_discount": 0.0,
            "promotion_amount": 0.0,
            "promotion_volume": 0,
            "sp_discount": 0.0,
            "promotion_fee": 0.0,
        },
        "summary_badge": "NONE",
        "summary_desc": "近期无活跃秒杀/促销活动记录",
    }

    # 1. Probe Xiyou Dongcha (xydc-mcp) get_asin_info_trends anchored to report end_date
    try:
        import xydc_client as xydc
        xydc_deal = xydc.fetch_asin_deal_trends(asin, country=country, days=days, anchor_date=end_date or None)
        if xydc_deal:
            deal_info["deal_days"] = xydc_deal.get("deal_days", [])
            deal_info["coupon_days"] = xydc_deal.get("coupon_days", [])
            deal_info["prime_days"] = xydc_deal.get("prime_days", [])
            deal_info["promotion_days"] = xydc_deal.get("promotion_days", [])
            deal_info["price_summary"] = xydc_deal.get("price_summary", {})
            deal_info["rating_summary"] = xydc_deal.get("rating_summary", {})
            deal_info["last_deal_date"] = xydc_deal.get("last_deal_date")
            deal_info["days_since_last_deal"] = xydc_deal.get("days_since_last_deal")
            if xydc_deal.get("has_deal_history"):
                deal_info["has_deal_history"] = True
            if xydc_deal.get("is_active_deal"):
                deal_info["is_active_deal"] = True
            elif xydc_deal.get("is_deal_transition"):
                deal_info["is_deal_transition"] = True
    except Exception as exc:
        print(f"[xydc-mcp] Optional deal trend probe skipped: {exc}", file=sys.stderr)

    # 2. Probe LingXing sales_detail_sec_kill & sales_detail_prime_discount
    if sid and msku and start_date and end_date:
        try:
            start_time = f"{start_date} 00:00:00"
            end_time = f"{end_date} 23:59:59"

            sk_res = lx.action("sales_detail_sec_kill", {
                "storeId": str(sid),
                "sellerSku": str(msku),
                "startTime": start_time,
                "endTime": end_time,
                "sortField": "startTime",
                "sortType": "desc",
                "pageNum": 1,
                "pageSize": 20,
            })
            if isinstance(sk_res, dict):
                data_obj = sk_res.get("data", {})
                if isinstance(data_obj, dict):
                    inner_data = data_obj.get("data", {})
                    records = inner_data.get("records") if isinstance(inner_data, dict) else None
                    if records and isinstance(records, list):
                        deal_info["sec_kill_records"] = records
                        deal_info["has_deal_history"] = True
                        for sk in records:
                            if not isinstance(sk, dict):
                                continue
                            p_start = str(sk.get("promotionStartTime") or "")[:10]
                            p_end = str(sk.get("promotionEndTime") or "")[:10]
                            st_val = str(sk.get("originStatus") or sk.get("status") or "").upper()
                            if p_start and p_end and p_start <= end_date <= p_end and st_val not in ("CANCELED", "CANCELLED", "SUPPRESSED"):
                                deal_info["is_active_deal"] = True
                                deal_info["is_deal_transition"] = False
                                deal_info["days_since_last_deal"] = 0
                                deal_info["active_deal_window"] = f"{p_start} ~ {p_end}"
                                deal_info["last_deal_date"] = end_date
                            elif p_end and p_end < end_date:
                                if not deal_info.get("last_deal_date") or str(deal_info["last_deal_date"])[:10] < p_end:
                                    deal_info["last_deal_date"] = p_end

            # MCP-4 (A-06): sales_detail_prime_discount in LingXing actually returns Coupons (优惠券);
            # preserve prime_discount_records key for backward compatibility and also populate coupon_records.
            pd_res = lx.action("sales_detail_prime_discount", {
                "storeId": str(sid),
                "sellerSku": str(msku),
                "startTime": start_time,
                "endTime": end_time,
                "sortField": "startTime",
                "sortType": "desc",
                "pageNum": 1,
                "pageSize": 20,
            })
            if isinstance(pd_res, dict):
                data_obj = pd_res.get("data", {})
                if isinstance(data_obj, dict):
                    inner_data = data_obj.get("data", {})
                    records = inner_data.get("records") if isinstance(inner_data, dict) else None
                    if records and isinstance(records, list):
                        deal_info["prime_discount_records"] = records
                        deal_info["coupon_records"] = records
                        deal_info["has_deal_history"] = True

            # MCP-4 (A-06): Also probe sales_promotional_listing_detail (Lightning Deal / Prime Exclusive)
            # Live schema (additionalProperties=False): requires camelCase sellerSku, storeId, startTime/endTime (yyyy-MM-dd),
            # sortField, sortType, pageNum, pageSize.
            try:
                pl_res = lx.action("sales_promotional_listing_detail", {
                    "storeId": str(sid),
                    "sellerSku": str(msku),
                    "startTime": str(start_date)[:10],
                    "endTime": str(end_date)[:10],
                    "sortField": "startTime",
                    "sortType": "desc",
                    "pageNum": 1,
                    "pageSize": 20,
                })
                if isinstance(pl_res, dict) and not lx.extract_api_error(pl_res):
                    pl_rows: list[dict] = []
                    pl_data_obj = pl_res.get("data", {})
                    if isinstance(pl_data_obj, dict):
                        pl_inner = pl_data_obj.get("data", {})
                        pl_recs = pl_inner.get("records") if isinstance(pl_inner, dict) else pl_data_obj.get("records")
                        if isinstance(pl_recs, list):
                            pl_rows = [r for r in pl_recs if isinstance(r, dict)]
                    if not pl_rows:
                        pl_rows = lx.rows(pl_res)
                    if pl_rows:
                        deal_info["promotional_listing_records"] = pl_rows
                        deal_info["has_deal_history"] = True
            except Exception:
                pass
        except Exception as exc:
            print(f"[LingXing-MCP] Optional sec_kill probe skipped: {exc}", file=sys.stderr)

    # 3. Read store-matched accounting financial discounts
    try:
        prof_file = outdir / "order_profit.json"
        if prof_file.exists():
            prof_data = json.loads(prof_file.read_text(encoding="utf-8"))
            row = _select_store_profit_row(prof_data, sid)
            deal_info["financial_promotions"]["promotion_discount"] = float(row.get("promotion_discount") or 0.0)
            deal_info["financial_promotions"]["promotion_fee"] = float(row.get("promotion_fee") or 0.0)
            deal_info["financial_promotions"]["sp_discount"] = float(row.get("sp_discount") or 0.0)

        perf_file = outdir / "product_performance.json"
        if perf_file.exists():
            perf_data = json.loads(perf_file.read_text(encoding="utf-8"))
            row = perf_data[0] if isinstance(perf_data, list) and perf_data else (perf_data if isinstance(perf_data, dict) else {})
            deal_info["financial_promotions"]["promotion_amount"] = float(row.get("promotion_amount") or 0.0)
            deal_info["financial_promotions"]["promotion_volume"] = int(float(row.get("promotion_volume") or row.get("promotion_order_items") or 0))
    except Exception:
        pass

    # Summary badge & description (ACTIVE_DEAL vs DEAL_TRANSITION vs COUPON_OR_PROMOTION)
    if deal_info["is_active_deal"]:
        deal_info["summary_badge"] = "ACTIVE_DEAL"
        act_w = deal_info.get("active_deal_window") or f"截至 {deal_info.get('last_deal_date') or end_date}"
        deal_info["summary_desc"] = f"商品当前（{act_w}）正处于活跃秒杀/Prime大促进行期，转化与曝光处于促销放大状态"
    elif deal_info["is_deal_transition"]:
        deal_info["summary_badge"] = "DEAL_TRANSITION"
        deal_info["summary_desc"] = (
            f"检测到商品于 {deal_info['last_deal_date']}（{deal_info['days_since_last_deal']} 天前）结束秒杀/大促，"
            f"当前处于促后流量自然回落冷却期（严禁将促后回落误判为竞价断流）"
        )
    elif abs(deal_info["financial_promotions"]["promotion_discount"]) > 5.0 or deal_info["coupon_days"]:
        deal_info["summary_badge"] = "COUPON_OR_PROMOTION"
        deal_info["summary_desc"] = f"近期存在优惠券/折扣活动 (财务折让额: ${abs(deal_info['financial_promotions']['promotion_discount']):.2f})"
    elif deal_info["deal_days"] or deal_info["prime_days"]:
        deal_info["summary_badge"] = "PAST_DEAL_STEADY"
        deal_info["summary_desc"] = f"历史促销已于 {deal_info['last_deal_date']} 结束（距今 {deal_info['days_since_last_deal']} 天，已回归平销稳态）"

    save(outdir / "deal_info.json", deal_info)
    return deal_info


def _safe_num(val: Any, default: float = 0.0) -> float:
    if val is None or val == "" or val == "--":
        return default
    try:
        s = str(val).replace("%", "").replace(",", "").replace("$", "").strip()
        return float(s) if s and s != "--" else default
    except Exception:
        return default


def _clean_acos_val(raw_acos: Any, spend: float, sales: float) -> float:
    if sales > 0:
        return round(spend / sales * 100.0, 2)
    v = _safe_num(raw_acos, 0.0)
    if 0.0 < v < 5000.0:
        return round(v, 2)
    return 999.0 if spend > 0 else 0.0


def _extract_next_token(payload: Any) -> str | None:
    cur = payload
    for _ in range(4):
        if not isinstance(cur, dict):
            break
        nt = cur.get("next_token")
        if isinstance(nt, str) and nt.strip():
            return nt.strip()
        cur = cur.get("data")
    return None


def _account_id_param(sid: str | None, profile_id: str | None) -> dict[str, int]:
    s_str = str(sid or "").strip()
    if s_str.isdigit():
        return {"sid": int(s_str)}
    p_str = str(profile_id or "").strip()
    if p_str.isdigit():
        return {"profile_id": int(p_str)}
    raise lx.LingxingError(f"Neither sid ({sid}) nor profile_id ({profile_id}) is a valid integer")


def _paginate_cursor(tool_id: str, base_params: dict[str, Any], max_pages: int = 25) -> list[dict]:
    """Paginate Lingxing v2/v3 endpoints using offset/length + next_token (strictly no `page` param)."""
    all_rows: list[dict] = []
    length = max(1, min(200, int(base_params.get("length") or 200)))
    params = dict(base_params)
    params.pop("page", None)
    params["length"] = length
    params.setdefault("offset", 0)

    seen_tokens: set[str] = set()
    for page_idx in range(max_pages):
        payload = lx.action(tool_id, params)
        api_err = lx.extract_api_error(payload)
        chunk = lx.rows(payload)
        if api_err:
            print(
                f"Warning: {tool_id} page {page_idx + 1} returned API error ({api_err}); "
                f"params_keys={sorted(params.keys())} rows_extracted={len(chunk)}",
                file=sys.stderr,
            )
            if not chunk:
                break
        if not chunk:
            break
        all_rows.extend(chunk)
        if len(chunk) < length:
            break
        total = lx._declared_total(payload)
        if total is not None and len(all_rows) >= total:
            break
        nt = _extract_next_token(payload)
        if nt and nt not in seen_tokens:
            seen_tokens.add(nt)
            params["next_token"] = nt
        elif total is not None and len(all_rows) < total:
            params.pop("next_token", None)
            params["offset"] = len(all_rows)
        else:
            break
    return all_rows


def _is_brand_or_display_campaign(row: dict[str, Any]) -> bool:
    st = str(row.get("sponsored_type") or "").strip().lower()
    at = str(row.get("ads_type") or row.get("ad_type") or row.get("campaign_type") or "").strip().lower()
    if st in ("hsa", "sb", "sbv", "sd"):
        return True
    if at.startswith(("sb", "hsa", "sd")):
        return True
    return False


def _detect_ad_format(row: dict[str, Any]) -> str:
    st = str(row.get("sponsored_type") or "").strip().lower()
    at = str(row.get("ads_type") or row.get("ad_type") or "").strip().lower()
    ct = str(row.get("creative_type") or "").strip().upper()
    ag_ct = str(row.get("ad_group_creative_type") or "").upper()
    if st == "sd" or at.startswith("sd"):
        return "SD"
    if st == "sbv" or at == "sbv" or ct == "VIDEO" or "VIDEO" in ag_ct:
        return "SBV"
    if st in ("hsa", "sb") or at.startswith(("sb", "hsa")):
        return "SB"
    return "SP"


def _extract_campaign_asins(row: dict[str, Any]) -> set[str]:
    found: set[str] = set()
    raw_ca = row.get("creative_asins")
    if isinstance(raw_ca, list):
        for item in raw_ca:
            a = str(item or "").strip().upper()
            if re.fullmatch(r"B0[0-9A-Z]{8}", a):
                found.add(a)
    elif isinstance(raw_ca, str):
        for m in re.findall(r"B0[0-9A-Z]{8}", raw_ca.upper()):
            found.add(m)
    for k in ("asin", "advertised_asin", "creative", "landing_page"):
        val = row.get(k)
        if not val:
            continue
        blob = val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)
        for m in re.findall(r"B0[0-9A-Z]{8}", blob.upper()):
            found.add(m)
    return found


def _normalize_st_neg_match_type(raw_mt: str, label: str = "", is_asin: bool = False) -> str:
    s = f"{raw_mt} {label}".lower()
    if "词组" in s or "phrase" in s:
        return "negativePhrase"
    if "精准" in s or "精确" in s or "exact" in s:
        return "negativeExact"
    if "brand" in s or "品牌" in s:
        return "asinBrandSameAs"
    if is_asin or "商品" in s or "target" in s or "asin" in s:
        return "asinSameAs" if is_asin else "negativeTarget"
    return "negativeExact"


# ==============================================================================
# ADAPTIVE SCHEMA CAPABILITY PROBING FOR STATIC NEGATIVE PROFILE LIST APIS (v2.2.1)
# ==============================================================================

_TOOL_SCHEMA_CACHE: dict[str, dict[str, Any]] = {}
_TOOL_SCHEMA_LOCK = threading.Lock()

# Baseline live schemas verified 2026-12-08 (used ONLY as offline/error fallback when lx.search cannot be queried).
_DEFAULT_NEG_TOOL_SCHEMAS: dict[str, dict[str, Any]] = {
    "ad_sp_negative_keyword_profile_list": {
        "properties": {
            "profile_id": "string",
            "negative_level": "array",
            "match_type": "string",
            "state": "string",
            "keyword": "string",
            "accurate": "string",
        },
        "required": ["profile_id"],
        "additionalProperties": False,
    },
    "ad_sp_negative_target_profile_list": {
        "properties": {
            "profile_id": "string",
            "portfolio_id": "array",
            "campaign_id": "array",
            "ad_group_id": "array",
            "negative_level": "array",
            "negative_type": "array",
            "state": "string",
            "target": "string",
            "accurate": "string",
            "report_type": "string",
            "negativeDateType": "string",
            "report_date": "string",
        },
        "required": ["profile_id"],
        "additionalProperties": False,
    },
    "ad_sb_negative_keyword_profile_list": {
        "properties": {
            "profile_id": "string",
            "campaign_id": "array",
            "ad_group_id": "array",
            "accurate": "string",
            "match_type": "string",
            "state": "string",
            "keyword": "string",
        },
        "required": ["accurate", "profile_id", "campaign_id", "ad_group_id"],
        "additionalProperties": False,
    },
    "ad_sb_negative_target_profile_list": {
        "properties": {
            "profile_id": "string",
            "campaign_id": "array",
            "ad_group_id": "array",
            "negative_type": "string",
            "state": "string",
            "target": "string",
        },
        "required": ["profile_id", "campaign_id", "ad_group_id"],
        "additionalProperties": False,
    },
    "ad_sd_negative_target_profile_list": {
        "properties": {
            "profile_id": "string",
            "campaign_id": "string",
            "negative_type": "string",
            "state": "string",
            "target": "string",
        },
        "required": ["profile_id", "campaign_id"],
        "additionalProperties": False,
    },
}


def clear_tool_schema_cache() -> None:
    """Clear cached MCP inputSchema capabilities (for tests or forced schema refresh)."""
    with _TOOL_SCHEMA_LOCK:
        _TOOL_SCHEMA_CACHE.clear()


def _parse_schema_capabilities(tool_id: str, input_schema: dict[str, Any], from_live_search: bool) -> dict[str, Any]:
    raw_props = input_schema.get("properties")
    prop_types: dict[str, str] = {}
    if isinstance(raw_props, dict):
        for k, v in raw_props.items():
            if isinstance(v, dict):
                prop_types[str(k)] = str(v.get("type") or "").strip().lower()
            elif isinstance(v, str):
                prop_types[str(k)] = v.strip().lower()
            else:
                prop_types[str(k)] = ""
    prop_names = set(prop_types.keys())
    required = {str(x) for x in (input_schema.get("required") or []) if str(x).strip()}
    page_key = next((k for k in ("page", "pageNum", "offset") if k in prop_names), None)
    size_key = next((k for k in ("length", "page_size", "pageSize", "limit") if k in prop_names), None)
    return {
        "tool_id": tool_id,
        "properties": prop_names,
        "prop_types": prop_types,
        "required": required,
        "additional_properties": bool(input_schema.get("additionalProperties", False)),
        "has_pagination": page_key is not None,
        "page_key": page_key,
        "size_key": size_key,
        "has_campaign_filter": "campaign_id" in prop_names,
        "has_portfolio_filter": "portfolio_id" in prop_names,
        "has_ad_group_filter": "ad_group_id" in prop_names,
        "from_live_search": from_live_search,
    }


def _probe_tool_schema(tool_id: str, force_refresh: bool = False) -> dict[str, Any]:
    """Probe and cache a tool's live MCP inputSchema at most once per fetch session.

    Guarantees strict additionalProperties=False compliance (0 HTTP 422) and automatically
    unlocks pagination (`page`/`length`) or campaign/portfolio filters whenever LingXing adds them.
    """
    with _TOOL_SCHEMA_LOCK:
        if not force_refresh and tool_id in _TOOL_SCHEMA_CACHE:
            return _TOOL_SCHEMA_CACHE[tool_id]

    live_schema: dict[str, Any] | None = None
    # If an offline unit test patched lx.action without patching lx.search, avoid an accidental real HTTP call.
    search_is_real = getattr(lx.search, "__module__", "") == "lx_client"
    action_is_real = getattr(lx.action, "__module__", "") == "lx_client"
    if not (search_is_real and not action_is_real):
        try:
            res = lx.search(tool_id)
            if isinstance(res, dict) and not lx.extract_api_error(res):
                data_obj = res.get("data")
                if isinstance(data_obj, dict) and isinstance(data_obj.get("inputSchema"), dict):
                    live_schema = data_obj["inputSchema"]
                elif isinstance(res.get("inputSchema"), dict):
                    live_schema = res["inputSchema"]
        except Exception:
            live_schema = None

    if live_schema and isinstance(live_schema.get("properties"), dict):
        parsed = _parse_schema_capabilities(tool_id, live_schema, from_live_search=True)
    else:
        fallback = _DEFAULT_NEG_TOOL_SCHEMAS.get(tool_id) or {"properties": {}, "required": [], "additionalProperties": False}
        parsed = _parse_schema_capabilities(tool_id, fallback, from_live_search=False)

    with _TOOL_SCHEMA_LOCK:
        _TOOL_SCHEMA_CACHE[tool_id] = parsed
    return parsed


def _build_strict_schema_params(
    tool_id: str,
    raw_params: dict[str, Any],
    schema_info: dict[str, Any],
) -> dict[str, Any] | None:
    """Filter raw_params strictly to keys declared in schema_info['properties'], coercing scalar/array types
    and verifying all required keys are present and non-empty (returns None if a required key is missing)."""
    allowed = schema_info.get("properties") or set()
    prop_types = schema_info.get("prop_types") or {}
    required = schema_info.get("required") or set()

    out: dict[str, Any] = {}
    for k, v in (raw_params or {}).items():
        if allowed and k not in allowed:
            continue
        if v is None:
            continue
        expected_t = str(prop_types.get(k) or "").lower()
        if expected_t == "string":
            if isinstance(v, (list, tuple)):
                cleaned = [str(x).strip() for x in v if str(x).strip()]
                if not cleaned:
                    continue
                val = cleaned[0]
            else:
                val = str(v).strip()
            if val == "":
                continue
            out[k] = val
        elif expected_t == "array":
            if isinstance(v, (list, tuple)):
                arr = [str(x).strip() for x in v if x is not None and str(x).strip() != ""]
            else:
                s = str(v).strip()
                arr = [s] if s != "" else []
            if not arr:
                continue
            out[k] = arr
        elif expected_t in ("integer", "number"):
            if isinstance(v, bool):
                continue
            try:
                out[k] = int(v) if expected_t == "integer" else float(v)
            except (TypeError, ValueError):
                continue
        else:
            if isinstance(v, str) and v.strip() == "":
                continue
            if isinstance(v, list) and not v:
                continue
            out[k] = v

    for req_k in required:
        rv = out.get(req_k)
        if rv is None or rv == "" or rv == []:
            return None
    return out


def _extract_records_filtered(payload: Any) -> int | None:
    """Extract recordsFiltered / recordsTotal / total from a LingXing response envelope."""
    cur = payload
    for _ in range(4):
        if not isinstance(cur, dict):
            return None
        for key in ("recordsFiltered", "recordsTotal", "total", "total_count", "totalCount"):
            val = cur.get(key)
            if isinstance(val, bool):
                continue
            if isinstance(val, int) and val >= 0:
                return val
            if isinstance(val, str) and val.strip().isdigit():
                return int(val.strip())
        cur = cur.get("data")
    return None


def _call_negative_list_adaptive(
    tool_id: str,
    raw_params: dict[str, Any],
    schema_info: dict[str, Any],
    max_pages: int = 20,
    page_size: int = 100,
) -> dict[str, Any]:
    """Execute a static negative profile list call using strict schema filtering and automatic pagination
    whenever the live schema exposes `page`/`pageNum`/`offset`."""
    base_strict = _build_strict_schema_params(tool_id, raw_params, schema_info)
    if base_strict is None:
        return {
            "rows": [],
            "records_filtered": None,
            "truncated": False,
            "calls_made": 0,
            "api_error": None,
            "skipped_missing_required": True,
        }

    if not schema_info.get("has_pagination"):
        res = lx.action(tool_id, base_strict)
        err = lx.extract_api_error(res)
        if err:
            return {
                "rows": [],
                "records_filtered": None,
                "truncated": False,
                "calls_made": 1,
                "api_error": err,
                "skipped_missing_required": False,
            }
        chunk = lx.rows(res)
        rec_f = _extract_records_filtered(res)
        trunc = bool(rec_f is not None and len(chunk) < rec_f)
        return {
            "rows": chunk,
            "records_filtered": rec_f,
            "truncated": trunc,
            "calls_made": 1,
            "api_error": None,
            "skipped_missing_required": False,
        }

    # Forward-compatible full pagination once LingXing opens `page`/`pageNum`/`offset` + `length`/`page_size`/`limit`
    page_key = schema_info.get("page_key") or "page"
    size_key = schema_info.get("size_key")
    is_offset_mode = (page_key == "offset")
    collected: list[dict] = []
    rec_f_best: int | None = None
    calls_made = 0
    last_err: str | None = None
    eff_page_size = max(1, int(page_size))

    for idx in range(max_pages):
        p_raw = dict(raw_params)
        p_raw[page_key] = len(collected) if is_offset_mode else (idx + 1)
        if size_key:
            p_raw[size_key] = eff_page_size
        strict_p = _build_strict_schema_params(tool_id, p_raw, schema_info)
        if strict_p is None:
            break
        res = lx.action(tool_id, strict_p)
        calls_made += 1
        err = lx.extract_api_error(res)
        if err:
            last_err = err
            break
        chunk = lx.rows(res)
        rf = _extract_records_filtered(res)
        if rf is not None:
            rec_f_best = rf if rec_f_best is None else max(rec_f_best, rf)
        if not chunk:
            break
        collected.extend(chunk)
        if not size_key and idx == 0:
            eff_page_size = len(chunk)
        if rec_f_best is not None and len(collected) >= rec_f_best:
            break
        if len(chunk) < eff_page_size and (rec_f_best is None or len(collected) >= rec_f_best):
            break

    trunc = bool(rec_f_best is not None and len(collected) < rec_f_best)
    return {
        "rows": collected,
        "records_filtered": rec_f_best,
        "truncated": trunc,
        "calls_made": calls_made,
        "api_error": last_err,
        "skipped_missing_required": False,
    }


def _normalize_negative_level_and_ag(raw_level: Any, raw_ag: Any) -> tuple[str, str, str]:
    """Normalize LingXing negative_level ('活动层级'/'组层级'/'campaign'/'ad_group') and ad_group_id.
    Returns (scope_level, raw_level_label, clean_ad_group_id)."""
    lvl_s = str(raw_level or "").strip()
    lvl_l = lvl_s.lower()
    ag_s = str(raw_ag or "").strip()
    ag_is_empty = ag_s in ("", "0", "None", "null")
    if "活动" in lvl_s or lvl_l in ("campaign", "campaign_level"):
        return "campaign", lvl_s or "活动层级", "0"
    if "组" in lvl_s or lvl_l in ("ad_group", "adgroup", "group"):
        return "ad_group", lvl_s or "组层级", "" if ag_is_empty else ag_s
    if ag_is_empty:
        return "campaign", lvl_s or "活动层级", "0"
    return "ad_group", lvl_s or "组层级", ag_s


def _extract_target_text_and_type(row: dict[str, Any]) -> tuple[str, str]:
    """Extract normalized target text (ASIN or brand/value) and match_type from SP/SB/SD negative target row."""
    raw_exp = row.get("expression")
    raw_mt = str(row.get("negative_type") or row.get("match_type") or row.get("expression_type") or "").strip()
    exp_val = str(row.get("exp_value") or row.get("exp_value_zh") or "").strip()
    if isinstance(raw_exp, list):
        for sub in raw_exp:
            if isinstance(sub, dict):
                stype = str(sub.get("type") or "").strip()
                sval = str(sub.get("value") or "").strip()
                if stype and (not raw_mt or raw_mt in ("手动", "自动")):
                    raw_mt = stype
                if sval and not exp_val:
                    exp_val = sval
    if not exp_val:
        for fld in ("target_text", "negative_text", "targeting_text", "asin"):
            val = str(row.get(fld) or "").strip()
            if val and val not in ("None", "null", "--"):
                exp_val = val
                break
    m_asin = re.search(r"(B0[0-9A-Z]{8})", exp_val, re.I)
    if m_asin:
        return m_asin.group(1).upper(), ("asinSameAs" if not raw_mt or raw_mt in ("手动", "自动") else raw_mt)
    mt_norm = raw_mt if raw_mt and raw_mt not in ("手动", "自动") else "negativeTarget"
    return exp_val, mt_norm


def _generate_close_variant_probes(kw_text: str) -> list[str]:
    """Generate deterministic singular/plural and hyphen close-variant probe strings for a keyword
    (to catch Amazon Exact/Negative-Exact close-variant self-blockers under accurate='1')."""
    clean = re.sub(r"\s+", " ", v2p.strip_invisible_unicode(kw_text or "")).strip().lower()
    if not clean:
        return []
    variants: list[str] = []
    tokens = clean.split(" ")

    def _flip_word(w: str) -> list[str]:
        res: list[str] = []
        if len(w) <= 2 or not w.isalpha():
            return res
        sing = v2p.singularize_token(w)
        if sing != w:
            res.append(sing)
        else:
            if w.endswith("y") and len(w) > 3 and w[-2] not in "aeiou":
                res.append(w[:-1] + "ies")
            elif w.endswith(("s", "x", "z", "ch", "sh")):
                res.append(w + "es")
            else:
                res.append(w + "s")
        return res

    # Last-token plural/singular flip (e.g. 'coffee grinder' <-> 'coffee grinders', 'spice grinder' <-> 'spice grinders')
    for alt_last in _flip_word(tokens[-1]):
        cand = " ".join(tokens[:-1] + [alt_last])
        if cand != clean and cand not in variants:
            variants.append(cand)
    # Two-word hyphen/space variant (e.g. 'coffee grinder' <-> 'coffee-grinder')
    if len(tokens) == 2:
        hyph = f"{tokens[0]}-{tokens[1]}"
        if hyph != clean and hyph not in variants:
            variants.append(hyph)
    elif "-" in clean:
        spaced = re.sub(r"\s+", " ", clean.replace("-", " ")).strip()
        if spaced and spaced != clean and spaced not in variants:
            variants.append(spaced)
    return variants


def _init_tool_meta(tool_id: str, schema_info: dict[str, Any]) -> dict[str, Any]:
    return {
        "tool_id": tool_id,
        "called": False,
        "calls_made": 0,
        "recordsFiltered": 0,
        "recordsFiltered_max": 0,
        "fetched_raw_rows": 0,
        "returned_rows": 0,
        "matched_rows": 0,
        "truncated": False,
        "truncated_queries": 0,
        "schema_has_pagination": bool(schema_info.get("has_pagination")),
        "schema_has_campaign_filter": bool(schema_info.get("has_campaign_filter")),
        "schema_has_portfolio_filter": bool(schema_info.get("has_portfolio_filter")),
        "schema_from_live_search": bool(schema_info.get("from_live_search")),
        "schema_properties": sorted(schema_info.get("properties") or []),
        "api_errors": [],
    }


def _finalize_static_negatives_meta(tools_meta: dict[str, dict[str, Any]]) -> dict[str, Any]:
    sp_kw_m = tools_meta.get("ad_sp_negative_keyword_profile_list") or {}
    sp_tg_m = tools_meta.get("ad_sp_negative_target_profile_list") or {}
    sb_kw_m = tools_meta.get("ad_sb_negative_keyword_profile_list") or {}
    sb_tg_m = tools_meta.get("ad_sb_negative_target_profile_list") or {}
    sd_tg_m = tools_meta.get("ad_sd_negative_target_profile_list") or {}

    def _tool_ok(m: dict[str, Any]) -> bool:
        return bool(m.get("called")) and int(m.get("calls_made") or 0) > 0 and not (m.get("api_errors") and int(m.get("fetched_raw_rows") or 0) == 0 and int(m.get("recordsFiltered") or 0) == 0 and len(m.get("api_errors") or []) >= int(m.get("calls_made") or 0))

    sp_kw_ok = _tool_ok(sp_kw_m)
    sp_tg_ok = _tool_ok(sp_tg_m)
    sp_api_available = sp_kw_ok or sp_tg_ok
    any_api_available = any(_tool_ok(m) for m in tools_meta.values())

    truncated_tools: list[str] = []
    for tid, m in tools_meta.items():
        if m.get("truncated"):
            truncated_tools.append(tid)

    any_truncated = bool(truncated_tools)
    if not sp_api_available:
        coverage_status = "DATA_MISSING"
        coverage_note = (
            "SP 静态否定只读接口未返回有效结果（可能调用降级或历史快照），"
            "仅基于 search_terms.json 推断活跃否定，零曝光静态否定不可见。"
        )
    elif any_truncated:
        trunc_desc = ", ".join(
            f"{tid}(拉回={tools_meta[tid].get('fetched_raw_rows', 0)}/recordsFiltered={tools_meta[tid].get('recordsFiltered_max', tools_meta[tid].get('recordsFiltered', 0))})"
            for tid in truncated_tools
        )
        coverage_status = "PARTIAL_TRUNCATED"
        coverage_note = (
            f"静态否定接口已接通，但部分查询受当前无翻页上限截断: {trunc_desc}；"
            f"已通过活动级拉取+在投词定向反查+search_terms.json 融合补齐，但不可声称 100% 全量，"
            f"待领星开放 page/length 或 campaign_id 筛选后将自动升级全量翻页。"
        )
    else:
        coverage_status = "COMPLETE"
        coverage_note = "全量静态否定接口返回完整且未截断（SP/SB/SD 实时覆盖）。"

    return {
        "schema_version": "v2.2.1",
        "coverage_status": coverage_status,
        "sp_api_available": sp_api_available,
        "has_live_api_data": any_api_available,
        "any_truncated": any_truncated,
        "truncated_tools": truncated_tools,
        "sp_keyword_truncated": bool(sp_kw_m.get("truncated")),
        "sp_target_truncated": bool(sp_tg_m.get("truncated")),
        "sb_keyword_truncated": bool(sb_kw_m.get("truncated")),
        "sb_target_truncated": bool(sb_tg_m.get("truncated")),
        "sd_target_truncated": bool(sd_tg_m.get("truncated")),
        "coverage_note": coverage_note,
        "tools": tools_meta,
    }


def fetch_sp_static_negatives(
    sid: str,
    profile_id: str,
    local_campaigns: list[dict],
    local_ad_groups: list[dict],
    asin_keys: set[str],
    portfolio_id: str | None,
    outdir: Path,
    max_workers: int = DEFAULT_CONCURRENCY,
    local_keywords: list[dict] | None = None,
    static_neg_meta_out: dict[str, Any] | None = None,
    max_kw_probes: int = 40,
) -> dict[str, int]:
    """Sync SP static negative keywords & targets via newly launched LingXing read APIs
    (`ad_sp_negative_keyword_profile_list` & `ad_sp_negative_target_profile_list`) with adaptive
    live-schema capability probing, merged with structured `search_terms.json` (`st_negatives[]`/`kw_negatives[]`)
    and optional read-only `ad_operation_log_standard(search_type="negative_target")`.

    DEPRECATED upstream tool: `ad_sp_negative_target_list` (code=102) is never called.
    Honest truncation telemetry (`recordsFiltered`, `truncated`, `schema_has_pagination`, `schema_has_campaign_filter`)
    is persisted to `static_neg_meta_out` and `static_negatives_meta.json`.
    """
    pid_str = str(profile_id or "").strip()
    group_name_by_id: dict[str, str] = {}
    for g in (local_ad_groups if isinstance(local_ad_groups, list) else []):
        if not isinstance(g, dict):
            continue
        gid = str(g.get("ad_group_id") or g.get("key") or "").strip()
        gname = str(g.get("name") or g.get("ad_group_name") or "").strip()
        if gid and gname:
            group_name_by_id[gid] = gname

    sp_camp_by_id: dict[str, dict[str, Any]] = {}
    sp_camp_by_name: dict[str, dict[str, Any]] = {}
    for c in (local_campaigns if isinstance(local_campaigns, list) else []):
        if not isinstance(c, dict) or _is_brand_or_display_campaign(c):
            continue
        cid_str = str(c.get("campaign_id") or c.get("key") or "").strip()
        cname = str(c.get("name") or c.get("campaign_name") or "").strip()
        if portfolio_id:
            c_pf = str(c.get("portfolio_id") or "").strip()
            if c_pf and c_pf != str(portfolio_id).strip():
                continue
        elif asin_keys and cid_str not in asin_keys and cname not in asin_keys:
            continue
        if cid_str:
            sp_camp_by_id[cid_str] = c
        if cname:
            sp_camp_by_name[cname] = c

    def _matches_target_sp_scope(cid_s: str, cname: str, c_pf: str = "") -> bool:
        if sp_camp_by_id or sp_camp_by_name:
            if cid_s and cid_s in sp_camp_by_id:
                return True
            if cname and cname in sp_camp_by_name:
                return True
            return False
        if asin_keys:
            return (cid_s in asin_keys) or (cname in asin_keys)
        if portfolio_id:
            return (not c_pf) or (str(c_pf).strip() == str(portfolio_id).strip())
        return True

    neg_keywords: list[dict] = []
    neg_targets: list[dict] = []
    kw_index_by_id: dict[str, int] = {}
    kw_index_by_tuple: dict[str, int] = {}
    tg_index_by_id: dict[str, int] = {}
    tg_index_by_tuple: dict[str, int] = {}

    def _upsert_kw(rec: dict[str, Any]) -> None:
        kid = str(rec.get("keyword_id") or rec.get("negative_id") or "").strip()
        cid_s = str(rec.get("campaign_id") or "").strip()
        cname = str(rec.get("campaign_name") or "").strip()
        scope_lvl = str(rec.get("scope_level") or "campaign").strip().lower()
        ag_s = str(rec.get("ad_group_id") or "").strip() if scope_lvl == "ad_group" else "0"
        mt = str(rec.get("match_type") or "negativeExact").strip()
        q_low = str(rec.get("keyword_text") or rec.get("negative_text") or "").strip().lower()
        tup_k = f"{cid_s or cname}:{scope_lvl}:{ag_s}:{mt}:{q_low}"

        existing_idx = kw_index_by_id.get(kid) if kid else None
        if existing_idx is None:
            existing_idx = kw_index_by_tuple.get(tup_k)
        if existing_idx is not None:
            prev = neg_keywords[existing_idx]
            # Enrich spend/sales/orders/clicks & metadata without losing API keyword_id/created_at/negative_level
            if kid and not prev.get("keyword_id"):
                prev["keyword_id"] = kid
                prev["negative_id"] = kid
                kw_index_by_id[kid] = existing_idx
            for fld in ("created_at", "creation_date", "negative_level", "campaign_state", "portfolio_name"):
                if rec.get(fld) and not prev.get(fld):
                    prev[fld] = rec[fld]
            for num_f in ("spends", "sales", "orders", "clicks"):
                if _safe_num(rec.get(num_f)) > _safe_num(prev.get(num_f)):
                    prev[num_f] = rec[num_f]
            if rec.get("raw_label") and not prev.get("raw_label"):
                prev["raw_label"] = rec["raw_label"]
            prev_src = str(prev.get("source") or "")
            new_src = str(rec.get("source") or "")
            if new_src and new_src not in prev_src:
                prev["source"] = f"{prev_src}+{new_src}" if prev_src else new_src
            return

        idx = len(neg_keywords)
        neg_keywords.append(rec)
        if kid:
            kw_index_by_id[kid] = idx
        kw_index_by_tuple[tup_k] = idx

    def _upsert_tg(rec: dict[str, Any]) -> None:
        tid = str(rec.get("target_id") or rec.get("negative_id") or "").strip()
        cid_s = str(rec.get("campaign_id") or "").strip()
        cname = str(rec.get("campaign_name") or "").strip()
        scope_lvl = str(rec.get("scope_level") or "campaign").strip().lower()
        ag_s = str(rec.get("ad_group_id") or "").strip() if scope_lvl == "ad_group" else "0"
        t_low = str(rec.get("target_text") or rec.get("exp_value") or rec.get("negative_text") or "").strip().lower()
        tup_k = f"{cid_s or cname}:{scope_lvl}:{ag_s}:{t_low}"

        existing_idx = tg_index_by_id.get(tid) if tid else None
        if existing_idx is None:
            existing_idx = tg_index_by_tuple.get(tup_k)
        if existing_idx is not None:
            prev = neg_targets[existing_idx]
            if tid and not prev.get("target_id"):
                prev["target_id"] = tid
                prev["negative_id"] = tid
                tg_index_by_id[tid] = existing_idx
            for fld in ("created_at", "creation_date", "negative_level", "expression", "exp_value", "campaign_state", "portfolio_name"):
                if rec.get(fld) and not prev.get(fld):
                    prev[fld] = rec[fld]
            for num_f in ("spends", "sales", "orders", "clicks"):
                if _safe_num(rec.get(num_f)) > _safe_num(prev.get(num_f)):
                    prev[num_f] = rec[num_f]
            prev_src = str(prev.get("source") or "")
            new_src = str(rec.get("source") or "")
            if new_src and new_src not in prev_src:
                prev["source"] = f"{prev_src}+{new_src}" if prev_src else new_src
            return

        idx = len(neg_targets)
        neg_targets.append(rec)
        if tid:
            tg_index_by_id[tid] = idx
        tg_index_by_tuple[tup_k] = idx

    # ------------------------------------------------------------------
    # 1. Live API: `ad_sp_negative_keyword_profile_list` (Adaptive Schema)
    # ------------------------------------------------------------------
    kw_tool = "ad_sp_negative_keyword_profile_list"
    kw_schema = _probe_tool_schema(kw_tool)
    kw_meta = _init_tool_meta(kw_tool, kw_schema)
    kw_meta["mode"] = (
        "adaptive_campaign_or_portfolio_filter"
        if (kw_schema.get("has_campaign_filter") or kw_schema.get("has_portfolio_filter"))
        else "campaign_level_plus_targeted_keyword_reverse_lookup"
    )
    kw_meta["probes_executed"] = 0

    def _ingest_sp_kw_rows(api_rows: list[dict]) -> int:
        matched = 0
        for r in api_rows:
            if not isinstance(r, dict):
                continue
            st_s = str(r.get("state") or "enabled").strip().lower()
            if st_s in ("archived", "deleted", "paused", "removed", "0"):
                continue
            cid_s = str(r.get("campaign_id") or "").strip()
            cname = str(r.get("campaign_name") or "").strip()
            c_pf = str(r.get("portfolio_id") or "").strip()
            if not _matches_target_sp_scope(cid_s, cname, c_pf):
                continue
            kw_txt = v2p.strip_invisible_unicode(str(r.get("keyword_text") or "")).strip()
            if not kw_txt:
                continue
            matched += 1
            kid = str(r.get("keyword_id") or "").strip()
            scope_lvl, raw_lvl_lbl, ag_clean = _normalize_negative_level_and_ag(
                r.get("negative_level"), r.get("ad_group_id")
            )
            mt_norm = _normalize_st_neg_match_type(str(r.get("match_type") or ""), raw_lvl_lbl, is_asin=False)
            c_meta = sp_camp_by_id.get(cid_s) or sp_camp_by_name.get(cname) or {}
            ag_name = str(r.get("ad_group_name") or group_name_by_id.get(ag_clean) or "").strip() if scope_lvl == "ad_group" else ""
            rec = {
                "keyword_id": kid,
                "negative_id": kid,
                "negative_ids": [kid] if kid else [],
                "keyword_text": kw_txt,
                "negative_text": kw_txt,
                "match_type": mt_norm,
                "negative_match_type": mt_norm,
                "negative_level": raw_lvl_lbl,
                "ng_level": scope_lvl,
                "scope_level": scope_lvl,
                "state": st_s or "enabled",
                "campaign_id": int(cid_s) if cid_s.isdigit() else cid_s,
                "campaign_name": cname or str(c_meta.get("name") or c_meta.get("campaign_name") or ""),
                "campaign_state": str(r.get("campaign_state") or c_meta.get("state") or ""),
                "ad_group_id": "0" if scope_lvl == "campaign" else ag_clean,
                "ad_group_name": ag_name,
                "portfolio_id": c_pf or str(c_meta.get("portfolio_id") or portfolio_id or ""),
                "portfolio_name": str(r.get("portfolio_name") or c_meta.get("portfolio_name") or ""),
                "created_at": str(r.get("created_at") or ""),
                "creation_date": r.get("creation_date"),
                "ad_product": "SP",
                "source": kw_tool,
                "spends": _safe_num(r.get("spends")),
                "sales": _safe_num(r.get("sales")),
                "orders": int(_safe_num(r.get("orders"))),
                "clicks": int(_safe_num(r.get("clicks"))),
            }
            _upsert_kw(rec)
        return matched

    if pid_str:
        # Forward-compatible Branch A: schema supports campaign_id or portfolio_id directly
        if kw_schema.get("has_campaign_filter") and sp_camp_by_id:
            target_sp_cids = sorted(
                sp_camp_by_id.keys(),
                key=lambda cid: (
                    0 if str(sp_camp_by_id[cid].get("state") or "").lower() == "enabled" else 1,
                    -_safe_num(sp_camp_by_id[cid].get("spends")),
                ),
            )[:40]
            for cid in target_sp_cids:
                kw_meta["called"] = True
                res_k = _call_negative_list_adaptive(
                    kw_tool,
                    {"profile_id": pid_str, "campaign_id": [cid], "state": "enabled"},
                    kw_schema,
                )
                kw_meta["calls_made"] += res_k["calls_made"]
                if res_k["api_error"]:
                    kw_meta["api_errors"].append(f"cid={cid}:{res_k['api_error']}")
                    continue
                rf = res_k["records_filtered"]
                if rf is not None:
                    kw_meta["recordsFiltered"] += rf
                    kw_meta["recordsFiltered_max"] = max(kw_meta["recordsFiltered_max"], rf)
                kw_meta["fetched_raw_rows"] += len(res_k["rows"])
                kw_meta["matched_rows"] += _ingest_sp_kw_rows(res_k["rows"])
                if res_k["truncated"]:
                    kw_meta["truncated"] = True
                    kw_meta["truncated_queries"] += 1
        elif kw_schema.get("has_portfolio_filter") and portfolio_id:
            kw_meta["called"] = True
            res_k = _call_negative_list_adaptive(
                kw_tool,
                {"profile_id": pid_str, "portfolio_id": [str(portfolio_id).strip()], "state": "enabled"},
                kw_schema,
            )
            kw_meta["calls_made"] += res_k["calls_made"]
            if res_k["api_error"]:
                kw_meta["api_errors"].append(f"pf={portfolio_id}:{res_k['api_error']}")
            else:
                rf = res_k["records_filtered"]
                if rf is not None:
                    kw_meta["recordsFiltered"] = rf
                    kw_meta["recordsFiltered_max"] = rf
                kw_meta["fetched_raw_rows"] += len(res_k["rows"])
                kw_meta["matched_rows"] += _ingest_sp_kw_rows(res_k["rows"])
                if res_k["truncated"]:
                    kw_meta["truncated"] = True
                    kw_meta["truncated_queries"] += 1
        else:
            # Current 2026-12-08 Schema Branch B:
            # Step 1: Campaign-level pull (negative_level=["campaign"], state="enabled")
            kw_meta["called"] = True
            res_cl = _call_negative_list_adaptive(
                kw_tool,
                {"profile_id": pid_str, "negative_level": ["campaign"], "state": "enabled"},
                kw_schema,
            )
            kw_meta["calls_made"] += res_cl["calls_made"]
            api_down = False
            if res_cl["api_error"]:
                kw_meta["api_errors"].append(f"campaign_level:{res_cl['api_error']}")
                api_down = True
            else:
                rf_cl = res_cl["records_filtered"]
                if rf_cl is not None:
                    kw_meta["recordsFiltered"] = max(kw_meta["recordsFiltered"], rf_cl)
                    kw_meta["recordsFiltered_max"] = max(kw_meta["recordsFiltered_max"], rf_cl)
                kw_meta["fetched_raw_rows"] += len(res_cl["rows"])
                kw_meta["matched_rows"] += _ingest_sp_kw_rows(res_cl["rows"])
                if res_cl["truncated"]:
                    kw_meta["truncated"] = True
                    kw_meta["truncated_queries"] += 1

            # Step 2: Targeted reverse-lookup on active enabled SP keywords (priority: 0-imp / low-imp / core exact-phrase-broad)
            if not api_down:
                kw_rows_src = local_keywords
                if kw_rows_src is None:
                    kw_json_path = outdir / "keywords.json"
                    if kw_json_path.exists():
                        try:
                            kw_rows_src = json.loads(kw_json_path.read_text(encoding="utf-8"))
                        except Exception:
                            kw_rows_src = []
                    else:
                        kw_rows_src = []

                kw_priority: dict[str, dict[str, Any]] = {}
                for kr in (kw_rows_src if isinstance(kw_rows_src, list) else []):
                    if not isinstance(kr, dict):
                        continue
                    if str(kr.get("state") or "").strip().lower() != "enabled":
                        continue
                    k_cid = str(kr.get("campaign_id") or "").strip()
                    k_cname = str(kr.get("campaign_name") or "").strip()
                    if not _matches_target_sp_scope(k_cid, k_cname, str(kr.get("portfolio_id") or "")):
                        continue
                    k_txt = re.sub(r"\s+", " ", v2p.strip_invisible_unicode(str(kr.get("keyword_text") or ""))).strip().lower()
                    if not k_txt or len(k_txt) < 2:
                        continue
                    k_imp = int(_safe_num(kr.get("impressions")))
                    k_sp = _safe_num(kr.get("spends"))
                    k_mt = str(kr.get("match_type") or "").strip().lower()
                    mt_rank = 0 if k_mt == "exact" else (1 if k_mt == "phrase" else 2)
                    slot = kw_priority.get(k_txt)
                    if slot is None:
                        kw_priority[k_txt] = {
                            "text": k_txt,
                            "has_zero_imp": k_imp == 0,
                            "min_imp": k_imp,
                            "mt_rank": mt_rank,
                            "max_spend": k_sp,
                        }
                    else:
                        slot["has_zero_imp"] = slot["has_zero_imp"] or (k_imp == 0)
                        slot["min_imp"] = min(slot["min_imp"], k_imp)
                        slot["mt_rank"] = min(slot["mt_rank"], mt_rank)
                        slot["max_spend"] = max(slot["max_spend"], k_sp)

                ordered_kws = sorted(
                    kw_priority.values(),
                    key=lambda x: (
                        0 if x["has_zero_imp"] else 1,
                        0 if x["min_imp"] < 100 else 1,
                        x["mt_rank"],
                        -x["max_spend"],
                        x["text"],
                    ),
                )

                # Build deduplicated probe schedule capped at max_kw_probes (default <= 40).
                # Explicitly reserve `phrase_reserve` slots so truncated primary keywords are NEVER starved of
                # `match_type="negativePhrase"` follow-up splits even on 45+ keyword portfolios; unused reserve
                # slots are backfilled with remaining unprobed keywords afterward.
                probe_budget = max(0, int(max_kw_probes))
                phrase_reserve = (
                    min(4, probe_budget // 4)
                    if probe_budget >= 10
                    else (1 if probe_budget >= 4 else 0)
                )
                initial_cap = max(0, probe_budget - phrase_reserve)
                planned_probes: list[tuple[str, str, str | None]] = []
                seen_probes: set[tuple[str, str, str | None]] = set()

                def _enqueue_probe(q_txt: str, acc: str = "1", mt_f: str | None = None, cap: int = initial_cap) -> bool:
                    key_p = (q_txt.lower().strip(), acc, mt_f)
                    if not key_p[0] or key_p in seen_probes or len(planned_probes) >= cap:
                        return False
                    seen_probes.add(key_p)
                    planned_probes.append(key_p)
                    return True

                # Allocate initial_cap across primary enabled keywords (~65%), close-variant probes, then overflow primary keywords
                primary_cap = max(1, int(initial_cap * 0.65)) if initial_cap >= 4 else initial_cap
                for item in ordered_kws[:primary_cap]:
                    _enqueue_probe(item["text"], "1", None, cap=initial_cap)
                # Close-variant probes (plural/singular flip + hyphen) for top zero-imp & core keywords
                for item in ordered_kws:
                    if len(planned_probes) >= initial_cap:
                        break
                    for var_q in _generate_close_variant_probes(item["text"]):
                        _enqueue_probe(var_q, "1", None, cap=initial_cap)
                # Overflow primary keywords up to initial_cap (leaving phrase_reserve intact!)
                for item in ordered_kws[primary_cap:]:
                    if len(planned_probes) >= initial_cap:
                        break
                    _enqueue_probe(item["text"], "1", None, cap=initial_cap)

                truncated_primary_kws: list[str] = []
                non_truncated_probed_kws: set[str] = set()
                probes_done = 0

                def _exec_kw_probe(q_txt: str, acc_v: str, mt_f: str | None) -> bool:
                    nonlocal probes_done
                    p_args: dict[str, Any] = {
                        "profile_id": pid_str,
                        "state": "enabled",
                        "keyword": q_txt,
                        "accurate": acc_v,
                    }
                    if mt_f:
                        p_args["match_type"] = mt_f
                    res_p = _call_negative_list_adaptive(kw_tool, p_args, kw_schema)
                    probes_done += 1
                    kw_meta["calls_made"] += res_p["calls_made"]
                    kw_meta["probes_executed"] += 1
                    if res_p["api_error"]:
                        kw_meta["api_errors"].append(f"kw={q_txt}:{res_p['api_error']}")
                        return False
                    rf_p = res_p["records_filtered"]
                    if rf_p is not None:
                        kw_meta["recordsFiltered_max"] = max(kw_meta["recordsFiltered_max"], rf_p)
                    kw_meta["fetched_raw_rows"] += len(res_p["rows"])
                    kw_meta["matched_rows"] += _ingest_sp_kw_rows(res_p["rows"])
                    if res_p["truncated"]:
                        kw_meta["truncated"] = True
                        kw_meta["truncated_queries"] += 1
                        return True
                    if acc_v == "1" and mt_f is None and q_txt:
                        non_truncated_probed_kws.add(q_txt.lower().strip())
                    return False

                for q_txt, acc_v, mt_f in planned_probes:
                    if probes_done >= initial_cap:
                        break
                    was_trunc = _exec_kw_probe(q_txt, acc_v, mt_f)
                    if was_trunc and mt_f is None:
                        truncated_primary_kws.append(q_txt)

                # Priority Phase 2: Follow-up negativePhrase split for truncated primary keywords using reserved slots
                for q_txt in truncated_primary_kws:
                    if probes_done >= probe_budget:
                        break
                    key_ph = (q_txt, "1", "negativePhrase")
                    if key_ph in seen_probes:
                        continue
                    seen_probes.add(key_ph)
                    _exec_kw_probe(q_txt, "1", "negativePhrase")

                # Phase 3: Backfill any unused reserve slots with remaining unprobed enabled keywords
                if probes_done < probe_budget:
                    for item in ordered_kws:
                        if probes_done >= probe_budget:
                            break
                        q_rem = item["text"].lower().strip()
                        key_rem = (q_rem, "1", None)
                        if not q_rem or key_rem in seen_probes:
                            continue
                        seen_probes.add(key_rem)
                        _exec_kw_probe(q_rem, "1", None)
                if non_truncated_probed_kws:
                    kw_meta["non_truncated_probed_keywords"] = sorted(non_truncated_probed_kws)

    kw_meta["returned_rows"] = len(neg_keywords)

    # ------------------------------------------------------------------
    # 2. Live API: `ad_sp_negative_target_profile_list` (Per active SP campaign_id)
    # ------------------------------------------------------------------
    tg_tool = "ad_sp_negative_target_profile_list"
    tg_schema = _probe_tool_schema(tg_tool)
    tg_meta = _init_tool_meta(tg_tool, tg_schema)

    def _ingest_sp_tg_rows(api_rows: list[dict]) -> int:
        matched = 0
        for r in api_rows:
            if not isinstance(r, dict):
                continue
            st_s = str(r.get("state") or "enabled").strip().lower()
            if st_s in ("archived", "deleted", "paused", "removed", "0"):
                continue
            cid_s = str(r.get("campaign_id") or "").strip()
            cname = str(r.get("campaign_name") or "").strip()
            c_pf = str(r.get("portfolio_id") or "").strip()
            if not _matches_target_sp_scope(cid_s, cname, c_pf):
                continue
            t_txt, t_mt = _extract_target_text_and_type(r)
            if not t_txt:
                continue
            matched += 1
            tid = str(r.get("target_id") or r.get("key") or "").strip()
            scope_lvl, raw_lvl_lbl, ag_clean = _normalize_negative_level_and_ag(
                r.get("negative_level"), r.get("ad_group_id")
            )
            c_meta = sp_camp_by_id.get(cid_s) or sp_camp_by_name.get(cname) or {}
            ag_name = str(r.get("ad_group_name") or group_name_by_id.get(ag_clean) or "").strip() if scope_lvl == "ad_group" else ""
            rec = {
                "target_id": tid,
                "negative_id": tid,
                "negative_ids": [tid] if tid else [],
                "expression": r.get("expression"),
                "exp_value": str(r.get("exp_value") or t_txt),
                "target_text": t_txt,
                "negative_text": t_txt,
                "match_type": t_mt,
                "negative_match_type": t_mt,
                "negative_level": raw_lvl_lbl,
                "ng_level": scope_lvl,
                "scope_level": scope_lvl,
                "state": st_s or "enabled",
                "campaign_id": int(cid_s) if cid_s.isdigit() else cid_s,
                "campaign_name": cname or str(c_meta.get("name") or c_meta.get("campaign_name") or ""),
                "campaign_state": str(r.get("campaign_state") or c_meta.get("state") or ""),
                "ad_group_id": "0" if scope_lvl == "campaign" else ag_clean,
                "ad_group_name": ag_name,
                "portfolio_id": c_pf or str(c_meta.get("portfolio_id") or portfolio_id or ""),
                "portfolio_name": str(r.get("portfolio_name") or c_meta.get("portfolio_name") or ""),
                "created_at": str(r.get("created_at") or ""),
                "creation_date": r.get("creation_date"),
                "ad_product": "SP",
                "source": tg_tool,
                "spends": _safe_num(r.get("spends")),
                "sales": _safe_num(r.get("sales")),
                "orders": int(_safe_num(r.get("orders"))),
                "clicks": int(_safe_num(r.get("clicks"))),
            }
            _upsert_tg(rec)
        return matched

    if pid_str:
        enabled_sp_cids = [
            cid for cid, c in sp_camp_by_id.items()
            if str(c.get("state") or "").strip().lower() == "enabled"
        ]
        target_tg_cids = enabled_sp_cids if enabled_sp_cids else list(sp_camp_by_id.keys())
        target_tg_cids.sort(key=lambda cid: -_safe_num(sp_camp_by_id[cid].get("spends")))
        target_tg_cids = target_tg_cids[:40]

        if target_tg_cids and tg_schema.get("has_campaign_filter"):
            for cid in target_tg_cids:
                tg_meta["called"] = True
                res_t = _call_negative_list_adaptive(
                    tg_tool,
                    {"profile_id": pid_str, "campaign_id": [cid], "state": "enabled"},
                    tg_schema,
                )
                tg_meta["calls_made"] += res_t["calls_made"]
                if res_t["api_error"]:
                    tg_meta["api_errors"].append(f"cid={cid}:{res_t['api_error']}")
                    continue
                rf_t = res_t["records_filtered"]
                if rf_t is not None:
                    tg_meta["recordsFiltered"] += rf_t
                    tg_meta["recordsFiltered_max"] = max(tg_meta["recordsFiltered_max"], rf_t)
                tg_meta["fetched_raw_rows"] += len(res_t["rows"])
                tg_meta["matched_rows"] += _ingest_sp_tg_rows(res_t["rows"])
                if res_t["truncated"]:
                    tg_meta["truncated"] = True
                    tg_meta["truncated_queries"] += 1
                    # Also explicitly pull campaign-level target negatives so they aren't hidden behind >25 ad-group rows
                    if not tg_schema.get("has_pagination") and "negative_level" in (tg_schema.get("properties") or set()):
                        res_tcl = _call_negative_list_adaptive(
                            tg_tool,
                            {
                                "profile_id": pid_str,
                                "campaign_id": [cid],
                                "negative_level": ["campaign"],
                                "state": "enabled",
                            },
                            tg_schema,
                        )
                        tg_meta["calls_made"] += res_tcl["calls_made"]
                        if not res_tcl["api_error"]:
                            tg_meta["fetched_raw_rows"] += len(res_tcl["rows"])
                            tg_meta["matched_rows"] += _ingest_sp_tg_rows(res_tcl["rows"])
        elif portfolio_id and tg_schema.get("has_portfolio_filter"):
            tg_meta["called"] = True
            res_t = _call_negative_list_adaptive(
                tg_tool,
                {"profile_id": pid_str, "portfolio_id": [str(portfolio_id).strip()], "state": "enabled"},
                tg_schema,
            )
            tg_meta["calls_made"] += res_t["calls_made"]
            if res_t["api_error"]:
                tg_meta["api_errors"].append(f"pf={portfolio_id}:{res_t['api_error']}")
            else:
                rf_t = res_t["records_filtered"]
                if rf_t is not None:
                    tg_meta["recordsFiltered"] = rf_t
                    tg_meta["recordsFiltered_max"] = rf_t
                tg_meta["fetched_raw_rows"] += len(res_t["rows"])
                tg_meta["matched_rows"] += _ingest_sp_tg_rows(res_t["rows"])
                if res_t["truncated"]:
                    tg_meta["truncated"] = True
                    tg_meta["truncated_queries"] += 1

    tg_meta["returned_rows"] = len(neg_targets)

    # ------------------------------------------------------------------
    # 3. Merge structured `search_terms.json` (`st_negatives[]`/`kw_negatives[]`)
    #    (enriches spend/sales/orders and ensures zero loss under API truncation or offline tests)
    # ------------------------------------------------------------------
    st_path = outdir / "search_terms.json"
    if st_path.exists():
        try:
            st_data = json.loads(st_path.read_text(encoding="utf-8"))
        except Exception:
            st_data = []
        for sr in (st_data if isinstance(st_data, list) else []):
            if not isinstance(sr, dict):
                continue
            cid_s = str(sr.get("campaign_id") or "").strip()
            cname = str(sr.get("campaign_name") or "").strip()
            if sp_camp_by_id and cid_s and cid_s not in sp_camp_by_id and cname not in sp_camp_by_name:
                continue
            q = str(sr.get("query") or "").strip()
            if not q:
                continue
            is_asin_q = bool(re.fullmatch(r"b0[0-9a-z]{8}", q.lower()))
            ag_raw = sr.get("ad_group_id")
            ag_str = str(ag_raw or "").strip()
            ag_name = str(sr.get("ad_group_name") or group_name_by_id.get(ag_str) or "").strip()
            c_meta = sp_camp_by_id.get(cid_s) or sp_camp_by_name.get(cname) or {}
            c_pf_id = str(c_meta.get("portfolio_id") or portfolio_id or "")

            struct_list: list[dict] = []
            for skey in ("st_negatives", "kw_negatives"):
                sval = sr.get(skey)
                if isinstance(sval, list):
                    for entry in sval:
                        if isinstance(entry, dict):
                            struct_list.append(entry)

            label_str = str(sr.get("st_negative") or sr.get("kw_negative") or "").strip()
            if not struct_list:
                if not label_str or label_str in ("--", "0", "null", "None"):
                    continue
                struct_list = [{
                    "negative_id": [],
                    "match_type": label_str,
                    "ng_level": "ad_group" if ("广告组" in label_str or ag_raw not in (None, 0, "0", "")) else "campaign",
                }]

            for entry in struct_list:
                raw_ids = entry.get("negative_id")
                if isinstance(raw_ids, list):
                    id_list = [str(x).strip() for x in raw_ids if str(x).strip()]
                elif raw_ids is not None and str(raw_ids).strip():
                    id_list = [str(raw_ids).strip()]
                else:
                    id_list = []
                primary_id = id_list[0] if id_list else ""
                mt_norm = _normalize_st_neg_match_type(str(entry.get("match_type") or ""), label_str, is_asin=is_asin_q)
                scope_lvl, raw_lvl_lbl, ag_clean = _normalize_negative_level_and_ag(
                    entry.get("ng_level") or label_str, ag_raw
                )
                rec = {
                    "negative_id": primary_id,
                    "negative_ids": id_list,
                    "campaign_id": int(cid_s) if cid_s.isdigit() else cid_s,
                    "campaign_name": cname,
                    "ad_group_id": "0" if scope_lvl == "campaign" else (ag_raw if ag_raw not in (None, "") else ag_clean),
                    "ad_group_name": ag_name if scope_lvl == "ad_group" else "",
                    "portfolio_id": c_pf_id,
                    "negative_level": raw_lvl_lbl,
                    "ng_level": scope_lvl,
                    "scope_level": scope_lvl,
                    "ad_product": "SP",
                    "state": "enabled",
                    "negative_text": q,
                    "negative_match_type": mt_norm,
                    "match_type": mt_norm,
                    "raw_label": label_str or str(entry.get("match_type") or ""),
                    "source": "search_terms_structured",
                    "spends": _safe_num(sr.get("spends")),
                    "sales": _safe_num(sr.get("sales")),
                    "orders": int(_safe_num(sr.get("orders"))),
                    "clicks": int(_safe_num(sr.get("clicks"))),
                }
                if is_asin_q or mt_norm in ("negativeTarget", "asinSameAs", "asinBrandSameAs"):
                    rec["target_id"] = primary_id
                    rec["target_text"] = q.upper() if is_asin_q else q
                    rec["exp_value"] = rec["target_text"]
                    _upsert_tg(rec)
                else:
                    rec["keyword_id"] = primary_id
                    rec["keyword_text"] = q
                    _upsert_kw(rec)

    # 4. BUGFIX-21 (N9): Schema-strict paginated negative-target operation log supplement
    #    - Uses `operate_object: ["negative_keyword", "negative_target"]` (replaces noisy `search_type="negative_target"`)
    #    - Paginates up to `max_pages=10` per batch with cross-page ID deduplication & early termination
    #    - Filters out non-negative `type=campaigns` OOB / `keywords` noise client-side
    #    - When `portfolio_id` is None/empty (e.g. ASIN-aggregated portfolios like B0XXXXXXXX), strictly scopes via
    #      `campaign_id` batches (<=50/batch) + client-side campaign filter to eliminate cross-shop leakage!
    op_log_count = 0
    sp_op_log_meta: dict[str, Any] = {}
    try:
        if pid_str:
            op_rows, sp_op_log_meta = _fetch_negative_op_logs_paginated(
                pid_str=pid_str,
                ads_types=["sp"],
                portfolio_id=portfolio_id,
                campaign_ids=list(sp_camp_by_id.keys()),
                allowed_campaign_names=list(sp_camp_by_name.keys()),
                lookback_days=28,
                max_pages=10,
            )
            save(outdir / "sp_negative_op_logs.json", op_rows)
            op_log_count = len(op_rows)
    except Exception:
        pass

    kw_meta["returned_rows"] = len(neg_keywords)
    tg_meta["returned_rows"] = len(neg_targets)
    tools_store = static_neg_meta_out.setdefault("tools", {}) if isinstance(static_neg_meta_out, dict) else {}
    tools_store[kw_tool] = kw_meta
    tools_store[tg_tool] = tg_meta
    finalized = _finalize_static_negatives_meta(tools_store)
    if sp_op_log_meta:
        finalized["sp_negative_op_logs_meta"] = sp_op_log_meta
    if isinstance(static_neg_meta_out, dict):
        static_neg_meta_out.clear()
        static_neg_meta_out.update(finalized)
    save(outdir / "static_negatives_meta.json", finalized)

    print(
        f"[v2.2.3 Static Negatives SP] keywords={len(neg_keywords)} (api_calls={kw_meta['calls_made']}, "
        f"truncated={kw_meta['truncated']}), targets={len(neg_targets)} (api_calls={tg_meta['calls_made']}, "
        f"truncated={tg_meta['truncated']}), op_logs={op_log_count} (pages={sp_op_log_meta.get('pages_fetched', 0)}, "
        f"noise_dropped={sp_op_log_meta.get('noise_dropped_rows', 0)}, scope={sp_op_log_meta.get('scoped_by', 'n/a')}); "
        f"coverage={finalized['coverage_status']}.",
        file=sys.stderr,
    )
    save(outdir / "sp_negative_keywords.json", neg_keywords)
    save(outdir / "sp_negative_targets.json", neg_targets)
    return {
        "sp_negative_keywords": len(neg_keywords),
        "sp_negative_targets": len(neg_targets),
        "sp_negative_op_logs": op_log_count,
    }


def _is_negative_op_log_row(row: dict[str, Any]) -> bool:
    """BUGFIX-21 (N9): Keep ONLY negative-keyword / negative-target operation log rows (drop campaign OOB / keyword noise)."""
    if not isinstance(row, dict):
        return False
    op_obj = str(row.get("operate_object") or "").strip().lower()
    r_type = str(row.get("type") or "").strip().lower()
    api_url = str(row.get("api_url") or "").strip()
    return ("neg" in op_obj) or ("neg" in r_type) or ("否定" in api_url)


def _fetch_negative_op_logs_paginated(
    pid_str: str,
    ads_types: list[str],
    portfolio_id: str | None = None,
    campaign_ids: list[str] | None = None,
    allowed_campaign_names: list[str] | None = None,
    lookback_days: int = 28,
    max_pages: int = 10,
    log_type: str = "history",
    _caller: Any = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """BUGFIX-21 (N9): Schema-strict paginated `ad_operation_log_standard` fetcher for negative operations.
    Conforms strictly to `additionalProperties=False` live schema (required: profile_id, log_type, report_date, page, order).
    Uses `operate_object=["negative_keyword", "negative_target"]`, deduplicates across pages, drops non-negative noise,
    and scopes by `campaign_id` batches (<=50/call) + strict client-side campaign filter when `portfolio_id` is None/empty.
    """
    call_fn = _caller or lx.action
    end_d = date.today().isoformat()
    start_d = (date.today() - timedelta(days=max(1, int(lookback_days)))).isoformat()
    pf_clean = str(portfolio_id or "").strip()
    if pf_clean.lower() in ("", "none", "null", "0"):
        pf_clean = ""
    cid_list = sorted({
        str(c).strip() for c in (campaign_ids or [])
        if str(c).strip() and str(c).strip().lower() not in ("0", "none", "null")
    })
    cid_set = set(cid_list)
    cname_set = {str(n).strip() for n in (allowed_campaign_names or []) if str(n).strip()}

    meta: dict[str, Any] = {
        "date_range": f"{start_d} - {end_d}",
        "ads_types": list(ads_types),
        "log_type": log_type,
        "scoped_by": "portfolio_id" if pf_clean else ("campaign_id_chunks" if cid_list else "skipped_unscoped"),
        "pages_fetched": 0,
        "raw_rows": 0,
        "filtered_neg_rows": 0,
        "noise_dropped_rows": 0,
        "cross_scope_dropped_rows": 0,
        "recordsFiltered": 0,
        "truncated": False,
        "errors": [],
    }
    if not pid_str or meta["scoped_by"] == "skipped_unscoped":
        return [], meta

    batches: list[dict[str, Any]] = (
        [{"portfolio_id": [pf_clean]}]
        if pf_clean
        else [{"campaign_id": cid_list[i:i + 50]} for i in range(0, len(cid_list), 50)]
    )
    base_params: dict[str, Any] = {
        "profile_id": str(pid_str),
        "log_type": log_type,
        "report_date": f"{start_d} - {end_d}",
        "order": [],
        "ads_type": list(ads_types),
        "operate_object": ["negative_keyword", "negative_target"],
    }

    collected: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    eff_max_pages = max(1, int(max_pages))

    for batch_filter in batches:
        batch_rf: int | None = None
        batch_raw_seen = 0
        for page_num in range(1, eff_max_pages + 1):
            req_params = dict(base_params, **batch_filter, page=page_num)
            res = call_fn("ad_operation_log_standard", req_params)
            meta["pages_fetched"] += 1
            if not isinstance(res, dict):
                meta["errors"].append(f"page={page_num}:non_dict_response")
                break
            err = lx.extract_api_error(res)
            if err:
                meta["errors"].append(f"page={page_num}:{err}")
                break
            rf = _extract_records_filtered(res)
            if rf is not None:
                batch_rf = rf if batch_rf is None else max(batch_rf, rf)
            rows = lx.rows(res)
            if not rows:
                break
            meta["raw_rows"] += len(rows)
            batch_raw_seen += len(rows)
            new_in_page = 0
            oldest_dt_in_page = ""
            for r in rows:
                if not isinstance(r, dict):
                    continue
                r_dt = str(r.get("local_time") or r.get("created_at") or "")[:10]
                if r_dt and (not oldest_dt_in_page or r_dt < oldest_dt_in_page):
                    oldest_dt_in_page = r_dt
                rid = str(r.get("id") or "").strip()
                dedup_k = f"id:{rid}" if rid else (
                    f"{r.get('created_at') or r.get('local_time')}|{r.get('campaignId') or r.get('campaign_id')}|"
                    f"{r.get('operate_object')}|{r.get('expression') or r.get('searchtext')}|{r.get('new_logs')}"
                )
                if dedup_k in seen_ids:
                    continue
                seen_ids.add(dedup_k)
                new_in_page += 1
                if not _is_negative_op_log_row(r):
                    meta["noise_dropped_rows"] += 1
                    continue
                r_cid = str(r.get("campaignId") or r.get("campaign_id") or "").strip()
                r_cname = str(r.get("campaigns_name") or r.get("campaign_name") or "").strip()
                r_pf = str(r.get("portfolio_id") or "").strip()
                if not pf_clean:
                    in_scope = (bool(r_cid) and r_cid in cid_set) or (bool(r_cname) and r_cname in cname_set)
                    if not in_scope:
                        meta["cross_scope_dropped_rows"] += 1
                        continue
                elif r_pf and r_pf not in ("0", "None", pf_clean) and (not r_cid or r_cid not in cid_set):
                    meta["cross_scope_dropped_rows"] += 1
                    continue
                collected.append(r)
            if len(rows) < 100 or new_in_page == 0:
                break
            if batch_rf is not None and batch_raw_seen >= batch_rf:
                break
            if oldest_dt_in_page and oldest_dt_in_page < start_d:
                break
        if batch_rf is not None:
            meta["recordsFiltered"] += batch_rf
            if batch_raw_seen < batch_rf:
                meta["truncated"] = True

    meta["filtered_neg_rows"] = len(collected)
    return collected, meta


CHANGE_OP_LOG_OPERATE_OBJECTS: tuple[str, ...] = (
    "keyword",
    "product_target",
    "auto_target",
    "campaign",
    "ad_group",
)

_CHANGE_OP_LOG_ALLOWED_OBJECTS = frozenset({
    "keyword", "keywords",
    "product_target", "product_targets",
    "auto_target", "auto_targets",
    "campaign", "campaigns",
    "ad_group", "ad_groups", "adgroup",
})

_CHANGE_OP_LOG_ALLOWED_TYPES = frozenset({
    "keyword", "keywords",
    "target", "targets",
    "producttarget", "producttargets", "product_target", "product_targets",
    "autotarget", "autotargets", "auto_target", "auto_targets",
    "campaign", "campaigns",
    "adgroup", "adgroups", "ad_group", "ad_groups",
})

_CHANGE_OP_LOG_OOB_TOKEN_RE = re.compile(
    r"^(?:(?:广告活动|投放|预算)?状态\s*[:：]\s*|"
    r"(?:serving[_\s]?status|delivery[_\s]?status|budget[_\s]?status|status)\s*[:：]\s*)?"
    r"(?:"
    r"(?:广告活动|组合|账户)?(?:已)?超(?:出)?预算"
    r"|在预算内|预算内|恢复(?:至)?预算内|恢复预算|预算(?:已)?(?:耗尽|用完|不足)"
    r"|(?:campaign[_\s]+|portfolio[_\s]+|account[_\s]+)?out[_\s]+of[_\s]+budget"
    r"|(?:campaign[_\s]+)?in[_\s]+budget"
    r"|budget[_\s]+exhausted"
    r")$",
    re.IGNORECASE,
)

_CHANGE_OP_LOG_DELIVERY_SIDE_RE = re.compile(
    r"^(?:(?:广告活动|投放)?状态\s*[:：]\s*|(?:serving[_\s]?status|delivery[_\s]?status)\s*[:：]\s*)?"
    r"(?:正在投放|投放中|delivering)$",
    re.IGNORECASE,
)


def _flatten_op_log_entries(val: Any) -> list[str]:
    """Flatten LingXing `old_logs`/`new_logs` (list, str, dict, or scalar) into clean text entries."""
    out: list[str] = []
    if val is None:
        return out
    if isinstance(val, list):
        for item in val:
            out.extend(_flatten_op_log_entries(item))
    elif isinstance(val, dict):
        for k, v in val.items():
            ks = str(k).strip()
            vs = str(v).strip() if v is not None else ""
            if ks or vs:
                out.append(f"{ks} : {vs}" if ks and vs else (ks or vs))
    else:
        s = str(val).strip()
        if s:
            out.append(s)
    return out


def _is_change_op_log_row(row: dict[str, Any]) -> bool:
    """v2.2.8 (Item #10): Keep valid SP change operation log rows (`keyword`, `product_target`, `auto_target`,
    `campaign`, `ad_group`), while dropping negative-only rows (already in `sp_negative_op_logs.json`),
    non-target objects (e.g. `product_ad`/`portfolio`/`profile`), failed pushes, empty no-change rows,
    and system OOB/budget-exhausted alert noise (e.g. `在预算内 <-> 超预算` with no real edit).
    """
    if not isinstance(row, dict):
        return False
    if _is_negative_op_log_row(row):
        return False
    code_up = str(row.get("code") or "").strip().upper()
    if code_up in ("FAIL", "FAILED", "ERROR"):
        return False

    op_obj = str(row.get("operate_object") or "").strip().lower()
    r_type = str(row.get("type") or "").strip().lower()
    api_url = str(row.get("api_url") or "").strip()

    if op_obj:
        if op_obj not in _CHANGE_OP_LOG_ALLOWED_OBJECTS:
            return False
    else:
        type_ok = r_type in _CHANGE_OP_LOG_ALLOWED_TYPES
        url_ok = (
            any(tok in api_url for tok in ("关键词", "商品投放", "自动投放", "投放", "广告活动", "广告组"))
            and not any(bad in api_url for bad in ("否定", "商品广告", "产品广告", "广告组合"))
        )
        if not (type_ok or url_ok):
            return False

    entries = _flatten_op_log_entries(row.get("old_logs")) + _flatten_op_log_entries(row.get("new_logs"))
    if not entries:
        for fallback_key in ("old_value", "new_value", "operate_desc"):
            entries.extend(_flatten_op_log_entries(row.get(fallback_key)))
    if not entries:
        return False

    # Drop pure system OOB / budget-exhausted delivery alerts (preserve mixed rows that also edit budget/bid/state)
    oob_hits = 0
    non_oob_hits = 0
    for ent in entries:
        parts = [p.strip() for p in re.split(r"\s*(?:->|→|=>)\s*", ent) if p.strip()]
        if not parts:
            continue
        for part in parts:
            if _CHANGE_OP_LOG_OOB_TOKEN_RE.match(part):
                oob_hits += 1
            elif _CHANGE_OP_LOG_DELIVERY_SIDE_RE.match(part):
                continue
            else:
                non_oob_hits += 1
    if non_oob_hits == 0:
        return False
    return True


def _fetch_change_op_logs_paginated(
    pid_str: str,
    ads_types: list[str] | None = None,
    portfolio_id: str | None = None,
    campaign_ids: list[str] | None = None,
    allowed_campaign_names: list[str] | None = None,
    lookback_days: int = 14,
    max_pages: int = 10,
    log_type: str = "history",
    _caller: Any = None,
    _today: date | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """v2.2.8 (Item #10): Schema-strict paginated `ad_operation_log_standard` fetcher for SP manual/change logs.
    Conforms strictly to `additionalProperties=False` live schema (required: profile_id, log_type, report_date,
    page, order). Queries `operate_object=["keyword", "product_target", "auto_target", "campaign", "ad_group"]`,
    deduplicates across pages/batches by `id` (with composite fallback), filters out negative-only and system OOB
    alert noise client-side, and strictly scopes by `portfolio_id` or `campaign_id` chunks (<=50/batch) + client-side
    campaign whitelist when `portfolio_id` is None/empty (zero cross-shop leakage).
    """
    call_fn = _caller or lx.action
    eff_ads_types = list(ads_types) if ads_types else ["sp"]
    ref_today = _today or date.today()
    end_d = ref_today.isoformat()
    start_d = (ref_today - timedelta(days=max(1, int(lookback_days)))).isoformat()
    pf_clean = str(portfolio_id or "").strip()
    if pf_clean.lower() in ("", "none", "null", "0"):
        pf_clean = ""
    cid_list = sorted({
        str(c).strip() for c in (campaign_ids or [])
        if str(c).strip() and str(c).strip().lower() not in ("0", "none", "null")
    })
    cid_set = set(cid_list)
    cname_set = {str(n).strip() for n in (allowed_campaign_names or []) if str(n).strip()}

    meta: dict[str, Any] = {
        "date_range": f"{start_d} - {end_d}",
        "ads_types": eff_ads_types,
        "operate_objects": list(CHANGE_OP_LOG_OPERATE_OBJECTS),
        "log_type": log_type,
        "scoped_by": "portfolio_id" if pf_clean else ("campaign_id_chunks" if cid_list else "skipped_unscoped"),
        "pages_fetched": 0,
        "raw_rows": 0,
        "kept_rows": 0,
        "noise_dropped_rows": 0,
        "cross_scope_dropped_rows": 0,
        "recordsFiltered": 0,
        "truncated": False,
        "errors": [],
    }
    if not pid_str or meta["scoped_by"] == "skipped_unscoped":
        return [], meta

    batches: list[dict[str, Any]] = (
        [{"portfolio_id": [pf_clean]}]
        if pf_clean
        else [{"campaign_id": cid_list[i:i + 50]} for i in range(0, len(cid_list), 50)]
    )
    base_params: dict[str, Any] = {
        "profile_id": str(pid_str),
        "log_type": log_type,
        "report_date": f"{start_d} - {end_d}",
        "order": [],
        "ads_type": eff_ads_types,
        "operate_object": list(CHANGE_OP_LOG_OPERATE_OBJECTS),
    }

    collected: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    eff_max_pages = max(1, int(max_pages))

    for batch_filter in batches:
        batch_rf: int | None = None
        batch_raw_seen = 0
        covered_start_date = False
        hit_page_limit = False
        for page_num in range(1, eff_max_pages + 1):
            req_params = dict(base_params, **batch_filter, page=page_num)
            try:
                res = call_fn("ad_operation_log_standard", req_params)
            except Exception as exc:
                meta["pages_fetched"] += 1
                meta["errors"].append(f"page={page_num}:exception:{exc}")
                break
            meta["pages_fetched"] += 1
            if not isinstance(res, dict):
                meta["errors"].append(f"page={page_num}:non_dict_response")
                break
            err = lx.extract_api_error(res)
            if err:
                meta["errors"].append(f"page={page_num}:{err}")
                break
            rf = _extract_records_filtered(res)
            if rf is not None:
                batch_rf = rf if batch_rf is None else max(batch_rf, rf)
            rows = lx.rows(res)
            if not rows:
                break
            meta["raw_rows"] += len(rows)
            batch_raw_seen += len(rows)
            new_in_page = 0
            oldest_dt_in_page = ""
            for r in rows:
                if not isinstance(r, dict):
                    continue
                dt_candidates = [
                    str(r.get("local_time") or "")[:10],
                    str(r.get("created_at") or "")[:10],
                ]
                dt_candidates = [d for d in dt_candidates if len(d) == 10 and d[4] == "-"]
                r_dt = max(dt_candidates) if dt_candidates else ""
                if r_dt and (not oldest_dt_in_page or r_dt < oldest_dt_in_page):
                    oldest_dt_in_page = r_dt
                rid = str(r.get("id") or "").strip()
                dedup_k = f"id:{rid}" if rid else (
                    f"{r.get('local_time') or r.get('created_at')}|"
                    f"{r.get('campaignId') or r.get('campaign_id')}|"
                    f"{r.get('adGroupId') or r.get('ad_group_id')}|"
                    f"{r.get('operate_object') or r.get('type')}|"
                    f"{r.get('keywordId') or r.get('keyword_id') or r.get('targetId') or r.get('target_id') or r.get('typeid')}|"
                    f"{r.get('expression') or r.get('searchtext') or r.get('keyword_text')}|"
                    f"{r.get('old_logs') or r.get('old_value')}|"
                    f"{r.get('new_logs') or r.get('new_value')}"
                )
                if dedup_k in seen_ids:
                    continue
                seen_ids.add(dedup_k)
                new_in_page += 1
                if not _is_change_op_log_row(r):
                    meta["noise_dropped_rows"] += 1
                    continue
                r_cid = str(r.get("campaignId") or r.get("campaign_id") or "").strip()
                r_cname = str(r.get("campaigns_name") or r.get("campaign_name") or "").strip()
                r_pf = str(r.get("portfolio_id") or "").strip()
                if not pf_clean:
                    in_scope = (bool(r_cid) and r_cid in cid_set) or (bool(r_cname) and r_cname in cname_set)
                    if not in_scope:
                        meta["cross_scope_dropped_rows"] += 1
                        continue
                elif r_pf and r_pf not in ("0", "None", "null", pf_clean) and (not r_cid or r_cid not in cid_set):
                    meta["cross_scope_dropped_rows"] += 1
                    continue
                collected.append(r)
            if len(rows) < 100 or new_in_page == 0:
                break
            if batch_rf is not None and batch_raw_seen >= batch_rf:
                break
            if oldest_dt_in_page and oldest_dt_in_page < start_d:
                covered_start_date = True
                break
            if page_num == eff_max_pages:
                hit_page_limit = True
        if batch_rf is not None:
            meta["recordsFiltered"] += batch_rf
            if batch_raw_seen < batch_rf and not covered_start_date:
                meta["truncated"] = True
        elif hit_page_limit:
            meta["truncated"] = True

    meta["kept_rows"] = len(collected)
    return collected, meta


def fetch_sp_change_op_logs(
    profile_id: str,
    local_campaigns: list[dict],
    asin_keys: set[str],
    portfolio_id: str | None,
    outdir: Path,
    lookback_days: int = 14,
    max_pages: int = 10,
    _caller: Any = None,
    _today: date | None = None,
) -> tuple[dict[str, int], dict[str, Any]]:
    """v2.2.8 (Item #10): Fetch recent SP bid/budget/placement/strategy/state change operation logs
    into `sp_change_op_logs.json` without touching `sp_negative_op_logs.json` (non-fatal).
    """
    pid_str = str(profile_id or "").strip()
    sp_camp_ids: list[str] = []
    sp_camp_names: list[str] = []
    for c in (local_campaigns if isinstance(local_campaigns, list) else []):
        if not isinstance(c, dict) or _is_brand_or_display_campaign(c):
            continue
        cid_str = str(c.get("campaign_id") or c.get("key") or "").strip()
        cname = str(c.get("name") or c.get("campaign_name") or "").strip()
        if portfolio_id:
            c_pf = str(c.get("portfolio_id") or "").strip()
            if c_pf and c_pf != str(portfolio_id).strip():
                continue
        elif asin_keys and cid_str not in asin_keys and cname not in asin_keys:
            continue
        if cid_str:
            sp_camp_ids.append(cid_str)
        if cname:
            sp_camp_names.append(cname)

    if not sp_camp_ids and not sp_camp_names and asin_keys:
        for k in asin_keys:
            ks = str(k or "").strip()
            if not ks:
                continue
            if ks.isdigit():
                sp_camp_ids.append(ks)
            else:
                sp_camp_names.append(ks)

    change_rows, change_meta = _fetch_change_op_logs_paginated(
        pid_str=pid_str,
        ads_types=["sp"],
        portfolio_id=portfolio_id,
        campaign_ids=sp_camp_ids,
        allowed_campaign_names=sp_camp_names,
        lookback_days=lookback_days,
        max_pages=max_pages,
        _caller=_caller,
        _today=_today,
    )
    save(outdir / "sp_change_op_logs.json", change_rows)
    print(
        f"[v2.2.8 Change Op Logs SP] kept={len(change_rows)} (raw={change_meta.get('raw_rows', 0)}, "
        f"pages={change_meta.get('pages_fetched', 0)}, noise_dropped={change_meta.get('noise_dropped_rows', 0)}, "
        f"cross_scope_dropped={change_meta.get('cross_scope_dropped_rows', 0)}, "
        f"scope={change_meta.get('scoped_by', 'n/a')}, truncated={change_meta.get('truncated', False)}).",
        file=sys.stderr,
    )
    return {"sp_change_op_logs": len(change_rows)}, change_meta


def probe_shared_brand_and_hsa_intelligence(
    sid: str,
    profile_id: str,
    asin: str,
    portfolio_id: str | None,
    local_campaigns: list[dict],
    asin_keys: set[str],
    multi_win: dict[str, str],
    outdir: Path,
    max_workers: int = DEFAULT_CONCURRENCY,
    local_ad_groups: list[dict] | None = None,
    static_neg_meta_out: dict[str, Any] | None = None,
) -> dict[str, int]:
    """Detect cross-portfolio shared SB/SBV/SD campaigns containing target ASIN, and pull SB/SD static negatives & 7d placements."""
    extra_counts: dict[str, int] = {}
    asin_up = asin.strip().upper()
    pid_str = str(profile_id)
    acct_param = _account_id_param(sid, profile_id)
    w30 = multi_win["macro_30d"]
    w7 = multi_win["recent_7d"]

    # Determine primary portfolio_id fallback when --portfolio was omitted
    eff_pf_id = str(portfolio_id).strip() if portfolio_id else ""
    if not eff_pf_id:
        pf_spend: dict[str, float] = {}
        for lc in (local_campaigns if isinstance(local_campaigns, list) else []):
            if not isinstance(lc, dict) or _is_brand_or_display_campaign(lc):
                continue
            cid_s = str(lc.get("campaign_id") or lc.get("key") or "")
            cn_s = str(lc.get("name") or lc.get("campaign_name") or "")
            if asin_keys and cid_s not in asin_keys and cn_s not in asin_keys:
                continue
            pf_s = str(lc.get("portfolio_id") or "").strip()
            if pf_s:
                pf_spend[pf_s] = pf_spend.get(pf_s, 0.0) + _safe_num(lc.get("spends")) + 0.01
        if pf_spend:
            eff_pf_id = max(pf_spend.items(), key=lambda kv: kv[1])[0]

    shared_campaigns: list[dict] = []
    store_brand_camps_30d: list[dict] = []
    try:
        store_all_30d = lx.paginate(
            "ad_campaign_report",
            base_report_params(pid_str, w30, {"length": 500}),
            max_pages=6,
        )
        store_brand_camps_30d = [
            c for c in store_all_30d
            if isinstance(c, dict)
            and (c.get("campaign_id") or c.get("key"))
            and (c.get("name") or c.get("campaign_name"))
            and _is_brand_or_display_campaign(c)
        ]
    except Exception as exc:
        print(f"Warning: store-wide brand campaign probe failed: {exc}", file=sys.stderr)

    # MCP-1 (A-01): Enrich SD creative ASINs via official ad_campaign_product_report(sponsored_type=["sd"]).
    # DEPRECATED upstream tools `ad_hsa_campaigns` & `ad_sd_product_ads` (code=102) are no longer called;
    # SB/SBV ASINs are already extracted directly from `ad_campaign_report.creative_asins`.
    camp_asin_map: dict[str, set[str]] = {}
    has_sd_campaigns = False
    for c in store_brand_camps_30d:
        cid_s = str(c.get("campaign_id") or c.get("key") or "").strip()
        extracted = _extract_campaign_asins(c)
        if extracted:
            camp_asin_map[cid_s] = extracted
        else:
            fmt = _detect_ad_format(c)
            if fmt == "SD":
                has_sd_campaigns = True

    if has_sd_campaigns:
        try:
            pid_int_sd = int(pid_str) if pid_str.isdigit() else pid_str
            sd_ads = lx.paginate(
                "ad_campaign_product_report",
                {
                    "report_date": w30,
                    "profile_id": pid_int_sd,
                    "sponsored_type": ["sd"],
                    "page": 1,
                    "length": 100,
                    "sort_field": "spends",
                    "sort_type": "desc",
                    "with_ring": False,
                },
                max_pages=10,
            )
            for sa in sd_ads:
                cid_s = str(sa.get("campaign_id") or "").strip()
                a_val = str(sa.get("asin") or sa.get("advertised_asin") or "").strip().upper()
                if cid_s and re.fullmatch(r"B0[0-9A-Z]{8}", a_val):
                    camp_asin_map.setdefault(cid_s, set()).add(a_val)
        except Exception as exc:
            print(f"Warning: ad_campaign_product_report(sd) degraded gracefully: {exc}", file=sys.stderr)

    matched_raw: list[tuple[dict, list[str]]] = []
    for c in store_brand_camps_30d:
        cid_s = str(c.get("campaign_id") or c.get("key") or "").strip()
        c_asins = sorted(camp_asin_map.get(cid_s) or _extract_campaign_asins(c))
        if asin_up not in c_asins:
            continue
        c_pf = str(c.get("portfolio_id") or "").strip()
        # Exclude campaigns that already belong to the target portfolio itself
        if portfolio_id and c_pf == str(portfolio_id).strip():
            continue
        if not portfolio_id and eff_pf_id and c_pf == eff_pf_id and len(c_asins) <= 1:
            continue
        if not portfolio_id and not eff_pf_id and len(c_asins) <= 1:
            continue
        matched_raw.append((c, c_asins))

    brand_7d_by_cid: dict[str, dict] = {}
    if matched_raw:
        try:
            store_all_7d = lx.paginate(
                "ad_campaign_report",
                base_report_params(pid_str, w7, {"length": 500}),
                max_pages=6,
            )
            for c7 in store_all_7d:
                if isinstance(c7, dict) and (c7.get("campaign_id") or c7.get("key")):
                    brand_7d_by_cid[str(c7.get("campaign_id") or c7.get("key")).strip()] = c7
        except Exception:
            pass

    for c, c_asins in matched_raw:
        cid_s = str(c.get("campaign_id") or c.get("key") or "").strip()
        c7 = brand_7d_by_cid.get(cid_s) or {}
        sp30 = round(_safe_num(c.get("spends") or c.get("cost")), 2)
        sl30 = round(_safe_num(c.get("sales")), 2)
        od30 = int(_safe_num(c.get("orders")))
        ck30 = int(_safe_num(c.get("clicks")))
        im30 = int(_safe_num(c.get("impressions")))
        sp7 = round(_safe_num(c7.get("spends") or c7.get("cost")), 2)
        sl7 = round(_safe_num(c7.get("sales")), 2)
        od7 = int(_safe_num(c7.get("orders")))
        ck7 = int(_safe_num(c7.get("clicks")))
        im7 = int(_safe_num(c7.get("impressions")))

        item = dict(c)
        item["campaign_id"] = cid_s
        item["campaign_name"] = str(c.get("name") or c.get("campaign_name") or "")
        item["portfolio_id"] = str(c.get("portfolio_id") or "")
        item["portfolio_name"] = str(c.get("portfolio_name") or "")
        item["ad_format"] = _detect_ad_format(c)
        item["target_asin"] = asin_up
        item["creative_asins"] = c_asins
        item["shared_asin_count"] = len(c_asins)
        item["is_shared_multi_asin_campaign"] = True
        item["is_multi_asin"] = len(c_asins) > 1
        item["is_cross_portfolio"] = bool(eff_pf_id and item["portfolio_id"] != eff_pf_id)
        item["spend_30d"] = sp30
        item["sales_30d"] = sl30
        item["orders_30d"] = od30
        item["clicks_30d"] = ck30
        item["impressions_30d"] = im30
        item["acos_30d"] = _clean_acos_val(c.get("acos"), sp30, sl30)
        item["roas_30d"] = round(sl30 / sp30, 2) if sp30 > 0 else round(_safe_num(c.get("roas")), 2)
        item["cpc_30d"] = round(sp30 / ck30, 2) if ck30 > 0 else round(_safe_num(c.get("cpc")), 2)
        item["cvr_30d"] = round(od30 / ck30 * 100.0, 2) if ck30 > 0 else round(_safe_num(c.get("cvr")), 2)
        item["spend_7d"] = sp7
        item["sales_7d"] = sl7
        item["orders_7d"] = od7
        item["clicks_7d"] = ck7
        item["impressions_7d"] = im7
        item["acos_7d"] = _clean_acos_val(c7.get("acos"), sp7, sl7)
        shared_campaigns.append(item)

    shared_campaigns.sort(key=lambda x: x.get("spend_30d", 0.0), reverse=True)
    save(outdir / "shared_brand_campaigns.json", shared_campaigns)
    extra_counts["shared_brand_campaigns"] = len(shared_campaigns)

    # Collect local + shared HSA/SB/SBV and SD campaigns for conditional static negative & placement pulls
    relevant_hsa_by_cid: dict[str, dict[str, Any]] = {}
    relevant_sd_by_cid: dict[str, dict[str, Any]] = {}
    for lc in (local_campaigns if isinstance(local_campaigns, list) else []):
        if not isinstance(lc, dict):
            continue
        cid_s = str(lc.get("campaign_id") or lc.get("key") or "").strip()
        cname = str(lc.get("name") or lc.get("campaign_name") or "").strip()
        if not cid_s or not cname:
            continue
        fmt = _detect_ad_format(lc)
        if fmt not in ("SB", "SBV", "SD"):
            continue
        if not portfolio_id:
            lc_asins = camp_asin_map.get(cid_s) or _extract_campaign_asins(lc)
            if asin_up not in lc_asins and cid_s not in asin_keys and cname not in asin_keys:
                continue
        entry_meta = {
            "campaign_name": cname,
            "portfolio_id": str(lc.get("portfolio_id") or portfolio_id or ""),
            "portfolio_name": str(lc.get("portfolio_name") or ""),
            "ad_format": fmt,
            "is_shared_multi_asin_campaign": False,
        }
        if fmt in ("SB", "SBV"):
            relevant_hsa_by_cid[cid_s] = entry_meta
        elif fmt == "SD":
            relevant_sd_by_cid[cid_s] = entry_meta

    for sc in shared_campaigns:
        cid_s = str(sc.get("campaign_id") or "").strip()
        fmt = str(sc.get("ad_format") or _detect_ad_format(sc))
        entry_meta = {
            "campaign_name": str(sc.get("campaign_name") or sc.get("name") or ""),
            "portfolio_id": str(sc.get("portfolio_id") or ""),
            "portfolio_name": str(sc.get("portfolio_name") or ""),
            "ad_format": fmt,
            "is_shared_multi_asin_campaign": bool(sc.get("is_shared_multi_asin_campaign", True)),
        }
        if cid_s and fmt in ("SB", "SBV"):
            relevant_hsa_by_cid[cid_s] = entry_meta
        elif cid_s and fmt == "SD":
            relevant_sd_by_cid[cid_s] = entry_meta

    # Load existing tools_meta (if fetch_sp_static_negatives already populated static_neg_meta_out or disk file)
    tools_store: dict[str, dict[str, Any]] = {}
    if isinstance(static_neg_meta_out, dict) and isinstance(static_neg_meta_out.get("tools"), dict):
        tools_store.update(static_neg_meta_out["tools"])
    elif (outdir / "static_negatives_meta.json").exists():
        try:
            prev_m = json.loads((outdir / "static_negatives_meta.json").read_text(encoding="utf-8"))
            if isinstance(prev_m, dict) and isinstance(prev_m.get("tools"), dict):
                tools_store.update(prev_m["tools"])
        except Exception:
            pass

    if not relevant_hsa_by_cid and not relevant_sd_by_cid:
        return extra_counts

    # ------------------------------------------------------------------
    # 1 & 2. Official SB/SBV Static Negatives (`ad_sb_negative_keyword_profile_list`
    #        & `ad_sb_negative_target_profile_list`, replacing DEPRECATED `ad_hsa_negative_*`)
    # ------------------------------------------------------------------
    if relevant_hsa_by_cid:
        ag_source = local_ad_groups
        if ag_source is None:
            ag_path = outdir / "ad_groups.json"
            if ag_path.exists():
                try:
                    ag_source = json.loads(ag_path.read_text(encoding="utf-8"))
                except Exception:
                    ag_source = []
            else:
                ag_source = []

        hsa_ad_groups_by_cid: dict[str, list[tuple[str, str]]] = {}
        seen_ag_pairs: set[tuple[str, str]] = set()
        for g in (ag_source if isinstance(ag_source, list) else []):
            if not isinstance(g, dict):
                continue
            g_cid = str(g.get("campaign_id") or "").strip()
            g_id = str(g.get("ad_group_id") or g.get("key") or "").strip()
            g_name = str(g.get("name") or g.get("ad_group_name") or "").strip()
            if g_cid in relevant_hsa_by_cid and g_id and g_id != "0" and (g_cid, g_id) not in seen_ag_pairs:
                seen_ag_pairs.add((g_cid, g_id))
                hsa_ad_groups_by_cid.setdefault(g_cid, []).append((g_id, g_name))

        # Discover ad_group_id for cross-portfolio shared SB/SBV campaigns missing from portfolio-filtered ad_groups.json
        missing_ag_cids = [cid for cid in relevant_hsa_by_cid if not hsa_ad_groups_by_cid.get(cid)]
        if missing_ag_cids:
            try:
                sb_ag_rows = lx.paginate(
                    "ad_campaign_group_report",
                    base_report_params(pid_str, w30, {"with_ring": 0, "sponsored_type": ["sb", "sbv", "hsa"]}),
                    max_pages=4,
                )
                for g in sb_ag_rows:
                    if not isinstance(g, dict):
                        continue
                    g_cid = str(g.get("campaign_id") or "").strip()
                    g_id = str(g.get("ad_group_id") or g.get("key") or "").strip()
                    g_name = str(g.get("name") or g.get("ad_group_name") or "").strip()
                    if g_cid in relevant_hsa_by_cid and g_id and g_id != "0" and (g_cid, g_id) not in seen_ag_pairs:
                        seen_ag_pairs.add((g_cid, g_id))
                        hsa_ad_groups_by_cid.setdefault(g_cid, []).append((g_id, g_name))
            except Exception as exc:
                print(f"Warning: SB ad_group discovery degraded gracefully: {exc}", file=sys.stderr)

        sb_kw_tool = "ad_sb_negative_keyword_profile_list"
        sb_tg_tool = "ad_sb_negative_target_profile_list"
        sb_kw_schema = _probe_tool_schema(sb_kw_tool)
        sb_tg_schema = _probe_tool_schema(sb_tg_tool)
        sb_kw_meta = _init_tool_meta(sb_kw_tool, sb_kw_schema)
        sb_tg_meta = _init_tool_meta(sb_tg_tool, sb_tg_schema)

        hsa_neg_kws: list[dict] = []
        hsa_neg_tgs: list[dict] = []
        seen_sb_kw_ids: set[str] = set()
        seen_sb_tg_ids: set[str] = set()

        for cid, meta_h in relevant_hsa_by_cid.items():
            for ag_id, ag_name in hsa_ad_groups_by_cid.get(cid, []):
                # SB negative keywords (strict required: profile_id, campaign_id=[cid], ad_group_id=[ag_id], accurate="0")
                sb_kw_meta["called"] = True
                res_sbk = _call_negative_list_adaptive(
                    sb_kw_tool,
                    {
                        "profile_id": pid_str,
                        "campaign_id": [cid],
                        "ad_group_id": [ag_id],
                        "accurate": "0",
                        "state": "enabled",
                    },
                    sb_kw_schema,
                )
                sb_kw_meta["calls_made"] += res_sbk["calls_made"]
                pair_kw_rows: list[dict] = []
                if res_sbk["api_error"]:
                    sb_kw_meta["api_errors"].append(f"cid={cid}/ag={ag_id}:{res_sbk['api_error']}")
                else:
                    rf_sbk = res_sbk["records_filtered"]
                    if rf_sbk is not None:
                        sb_kw_meta["recordsFiltered"] += rf_sbk
                        sb_kw_meta["recordsFiltered_max"] = max(sb_kw_meta["recordsFiltered_max"], rf_sbk)
                    sb_kw_meta["fetched_raw_rows"] += len(res_sbk["rows"])
                    pair_kw_rows.extend(res_sbk["rows"])
                    # If truncated and unpaginated, split by negativePhrase & negativeExact to recover up to 30 rows
                    if res_sbk["truncated"] and not sb_kw_schema.get("has_pagination") and "match_type" in (sb_kw_schema.get("properties") or set()):
                        for mt_split in ("negativePhrase", "negativeExact"):
                            res_sp = _call_negative_list_adaptive(
                                sb_kw_tool,
                                {
                                    "profile_id": pid_str,
                                    "campaign_id": [cid],
                                    "ad_group_id": [ag_id],
                                    "accurate": "0",
                                    "state": "enabled",
                                    "match_type": mt_split,
                                },
                                sb_kw_schema,
                            )
                            sb_kw_meta["calls_made"] += res_sp["calls_made"]
                            if not res_sp["api_error"]:
                                sb_kw_meta["fetched_raw_rows"] += len(res_sp["rows"])
                                pair_kw_rows.extend(res_sp["rows"])

                    pair_dedup_count = 0
                    for r in pair_kw_rows:
                        if not isinstance(r, dict):
                            continue
                        st_s = str(r.get("state") or "enabled").strip().lower()
                        if st_s in ("archived", "deleted", "paused", "removed", "0"):
                            continue
                        kw_txt = v2p.strip_invisible_unicode(str(r.get("keyword_text") or "")).strip()
                        if not kw_txt:
                            continue
                        kid = str(r.get("keyword_id") or "").strip()
                        scope_lvl, raw_lvl_lbl, ag_clean = _normalize_negative_level_and_ag(
                            r.get("negative_level") or "组层级", r.get("ad_group_id") or ag_id
                        )
                        mt_norm = _normalize_st_neg_match_type(str(r.get("match_type") or ""), raw_lvl_lbl, is_asin=False)
                        dedup_k = kid or f"{cid}:{ag_clean}:{mt_norm}:{kw_txt.lower()}"
                        if dedup_k in seen_sb_kw_ids:
                            continue
                        seen_sb_kw_ids.add(dedup_k)
                        pair_dedup_count += 1
                        hsa_neg_kws.append({
                            "keyword_id": kid,
                            "negative_id": kid,
                            "negative_ids": [kid] if kid else [],
                            "keyword_text": kw_txt,
                            "negative_text": kw_txt,
                            "match_type": mt_norm,
                            "negative_match_type": mt_norm,
                            "negative_level": raw_lvl_lbl,
                            "ng_level": scope_lvl,
                            "scope_level": scope_lvl,
                            "state": st_s or "enabled",
                            "campaign_id": int(cid) if cid.isdigit() else cid,
                            "campaign_name": str(r.get("campaign_name") or meta_h["campaign_name"]),
                            "ad_group_id": "0" if scope_lvl == "campaign" else (ag_clean or ag_id),
                            "ad_group_name": str(r.get("ad_group_name") or ag_name),
                            "portfolio_id": str(r.get("portfolio_id") or meta_h["portfolio_id"]),
                            "portfolio_name": str(r.get("portfolio_name") or meta_h["portfolio_name"]),
                            "created_at": str(r.get("created_at") or ""),
                            "creation_date": r.get("creation_date"),
                            "ad_format": meta_h["ad_format"],
                            "ad_product": "SB",
                            "is_shared_multi_asin_campaign": meta_h["is_shared_multi_asin_campaign"],
                            "source": sb_kw_tool,
                            "spends": _safe_num(r.get("spends")),
                            "sales": _safe_num(r.get("sales")),
                            "orders": int(_safe_num(r.get("orders"))),
                            "clicks": int(_safe_num(r.get("clicks"))),
                        })
                    sb_kw_meta["matched_rows"] += pair_dedup_count
                    if rf_sbk is not None and pair_dedup_count < rf_sbk:
                        sb_kw_meta["truncated"] = True
                        sb_kw_meta["truncated_queries"] += 1

                # SB negative targets (strict required: profile_id, campaign_id=[cid], ad_group_id=[ag_id])
                sb_tg_meta["called"] = True
                res_sbt = _call_negative_list_adaptive(
                    sb_tg_tool,
                    {
                        "profile_id": pid_str,
                        "campaign_id": [cid],
                        "ad_group_id": [ag_id],
                        "state": "enabled",
                    },
                    sb_tg_schema,
                )
                sb_tg_meta["calls_made"] += res_sbt["calls_made"]
                if res_sbt["api_error"]:
                    sb_tg_meta["api_errors"].append(f"cid={cid}/ag={ag_id}:{res_sbt['api_error']}")
                else:
                    rf_sbt = res_sbt["records_filtered"]
                    if rf_sbt is not None:
                        sb_tg_meta["recordsFiltered"] += rf_sbt
                        sb_tg_meta["recordsFiltered_max"] = max(sb_tg_meta["recordsFiltered_max"], rf_sbt)
                    sb_tg_meta["fetched_raw_rows"] += len(res_sbt["rows"])
                    if res_sbt["truncated"]:
                        sb_tg_meta["truncated"] = True
                        sb_tg_meta["truncated_queries"] += 1
                    for r in res_sbt["rows"]:
                        if not isinstance(r, dict):
                            continue
                        st_s = str(r.get("state") or "enabled").strip().lower()
                        if st_s in ("archived", "deleted", "paused", "removed", "0"):
                            continue
                        t_txt, t_mt = _extract_target_text_and_type(r)
                        if not t_txt:
                            continue
                        tid = str(r.get("target_id") or r.get("key") or "").strip()
                        scope_lvl, raw_lvl_lbl, ag_clean = _normalize_negative_level_and_ag(
                            r.get("negative_level") or "组层级", r.get("ad_group_id") or ag_id
                        )
                        dedup_k = tid or f"{cid}:{ag_clean}:{t_txt.lower()}"
                        if dedup_k in seen_sb_tg_ids:
                            continue
                        seen_sb_tg_ids.add(dedup_k)
                        sb_tg_meta["matched_rows"] += 1
                        hsa_neg_tgs.append({
                            "target_id": tid,
                            "negative_id": tid,
                            "negative_ids": [tid] if tid else [],
                            "expression": r.get("expression"),
                            "exp_value": str(r.get("exp_value") or t_txt),
                            "target_text": t_txt,
                            "negative_text": t_txt,
                            "match_type": t_mt,
                            "negative_match_type": t_mt,
                            "negative_level": raw_lvl_lbl,
                            "ng_level": scope_lvl,
                            "scope_level": scope_lvl,
                            "state": st_s or "enabled",
                            "campaign_id": int(cid) if cid.isdigit() else cid,
                            "campaign_name": str(r.get("campaign_name") or meta_h["campaign_name"]),
                            "ad_group_id": "0" if scope_lvl == "campaign" else (ag_clean or ag_id),
                            "ad_group_name": str(r.get("ad_group_name") or ag_name),
                            "portfolio_id": str(r.get("portfolio_id") or meta_h["portfolio_id"]),
                            "portfolio_name": str(r.get("portfolio_name") or meta_h["portfolio_name"]),
                            "created_at": str(r.get("created_at") or ""),
                            "creation_date": r.get("creation_date"),
                            "ad_format": meta_h["ad_format"],
                            "ad_product": "SB",
                            "is_shared_multi_asin_campaign": meta_h["is_shared_multi_asin_campaign"],
                            "source": sb_tg_tool,
                            "spends": _safe_num(r.get("spends")),
                            "sales": _safe_num(r.get("sales")),
                            "orders": int(_safe_num(r.get("orders"))),
                            "clicks": int(_safe_num(r.get("clicks"))),
                        })

        sb_kw_meta["returned_rows"] = len(hsa_neg_kws)
        sb_tg_meta["returned_rows"] = len(hsa_neg_tgs)
        tools_store[sb_kw_tool] = sb_kw_meta
        tools_store[sb_tg_tool] = sb_tg_meta
        save(outdir / "hsa_negative_keywords.json", hsa_neg_kws)
        save(outdir / "hsa_negative_targets.json", hsa_neg_tgs)
        extra_counts["hsa_negative_keywords"] = len(hsa_neg_kws)
        extra_counts["hsa_negative_targets"] = len(hsa_neg_tgs)

    # ------------------------------------------------------------------
    # 2b. Official SD Static Negative Targets (`ad_sd_negative_target_profile_list`)
    #     CRITICAL: campaign_id is a SINGLE string (NOT an array!)
    # ------------------------------------------------------------------
    if relevant_sd_by_cid:
        sd_tg_tool = "ad_sd_negative_target_profile_list"
        sd_tg_schema = _probe_tool_schema(sd_tg_tool)
        sd_tg_meta = _init_tool_meta(sd_tg_tool, sd_tg_schema)
        sd_neg_tgs: list[dict] = []
        seen_sd_tg_ids: set[str] = set()

        for sd_cid, meta_sd in relevant_sd_by_cid.items():
            sd_tg_meta["called"] = True
            res_sdt = _call_negative_list_adaptive(
                sd_tg_tool,
                {
                    "profile_id": pid_str,
                    "campaign_id": str(sd_cid),
                    "state": "enabled",
                },
                sd_tg_schema,
            )
            sd_tg_meta["calls_made"] += res_sdt["calls_made"]
            if res_sdt["api_error"]:
                sd_tg_meta["api_errors"].append(f"cid={sd_cid}:{res_sdt['api_error']}")
                continue
            rf_sdt = res_sdt["records_filtered"]
            if rf_sdt is not None:
                sd_tg_meta["recordsFiltered"] += rf_sdt
                sd_tg_meta["recordsFiltered_max"] = max(sd_tg_meta["recordsFiltered_max"], rf_sdt)
            sd_tg_meta["fetched_raw_rows"] += len(res_sdt["rows"])
            if res_sdt["truncated"]:
                sd_tg_meta["truncated"] = True
                sd_tg_meta["truncated_queries"] += 1
            for r in res_sdt["rows"]:
                if not isinstance(r, dict):
                    continue
                st_s = str(r.get("state") or "enabled").strip().lower()
                if st_s in ("archived", "deleted", "paused", "removed", "0"):
                    continue
                t_txt, t_mt = _extract_target_text_and_type(r)
                if not t_txt:
                    continue
                tid = str(r.get("target_id") or r.get("key") or "").strip()
                scope_lvl, raw_lvl_lbl, ag_clean = _normalize_negative_level_and_ag(
                    r.get("negative_level"), r.get("ad_group_id")
                )
                dedup_k = tid or f"{sd_cid}:{scope_lvl}:{ag_clean}:{t_txt.lower()}"
                if dedup_k in seen_sd_tg_ids:
                    continue
                seen_sd_tg_ids.add(dedup_k)
                sd_tg_meta["matched_rows"] += 1
                sd_neg_tgs.append({
                    "target_id": tid,
                    "negative_id": tid,
                    "negative_ids": [tid] if tid else [],
                    "expression": r.get("expression"),
                    "exp_value": str(r.get("exp_value") or t_txt),
                    "target_text": t_txt,
                    "negative_text": t_txt,
                    "match_type": t_mt,
                    "negative_match_type": t_mt,
                    "negative_level": raw_lvl_lbl,
                    "ng_level": scope_lvl,
                    "scope_level": scope_lvl,
                    "state": st_s or "enabled",
                    "campaign_id": int(sd_cid) if sd_cid.isdigit() else sd_cid,
                    "campaign_name": str(r.get("campaign_name") or meta_sd["campaign_name"]),
                    "ad_group_id": "0" if scope_lvl == "campaign" else ag_clean,
                    "ad_group_name": str(r.get("ad_group_name") or ""),
                    "portfolio_id": str(r.get("portfolio_id") or meta_sd["portfolio_id"]),
                    "portfolio_name": str(r.get("portfolio_name") or meta_sd["portfolio_name"]),
                    "created_at": str(r.get("created_at") or ""),
                    "creation_date": r.get("creation_date"),
                    "ad_format": "SD",
                    "ad_product": "SD",
                    "is_shared_multi_asin_campaign": meta_sd["is_shared_multi_asin_campaign"],
                    "source": sd_tg_tool,
                    "spends": _safe_num(r.get("spends")),
                    "sales": _safe_num(r.get("sales")),
                    "orders": int(_safe_num(r.get("orders"))),
                    "clicks": int(_safe_num(r.get("clicks"))),
                })

        sd_tg_meta["returned_rows"] = len(sd_neg_tgs)
        tools_store[sd_tg_tool] = sd_tg_meta
        save(outdir / "sd_negative_targets.json", sd_neg_tgs)
        extra_counts["sd_negative_targets"] = len(sd_neg_tgs)

    # 2c. BUGFIX-21 (N9): Paginated SB/SD negative operation log supplement (`hsa_negative_op_logs.json`)
    hsa_op_log_meta: dict[str, Any] = {}
    try:
        sb_sd_cids = list(relevant_hsa_by_cid.keys()) + list(relevant_sd_by_cid.keys())
        sb_sd_cnames = [m["campaign_name"] for m in relevant_hsa_by_cid.values()] + [m["campaign_name"] for m in relevant_sd_by_cid.values()]
        if pid_str and sb_sd_cids:
            ads_t_brand = (["sb"] if relevant_hsa_by_cid else []) + (["sd"] if relevant_sd_by_cid else [])
            hsa_op_rows, hsa_op_log_meta = _fetch_negative_op_logs_paginated(
                pid_str=pid_str,
                ads_types=ads_t_brand,
                portfolio_id=None,
                campaign_ids=sb_sd_cids,
                allowed_campaign_names=sb_sd_cnames,
                lookback_days=28,
                max_pages=5,
            )
            if hsa_op_rows:
                save(outdir / "hsa_negative_op_logs.json", hsa_op_rows)
            extra_counts["hsa_negative_op_logs"] = len(hsa_op_rows)
    except Exception:
        pass

    if tools_store:
        prev_sp_op_meta = static_neg_meta_out.get("sp_negative_op_logs_meta") if isinstance(static_neg_meta_out, dict) else None
        finalized = _finalize_static_negatives_meta(tools_store)
        if prev_sp_op_meta:
            finalized["sp_negative_op_logs_meta"] = prev_sp_op_meta
        if hsa_op_log_meta:
            finalized["hsa_negative_op_logs_meta"] = hsa_op_log_meta
        if isinstance(static_neg_meta_out, dict):
            static_neg_meta_out.clear()
            static_neg_meta_out.update(finalized)
        save(outdir / "static_negatives_meta.json", finalized)

    if not relevant_hsa_by_cid:
        return extra_counts

    # 3. Official `get_sb_campaign_placement_report` (single YYYY-MM-DD - YYYY-MM-DD range call, replaces
    #    DEPRECATED 7-day `ad_hsa_campaign_placement_reports`) -> hsa_placement_report_7d.json
    #    Live schema (additionalProperties=False): requires profile_id (single str, NO profile_ids),
    #    report_date, page, length, sort_field, sort_type.
    try:
        sb_pl_rows = lx.paginate(
            "get_sb_campaign_placement_report",
            {
                "profile_id": pid_str,
                "report_date": w7,
                "page": 1,
                "length": 100,
                "sort_field": "spends",
                "sort_type": "desc",
            },
            max_pages=10,
        )
        filtered_rows = [
            r for r in sb_pl_rows
            if isinstance(r, dict) and str(r.get("campaign_id") or "").strip() in relevant_hsa_by_cid
        ]
        camp_tot_cost: dict[str, float] = {}
        for r in filtered_rows:
            cid_s = str(r.get("campaign_id") or "").strip()
            cost_v = _safe_num(r.get("spends") if r.get("spends") is not None else r.get("cost"))
            camp_tot_cost[cid_s] = camp_tot_cost.get(cid_s, 0.0) + cost_v

        agg_rows: list[dict] = []
        for r in filtered_rows:
            cid_s = str(r.get("campaign_id") or "").strip()
            meta_h = relevant_hsa_by_cid[cid_s]
            pl_type = str(r.get("placement") or r.get("placement_type") or "Unknown").strip()
            cost_r = round(_safe_num(r.get("spends") if r.get("spends") is not None else r.get("cost")), 2)
            sales_r = round(_safe_num(r.get("sales")), 2)
            orders_r = int(_safe_num(r.get("orders")))
            units_r = int(_safe_num(r.get("units") or r.get("order_units")))
            clicks_r = int(_safe_num(r.get("clicks")))
            imps_r = int(_safe_num(r.get("impressions")))
            c_tot = camp_tot_cost.get(cid_s, 0.0)
            bn_ord_raw = r.get("bn_orders") if r.get("bn_orders") is not None else r.get("new_to_brand_orders")
            bn_ord_pct_raw = r.get("bn_orders_percentage") if r.get("bn_orders_percentage") is not None else r.get("percent_of_orders_new_to_brand")
            bn_sales_raw = r.get("bn_sales") if r.get("bn_sales") is not None else r.get("new_to_brand_sales")
            bn_sales_pct_raw = r.get("bn_sales_percentage")
            bn_cvr_raw = r.get("bn_cvr")
            bs_val = int(_safe_num(r.get("branded_search") if r.get("branded_search") is not None else r.get("branded_searches")))
            dpv_val = int(_safe_num(r.get("dpv") if r.get("dpv") is not None else r.get("detail_page_views")))
            v5_val = int(_safe_num(r.get("video_5second_views") if r.get("video_5second_views") is not None else r.get("video5secondviews")))
            vtr_val = _safe_num(r.get("vtr"))
            vctr_val = _safe_num(r.get("vctr"))

            agg_rows.append({
                "campaign_id": int(cid_s) if cid_s.isdigit() else cid_s,
                "campaign_name": str(r.get("campaign_name") or meta_h["campaign_name"]),
                "portfolio_id": meta_h["portfolio_id"],
                "portfolio_name": meta_h["portfolio_name"],
                "ad_format": meta_h["ad_format"],
                "is_shared_multi_asin_campaign": meta_h["is_shared_multi_asin_campaign"],
                "ad_product": "SB",
                "window": w7,
                "placement_type": pl_type,
                "placement": pl_type,
                "cost": cost_r,
                "spends": cost_r,
                "spend_share_pct": round(cost_r / c_tot * 100.0, 2) if c_tot > 0 else 0.0,
                "sales": sales_r,
                "orders": orders_r,
                "units": units_r,
                "clicks": clicks_r,
                "impressions": imps_r,
                "cpc": round(cost_r / clicks_r, 2) if clicks_r > 0 else round(_safe_num(r.get("cpc")), 2),
                "ctr": round(clicks_r / imps_r * 100.0, 2) if imps_r > 0 else round(_safe_num(r.get("ctr")), 2),
                "cvr": round(orders_r / clicks_r * 100.0, 2) if clicks_r > 0 else round(_safe_num(r.get("cvr")), 2),
                "acos": _clean_acos_val(r.get("acos"), cost_r, sales_r),
                "roas": round(sales_r / cost_r, 2) if cost_r > 0 else round(_safe_num(r.get("roas")), 2),
                "bn_orders": int(_safe_num(bn_ord_raw)) if bn_ord_raw is not None else None,
                "bn_orders_percentage": round(_safe_num(bn_ord_pct_raw), 2) if bn_ord_pct_raw is not None else None,
                "bn_sales": round(_safe_num(bn_sales_raw), 2) if bn_sales_raw is not None else None,
                "bn_sales_percentage": round(_safe_num(bn_sales_pct_raw), 2) if bn_sales_pct_raw is not None else None,
                "bn_cvr": round(_safe_num(bn_cvr_raw), 2) if bn_cvr_raw is not None else None,
                "new_to_brand_orders": int(_safe_num(bn_ord_raw)) if bn_ord_raw is not None else 0,
                "new_to_brand_sales": round(_safe_num(bn_sales_raw), 2) if bn_sales_raw is not None else 0.0,
                "branded_search": bs_val,
                "branded_searches": bs_val,
                "dpv": dpv_val,
                "video_5second_views": v5_val,
                "video5secondviews": v5_val,
                "vtr": round(vtr_val, 2),
                "vctr": round(vctr_val, 2),
            })
        agg_rows.sort(key=lambda x: (str(x["campaign_name"]), -x["spends"]))
        save(outdir / "hsa_placement_report_7d.json", agg_rows)
        extra_counts["hsa_placement_report_7d"] = len(agg_rows)
    except Exception as exc:
        print(f"Warning: get_sb_campaign_placement_report degraded gracefully: {exc}", file=sys.stderr)

    return extra_counts


def _resolve_db_root_dir(db_dir: str | None, outdir: Path) -> Path | None:
    """Locate portfolio workspace db/ directory (matching log_fetch_history convention)."""
    if db_dir:
        p = Path(db_dir)
        return p if p.exists() else None
    for candidate in (Path("db"), outdir.parent / "db", outdir.parent.parent / "db"):
        if candidate.exists():
            return candidate
    return None


def _collect_candidate_market_keywords(
    xydc_ranks: dict[str, dict] | None,
    outdir: Path,
    asin_keys: set[str],
    max_keywords: int = 12,
) -> list[str]:
    """Select up to `max_keywords` representative candidate keywords combining top-spend/converting
    SP/SBV search terms and top-traffic xydc_ranks terms for credit-capped `get_keyword_info` lookup.
    """
    cap = max(1, min(int(max_keywords or 12), 20))
    selected: list[str] = []
    seen: set[str] = set()

    def _clean_kw(raw: Any) -> str:
        s = (
            str(raw or "")
            .replace("\ufffc", "")
            .replace("\u200b", "")
            .replace("\u200c", "")
            .replace("\u200d", "")
            .replace("\ufeff", "")
        )
        s = re.sub(r"\s+", " ", s).strip().lower()
        if not s or len(s) < 3 or s.isdigit() or re.fullmatch(r"b0[0-9a-z]{8}", s):
            return ""
        return s

    def _add(kw: str) -> bool:
        if not kw or kw in seen or len(selected) >= cap:
            return False
        seen.add(kw)
        selected.append(kw)
        return True

    # 1. Aggregate search terms (SP + SBV/SB) by query to prioritize converting & high-spend harvest candidates
    st_agg: dict[str, dict[str, float]] = {}
    st_path = outdir / "search_terms.json"
    if st_path.exists():
        try:
            st_rows = json.loads(st_path.read_text(encoding="utf-8"))
            for sr in (st_rows if isinstance(st_rows, list) else []):
                if not isinstance(sr, dict):
                    continue
                if asin_keys and sr.get("campaign_name") not in asin_keys and str(sr.get("campaign_id") or "") not in asin_keys:
                    continue
                q_low = _clean_kw(sr.get("query"))
                if not q_low:
                    continue
                slot = st_agg.setdefault(q_low, {"spend": 0.0, "orders": 0.0})
                slot["spend"] += _safe_num(sr.get("spends") or sr.get("spend") or sr.get("cost"))
                slot["orders"] += _safe_num(sr.get("orders"))
        except Exception:
            pass

    st_ranked = sorted(
        st_agg.items(),
        key=lambda kv: (1 if kv[1]["orders"] >= 1 else 0, kv[1]["orders"], kv[1]["spend"]),
        reverse=True,
    )
    st_quota = min(cap // 2 + 2, cap) if xydc_ranks else cap
    for q_low, _ in st_ranked:
        if len(selected) >= st_quota:
            break
        _add(q_low)

    # 2. Fill remaining slots with highest-traffic xydc_ranks terms
    if isinstance(xydc_ranks, dict) and len(selected) < cap:
        rk_ranked = sorted(
            xydc_ranks.items(),
            key=lambda kv: _safe_num((kv[1] or {}).get("total_traffic")) if isinstance(kv[1], dict) else 0.0,
            reverse=True,
        )
        for raw_k, _ in rk_ranked:
            if len(selected) >= cap:
                break
            _add(_clean_kw(raw_k))

    # 3. Backfill from remaining top search terms if still under cap
    if len(selected) < cap:
        for q_low, _ in st_ranked:
            if len(selected) >= cap:
                break
            _add(q_low)

    return selected


def _load_fresh_xydc_keyword_cache(
    outdir: Path,
    db_root: Path | None,
    country: str,
    today_ymd: str,
    max_age_days: int = 7,
) -> dict[str, dict[str, Any]]:
    """Read weekly-fresh (<= max_age_days old) keyword market info from existing bundle or portfolio db cache."""
    ctry = country.strip().upper()
    try:
        today_dt = datetime.strptime(today_ymd[:10], "%Y-%m-%d").date()
    except Exception:
        today_dt = date.today()

    candidates: list[Path] = [outdir / "xydc_keyword_info.json"]
    if db_root is not None:
        candidates.append(db_root / "xydc_keyword_info_cache.json")

    fresh: dict[str, dict[str, Any]] = {}
    for p in candidates:
        if not p.exists():
            continue
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(payload, dict):
            continue
        p_ctry = str(payload.get("country") or "").strip().upper()
        if p_ctry and p_ctry != ctry:
            continue
        file_dt_str = str(payload.get("fetched_at") or "")[:10]
        kw_dict = payload.get("keywords") if isinstance(payload.get("keywords"), dict) else {}
        for kw_k, rec in kw_dict.items():
            if not isinstance(rec, dict):
                continue
            kw_low = str(rec.get("keyword") or kw_k or "").strip().lower()
            if not kw_low or kw_low in fresh:
                continue
            rec_dt_str = str(rec.get("fetched_at") or file_dt_str)[:10]
            if not rec_dt_str:
                continue
            try:
                rec_dt = datetime.strptime(rec_dt_str, "%Y-%m-%d").date()
                age = (today_dt - rec_dt).days
            except Exception:
                continue
            if 0 <= age <= max_age_days:
                fresh[kw_low] = dict(rec)
    return fresh


def _fetch_and_cache_xydc_keyword_info(
    xydc_mod: Any,
    xydc_ranks: dict[str, dict] | None,
    outdir: Path,
    db_dir: str | None,
    asin_keys: set[str],
    country: str,
    today_ymd: str,
    max_keywords: int = 12,
    cache_ttl_days: int = 7,
) -> dict[str, Any]:
    """Optionally fetch and weekly-cache keyword market CVR info into `xydc_keyword_info.json` (never raises)."""
    ctry = country.strip().upper()
    db_root = _resolve_db_root_dir(db_dir, outdir)
    cand_kws = _collect_candidate_market_keywords(xydc_ranks, outdir, asin_keys, max_keywords=max_keywords)
    if not cand_kws:
        return {}

    fresh_cache = _load_fresh_xydc_keyword_cache(
        outdir=outdir,
        db_root=db_root,
        country=ctry,
        today_ymd=today_ymd,
        max_age_days=cache_ttl_days,
    )
    missing_kws = [k for k in cand_kws if k not in fresh_cache]
    merged: dict[str, dict[str, Any]] = dict(fresh_cache)
    newly_fetched_cnt = 0

    if missing_kws:
        print(
            f"[xydc-mcp] Probing market CVR for {len(missing_kws)} candidate keyword(s) "
            f"({len(cand_kws) - len(missing_kws)} cached <= {cache_ttl_days}d)..."
        )
        fetched = xydc_mod.fetch_keyword_market_info(
            missing_kws,
            country=ctry,
            max_keywords=len(missing_kws),
            anchor_date=today_ymd,
        )
        new_kws = fetched.get("keywords") if isinstance(fetched, dict) and isinstance(fetched.get("keywords"), dict) else {}
        for kw_k, rec in new_kws.items():
            if isinstance(rec, dict):
                entry = dict(rec)
                entry["fetched_at"] = str(fetched.get("fetched_at") or today_ymd)[:10]
                merged[kw_k] = entry
                newly_fetched_cnt += 1
    else:
        print(f"[xydc-mcp] Reusing weekly cache for all {len(cand_kws)} candidate keywords (0 credits spent).")

    bundle_kws = {k: merged[k] for k in cand_kws if k in merged}
    if not bundle_kws:
        print("[xydc-mcp] Optional xydc_keyword_info.json skipped (no keyword market info available).")
        return {}

    payload = {
        "fetched_at": today_ymd,
        "country": ctry,
        "keywords": bundle_kws,
    }
    save(outdir / "xydc_keyword_info.json", payload)
    print(
        f"[xydc-mcp] Saved xydc_keyword_info.json ({len(bundle_kws)} keywords; "
        f"new={newly_fetched_cnt}, cached={len(bundle_kws) - newly_fetched_cnt})."
    )

    if db_root is not None and merged:
        try:
            cache_path = db_root / "xydc_keyword_info_cache.json"
            # Preserve existing fresh entries from other keywords in the same portfolio/country
            existing_all = _load_fresh_xydc_keyword_cache(
                outdir=outdir,
                db_root=db_root,
                country=ctry,
                today_ymd=today_ymd,
                max_age_days=cache_ttl_days,
            )
            existing_all.update(merged)
            save(
                cache_path,
                {
                    "fetched_at": today_ymd,
                    "country": ctry,
                    "keywords": existing_all,
                },
            )
        except Exception:
            pass

    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--asin", required=True)
    parser.add_argument("--country", required=True)
    parser.add_argument("--shop", default=None)
    parser.add_argument("--portfolio", default=None, help="Optional portfolio name or portfolio_id filter")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--db-dir", default=None, help="Optional path to database directory (default: workspace db/)")
    parser.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY,
                        help=f"Parallel report fetches (default: {DEFAULT_CONCURRENCY}; use 1 to serialize)")
    parser.add_argument("--outdir", required=True)
    args = parser.parse_args()

    asin = args.asin.strip().upper()
    country = normalize_country(args.country)
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    multi_win = get_multi_windows(args.days, country=country)
    window = multi_win["macro_30d"]
    mkt_today = v2p.marketplace_today_date(country=country).isoformat()
    mkt_tz = v2p.MARKETPLACE_IANA_TZ.get(country, "America/Los_Angeles")

    resolved = resolve_shop(asin, country, args.shop, portfolio=args.portfolio, window=window)
    shop = resolved["shop"]
    listing = resolved.get("listing")
    save(outdir / "shop.json", shop)
    if listing:
        save(outdir / "listing.json", listing)

    profile_id = str(shop.get("profile_id"))
    sid = str(shop.get("sid"))

    stock = lx.action("get_fba_stock_list", {
        "sid": sid,
        "search_field": "asin",
        "search_value": asin,
        "offset": 0,
        "length": 20,
        "is_hide_zero_stock": "0",
    })
    save(outdir / "fba_stock.json", stock)

    msku = (listing.get("msku") or listing.get("seller_sku")) if listing else None

    portfolio_id = resolved.get("resolved_portfolio_id") or (
        resolve_portfolio_id(args.portfolio, profile_id, window) if args.portfolio else None
    )

    # Decide the SKU filter with one cheap probe instead of fetching everything twice.
    sku = msku
    if msku:
        probe_extra: dict[str, Any] = {"sku": [msku]}
        if portfolio_id:
            probe_extra["portfolio_id"] = str(portfolio_id)
        try:
            if probe_campaign_count(profile_id, window, probe_extra) <= 1:
                sku = None
        except Exception as exc:
            print(f"Warning: campaign probe failed, fetching without SKU filter: {exc}", file=sys.stderr)
            sku = None

    specs = build_report_specs(profile_id, multi_win, sku=sku, asin=asin, portfolio_id=portfolio_id)
    try:
        counts = run_specs(specs, outdir, max_workers=args.concurrency)
    except Exception as exc:
        print(f"Warning: report fetch failed ({exc}); retrying unfiltered", file=sys.stderr)
        specs = build_report_specs(profile_id, multi_win, sku=None, asin=asin, portfolio_id=portfolio_id)
        counts = run_specs(specs, outdir, max_workers=args.concurrency)

    # Advanced Intelligence: Dayparting, USD Traffic performance (30d + daily), Operation Logs, Real profit
    counts.update(run_specs(
        build_advanced_specs(sid, msku, asin, window), outdir, max_workers=args.concurrency
    ))

    product_ads_path = outdir / "product_ads.json"
    product_ads = json.loads(product_ads_path.read_text(encoding="utf-8")) if product_ads_path.exists() else []
    asin_keys = filter_asin_campaigns(product_ads, asin)
    own_store_asins = {
        str(r.get("asin") or r.get("advertised_asin") or "").strip().upper()
        for r in (product_ads if isinstance(product_ads, list) else [])
        if isinstance(r, dict)
    } | {asin}

    camp_report_path = outdir / "campaign_report.json"
    local_campaigns = json.loads(camp_report_path.read_text(encoding="utf-8")) if camp_report_path.exists() else []
    ad_groups_path = outdir / "ad_groups.json"
    local_ad_groups = json.loads(ad_groups_path.read_text(encoding="utf-8")) if ad_groups_path.exists() else []

    static_negatives_meta: dict[str, Any] = {}

    # Static SP Negatives (v2.2.1: adaptive live schema for ad_sp_negative_keyword_profile_list & ad_sp_negative_target_profile_list)
    try:
        print(f"[LingXing-MCP] Fetching SP static negative keywords & targets for ASIN {asin}...")
        sp_neg_counts = fetch_sp_static_negatives(
            sid=sid,
            profile_id=profile_id,
            local_campaigns=local_campaigns,
            local_ad_groups=local_ad_groups,
            asin_keys=asin_keys,
            portfolio_id=portfolio_id,
            outdir=outdir,
            max_workers=args.concurrency,
            static_neg_meta_out=static_negatives_meta,
        )
        counts.update(sp_neg_counts)
    except Exception as exc:
        print(f"Warning: SP static negative fetch degraded gracefully: {exc}", file=sys.stderr)

    # SP Manual / Seller Central & LingXing Change Operation Logs (v2.2.8 Item #10 — non-fatal)
    sp_change_op_logs_meta: dict[str, Any] = {}
    try:
        print(f"[LingXing-MCP] Fetching SP change operation logs (14d) for ASIN {asin}...")
        change_op_counts, sp_change_op_logs_meta = fetch_sp_change_op_logs(
            profile_id=profile_id,
            local_campaigns=local_campaigns,
            asin_keys=asin_keys,
            portfolio_id=portfolio_id,
            outdir=outdir,
            lookback_days=14,
            max_pages=10,
        )
        counts.update(change_op_counts)
    except Exception as exc:
        sp_change_op_logs_meta = {
            "date_range": "",
            "pages_fetched": 0,
            "raw_rows": 0,
            "kept_rows": 0,
            "noise_dropped_rows": 0,
            "cross_scope_dropped_rows": 0,
            "truncated": False,
            "scoped_by": "error",
            "errors": [str(exc)],
        }
        print(f"Warning: SP change operation logs fetch degraded gracefully: {exc}", file=sys.stderr)

    # Cross-Portfolio Shared SB/SBV/SD Brand Campaigns + Official SB/SD Static Negatives & 7d Placements
    try:
        print(f"[LingXing-MCP] Probing cross-portfolio shared SB/SBV/SD campaigns, static negatives & 7d placements...")
        brand_hsa_counts = probe_shared_brand_and_hsa_intelligence(
            sid=sid,
            profile_id=profile_id,
            asin=asin,
            portfolio_id=portfolio_id,
            local_campaigns=local_campaigns,
            asin_keys=asin_keys,
            multi_win=multi_win,
            outdir=outdir,
            max_workers=args.concurrency,
            local_ad_groups=local_ad_groups,
            static_neg_meta_out=static_negatives_meta,
        )
        counts.update(brand_hsa_counts)
    except Exception as exc:
        print(f"Warning: shared brand / HSA probe degraded gracefully: {exc}", file=sys.stderr)

    # Xiyou Dongcha (西柚洞察) Rank, Traffic, Parent Channel Split, Keyword Count & BSR Intelligence
    try:
        import xydc_client as xydc
        print(f"[xydc-mcp] Probing keyword rank distribution for ASIN {asin} ({country})...")
        xydc_ranks = xydc.fetch_asin_keyword_ranks(asin, country=country, max_keywords=1000)
        if xydc_ranks:
            save(outdir / "xydc_ranks.json", xydc_ranks)
            counts["xydc_ranks"] = len(xydc_ranks)
            print(f"[xydc-mcp] Successfully mapped {len(xydc_ranks)} keywords with organic & ad ranks.")
        else:
            print("[xydc-mcp] No rank records returned or xydc-mcp not responding.")

        # Extract top targeted / clicked competitor ASINs from targets.json & search_terms.json for batched get_asin_traffic benchmarking
        comp_spend: dict[str, float] = {}
        tg_path = outdir / "targets.json"
        if tg_path.exists():
            try:
                tg_rows = json.loads(tg_path.read_text(encoding="utf-8"))
                for tr in (tg_rows if isinstance(tg_rows, list) else []):
                    if not isinstance(tr, dict):
                        continue
                    if asin_keys and tr.get("campaign_name") not in asin_keys and str(tr.get("campaign_id") or "") not in asin_keys:
                        continue
                    blob = json.dumps(tr.get("expression") or tr.get("targeting_text") or tr.get("key") or "")
                    for m_asin in re.findall(r"B0[0-9A-Z]{8}", blob.upper()):
                        if m_asin not in own_store_asins:
                            comp_spend[m_asin] = comp_spend.get(m_asin, 0.0) + float(tr.get("spends") or 0.0)
            except Exception:
                pass
        if len(comp_spend) < 8:
            st_path = outdir / "search_terms.json"
            if st_path.exists():
                try:
                    st_rows = json.loads(st_path.read_text(encoding="utf-8"))
                    for sr in (st_rows if isinstance(st_rows, list) else []):
                        if not isinstance(sr, dict):
                            continue
                        if asin_keys and sr.get("campaign_name") not in asin_keys and str(sr.get("campaign_id") or "") not in asin_keys:
                            continue
                        q_up = str(sr.get("query") or "").strip().upper()
                        if re.fullmatch(r"B0[0-9A-Z]{8}", q_up) and q_up not in own_store_asins:
                            comp_spend[q_up] = comp_spend.get(q_up, 0.0) + float(sr.get("spends") or 0.0)
                except Exception:
                    pass
        top_comp_asins = [a for a, _ in sorted(comp_spend.items(), key=lambda kv: -kv[1])[:8]]
        bounds_30 = split_window(window)
        anchor_end = bounds_30[1] if bounds_30 else None
        print(f"[xydc-mcp] Probing ASIN + competitor traffic, parent channel split, keyword count & BSR trends...")
        xydc_traffic = xydc.fetch_asin_traffic_intelligence(
            asin,
            country=country,
            competitor_asins=top_comp_asins,
            anchor_date=anchor_end,
            days=14,
        )
        if xydc_traffic and (
            xydc_traffic.get("self_traffic_7d")
            or xydc_traffic.get("parent_ad_overview_7d")
            or xydc_traffic.get("keyword_count_trend")
            or xydc_traffic.get("bsr_trend")
        ):
            save(outdir / "xydc_traffic.json", xydc_traffic)
            counts["xydc_traffic"] = 1
            st7 = xydc_traffic.get("self_traffic_7d") or {}
            print(
                f"[xydc-mcp] Saved xydc_traffic.json (org_share={st7.get('organic_share_pct', 0):.1f}%, "
                f"ad_share={st7.get('ad_share_pct', 0):.1f}%, competitors_benchmarked={len(xydc_traffic.get('competitor_traffic_7d') or {})})."
            )

        # Optional weekly-cached keyword market CVR lookup (capped <= 12 keywords, non-fatal)
        try:
            kw_info_payload = _fetch_and_cache_xydc_keyword_info(
                xydc_mod=xydc,
                xydc_ranks=xydc_ranks,
                outdir=outdir,
                db_dir=args.db_dir,
                asin_keys=asin_keys,
                country=country,
                today_ymd=anchor_end or mkt_today,
                max_keywords=12,
                cache_ttl_days=7,
            )
            if kw_info_payload and isinstance(kw_info_payload.get("keywords"), dict):
                counts["xydc_keyword_info"] = len(kw_info_payload["keywords"])
        except Exception as kw_exc:
            print(f"[xydc-mcp] Optional keyword market info skipped: {kw_exc}", file=sys.stderr)
    except Exception as exc:
        print(f"[xydc-mcp] Optional rank/traffic intelligence skipped: {exc}", file=sys.stderr)

    # Deal, Price & Promotion Markers across xydc-mcp & LingXing-MCP
    print(f"[Deal & Promotion] Probing deals, coupons & promotions for ASIN {asin}...")
    deal_info = probe_deal_and_promotions(asin, country, sid, msku, window, outdir, days=args.days)
    counts["deal_info"] = 1
    if deal_info.get("is_active_deal") or deal_info.get("is_deal_transition"):
        print(f"[Deal & Promotion] {deal_info.get('summary_badge')}: {deal_info.get('summary_desc')}")
    elif deal_info.get("has_deal_history"):
        print(f"[Deal & Promotion] Deal/promotion history: {deal_info.get('summary_desc')}")
    meta = {
        "asin": asin,
        "country": country,
        "shop_alias": shop.get("alias"),
        "sid": shop.get("sid"),
        "profile_id": shop.get("profile_id"),
        "shared_shops": resolved.get("shared_shops") or [],
        "portfolio_id": portfolio_id,
        "portfolio_name": args.portfolio,
        "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "marketplace_timezone": mkt_tz,
        "marketplace_today": mkt_today,
        "window": window,
        "days": args.days,
        "windows": multi_win,
        "listing_found": bool(listing),
        "msku": msku,
        "sku_filter": sku,
        "asin_campaign_keys": sorted(asin_keys),
        "counts": counts,
        "static_negatives_meta": static_negatives_meta,
        "sp_change_op_logs_meta": sp_change_op_logs_meta,
        "note": resolved.get("note"),
    }
    save(outdir / "meta.json", meta)
    log_fetch_history(args.db_dir, outdir, meta)

    print(json.dumps({k: v for k, v in meta.items() if k != "asin_campaign_keys"}, ensure_ascii=False, indent=2))
    print("campaign keys", len(asin_keys))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except lx.LingxingError as exc:
        print("ERROR:", exc, file=sys.stderr)
        raise SystemExit(2)
