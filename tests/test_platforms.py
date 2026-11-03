import pytest

import platforms


def test_get_returns_each_platform():
    assert platforms.PLATFORMS == ["vinted", "cardmarket", "cardtrader"]
    expected_paced = {"vinted": True, "cardmarket": True, "cardtrader": False}
    for name in platforms.PLATFORMS:
        lister = platforms.get(name)
        assert lister.name == name
        assert lister.paced is expected_paced[name]
        for m in ("open", "post", "close"):
            assert callable(getattr(lister, m))
    with pytest.raises(ValueError):
        platforms.get("ebay")


def test_vinted_button_regexes():
    from platforms.vinted import PUBLISH_TEXT, DRAFT_TEXT
    assert PUBLISH_TEXT.search("Upload") and PUBLISH_TEXT.search("Mettre en ligne")
    assert DRAFT_TEXT.search("Save as draft")


def test_vinted_publish_regex_skips_photo_button():
    from platforms.vinted import PUBLISH_TEXT, PHOTO_TEXT
    assert PUBLISH_TEXT.search("Upload photos") and PHOTO_TEXT.search("Upload photos")
    assert PHOTO_TEXT.search("Subir fotos")
    assert not PHOTO_TEXT.search("Upload")


def test_browser_open_converts_systemexit(monkeypatch):
    from platforms import browser
    def boom(_):
        raise SystemExit("Chrome isn't ready")
    monkeypatch.setattr(browser, "connect", boom)
    with pytest.raises(RuntimeError, match="Chrome isn't ready"):
        browser.BrowserLister().open(object())


def test_vinted_no_navigation_after_upload_is_maybe_posted(monkeypatch):
    from platforms import vinted
    clicks = []

    class Btn:
        def scroll_into_view_if_needed(self): pass
        def hover(self): pass
        def click(self): clicks.append("upload")

    class Field:
        def set_input_files(self, f): pass
        def press(self, key): pass

    class Page:
        url = "https://www.vinted.hr/items/new"
        def goto(self, url, wait_until=None): pass
        def wait_for_timeout(self, ms): pass
        def wait_for_function(self, js, timeout=None): pass
        def wait_for_url(self, pred, timeout=None): raise TimeoutError("still on the form")

    monkeypatch.setattr(vinted, "first", lambda page, key, timeout=15000: Field())
    monkeypatch.setattr(vinted, "human_type", lambda page, loc, text: None)
    monkeypatch.setattr(vinted, "ensure_category", lambda page: None)
    monkeypatch.setattr(vinted, "set_condition", lambda page, c: None)
    monkeypatch.setattr(vinted, "publish_button", lambda page: Btn())
    import image_prep
    monkeypatch.setattr(image_prep, "upload_ready", lambda image: image)
    with pytest.raises(platforms.MaybePosted, match="did not move on"):
        vinted.make_listing(Page(), "https://www.vinted.hr", "a.jpg", "Pot of Greed", "d", "1.00", "Very good")
    assert clicks == ["upload"]
