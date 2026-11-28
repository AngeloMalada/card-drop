"""Vinted lister: fills the sell form in the user's Chrome and publishes (or saves a draft)."""
from __future__ import annotations

import re
from pathlib import Path

import cards
from platforms import MaybePosted
from platforms.browser import BrowserLister, first_of, pause, human_type

DEFAULT_SITE = "https://www.vinted.hr"

# Each field tries these selectors in order (Vinted changes its markup now and then).
SEL = {
    "photo_input": ['input[type="file"][accept*="image"]', 'input[type="file"]'],
    "title": ['[data-testid="title--input"]', 'input#title', 'input[name="title"]'],
    "description": ['[data-testid="description--input"]', 'textarea#description', 'textarea[name="description"]', "textarea"],
    "price": ['[data-testid="price-input--input"]', 'input#price', 'input[name="price"]'],
    "save_draft": ['[data-testid="upload-form-save-draft-button"]', 'button[data-testid*="draft"]'],
    # VERIFY LIVE: publish button test id is a best guess; the text regex below is the fallback.
    "publish": ['[data-testid="upload-form-save-button"]'],
    # Appears once Vinted has auto-picked the category from the photo.
    "condition": ['[data-testid="category-condition-single-list-input"]', '[data-testid*="condition"][data-testid$="-input"]'],
}
# Fallback: match the "save draft" button by its label in common Vinted languages.
DRAFT_TEXT = re.compile(r"draft|skic|nacrt|brouillon|entwurf|bozza|borrador|rascunho|concept|szkic|koncept|piszkozat|ciorn", re.I)
# VERIFY LIVE: label of the publish button in common Vinted languages.
PUBLISH_TEXT = re.compile(r"^\s*(?:upload|objavi|hochladen|mettre en ligne|carica|subir|publicar|uploaden|ladda upp|nahr[aá]t|[IĮ]kelti)", re.I)
# Buttons that add photos, not publish the item ("Upload photos", "Subir fotos", ...).
PHOTO_TEXT = re.compile(r"photo|foto|slik|fotograf|zdj|kép|bild|imag|nuotrauk", re.I)


def title_for(name: str) -> str:
    return f"yugioh-{name}"


def description_for(row: dict) -> str:
    """Card name, then set name (+ printed set code) on the next line."""
    name = row["name"].strip()
    set_name = (row.get("set_name") or "").strip()
    set_code = (row.get("set_code") or "").strip()
    if not set_name:
        return name
    return f"{name}\n{set_name}" + (f" ({set_code})" if set_code else "")


def first(page, key: str, timeout: int = 15000):
    """Return the first selector for `key` that exists on the page."""
    return first_of(page, SEL[key], timeout)


def draft_button(page):
    btn = first(page, "save_draft", timeout=3000)
    if btn:
        return btn
    loc = page.get_by_role("button", name=DRAFT_TEXT).first
    return loc if loc.count() else None


def publish_button(page):
    btn = first(page, "publish", timeout=3000)
    if btn:
        return btn
    cands = (page.get_by_role("button", name=PUBLISH_TEXT)
             .filter(has_not_text=DRAFT_TEXT).filter(has_not_text=PHOTO_TEXT))
    submit = cands.and_(page.locator('[type="submit"]')).first  # prefer the form's submit button
    if submit.count():
        return submit
    loc = cands.first
    return loc if loc.count() else None


CATEGORY = "Single trading cards"
CATEGORY_PATH = ["Hobbies & collectables", "Trading cards", CATEGORY]
BRAND = "Yu-Gi-Oh!"


def _dropdown_value(page, testid: str) -> str:
    """Text a Vinted dropdown currently shows.

    Older forms rendered it in a separate "<testid>--value" element; since Nov 2026 it is the
    value of the input itself (e.g. <input data-testid="catalog-select-dropdown-input" value="...">).
    """
    loc = page.locator(f'[data-testid="{testid}--value"]')
    if loc.count():
        return loc.first.inner_text().strip()
    inp = page.locator(f'[data-testid="{testid}"]')
    if inp.count():
        try:
            return (inp.first.input_value() or "").strip()
        except Exception:  # not an <input> - fall back to its text
            return inp.first.inner_text().strip()
    return ""


def ensure_category(page) -> None:
    """Vinted usually picks 'Single trading cards' from the photo; if it didn't, pick it ourselves."""
    for _ in range(16):  # give Vinted's own suggestion ~8 s
        if _dropdown_value(page, "catalog-select-dropdown-input") == CATEGORY:
            return
        page.wait_for_timeout(500)

    btn = page.locator('[data-testid="catalog-select-dropdown-input"]')
    content = page.locator('[data-testid="catalog-select-dropdown-content"]')
    btn.scroll_into_view_if_needed()
    btn.hover()
    pause(page, 0.3, 0.8)
    btn.click()
    pause(page, 0.6, 1.4)
    try:  # 1) search box
        search = content.get_by_placeholder(re.compile("category", re.I)).first
        if not search.count():
            search = content.locator("input[type=text]").first
        human_type(page, search, CATEGORY)
        pause(page, 1.0, 2.0)
        hit = content.get_by_text(CATEGORY, exact=True).filter(visible=True).first
        hit.wait_for(state="visible", timeout=6000)
        hit.hover()
        pause(page, 0.2, 0.6)
        hit.click()
    except Exception:  # 2) click through the tree
        if not content.count() or not content.is_visible():
            btn.click()
            pause(page, 0.6, 1.2)
        search = content.locator("input[type=text]").first
        if search.count():
            search.fill("")
        for step in CATEGORY_PATH:
            content.get_by_text(step, exact=True).filter(visible=True).first.click()
            pause(page, 0.6, 1.3)
    pause(page, 0.8, 1.6)
    got = _dropdown_value(page, "catalog-select-dropdown-input")
    if got != CATEGORY:
        raise RuntimeError(f"Couldn't set the category to '{CATEGORY}' (it shows '{got}').")
    ensure_brand(page)


def ensure_brand(page) -> None:
    """Best effort: fill brand 'Yu-Gi-Oh!' if Vinted left it empty. Never fails the listing."""
    try:
        btn = page.locator('[data-testid="brand-select-dropdown-input"]')
        btn.wait_for(state="visible", timeout=6000)
        if BRAND.lower() in _dropdown_value(page, "brand-select-dropdown-input").lower():
            return
        btn.click()
        pause(page, 0.6, 1.2)
        content = page.locator('[data-testid="brand-select-dropdown-content"]')
        scope = content if content.count() else page
        search = scope.locator("input[type=text], input[type=search]").filter(visible=True).first
        if search.count():
            human_type(page, search, BRAND)
            pause(page, 1.0, 2.0)
        opt = scope.get_by_text(BRAND, exact=True).filter(visible=True).last
        opt.wait_for(state="visible", timeout=5000)
        opt.click()
        pause(page, 0.5, 1.2)
    except Exception:
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        print("      (couldn't set brand - continuing without it)")


def set_condition(page, condition: str) -> None:
    """Open the Condition dropdown and pick `condition` (e.g. 'New without tags')."""
    btn = first(page, "condition", timeout=20000)
    if not btn:
        raise RuntimeError("Condition field didn't appear (Vinted hadn't picked a category yet).")
    def shown() -> str:
        return _dropdown_value(page, "category-condition-single-list-input")
    if shown().lower() == condition.lower():
        return
    btn.scroll_into_view_if_needed()
    btn.hover()
    pause(page, 0.3, 0.9)
    btn.click()
    pause(page, 0.8, 1.8)
    # Option label, e.g. "New without tags" - pick the visible one, not the button's own text.
    opt = page.get_by_text(condition, exact=True).filter(visible=True).last
    try:
        opt.wait_for(state="visible", timeout=8000)
    except Exception:
        raise RuntimeError(f"Condition option '{condition}' not found in the dropdown.")
    opt.hover()
    pause(page, 0.2, 0.6)
    opt.click()
    pause(page, 0.6, 1.5)
    got = shown()
    if got and condition.lower() not in got.lower():
        raise RuntimeError(f"Tried to set condition '{condition}' but it shows '{got}'.")


def make_listing(page, site: str, image: str, name: str, description: str, price: str, condition: str,
                 publish: bool = True) -> None:
    page.goto(f"{site}/items/new", wait_until="domcontentloaded")
    if "/signup" in page.url or "/login" in page.url or "member/signup" in page.url:
        raise RuntimeError("Not logged in to Vinted in this Chrome window. Log in, then rerun.")

    photo = first(page, "photo_input")
    if not photo:
        raise RuntimeError("Photo upload field not found (run with --inspect).")
    pause(page, 1.5, 4)  # "looking at" the page before picking a photo
    from image_prep import upload_ready
    photo.set_input_files(upload_ready(image))  # phone photos > 7 MB are shrunk to a copy first
    pause(page, 2, 5)  # let the thumbnail upload start

    title = first(page, "title")
    desc = first(page, "description")
    price_in = first(page, "price")
    for loc, label in ((title, "title"), (desc, "description"), (price_in, "price")):
        if not loc:
            raise RuntimeError(f"'{label}' field not found (run with --inspect).")

    human_type(page, title, title_for(name))
    pause(page, 0.8, 2.5)
    human_type(page, desc, description)
    pause(page, 0.8, 2.5)
    human_type(page, price_in, price)
    price_in.press("Tab")
    pause(page, 0.8, 2)
    ensure_category(page)
    set_condition(page, condition)
    pause(page, 1, 3)

    # Wait for the photo upload to finish (Vinted shows a spinner/progress on thumbnails).
    page.wait_for_timeout(2000)
    try:
        page.wait_for_function(
            "() => !document.querySelector('[class*=\"progress\" i], [class*=\"spinner\" i], [class*=\"loader\" i]')",
            timeout=10000,
        )
    except Exception:
        pass

    btn = publish_button(page) if publish else draft_button(page)
    label = "Upload" if publish else "Save draft"
    if not btn:
        raise RuntimeError(f"'{label}' button not found (run with --inspect).")
    btn.scroll_into_view_if_needed()
    pause(page, 0.7, 2)
    start_url = page.url
    btn.hover()
    pause(page, 0.2, 0.7)
    btn.click()

    # Success = we navigate away from the new-item form.
    try:
        page.wait_for_url(lambda u: u != start_url and "/items/new" not in u, timeout=20000)
    except Exception:
        # The click went through, so the item may be live (a slow page) - never retried automatically.
        raise MaybePosted(f"Clicked '{label}' but the page did not move on - check the Chrome window "
                          "and your Vinted items.") from None


def make_draft(page, site, image, name, description, price, condition) -> None:
    make_listing(page, site, image, name, description, price, condition, publish=False)


class VintedLister(BrowserLister):
    name = "vinted"

    def open(self, settings) -> None:
        self.site = (getattr(settings, "site", None) or DEFAULT_SITE).rstrip("/")
        super().open(settings)

    def post(self, row: dict) -> None:
        price = f"{cards.effective_price(row, 'vinted'):.2f}"
        condition = cards.VINTED_CONDITION[row.get("condition") or cards.DEFAULT_CONDITION]
        make_listing(self.page, self.site, row["image"], row["name"].strip(),
                     description_for(row), price, condition, publish=True)
