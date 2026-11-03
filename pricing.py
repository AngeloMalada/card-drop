"""Daily Cardmarket price data: download at most once per local day, look up prices by idProduct."""
import json
import os
from datetime import date, datetime

import requests

from paths import PRICE_DIR

_BASE = "https://downloads.s3.cardmarket.com/productCatalog"
FILES = {
    "price_guide.json": f"{_BASE}/priceGuide/price_guide_3.json",
    "singles.json": f"{_BASE}/productList/products_singles_3.json",
    "nonsingles.json": f"{_BASE}/productList/products_nonsingles_3.json",
}
STAMP = "downloaded.txt"
TIMEOUT = 120

# (key, label) in order of preference; null or <= 0 counts as missing.
PRICE_SOURCES = (
    ("avg1", "1-day avg"),
    ("avg7", "7-day avg"),
    ("avg30", "30-day avg"),
    ("low", "lowest listing"),
)

DATA_DATE: date | None = None

_loaded_date: date | None = None
_prices: dict[int, dict] = {}
_singles: list[dict] = []
_nonsingles: list[dict] = []


def _read_stamp() -> date | None:
    try:
        return date.fromisoformat((PRICE_DIR / STAMP).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def _have_files() -> bool:
    return all((PRICE_DIR / name).is_file() for name in FILES)


def _download(fetch) -> None:
    """Fetch all files to .part names; swap them in only if every download succeeded."""
    PRICE_DIR.mkdir(parents=True, exist_ok=True)
    parts = {name: PRICE_DIR / (name + ".part") for name in FILES}
    try:
        for name, url in FILES.items():
            resp = fetch(url, timeout=TIMEOUT)
            resp.raise_for_status()
            parts[name].write_bytes(resp.content)
    except BaseException:
        for part in parts.values():
            part.unlink(missing_ok=True)
        raise
    for name, part in parts.items():
        os.replace(part, PRICE_DIR / name)


def ensure_fresh(now: datetime | None = None, fetch=requests.get) -> date | None:
    """Make sure today's files are on disk. Returns the date of the data in use, or None if there is none.

    A failed download keeps the previous files (so prices from an older date are still usable).
    """
    global DATA_DATE, _loaded_date
    today = (now or datetime.now()).date()
    stamp = _read_stamp()
    if stamp == today and _have_files():
        DATA_DATE = stamp
        return DATA_DATE
    try:
        _download(fetch)
        _loaded_date = None
        (PRICE_DIR / STAMP).write_text(today.isoformat(), encoding="utf-8")
        DATA_DATE = today
    except Exception:
        DATA_DATE = stamp if stamp and _have_files() else None
    return DATA_DATE


def _load_json(name: str, key: str) -> list[dict]:
    with open(PRICE_DIR / name, encoding="utf-8") as f:
        return json.load(f).get(key) or []


def _ensure_loaded() -> bool:
    """Load the files for DATA_DATE once. Returns False when there is no data."""
    global _loaded_date, _prices, _singles, _nonsingles
    if DATA_DATE is None:
        return False
    if _loaded_date != DATA_DATE:
        _prices = {e["idProduct"]: e for e in _load_json("price_guide.json", "priceGuides")}
        _singles = _load_json("singles.json", "products")
        _nonsingles = _load_json("nonsingles.json", "products")
        _loaded_date = DATA_DATE
    return True


def _singles_list() -> list[dict]:
    return _singles if _ensure_loaded() else []


def _nonsingles_list() -> list[dict]:
    return _nonsingles if _ensure_loaded() else []


def price_for(id_product: int) -> tuple[float, str] | None:
    """Suggested EUR price and its source label, or None if the product has no usable price."""
    if not _ensure_loaded():
        return None
    entry = _prices.get(id_product)
    if not entry:
        return None
    for key, label in PRICE_SOURCES:
        value = entry.get(key)
        if value is not None and value > 0:
            return float(value), label
    return None
