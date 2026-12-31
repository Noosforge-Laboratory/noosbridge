"""The open record: APIs, versions and models that have a published stop date.

One YAML file per provider in data/sunsets. Every entry keeps the provider's own words and the page they are on, so a
program can check the entry again at any time (tools/sunsets.py does). docs/SUNSETS.md explains the format.
"""
import calendar
import datetime as dt
import re
from dataclasses import dataclass, field, fields
from functools import cache
from importlib import resources
from urllib.parse import urlsplit

import yaml

from . import watch

CATEGORIES = ("ai", "payments", "commerce", "logistics", "social", "messaging", "business", "cloud", "developer")
KINDS = ("model", "version", "endpoint", "api", "sdk", "feature")
STOPS, UNSUPPORTED, REPLACED = EFFECTS = ("stops", "unsupported", "replaced")
STOPPED, SOON, LATER = "stopped", "soon", "later"
SOON_DAYS = 90
MAX_WORDS = 14  # enough for a name and a date: the record keeps facts, not copies of the provider's page
SLUG = re.compile(r"[a-z0-9]+(?:[-.][a-z0-9]+)*")
BARE_VERSION = re.compile(r"v?\d[\d.-]*")
PACKAGE = re.compile(r"(?P<name>(?:npm:(?:@[\w.-]+/)?|pypi:|packagist:[\w.-]+/|rubygems:|maven:[\w.-]+:|nuget:|go:[\w./-]*)[\w.-]+)(?:>=(?P<from>\d+(?:\.\d+){0,3}))?(?:<(?P<below>\d+(?:\.\d+){0,3}))?")
_MONTH_ONLY = [re.compile(p, re.I) for p in (
    rf"\b(?P<name>{'|'.join(watch.MONTHS)})[a-z]*\.?,? (?P<y>\d{{4}})\b", r"(?<![\d/-])(?P<y>\d{4})-(?P<m>\d{2})(?![\d-])", r"\btháng (?P<m>\d{1,2})(?: năm |/|-)(?P<y>\d{4})")]
_YEAR_FIRST = re.compile(r"(?<![\d.])(20\d\d)(?:[./](?! )|年|년 ?)(\d{1,2})(?:[./]|月|월 ?)(\d{1,2})(?:日|일|(?![\d]|\.\d))")
_FOOTNOTE = re.compile(r"(?<![\d/-])(20\d\d)-(\d\d)-(\d\d)\d(?!\d)")


@dataclass(frozen=True)
class Find:
    """How the thing shows up in source code. A match on any of the three is a finding."""
    tokens: tuple[str, ...] = ()    # exact names such as gpt-4o-mini
    urls: tuple[str, ...] = ()      # api.example.com/v1/old, *.example.com/v1, or /v1/old
    packages: tuple[str, ...] = ()  # npm:name, pypi:name, or with a range: npm:name<3.2, npm:name>=2<3
    context: tuple[str, ...] = ()   # tokens and bare paths count only in files that also contain one of these, in any case
    unless: tuple[str, ...] = ()    # and only in files that contain none of these: signs that another company serves the same thing


@dataclass(frozen=True)
class Sunset:
    id: str
    title: str
    kind: str
    date: str    # 2027-01-14, or 2027-01 when the provider gives no day
    quote: str   # a short piece of the source, word for word, with the date in it
    source: str
    checked: dt.date
    effect: str = STOPS        # what happens on that day; see docs/SUNSETS.md
    gone: dt.date | None = None  # the day a person saw that the page no longer shows the quote, though nothing was taken back
    instead: str | None = None
    note: str | None = None
    find: Find = Find()

    @property
    def day(self) -> dt.date:
        """The last possible day: the end of the month when only a month is known."""
        year, month, *day = map(int, self.date.split("-"))
        return dt.date(year, month, day[0] if day else calendar.monthrange(year, month)[1])

    def days_left(self, today: dt.date) -> int:
        return (self.day - today).days

    def status(self, today: dt.date) -> str:
        left = self.days_left(today)
        return STOPPED if left < 0 else SOON if left <= SOON_DAYS else LATER


@dataclass(frozen=True)
class Provider:
    slug: str
    name: str
    category: str
    homepage: str
    pages: tuple[str, ...]  # where the provider announces what will stop; read once a day
    sunsets: tuple[Sunset, ...] = ()
    country: str | None = None  # VN for providers that mainly serve Vietnam
    ignore: tuple[str, ...] = field(default=())  # texts of dated lines on those pages that are not about anything stopping


def _build(cls, data: dict, **extra):
    if unknown := set(data) - {f.name for f in fields(cls)}:
        raise ValueError(f"unknown field {', '.join(sorted(map(str, unknown)))}")
    for f in fields(cls):
        value, many = data.get(f.name), str(f.type).startswith("tuple")
        if f.name in data and f.name not in extra and (many and not (isinstance(value, list) and not any(isinstance(v, (list, dict, type(None))) for v in value)) or not many and isinstance(value, (list, dict))
                                                       or f.type in (str, str | None) and not isinstance(value, f.type)):
            raise ValueError(f"{f.name} must be {'a list of texts' if many else 'one text'}")
    values = {k: tuple(map(str, v)) if isinstance(v, list) else v for k, v in data.items()}
    try:
        return cls(**{**values, **extra})
    except TypeError as e:
        raise ValueError(str(e).partition("__init__() ")[2] or str(e)) from None


# YAML ends a text without quotation marks at " #", so half of a title could go missing and nobody would be told
_CUT = re.compile(r"^\s*(?:-\s+)?(title|quote|instead|note):\s+[^\s\"'|>#][^\n]*?\s#", re.M)


def parse(slug: str, text: str) -> Provider:
    if cut := _CUT.search(text):
        raise ValueError(f"{slug}: line {text.count(chr(10), 0, cut.end()) + 1}: put the {cut[1]} in quotation marks, because # begins a comment")
    data = yaml.safe_load(text)
    sunsets = []
    for entry in data.get("sunsets") or []:
        try:
            sunsets.append(_build(Sunset, entry, date=str(entry.get("date")), find=_build(Find, entry.get("find") or {})))
        except ValueError as e:
            raise ValueError(f"{slug}/{entry.get('id')}: {e}") from None
    return _build(Provider, data, slug=slug, sunsets=tuple(sunsets))


# Hosts where anybody can write, and how many parts of the path name the owner there.
SHARED = {"github.com": 1, "raw.githubusercontent.com": 1, "gist.github.com": 1, "gitlab.com": 1, "medium.com": 1, "sites.google.com": 2, "docs.google.com": 3, "pypi.org": 2, "npmjs.com": 2}


def place(url: str) -> str:
    """Who speaks at an address: the host, and on a shared host also the owner."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().removeprefix("www.")
    return "/".join([host, *filter(None, parts.path.lower().split("/"))][:SHARED.get(host, 0) + 1])


def belongs(p: Provider, url: str) -> bool:
    """Whether an address is on the provider's homepage, one of its pages, or below one of those hosts."""
    here, own = place(url), {place(u) for u in (p.homepage, *p.pages)}
    return here in own or "/" not in here and any(here.endswith(f".{host}") for host in own)


@cache
def load_all() -> tuple[Provider, ...]:
    folder = resources.files(__package__).joinpath("data/sunsets")
    files = sorted((f for f in folder.iterdir() if f.name.endswith(".yaml")), key=lambda f: f.name)
    return tuple(parse(f.name.removesuffix(".yaml"), f.read_text("utf-8")) for f in files)


def dates_in(text: str) -> set[str]:
    """Every date in a text, in the form Sunset.date uses. 04/25/2027 is read as a US date because no month is 25."""
    found = {day.isoformat() if exact else f"{day:%Y-%m}" for _, day, exact in watch.dates(text)}
    # 2027.02.10, 2027/02/10, 2027年2月10日, 2027년 2월 10일, and 2027-02-103 where the last digit is a footnote mark
    for y, m, d in (*_YEAR_FIRST.findall(text), *_FOOTNOTE.findall(text)):
        if 1 <= int(m) <= 12 and 1 <= int(d) <= calendar.monthrange(int(y), int(m))[1]:
            found.add(f"{y}-{int(m):02}-{int(d):02}")
    for m, d, y in re.findall(r"(?<![\d/])(\d{1,2})/(\d{1,2})/(\d{4})(?!\d)", text):
        if int(m) <= 12 < int(d) <= 31:
            found.add(f"{y}-{int(m):02}-{int(d):02}")
    for pattern in _MONTH_ONLY:
        for hit in pattern.finditer(text):
            parts = hit.groupdict()
            month = int(parts.get("m") or watch.MONTHS.index(parts["name"].lower()) + 1)
            if 1 <= month <= 12:
                found.add(f"{hit['y']}-{month:02}")
    return {d for d in found if "2000" <= d[:4] < "2100"}  # 5968-04-03 comes from an image tag, not from a calendar


def problems(p: Provider) -> list[str]:
    """What is wrong with a file, without opening any page."""
    out = []

    def need(ok, where: str, what: str) -> None:
        if not ok:
            out.append(f"{where}: {what}")

    need(SLUG.fullmatch(p.slug), p.slug, "file name must be lower case letters, digits and hyphens")
    need(p.category in CATEGORIES, p.slug, f"category must be one of {', '.join(CATEGORIES)}")
    need(p.pages, p.slug, "pages is empty")
    for url in (p.homepage, *p.pages):
        need(str(url).startswith("https://"), p.slug, f"{url} must start with https://")
    seen = set()
    for s in p.sunsets:
        at = f"{p.slug}/{s.id}"
        need(SLUG.fullmatch(str(s.id)), at, "id must be lower case letters, digits, dots and hyphens")
        need(s.id not in seen, at, "id is used twice")
        seen.add(s.id)
        need(0 < len(s.title) <= 90, at, "title must have 1 to 90 characters")
        need(s.kind in KINDS, at, f"kind must be one of {', '.join(KINDS)}")
        need(s.effect in EFFECTS, at, f"effect must be one of {', '.join(EFFECTS)}")
        need(s.gone is None or isinstance(s.gone, dt.date), at, "gone must be a date")
        need(s.source.startswith("https://"), at, "source must start with https://")
        need(belongs(p, s.source), at, f"source is on {place(s.source)}, but no page of {p.name} is. Add the page to `pages` if it is theirs")
        need(isinstance(s.checked, dt.date), at, "checked must be a date")
        need(len(s.instead or "") <= 160 and len(s.note or "") <= 200, at, "instead has at most 160 characters, note 200")
        try:
            s.day
        except (ValueError, TypeError):
            need(False, at, "date must look like 2027-01-14, or 2027-01 when no day is known")
            continue
        words = [w for w in s.quote.split() if w != "|"]
        need(len(words) <= MAX_WORDS and len(s.quote) <= 200, at, f"quote has {len(words)} words, the most is {MAX_WORDS}")
        need(s.date in dates_in(s.quote), at, f"quote does not contain the date {s.date}")
        for token in s.find.tokens:
            need(len(token) >= 4 and (s.find.context or re.search(r"[\d._/:-]|[a-z][A-Z]", token)), at, f"token {token} is too common a word")
            need(not BARE_VERSION.fullmatch(token) or s.find.context, at, f"token {token} is a bare version, so it needs a context")
        for url in s.find.urls:
            need(re.fullmatch(r"(?:(?:\*\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)+)?(?:/[^\s?#]*)?", url) and len(url) > 4, at, f"url {url} must be host/path, *.host/path or /path")
            need(not url.startswith("/") or s.find.context, at, f"url {url} has no host, so it needs a context")
        for package in s.find.packages:
            need(PACKAGE.fullmatch(package), at, f"package {package} must look like npm:name, pypi:name or npm:name<3.2")
    return out
