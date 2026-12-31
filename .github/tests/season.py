"""Run with Python, Playwright and Chrome. All pages and feeds are served in memory."""

import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2027, 2, 27, 23, tzinfo=timezone.utc)
START = int(NOW.timestamp() * 1000) + 30_000


def picks(sport, name, count=1):
    team = "Perth Bears" if sport == "nrl" else "Carlton"
    return {
        "round_name": name, "updated_at": NOW.isoformat(),
        "tips": [
            {
                "id": i, "recommended_team": team if not i else f"Team {i}",
                "home_team": team if not i else f"Team {i}", "away_team": f"Opponent {i}",
                "confidence_percent": 59, "start_time": "Sun 10:00 am",
                "kickoff_epoch_millis": START + i * 3600000, "venue": "Stadium",
                "reason": "Home advantage.",
            }
            for i in range(count)
        ],
    }


class Season(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(channel="chrome")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self):
        self.page = self.browser.new_page(viewport={"width": 375, "height": 800})
        self.addCleanup(self.page.close)
        self.page.clock.install(time=NOW - timedelta(seconds=5))
        self.page.clock.pause_at(NOW)
        self.page.route("**/*", self.serve)
        self.feeds = {}
        self.held = []

    def serve(self, route):
        path = urlsplit(route.request.url).path.lstrip("/") or "index.html"
        if path in ("current_round.json", "nrl_current_round.json"):
            data = self.feeds["nrl" if path.startswith("nrl") else "afl"]
            if data == "hold":
                self.held.append(route)
            elif data is None:
                route.fulfill(status=503)
            else:
                route.fulfill(json=data)
        elif path in ("index.html", "app.js", "styles.css", "accuracy.css"):
            route.fulfill(path=ROOT / path)
        else:
            route.fulfill(status=204)

    def opening(self, sport, name, count):
        page = self.page
        self.feeds = dict.fromkeys(("afl", "nrl"), {
            "season_state": "between_rounds", "next_start_epoch_millis": START,
            "season_title": "The 2027 season is coming", "tips": [],
        })
        page.goto("https://example.test/")
        if sport == "nrl":
            page.click('[data-sport="nrl"]')
        expect(page.locator("#round-kicker")).to_contain_text(sport.upper())
        expect(page.locator(".season-state__countdown")).to_contain_text("1 day")
        self.feeds[sport] = picks(sport, name, count)
        page.clock.fast_forward(30000)
        expect(page.locator("#round-kicker")).to_have_text(f"{sport.upper()} · {name}")
        expect(page.locator(".match-card")).to_have_count(count)
        expect(page.locator(".recommended-team").first).to_have_text(
            self.feeds[sport]["tips"][0]["recommended_team"])
        for width in (375, 1280):
            page.set_viewport_size({"width": width, "height": 800})
            self.assertTrue(page.evaluate("document.body.scrollWidth <= innerWidth"))
        self.feeds[sport] = picks(sport, "Round 2")
        page.clock.fast_forward(15 * 60000)
        expect(page.locator("#round-kicker")).to_have_text(f"{sport.upper()} · Round 2")
        expect(page.locator(".match-card")).to_have_count(1)

    def test_afl(self):
        self.opening("afl", "Round 1", 9)

    def test_nrl(self):
        self.opening("nrl", "Round 1", 9)

    def test_early_picks_and_stale_warning(self):
        self.feeds["afl"] = {
            "season_state": "season_complete", "next_start_epoch_millis": START + 86400000,
            "season_title": "2026 season complete", "tips": [],
        }
        self.page.goto("https://example.test/")
        expect(self.page.locator(".season-state__countdown")).to_contain_text("2 days")
        self.feeds["afl"] = picks("afl", "Opening Round")
        self.page.clock.fast_forward(15 * 60000)
        expect(self.page.locator(".match-card")).to_have_count(1)
        expect(self.page.locator("#stale-notice")).to_be_hidden()
        self.page.clock.fast_forward(18 * 3600000)
        expect(self.page.locator("#stale-notice")).to_be_visible()

    def test_switch_sports_mid_request(self):
        self.feeds = {"afl": "hold", "nrl": picks("nrl", "Round 1")}
        self.page.goto("https://example.test/")
        self.page.click('[data-sport="nrl"]')
        self.held[0].fulfill(json=picks("afl", "Opening Round"))
        expect(self.page.locator(".recommended-team")).to_have_text("Perth Bears")
        expect(self.page.locator("#round-kicker")).to_have_text("NRL · Round 1")

    def test_timeout_and_manual_retry(self):
        self.feeds["afl"] = "hold"
        self.page.goto("https://example.test/")
        self.page.clock.fast_forward(15000)
        expect(self.page.locator("#error-message")).to_contain_text("timed out")
        self.feeds["afl"] = picks("afl", "Opening Round")
        self.page.click("#retry-button")
        expect(self.page.locator(".recommended-team")).to_have_text("Carlton")

    def test_refresh_outage(self):
        self.feeds = {"afl": picks("afl", "Opening Round")}
        self.page.goto("https://example.test/")
        expect(self.page.locator(".recommended-team")).to_have_text("Carlton")
        self.feeds["afl"] = None
        self.page.click("#refresh-button")
        expect(self.page.locator("#stale-notice")).to_be_visible()
        expect(self.page.locator(".recommended-team")).to_be_visible()
        self.feeds["afl"] = picks("afl", "Round 1")
        self.page.clock.fast_forward(60000)
        expect(self.page.locator("#round-kicker")).to_have_text("AFL · Round 1")
        expect(self.page.locator("#stale-notice")).to_be_hidden()


if __name__ == "__main__":
    unittest.main()
