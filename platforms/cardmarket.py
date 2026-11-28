"""Cardmarket lister: fills the 'sell' form on a product page in the user's Chrome (paced)."""
from __future__ import annotations

import re

import cards
from platforms import MaybePosted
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
    # VERIFY LIVE: where a product page exposes its idProduct (hidden form fields, else one distinct id
    # in the page data).
    "product_id_inputs": ['input[name="idProduct"]', 'input[name="id_product"]'],
    "product_id_pattern": r"[\"']?idProduct[\"']?\s*[:=]\s*[\"']?(\d+)",
}


def _on_product_page(page) -> bool:
    return SEL["product_path"] in page.url.lower() and page.get_by_label(SEL["price"]).count() > 0


def _open_product_via_search(page, row: dict) -> None:
    """Fallback when the idProduct redirect doesn't resolve: search by name, open the matching expansion.

    Only when exactly one result matches the name and expansion, and the page it opens is the product
    the card was priced with - otherwise the card would be listed at a guessed printing.
    """
    from urllib.parse import quote_plus
    name = row["name"].strip()
    page.goto(SEARCH_URL.format(q=quote_plus(name)), wait_until="domcontentloaded")
    pause(page, 1.5, 3)
    links = page.locator(SEL["result_link"])
    expansion = (row.get("set_name") or "").strip().lower()
    code = (row.get("set_code") or "").split("-")[0].strip().lower()
    hits = {}  # href -> link (a result can be linked twice, e.g. image and title)
    for i in range(links.count()):
        link = links.nth(i)
        href = (link.get_attribute("href") or "").lower()
        text = link.inner_text().strip().lower()
        if name.lower() not in text and name.lower().replace(" ", "-") not in href:
            continue
        if (expansion and expansion.replace(" ", "-") in href) or (code and f"/{code}" in href):
            hits.setdefault(href.split("?")[0], link)
    if len(hits) != 1:
        found = "no result" if not hits else f"{len(hits)} results"
        raise RuntimeError(f"Cardmarket search for '{name}' ({row.get('set_name') or 'no set'}) gave {found} "
                           "matching the set - list this one by hand.")
    link = next(iter(hits.values()))
    link.click()
    page.wait_for_load_state("domcontentloaded")
    pause(page, 1.5, 3)
    want = str(row.get("id_product") or "").strip()
    got = _page_product_id(page)
    if got is None:
        raise RuntimeError(f"Opened '{name}' from Cardmarket search but couldn't confirm it is product {want} "
                           "- list this one by hand.")
    if got != want:
        raise RuntimeError(f"Cardmarket search opened product {got}, not {want} (another printing) "
                           "- list this one by hand.")


def _page_product_id(page) -> str | None:
    """The idProduct of the product page that is open, from its URL or page data; None if not found."""
    m = re.search(r"[?&]idProduct=(\d+)", page.url, re.I)
    if m:
        return m.group(1)
    for sel in SEL["product_id_inputs"]:
        loc = page.locator(sel).first
        if loc.count():
            val = (loc.get_attribute("value") or "").strip()
            if val.isdigit():
                return val
    ids = set(re.findall(SEL["product_id_pattern"], page.content()))
    return ids.pop() if len(ids) == 1 else None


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
        # The form was sent, so the offer may be up - never retried automatically.
        raise MaybePosted("Submitted the Cardmarket form but saw no success message - check the Chrome window "
                          "and your Cardmarket stock.")
