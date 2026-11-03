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
