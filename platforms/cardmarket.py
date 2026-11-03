"""Cardmarket lister: fills the 'sell' form on a product page in the user's Chrome (paced)."""
from __future__ import annotations

import re

import cards
from platforms.browser import BrowserLister, human_type, pause

PRODUCT_URL = "https://www.cardmarket.com/en/YuGiOh/Products?idProduct={id}"
SEARCH_URL = "https://www.cardmarket.com/en/YuGiOh/Products/Search?searchString={q}"

# VERIFY LIVE: all of these are best guesses; form fields are found by label text.
SEL = {
    "language": re.compile(r"^\s*language", re.I),
    "condition": re.compile(r"^\s*(card )?condition", re.I),
    "first_edition": re.compile(r"first edition|1st edition", re.I),
    "price": re.compile(r"^\s*price", re.I),
    "amount": re.compile(r"amount|quantity", re.I),
    "submit": re.compile(r"put up for sale|put for sale|offer|sell", re.I),
    "success": [".alert-success", '[role="alert"].success', ".alert.alert-success"],
    "login_url": "/login",
    # Product page resolved when the URL is a singles page and the sell form is present.
    "product_path": "/products/singles/",
    "result_link": 'a[href*="/Products/Singles/"]',
}


def _on_product_page(page) -> bool:
    return SEL["product_path"] in page.url.lower() and page.get_by_label(SEL["price"]).count() > 0


def _open_product_via_search(page, row: dict) -> None:
    """Fallback when the idProduct redirect doesn't resolve: search by name, open the matching expansion."""
    from urllib.parse import quote_plus
    name = row["name"].strip()
    page.goto(SEARCH_URL.format(q=quote_plus(name)), wait_until="domcontentloaded")
    pause(page, 1.5, 3)
    links = page.locator(SEL["result_link"])
    expansion = (row.get("set_name") or "").strip().lower()
    code = (row.get("set_code") or "").split("-")[0].strip().lower()
    for i in range(links.count()):
        link = links.nth(i)
        href = (link.get_attribute("href") or "").lower()
        text = link.inner_text().strip().lower()
        if name.lower() not in text and name.lower().replace(" ", "-") not in href:
            continue
        if (expansion and expansion.replace(" ", "-") in href) or (code and f"/{code}" in href):
            link.click()
            page.wait_for_load_state("domcontentloaded")
            pause(page, 1.5, 3)
            return
    raise RuntimeError(f"Couldn't find '{name}' ({row.get('set_name') or 'no set'}) on Cardmarket search.")


class CardmarketLister(BrowserLister):
    name = "cardmarket"

    def post(self, row: dict) -> None:
        pid = (row.get("id_product") or "").strip()
        if not pid:
            raise RuntimeError("No Cardmarket product matched this card (pick one first).")
        page = self.page
        page.goto(PRODUCT_URL.format(id=pid), wait_until="domcontentloaded")
        if SEL["login_url"] in page.url.lower():
            raise RuntimeError("Not logged in to Cardmarket in this Chrome window. Log in, then retry.")
        pause(page, 1.5, 4)
        if not _on_product_page(page):
            _open_product_via_search(page, row)
            if not _on_product_page(page):
                raise RuntimeError("Opened the Cardmarket product but found no sell form - are you signed in?")

        def field(key):
            loc = page.get_by_label(SEL[key]).first
            if not loc.count():
                raise RuntimeError(f"Cardmarket sell form field '{key}' not found (page layout changed?).")
            return loc

        field("language").select_option(label=row.get("language") or cards.DEFAULT_LANGUAGE)
        pause(page, 0.5, 1.5)
        field("condition").select_option(label=row.get("condition") or cards.DEFAULT_CONDITION)
        pause(page, 0.5, 1.5)
        fe = page.get_by_label(SEL["first_edition"]).first
        if fe.count():
            fe.set_checked(row.get("first_edition") == "1")
        pause(page, 0.5, 1.5)
        human_type(page, field("price"), f"{cards.effective_price(row, 'cardmarket'):.2f}")
        pause(page, 0.5, 1.5)
        human_type(page, field("amount"), "1")
        pause(page, 0.8, 2)

        btn = page.get_by_role("button", name=SEL["submit"]).first
        if not btn.count():
            raise RuntimeError("Cardmarket 'Put up for sale' button not found.")
        btn.scroll_into_view_if_needed()
        btn.click()
        for sel in SEL["success"]:
            try:
                page.locator(sel).first.wait_for(state="visible", timeout=8000)
                return
            except Exception:
                continue
        raise RuntimeError("Submitted the Cardmarket form but saw no success message - check the Chrome window.")
