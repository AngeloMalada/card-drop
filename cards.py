"""Card records: price rules, per-platform state and listing history.

Kept free of browser/OCR imports (and of vinted_lister) so any module can use it.
"""
from __future__ import annotations

import json

import pricing
from paths import DONE_FILE

PLATFORMS = ("vinted", "cardmarket", "cardtrader")
CONDITIONS = ["Mint", "Near Mint", "Excellent", "Good", "Light Played", "Played", "Poor"]
VINTED_CONDITION = {
    "Mint": "New without tags",
    "Near Mint": "New without tags",
    "Excellent": "Very good",
    "Good": "Very good",
    "Light Played": "Good",
    "Played": "Satisfactory",
    "Poor": "Satisfactory",
}
VINTED_MIN_PRICE = 1.0
DEFAULT_LANGUAGE = "English"
DEFAULT_CONDITION = "Near Mint"


def needs_review(row: dict) -> bool:
    """Cards that watch mode holds back until you fix them in names.csv (and set check to 'ok')."""
    check = (row.get("check") or "").strip()
    if not row.get("name", "").strip() or check == "skipped":
        return True
    if check in ("ok", "verified", "hand-edited name"):
        return False
    if check.startswith("MISMATCH") or check.endswith("CHECK"):
        return True
    return float(row.get("confidence") or 0) < 80


def with_defaults(row: dict, language: str = DEFAULT_LANGUAGE, condition: str = DEFAULT_CONDITION) -> dict:
    """Fill the columns that older names.csv files don't have (never overwrites a value)."""
    for key, default in (("language", language), ("condition", condition), ("first_edition", ""),
                         ("price", ""), ("price_source", ""), ("price_manual", ""),
                         ("id_product", ""), ("match", "")):
        if not row.get(key):
            row[key] = default
    return row


def _price(row: dict) -> float:
    try:
        return float(str(row.get("price") or "").replace(",", "."))
    except ValueError:
        return 0.0


def effective_price(row: dict, platform: str) -> float:
    p = _price(row)
    return max(p, VINTED_MIN_PRICE) if platform == "vinted" else p


def apply_price(row: dict) -> dict:
    """Look the card up on Cardmarket and fill id_product, price, price_source and match.

    A hand-typed price (price_manual == "1") is never overwritten. When the match is ambiguous
    ("pick") or missing ("none") a product the user already chose is kept.
    """
    status, candidates = pricing.match(row.get("name", ""), row.get("set_name", ""))
    row["match"] = status
    manual = row.get("price_manual") == "1"
    chosen = None
    if status == "ok":
        chosen = candidates[0].id_product
    else:
        try:
            current = int(row.get("id_product") or 0)
        except ValueError:
            current = 0
        if current and (status == "none" or current in {c.id_product for c in candidates}):
            chosen = current
    row["id_product"] = str(chosen) if chosen else ""
    if not manual:
        priced = pricing.price_for(chosen) if chosen else None
        row["price"], row["price_source"] = (f"{priced[0]:.2f}", priced[1]) if priced else ("", "")
    return row


def state(row: dict, platform: str, done: dict) -> str:
    """review | pick version | no price | queued | listed | skipped"""
    if (row.get("check") or "").strip() == "skipped":
        return "skipped"
    if row.get("image") in done.get(platform, []):
        return "listed"
    if needs_review(row):
        return "review"
    if row.get("match") == "pick" and not row.get("id_product"):
        return "pick version"
    if _price(row) <= 0:
        return "no price"
    return "queued"


def load_done() -> dict[str, list[str]]:
    """done.json as {platform: [image, ...]}. The old format was a flat list (Vinted only)."""
    try:
        data = json.loads(DONE_FILE.read_text())
    except (OSError, ValueError):
        data = {}
    if isinstance(data, list):
        data = {"vinted": data}
    if not isinstance(data, dict):
        data = {}
    return {p: list(data.get(p) or []) for p in PLATFORMS}


def _save_done(done: dict) -> None:
    DONE_FILE.write_text(json.dumps({p: sorted(done[p]) for p in PLATFORMS}, indent=1))


def mark_done(platform: str, image: str) -> None:
    done = load_done()
    if image not in done[platform]:
        done[platform].append(image)
    _save_done(done)


def unmark_done(platform: str, image: str) -> None:
    done = load_done()
    if image in done[platform]:
        done[platform].remove(image)
        _save_done(done)
