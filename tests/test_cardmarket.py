"""Cardmarket lister against a fake Playwright page (no browser, no network)."""
import re

import pytest

import platforms
from platforms import cardmarket as cm

ROW = {"image": "a.jpg", "name": "Pot of Greed", "set_name": "Legend of Blue Eyes", "set_code": "LOB-EN119",
       "id_product": "1234", "language": "English", "condition": "Near Mint", "first_edition": "", "price": "2.00"}


class El:
    """One element (also acts as a 1-element Locator)."""

    def __init__(self, href=None, text="", value=None, on_click=None, visible=True):
        self.href, self.text, self.value, self.on_click, self.visible = href, text, value, on_click, visible

    def count(self):
        return 1

    @property
    def first(self):
        return self

    def get_attribute(self, name):
        return self.href if name == "href" else self.value

    def inner_text(self):
        return self.text

    def click(self):
        if self.on_click:
            self.on_click()

    def wait_for(self, state=None, timeout=None):
        if not self.visible:
            raise TimeoutError("not visible")

    def select_option(self, label=None):
        pass

    def set_checked(self, v):
        pass

    def fill(self, v):
        pass

    def press_sequentially(self, ch, delay=0):
        pass

    def scroll_into_view_if_needed(self):
        pass


class Loc:
    """A Locator over a list of elements."""

    def __init__(self, items=()):
        self.items = list(items)

    def count(self):
        return len(self.items)

    def nth(self, i):
        return self.items[i]

    @property
    def first(self):
        return self.items[0] if self.items else self


class Page:
    def __init__(self, results=(), landing=None, product_form=True, success=True):
        self.url, self.html, self.clicked = "about:blank", "", []
        self.results = results           # [(href, text, landing_url, landing_html)]
        self.landing = landing           # where the idProduct redirect lands
        self.product_form, self.success = product_form, success
        self.submitted = False

    def goto(self, url, wait_until=None):
        if "Products/Search" in url:
            self.url = url
        else:
            self.url, self.html = self.landing or (url, "")

    def wait_for_timeout(self, ms):
        pass

    def wait_for_load_state(self, state=None):
        pass

    def content(self):
        return self.html

    def _go(self, url, html):
        def go():
            self.clicked.append(url)
            self.url, self.html = url, html
        return go

    def locator(self, sel):
        if sel == cm.SEL["result_link"]:
            return Loc([El(href=h, text=t, on_click=self._go(u, html)) for h, t, u, html in self.results])
        if sel == 'input[name="idProduct"]':
            m = re.search(r'<input name="idProduct" value="(\d+)">', self.html)
            return Loc([El(value=m.group(1))] if m else [])
        if sel in cm.SEL["success"]:
            return Loc([El(visible=self.success and self.submitted, text="ok")])
        return Loc()

    def get_by_label(self, pattern):
        on_product = cm.SEL["product_path"] in self.url.lower()
        return Loc([El(text="field")]) if self.product_form and on_product else Loc()

    def get_by_role(self, role, name=None):
        return Loc([El(text="Put up for sale", on_click=lambda: setattr(self, "submitted", True))])


SINGLE = "https://www.cardmarket.com/en/YuGiOh/Products/Singles/Legend-of-Blue-Eyes/Pot-of-Greed"


def result(href, html='<input name="idProduct" value="1234">', text="Pot of Greed"):
    return (href, text, "https://www.cardmarket.com" + href, html)


def test_search_opens_the_only_matching_result():
    page = Page(results=[result("/en/YuGiOh/Products/Singles/Legend-of-Blue-Eyes/Pot-of-Greed"),
                         result("/en/YuGiOh/Products/Singles/Legend-of-Blue-Eyes/Pot-of-Greed"),  # same, twice
                         result("/en/YuGiOh/Products/Singles/Magic-Ruler/Pot-of-Greed")])
    cm._open_product_via_search(page, ROW)
    assert page.clicked == ["https://www.cardmarket.com/en/YuGiOh/Products/Singles/Legend-of-Blue-Eyes/Pot-of-Greed"]


def test_search_with_several_matches_raises_before_clicking():
    page = Page(results=[result("/en/YuGiOh/Products/Singles/Legend-of-Blue-Eyes/Pot-of-Greed-V-1"),
                         result("/en/YuGiOh/Products/Singles/Legend-of-Blue-Eyes/Pot-of-Greed-V-2")])
    with pytest.raises(RuntimeError, match="2 results") as e:
        cm._open_product_via_search(page, ROW)
    assert not isinstance(e.value, platforms.MaybePosted) and page.clicked == []


def test_search_without_match_raises():
    page = Page(results=[result("/en/YuGiOh/Products/Singles/Magic-Ruler/Pot-of-Greed")])
    with pytest.raises(RuntimeError, match="no result"):
        cm._open_product_via_search(page, ROW)


def test_search_landing_on_another_product_raises():
    page = Page(results=[result("/en/YuGiOh/Products/Singles/Legend-of-Blue-Eyes/Pot-of-Greed",
                                html='<input name="idProduct" value="999">')])
    with pytest.raises(RuntimeError, match="product 999, not 1234"):
        cm._open_product_via_search(page, ROW)


def test_search_landing_that_cannot_be_confirmed_raises():
    page = Page(results=[result("/en/YuGiOh/Products/Singles/Legend-of-Blue-Eyes/Pot-of-Greed", html="<p>no ids</p>")])
    with pytest.raises(RuntimeError, match="couldn't confirm it is product 1234"):
        cm._open_product_via_search(page, ROW)


def test_product_id_from_page_data():
    page = Page()
    page.url, page.html = SINGLE, '<script>var x = {"idProduct": 1234, "a": 1}; y = {idProduct: 1234}</script>'
    assert cm._page_product_id(page) == "1234"
    page.html = '{"idProduct": 1234} {"idProduct": 77}'  # two different ids: can't tell
    assert cm._page_product_id(page) is None
    page.url = "https://www.cardmarket.com/en/YuGiOh/Products?idProduct=55"
    assert cm._page_product_id(page) == "55"


def lister(page):
    lst = cm.CardmarketLister()
    lst.page = page
    return lst


def test_post_without_success_message_is_maybe_posted():
    page = Page(landing=(SINGLE, ""), success=False)
    with pytest.raises(platforms.MaybePosted, match="no success message"):
        lister(page).post(ROW)
    assert page.submitted


def test_post_success():
    page = Page(landing=(SINGLE, ""))
    lister(page).post(ROW)
    assert page.submitted


def test_post_fails_before_submit_is_plain_error():
    page = Page(landing=(SINGLE, ""), product_form=False, results=[])
    with pytest.raises(RuntimeError) as e:
        lister(page).post(ROW)
    assert not isinstance(e.value, platforms.MaybePosted) and not page.submitted
