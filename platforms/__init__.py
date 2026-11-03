"""Platform listers. Each Lister has open(settings), post(row), close() and a `paced` flag."""
from __future__ import annotations

PLATFORMS = ["vinted", "cardmarket", "cardtrader"]


def get(name: str):
    """Return a fresh Lister for `name` (imports lazily so e.g. Playwright isn't needed for CardTrader)."""
    if name == "vinted":
        from platforms.vinted import VintedLister
        return VintedLister()
    if name == "cardmarket":
        from platforms.cardmarket import CardmarketLister
        return CardmarketLister()
    if name == "cardtrader":
        from platforms.cardtrader import CardTraderLister
        return CardTraderLister()
    raise ValueError(f"Unknown platform: {name!r}")
