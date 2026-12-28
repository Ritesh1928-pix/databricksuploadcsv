from __future__ import annotations

import csv
import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass
class DeepTarget:
    name: str
    bucket: str  # "reachable_ok_deep" or "fix_attempt"
    url: str
    method: str = "GET"
    headers: dict[str, str] | None = None
    body: str | None = None
    retries: int = 1
    auth_env_var: str | None = None


@dataclass
class DeepResult:
    name: str
    bucket: str
    url: str
    method: str
    status_code: int | None
    latency_ms: int
    content_type: str
    top_keys_or_type: str
    payload_bytes_sampled: int
    outcome: str
    error: str | None
    snippet: str


BASE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-IN,en;q=0.9",
}

TARGETS: list[DeepTarget] = [
    # 1) Deep inspection of reachable_ok targets + extra NSE endpoints
    DeepTarget("NSE Pre-Open", "reachable_ok_deep", "https://www.nseindia.com/api/market-data-pre-open?key=ALL",
               headers={**BASE_HEADERS, "Referer": "https://www.nseindia.com/"}),
    DeepTarget("NSE All Indices", "reachable_ok_deep", "https://www.nseindia.com/api/allIndices",
               headers={**BASE_HEADERS, "Referer": "https://www.nseindia.com/"}),
    DeepTarget("NSE NIFTY 500", "reachable_ok_deep", "https://www.nseindia.com/api/equity-stockIndices?index=NIFTY%20500",
               headers={**BASE_HEADERS, "Referer": "https://www.nseindia.com/"}),
    DeepTarget("NSE Top Losers", "reachable_ok_deep", "https://www.nseindia.com/api/live-analysis-variations?index=loosers",
               headers={**BASE_HEADERS, "Referer": "https://www.nseindia.com/"}),
    DeepTarget("Angel One SmartAPI", "reachable_ok_deep", "https://apiconnect.angelone.in/rest/secure/angelbroking/market/v1/quote/",
               auth_env_var="ANGEL_API_KEY"),
    DeepTarget("Motilal Oswal", "reachable_ok_deep", "https://openapi.motilaloswal.com/rest/report/v1/getpositions",
               auth_env_var="MOSL_TOKEN"),
    DeepTarget("HDFC Sky Portal", "reachable_ok_deep", "https://developer.hdfcsky.com/",
               headers={**BASE_HEADERS, "Accept": "text/html,application/xhtml+xml,*/*"}),

    # 2) Fix attempts for non-200 / erroring targets
    DeepTarget("Kotak Neo (alt host 1)", "fix_attempt", "https://napi.kotaksecurities.com/apim/quotes/1.0/quotes/neosymbol/nse_cm|1594/ltp",
               auth_env_var="KOTAK_TOKEN"),
    DeepTarget("Kotak Neo (alt host 2)", "fix_attempt", "https://mis.kotaksecurities.com/",
               auth_env_var="KOTAK_TOKEN"),
    DeepTarget("Fyers (v3 quotes alt)", "fix_attempt", "https://api-t1.fyers.in/data/quotes?symbols=NSE:INFY-EQ",
               auth_env_var="FYERS_TOKEN"),
    DeepTarget("Alice Blue (v2 base)", "fix_attempt", "https://ant.aliceblueonline.com/rest/AliceBlueAPIService/api/customer/accountDetails",
               auth_env_var="ALICE_TOKEN"),
    DeepTarget("IIFL (ttblaze root)", "fix_attempt", "https://ttblaze.iifl.com/apimarketdata/config/clientconfig",
               auth_env_var="IIFL_TOKEN"),
    DeepTarget("Groww (alt host)", "fix_attempt", "https://groww.in/v1/api/stocks_data/v1/accord_sheet/RELIANCE",
               auth_env_var="GROWW_TOKEN"),
    DeepTarget("Paytm Money (alt host)", "fix_attempt", "https://developer.paytmmoney.com/",
               auth_env_var="PAYTM_TOKEN"),
    DeepTarget("Samco (Accept JSON fix)", "fix_attempt", "https://tradeapi.samco.in/quote/ltp",
               headers={**BASE_HEADERS, "Accept": "application/json", "Content-Type": "application/json"},
               auth_env_var="SAMCO_TOKEN"),
    DeepTarget("Shoonya (retry+backoff)", "fix_attempt", "https://api.shoonya.com/NorenWClientTP/GetQuotes",
               method="POST", body="jData={}", retries=3, auth_env_var="SHOONYA_TOKEN"),
    DeepTarget("Yahoo Finance (v8 chart)", "fix_attempt", "https://query1.finance.yahoo.com/v8/finance/chart/INFY.NS?range=1d&interval=1d",
               retries=2),
    DeepTarget("Upstox (v2 status)", "fix_attempt", "https://api.upstox.com/v2/market-quote/ltp?instrument_key=NSE_EQ%7CINE009A01021",
               auth_env_var="UPSTOX_TOKEN"),
    DeepTarget("DhanHQ (v2 ltp)", "fix_attempt", "https://api.dhan.co/v2/marketfeed/ltp",
               method="POST", body="{}", auth_env_var="DHAN_TOKEN"),
    DeepTarget("ICICI Breeze", "fix_attempt", "https://api.icicidirect.com/breezeapi/api/v1/funds",
               auth_env_var="BREEZE_TOKEN"),
]


def summarize_payload(raw_text: str) -> str:
    stripped = raw_text.strip()
    if not stripped:
        return "empty"
    try:
        parsed = json.loads(stripped)
        if isinstance(parsed, dict):
            keys = list(parsed.keys())[:10]
            return f"json_dict keys={keys}"
        if isinstance(parsed, list):
            first_keys = list(parsed[0].keys())[:8] if parsed and isinstance(parsed[0], dict) else type(parsed[0]).__name__ if parsed else "empty"
            return f"json_list len={len(parsed)} item={first_keys}"
        return f"json_{type(parsed).__name__}"
    except Exception:
        low = stripped.lower()
        if "<html" in low or "<!doctype" in low:
            return "html_document"
        return "text_or_other"


def classify(status: int | None, snippet: str, err: str | None) -> str:
    if status is None:
        return "network_error"
    if 200 <= status < 300:
        return "ok_payload"
    if status in (401, 403):
        low = snippet.lower()
        if any(k in low for k in ("cloudflare", "captcha", "access denied", "bot", "waf")):
            return "blocked_waf"
        return "auth_required"
    if status == 400:
        return "bad_request_schema"
    if status == 404:
        return "not_found"
    if status == 406:
        return "not_acceptable"
    if status == 429:
        return "rate_limited"
    if status >= 500:
        return "server_error"
    return f"http_{status}"


def run_one(target: DeepTarget, timeout_sec: float) -> DeepResult:
    headers = dict(target.headers or BASE_HEADERS)
    if target.auth_env_var:
        tok = os.getenv(target.auth_env_var, "").strip()
        if tok:
            headers["Authorization"] = f"Bearer {tok}"

    data = target.body.encode("utf-8") if target.body is not None else (b"{}" if target.method == "POST" else None)
    if data is not None and "Content-Type" not in headers:
        headers["Content-Type"] = "application/json"

    status: int | None = None
    err_msg: str | None = None
    content_type = ""
    raw_bytes = b""
    latency_ms = 0

    for attempt in range(1, target.retries + 1):
        req = urllib.request.Request(target.url, data=data, headers=headers, method=target.method)
        t0 = time.perf_counter()
        status = None
        err_msg = None
        raw_bytes = b""
        content_type = ""
        try:
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                status = resp.getcode()
                content_type = resp.headers.get("Content-Type", "")
                raw_bytes = resp.read(4096)
            latency_ms = int((time.perf_counter() - t0) * 1000)
            break
        except urllib.error.HTTPError as exc:
            status = exc.code
            content_type = exc.headers.get("Content-Type", "") if exc.headers else ""
            err_msg = f"HTTPError: {exc.reason}"
            try:
                raw_bytes = exc.read(4096)
            except Exception:
                raw_bytes = b""
            latency_ms = int((time.perf_counter() - t0) * 1000)
            if status in (429, 502, 503, 504) and attempt < target.retries:
                time.sleep(1.5 * attempt)
                continue
            break
        except Exception as exc:
            err_msg = f"{type(exc).__name__}: {exc}"
            latency_ms = int((time.perf_counter() - t0) * 1000)
            if attempt < target.retries:
                time.sleep(1.5 * attempt)
                continue
            break

    text = raw_bytes.decode("utf-8", errors="replace")
    snippet = " ".join(text.split())[:220]
    shape = summarize_payload(text)
    outcome = classify(status, snippet, err_msg)

    return DeepResult(
        name=target.name,
        bucket=target.bucket,
        url=target.url,
        method=target.method,
        status_code=status,
        latency_ms=latency_ms,
        content_type=content_type[:80],
        top_keys_or_type=shape,
        payload_bytes_sampled=len(raw_bytes),
        outcome=outcome,
        error=err_msg,
        snippet=snippet,
    )


def main() -> int:
    timeout_sec = float(os.getenv("PROBE_TIMEOUT_SEC", "12"))
    out_dir = Path(os.getenv("PROBE_OUT_DIR", "artifacts/broker_probe_deep"))
    out_dir.mkdir(parents=True, exist_ok=True)

    results: list[DeepResult] = []
    for i, t in enumerate(TARGETS, 1):
        r = run_one(t, timeout_sec)
        results.append(r)
        st = str(r.status_code) if r.status_code is not None else "ERR"
        print(f"[{i:02d}/{len(TARGETS):02d}] {r.bucket:<17} {r.name:<26} status={st:<4} {r.outcome:<20} {r.top_keys_or_type}")
        time.sleep(0.5)

    (out_dir / "deep_results.json").write_text(
        json.dumps({"generated_at_utc": datetime.now(timezone.utc).isoformat(), "results": [asdict(x) for x in results]}, indent=2),
        encoding="utf-8",
    )
    with (out_dir / "deep_results.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(asdict(results[0]).keys()))
        w.writeheader()
        for r in results:
            w.writerow(asdict(r))

    print(f"\nSaved reports to {out_dir.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
