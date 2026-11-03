import json
from datetime import date, datetime, timedelta

import pytest

import pricing

TODAY = date(2026, 11, 3)
NOW = datetime(2026, 11, 3, 12, 0)
YESTERDAY = TODAY - timedelta(days=1)


class FakeResponse:
    def __init__(self, payload):
        self.content = json.dumps(payload).encode()

    def raise_for_status(self):
        pass


def make_fetch(fail_on=None):
    calls = []

    def fetch(url, timeout=None):
        calls.append(url)
        if fail_on is not None and len(calls) == fail_on:
            raise OSError("network down")
        if "price_guide" in url:
            return FakeResponse({"priceGuides": [{"idProduct": 1, "avg1": 0.5}]})
        if "singles" in url:
            return FakeResponse({"products": [{"idProduct": 1, "name": "New", "idExpansion": 7}]})
        return FakeResponse({"products": [{"idProduct": 9, "name": "Booster", "idExpansion": 7}]})

    fetch.calls = calls
    return fetch


@pytest.fixture
def price_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(pricing, "PRICE_DIR", tmp_path)
    monkeypatch.setattr(pricing, "DATA_DATE", None)
    monkeypatch.setattr(pricing, "_loaded_date", None)
    return tmp_path


def seed(price_dir, day):
    for name in pricing.FILES:
        key = "priceGuides" if name == "price_guide.json" else "products"
        (price_dir / name).write_text(json.dumps({key: [{"idProduct": 1, "old": True}]}))
    (price_dir / pricing.STAMP).write_text(day.isoformat())


def test_fresh_today_skips_download(price_dir):
    seed(price_dir, TODAY)
    fetch = make_fetch()
    assert pricing.ensure_fresh(NOW, fetch) == TODAY
    assert fetch.calls == []


def test_stale_redownloads_and_deletes_old(price_dir):
    seed(price_dir, YESTERDAY)
    fetch = make_fetch()
    assert pricing.ensure_fresh(NOW, fetch) == TODAY
    assert len(fetch.calls) == 3
    assert (price_dir / pricing.STAMP).read_text() == TODAY.isoformat()
    assert json.loads((price_dir / "singles.json").read_text())["products"][0]["name"] == "New"
    assert not list(price_dir.glob("*.part"))
    assert pricing.price_for(1) == (0.5, "1-day avg")


def test_failed_download_keeps_old(price_dir):
    seed(price_dir, YESTERDAY)
    before = {n: (price_dir / n).read_bytes() for n in pricing.FILES}
    assert pricing.ensure_fresh(NOW, make_fetch(fail_on=2)) == YESTERDAY
    assert {n: (price_dir / n).read_bytes() for n in pricing.FILES} == before
    assert (price_dir / pricing.STAMP).read_text() == YESTERDAY.isoformat()
    assert not list(price_dir.glob("*.part"))


def test_no_data_means_no_price(price_dir):
    assert pricing.ensure_fresh(NOW, make_fetch(fail_on=1)) is None
    assert pricing.price_for(1) is None


def test_price_fallback_order(price_dir, monkeypatch):
    entries = [
        {"idProduct": 1, "avg1": 0.15},
        {"idProduct": 2, "avg1": None, "avg7": 0.2},
        {"idProduct": 3, "avg1": 0, "avg7": None, "avg30": 0.3},
        {"idProduct": 4, "low": 0.02},
        {"idProduct": 5, "avg1": None, "avg7": None, "avg30": None, "low": None},
    ]
    (price_dir / "price_guide.json").write_text(json.dumps({"priceGuides": entries}))
    (price_dir / "singles.json").write_text(json.dumps({"products": []}))
    (price_dir / "nonsingles.json").write_text(json.dumps({"products": []}))
    monkeypatch.setattr(pricing, "DATA_DATE", TODAY)
    assert pricing.price_for(1) == (0.15, "1-day avg")
    assert pricing.price_for(2) == (0.2, "7-day avg")
    assert pricing.price_for(3) == (0.3, "30-day avg")
    assert pricing.price_for(4) == (0.02, "lowest listing")
    assert pricing.price_for(5) is None
    assert pricing.price_for(99) is None
