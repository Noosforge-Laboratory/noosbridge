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
    ("stops on Jan 6, 2027", {"2027-01-06"}), ("unsupported by April 17th,, 2027", {"2027-04-17"}), ("until January 2027", {"2027-01"}), ("on 04/25/2027", {"2027-04-25"}), ("2027-01-14 | x", {"2027-01-14"}),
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


def page(*lines, url="https://example.com/deprecations"):
    return Source("page", [*lines, *["filler text"] * 100], url)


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
    p = registry.parse("example", text)
    found = sunsets.check_entry(p, p.sunsets[0], page(*lines))
    assert found == [] if message is None else message in found[0]


@pytest.mark.parametrize("change, message", [
    (("ignore: some text", ), "ignore must be a list of texts"), (("ignore:",), "ignore must be a list of texts"), (("ignore: [{a: b}]",), "ignore must be a list of texts"),
    (("pages: https://example.com/x",), "pages must be a list of texts"),
])
def test_a_field_of_the_wrong_shape_is_refused(change, message):
    """`ignore: text` would be read as single letters and hide every new date."""
    kept = "\n".join(line for line in FILE.split("\n") if not (change[0].startswith("pages") and (line.startswith("pages") or line.startswith("  - https"))))
    with pytest.raises(ValueError, match=message):
        registry.parse("example", f"{change[0]}\n{kept}")


def test_an_entry_with_a_list_for_a_text_is_refused():
    with pytest.raises(ValueError, match="example/old-1: instead must be one text"):
        registry.parse("example", FILE.replace("    kind: model", "    kind: model\n    instead: [a, b]"))


@pytest.mark.parametrize("url, other", [
    ("https://docs.acme.com/a", "https://docs.acme.com"), ("https://www.acme.com/a", "https://acme.com/b"), ("https://github.com/acme/sdk", "https://github.com/acme/other"),
])
def test_the_same_place(url, other):
    assert registry.place(url) == registry.place(other)


@pytest.mark.parametrize("url, fits", [
    ("https://example.com/x", True), ("https://docs.example.com/x", True), ("https://github.com/example/sdk", True), ("https://github.com/attacker/sdk", False),
    ("https://notexample.com/x", False), ("https://example.com.evil.test/x", False), ("https://platform.openai.com/docs/deprecations", False),
])
def test_only_pages_of_the_provider_prove_something(url, fits):
    p = registry.Provider("example", "Example", "ai", "https://example.com", ("https://github.com/example/x",))
    assert registry.belongs(p, url) == fits


def test_a_source_that_is_somebody_else_is_no_proof():
    moved = page("old-model-1 | January 14, 2027", url="https://evil.test/x")
    p = registry.parse("example", FILE)
    assert sunsets.check_entry(p, p.sunsets[0], moved) == []  # the provider's own server sent us there
    p = registry.parse("example", FILE.replace("source: https://example.com/deprecations", "source: https://example.com/go?to=evil.test"))
    assert "now leads to evil.test" in sunsets.check_entry(p, p.sunsets[0], moved)[0]
    other = registry.parse("example", FILE.replace("source: https://example.com", "source: https://evil.test"))
    assert any("source is on evil.test, but no page of" in x for x in registry.problems(other))


@pytest.mark.parametrize("line, told", [
    ("| old-model-9 | January 14, 2027 |", True), ("| Old-Model-1 | x | January 14, 2027 |", False), ("Everything about January 14, 2027 in one sentence", False), ("New thing on January 15, 2027", True),
])
def test_a_second_thing_on_a_recorded_day_is_told_when_it_has_its_own_row(line, told):
    p = registry.parse("example", FILE)
    pages = {p.pages[0]: page("old-model-1 | January 14, 2027", line, url=p.pages[0])}
    broken, new, unread = sunsets.look([p], pages, dt.date(2026, 12, 30))
    assert not broken and not unread and [n[2] for n in new] == ([line] if told else [])


@pytest.mark.parametrize("line, fine", [
    ("title: Addresses that contain a # fragment", False), ("- title: Issue #12 and # more", False), ("note: Only for some # of them", False),
    ('title: "Addresses that contain a # fragment"', True), ("title: Issue #12", False), ("title: The C# SDK", True), ("ignore:  # rows that say nothing", True),
])
def test_no_text_is_cut_off_at_a_hash(line, fine):
    text = f"name: Acme\nsunsets: []\n{line if not line.startswith('- ') else 'x:' + chr(10) + line}\n"
    if fine:
        assert registry._CUT.search(text) is None
    else:
        with pytest.raises(ValueError, match="acme: line [34]: put the (title|note) in quotation marks"):
            registry.parse("acme", text)
