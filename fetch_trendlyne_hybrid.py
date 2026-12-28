from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_TARGETS: Dict[str, str] = {
    "home": "https://trendlyne.com/",
    "markets": "https://trendlyne.com/markets/",
    "screeners": "https://trendlyne.com/stock-screeners/",
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9",
    "Referer": "https://trendlyne.com/",
}


def looks_like_challenge(html_or_text: str) -> bool:
    low = html_or_text.lower()
    markers = (
        "checking your browser",
        "cf-browser-verification",
        "attention required! | cloudflare",
        "enable javascript and cookies",
        "access denied",
        "request rejected",
    )
    return any(m in low for m in markers)


def load_targets() -> Dict[str, str]:
    raw = os.getenv("TRENDLYNE_TARGETS_JSON", "").strip()
    if not raw:
        return dict(DEFAULT_TARGETS)
    parsed = json.loads(raw)
    if isinstance(parsed, dict) and parsed:
        return {str(k): str(v) for k, v in parsed.items()}
    return dict(DEFAULT_TARGETS)


def http_fetch_trendlyne(targets: Dict[str, str], out_dir: Path, timeout_sec: float = 15.0) -> Dict[str, Any]:
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    opener.addheaders = list(HEADERS.items())

    results: Dict[str, Any] = {}
    all_ok = True

    for name, url in targets.items():
        status: Optional[int] = None
        body = ""
        err: Optional[str] = None
        try:
            with opener.open(urllib.request.Request(url), timeout=timeout_sec) as r:
                status = r.getcode()
                body = r.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            status = e.code
            err = f"HTTPError: {e.reason}"
            try:
                body = e.read().decode("utf-8", errors="replace")
            except Exception:
                body = ""
        except Exception as e:
            err = f"{type(e).__name__}: {e}"

        challenged = looks_like_challenge(body)
        ok = status == 200 and len(body) > 500 and not challenged
        if ok:
            ext = "json" if body.lstrip().startswith(("{", "[")) else "html"
            (out_dir / f"http_{name}.{ext}").write_text(body, encoding="utf-8")
        else:
            all_ok = False

        results[name] = {
            "url": url,
            "status": status,
            "ok": ok,
            "challenged": challenged,
            "bytes": len(body.encode("utf-8", errors="replace")),
            "error": err,
        }
        time.sleep(0.8)

    return {
        "mode": "http",
        "cookies": len(jar),
        "all_ok": all_ok,
        "results": results,
    }


def browser_fetch_trendlyne(
    targets: Dict[str, str],
    out_dir: Path,
    headless: bool = True,
    timeout_ms: int = 30000,
) -> Dict[str, Any]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return {"mode": "browser", "error": "playwright not installed", "results": {}}

    captured_api: List[Dict[str, Any]] = []
    page_reports: Dict[str, Any] = {}
    engine_used: Optional[str] = None

    with sync_playwright() as p:
        browser = None
        last_err: Optional[str] = None
        for engine_name, launcher in (("firefox", p.firefox), ("chromium", p.chromium)):
            try:
                browser = launcher.launch(headless=headless)
                engine_used = engine_name
                break
            except Exception as e:
                last_err = f"{engine_name}: {type(e).__name__}: {e}"

        if browser is None:
            return {"mode": "browser", "error": last_err or "no browser launched", "results": {}}

        context = browser.new_context(
            user_agent=HEADERS["User-Agent"],
            locale="en-IN",
            viewport={"width": 1366, "height": 900},
        )
        page = context.new_page()

        def on_response(resp: Any) -> None:
            url = resp.url
            ct = (resp.headers or {}).get("content-type", "")
            if "trendlyne.com" in url and resp.status == 200 and "application/json" in ct.lower():
                try:
                    txt = resp.text()
                    captured_api.append({"url": url, "bytes": len(txt.encode("utf-8"))})
                except Exception:
                    pass

        page.on("response", on_response)

        try:
            for name, url in targets.items():
                resp = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                page.wait_for_timeout(2500)
                title = page.title()
                html = page.content()
                challenged = looks_like_challenge(html)
                (out_dir / f"browser_{name}.html").write_text(html, encoding="utf-8")
                page_reports[name] = {
                    "url": url,
                    "status": resp.status if resp else None,
                    "title": title,
                    "challenged": challenged,
                    "bytes": len(html.encode("utf-8")),
                }
        finally:
            context.close()
            browser.close()

    (out_dir / "browser_json_responses.json").write_text(
        json.dumps(captured_api, indent=2), encoding="utf-8"
    )
    return {
        "mode": "browser",
        "engine": engine_used,
        "headless": headless,
        "pages": page_reports,
        "json_responses_seen": len(captured_api),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["auto", "http", "browser"], default="auto")
    parser.add_argument("--headful", action="store_true")
    parser.add_argument("--out-dir", default="artifacts/trendlyne_hybrid")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    targets = load_targets()

    report: Dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "mode": args.mode,
    }

    if args.mode in ("auto", "http"):
        http_res = http_fetch_trendlyne(targets, out_dir)
        report["http"] = http_res
        print("HTTP:", json.dumps(http_res["results"], indent=2))
        if args.mode == "auto" and http_res.get("all_ok"):
            (out_dir / "run_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            return 0

    if args.mode in ("auto", "browser"):
        br_res = browser_fetch_trendlyne(targets, out_dir, headless=not args.headful)
        report["browser"] = br_res
        print("BROWSER:", json.dumps(br_res, indent=2))

    (out_dir / "run_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
