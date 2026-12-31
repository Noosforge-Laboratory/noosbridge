"""Builds the public website from the open record: python site/build.py [--out site/dist] [--today YYYY-MM-DD]

Only the standard library and PyYAML. Interface words are in texts.yaml, looks in static/style.css, behaviour in static/board.js.
The page "Check your code" is the scan itself: browser.py on Python for the browser (runtime.py), started by static/check.js.
Pages hold the numbers of the build day; board.js corrects them for the day the page is opened.
"""
import argparse
import datetime as dt
import hashlib
import io
import json
import pickle
import re
import shutil
import sys
import zipfile
from dataclasses import asdict, replace
from html import escape
from pathlib import Path
from urllib.parse import quote, urlsplit

import yaml

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
import runtime  # noqa: E402

from noosbridge import registry  # noqa: E402
from noosbridge.scan import SKIP_FOLDERS  # noqa: E402

BASE = "https://noosforge-laboratory.github.io/noosbridge/"
REPO = "https://github.com/Noosforge-Laboratory/noosbridge"
COMMAND = f"uvx --from git+{REPO} noosbridge"
LANGS = ("en", "vi")
LAST_CALL = 30  # days; boarding ends where the record says "soon" ends
STATES = ("last-call", "boarding", "scheduled", "departed", registry.UNSUPPORTED, registry.REPLACED)  # the last three are for dates that have passed
MARKS = (90, 30, 7, 0)  # days before a stop date on which the feed gets a post
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
RESERVED = {"api", "check", "data", "vi", "static", "feed", "sunsets"}  # provider pages live at the top, so these names are taken
TEXTS = yaml.safe_load((HERE / "texts.yaml").read_text("utf-8"))
CELL = re.compile(r"\s*(?:</t[dh]>\s*<t[dh][^<>]*>|</?t[dhr][^<>]*>|<br\s*/?>)\s*", re.I)
LINK = re.compile(r"\[([^\[\]]+)\]\(https?://[^()\s]*\)")
MARKUP = re.compile(r"\*\*|`|</?(?:a|b|i|p|em|li|ul|code|span|strong|sup)(?:\s[^<>]*)?>", re.I)
CSP = "default-src 'none'; script-src 'self'{scripts}; style-src 'self'; img-src 'self'; font-src 'self'; base-uri {base}; form-action 'self'{more}"
# "Check your code" runs Python in a worker. The worker is started from a blob, because only then does it live under this policy too:
# the browser itself makes sure that the files of a visitor cannot go anywhere but to this site, which stores nothing, and GitHub, where they come from
CHECKS = {"scripts": " 'wasm-unsafe-eval'", "more": "; worker-src 'self' blob:; connect-src 'self' https://api.github.com https://raw.githubusercontent.com"}
# Control characters break XML and calendars; direction marks can make a line read differently from what it says
UNSAFE = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069\ufffe\uffff\ud800-\udfff]+")


def clean(value):
    if isinstance(value, str):
        return UNSAFE.sub(" ", value)
    return tuple(map(clean, value)) if isinstance(value, tuple) else value


def clean_provider(p: registry.Provider) -> registry.Provider:
    def fix(item):
        return replace(item, **{k: clean(getattr(item, k)) for k in item.__dataclass_fields__})
    return fix(replace(p, sunsets=tuple(fix(replace(s, find=fix(s.find))) for s in p.sunsets)))


# --- Words and dates ---

def raw(lang: str, key: str, **values) -> str:
    return TEXTS[key][LANGS.index(lang)].format(**values)


def t(lang: str, key: str, **values) -> str:
    """Interface words, ready for HTML: the values are escaped too."""
    return escape(TEXTS[key][LANGS.index(lang)]).format(**{k: escape(str(v)) for k, v in values.items()})


def count(lang: str, key: str, n: int) -> str:
    return t(lang, f"{key}_1" if n == 1 else key, n=n)


def show(date, lang: str) -> str:
    y, m, *d = str(date).split("-")
    if lang == "vi":
        return "/".join([*d, m, y])
    return " ".join([*(str(int(x)) for x in d), MONTHS[int(m) - 1], y])


def state(s: registry.Sunset, today: dt.date) -> str:
    """Only what no longer works has departed. The other effects have a state of their own once their day has passed."""
    left = s.days_left(today)
    if left < 0:
        return "departed" if s.effect == registry.STOPS else s.effect
    return "last-call" if left <= LAST_CALL else "boarding" if left <= registry.SOON_DAYS else "scheduled"


def phrase(s: registry.Sunset, today: dt.date) -> tuple[str, int]:
    """Which text says how long, and its number. board.js has the same rule."""
    left = s.days_left(today)
    n = abs(left)
    return f"{s.effect}_{'gone' if left < 0 else 'left'}_{n if n < 2 else 'n'}{'' if len(s.date) == 10 else '_month'}", n


def left_html(lang: str, s: registry.Sunset, today: dt.date) -> str:
    key, n = phrase(s, today)
    return t(lang, key, n="\0", date=show(s.date, lang)).replace("\0", f"<b>{n}</b>")


def left_text(s: registry.Sunset, today: dt.date) -> str:
    key, n = phrase(s, today)
    return raw("en", key, n=n, date=show(s.date, "en"))


def board_order(entries, today: dt.date) -> list:
    """The next one first; after the last one to come, the ones that have passed, latest first."""
    return sorted(entries, key=lambda e: ((left := e[1].days_left(today)) < 0, abs(left), e[0].name.lower(), e[1].title.lower()))


def checked_text(lang: str, entries) -> str:
    days = sorted(s.checked for _, s in entries if not s.gone)  # nothing is left to check for the others
    if not days:
        return ""
    if days[0] == days[-1]:
        return t(lang, "checked", date=show(days[0], lang))
    same = str(days[0])[:7] == str(days[-1])[:7] and lang == "en"  # "28 to 30 Dec 2026"
    return t(lang, "checked_range", first=days[0].day if same else show(days[0], lang), last=show(days[-1], lang))


# --- Links ---

def https(url: str) -> str:
    """The record allows only https. Anything else must never become a link."""
    return escape(url) if url.startswith("https://") else ""


def said(quote_: str) -> str:
    """The quote as people read it: without what a page in HTML or Markdown puts around the words. The JSON keeps every character."""
    text = CELL.sub(" | ", quote_)
    text = MARKUP.sub("", LINK.sub(r"\1", text))
    return re.sub(r"\s*\|(?:\s*\|)*\s*", " | ", text).strip(" |")


def at_words(s: registry.Sunset) -> str:
    """The source, scrolled to the quote in browsers that can (text fragments). Only pieces between markup are asked for,
    because those are on the page whether it shows its markup or not. No link into the page when the words have left it."""
    pieces = [p.strip(" .,;:") for p in re.split(f"{CELL.pattern}|{MARKUP.pattern}|\\||\0", LINK.sub("\0\\1\0", s.quote), flags=re.I)]
    pieces = [quote(p, safe="").replace("-", "%2D") for p in pieces if re.search(r"\w", p)]
    if s.gone or not pieces:
        return s.source
    return s.source + ("" if "#" in s.source else "#") + ":~:text=" + ",".join(dict.fromkeys((pieces[0], pieces[-1])))


def name_html(title: str) -> str:
    """A title whose names, such as gpt-4o-mini, do not break at a hyphen. Very long ones may, or they would not fit on a phone."""
    return re.sub(r"\S+", lambda m: f'<span class="name">{escape(m[0])}</span>' if len(m[0]) <= 24 and re.search(r"-.*\d|\d.*-", m[0]) else escape(m[0]), title)


def marked(s: registry.Sunset) -> str:
    """The quote with the date highlighted: the shortest run of words that the record reads as that date."""
    text = said(s.quote)
    words = list(re.finditer(r"\S+", text))
    for size in range(1, 6):
        for i in range(len(words) - size + 1):
            a, b = words[i].start(), words[i + size - 1].end()
            if s.date in registry.dates_in(text[a:b]):
                b = a + len(text[a:b].rstrip(".,;:)"))
                return f"{escape(text[:a])}<mark>{escape(text[a:b])}</mark>{escape(text[b:])}"
    return escape(text)


def package(name: str) -> tuple[str, str | None]:
    """npm:braintree-web<3.2 -> braintree-web, 3.2"""
    found = registry.PACKAGE.fullmatch(name)
    return (found["name"].partition(":")[2], found["below"]) if found else (name, None)


# --- Pages ---

class Page:
    """One page in one language: where it is and how it reaches the rest of the site."""

    def __init__(self, lang: str, path: str, today: dt.date, static: dict[str, str]):
        self.lang, self.path, self.today, self.static = lang, path, today, static
        self.file = ("vi/" if lang == "vi" else "") + path
        self.top = "../" * self.file.count("/")
        self.en = ' lang="en"' if lang == "vi" else ""  # for texts from the record

    def t(self, key: str, **values) -> str:
        return t(self.lang, key, **values)

    def to(self, path: str, lang: str | None = None) -> str:
        return (self.top + ("vi/" if (lang or self.lang) == "vi" else "") + path) or "./"

    def asset(self, name: str) -> str:
        return f"{self.top}static/{name}?{self.static[name]}"

    def html(self, title: str, about: str, body: str, *, data: str = "", lost: bool = False, checks: bool = False) -> bytes:
        other = "vi" if self.lang == "en" else "en"
        address = {lang: escape(BASE + ("vi/" if lang == "vi" else "") + self.path) for lang in LANGS}
        words = {k: self.t(k) for k in ("skip", "nav", "nav_board", "nav_check", "nav_proof", "nav_data", "nav_code", "made_by", "get_calendar", "get_feed")}
        where = f"""<link rel="canonical" href="{address[self.lang]}">
<link rel="alternate" hreflang="en" href="{address['en']}">
<link rel="alternate" hreflang="vi" href="{address['vi']}">
<link rel="alternate" hreflang="x-default" href="{address['en']}">""" if not lost else f"""<base href="{escape(urlsplit(BASE).path)}">
<meta name="robots" content="noindex">"""
        current = ' aria-current="page"'
        base = "'self'" if lost else "'none'"
        return f"""<!doctype html>
<html lang="{self.lang}" data-built="{self.today}">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{escape(CSP.format(base=base, **(CHECKS if checks else dict(scripts='', more=''))), quote=False)}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{about}">
{where}
<meta name="referrer" content="strict-origin-when-cross-origin">
<meta name="color-scheme" content="light dark">
<meta name="theme-color" media="(prefers-color-scheme: light)" content="#ffd91a">
<meta name="theme-color" media="(prefers-color-scheme: dark)" content="#0e0f0f">
<meta property="og:type" content="website">
<meta property="og:site_name" content="NoosBridge">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{about}">
<meta property="og:url" content="{address[self.lang]}">
<meta property="og:image" content="{BASE}static/preview.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" type="image/svg+xml" href="{self.asset('icon.svg')}">
<link rel="preload" as="font" type="font/woff2" href="{self.top}static/fonts/archivo-latin.woff2" crossorigin>
<link rel="stylesheet" href="{self.asset('style.css')}">
<link rel="alternate" type="application/atom+xml" title="{self.t('site')}" href="{self.top}feed.xml">
{data}<script defer src="{self.asset('board.js')}"></script>
</head>
<body>
<a class="skip" href="#main">{words['skip']}</a>
<header class="top">
<a class="brand" href="{self.to('')}"><img src="{self.asset('icon.svg')}" alt="" width="28" height="28">NoosBridge</a>
<nav aria-label="{words['nav']}">
<a href="{self.to('')}"{current if not self.path and not lost else ''}>{words['nav_board']}</a>
<a href="{self.to('check/')}"{current if self.path == 'check/' else ''}>{words['nav_check']}</a>
<a href="{self.to('')}#proof">{words['nav_proof']}</a>
<a href="{self.to('data/')}"{current if self.path == 'data/' else ''}>{words['nav_data']}</a>
<a href="{REPO}">{words['nav_code']}</a>
<a class="lang" lang="{other}" hreflang="{other}" href="{self.to(self.path, other)}">{t(other, 'lang_name')}</a>
</nav>
</header>
<main id="main" tabindex="-1">
{body}
</main>
<footer class="foot">
<p>{words['made_by']}</p>
<p><a href="{self.top}sunsets.ics">{words['get_calendar']}</a> <a href="{self.top}feed.xml">{words['get_feed']}</a> <a href="{self.top}api/v1/sunsets.json">JSON</a> <a href="{self.top}llms.txt">llms.txt</a> <a href="{REPO}/blob/main/LICENSE">Apache-2.0</a> <span>{self.t('built', date=show(self.today, self.lang))}</span></p>
</footer>
</body>
</html>
""".encode()


def script_words(lang: str, entries) -> str:
    """What board.js needs to say in this language, and the limits of the states."""
    effects = tuple(f"{e}_{part}_" for e in sorted({s.effect for _, s in entries}) for part in ("left", "gone"))
    phrases = {k: raw(lang, k, n="{n}", date="{date}") for k in TEXTS if k.startswith(effects)} if effects else {}
    return escape(json.dumps({"phrases": phrases, "states": {k: raw(lang, k) for k in STATES}, "limits": [LAST_CALL, registry.SOON_DAYS],
                              "shown": raw(lang, "shown", shown="{shown}", n="{n}"), "all": raw(lang, "show_all", n="{n}")}, ensure_ascii=False))


def copy_box(page: Page, command: str) -> str:
    return (f'<div class="copy"><code>{escape(command)}</code><button type="button" class="js" data-done="{page.t("copied")}" data-failed="{page.t("copy_failed")}">'
            f'{page.t("copy")}</button></div>')


def repo_form(page: Page) -> str:
    return (f'<form class="ask js" action="{page.to("check/")}"><input type="text" name="repo" required aria-label="{page.t("way_repo")}" placeholder="{page.t("repo_long")}" '
            f'autocomplete="off" autocapitalize="off" spellcheck="false" enterkeyhint="go"><button>{page.t("check_button")}</button></form>')


def effect(s: registry.Sunset) -> str:
    return "" if s.effect == registry.STOPS else f' data-e="{escape(s.effect)}"'


def own_page(p: registry.Provider, s: registry.Sunset) -> str:
    return f"{p.slug}/{s.id}/"


def entry_link(page: Page, p: registry.Provider, s: registry.Sunset) -> str:
    return f'<a href="{escape(page.to(own_page(p, s)))}"{page.en}>{name_html(s.title)}</a>'


def row(page: Page, p: registry.Provider, s: registry.Sunset) -> str:
    now = state(s, page.today)
    seen = re.sub(r"\W", "", s.title).lower()
    keys = " ".join(k for k in dict.fromkeys((s.id, *s.find.tokens, *(package(x)[0] for x in s.find.packages))) if re.sub(r"\W", "", k).lower() not in seen)
    more = f' data-k="{escape(keys)}"' if keys else ""
    # The roles look redundant, but a table laid out as blocks on a phone stops being a table in some browsers without them
    return (f'<tr role="row" data-s="{now}"{effect(s)} data-p="{escape(p.slug)}" data-c="{escape(p.category)}"{more}>'
            f'<td role="cell"><time datetime="{escape(s.date)}">{show(s.date, page.lang)}</time></td>'
            f'<th role="rowheader" scope="row"><a href="{escape(own_page(p, s))}"{page.en}>{name_html(s.title)}</a></th>'
            f'<td role="cell">{escape(p.name)}</td><td role="cell" class="left">{left_html(page.lang, s, page.today)}</td>'
            f'<td role="cell" class="state"><span>{page.t(now)}</span></td></tr>')


def proof(page: Page, s: registry.Sunset) -> str:
    link = https(at_words(s))
    host = escape(urlsplit(s.source).netloc)
    source = f'<a href="{link}" rel="noopener">{page.t("source")}</a> <span>{host}</span>' if link else f"<span>{escape(s.source)}</span>"
    if s.gone:
        source += f'<p>{page.t("quote_gone", date=show(s.checked, page.lang))}</p>'
    return f'<figure class="proof"><blockquote><p>{marked(s)}</p></blockquote><figcaption>{source}</figcaption></figure>'


def home(page: Page, providers, entries) -> bytes:
    lang, today = page.lang, page.today
    ordered = board_order(entries, today)
    counts = {k: sum(state(s, today) == k for _, s in entries) for k in STATES}
    kinds = [k for k in STATES if k not in registry.EFFECTS or any(s.effect == k for _, s in entries)]
    limits = {"last": LAST_CALL, "last1": LAST_CALL + 1, "soon": registry.SOON_DAYS}
    groups = [(c, sorted((p for p in providers if p.category == c), key=lambda p: p.name.lower())) for c in registry.CATEGORIES]
    groups = [(c, members) for c, members in groups if members]
    options = "".join(f'<option value="{c}">{page.t(c)}</option>' for c, _ in groups)
    names = "".join(f'<optgroup label="{page.t(c)}">' + "".join(f'<option value="{escape(p.slug)}">{escape(p.name)}</option>' for p in members if p.sunsets) + "</optgroup>"
                    for c, members in groups if any(p.sunsets for p in members))
    states = "".join(f'<label data-s="{k}"><input type="checkbox" name="status" value="{k}"><span class="state"><span>{page.t(k)}</span></span>'
                     f'<span class="means">{page.t(k + "_means", **limits)}</span><b>{counts[k]}</b></label>' for k in kinds)
    listed = "".join(f'<div><h3>{page.t(c)}</h3><ul>' + "".join(f'<li><a href="{escape(p.slug)}/">{escape(p.name)}</a> {len(p.sunsets)}</li>' for p in members) + "</ul></div>"
                     for c, members in groups)
    example = ""
    if s := next((s for _, s in ordered if s.effect == registry.STOPS and not s.gone), None):
        example = f'<p>{page.t("proof_example", title=s.title)}</p>{proof(page, s)}'
    body = f"""<div class="mast">
<h1>{page.t('site')}</h1>
<div><p class="lead">{page.t('lead')}</p>
<ul class="facts"><li>{count(lang, 'n_providers', len(providers))}</li><li>{count(lang, 'n_entries', len(entries))}</li><li>{checked_text(lang, entries)}</li></ul></div>
</div>
<section class="check" aria-labelledby="check">
<div><h2 id="check">{page.t('check_title')}</h2><p>{page.t('check_text')} <a href="{page.to('check/')}">{page.t('check_own')}</a></p></div>
<div>{repo_form(page)}
{copy_box(page, COMMAND)}</div>
</section>
<form class="filters js" role="search" aria-label="{page.t('filters')}">
<label class="field find"><span>{page.t('search')}</span><input type="search" name="q" placeholder="{page.t('search_hint')}" autocomplete="off" autocapitalize="off" spellcheck="false" enterkeyhint="search"></label>
<label class="field"><span>{page.t('category')}</span><select name="category"><option value="">{page.t('all_categories')}</option>{options}</select></label>
<label class="field"><span>{page.t('provider')}</span><select name="provider"><option value="">{page.t('all_providers')}</option>{names}</select></label>
<fieldset data-states="{len(kinds)}"><legend>{page.t('status')}</legend>{states}</fieldset>
</form>
<div class="bar"><p id="shown" role="status">{page.t('shown', shown=len(entries), n=len(entries))}</p>
<p><a href="{page.top}sunsets.ics">{page.t('get_calendar')}</a> <a href="{page.top}feed.xml">{page.t('get_feed')}</a> <a href="{page.top}api/v1/sunsets.json">{page.t('get_json')}</a></p></div>
<table class="board" role="table">
<caption class="sr">{page.t('table')}</caption>
<thead role="rowgroup"><tr role="row"><th role="columnheader" scope="col">{page.t('col_date')}</th><th role="columnheader" scope="col">{page.t('col_what')}</th><th role="columnheader" scope="col">{page.t('provider')}</th><th role="columnheader" scope="col">{page.t('col_left')}</th><th role="columnheader" scope="col">{page.t('status')}</th></tr></thead>
<tbody role="rowgroup" data-board="{script_words(lang, entries)}">
{chr(10).join(row(page, p, s) for p, s in ordered)}
</tbody>
</table>
<div class="none" hidden><p>{page.t('none')}</p><button type="button">{page.t('clear')}</button></div>
<button type="button" class="more" hidden></button>
<section class="about" id="proof">
<h2>{page.t('proof_title')}</h2>
<div><p>{page.t('proof_text')}</p>{example}</div>
</section>
<section class="about" id="add">
<h2>{page.t('add_title')}</h2>
<div><p>{page.t('add_text')}</p><p><a href="{REPO}/blob/main/docs/SUNSETS.md">{page.t('add_link')}</a></p></div>
</section>
<section class="about" id="providers">
<h2>{page.t('providers_title')}</h2>
<div><p>{page.t('providers_text')}</p><div class="providers">{listed}</div></div>
</section>"""
    data = f"""<link rel="alternate" type="text/calendar" title="{page.t('get_calendar')}" href="{page.top}sunsets.ics">
<link rel="alternate" type="application/json" title="JSON" href="{page.top}api/v1/sunsets.json">
"""
    return page.html(page.t("home_title"), page.t("lead"), body, data=data)


def stop(page: Page, s: registry.Sunset, heading: str, *, id: str = "", places: str = "") -> str:
    """One stop date with its proof. places: where it is used, for the answer to "Check your code"; somebody who reads that knows its names."""
    now = state(s, page.today)
    codes = "".join(f"<li><code>{escape(x)}</code></li>" for x in (*s.find.tokens, *s.find.urls))
    codes += "".join(f"<li><code>{escape(name)}</code>{' ' + page.t('before', version=below) if below else ''}</li>" for name, below in map(package, s.find.packages))
    facts = [("used_in", places), ("kind", not places and page.t(s.kind)), ("instead", s.instead and f"<strong{page.en}>{escape(s.instead)}</strong>"), ("note", s.note and f"<span{page.en}>{escape(s.note)}</span>"),
             ("in_code", codes and not places and f"<ul>{codes}</ul>"), ("checked_on", not s.gone and show(s.checked, page.lang))]
    lines = "".join(f"<div><dt>{page.t(k)}</dt><dd>{v}</dd></div>" for k, v in facts if v)
    return f"""<article class="stop"{f' id="{escape(id)}"' if id else ''} data-s="{now}"{effect(s)}>
<div class="when"><time datetime="{escape(s.date)}">{show(s.date, page.lang)}</time><p class="left">{left_html(page.lang, s, page.today)}</p><p class="state"><span>{page.t(now)}</span></p></div>
<div class="what"><h2>{heading}</h2>
{proof(page, s)}
<dl>{lines}</dl></div>
</article>"""


def provider_page(page: Page, p: registry.Provider) -> bytes:
    lang, slug = page.lang, escape(p.slug)
    entries = [(p, s) for s in p.sunsets]
    link = https(p.homepage)
    pages = "".join(f'<li><a href="{https(u)}" rel="noopener">{escape(u.removeprefix("https://"))}</a></li>' for u in p.pages if https(u))
    checked = checked_text(lang, entries)
    body = f"""<div class="mast small">
<h1>{escape(p.name)}</h1>
<div><p class="lead">{page.t('provider_about', name=p.name)}</p>
<ul class="facts"><li>{count(lang, 'n_entries', len(entries))}</li>{f'<li>{checked}</li>' if checked else ''}<li><a href="{page.to('')}?category={escape(p.category)}">{page.t(p.category) if p.category in TEXTS else escape(p.category)}</a></li>{f'<li><a href="{link}" rel="noopener">{escape(urlsplit(p.homepage).netloc)}</a></li>' if link else ''}</ul></div>
</div>
<div class="bar"><p><a href="{page.to('')}">{page.t('nav_board')}</a></p><p><a href="{page.top}{slug}.ics">{page.t('get_calendar')}</a> <a href="{page.top}api/v1/{slug}.json">{page.t('get_json')}</a></p></div>
<div class="stops" data-board="{script_words(lang, entries)}">
{chr(10).join(stop(page, s, entry_link(page, p, s), id=s.id) for _, s in board_order(entries, page.today))}
</div>
{'' if entries else f'<p class="none">{page.t("provider_none", name=p.name)}</p>'}
<section class="about"><h2>{page.t('pages_read')}</h2><ul class="pages">{pages}</ul></section>"""
    data = f"""<link rel="alternate" type="text/calendar" title="{escape(p.name)}" href="{page.top}{slug}.ics">
<link rel="alternate" type="application/json" title="{escape(p.name)}" href="{page.top}api/v1/{slug}.json">
"""
    return page.html(page.t("provider_title", name=p.name), page.t("provider_about", name=p.name), body, data=data)


def when_words(lang: str, s: registry.Sunset, today: dt.date) -> str:
    """Stops on 1 Dec 2026. Stopped by the end of Jan 2026."""
    exact = len(s.date) == 10
    return t(lang, f"{s.effect}_{'was' if s.days_left(today) < 0 else 'is'}", when=raw(lang, "on_day" if exact else "in_month", date=show(s.date, lang)))


def model_names(s: registry.Sunset) -> set[str]:
    """Without what a platform puts around them: anthropic.claude-opus-4-1-20250805-v1:0 and claude-opus-4-1@20250805 are the same model."""
    return {re.sub(r"^[a-z][a-z0-9]*\.(?=[a-z])|-v\d+(?::\d+)?$", "", t).replace("@", "-") for t in s.find.tokens} if s.kind == "model" else set()


def listed(page: Page, entries, names: bool) -> str:
    return '<ul class="dates">' + "".join(
        f'<li><time datetime="{escape(s.date)}">{show(s.date, page.lang)}</time> <span>{entry_link(page, p, s)}{f" <small>{escape(p.name)}</small>" if names else ""}</span></li>' for p, s in entries) + "</ul>"


def entry_page(page: Page, p: registry.Provider, s: registry.Sunset, entries) -> bytes:
    """One date, for somebody who asked a search engine when this one thing ends."""
    lang, today = page.lang, page.today
    when = when_words(lang, s, today)
    about = when + (f" {page.t('use_instead', instead=s.instead.rstrip('.'))}" if s.instead else "")
    lead = when
    if s.instead:
        lead += " " + page.t("use_instead", instead="\0").replace("\0", f"<span{page.en}>{name_html(s.instead.rstrip('.'))}</span>")
    twins = [e for e in entries if e[0] is not p and model_names(e[1]) & model_names(s)]
    others = sorted((e for e in entries if e[0] is p and e[1] is not s), key=lambda e: (abs((e[1].day - s.day).days), e[1].id))[:8]
    near = sorted((e for e in entries if e[0] is not p and e not in twins and e[1].days_left(today) >= 0), key=lambda e: (abs((e[1].day - max(s.day, today)).days), e[0].slug, e[1].id))[:6]
    order = lambda some: sorted(some, key=lambda e: (e[1].day, e[1].title.lower()))  # noqa: E731
    seen = any((s.find.tokens, s.find.urls, s.find.packages))
    look = f"""<p>{page.t('entry_check')}</p>{repo_form(page)}<p><a href="{page.to('check/')}">{page.t('entry_check_more')}</a></p>""" if seen else f"<p>{page.t('entry_unseen')}</p>"
    body = f"""<div class="mast small{' long' if len(s.title) > 28 else ''}">
<h1{page.en}>{name_html(s.title)}</h1>
<div><p class="lead">{lead}</p>
<ul class="facts"><li><a href="{page.to(p.slug + '/')}">{escape(p.name)}</a></li><li>{page.t(p.category) if p.category in TEXTS else escape(p.category)}</li></ul></div>
</div>
<div class="bar"><p><a href="{page.to('')}">{page.t('nav_board')}</a></p><p><a href="{page.top}{escape(own_page(p, s))}date.ics">{page.t('entry_calendar')}</a></p></div>
<div class="stops" data-board="{script_words(lang, [(p, s)])}">
{stop(page, s, page.t('says', name=p.name))}
</div>
{f'<section class="about"><h2>{page.t("twins_title")}</h2><div><p>{page.t("twins_text")}</p>{listed(page, order(twins), True)}</div></section>' if twins else ''}
<section class="about"><h2>{page.t('check_title_one')}</h2><div>{look}</div></section>
{f'<section class="about"><h2>{page.t("more_of", name=p.name)}</h2><div>{listed(page, order(others), False)}<p><a href="{page.to(p.slug + "/")}">{page.t("all_of", n=len(p.sunsets), name=p.name)}</a></p></div></section>' if others else ''}
{f'<section class="about"><h2>{page.t("near_title")}</h2><div>{listed(page, order(near), True)}</div></section>' if near else ''}"""
    end = page.t(f"title_{s.effect}", date=show(s.date, lang))
    return page.html(f"{escape(s.title)}: {end} | {escape(p.name)}", f"{about} {page.t('entry_about', name=p.name)}", body,
                     data=f'<link rel="alternate" type="text/calendar" title="{escape(s.title)}" href="{page.top}{escape(own_page(p, s))}date.ics">\n')


FIELDS = ("provider", "id", "title", "kind", "date", "last_day", "effect", "quote", "source", "checked", "gone", "instead", "note", "find", "url")
JQ = f"""curl -s {BASE}api/v1/sunsets.json |
  jq -r '.sunsets[] | select(.last_day >= (now | todate[:10]) and .last_day <= (now + {registry.SOON_DAYS} * 86400 | todate[:10])) | [.last_day, .provider, .title] | @tsv'"""


def data_page(page: Page, providers) -> bytes:
    p = max(providers, key=lambda p: len(p.sunsets), default=None)
    files = [("api/v1/sunsets.json", page.t("file_all")), ("sunsets.ics", page.t("file_ics")), ("feed.xml", page.t("file_feed")), ("llms.txt", page.t("file_llms"))]
    if p:
        files[1:1] = [(f"api/v1/{p.slug}.json", page.t("file_one", name=p.name))]
        files[3:3] = [(f"{p.slug}.ics", page.t("file_ics_one"))]
    body = f"""<div class="mast small">
<h1>{page.t('data_title')}</h1>
<div><p class="lead">{page.t('data_about')}</p></div>
</div>
<section class="about"><h2>{page.t('data_files')}</h2><dl class="fields">{''.join(f'<div><dt><a href="{page.top}{escape(f)}">{escape(f)}</a></dt><dd>{what}</dd></div>' for f, what in files)}</dl></section>
<section class="about"><h2>{page.t('data_fields')}</h2><div><dl class="fields">{''.join(f'<div><dt><code>{f}</code></dt><dd>{page.t("f_" + f)}</dd></div>' for f in FIELDS)}</dl>
<p>{page.t('data_days')}</p><p>{page.t('data_stable')}</p></div></section>
<section class="about"><h2>{page.t('data_example')}</h2>{copy_box(page, JQ)}</section>"""
    return page.html(f"{page.t('data_title')} | {page.t('site')}", page.t("data_about"), body)


STEPS = """on: [push, pull_request]
permissions: {contents: read}
jobs:
  departures:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v7
      - uses: Noosforge-Laboratory/noosbridge@v0
        with: {fail-within: 30}"""


def check_page(page: Page) -> bytes:
    """The scan in the browser. static/check.js asks, static/worker.js answers with what site/browser.py draws."""
    words = escape(json.dumps({k: TEXTS[f"js_{k}"][LANGS.index(page.lang)] for k in ("start", "look", "list", "read", "missing", "limit", "empty", "offline", "failed", "name")}, ensure_ascii=False))
    about = page.t("check_about")
    body = f"""<div class="mast small">
<h1>{page.t('check_page')}</h1>
<div><p class="lead">{about}</p></div>
</div>
<noscript><p class="none">{page.t('check_script')}</p></noscript>
<div class="ways js" data-worker="{page.asset('worker.js')}" data-engine="{page.asset('engine.zip')}" data-runtime="{page.top}{runtime.FOLDER}" data-skip="{' '.join(sorted(SKIP_FOLDERS))}" data-words="{words}">
<form class="repo"><h2><label for="repo">{page.t('way_repo')}</label></h2>
<div class="ask"><input id="repo" name="repo" type="text" required placeholder="{page.t('repo_hint')}" autocomplete="off" autocapitalize="off" spellcheck="false" enterkeyhint="go"><button>{page.t('check_button')}</button></div>
<p>{page.t('way_repo_text')}</p></form>
<div class="folder"><h2>{page.t('way_folder')}</h2>
<button type="button">{page.t('folder_button')}</button><input type="file" webkitdirectory multiple hidden>
<p>{page.t('way_folder_text')}</p></div>
<form class="text"><h2><label for="text">{page.t('way_text')}</label></h2>
<textarea id="text" name="text" rows="6" required spellcheck="false" autocomplete="off" autocapitalize="off" placeholder="{page.t('text_hint')}"></textarea>
<div><button>{page.t('check_button')}</button></div></form>
</div>
<div class="busy" hidden><p role="status"></p><progress></progress></div>
<section class="answer" hidden></section>
<section class="about share" hidden><h2>{page.t('share_title')}</h2><div><p>{page.t('share_text')}</p>{copy_box(page, BASE)}</div></section>
<section class="about"><h2>{page.t('guard_title')}</h2><div><p>{page.t('guard_text')}</p>{copy_box(page, STEPS)}<p>{page.t('guard_local')}</p>{copy_box(page, COMMAND)}</div></section>
<section class="about"><h2>{page.t('inside_title')}</h2><div><p>{page.t('inside_text')}</p><p>{page.t('inside_policy')}</p>
<p class="links"><a href="{REPO}/blob/main/site/browser.py">{page.t('inside_code')}</a> <a href="https://github.com/pyodide/pyodide/tree/{runtime.VERSION}">Pyodide {runtime.VERSION}, MPL-2.0</a></p></div></section>"""
    return page.html(f"{page.t('check_page')} | {page.t('site')}", about, body, checks=True, data=f"""<script defer src="{page.asset('check.js')}"></script>
""")


def engine(providers) -> bytes:
    """What the browser needs for the scan: the package without its commands, the pages' own functions and the record."""
    import yaml
    parts = {f"noosbridge/{name}.py": HERE.parent / f"noosbridge/{name}.py" for name in ("__init__", "names", "openapi", "registry", "scan", "sunsets", "vendors", "watch")}
    parts |= {name: HERE / name for name in ("browser.py", "build.py", "runtime.py", "texts.yaml")}
    parts |= {f"yaml/{f.name}": f for f in sorted(Path(yaml.__file__).parent.glob("*.py"))}
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as out:
        for name, content in [*((name, file.read_bytes()) for name, file in parts.items()), ("record.pickle", pickle.dumps(tuple(providers), 5))]:
            entry = zipfile.ZipInfo(name)  # with a fixed date, so that the same content gives the same address
            entry.compress_type = zipfile.ZIP_DEFLATED
            out.writestr(entry, content)
    return packed.getvalue()


def lost_page(today: dt.date, static) -> bytes:
    page = Page("en", "", today, static)
    parts = "".join(f'<div{f" lang={lang!r}" if lang != "en" else ""}><p class="lead">{t(lang, "lost_text")}</p><p><a href="{page.to("", lang)}">{t(lang, "nav_board")}</a></p></div>'.replace("'", '"')
                    for lang in LANGS)
    return page.html(t("en", "lost_title"), t("en", "lost_text"), f'<div class="mast small lost"><h1>{t("en", "lost_title")}</h1><div>{parts}</div></div>', lost=True)


# --- Data for programs ---

def as_data(p: registry.Provider, s: registry.Sunset) -> dict:
    return {"provider": p.slug, "id": s.id, "title": s.title, "kind": s.kind, "date": s.date, "last_day": s.day.isoformat(), "effect": s.effect, "quote": s.quote,
            "source": s.source, "checked": str(s.checked), "gone": s.gone and str(s.gone), "instead": s.instead, "note": s.note, "find": asdict(s.find), "url": f"{BASE}{own_page(p, s)}"}


def json_file(providers, today: dt.date) -> bytes:
    return (json.dumps({
        "version": 1, "built": str(today), "about": f"{BASE}data/", "license": "Apache-2.0",
        "providers": [{"slug": p.slug, "name": p.name, "category": p.category, "country": p.country, "homepage": p.homepage, "pages": p.pages, "url": f"{BASE}{p.slug}/"} for p in providers],
        "sunsets": [as_data(p, s) for p, s in sorted(((p, s) for p in providers for s in p.sunsets), key=lambda e: (e[1].day, e[0].slug, e[1].id))],
    }, ensure_ascii=False, indent=1) + "\n").encode()


# What happens, written before the title so that it fits "Tracking API" as well as "Versions 1 and 2"
HAPPENS = {registry.STOPS: "Stops", registry.UNSUPPORTED: "Support ends", registry.REPLACED: "Another version answers"}


def ics_text(text: str) -> str:
    return re.sub(r"([\\;,])", r"\\\1", text).replace("\n", "\\n")


def fold(line: str) -> str:
    """RFC 5545: at most 75 bytes on a line, never cutting a character in two."""
    out, size = [], 0
    for char in line:
        width = len(char.encode())
        if size + width > 75:
            out.append("\r\n ")
            size = 1
        out.append(char)
        size += width
    return "".join(out)


def calendar_file(name: str, entries) -> bytes:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Noosforge Laboratory//NoosBridge//EN", "CALSCALE:GREGORIAN", "METHOD:PUBLISH", f"NAME:{ics_text(name)}",
             f"X-WR-CALNAME:{ics_text(name)}", "REFRESH-INTERVAL;VALUE=DURATION:P1D", "X-PUBLISHED-TTL:P1D"]
    for p, s in sorted(entries, key=lambda e: (e[1].day, e[0].slug, e[1].id)):
        by = "" if len(s.date) == 10 else " by the end of the month"
        about = [f"“{said(s.quote)}”", s.source] + [raw("en", "quote_gone", date=show(s.checked, "en"))] * bool(s.gone) + [f"Use instead: {s.instead}"] * bool(s.instead) + [s.note] * bool(s.note)
        lines += ["BEGIN:VEVENT", f"UID:{p.slug}/{s.id}@{urlsplit(BASE).netloc}", f"DTSTAMP:{s.checked:%Y%m%d}T000000Z", f"DTSTART;VALUE=DATE:{s.day:%Y%m%d}",
                  f"DTEND;VALUE=DATE:{s.day + dt.timedelta(1):%Y%m%d}", f"SUMMARY:{ics_text(f'{HAPPENS[s.effect]}{by}: {s.title} ({p.name})')}", f"DESCRIPTION:{ics_text(chr(10).join(about))}",
                  f"URL:{BASE}{own_page(p, s)}", f"CATEGORIES:{ics_text(p.category)}", "TRANSP:TRANSPARENT", "END:VEVENT"]
    return ("\r\n".join(map(fold, [*lines, "END:VCALENDAR"])) + "\r\n").encode()


def feed_file(entries, today: dt.date) -> bytes:
    """One post each time a stop date comes within reach. It needs no memory of earlier builds: the posts follow from the dates."""
    posts = sorted(((s.day - dt.timedelta(mark), mark, p, s) for p, s in entries for mark in MARKS), key=lambda x: (x[0], x[2].slug, x[3].id), reverse=True)
    posts = [x for x in posts if x[0] <= today][:60]

    def post(when, mark, p, s):
        url = f"{BASE}{own_page(p, s)}"
        more = f" Use instead: {s.instead}." if s.instead else ""
        return f"""<entry>
<id>tag:noosforge-laboratory.github.io,2026:{escape(p.slug)}/{escape(s.id)}/{s.date}/{mark}</id>
<title>{escape(f'{s.title} ({p.name}): {left_text(s, when)}')}</title>
<link href="{escape(url)}"/>
<published>{when}T00:00:00Z</published>
<updated>{when}T00:00:00Z</updated>
<category term="{escape(p.category)}"/>
<summary>{escape(f'{show(s.date, "en")}. “{said(s.quote)}” {s.source}{more}')}</summary>
</entry>
"""
    return f"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="en">
<id>{BASE}</id>
<title>{t('en', 'site')}</title>
<subtitle>{t('en', 'file_feed')}</subtitle>
<link href="{BASE}"/>
<link rel="self" type="application/atom+xml" href="{BASE}feed.xml"/>
<updated>{posts[0][0] if posts else today}T00:00:00Z</updated>
<author><name>Noosforge Laboratory</name><uri>{REPO}</uri></author>
{''.join(post(*x) for x in posts)}</feed>
""".encode()


def llms_file(providers, entries, today: dt.date) -> bytes:
    near = [f"- {s.date} {HAPPENS[s.effect]}: [{s.title}]({BASE}{own_page(p, s)}) ({p.name})" + (f". Use instead: {s.instead}" if s.instead else "")
            for p, s in board_order(entries, today) if 0 <= s.days_left(today) <= registry.SOON_DAYS]
    return f"""# API departures, by NoosBridge

> {raw('en', 'lead')}

Read the JSON rather than the pages. Compare `last_day` with today's date yourself: this file was built on {today}.
A missing entry does not prove that something keeps running. Quote `quote` and link `source` when you tell somebody a date.
Read `effect` before you say that something stops: for `unsupported` and `replaced`, calls may still get an answer.

## Data

- [Everything]({BASE}api/v1/sunsets.json): `providers` and `sunsets`, sorted by date
- One provider: {BASE}api/v1/PROVIDER.json, with the names listed below
- [Calendar]({BASE}sunsets.ics) and {BASE}PROVIDER.ics
- [Feed]({BASE}feed.xml): {raw('en', 'file_feed')}

## Fields of an entry in `sunsets`

{chr(10).join(f"- `{f}`: {raw('en', 'f_' + f)}" for f in FIELDS)}

## Check source code

`{COMMAND}` looks for these names in a project. The code never leaves the machine.
A person without a terminal can use [Check your code]({BASE}check/) in a browser. With `?repo=OWNER/NAME` at its end, the address checks that public repository on GitHub.

## The {registry.SOON_DAYS} days from {today}

{chr(10).join(near) or 'Nothing on the record.'}

## Providers

{chr(10).join(f"- [{p.name}]({BASE}api/v1/{p.slug}.json): {p.category}, {len(p.sunsets)}" for p in providers)}

## Optional

- [How entries are written and checked]({REPO}/blob/main/docs/SUNSETS.md)
- [Source code]({REPO})
""".encode()


def sitemap(paths) -> bytes:
    def url(lang, path):
        return escape(BASE + ("vi/" if lang == "vi" else "") + path)
    links = {path: "".join(f'<xhtml:link rel="alternate" hreflang="{lang}" href="{url(lang, path)}"/>' for lang in LANGS) for path in paths}
    return ('<?xml version="1.0" encoding="utf-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">\n'
            + "".join(f"<url><loc>{url(lang, path)}</loc>{links[path]}</url>\n" for path in paths for lang in LANGS) + "</urlset>\n").encode()


# --- Everything together ---

def build(providers, today: dt.date) -> dict[str, bytes]:
    """Path in the site -> its content."""
    providers = sorted(map(clean_provider, providers), key=lambda p: p.slug)
    if taken := RESERVED & {p.slug for p in providers}:
        raise ValueError(f"a provider cannot be called {', '.join(sorted(taken))}: the website uses that address")
    entries = [(p, s) for p in providers for s in p.sunsets]
    static = {f.relative_to(HERE / "static").as_posix(): f.read_bytes() for f in sorted((HERE / "static").rglob("*")) if f.is_file()}
    static["icon.svg"] = (HERE.parent / "noosbridge/data/web/icon.svg").read_bytes()
    static["engine.zip"] = engine(providers)
    marks = {name: hashlib.sha256(content).hexdigest()[:8] for name, content in static.items()}  # so that a new page never meets an old style
    files = {f"static/{name}": content for name, content in static.items()}
    for lang in LANGS:
        def page(path):
            return Page(lang, path, today, marks)  # noqa: B023
        at = "vi/" if lang == "vi" else ""
        files[f"{at}index.html"] = home(page(""), providers, entries)
        files[f"{at}data/index.html"] = data_page(page("data/"), providers)
        files[f"{at}check/index.html"] = check_page(page("check/"))
        for p in providers:
            files[f"{at}{p.slug}/index.html"] = provider_page(page(f"{p.slug}/"), p)
            for s in p.sunsets:
                files[f"{at}{own_page(p, s)}index.html"] = entry_page(page(own_page(p, s)), p, s, entries)
    for p in providers:
        files[f"api/v1/{p.slug}.json"] = json_file([p], today)
        files[f"{p.slug}.ics"] = calendar_file(f"API departures: {p.name}", [(p, s) for s in p.sunsets])
        files |= {f"{own_page(p, s)}date.ics": calendar_file(s.title, [(p, s)]) for s in p.sunsets}
    return files | {
        "api/v1/sunsets.json": json_file(providers, today), "sunsets.ics": calendar_file("API departures", entries), "feed.xml": feed_file(entries, today),
        "llms.txt": llms_file(providers, entries, today), "sitemap.xml": sitemap(["", "check/", "data/", *(f"{p.slug}/" for p in providers), *(own_page(p, s) for p, s in entries)]),
        "robots.txt": f"User-agent: *\nAllow: /\n\nSitemap: {BASE}sitemap.xml\n".encode(), "404.html": lost_page(today, marks),
    }


def write(files: dict[str, bytes], out: Path) -> None:
    if out.exists() and any(out.iterdir()):
        if not (out / "api/v1/sunsets.json").is_file():
            raise SystemExit(f"{out} has other files in it, so nothing was written")
        shutil.rmtree(out)
    for name, content in files.items():
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        (out / name).write_bytes(content)


def main() -> None:
    args = argparse.ArgumentParser(description="Build the website of the open record")
    args.add_argument("--out", type=Path, default=HERE / "dist")
    args.add_argument("--today", type=dt.date.fromisoformat, default=dt.datetime.now(dt.UTC).date(), help="build as if it were this day")
    args = args.parse_args()
    providers = registry.load_all()
    if wrong := [line for p in providers for line in registry.problems(p)]:
        raise SystemExit("The record has mistakes, so the website was not built:\n" + "\n".join(wrong))
    files = build(providers, args.today) | runtime.files()
    write(files, args.out)
    print(f"{len(files)} files in {args.out}: {len(providers)} providers, {sum(len(p.sunsets) for p in providers)} dates, as of {args.today}")


if __name__ == "__main__":
    main()
