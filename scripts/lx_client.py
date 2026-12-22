# -*- coding: utf-8 -*-
"""Lingxing OpenMCP client. Never print the API key."""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_URL = "https://openmcp.lingxing.com/mcp-servers/lingxing-mcp"


class LingxingError(RuntimeError):
    pass


def _codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))


def _gemini_home() -> Path:
    return Path(os.environ.get("GEMINI_HOME") or (Path.home() / ".gemini"))


def _resolve_mcp_config() -> dict[str, str]:
    # 1. Check environment variables
    url = os.environ.get("LINGXING_MCP_URL") or DEFAULT_URL
    key = os.environ.get("LINGXING_MCP_KEY") or ""
    if key:
        return {"url": url, "key": key}

    # 2. Check Antigravity / Gemini global and local mcp_config.json
    gemini_mcp_paths = [
        _gemini_home() / "config" / "mcp_config.json",
        Path.cwd() / ".gemini" / "mcp_config.json",
        Path.cwd() / ".agents" / "mcp_config.json",
    ]
    for p in gemini_mcp_paths:
        if p.exists():
            try:
                content = p.read_text(encoding="utf-8").strip()
                if content:
                    data = json.loads(content)
                    servers = data.get("mcpServers") or data.get("mcp_servers") or {}
                    # Try matching variations of lingxing
                    srv = None
                    for name in ("lingxing-mcp", "LingXing-MCP", "lingxing", "lingxing_mcp"):
                        if name in servers:
                            srv = servers[name]
                            break
                    if srv and isinstance(srv, dict):
                        url = srv.get("url") or srv.get("serverUrl") or url
                        headers = srv.get("headers") or srv.get("http_headers") or {}
                        key = (
                            headers.get("X-Mcp-Key")
                            or headers.get("x-mcp-key")
                            or (srv.get("env") or {}).get("LINGXING_MCP_KEY")
                            or key
                        )
                        if key:
                            return {"url": url, "key": key}
            except Exception:
                pass

    # 3. Check Codex config.toml. tomllib is stdlib only on Python 3.11+, so this
    #    source is optional -- never let it break the env-var or Gemini paths above.
    cfg_path = _codex_home() / "config.toml"
    if cfg_path.exists():
        try:
            import tomllib
        except ModuleNotFoundError:
            tomllib = None
        if tomllib is not None:
            try:
                with cfg_path.open("rb") as f:
                    cfg = tomllib.load(f)
                server = (cfg.get("mcp_servers") or {}).get("lingxing-mcp") or {}
                url = server.get("url") or url
                headers = server.get("http_headers") or {}
                key = headers.get("X-Mcp-Key") or headers.get("x-mcp-key") or key
                if key:
                    return {"url": url, "key": key}
            except Exception:
                pass

    raise LingxingError(
        "Missing Lingxing MCP key. Please configure it via one of:\n"
        "1. Environment variable: set LINGXING_MCP_KEY=<your_key>\n"
        "2. Antigravity: add to ~/.gemini/config/mcp_config.json under mcpServers.lingxing-mcp.headers.X-Mcp-Key\n"
        "3. Codex: add to ~/.codex/config.toml under [mcp_servers.lingxing-mcp.http_headers] X-Mcp-Key\n"
        "   (requires Python 3.11+ for TOML support)"
    )


_config_cache: dict[str, str] | None = None
_config_lock = threading.Lock()
_call_lock = threading.Lock()
_last_call_time = 0.0
_MIN_CALL_INTERVAL = 0.8


def load_mcp_config() -> dict[str, str]:
    """Resolve the MCP endpoint once and reuse it for every subsequent RPC."""
    global _config_cache
    if _config_cache is None:
        with _config_lock:
            if _config_cache is None:
                _config_cache = _resolve_mcp_config()
    return _config_cache


def rpc(method: str, params: dict | None = None, timeout: int = 120, max_retries: int = 3) -> dict[str, Any]:
    global _last_call_time
    cfg = load_mcp_config()
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    req_data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "X-Mcp-Key": cfg["key"],
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json; charset=utf-8",
    }
    
    last_err = None
    for attempt in range(max_retries):
        with _call_lock:
            now = time.time()
            wait = _MIN_CALL_INTERVAL - (now - _last_call_time)
            if wait > 0:
                time.sleep(wait)
            _last_call_time = time.time()

        req = urllib.request.Request(
            cfg["url"],
            data=req_data,
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8")
            break
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as exc:
            last_err = exc
            if attempt < max_retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            if isinstance(exc, urllib.error.HTTPError):
                raise LingxingError(f"HTTP {exc.code} calling {method}") from exc
            raise LingxingError(f"Network error calling {method}: {exc}") from exc
    else:
        raise LingxingError(f"Failed calling {method} after {max_retries} attempts: {last_err}")

    try:
        obj = json.loads(body)
    except json.JSONDecodeError as exc:
        trimmed = body.strip()
        if trimmed.startswith("data:"):
            lines = [l[5:].strip() for l in trimmed.splitlines() if l.strip().startswith("data:")]
            try:
                obj = json.loads("".join(lines))
            except Exception:
                raise LingxingError("Lingxing MCP returned non-JSON") from exc
        else:
            raise LingxingError("Lingxing MCP returned non-JSON") from exc
    if obj.get("error"):
        raise LingxingError(json.dumps(obj["error"], ensure_ascii=False))
    return obj.get("result") or {}


def call_tool(name: str, arguments: dict | None = None) -> Any:
    result = rpc("tools/call", {"name": name, "arguments": arguments or {}})
    texts: list[str] = []
    for item in result.get("content") or []:
        if isinstance(item, dict) and item.get("type") == "text":
            texts.append(item.get("text") or "")
        elif isinstance(item, dict):
            texts.append(json.dumps(item, ensure_ascii=False))
    raw = "\n".join(texts).strip()
    if not raw:
        return result
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"raw": raw}


def help(query: str | None = None, offset: int | None = None, limit: int | None = None) -> Any:
    args: dict[str, Any] = {}
    if query:
        args["query"] = query
    if offset is not None:
        args["offset"] = int(offset)
    if limit is not None:
        args["limit"] = int(limit)
    return call_tool("help", args)


def search(tool_id: str) -> Any:
    return call_tool("search", {"toolId": tool_id})


def approval_status(approval_ref: str) -> Any:
    """Query status of an asynchronous LingXing write-operation approval reference (4th MCP entrypoint)."""
    return call_tool("approval_status", {"approvalRef": approval_ref})


_searched_tools: set[str] = set()
_searched_lock = threading.Lock()


def _is_rate_limited(res: Any) -> bool:
    """BUGFIX-29 (N14): Detect LingXing rate-limit payloads including `code=99104` / `"请求太频繁"` / `"频繁请求"` / HTTP 429."""
    raw_str = str(res)
    if "工具参数" in raw_str or "刷新工具列表" in raw_str:
        return False
    if isinstance(res, dict):
        top_code = str(res.get("code") or "").strip()
        if top_code in ("429", "99104"):
            return True
        data_obj = res.get("data")
        if isinstance(data_obj, dict) and str(data_obj.get("code") or "").strip() in ("429", "99104"):
            return True
    if any(tok in raw_str for tok in ("请求太频繁", "频繁请求", "请一分钟", '"code":429', '"code": 429', "'code': 429", '"code":99104', '"code": 99104', "'code': 99104", "code=99104")):
        return True
    if "rate limit" in raw_str.lower():
        return True
    return bool(re.search(r"""['"]?code['"]?\s*[:=]\s*['"]?(?:429|99104)\b""", raw_str))


def _rate_limit_backoff_seconds(res: Any, attempt: int) -> float:
    """Adaptive cooldown backoff: minute-bucket `99104`/`请求太频繁` uses longer progressive waits than generic throttles."""
    raw_str = str(res)
    is_minute_bucket = (
        "99104" in raw_str
        or "请求太频繁" in raw_str
        or "请一分钟" in raw_str
        or (isinstance(res, dict) and (str(res.get("code") or "") == "99104" or (isinstance(res.get("data"), dict) and str(res["data"].get("code") or "") == "99104")))
    )
    if is_minute_bucket:
        return min(20.0, 4.0 * (attempt + 1))
    return 2.0 * (attempt + 1)


def _needs_schema_refresh(res: Any) -> bool:
    """A 422 or code 102 with parameter update means the server rejected our params or requires schema search."""
    msg = res.get("msg", "") if isinstance(res, dict) else ""
    raw_str = str(res)
    return "status: 422" in raw_str or "422" in str(msg) or "工具参数" in raw_str or "刷新工具列表" in raw_str


def action(tool_id: str, params: dict | None = None) -> Any:
    with _searched_lock:
        if tool_id not in _searched_tools:
            try:
                search(tool_id)
                _searched_tools.add(tool_id)
                time.sleep(0.3)
            except Exception:
                pass

    res = {}
    for attempt in range(6):
        res = call_tool("action", {"toolId": tool_id, "params": params or {}})
        if _needs_schema_refresh(res) and attempt == 0:
            with _searched_lock:
                search(tool_id)
                _searched_tools.add(tool_id)
                time.sleep(0.5)
            continue
        if _is_rate_limited(res):
            time.sleep(_rate_limit_backoff_seconds(res, attempt))
            continue
        return res
    if _is_rate_limited(res):
        raise LingxingError(f"Lingxing API rate limited for {tool_id}: {res}")
    return res


_OK_API_CODES = {"", "0", "1", "200", "000000", "200000", "success", "ok"}


def extract_api_error(obj: Any) -> str | None:
    """BUGFIX-9 (D3) + MCP-3 (A-03): Detect non-success API error payloads that would otherwise be silently unwrapped as [].

    Whitelists code="1" (e.g. sales_detail_sec_kill / sales_detail_prime_discount returning code=1, msg="操作成功", success=true)
    while still rejecting explicit success=false or non-success error codes (e.g. code=102).
    Never returns raw auth headers or secrets; truncates diagnostic message cleanly.
    """
    if obj is None:
        return "empty_none_payload"
    if isinstance(obj, str):
        s = obj.strip()
        if any(tok in s.lower() for tok in ("error", "exception", "invalid", "failed", "status: 4", "status: 5", "unauthorized", "forbidden")):
            return s[:240]
        return None
    if not isinstance(obj, dict):
        return None
    if obj.get("isError") is True:
        return str(obj.get("msg") or obj.get("message") or obj.get("error") or "mcp_isError=true")[:240]
    if obj.get("success") is False:
        msg = obj.get("msg") or obj.get("message") or obj.get("error") or "success=false"
        return f"code={obj.get('code')} msg={str(msg)[:200]}".strip()
    for key in ("error", "err_msg", "error_message"):
        val = obj.get(key)
        if val not in (None, "", False, 0):
            return f"{key}={str(val)[:200]}"
    code = obj.get("code")
    if code is not None and str(code).strip().lower() not in _OK_API_CODES:
        msg = obj.get("msg") or obj.get("message") or obj.get("detail") or ""
        return f"code={code} msg={str(msg)[:200]}".strip()
    data = obj.get("data")
    if isinstance(data, dict):
        if data.get("success") is False:
            d_msg = data.get("msg") or data.get("message") or data.get("error") or "data.success=false"
            return f"data.code={data.get('code')} msg={str(d_msg)[:200]}".strip()
        d_code = data.get("code")
        if d_code is not None and str(d_code).strip().lower() not in _OK_API_CODES:
            d_msg = data.get("msg") or data.get("message") or data.get("detail") or ""
            return f"data.code={d_code} msg={str(d_msg)[:200]}".strip()
        if data.get("error") not in (None, "", False, 0):
            return f"data.error={str(data.get('error'))[:200]}"
    return None


def unwrap(obj: Any) -> Any:
    cur = obj
    for _ in range(6):
        if not isinstance(cur, dict):
            return cur
        if isinstance(cur.get("list"), list):
            return cur["list"]
        data = cur.get("data")
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            cur = data
            continue
        for key in ("records", "rows", "items"):
            if isinstance(cur.get(key), list):
                return cur[key]
        return cur
    return cur


def rows(obj: Any) -> list[dict]:
    data = unwrap(obj)
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for key in ("list", "records", "rows", "items", "data"):
            if isinstance(data.get(key), list):
                return [x for x in data[key] if isinstance(x, dict)]
    return []


def _declared_total(payload: Any) -> int | None:
    """Pull the server's row count out of a response so pagination can stop early."""
    cur = payload
    for _ in range(4):
        if not isinstance(cur, dict):
            return None
        for key in ("total", "total_count", "totalCount", "total_size", "count", "recordsFiltered", "recordsTotal"):
            val = cur.get(key)
            if isinstance(val, bool):
                continue
            if isinstance(val, int) and val >= 0:
                return val
            if isinstance(val, str) and val.isdigit():
                return int(val)
        cur = cur.get("data")
    return None


def paginate(tool_id: str, base_params: dict, page_key: str = "page", start: int = 1, max_pages: int = 20) -> list[dict]:
    all_rows: list[dict] = []
    try:
        length = int(base_params.get("length") or base_params.get("page_size") or base_params.get("limit") or 100)
    except (TypeError, ValueError):
        length = 100
    if length <= 0:
        length = 100

    page = start
    while page < start + max_pages:
        params = dict(base_params)
        params[page_key] = page
        payload = action(tool_id, params)
        chunk = rows(payload)
        if not chunk:
            if _is_rate_limited(payload):
                time.sleep(2.0)
                payload = action(tool_id, params)
                chunk = rows(payload)
            if not chunk:
                break
        all_rows.extend(chunk)
        if len(chunk) < length:
            break
        # Stop without burning a round trip on an empty final page when the
        # server told us how many rows exist in total.
        total = _declared_total(payload)
        if total is not None and len(all_rows) >= total:
            break
        page += 1
    return all_rows
