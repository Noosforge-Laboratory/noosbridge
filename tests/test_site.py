"""The website: nothing from the record can break a page, every link leads somewhere, and the days are counted right."""
import datetime as dt
import gzip
import importlib.util
import json
import re
import string
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urldefrag, urljoin
from xml.etree import ElementTree

import pytest

from noosbridge import registry
from noosbridge.registry import EFFECTS, Find, Provider, Sunset

SCRIPT = Path(__file__).resolve().parent.parent / "site/build.py"
if not SCRIPT.exists():
    pytest.skip("the website is not part of the package", allow_module_level=True)
spec = importlib.util.spec_from_file_location("site_build", SCRIPT)
site = importlib.util.module_from_spec(spec)
spec.loader.exec_module(site)

TODAY = dt.date(2026, 12, 30)
BAD = "</title><script>alert(1)</script><img src=x onerror=alert(1)>\"'&{n}; a,b\\c\r\nEND:VEVENT\x07\u202e"


def sunset(day="2027-01-14", id="old-1", **extra):
    fields = {"title": "Old model 1", "kind": "model", "quote": f"old-model-1 | {day}", "source": "https://example.com/deprecations", "checked": TODAY} | extra
    return Sunset(id=id, date=str(day), **fields)


def provider(slug="example", *sunsets, **extra):
    fields = {"name": slug.title(), "category": "ai", "homepage": "https://example.com", "pages": ("https://example.com/deprecations",)} | extra
    return Provider(slug=slug, sunsets=sunsets, **fields)


def many(entries=250, providers=50):
    """As much as the record is expected to hold."""
    made = [[] for _ in range(providers)]
    for i in range(entries):
        day = TODAY + dt.timedelta(i * 3 - 370)
        made[i % providers].append(sunset(f"{day:%Y-%m}" if i % 9 == 0 else day, f"model-{i}-large", title=f"Large language model {i}", instead="model-next" if i % 2 else None,
                                          effect=EFFECTS[i % 3], gone=TODAY if i % 50 == 0 else None,
                                          find=Find(tokens=(f"model-{i}-large-20240718",))))
    return [provider(f"provider-{n}", *s, name=f"Provider number {n}", category=registry.CATEGORIES[n % len(registry.CATEGORIES)]) for n, s in enumerate(made)]


HOSTILE = provider("hostile", sunset(id="bad-1", title=BAD, quote=BAD + " 2027-01-14", source="javascript:alert(1)", instead=BAD, note=BAD, find=Find(tokens=(BAD,), context=(BAD,))),
                   sunset("2027-02", "bad-2", title="Đường dẫn cũ " * 9, quote=BAD, source=f"https://example.com/{BAD}#top"), name=BAD, homepage="javascript:alert(1)", pages=("javascript:alert(1)", f"https://example.com/{BAD}"))


@pytest.fixture(scope="module")
def files():
    return site.build([*many(), HOSTILE, provider("empty")], TODAY)


class Reader(HTMLParser):
    def __init__(self, content: bytes):
        super().__init__()
        self.tags: list[tuple[str, dict]] = []
        self.words = ""
        self.feed(content.decode())

    def handle_starttag(self, tag, attrs):
        assert len(dict(attrs)) == len(attrs), f"attribute twice in {tag}"
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data):
        self.words += data


@pytest.fixture(scope="module")
def pages(files):
    return {name: Reader(content) for name, content in files.items() if name.endswith(".html")}


# --- Safety ---

def test_nothing_from_the_record_becomes_code(pages):
    for name, page in pages.items():
        for tag, attrs in page.tags:
            assert tag not in ("style", "iframe", "object", "embed"), name
            assert tag != "script" or "static/board.js" in attrs["src"] or ("static/check.js" in attrs["src"] and name.endswith("check/index.html")), name
            assert not [a for a in attrs if a == "style" or a.startswith("on")], (name, tag)
            assert tag != "img" or "static/icon.svg" in attrs["src"], name
            for url in (attrs.get("href"), attrs.get("src"), attrs.get("action")):
                assert url is None or not re.match(r"\s*(javascript|data|http):", url, re.I), (name, url)
        assert "\u202e" not in page.words and "\x07" not in page.words
    assert pages["hostile/index.html"].words.count("<script>alert(1)</script>") >= 5  # shown as text, not lost


def test_strict_policy_comes_first_and_everything_is_local(files, pages):
    for name, page in pages.items():
        tags = [(tag, attrs) for tag, attrs in page.tags if tag in ("meta", "link", "script")]
        policy = tags[1][1]
        assert policy["http-equiv"] == "Content-Security-Policy" and "default-src 'none'" in policy["content"], name
        rules = dict(rule.split(" ", 1) for rule in policy["content"].split("; "))
        if name.endswith("check/index.html"):  # runs Python, and gets the files of a repository from GitHub
            assert rules["script-src"] == "'self' 'wasm-unsafe-eval'" and rules["worker-src"] == "'self' blob:", name
            assert rules["connect-src"] == "'self' https://api.github.com https://raw.githubusercontent.com", name
        else:
            assert "unsafe" not in policy["content"] and not {"connect-src", "worker-src"} & set(rules), name
        for tag, attrs in tags:
            if tag == "script" or attrs.get("rel") in ("stylesheet", "icon", "preload"):
                assert "//" not in (attrs.get("src") or attrs["href"]), name
    style = files["static/style.css"].decode()
    assert "http" not in style and "@import" not in style
    unsafe = r"innerHTML|insertAdjacentHTML|document\.write|\beval\b|cookie|localStorage"
    assert not re.search(rf"{unsafe}|fetch|https?://", files["static/board.js"].decode())
    assert not re.search(rf"{unsafe}|\bfetch\b|XMLHttpRequest|sendBeacon", files["static/check.js"].decode())
    worker = files["static/worker.js"].decode()
    assert not re.search(rf"{unsafe}|XMLHttpRequest|sendBeacon|WebSocket|method:|body:", worker)  # it asks, and never sends anything along
    assert set(re.findall(r"https?://[\w.]+", worker)) == {"https://api.github.com", "https://raw.githubusercontent.com"}


# --- Links and languages ---

def test_every_internal_link_leads_somewhere(files, pages):
    ids = {name: [a["id"] for _, a in page.tags if "id" in a] for name, page in pages.items()}
    for name, page in pages.items():
        assert len(ids[name]) == len(set(ids[name])), name
        base = next((a["href"] for tag, a in page.tags if tag == "base"), None)
        here = urljoin(site.BASE, base) if base else site.BASE + name.removesuffix("index.html")
        for tag, attrs in page.tags:
            for url in filter(None, (attrs.get("href"), attrs.get("src"))):
                target, anchor = urldefrag(urljoin(here, url))
                if not target.startswith(site.BASE) or tag == "base":
                    assert attrs.get("rel") not in ("stylesheet", "canonical", "alternate"), (name, url)
                    continue
                file = unquote(target.removeprefix(site.BASE).partition("?")[0])
                file += "index.html" if not file or file.endswith("/") else ""
                assert file in files, (name, url)
                assert not anchor or anchor in ids[file], (name, url)


def test_links_in_the_data_lead_somewhere(files, pages):
    ids = {name: {a.get("id") for _, a in page.tags} for name, page in pages.items()}
    urls = [s["url"] for s in json.loads(files["api/v1/sunsets.json"])["sunsets"]]
    urls += re.findall(r"^URL:(.*)$", unfolded(files["sunsets.ics"]), re.M) + [e.get("href") for e in ElementTree.fromstring(files["feed.xml"]).iterfind(".//{*}entry/{*}link")]
    for url in urls:
        assert url.startswith(site.BASE) and url.removeprefix(site.BASE) + "index.html" in files
    for s in json.loads(files["api/v1/sunsets.json"])["sunsets"]:
        assert s["id"] in ids[f"{s['provider']}/index.html"]  # where links pointed until 0.7.0
    for url in re.findall(re.escape(site.BASE) + r"[^)\s,`]+", files["llms.txt"].decode()) + [e.text for e in ElementTree.fromstring(files["sitemap.xml"]).iterfind(".//{*}loc")]:
        file = urldefrag(url)[0].removeprefix(site.BASE)
        assert "PROVIDER" in file or (file + "index.html" if not file or file.endswith("/") else file) in files, url


def test_both_languages_say_everything(pages):
    for key, texts in site.TEXTS.items():
        assert len(texts) == 2 and all(isinstance(x, str) and x.strip() for x in texts), key
        fields = [{f for _, f, _, _ in string.Formatter().parse(x) if f is not None} for x in texts]
        assert fields[0] == fields[1], key
    english = {name for name in pages if not name.startswith("vi/") and name != "404.html"}
    assert {name.removeprefix("vi/") for name in pages if name.startswith("vi/")} == english
    for name in english:
        for lang, file in (("en", name), ("vi", f"vi/{name}")):
            tags = pages[file].tags
            assert next(a["lang"] for tag, a in tags if tag == "html") == lang
            links = {a["hreflang"]: a["href"] for tag, a in tags if tag == "link" and "hreflang" in a}
            at = {"en": site.BASE + name.removesuffix("index.html"), "vi": f"{site.BASE}vi/{name.removesuffix('index.html')}"}
            assert links == at | {"x-default": at["en"]}
            assert next(a["href"] for tag, a in tags if tag == "link" and a.get("rel") == "canonical") == at[lang]


# --- One page for each date ---

def test_a_page_for_each_date():
    here = sunset(id="old-1", title="Old model 1 & co", instead="model-next", find=Find(tokens=("old-model-1-20250101",)))
    built = site.build([provider("one", here, sunset("2027-06", "old-2", title="Old thing", kind="feature")),
                        provider("cloud", sunset("2027-03-01", "same", title="The same on a cloud", find=Find(tokens=("maker.old-model-1-20250101-v1:0", "old-model-1@20250101")))),
                        provider("three", sunset("2027-02-01", "other", title="Another", find=Find(tokens=("old-model-1-20250101-mini",))), sunset("2026-02-01", "gone", effect="unsupported"))], TODAY)
    page = built["one/old-1/index.html"].decode()
    assert "<title>Old model 1 &amp; co: end date 14 Jan 2027 | One</title>" in page
    assert '<p class="lead">Stops on 14 Jan 2027. Use instead: <span>model-next</span>.</p>' in page
    same, _, rest = page.partition("The same model elsewhere")[2].partition("Does your code use it?")
    assert "../../cloud/same/" in same and "../../three/other/" not in same and "../../three/other/" in rest and "../../cloud/same/" not in rest and "../../three/gone/" not in rest
    assert "The same model elsewhere" in built["cloud/same/index.html"].decode() and "The same model elsewhere" not in built["three/other/index.html"].decode()
    other = built["one/old-2/index.html"].decode()
    assert "Stops by the end of Jun 2027." in other and "No scan can tell" in other and "owner/name" not in other
    assert "Support ended on 1 Feb 2026." in built["three/gone/index.html"].decode() and "Đã hết hỗ trợ ngày 01/02/2026." in built["vi/three/gone/index.html"].decode()
    assert built["one/old-1/date.ics"].count(b"BEGIN:VEVENT") == 1 and b"DTSTART;VALUE=DATE:20270114" in built["one/old-1/date.ics"]
    assert f"<loc>{site.BASE}vi/one/old-1/</loc>" in built["sitemap.xml"].decode()


# --- Days ---

@pytest.mark.parametrize("left, effect, state, words", [
    (0, "stops", "last-call", "Stops today"), (1, "stops", "last-call", "Stops in 1 day"), (30, "stops", "last-call", "Stops in 30 days"), (31, "stops", "boarding", "Stops in 31 days"),
    (90, "stops", "boarding", "Stops in 90 days"), (91, "stops", "scheduled", "Stops in 91 days"), (-1, "stops", "departed", "Stopped 1 day ago"), (-147, "stops", "departed", "Stopped 147 days ago"),
    (15, "unsupported", "last-call", "Support ends in 15 days"), (-29, "unsupported", "unsupported", "Support ended 29 days ago"),
    (15, "replaced", "last-call", "Another version answers in 15 days"), (-29, "replaced", "replaced", "Answered by another version since 1 Dec 2026"),
])
def test_state_and_words(left, effect, state, words):
    s = sunset(TODAY + dt.timedelta(left), effect=effect)
    assert (site.state(s, TODAY), site.left_text(s, TODAY)) == (state, words)
    page = Reader(site.build([provider("example", s)], TODAY)["index.html"])
    row = next(a for tag, a in page.tags if tag == "tr" and "data-s" in a)
    assert row["data-s"] == state and row.get("data-e", "stops") == effect and words in page.words
    # the record itself draws the line between soon and later at the same place
    assert {"last-call": "soon", "boarding": "soon", "scheduled": "later"}.get(state, "stopped") == s.status(TODAY)


def test_a_date_without_a_day_never_sounds_exact():
    assert site.left_text(sunset("2027-01"), TODAY) == "Stops within 32 days"
    assert site.left_text(sunset("2026-11"), TODAY) == "Stopped 30+ days ago"
    assert site.left_text(sunset("2026-11", effect="replaced"), TODAY) == "Answered by another version since Nov 2026"
    assert site.show("2027-01", "en") == "Jan 2027" and site.show("2027-01", "vi") == "01/2027"
    assert site.show("2027-01-04", "en") == "4 Jan 2027" and site.show("2027-01-04", "vi") == "04/01/2027"


@pytest.mark.parametrize("day", ["2026-11-01", "2027-01-14"])
@pytest.mark.parametrize("effect", ["unsupported", "replaced"])
def test_what_may_still_answer_is_never_called_stopped(day, effect):
    files = site.build([provider("example", sunset(day, title="Old model", quote=f"old-model | {day}", effect=effect))], TODAY)
    row = re.search(r"<tr role=.row. data-s.*?</tr>", files["index.html"].decode())[0]
    article = re.search(r"<article.*?</article>", files["example/index.html"].decode(), re.S)[0]
    event = unfolded(files["example.ics"]).partition("BEGIN:VEVENT")[2]
    posts = "".join(e.findtext("{*}title") for e in ElementTree.fromstring(files["feed.xml"]).iterfind("{*}entry"))
    near = files["llms.txt"].decode().partition("days from")[2].partition("## Providers")[0]
    vietnamese = re.search(r"<article.*?</article>", files["vi/example/index.html"].decode(), re.S)[0]
    for text in (row, article, event, posts, near):
        assert not re.search(r"\bstop(s|ped)\b|departed", text, re.I), text
    assert "ngừng" not in vietnamese.lower()
    assert "data-s=\"" + (effect if day < "2026-12" else "last-call") in row


def test_the_next_one_is_first_and_the_oldest_last():
    p = provider("example", *(sunset(day, f"s{i}") for i, day in enumerate(["2026-01-01", "2028-01-01", "2026-12-29", "2026-12-30", "2027-01"])))
    assert [s.date for _, s in site.board_order([(p, s) for s in p.sunsets], TODAY)] == ["2026-12-30", "2027-01", "2028-01-01", "2026-12-29", "2026-01-01"]


def test_the_script_gets_the_same_rules(pages):
    for name in ("index.html", "vi/index.html", "example/index.html"):
        page = pages.get(name) or Reader(site.build([provider("example", sunset())], TODAY)[name])
        words = json.loads(next(a["data-board"] for _, a in page.tags if "data-board" in a))
        assert words["limits"] == [30, registry.SOON_DAYS] and tuple(words["states"]) == site.STATES
        used = {a.get("data-e", "stops") for _, a in page.tags if "data-s" in a and ("data-p" in a or "id" in a)}
        assert set(words["phrases"]) == {site.phrase(sunset(day, effect=effect), TODAY)[0] for effect in used
                                         for day in ("2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31", "2027-01-05", "2026-11", "2026-12", "2027-01")} | {
                                             f"{effect}_{x}_1_month" for effect in used for x in ("left", "gone")} | {f"{effect}_left_0_month" for effect in used}
        assert next(a["data-built"] for tag, a in page.tags if tag == "html") == "2026-12-30"


# --- Data for programs ---

def test_json(files):
    data = json.loads(files["api/v1/sunsets.json"])
    assert (data["version"], data["built"], len(data["providers"]), len(data["sunsets"])) == (1, "2026-12-30", 52, 252)
    assert all(tuple(s) == site.FIELDS for s in data["sunsets"])
    assert [s["last_day"] for s in data["sunsets"]] == sorted(s["last_day"] for s in data["sunsets"])
    one = json.loads(files["api/v1/hostile.json"])["sunsets"]
    assert one == [s for s in data["sunsets"] if s["provider"] == "hostile"]
    assert one[0]["title"].startswith("</title><script>") and one[1]["last_day"] == "2027-02-28"
    assert {s["effect"] for s in data["sunsets"]} == set(EFFECTS) and {s["gone"] for s in data["sunsets"]} == {None, "2026-12-30"}
    kept = "Old-1</td><td>`14/01/2027`"
    assert json.loads(site.build([provider("example", sunset(quote=kept))], TODAY)["api/v1/sunsets.json"])["sunsets"][0]["quote"] == kept


def unfolded(content: bytes) -> str:
    return content.decode().replace("\r\n ", "").replace("\r\n", "\n")


def test_calendar(files):
    for name in ("sunsets.ics", "hostile.ics", "empty.ics"):
        raw = files[name]
        assert raw.endswith(b"END:VCALENDAR\r\n") and b"\n" not in raw.replace(b"\r\n", b"") and b"\r" not in raw.replace(b"\r\n", b"")
        assert max(map(len, raw.split(b"\r\n"))) <= 75
        for line in raw.split(b"\r\n"):
            line.decode()  # no character is cut in two
    lines = unfolded(files["sunsets.ics"]).split("\n")
    assert lines.count("BEGIN:VEVENT") == lines.count("END:VEVENT") == 252
    assert all(re.match(r"[A-Z][A-Z-]*[;:]", line) for line in lines if line)
    uids = [line for line in lines if line.startswith("UID:")]
    assert len(set(uids)) == 252
    later = unfolded(site.build([*many(), HOSTILE], TODAY + dt.timedelta(9))["sunsets.ics"])
    assert [line for line in later.split("\n") if line.startswith("UID:")] == uids


def test_calendar_event():
    p = provider("example", sunset(title="A, b; c\\d", instead="new-1", note="Not everywhere."), sunset("2027-01", "month"))
    text = unfolded(site.build([p], TODAY)["example.ics"])
    assert "DTSTART;VALUE=DATE:20270114\nDTEND;VALUE=DATE:20270115\nSUMMARY:Stops: A\\, b\\; c\\\\d (Example)\n" in text
    assert "DESCRIPTION:“old-model-1 | 2027-01-14”\\nhttps://example.com/deprecations\\nUse instead: new-1\\nNot everywhere.\n" in text
    assert "UID:example/old-1@noosforge-laboratory.github.io" in text
    assert "DTSTART;VALUE=DATE:20270131" in text and "Stops by the end of the month: Old" in text


def test_calendar_says_what_happens():
    p = provider("example", sunset("2026-12-01", "a", effect="unsupported"), sunset("2027-01", "b", effect="replaced"), sunset("2027-03-01", "c", gone=TODAY, quote="Old</td><td>2027-03-01"))
    text = unfolded(site.build([p], TODAY)["example.ics"])
    assert re.findall("SUMMARY:(.*)", text) == ["Support ends: Old model 1 (Example)", "Another version answers by the end of the month: Old model 1 (Example)", "Stops: Old model 1 (Example)"]
    assert "DESCRIPTION:“Old | 2027-03-01”" in text and "The page no longer shows this quote. We saw it there until 30 Dec 2026." in text


def test_feed_posts_when_a_date_comes_close():
    p = provider("example", sunset("2027-01-14"), sunset("2026-12-30", "today"), sunset("2028-01-01", "far"))
    titles = [e.findtext("{*}title") for e in ElementTree.fromstring(site.build([p], TODAY)["feed.xml"]).iterfind("{*}entry")]
    assert [x.removeprefix("Old model 1 (Example): ") for x in titles] == ["Stops today", "Stops in 7 days", "Stops in 30 days", "Stops in 30 days", "Stops in 90 days", "Stops in 90 days"]


def test_feed_is_well_formed(files):
    feed = ElementTree.fromstring(files["feed.xml"])
    ids = [e.text for e in feed.iterfind(".//{*}entry/{*}id")]
    dates = [e.text for e in feed.iterfind(".//{*}entry/{*}updated")]
    assert len(ids) == len(set(ids)) == 60 and dates == sorted(dates, reverse=True) and dates[0] <= f"{TODAY}T23"


# --- Details ---

def test_the_date_in_a_quote_is_marked():
    assert site.marked(sunset("2026-08-05", quote="claude-1 | Retired | June 5, 2026 | August 5, 2026")).endswith("| <mark>August 5, 2026</mark>")
    assert site.marked(sunset("2027-01", quote="ends in January 2027 & later")) == "ends in <mark>January 2027</mark> &amp; later"


SOURCE = "https://example.com/deprecations"


@pytest.mark.parametrize("quote, shown, link", [
    ("gone by 14-01, 2027", "gone by 14-01, 2027", "#:~:text=gone%20by%2014%2D01%2C%202027"),
    ("a-1 | x | | 14/01/2027", "a-1 | x | 14/01/2027", "#:~:text=a%2D1,14%2F01%2F2027"),
    ("SaoLa4-medium</td><td>14/01/2027", "SaoLa4-medium | 14/01/2027", "#:~:text=SaoLa4%2Dmedium,14%2F01%2F2027"),
    ("Old</td>\n<td class='x'><b>2027-01-14</b></td></tr>", "Old | 2027-01-14", "#:~:text=Old,2027%2D01%2D14"),
    ("**January 14, 2027**. Existing `base_environment` calls", "January 14, 2027. Existing base_environment calls", "#:~:text=January%2014%2C%202027,calls"),
    ("[v25.0](https://example.com/v25.0) | January 14, 2027", "v25.0 | January 14, 2027", "#:~:text=v25.0,January%2014%2C%202027"),
    ("GET {{domain}}/<version> ends 14/01/2027", "GET {{domain}}/<version> ends 14/01/2027", "#:~:text=GET%20%7B%7Bdomain%7D%7D%2F%3Cversion%3E%20ends%2014%2F01%2F2027"),
])
def test_a_quote_without_its_markup(quote, shown, link):
    s = sunset(quote=quote)
    assert (site.said(quote), site.at_words(s)) == (shown, SOURCE + link)
    assert site.at_words(sunset(quote=quote, source=SOURCE + "#old")) == SOURCE + "#old" + link[1:]
    page = Reader(site.build([provider("example", s)], TODAY)["example/index.html"])
    assert shown in page.words


def test_a_quote_that_left_the_page():
    s = sunset(gone=TODAY, checked=dt.date(2026, 12, 3))
    files = site.build([provider("example", s, sunset("2028-01-01", "old-2"))], TODAY)
    page = Reader(files["example/index.html"])
    assert page.words.count("The page no longer shows this quote. We saw it there until 3 Dec 2026.") == 1
    assert site.at_words(s) == SOURCE and "Checked 30 Dec 2026" in page.words  # a plain link, and it does not count as checked
    assert "đến 03/12/2026" in Reader(files["vi/example/index.html"]).words


def test_packages_are_readable():
    s = sunset(find=Find(packages=("npm:braintree-web<3.2", "maven:com.example:drop-in", "npm:@scope/name")))
    page = Reader(site.build([provider("example", s)], TODAY)["example/index.html"])
    assert "braintree-web before 3.2" in page.words and "com.example:drop-in" in page.words and "@scope/name" in page.words and "npm:" not in page.words


def test_the_home_page_is_light(files):
    used = ["index.html", "static/style.css", "static/board.js", "static/icon.svg", "static/fonts/archivo-latin.woff2", "static/fonts/archivo-vietnamese.woff2"]
    assert sum(len(gzip.compress(files[name])) for name in used) < 80_000


def test_names_the_website_needs_are_refused():
    with pytest.raises(ValueError, match="cannot be called check, vi"):
        site.build([provider("vi"), provider("check")], TODAY)


def test_writing_never_deletes_other_peoples_files(tmp_path):
    built = site.build([provider("example", sunset())], TODAY)
    site.write(built, tmp_path / "out")
    (tmp_path / "out/old").mkdir()
    site.write(built, tmp_path / "out")
    assert {p.relative_to(tmp_path / "out").as_posix() for p in (tmp_path / "out").rglob("*") if p.is_file()} == set(built) and not (tmp_path / "out/old").exists()
    (tmp_path / "mine").mkdir()
    (tmp_path / "mine/notes.txt").write_text("keep")
    with pytest.raises(SystemExit, match="nothing was written"):
        site.write(built, tmp_path / "mine")
    assert (tmp_path / "mine/notes.txt").read_text() == "keep"


def test_the_record_itself_can_be_published():
    record = registry.load_all()
    files = site.build(record, TODAY)
    assert all(f"{p.slug}/index.html" in files for p in record)
