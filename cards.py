"""Card records: price rules, per-platform state and listing history.

Kept free of browser/OCR imports (and of vinted_lister) so any module can use it.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import threading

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
        value = float(str(row.get("price") or "").replace(",", "."))
    except ValueError:
        return 0.0
    return value if math.isfinite(value) else 0.0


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


def check_key(platform: str) -> str:
    """done.json key of the cards that may already be live on `platform` (the lister failed after submitting)."""
    return f"check:{platform}"


def state(row: dict, platform: str, done: dict) -> str:
    """review | pick version | no product | no price | queued | listed | check listing | skipped"""
    if (row.get("check") or "").strip() == "skipped":
        return "skipped"
    if row.get("image") in done.get(platform, []):
        return "listed"
    if row.get("image") in done.get(check_key(platform), []):
        return "check listing"
    if needs_review(row):
        return "review"
    if row.get("match") == "pick" and not row.get("id_product"):
        return "pick version"
    if platform == "cardmarket" and not row.get("id_product"):
        return "no product"  # Cardmarket listings are made on a product page: a price alone isn't enough
    if _price(row) <= 0:
        return "no price"
    return "queued"


class DoneFileError(RuntimeError):
    """done.json exists but can't be read: refuse to post rather than forget what is already listed."""


_DONE_KEYS = PLATFORMS + tuple(check_key(p) for p in PLATFORMS)
# done.json is changed by the engine thread and by the app's tile actions.
_DONE_LOCK = threading.RLock()


def _backup_file():
    return DONE_FILE.with_name(DONE_FILE.name + ".bak")


def _damaged(detail) -> DoneFileError:
    bak = _backup_file()
    hint = f" (the last good copy is {bak})" if bak.exists() else ""
    return DoneFileError(f"History file is damaged — see {DONE_FILE}{hint}: {detail}")


def load_done() -> dict[str, list[str]]:
    """done.json as {platform: [image, ...], "check:<platform>": [image, ...]}.

    The old format was a flat list (Vinted only). A missing file is an empty history; a file that can't
    be read raises DoneFileError (an empty history would re-post everything).
    """
    with _DONE_LOCK:
        try:
            text = DONE_FILE.read_text(encoding="utf-8")
        except FileNotFoundError:
            text = None
        except OSError as e:
            raise _damaged(e) from None
    if text is None:
        data = {}
    else:
        try:
            data = json.loads(text)
        except ValueError as e:
            raise _damaged(e) from None
    if isinstance(data, list):
        data = {"vinted": data}
    if not isinstance(data, dict) or not all(isinstance(data.get(k) or [], list) for k in _DONE_KEYS):
        raise _damaged("unexpected contents")
    return {k: list(data.get(k) or []) for k in _DONE_KEYS}


def _save_done(done: dict) -> None:
    """Write via a temp file + os.replace (never a half-written done.json); keep the previous one as .bak."""
    tmp = DONE_FILE.with_name(DONE_FILE.name + ".tmp")
    tmp.write_text(json.dumps({k: sorted(done[k]) for k in _DONE_KEYS}, indent=1), encoding="utf-8")
    if DONE_FILE.exists():
        shutil.copy2(DONE_FILE, _backup_file())  # only reached after load_done read it successfully
    os.replace(tmp, DONE_FILE)


def _change(key: str, image: str, add: bool, also_remove: str | None = None) -> None:
    with _DONE_LOCK:
        done = load_done()
        before = {k: list(v) for k, v in done.items()}
        if add and image not in done[key]:
            done[key].append(image)
        if not add and image in done[key]:
            done[key].remove(image)
        if also_remove and image in done[also_remove]:
            done[also_remove].remove(image)
        if done != before or not DONE_FILE.exists():
            _save_done(done)


def mark_done(platform: str, image: str) -> None:
    """Listed on `platform` (also clears a "check listing" mark)."""
    _change(platform, image, add=True, also_remove=check_key(platform))


def unmark_done(platform: str, image: str) -> None:
    _change(platform, image, add=False)


def mark_check(platform: str, image: str) -> None:
    """The lister failed after submitting: the card may be live. It isn't queued again until you decide."""
    _change(check_key(platform), image, add=True)


def unmark_check(platform: str, image: str) -> None:
    _change(check_key(platform), image, add=False)
