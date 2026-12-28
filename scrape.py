import csv
from bs4 import BeautifulSoup
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, sync_playwright
import os

URL = (
    "https://trendlyne.com/stock-screeners/price-based/top-losers/today/"
    "index/NIFTY500/nifty-500/"
)
OUTPUT_FILE = "trendlyne_top_losers.csv"


def scrape_trendlyne_table(url: str, headless: bool = os.getenv("HEADLESS", "true").lower() != "false"):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context(
            locale="en-IN",
            timezone_id="Asia/Kolkata",
            viewport={"width": 1366, "height": 768},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1366, "height": 900},
        )
        page = context.new_page()

        try:
            print(f"Opening {url} ...")
            page.goto(url, wait_until="domcontentloaded", timeout=45000)

            # Wait for the screener table rows to render
            try:
                page.wait_for_selector("table tbody tr", timeout=45000)
            except Exception as e:
                print(f"DEBUG url={page.url} title={page.title()!r}")
                body_text = page.evaluate("() => document.body ? document.body.innerText.slice(0, 600) : ''")
                print(f"DEBUG body_snippet={body_text!r}")
                raise
            page.wait_for_timeout(2500)

            # Optional: scroll down to trigger lazy-loaded rows if present
            last_height = page.evaluate("document.body.scrollHeight")
            for _ in range(5):
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                page.wait_for_timeout(1200)
                new_height = page.evaluate("document.body.scrollHeight")
                if new_height == last_height:
                    break
                last_height = new_height

            html = page.content()
        except PlaywrightTimeoutError:
            print(
                "Timed out waiting for the table. "
                "If a captcha or Cloudflare check appeared in the browser window, "
                "solve it and re-run."
            )
            return [], []
        except Exception as e:
            print(f"Error loading page: {e}")
            return [], []
        finally:
            browser.close()

    soup = BeautifulSoup(html, "html.parser")
    table = soup.select_one("table")
    if not table:
        print("No <table> found in the rendered HTML.")
        return [], []

    headers = [th.get_text(" ", strip=True) for th in table.select("thead th")]
    rows = []
    for tr in table.select("tbody tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.select("td")]
        if cells:
            rows.append(cells)

    return headers, rows


def save_to_csv(headers: list[str], rows: list[list[str]], filename: str) -> None:
    if not rows:
        print("No data found to save.")
        return

    with open(filename, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if headers:
            writer.writerow(headers)
        writer.writerows(rows)

    print(f"Saved {len(rows)} rows to {filename}")


if __name__ == "__main__":
    # Set headless=True once you confirm it works without challenges
    headers, rows = scrape_trendlyne_table(URL, headless=os.getenv("HEADLESS", "true").lower() != "false")
    save_to_csv(headers, rows, OUTPUT_FILE)