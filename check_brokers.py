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


@dataclass
class BrokerTarget:
    name: str
    category: str
    url: str
    method: str = "GET"
    auth_env_var: str | None = None
    notes: str = ""


@dataclass
class ProbeResult:
    name: str
    category: str
    url: str
    reachable: bool
    status_code: int | None
    latency_ms: int | None
    auth_configured: bool
    outcome: str
    error: str | None
    body_snippet: str


BROKER_TARGETS: list[BrokerTarget] = [
    BrokerTarget("Zerodha Kite Connect", "broker_api", "https://api.kite.trade/quote?i=NSE:INFY", auth_env_var="KITE_API_KEY"),
    BrokerTarget("Angel One SmartAPI", "broker_api", "https://apiconnect.angelone.in/rest/secure/angelbroking/market/v1/quote/", auth_env_var="ANGEL_API_KEY"),
    BrokerTarget("Upstox API v2", "broker_api", "https://api.upstox.com/v2/market-quote/quotes?symbol=NSE_EQ%7CINE009A01021", auth_env_var="UPSTOX_TOKEN"),
    BrokerTarget("DhanHQ v2", "broker_api", "https://api.dhan.co/v2/marketfeed/ltp", method="POST", auth_env_var="DHAN_TOKEN"),
    BrokerTarget("Fyers API v3", "broker_api", "https://api-t1.fyers.in/api/v3/quotes?symbols=NSE:INFY-EQ", auth_env_var="FYERS_TOKEN"),
    BrokerTarget("Alice Blue (Ant)", "broker_api", "https://ant.aliceblueonline.com/rest/AliceBlueAPIService/api/customer/profile", auth_env_var="ALICE_TOKEN"),
    BrokerTarget("5paisa OpenAPI", "broker_api", "https://Openapi.5paisa.com/VendorsAPI/Service1.svc/MarketFeed", method="POST", auth_env_var="FIVEPAISA_TOKEN"),
    BrokerTarget("IIFL Securities (Blaze)", "broker_api", "https://ttblaze.iifl.com/apimarketdata/quotes", auth_env_var="IIFL_TOKEN"),
    BrokerTarget("Kotak Neo API", "broker_api", "https://gw-napi.kotaksecurities.com/apim/quotes/1.0/quotes/neosymbol/nse_cm|1594/ltp", auth_env_var="KOTAK_TOKEN"),
    BrokerTarget("Motilal Oswal", "broker_api", "https://openapi.motilaloswal.com/rest/report/v1/getpositions", auth_env_var="MOSL_TOKEN"),
    BrokerTarget("ICICI Direct Breeze", "broker_api", "https://api.icicidirect.com/breezeapi/api/v1/funds", auth_env_var="BREEZE_TOKEN"),
    BrokerTarget("HDFC Sky", "broker_api", "https://developer.hdfcsky.com/", notes="Portal / docs probe"),
    BrokerTarget("Groww Trade API", "broker_api", "https://api.groww.in/v1/api/stocks_data/v1/accord_sheet", auth_env_var="GROWW_TOKEN"),
    BrokerTarget("Shoonya (Finvasia)", "broker_api", "https://api.shoonya.com/NorenWClientTP/GetQuotes", method="POST", auth_env_var="SHOONYA_TOKEN"),
    BrokerTarget("Paytm Money API", "broker_api", "https://developer.paytmmoney.com/accounts/v1/user/profile", auth_env_var="PAYTM_TOKEN"),
    BrokerTarget("Samco StockNote", "broker_api", "https://tradeapi.samco.in/quote/ltp", auth_env_var="SAMCO_TOKEN"),
    BrokerTarget("NSE India Official", "exchange_feed", "https://www.nseindia.com/api/market-data-pre-open?key=ALL", notes="Often checks cookies/WAF"),
    BrokerTarget("Yahoo Finance Quote", "market_data", "https://query1.finance.yahoo.com/v7/finance/quote?symbols=INFY.NS", notes="Fallback market probe"),
]


def build_headers(target: BrokerTarget) -> tuple[dict[str, str], bool]:
    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-IN,en;q=0.9",
    }
    auth_configured = False
    if target.auth_env_var:
        token = os.getenv(target.auth_env_var, "").strip()
        if token:
            auth_configured = True
            headers["Authorization"] = f"Bearer {token}"
            if target.name == "Zerodha Kite Connect":
                headers["X-Kite-Version"] = "3"
    return headers, auth_configured


def classify_outcome(status_code: int | None, snippet: str, auth_configured: bool) -> str:
    lower = snippet.lower()
    if status_code is None:
        return "network_error"
    if 200 <= status_code < 300:
        return "reachable_ok"
    if status_code in (401, 403):
        if any(k in lower for k in ("cloudflare", "captcha", "access denied", "bot", "waf", "incapsula")):
            return "blocked_waf_or_bot"
        return "reachable_auth_required" if not auth_configured else "auth_rejected"
    if status_code == 400:
        return "reachable_bad_request_or_schema"
    if status_code == 404:
        return "endpoint_not_found"
    if status_code == 429:
        return "rate_limited"
    if status_code >= 500:
        return "server_error"
    return f"http_{status_code}"


def probe_target(target: BrokerTarget, timeout_sec: float = 10.0) -> ProbeResult:
    headers, auth_configured = build_headers(target)
    data = b"{}" if target.method.upper() == "POST" else None
    if data is not None:
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(
        url=target.url,
        data=data,
        headers=headers,
        method=target.method.upper(),
    )

    start = time.perf_counter()
    status_code: int | None = None
    error_msg: str | None = None
    snippet = ""

    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            status_code = resp.getcode()
            raw = resp.read(300)
            snippet = raw.decode("utf-8", errors="replace").strip()
    except urllib.error.HTTPError as exc:
        status_code = exc.code
        error_msg = f"HTTPError: {exc.reason}"
        try:
            raw = exc.read(300)
            snippet = raw.decode("utf-8", errors="replace").strip()
        except Exception:
            snippet = ""
    except urllib.error.URLError as exc:
        error_msg = f"URLError: {exc.reason}"
    except TimeoutError:
        error_msg = f"Timeout after {timeout_sec}s"
    except Exception as exc:
        error_msg = f"{type(exc).__name__}: {exc}"

    latency_ms = int((time.perf_counter() - start) * 1000)
    snippet_clean = " ".join(snippet.split())[:180]
    outcome = classify_outcome(status_code, snippet_clean, auth_configured)
    reachable = status_code is not None and outcome != "blocked_waf_or_bot"

    return ProbeResult(
        name=target.name,
        category=target.category,
        url=target.url,
        reachable=reachable,
        status_code=status_code,
        latency_ms=latency_ms,
        auth_configured=auth_configured,
        outcome=outcome,
        error=error_msg,
        body_snippet=snippet_clean,
    )


def write_reports(results: list[ProbeResult], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "broker_probe_results.json"
    csv_path = out_dir / "broker_probe_results.csv"

    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_probed": len(results),
        "results": [asdict(r) for r in results],
    }
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    fieldnames = list(asdict(results[0]).keys()) if results else []
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in results:
            writer.writerow(asdict(r))


def main() -> int:
    timeout_sec = float(os.getenv("PROBE_TIMEOUT_SEC", "10"))
    out_dir = Path(os.getenv("PROBE_OUT_DIR", "artifacts/broker_probe"))
    pause_sec = float(os.getenv("PROBE_PAUSE_SEC", "0.4"))

    results: list[ProbeResult] = []
    print(f"Probing {len(BROKER_TARGETS)} broker/market endpoints sequentially...")

    for idx, target in enumerate(BROKER_TARGETS, start=1):
        res = probe_target(target, timeout_sec=timeout_sec)
        results.append(res)
        status_str = str(res.status_code) if res.status_code is not None else "ERR"
        err_part = f" | {res.error}" if res.error else ""
        print(
            f"[{idx:02d}/{len(BROKER_TARGETS):02d}] {res.name:<25} "
            f"status={status_str:<4} ms={str(res.latency_ms):<5} "
            f"outcome={res.outcome}{err_part}"
        )
        if idx < len(BROKER_TARGETS) and pause_sec > 0:
            time.sleep(pause_sec)

    write_reports(results, out_dir)

    summary_counts: dict[str, int] = {}
    for r in results:
        summary_counts[r.outcome] = summary_counts.get(r.outcome, 0) + 1

    print("\nSummary:")
    for k, v in sorted(summary_counts.items()):
        print(f"  {k}: {v}")
    print(f"Reports written to: {out_dir.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
