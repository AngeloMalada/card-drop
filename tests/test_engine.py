import pytest

import cards
import engine
import vinted_lister as v


class FakeLister:
    paced = False

    def __init__(self, on_post=None, fail=()):
        self.posted, self.opened, self.closed = [], False, False
        self.on_post, self.fail = on_post, set(fail)

    def open(self, settings):
        self.opened = True

    def post(self, row):
        if self.on_post:
            self.on_post(row)
        if row["image"] in self.fail:
            raise RuntimeError("boom")
        self.posted.append(row["image"])

    def close(self):
        self.closed = True


def card(image, **kw):
    row = {"image": image, "name": f"Card {image}", "set_name": "Set", "set_code": "X-1",
           "confidence": "95", "check": "ok", "price": "2.50", "match": "ok", "id_product": "7"}
    row.update(kw)
    return row


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(v, "NAMES_CSV", tmp_path / "names.csv")
    monkeypatch.setattr(cards, "DONE_FILE", tmp_path / "done.json")
    logs = []

    def write(rows):
        v.write_csv(rows)

    def make(lister, platform="vinted"):
        s = engine.Settings(folder=str(tmp_path), platform=platform, delay=0)
        return engine.Engine(s, log=logs.append, lister_factory=lambda name: lister)

    def run(eng):
        eng.start()
        eng.thread.join(timeout=10)

    return write, make, run, logs


def test_engine_idle_until_start(env):
    write, make, run, logs = env
    write([card("a.jpg")])
    lister = FakeLister()
    eng = make(lister)
    assert not eng.running() and eng.status == "stopped"
    assert lister.posted == [] and not lister.opened and cards.load_done()["vinted"] == []


def test_engine_posts_snapshot_only(env):
    write, make, run, logs = env
    write([card("a.jpg")])

    def add_card(row):
        write([card("a.jpg"), card("late.jpg")])

    lister = FakeLister(on_post=add_card)
    eng = make(lister)
    run(eng)
    assert lister.posted == ["a.jpg"]
    assert eng.status == "stopped" and lister.closed
    assert eng.progress == (1, 1)
    assert logs[-1] == "Done: 1 listed, 0 failed."


def test_engine_rereads_row(env):
    write, make, run, logs = env

    def flip_second(row):
        write([card("a.jpg"), card("b.jpg", match="pick", id_product="")])

    lister = FakeLister(on_post=flip_second)
    eng = make(lister)
    write([card("a.jpg"), card("b.jpg")])
    run(eng)
    assert lister.posted == ["a.jpg"]
    assert cards.load_done()["vinted"] == ["a.jpg"]


def test_engine_marks_done_per_platform(env):
    write, make, run, logs = env
    write([card("a.jpg")])
    run(make(FakeLister(), platform="cardmarket"))
    done = cards.load_done()
    assert done["cardmarket"] == ["a.jpg"] and done["vinted"] == []


def test_engine_failure_counts_and_gives_up(env):
    write, make, run, logs = env
    write([card("a.jpg"), card("b.jpg")])
    lister = FakeLister(fail={"a.jpg"})
    eng = make(lister)
    run(eng)
    run(eng)
    assert lister.posted == ["b.jpg"] and eng.fails["a.jpg"] == 2
    run(eng)  # given up: not attempted a third time
    assert lister.posted == ["b.jpg"]
    assert any("giving up" in l for l in logs)


def test_engine_open_failure_is_error(env):
    write, make, run, logs = env
    write([card("a.jpg")])
    lister = FakeLister()
    lister.open = lambda s: (_ for _ in ()).throw(SystemExit("Chrome not found"))
    eng = make(lister)
    run(eng)
    assert eng.status == "error" and "Chrome not found" in logs


def test_engine_systemexit_in_post_is_card_failure(env):
    write, make, run, logs = env
    write([card("a.jpg")])
    lister = FakeLister()
    lister.post = lambda row: (_ for _ in ()).throw(SystemExit("boom"))
    eng = make(lister)
    run(eng)
    assert eng.fails["a.jpg"] == 1 and any("boom" in l for l in logs)
    assert eng.status == "stopped" and lister.closed
    assert logs[-1] == "Done: 0 listed, 1 failed."


def test_engine_status_resets_after_error(env):
    write, make, run, logs = env
    write([card("a.jpg")])
    lister = FakeLister()
    lister.open = lambda s: (_ for _ in ()).throw(RuntimeError("no chrome"))
    eng = make(lister)
    run(eng)
    assert eng.status == "error"
    write([])
    run(eng)
    assert eng.status == "stopped"


def test_maybe_posted_is_never_requeued(env):
    import platforms
    write, make, run, logs = env
    write([card("a.jpg"), card("b.jpg")])
    lister = FakeLister()
    real_post = lister.post

    def post(row):
        if row["image"] == "a.jpg":
            raise platforms.MaybePosted("page did not move on")
        real_post(row)
    lister.post = post
    eng = make(lister)
    run(eng)
    done = cards.load_done()
    assert done["check:vinted"] == ["a.jpg"] and done["vinted"] == ["b.jpg"]
    assert "a.jpg" not in eng.fails  # not a failure that Retry/Start would post again
    assert any("MAYBE LISTED: page did not move on" in l for l in logs)
    assert logs[-1] == "Done: 1 listed, 0 failed, 1 to check."
    assert cards.state(card("a.jpg"), "vinted", done) == "check listing"
    run(eng)  # next Start: nothing queued, nothing posted again
    assert lister.posted == ["b.jpg"] and logs[-1] == "Nothing queued."


def test_damaged_history_refuses_to_start(env):
    write, make, run, logs = env
    write([card("a.jpg")])
    cards.DONE_FILE.write_text("{broken")
    lister = FakeLister()
    eng = make(lister)
    msg = eng.start()
    assert msg.startswith("History file is damaged") and str(cards.DONE_FILE) in msg
    assert eng.thread is None and not lister.opened and eng.status == "error"
    assert logs == [msg]


def test_run_uses_settings_snapshot(env):
    write, make, run, logs = env
    write([card("a.jpg"), card("b.jpg")])
    eng = None

    def switch_platform(row):
        eng.settings.platform = "cardmarket"  # the UI changes the shared settings mid-run
    lister = FakeLister(on_post=switch_platform)
    eng = make(lister)
    run(eng)
    done = cards.load_done()
    assert done["vinted"] == ["a.jpg", "b.jpg"] and done["cardmarket"] == []
    assert eng.s.platform == "vinted"
