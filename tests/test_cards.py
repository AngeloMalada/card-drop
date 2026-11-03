import csv
import json

import pytest

import cards
import paths
import pricing
import vinted_lister as v
from pricing import Candidate


@pytest.fixture
def done_file(tmp_path, monkeypatch):
    f = tmp_path / "done.json"
    monkeypatch.setattr(cards, "DONE_FILE", f)
    return f


def row(**kw):
    base = {"image": "a.jpg", "name": "Pot of Greed", "check": "ok", "confidence": "100",
            "price": "1.50", "match": "ok", "id_product": "7"}
    base.update(kw)
    return base


def test_state_order():
    done = {"vinted": ["listed.jpg"]}
    assert cards.state(row(check="skipped", image="listed.jpg"), "vinted", done) == "skipped"
    assert cards.state(row(image="listed.jpg", check="CHECK"), "vinted", done) == "listed"
    assert cards.state(row(image="listed.jpg"), "cardmarket", done) == "queued"
    assert cards.state(row(check="CHECK", match="pick", id_product="", price=""), "vinted", done) == "review"
    assert cards.state(row(match="pick", id_product="", price=""), "vinted", done) == "pick version"
    assert cards.state(row(price=""), "vinted", done) == "no price"
    assert cards.state(row(price="0"), "vinted", done) == "no price"
    assert cards.state(row(), "vinted", done) == "queued"


def test_vinted_floor():
    r = row(price="0.12")
    assert cards.effective_price(r, "vinted") == 1.0
    assert cards.effective_price(r, "cardmarket") == 0.12


def test_done_migrates_flat_list(done_file):
    done_file.write_text(json.dumps(["a.jpg", "b.jpg"]))
    assert cards.load_done() == {"vinted": ["a.jpg", "b.jpg"], "cardmarket": [], "cardtrader": []}
    cards.mark_done("cardtrader", "a.jpg")
    assert json.loads(done_file.read_text())["vinted"] == ["a.jpg", "b.jpg"]
    assert cards.load_done()["cardtrader"] == ["a.jpg"]
    cards.unmark_done("vinted", "a.jpg")
    assert cards.load_done()["vinted"] == ["b.jpg"]


def fake_pricing(monkeypatch, status, cands, prices):
    monkeypatch.setattr(pricing, "match", lambda n, s: (status, cands))
    monkeypatch.setattr(pricing, "price_for", lambda i: prices.get(i))


def test_apply_price_ok(monkeypatch):
    fake_pricing(monkeypatch, "ok", [Candidate(7, "LOB", 2.5, "7-day avg")], {7: (2.5, "7-day avg")})
    r = cards.apply_price({"name": "x", "set_name": "y"})
    assert (r["match"], r["id_product"], r["price"], r["price_source"]) == ("ok", "7", "2.50", "7-day avg")


def test_manual_price_kept(monkeypatch):
    fake_pricing(monkeypatch, "ok", [Candidate(7, "LOB", 2.5, "7-day avg")], {7: (2.5, "7-day avg")})
    r = cards.apply_price({"name": "x", "price": "9.99", "price_manual": "1"})
    assert r["price"] == "9.99" and r["id_product"] == "7"


def test_pick_keeps_user_choice_only_if_candidate(monkeypatch):
    cands = [Candidate(1, "A", 1.0, "1-day avg"), Candidate(2, "B", 2.0, "1-day avg")]
    fake_pricing(monkeypatch, "pick", cands, {1: (1.0, "1-day avg"), 2: (2.0, "1-day avg")})
    r = cards.apply_price({"name": "x", "id_product": "2"})
    assert (r["id_product"], r["price"], r["match"]) == ("2", "2.00", "pick")
    r = cards.apply_price({"name": "x", "id_product": "99", "price": "5.00"})
    assert (r["id_product"], r["price"]) == ("", "")


def test_none_keeps_any_choice_and_no_data_gives_empty_price(monkeypatch):
    fake_pricing(monkeypatch, "none", [], {5: (3.0, "30-day avg")})
    r = cards.apply_price({"name": "x", "id_product": "5"})
    assert (r["id_product"], r["price"]) == ("5", "3.00")
    r = cards.apply_price({"name": "x"})
    assert (r["id_product"], r["price"], r["match"]) == ("", "", "none")
    fake_pricing(monkeypatch, "ok", [Candidate(8, "L", None, "")], {})
    assert cards.apply_price({"name": "x"})["price"] == ""


def test_old_csv_rows_get_defaults(tmp_path, monkeypatch):
    f = tmp_path / "names.csv"
    monkeypatch.setattr(v, "NAMES_CSV", f)
    with f.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["image", "name", "set_name", "set_code", "check", "confidence"])
        w.writerow(["a.jpg", "Pot of Greed", "LOB", "LOB-119", "verified", "100"])
    r = v.read_csv()[0]
    assert r["language"] == "English" and r["condition"] == "Near Mint"
    assert r["price"] == "" and r["first_edition"] == ""
    assert "price_manual" in v.CSV_FIELDS and "match" in v.CSV_FIELDS


def test_migrates_old_appdata(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    old = tmp_path / "YugiohVintedLister"
    old.mkdir()
    (old / "names.csv").write_text("x")
    paths._migrate()
    assert (tmp_path / "CardDrop" / "names.csv").read_text() == "x"
    assert not old.exists()
    (tmp_path / "YugiohVintedLister").mkdir()  # new dir exists now: leave the old one alone
    paths._migrate()
    assert (tmp_path / "YugiohVintedLister").exists()
