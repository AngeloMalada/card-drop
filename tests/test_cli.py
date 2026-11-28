"""vinted_lister.py command line: prices first, show what will be listed, ask before posting live."""
from datetime import date

import pytest

import cards
import pricing
import vinted_lister as v


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.setattr(v, "NAMES_CSV", tmp_path / "names.csv")
    monkeypatch.setattr(cards, "DONE_FILE", tmp_path / "done.json")
    calls, answers = [], []
    monkeypatch.setattr(pricing, "ensure_fresh", lambda *a, **k: calls.append("ensure_fresh") or date(2026, 11, 3))
    monkeypatch.setattr(v, "extract_all", lambda folder: calls.append("extract_all"))
    monkeypatch.setattr(v, "post_all", lambda args: calls.append("post_all"))
    monkeypatch.setattr("builtins.input", lambda prompt="": calls.append(f"input:{prompt}") or answers.pop(0))
    rows = [cards.with_defaults({"image": str(tmp_path / "a.jpg"), "name": "Pot of Greed", "set_name": "LOB",
                                 "check": "ok", "confidence": "100", "price": "0.20", "match": "ok", "id_product": "7"}),
            cards.with_defaults({"image": str(tmp_path / "b.jpg"), "name": "Dark Magician", "check": "ok",
                                 "confidence": "100", "price": "3.50", "match": "ok", "id_product": "8"}),
            cards.with_defaults({"image": str(tmp_path / "c.jpg"), "name": "Unsure", "check": "CHECK",
                                 "confidence": "40", "price": "9.00", "match": "ok", "id_product": "9"})]
    v.write_csv(rows)

    def run(*argv):
        monkeypatch.setattr("sys.argv", ["vinted_lister.py", "--folder", str(tmp_path), *argv])
        v.main()
    return calls, answers, run


def test_prices_downloaded_before_reading_photos(cli, capsys):
    calls, answers, run = cli
    answers += ["", "yes"]
    run()
    assert calls.index("ensure_fresh") < calls.index("extract_all")
    assert calls[-1] == "post_all"
    assert "Cardmarket prices from 2026-11-03" in capsys.readouterr().out


def test_queue_shown_with_prices_before_confirmation(cli, capsys):
    calls, answers, run = cli
    answers += ["", "no"]
    run()
    out = capsys.readouterr().out
    assert "2 card(s) queued for LIVE listing on Vinted" in out
    assert "EUR   1.00  Pot of Greed | LOB" in out  # Vinted minimum
    assert "EUR   3.50  Dark Magician" in out
    assert "Unsure" not in out and "1 more held back" in out
    assert "post_all" not in calls and "Nothing posted." in out
    assert "LIVE" in calls[-1]  # the confirmation names what happens


def test_yes_posts_without_asking(cli):
    calls, answers, run = cli
    run("--post-only", "--yes")
    assert calls == ["post_all"]


def test_no_draft_wording_left():
    import inspect
    src = inspect.getsource(v.main) + v.__doc__
    assert "draft" not in src.lower() and "1 EUR" not in src.replace("at least 1 EUR", "")
