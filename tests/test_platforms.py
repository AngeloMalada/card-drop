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
