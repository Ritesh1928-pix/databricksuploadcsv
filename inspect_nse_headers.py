from __future__ import annotations

import http.cookiejar
import json
import urllib.error
import urllib.request
from typing import Dict, Optional, Tuple

URLS = {
    "pre_open": "https://www.nseindia.com/api/market-data-pre-open?key=ALL",
    "all_indices": "https://www.nseindia.com/api/allIndices",
    "top_losers": "https://www.nseindia.com/api/live-analysis-variations?index=loosers",
}

jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
opener.addheaders = [
    ("User-Agent", "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"),
    ("Accept", "application/json, text/plain, */*"),
    ("Accept-Language", "en-IN,en;q=0.9"),
    ("Referer", "https://www.nseindia.com/"),
]


def fetch(url: str) -> Tuple[Optional[int], Dict[str, str], str]:
    req = urllib.request.Request(url, method="GET")
    try:
        with opener.open(req, timeout=15) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return resp.getcode(), dict(resp.headers), body
    except urllib.error.HTTPError as e:
        hdrs = dict(e.headers) if e.headers else {}
        try:
            body = e.read().decode("utf-8", errors="replace")
        except Exception:
            body = ""
        return e.code, hdrs, body
    except Exception as e:
        return None, {}, f"{type(e).__name__}: {e}"


code, _, body = fetch("https://www.nseindia.com/")
print(f"warmup -> status={code} cookies={len(jar)}")
if code not in (200, 301, 302):
    print("warmup body:", body[:300])

for name, url in URLS.items():
    code, hdrs, body = fetch(url)
    print(f"\n=== {name} ({code}) ===")
    print("HEADERS:", {
        k: v for k, v in hdrs.items()
        if k.lower() in ("content-type", "cache-control", "server", "x-frame-options", "set-cookie")
    })
    if code != 200:
        print("BODY:", body[:400])
        continue
    try:
        data = json.loads(body)
    except Exception as e:
        print(f"JSON parse failed ({e}):", body[:300])
        continue
    print("TOP KEYS:", list(data.keys()) if isinstance(data, dict) else type(data).__name__)
    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                print(f"  {k}[0] keys (len={len(v)}):", list(v[0].keys()))
            elif isinstance(v, dict):
                print(f"  {k} subkeys:", list(v.keys())[:10])
