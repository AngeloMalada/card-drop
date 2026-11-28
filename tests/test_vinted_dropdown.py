from platforms.vinted import _dropdown_value


class _Loc:
    def __init__(self, el):
        self.el = el
        self.first = self

    def count(self):
        return 1 if self.el else 0

    def inner_text(self):
        return self.el.get("text", "")

    def input_value(self):
        if "value" not in self.el:
            raise ValueError("not an input")
        return self.el["value"]


class _Page:
    def __init__(self, els):
        self.els = els  # testid -> element dict

    def locator(self, sel):
        tid = sel.split('"')[1]
        return _Loc(self.els.get(tid))


def test_reads_input_value_when_no_value_element():
    page = _Page({"catalog-select-dropdown-input": {"value": "Trading card lots"}})
    assert _dropdown_value(page, "catalog-select-dropdown-input") == "Trading card lots"


def test_prefers_legacy_value_element():
    page = _Page({"catalog-select-dropdown-input--value": {"text": " Single trading cards "},
                  "catalog-select-dropdown-input": {"value": ""}})
    assert _dropdown_value(page, "catalog-select-dropdown-input") == "Single trading cards"


def test_missing_field_is_empty():
    assert _dropdown_value(_Page({}), "catalog-select-dropdown-input") == ""
