"""The open record: the format, the rules for a quote, and the files themselves."""
import datetime as dt
import sys
from pathlib import Path

import pytest

from noosbridge import registry
from noosbridge.drafts import Source

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import sunsets  # noqa: E402  tools/sunsets.py, not the command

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
    (("tokens: [old-model-1]", "packages: ['npm:left-pad<=3']"), "must look like npm:name"),
    (("kind: model", "kind: model\n    effect: explodes"), "effect must be"),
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
    ("2027.02.10", {"2027-02-10"}), ("2026年3月31日", {"2026-03-31"}), ("2026년 11월 30일", {"2026-11-30"}), ("until 2027-04-143", {"2027-04-14"}),
    ("release 2027.1.2.3", set()), ("2027.13.40", set()), ("2027/06/30", {"2027-06-30"}), ("kong:3.4.5968-01-02", set()), ("id 2027-04-14355", set()),
])
def test_dates_in(text, found):
    assert registry.dates_in(text) == found


def test_a_month_ends_on_its_last_day():
    s = registry.parse("example", FILE.replace("date: 2027-01-14", "date: 2028-02").replace("January 14, 2027", "February 2028")).sunsets[0]
    assert s.date == "2028-02" and s.day == dt.date(2028, 2, 29)


@pytest.mark.parametrize("provider", registry.load_all(), ids=lambda p: p.slug)
def test_the_record_itself(provider):
    assert registry.problems(provider) == []


def page(*lines):
    return Source("https://example.com/deprecations", [*lines, *["filler text"] * 100])


@pytest.mark.parametrize("lines, message", [
    (["old-model-1 | January 14, 2027"], None),
    (["old-model-1 | March 14, 2027"], "the quote is not on"),
    (["old-model-1 | January 14, 2027", "old-model-2 | March 14, 2027"], "old-model-2 has a row with 2027-03-14 but not 2027-01-14"),
    (["old-model-1 | January 14, 2027", "old-model-2 | January 14, 2027", "old-model-2 | March 1, 2025"], None),
    (["old-model-1 | January 14, 2027", "old-model-2 needs no date of its own"], None),
    (["old-model-1 | January 14, 2027", *["other text"] * 90, "old-model-2"], "more than 80 lines away"),
    (["old-model-1 | January 14, 2027", "old-model-20"], "old-model-2 is not on"),
])
def test_every_name_must_agree_with_the_page(lines, message):
    text = FILE.replace("[old-model-1]", "[old-model-1]" if len(lines) == 1 else "[old-model-1, old-model-2]")
    found = sunsets.check_entry(registry.parse("example", text).sunsets[0], page(*lines))
    assert found == [] if message is None else message in found[0]
