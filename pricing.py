"""Daily Cardmarket price data: download at most once per local day, look up prices by idProduct."""
import json
import os
import re
from dataclasses import dataclass
from datetime import date, datetime

import requests
from rapidfuzz import fuzz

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
_by_name: dict[str, list[dict]] | None = None
_expansions: dict[int, str] | None = None

EXPANSION_SUFFIXES = (" Booster Box", " Booster", " Card Pack", " Bundle", " Display", " (non-sealed)")
EXPANSION_MATCH_THRESHOLD = 85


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
        (PRICE_DIR / STAMP).write_text(today.isoformat(), encoding="utf-8")
        # DATA_DATE first: a reader in between then reloads the new files instead of keeping the old ones.
        DATA_DATE = today
        _loaded_date = None
    except Exception:
        DATA_DATE = stamp if stamp and _have_files() else None
    return DATA_DATE


def _load_json(name: str, key: str) -> list[dict]:
    with open(PRICE_DIR / name, encoding="utf-8") as f:
        return json.load(f).get(key) or []


def _ensure_loaded() -> bool:
    """Load the files for DATA_DATE once. Returns False when there is no data."""
    global _loaded_date, _prices, _singles, _nonsingles, _by_name, _expansions
    if DATA_DATE is None:
        return False
    if _loaded_date != DATA_DATE:
        _prices = {e["idProduct"]: e for e in _load_json("price_guide.json", "priceGuides")}
        _singles = _load_json("singles.json", "products")
        _nonsingles = _load_json("nonsingles.json", "products")
        _by_name = _expansions = None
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


@dataclass
class Candidate:
    id_product: int
    expansion: str
    price: float | None
    source: str


def _norm(text: str) -> str:
    text = text.casefold().replace('""', '"')
    text = re.sub("[‐–—]", "-", text)
    return " ".join(text.split())


def _norm_expansion(text: str) -> str:
    """Looser than _norm: punctuation becomes spaces, so 'Mega-Pack' lines up with 'Mega Pack'."""
    return " ".join(re.sub(r"[\W_]+", " ", _norm(text)).split())


def _strip_suffix(name: str) -> str:
    for suffix in EXPANSION_SUFFIXES:
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


def expansion_names() -> dict[int, str]:
    """idExpansion -> name. Cardmarket only names expansions through their sealed products,
    so take the shortest sealed product name left after stripping the product-type suffix."""
    global _expansions
    if not _ensure_loaded():
        return {}
    if _expansions is None:
        best: dict[int, str] = {}
        for product in _nonsingles:
            name = _strip_suffix(product["name"])
            current = best.get(product["idExpansion"])
            if current is None or (len(name), name) < (len(current), current):
                best[product["idExpansion"]] = name
        _expansions = best
    return _expansions


def _singles_by_name() -> dict[str, list[dict]]:
    global _by_name
    if not _ensure_loaded():
        return {}
    if _by_name is None:
        index: dict[str, list[dict]] = {}
        for product in _singles:
            index.setdefault(_norm(product["name"]), []).append(product)
        _by_name = index
    return _by_name


def _candidate(product: dict, names: dict[int, str]) -> Candidate:
    priced = price_for(product["idProduct"])
    price, source = priced if priced else (None, "")
    return Candidate(product["idProduct"], names.get(product["idExpansion"], ""), price, source)


def match(name: str, set_name: str) -> tuple[str, list[Candidate]]:
    """Find Cardmarket products for a card printed in a set.

    "ok": exactly one product; "pick": several products in the matched expansion;
    "none": no expansion matched (or no data) - candidates are every printing of the card
    sorted by expansion name, as a searchable fallback.
    """
    products = _singles_by_name().get(_norm(name), [])
    names = expansion_names()
    target = _norm_expansion(set_name)
    best_score = 0.0
    best_expansions: list[int] = []
    for exp_id in sorted({p["idExpansion"] for p in products}):
        exp_name = names.get(exp_id)
        if not exp_name or not target:
            continue
        score = fuzz.token_set_ratio(target, _norm_expansion(exp_name))
        if score < EXPANSION_MATCH_THRESHOLD or score < best_score:
            continue
        if score > best_score:
            best_score, best_expansions = score, []
        best_expansions.append(exp_id)
    if best_expansions:
        # Tied expansions are ambiguous: return all of them so the user picks.
        in_set = sorted((p for p in products if p["idExpansion"] in best_expansions), key=lambda p: p["idProduct"])
        candidates = [_candidate(p, names) for p in in_set]
        return ("ok" if len(candidates) == 1 else "pick"), candidates
    everything = sorted(products, key=lambda p: (names.get(p["idExpansion"], ""), p["idProduct"]))
    return "none", [_candidate(p, names) for p in everything]
