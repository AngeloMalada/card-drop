import json
from datetime import date

import pytest

import pricing

TODAY = date(2026, 11, 3)

SINGLES = [
    {"idProduct": 101, "name": "Pot of Greed", "idExpansion": 6159},
    {"idProduct": 201, "name": "Pot of Greed", "idExpansion": 1371},
    {"idProduct": 202, "name": "Pot of Greed", "idExpansion": 1371},
    {"idProduct": 301, "name": "Pot of Greed", "idExpansion": 5000},
    {"idProduct": 401, "name": '""A"" Cell Breeding Device', "idExpansion": 1371},
]
NONSINGLES = [
    {"idProduct": 1, "name": "2025 Mega Pack Booster", "idExpansion": 6159},
    {"idProduct": 2, "name": "2025 Mega-Pack Bundle", "idExpansion": 6159},
    {"idProduct": 3, "name": "Battle Pack: Epic Dawn Booster", "idExpansion": 1371},
    {"idProduct": 4, "name": "BP01: Sealed Play Battle Kit", "idExpansion": 1371},
    {"idProduct": 5, "name": "Legend of Blue Eyes Booster Box", "idExpansion": 5000},
]
PRICES = [
    {"idProduct": 101, "avg1": 0.1},
    {"idProduct": 201, "avg7": 0.5},
    {"idProduct": 202, "avg1": 2.0},
]


@pytest.fixture
def data(price_dir, monkeypatch):
    (price_dir / "price_guide.json").write_text(json.dumps({"priceGuides": PRICES}))
    (price_dir / "singles.json").write_text(json.dumps({"products": SINGLES}))
    (price_dir / "nonsingles.json").write_text(json.dumps({"products": NONSINGLES}))
    monkeypatch.setattr(pricing, "DATA_DATE", TODAY)


def test_expansion_name_strips_product_suffix(data):
    names = pricing.expansion_names()
    assert names[6159] == "2025 Mega Pack"
    assert names[1371] == "Battle Pack: Epic Dawn"
    assert names[5000] == "Legend of Blue Eyes"


def test_match_single_product(data):
    status, cands = pricing.match("Pot of Greed", "2025 Mega-Pack Tin")
    assert status == "ok"
    assert cands == [pricing.Candidate(101, "2025 Mega Pack", 0.1, "1-day avg")]


def test_match_two_rarities_is_pick(data):
    status, cands = pricing.match("Pot of Greed", "Battle Pack: Epic Dawn")
    assert status == "pick"
    assert [(c.id_product, c.price, c.source) for c in cands] == [
        (201, 0.5, "7-day avg"),
        (202, 2.0, "1-day avg"),
    ]


def test_match_unknown_set_lists_all_printings(data):
    status, cands = pricing.match("Pot of Greed", "Totally Unknown Set")
    assert status == "none"
    assert sorted(c.id_product for c in cands) == [101, 201, 202, 301]
    assert [c.expansion for c in cands] == sorted(c.expansion for c in cands)
    unpriced = next(c for c in cands if c.id_product == 301)
    assert (unpriced.price, unpriced.source) == (None, "")


def test_match_normalises_quotes(data):
    status, cands = pricing.match('"A" Cell Breeding Device', "Battle Pack: Epic Dawn")
    assert status == "ok"
    assert cands[0].id_product == 401


def test_match_without_data_is_none(price_dir):
    assert pricing.match("Pot of Greed", "Anything") == ("none", [])


def test_match_tied_expansions_is_pick(price_dir, monkeypatch):
    singles = [
        {"idProduct": 11, "name": "Dark Magician", "idExpansion": 1},
        {"idProduct": 12, "name": "Dark Magician", "idExpansion": 2},
    ]
    nonsingles = [
        {"idProduct": 1, "name": "Starter Deck: Kaiba Card Pack", "idExpansion": 1},
        {"idProduct": 2, "name": "Starter Deck: Yugi Card Pack", "idExpansion": 2},
    ]
    (price_dir / "price_guide.json").write_text(json.dumps({"priceGuides": []}))
    (price_dir / "singles.json").write_text(json.dumps({"products": singles}))
    (price_dir / "nonsingles.json").write_text(json.dumps({"products": nonsingles}))
    monkeypatch.setattr(pricing, "DATA_DATE", TODAY)
    status, cands = pricing.match("Dark Magician", "Starter Deck")
    assert status == "pick"
    assert [(c.id_product, c.expansion) for c in cands] == [
        (11, "Starter Deck: Kaiba"),
        (12, "Starter Deck: Yugi"),
    ]
