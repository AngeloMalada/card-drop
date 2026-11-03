"""Shared helpers for the browser-driven listers: connect to the user's Chrome, pace like a human."""
from __future__ import annotations

import random
import sys
import time
from pathlib import Path

CHROME_PORT_FILE = Path.home() / "AppData/Local/Google/Chrome/User Data/DevToolsActivePort"
ENABLE_HELP = (
    "In your normal Chrome, open  chrome://inspect/#remote-debugging  and turn on\n"
    "'Allow remote debugging for this browser instance'. Then rerun this script and\n"
    "click 'Allow' in the prompt Chrome shows."
)


def chrome_endpoint(cdp_url: str | None) -> str:
    """Find the websocket address of the user's already-running Chrome."""
    if cdp_url:
        return cdp_url
    if not CHROME_PORT_FILE.exists():
        sys.exit("Your Chrome isn't accepting connections yet.\n" + ENABLE_HELP)
    port, path = CHROME_PORT_FILE.read_text().split()[:2]
    return f"ws://127.0.0.1:{port}{path}"


def connect(cdp_url: str | None):
    from playwright.sync_api import sync_playwright

    endpoint = chrome_endpoint(cdp_url)
    print("Connecting to your Chrome (click 'Allow' if Chrome asks)...")
    pw = sync_playwright().start()
    try:
        browser = pw.chromium.connect_over_cdp(endpoint, timeout=60000)
    except Exception as e:
        pw.stop()
        sys.exit(f"Could not connect to Chrome at {endpoint}.\n{ENABLE_HELP}\nDetails: {e}")
    ctx = browser.contexts[0] if browser.contexts else browser.new_context()
    return pw, browser, ctx


def first_of(page, selectors: list[str], timeout: int = 15000):
    """Return the first selector in `selectors` that exists on the page."""
    deadline = time.time() + timeout / 1000
    while time.time() < deadline:
        for s in selectors:
            loc = page.locator(s).first
            if loc.count():
                return loc
        page.wait_for_timeout(300)
    return None


def pause(page, lo: float, hi: float) -> None:
    """Random human-ish pause between lo and hi seconds."""
    page.wait_for_timeout(random.uniform(lo, hi) * 1000)


def human_type(page, loc, text: str) -> None:
    """Click into a field and type it key by key with uneven timing (instead of pasting instantly)."""
    loc.click()
    pause(page, 0.2, 0.6)
    loc.fill("")
    for ch in text:
        loc.press_sequentially(ch, delay=0)
        delay = random.uniform(0.05, 0.18)
        if ch == " " or random.random() < 0.04:  # occasional hesitation
            delay += random.uniform(0.1, 0.5)
        page.wait_for_timeout(delay * 1000)


class BrowserLister:
    """Base for listers that drive the user's Chrome. Subclasses implement post()."""
    paced = True

    def __init__(self):
        self.pw = self.browser = self.ctx = self.page = None

    def open(self, settings) -> None:
        try:
            self.pw, self.browser, self.ctx = connect(getattr(settings, "cdp", None))
        except SystemExit as e:  # connect() reports problems via sys.exit(message)
            raise RuntimeError(str(e)) from None
        self.page = self.ctx.new_page()
        self.page.bring_to_front()

    def close(self) -> None:
        try:
            if self.page:
                self.page.close()
        finally:
            if self.pw:
                self.pw.stop()  # disconnects only - Chrome stays open
            self.pw = self.browser = self.ctx = self.page = None
