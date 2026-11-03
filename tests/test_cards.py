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
    assert cards.load_done() == {"vinted": ["a.jpg", "b.jpg"], "cardmarket": [], "cardtrader": [],
                                 "check:vinted": [], "check:cardmarket": [], "check:cardtrader": []}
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
    assert paths._migrate() == tmp_path / "CardDrop"
    assert (tmp_path / "CardDrop" / "names.csv").read_text() == "x"
    assert not old.exists()
    (tmp_path / "YugiohVintedLister").mkdir()  # new dir exists now: leave the old one alone
    paths._migrate()
    assert (tmp_path / "YugiohVintedLister").exists()


# -- maybe-posted cards ("check listing") ------------------------------------------
def test_check_listing_state_is_per_platform():
    done = {"check:vinted": ["a.jpg"]}
    assert cards.state(row(), "vinted", done) == "check listing"
    assert cards.state(row(), "cardtrader", done) == "queued"
    assert cards.state(row(check="skipped"), "vinted", done) == "skipped"


def test_mark_check_and_mark_done_clears_it(done_file):
    cards.mark_check("vinted", "a.jpg")
    assert cards.load_done()["check:vinted"] == ["a.jpg"]
    cards.mark_done("vinted", "a.jpg")
    done = cards.load_done()
    assert done["vinted"] == ["a.jpg"] and done["check:vinted"] == []
    cards.mark_check("cardmarket", "b.jpg")
    cards.unmark_check("cardmarket", "b.jpg")
    assert cards.load_done()["check:cardmarket"] == []


# -- done.json safety -------------------------------------------------------------
def test_missing_done_file_is_empty_history(done_file):
    assert cards.load_done()["vinted"] == []


@pytest.mark.parametrize("text", ["{\"vinted\": [\"a.jpg\"", "", "\"oops\"", "{\"vinted\": \"a.jpg\"}"])
def test_damaged_done_file_raises(done_file, text):
    done_file.write_text(text)
    with pytest.raises(cards.DoneFileError, match="History file is damaged") as e:
        cards.load_done()
    assert str(done_file) in str(e.value)
    with pytest.raises(cards.DoneFileError):
        cards.mark_done("vinted", "b.jpg")  # never overwrites the damaged file with an empty history
    assert done_file.read_text() == text


def test_save_is_atomic_and_keeps_backup(done_file):
    cards.mark_done("vinted", "a.jpg")
    assert not done_file.with_name("done.json.bak").exists()  # nothing to back up yet
    first = done_file.read_text()
    cards.mark_done("vinted", "b.jpg")
    assert done_file.with_name("done.json.bak").read_text() == first
    assert cards.load_done()["vinted"] == ["a.jpg", "b.jpg"]
    assert not done_file.with_name("done.json.tmp").exists()
    done_file.write_text("garbage")
    with pytest.raises(cards.DoneFileError, match="done.json.bak"):  # points at the last good copy
        cards.load_done()


def test_concurrent_marks_are_not_lost(done_file):
    import threading
    images = [f"{i}.jpg" for i in range(40)]
    threads = [threading.Thread(target=cards.mark_done, args=("vinted", img)) for img in images]
    threads += [threading.Thread(target=cards.mark_check, args=("cardmarket", img)) for img in images]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    done = cards.load_done()
    assert sorted(done["vinted"]) == sorted(images) and sorted(done["check:cardmarket"]) == sorted(images)


# -- Cardmarket needs a product -------------------------------------------------------
def test_cardmarket_without_product_is_not_queued():
    typed = row(match="none", id_product="", price="2.00", price_manual="1")
    assert cards.state(typed, "cardmarket", {}) == "no product"
    assert cards.state(typed, "vinted", {}) == "queued"
    assert cards.state(typed, "cardtrader", {}) == "queued"  # CardTrader finds the card by name and set
    assert cards.state(row(match="pick", id_product="", price="2.00"), "cardmarket", {}) == "pick version"


@pytest.mark.parametrize("price", ["nan", "inf", "-inf", "NaN"])
def test_non_finite_price_is_no_price(price):
    assert cards._price(row(price=price)) == 0.0
    assert cards.state(row(price=price), "vinted", {}) == "no price"
    assert cards.effective_price(row(price=price), "cardmarket") == 0.0


def test_migration_failure_keeps_old_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(paths, "MIGRATION_NOTICE", "")
    old = tmp_path / "YugiohVintedLister"
    old.mkdir()
    (old / "names.csv").write_text("x")

    def locked(src, dst):
        raise PermissionError(32, "The process cannot access the file")
    monkeypatch.setattr(paths.os, "rename", locked)
    assert paths._migrate() == old
    assert (old / "names.csv").read_text() == "x" and not (tmp_path / "CardDrop").exists()
    assert paths.MIGRATION_NOTICE.startswith("Couldn't move your data to CardDrop folder:")
    assert paths.MIGRATION_NOTICE.endswith("using the old folder")
