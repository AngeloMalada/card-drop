"""Api layer of the desktop app (no window, no background threads)."""
import json
from pathlib import Path
import uuid
from datetime import date, datetime

import pytest

import app
import cards
import paths
import pricing
import vinted_lister as v
from pricing import Candidate

PRICES = {7: (2.5, "7-day avg"), 8: (0.12, "1-day avg"), 9: (4.0, "30-day avg")}


@pytest.fixture
def env(tmp_path, monkeypatch):
    folder = tmp_path / "cards"
    folder.mkdir()
    monkeypatch.setattr(paths, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(paths, "DEFAULT_CARDS", folder)
    monkeypatch.setattr(v, "NAMES_CSV", tmp_path / "names.csv")
    monkeypatch.setattr(cards, "DONE_FILE", tmp_path / "done.json")
    monkeypatch.setattr(pricing, "DATA_DATE", date(2026, 11, 3))
    monkeypatch.setattr(pricing, "price_for", lambda i: PRICES.get(i))

    def match(name, set_name):
        if name == "Pot of Greed":
            return "pick", [Candidate(8, "Epic Dawn", 0.12, "1-day avg"), Candidate(9, "Epic Dawn", 4.0, "30-day avg")]
        if name == "Unknown":
            return "none", []
        return "ok", [Candidate(7, "LOB", 2.5, "7-day avg")]
    monkeypatch.setattr(pricing, "match", match)

    def add(file, name="Dark Magician", **kw):
        img = folder / file
        img.write_bytes(b"x")
        row = cards.with_defaults({"image": str(img.resolve()), "name": name, "set_name": "Set", "set_code": "S-1",
                                   "check": "ok", "confidence": "100", **kw})
        rows = v.read_csv() if v.NAMES_CSV.exists() else []
        v.write_csv(rows + [cards.apply_price(row)])
        return row["image"]

    def make(**settings):
        if settings:
            paths.SETTINGS.write_text(json.dumps(settings), encoding="utf-8")
        log = app.Log()
        return app.Api(log, background=False), log

    def row(image):
        return next(r for r in v.read_csv() if r["image"] == image)

    return type("Env", (), {"add": staticmethod(add), "make": staticmethod(make), "row": staticmethod(row),
                            "folder": folder})


def card(api, image):
    return next(c for c in api.get_state()["cards"] if c["id"] == image)


def logged(log):
    return [line for _, _, line in log.since(0)]


def test_set_price_is_manual_and_survives_apply_price(env):
    api, _ = env.make()
    img = env.add("a.jpg")
    assert api.set_price(img, "3,40") == ""
    r = env.row(img)
    assert (r["price"], r["price_manual"], r["price_source"]) == ("3.40", "1", "manual")
    cards.apply_price(r)
    assert r["price"] == "3.40"
    api.save_card(img, "Dark Magician", "Set", "S-1")  # re-runs apply_price
    assert env.row(img)["price"] == "3.40"


def test_set_price_rejects_garbage(env):
    api, _ = env.make()
    img = env.add("a.jpg")
    assert api.set_price(img, "abc")
    assert api.set_price(img, "-1")
    assert env.row(img)["price"] == "2.50"


def test_clearing_price_re_suggests(env):
    api, _ = env.make()
    img = env.add("a.jpg")
    api.set_price(img, "9")
    assert api.set_price(img, "") == ""
    r = env.row(img)
    assert (r["price"], r["price_manual"], r["price_source"]) == ("2.50", "", "7-day avg")


def test_pick_product_prices_from_product(env):
    api, _ = env.make()
    img = env.add("a.jpg", name="Pot of Greed")
    c = card(api, img)
    assert c["state"] == "pick version"
    assert [x["id_product"] for x in c["candidates"]] == [8, 9]
    assert api.pick_product(img, 9) == ""
    r = env.row(img)
    assert (r["id_product"], r["price"], r["price_source"]) == ("9", "4.00", "30-day avg")
    assert card(api, img)["state"] == "queued"


def test_pick_product_keeps_manual_price(env):
    api, _ = env.make()
    img = env.add("a.jpg", name="Pot of Greed")
    api.set_price(img, "1.10")
    api.pick_product(img, 9)
    r = env.row(img)
    assert (r["id_product"], r["price"]) == ("9", "1.10")


def test_set_details(env):
    api, _ = env.make()
    img = env.add("a.jpg")
    assert api.set_details(img, "German", "Played", True) == ""
    r = env.row(img)
    assert (r["language"], r["condition"], r["first_edition"]) == ("German", "Played", "1")
    assert api.set_details(img, "Klingon", "Played", False)


def test_save_card_rematches_on_name_change(env):
    api, _ = env.make()
    img = env.add("a.jpg", name="Pot of Greed")
    api.pick_product(img, 8)
    api.save_card(img, "Dark Magician", "Set", "S-1")
    r = env.row(img)
    assert (r["id_product"], r["price"], r["match"]) == ("7", "2.50", "ok")


def test_load_settings_resets_non_euro_site_and_stale_condition(env):
    api, log = env.make(site="https://www.vinted.pl", condition="New without tags", price="2", delay=20)
    s = api.get_state()["settings"]
    assert s["site"] == "https://www.vinted.hr"
    assert s["condition"] == "Near Mint"
    assert s["delay"] == 20
    assert "price" not in s
    assert "Vinted vinted.pl doesn't use euros - switched to vinted.hr" in logged(log)
    saved = json.loads(paths.SETTINGS.read_text(encoding="utf-8"))
    assert saved["site"] == "https://www.vinted.hr" and "price" not in saved


def test_load_settings_keeps_euro_site(env):
    api, log = env.make(site="https://www.vinted.de", condition="Excellent")
    s = api.get_state()["settings"]
    assert (s["site"], s["condition"]) == ("https://www.vinted.de", "Excellent")
    assert not logged(log)


def test_token_never_returned(env):
    api, log = env.make()
    secret = uuid.uuid4().hex  # random per run - no credential-like literal in the source
    out = api.save_settings({"platform": "cardtrader", "cardtrader_token": secret})
    assert secret not in json.dumps(out)
    st = api.get_state()
    assert secret not in json.dumps(st) and secret not in json.dumps(api.get_options())
    assert st["settings"]["cardtrader_token_set"] is True
    assert api._settings.cardtrader_token == secret
    api.save_settings({"cardtrader_token": ""})  # empty field = keep the saved token
    assert api._settings.cardtrader_token == secret
    assert secret not in " ".join(logged(log))


def test_save_settings_validates_and_acks(env):
    api, _ = env.make()
    api.save_settings({"platform": "ebay", "site": "https://www.vinted.co.uk", "language": "Japanese"})
    s = api.get_state()["settings"]
    assert (s["platform"], s["site"], s["language"]) == ("vinted", "https://www.vinted.hr", "Japanese")
    assert s["cardmarket_ack"] is False
    api.save_settings({"platform": "cardmarket", "cardmarket_ack": True})
    api2, _ = env.make()
    assert api2.get_state()["settings"]["cardmarket_ack"] is True
    assert api2.get_state()["settings"]["platform"] == "cardmarket"


def test_state_queued_total_and_vinted_floor(env):
    api, _ = env.make()
    cheap = env.add("a.jpg", name="Pot of Greed")
    api.pick_product(cheap, 8)          # 0.12
    env.add("b.jpg")                     # 2.50
    env.add("c.jpg", name="Unknown")     # no price
    st = api.get_state()
    assert card(api, cheap)["effective_price"] == 1.0 and card(api, cheap)["price"] == "0.12"
    assert (st["queued_count"], st["queued_total"]) == (2, 3.5)
    assert st["prices_date"] == "2026-11-03"
    states = sorted(c["state"] for c in st["cards"])
    assert states == ["no price", "queued", "queued"]

    api.save_settings({"platform": "cardmarket"})
    st = api.get_state()
    assert card(api, cheap)["effective_price"] == 0.12
    assert st["queued_total"] == 2.62


def test_options(env):
    api, _ = env.make()
    o = api.get_options()
    assert [p for p, _ in o["platforms"]] == ["vinted", "cardmarket", "cardtrader"]
    assert "pl" not in o["sites"] and "co.uk" not in o["sites"] and len(o["sites"]) == 18
    assert o["conditions"] == ["Mint", "Near Mint", "Excellent", "Good", "Light Played", "Played", "Poor"]
    assert o["languages"] == ["English", "French", "German", "Italian", "Spanish", "Portuguese", "Japanese", "Korean"]


def test_refresh_prices_reprices_on_new_date(env, monkeypatch):
    api, log = env.make()
    img = env.add("a.jpg")
    manual = env.add("b.jpg")
    api.set_price(manual, "5")
    monkeypatch.setitem(PRICES, 7, (3.0, "1-day avg"))
    monkeypatch.setattr(pricing, "ensure_fresh", lambda now=None: date(2026, 11, 4))
    assert api._refresh_prices(datetime(2026, 11, 4, 9)) == date(2026, 11, 4)
    assert env.row(img)["price"] == "3.00"
    assert env.row(manual)["price"] == "5.00"
    assert "Prices from 2026-11-04" in logged(log)


def test_failed_reprice_is_retried(env, monkeypatch):
    api, _ = env.make()
    img = env.add("a.jpg")
    monkeypatch.setattr(pricing, "ensure_fresh", lambda now=None: date(2026, 11, 4))
    monkeypatch.setitem(PRICES, 7, (3.0, "1-day avg"))
    real_write, fail = v.write_csv, [True]

    def flaky_write(rows):
        if fail[0]:
            raise OSError("names.csv locked")
        real_write(rows)
    monkeypatch.setattr(v, "write_csv", flaky_write)
    with pytest.raises(OSError):
        api._refresh_prices(datetime(2026, 11, 4, 9))
    assert api._prices_date is None  # not marked as re-priced
    assert env.row(img)["price"] == "2.50"
    fail[0] = False  # the next refresh re-prices
    api._refresh_prices(datetime(2026, 11, 4, 9))
    assert api._prices_date == date(2026, 11, 4)
    assert env.row(img)["price"] == "3.00"


def test_refresh_prices_failure_logs_old_date(env, monkeypatch):
    api, log = env.make()
    monkeypatch.setattr(pricing, "ensure_fresh", lambda now=None: date(2026, 11, 2))
    api._refresh_prices(datetime(2026, 11, 4, 9))
    assert "Price download failed - using 2026-11-02" in logged(log)


def test_check_listing_actions(env):
    api, _ = env.make()
    img = env.add("a.jpg")
    cards.mark_check("vinted", img)
    assert card(api, img)["state"] == "check listing"
    api.not_listed(img)  # "Not listed - retry": queued again
    assert card(api, img)["state"] == "queued"
    cards.mark_check("vinted", img)
    api.confirm_listed(img)  # "It's listed"
    assert card(api, img)["state"] == "listed"
    assert cards.load_done()["check:vinted"] == []


def test_check_listing_not_shown_as_failed(env):
    api, _ = env.make()
    img = env.add("a.jpg")
    cards.mark_check("vinted", img)
    api._engine.fails[img] = 2
    assert card(api, img)["state"] == "check listing"


def test_damaged_history_shown_and_start_refused(env):
    api, _ = env.make()
    img = env.add("a.jpg")
    assert api.get_state()["history_error"] == ""
    cards.DONE_FILE.write_text("not json")
    st = api.get_state()
    assert st["history_error"].startswith("History file is damaged") and card(api, img)["state"] == "queued"
    assert api.start().startswith("History file is damaged")
    assert not api._engine.running() and st["engine"] in ("stopped", "error")
    assert api.get_state()["engine"] == "error"


def test_pick_cards_get_rarities(env, monkeypatch):
    import card_names
    monkeypatch.setattr(card_names, "_db", {"Pot of Greed": [["MP25-EN050", "Mega-Pack", "Prismatic Secret Rare"],
                                                             ["MP25-EN050", "Mega-Pack", "Quarter Century Secret Rare"],
                                                             ["LOB-EN119", "Legend of Blue Eyes", "Rare"]]})
    api, _ = env.make()
    pick = env.add("a.jpg", name="Pot of Greed", set_code="MP25-DE050")
    ok = env.add("b.jpg")
    assert card(api, pick)["rarities"] == ["Prismatic Secret Rare", "Quarter Century Secret Rare"]
    assert card(api, ok)["rarities"] == []


def test_rarities_empty_until_db_loaded(env, monkeypatch):
    import card_names
    monkeypatch.setattr(card_names, "_db", None)
    api, _ = env.make()
    pick = env.add("a.jpg", name="Pot of Greed", set_code="MP25-EN050")
    assert card(api, pick)["rarities"] == []


def test_platform_locked_while_running(env, monkeypatch):
    api, _ = env.make()
    monkeypatch.setattr(api._engine, "running", lambda: True)
    out = api.save_settings({"platform": "cardtrader", "delay": 30})
    assert out["platform"] == "vinted" and out["delay"] == 30.0
    assert out["message"] == "Stop listing before changing the platform."
    assert "message" not in api.save_settings({"platform": "vinted"})


def test_migration_notice_logged(env, monkeypatch):
    monkeypatch.setattr(paths, "MIGRATION_NOTICE", "Couldn't move your data to CardDrop folder: locked — using the old folder")
    _, log = env.make()
    assert paths.MIGRATION_NOTICE in logged(log)


def test_cardmarket_card_without_product(env):
    api, _ = env.make(platform="cardmarket")
    img = env.add("a.jpg", name="Unknown")
    api.set_price(img, "2")
    assert card(api, img)["state"] == "no product"
    api.save_settings({"platform": "vinted"})
    assert card(api, img)["state"] == "queued"


def test_refresh_prices_not_exposed_to_page(env):
    api, _ = env.make()
    assert not hasattr(api, "refresh_prices")


def test_sets_for_with_rarity_entries(env, monkeypatch):
    import card_names
    monkeypatch.setattr(card_names, "_db", {"Pot of Greed": [["MP25-EN050", "Mega-Pack", "Prismatic Secret Rare"],
                                                             ["MP25-EN050", "Mega-Pack", "Quarter Century Secret Rare"]]})
    api, _ = env.make()
    assert api.sets_for("Pot of Greed") == [["MP25-EN050", "Mega-Pack"]]


def test_delete_card_removes_row_and_recycles_photo(env, monkeypatch):
    api, _ = env.make()
    keep, gone = env.add("a.jpg"), env.add("b.jpg")
    binned = []
    monkeypatch.setattr(app, "_send_to_recycle_bin", lambda p: binned.append(p))
    assert api.delete_card(gone) == ""
    assert binned == [gone]
    assert [r["image"] for r in v.read_csv()] == [keep]
    assert all(c["id"] != gone for c in api.get_state()["cards"])


def test_delete_card_keeps_row_if_photo_cannot_be_recycled(env, monkeypatch):
    api, _ = env.make()
    img = env.add("a.jpg")

    def fail(p):
        raise OSError("in use")
    monkeypatch.setattr(app, "_send_to_recycle_bin", fail)
    assert "in use" in api.delete_card(img)
    assert [r["image"] for r in v.read_csv()] == [img]


def test_delete_card_refused_while_posting(env, monkeypatch):
    api, _ = env.make()
    img = env.add("a.jpg")
    monkeypatch.setattr(app, "_send_to_recycle_bin", lambda p: None)
    api._engine.current = img
    assert api.delete_card(img) != ""
    assert [r["image"] for r in v.read_csv()] == [img]


def test_delete_card_with_missing_photo_still_removes_row(env, monkeypatch):
    api, _ = env.make()
    img = env.add("a.jpg")
    Path(img).unlink()
    monkeypatch.setattr(app, "_send_to_recycle_bin", lambda p: (_ for _ in ()).throw(AssertionError("not called")))
    assert api.delete_card(img) == ""
    assert v.read_csv() == []
