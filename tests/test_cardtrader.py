import uuid

import pytest

from platforms import cardtrader as ct

EDITABLE = [
    {"name": "condition", "possible_values": ["Mint", "Near Mint", "Slightly Played", "Moderately Played",
                                              "Played", "Heavily Played", "Poor"]},
    {"name": "yugioh_language", "possible_values": [{"value": "en", "label": "English"},
                                                    {"value": "fr", "label": "French"}]},
    {"name": "first_edition", "possible_values": [True, False]},
]
# Random per run, so no credential-like literal lives in the source.
FAKE_TOKEN = uuid.uuid4().hex
BLUEPRINT = {"id": 777, "name": "Dark Magician", "expansion_id": 5, "editable_properties": EDITABLE}
ROW = {"image": "a.jpg", "name": "Dark Magician", "set_name": "Legend of Blue Eyes", "set_code": "LOB-EN005",
       "condition": "Excellent", "language": "English", "first_edition": "1", "price": "2.5",
       "price_source": "avg1"}


class Resp:
    def __init__(self, data, status=200):
        self.data, self.status_code, self.text = data, status, str(data)

    def json(self):
        return self.data


class FakeSession:
    def __init__(self, info=None, blueprint=BLUEPRINT):
        self.headers, self.posts = {}, []
        self.info = info or {"id": 1, "currency": "EUR"}
        self.blueprint = blueprint

    def get(self, url, params=None, timeout=None):
        path = url.removeprefix(ct.API)
        if path == "/info":
            return Resp(self.info)
        if path == "/games":
            return Resp({"array": [{"id": 9, "name": "Yu-Gi-Oh!"}, {"id": 1, "name": "Magic"}]})
        if path == "/expansions":
            return Resp([{"id": 5, "game_id": 9, "code": "lob", "name": "Legend of Blue Eyes White Dragon"},
                         {"id": 6, "game_id": 1, "code": "lob", "name": "Other"}])
        if path == "/blueprints/export":
            assert params == {"expansion_id": 5}
            return Resp([self.blueprint, {"id": 1, "name": "Other Card", "editable_properties": []}])
        raise AssertionError(path)

    def post(self, url, json=None, timeout=None):
        self.posts.append((url, json))
        return Resp({"id": 1})

    def close(self):
        pass


class Settings:
    cardtrader_token = FAKE_TOKEN


def opened(monkeypatch, session):
    monkeypatch.setattr(ct.requests, "Session", lambda: session)
    lister = ct.CardTraderLister()
    lister.open(Settings())
    return lister


def test_cardtrader_payload(monkeypatch):
    s = FakeSession()
    lister = opened(monkeypatch, s)
    lister.post(ROW)
    assert s.headers["Authorization"] == f"Bearer {FAKE_TOKEN}"
    url, payload = s.posts[0]
    assert url == "https://api.cardtrader.com/api/v2/products"
    assert payload == {
        "blueprint_id": 777, "price": 2.5, "quantity": 1,
        "properties": {"condition": "Slightly Played", "yugioh_language": "en", "first_edition": True},
    }


def test_cardtrader_rejects_non_eur(monkeypatch):
    with pytest.raises(RuntimeError, match="CardTrader account currency is USD; CardDrop prices are EUR"):
        opened(monkeypatch, FakeSession(info={"id": 1, "currency": "USD"}))


def test_cardtrader_unknown_condition_raises(monkeypatch):
    bp = dict(BLUEPRINT, editable_properties=[{"name": "condition", "possible_values": ["Mint"]}])
    lister = opened(monkeypatch, FakeSession(blueprint=bp))
    with pytest.raises(RuntimeError, match="condition") as e:
        lister.post(ROW)
    assert FAKE_TOKEN not in str(e.value)


class ListSession(FakeSession):
    def __init__(self, bps):
        super().__init__()
        self.bps = bps

    def get(self, url, params=None, timeout=None):
        if url.endswith("/blueprints/export"):
            return Resp(self.bps)
        return super().get(url, params, timeout)


def test_cardtrader_set_code_narrows_printings(monkeypatch):
    mk = lambda i, c: {"id": i, "name": "Dark Magician", "collector_number": c, "editable_properties": EDITABLE}
    s = ListSession([mk(701, "LOB-EN001"), mk(702, "LOB-EN005")])
    opened(monkeypatch, s).post(ROW)
    assert s.posts[0][1]["blueprint_id"] == 702


def test_cardtrader_ambiguous_printings_raise(monkeypatch):
    mk = lambda i, c: {"id": i, "name": "Dark Magician", "collector_number": c, "editable_properties": EDITABLE}
    s = ListSession([mk(701, "LOB-EN001"), mk(702, "LOB-EN002")])
    with pytest.raises(RuntimeError, match="2 printings"):
        opened(monkeypatch, s).post(ROW)
    assert s.posts == []


class PostFails(FakeSession):
    def __init__(self, outcome):
        super().__init__()
        self.outcome = outcome

    def post(self, url, json=None, timeout=None):
        self.posts.append((url, json))
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return Resp({"error": "x"}, status=self.outcome)


def _refused_connection():
    from urllib3.exceptions import MaxRetryError, NewConnectionError
    reason = NewConnectionError(None, "Failed to establish a new connection")
    return ct.requests.ConnectionError(MaxRetryError(None, "/products", reason))


@pytest.mark.parametrize("outcome", [ct.requests.ReadTimeout("read timed out"),
                                     ct.requests.ConnectionError("Connection aborted"), 502])
def test_cardtrader_unclear_outcome_is_maybe_posted(monkeypatch, outcome):
    from platforms import MaybePosted
    with pytest.raises(MaybePosted) as e:
        opened(monkeypatch, PostFails(outcome)).post(ROW)
    assert FAKE_TOKEN not in str(e.value)


@pytest.mark.parametrize("outcome", [ct.requests.ConnectTimeout("connect timed out"), "refused", 422])
def test_cardtrader_not_sent_or_refused_is_plain_error(monkeypatch, outcome):
    from platforms import MaybePosted
    if outcome == "refused":
        outcome = _refused_connection()
    with pytest.raises(RuntimeError) as e:
        opened(monkeypatch, PostFails(outcome)).post(ROW)
    assert not isinstance(e.value, MaybePosted)
