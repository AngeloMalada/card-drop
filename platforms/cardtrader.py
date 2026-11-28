"""CardTrader lister: posts a product through the CardTrader REST API (no browser, not paced).

The API token is never printed or put in an error message.
"""
from __future__ import annotations

import re

import requests

import cards
from platforms import MaybePosted

API = "https://api.cardtrader.com/api/v2"
# Our condition names -> CardTrader's.
CONDITION_MAP = {
    "Mint": "Mint",
    "Near Mint": "Near Mint",
    "Excellent": "Slightly Played",
    "Good": "Moderately Played",
    "Light Played": "Played",
    "Played": "Heavily Played",
    "Poor": "Poor",
}
LANGUAGE_CODES = {"english": "en", "french": "fr", "german": "de", "spanish": "es", "italian": "it",
                  "portuguese": "pt", "japanese": "jp", "korean": "kr"}
# VERIFY LIVE: price is sent as an EUR float (e.g. 1.5), not cents.


def _norm(s) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s).lower()).strip()


def _values(prop: dict) -> list:
    """Allowed values of an editable property as (value, label) pairs."""
    out = []
    for v in prop.get("possible_values") or prop.get("values") or []:
        if isinstance(v, dict):
            val = v.get("value", v.get("id", v.get("name")))
            out.append((val, v.get("label", v.get("name", val))))
        else:
            out.append((v, v))
    return out


def _pick(values: list, *wanted: str):
    """Value whose value or label matches (case-insensitively) any of `wanted`; None if none does."""
    want = {_norm(w) for w in wanted}
    for val, label in values:
        if _norm(val) in want or _norm(label) in want:
            return val
    return None


def build_properties(editable: list[dict], row: dict) -> dict:
    """Map a card row onto the blueprint's editable properties; raise if a value isn't allowed."""
    props = {p.get("name") or p.get("key"): p for p in editable or []}
    out = {}
    cond = row.get("condition") or cards.DEFAULT_CONDITION
    ct_cond = CONDITION_MAP.get(cond)
    if "condition" in props:
        val = _pick(_values(props["condition"]), ct_cond) if ct_cond else None
        if val is None:
            raise RuntimeError(f"CardTrader doesn't offer condition '{cond}' for this card.")
        out["condition"] = val

    lang = row.get("language") or cards.DEFAULT_LANGUAGE
    for key, prop in props.items():
        if "language" in key:
            val = _pick(_values(prop), lang, LANGUAGE_CODES.get(lang.lower(), lang))
            if val is None:
                raise RuntimeError(f"CardTrader doesn't offer language '{lang}' for this card.")
            out[key] = val
    for key in props:
        if "first_edition" in key:
            out[key] = row.get("first_edition") == "1"
    return out


def _blueprint_blob(bp: dict) -> str:
    return _norm(" ".join(str(v) for v in (bp.get("fixed_properties") or {}).values())
                 + " " + str(bp.get("collector_number", "")))


def _never_sent(e: requests.RequestException) -> bool:
    """True when the request certainly didn't reach CardTrader (no connection could be made)."""
    if isinstance(e, requests.ConnectTimeout):
        return True
    from urllib3.exceptions import NewConnectionError
    reason = getattr(e.args[0], "reason", e.args[0]) if e.args else None
    return isinstance(e, requests.ConnectionError) and isinstance(reason, NewConnectionError)


class CardTraderLister:
    name = "cardtrader"
    paced = False

    def __init__(self):
        self.session = None
        self.game_id = None
        self._expansions = None
        self._blueprints = {}

    def _get(self, path: str, **params):
        try:
            r = self.session.get(f"{API}{path}", params=params or None, timeout=60)
        except requests.RequestException:
            raise RuntimeError("Couldn't reach CardTrader - check your connection.") from None
        if r.status_code in (401, 403):
            raise RuntimeError("CardTrader rejected the API token - check it in Settings.")
        if r.status_code >= 400:
            raise RuntimeError(f"CardTrader returned HTTP {r.status_code} for {path}.")
        try:
            return r.json()
        except ValueError:
            raise RuntimeError(f"CardTrader sent an unreadable reply for {path}.") from None

    def open(self, settings) -> None:
        token = (getattr(settings, "cardtrader_token", "") or "").strip()
        if not token:
            raise RuntimeError("Add your CardTrader API token in Settings first.")
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {token}"})
        info = self._get("/info")
        # VERIFY LIVE: where /info exposes the currency; the check is skipped if it is absent.
        cur = info.get("currency") or info.get("default_currency") or (info.get("settings") or {}).get("currency")
        if cur and str(cur).upper() != "EUR":
            raise RuntimeError(f"CardTrader account currency is {cur}; CardDrop prices are EUR")
        games = self._get("/games")
        games = games.get("array", games) if isinstance(games, dict) else games
        for g in games:
            if _norm(g.get("name", "")) in ("yu gi oh", "yugioh"):
                self.game_id = g["id"]
        if self.game_id is None:
            raise RuntimeError("Yu-Gi-Oh! wasn't found among CardTrader's games.")

    def close(self) -> None:
        if self.session:
            self.session.close()
        self.session = None

    def _expansion_for(self, row: dict):
        if self._expansions is None:
            exps = self._get("/expansions")
            exps = exps.get("array", exps) if isinstance(exps, dict) else exps
            self._expansions = [e for e in exps if e.get("game_id") == self.game_id]
        code = (row.get("set_code") or "").split("-")[0].strip().lower()
        set_name = _norm(row.get("set_name") or "")
        for e in self._expansions:
            if code and str(e.get("code", "")).lower() == code:
                return e
        for e in self._expansions:
            if set_name and _norm(e.get("name", "")) == set_name:
                return e
        return None

    def _find_blueprint(self, row: dict) -> dict:
        exp = self._expansion_for(row)
        if exp is None:
            raise RuntimeError(f"CardTrader has no expansion matching '{row.get('set_name') or row.get('set_code') or '?'}'.")
        if exp["id"] not in self._blueprints:  # cached per run
            self._blueprints[exp["id"]] = self._get("/blueprints/export", expansion_id=exp["id"])
        want, code = _norm(row["name"]), _norm(row.get("set_code") or "")
        hits = [b for b in self._blueprints[exp["id"]] if _norm(b.get("name", "")) == want]
        if len(hits) > 1 and code:  # several printings: narrow by set code if the blueprint exposes one
            hits = [b for b in hits if code in _blueprint_blob(b)] or hits
        if len(hits) > 1:
            raise RuntimeError(f"CardTrader has {len(hits)} printings of '{row['name']}' in {exp.get('name')} "
                               "and the set code doesn't tell them apart - list this one by hand.")
        if not hits:
            raise RuntimeError(f"CardTrader has no card named '{row['name']}' in {exp.get('name')}.")
        return hits[0]

    def post(self, row: dict) -> None:
        bp = self._find_blueprint(row)
        payload = {
            "blueprint_id": bp["id"],
            "price": round(cards.effective_price(row, "cardtrader"), 2),
            "quantity": 1,
            "properties": build_properties(bp.get("editable_properties"), row),
        }
        try:
            r = self.session.post(f"{API}/products", json=payload, timeout=60)
        except requests.RequestException as e:
            if _never_sent(e):
                raise RuntimeError("Couldn't reach CardTrader - check your connection.") from None
            # sent, but no (complete) answer: it may have been created
            raise MaybePosted("No answer from CardTrader after sending the listing - check your CardTrader "
                              "inventory.") from None
        if r.status_code >= 500:
            raise MaybePosted(f"CardTrader had a server error (HTTP {r.status_code}) after receiving the listing "
                              "- check your CardTrader inventory.")
        if r.status_code >= 400:
            raise RuntimeError(f"CardTrader refused the listing (HTTP {r.status_code}): {r.text[:200]}")
