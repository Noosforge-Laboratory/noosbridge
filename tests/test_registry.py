"""The open record: the format, the rules for a quote, and the files themselves."""
import datetime as dt

import pytest

from noosbridge import registry

FILE = """
name: Example
category: ai
homepage: https://example.com
pages: [https://example.com/deprecations]
sunsets:
  - id: old-1
    title: Old model 1
    kind: model
    date: 2027-01-14
    quote: "old-model-1 | January 14, 2027"
    source: https://example.com/deprecations
    find: {tokens: [old-model-1]}
    checked: 2026-12-30
"""


def problems(*changes):
    text = FILE
    for a, b in changes:
        assert text.count(a), a
        text = text.replace(a, b)
    return registry.problems(registry.parse("example", text))


def test_a_good_file():
    assert problems() == []
    s = registry.parse("example", FILE).sunsets[0]
    today = dt.date(2026, 12, 30)
    assert (s.days_left(today), s.status(today), s.status(dt.date(2026, 1, 1)), s.status(dt.date(2027, 1, 15))) == (15, "soon", "later", "stopped")


@pytest.mark.parametrize("change, message", [
    (("January 14, 2027", "January 15, 2027"), "does not contain the date"),
    (('"old-model-1 |', '"one two three four five six seven eight nine ten eleven twelve'), "the most is 14"),
    (("kind: model", "kind: thing"), "kind must be"),
    (("tokens: [old-model-1]", "tokens: [completion]"), "too common"),
    (("tokens: [old-model-1]", "tokens: ['2026-01']"), "needs a context"),
    (("tokens: [old-model-1]", "urls: [/v1/old]"), "needs a context"),
    (("tokens: [old-model-1]", "urls: ['https://api.example.com/v1']"), "must be host/path"),
    (("tokens: [old-model-1]", "packages: [left-pad]"), "must look like npm:name"),
    (("category: ai", "category: robots"), "category must be"),
])
def test_what_is_refused(change, message):
    assert any(message in p for p in problems(change))


def test_unknown_fields_are_named():
    with pytest.raises(ValueError, match="example/old-1: unknown field replacement"):
        registry.parse("example", FILE.replace("    kind: model", "    kind: model\n    replacement: x"))


@pytest.mark.parametrize("text, found", [
    ("stops on Jan 6, 2027", {"2027-01-06"}), ("until January 2027", {"2027-01"}), ("on 04/25/2027", {"2027-04-25"}), ("2027-01-14 | x", {"2027-01-14"}),
    ("dừng ngày 30/06/2027", {"2027-06-30"}), ("tháng 6/2027", {"2027-06"}), ("14 January 2027", {"2027-01-14", "2027-01"}), ("version 2027-01 of the API", {"2027-01"}),
])
def test_dates_in(text, found):
    assert registry.dates_in(text) == found


def test_a_month_ends_on_its_last_day():
    s = registry.parse("example", FILE.replace("date: 2027-01-14", "date: 2028-02").replace("January 14, 2027", "February 2028")).sunsets[0]
    assert s.date == "2028-02" and s.day == dt.date(2028, 2, 29)


@pytest.mark.parametrize("provider", registry.load_all(), ids=lambda p: p.slug)
def test_the_record_itself(provider):
    assert registry.problems(provider) == []
