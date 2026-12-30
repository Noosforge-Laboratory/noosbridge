"""Tools for people who keep the open record. They read public pages, slowly and within robots.txt.

  python tools/sunsets.py read URL [--grep REGEX] [--dates] [--around N]   a page as the checker sees it, with line numbers
  python tools/sunsets.py check [PROVIDER ...] [--offline]                 every entry against its source page
  python tools/sunsets.py daily --out report.md                            what a person should look at today
"""
import argparse
import datetime as dt
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from noosbridge import registry, watch  # noqa: E402
from noosbridge.drafts import Source  # noqa: E402

NEAR = 80  # lines between a quote and the names it covers: one table or section
REASONS = {"máy chủ": "the server refused or did not answer", "robots.txt": "robots.txt does not allow it", "JavaScript": "the page has no text without JavaScript or a login",
           "đăng nhập": "the page needs a login", "không phải https": "the page moved to an address without https"}


def fetch(urls) -> dict[str, Source | str]:
    """url -> its text, or the reason it could not be read. Hosts in parallel, one request at a time for each host."""
    hosts: dict[str, list[str]] = {}
    for url in dict.fromkeys(urls):
        hosts.setdefault(urlsplit(url).hostname, []).append(url)

    def work(group):
        web, out = watch.Web(), {}
        for url in group:
            try:
                final, reply = web.get(url)
                out[url] = Source(url, watch.read(url, final, reply), url)
            except watch.Unreadable as e:
                out[url] = next((en for vi, en in REASONS.items() if vi in str(e)), str(e))
        return out
    with ThreadPoolExecutor(12) as pool:
        return {k: v for part in pool.map(work, hosts.values()) for k, v in part.items()}


def _lines_with(source: Source, text: str) -> list[int]:
    pattern = re.compile(r"(?<![\w.-])" + re.escape(text) + r"(?![\w-]|\.\w)", re.IGNORECASE)
    return [i for i, line in enumerate(source.text.split("\n")) if pattern.search(line)]


def check_entry(s: registry.Sunset, page: Source | str) -> list[str]:
    if isinstance(page, str):
        return [f"could not read {s.source}: {page}"]
    if not (quote := page.find(s.quote)):
        return [f"the quote is not on {s.source}"]
    lines = page.text.split("\n")
    at = [i for i, line in enumerate(lines) if quote in line]
    out = []
    for name in (*s.find.tokens, *(p.partition(":")[2] for p in s.find.packages)):
        where = _lines_with(page, name)
        if not where:
            out.append(f"{name} is not on {s.source}")
        elif min(abs(a - b) for a in at for b in where) > NEAR:
            out.append(f"{name} is more than {NEAR} lines away from the quote")
    return out


def check(args) -> int:
    chosen = [p for p in registry.load_all() if not args.providers or p.slug in args.providers]
    if missing := set(args.providers) - {p.slug for p in chosen}:
        raise SystemExit(f"no file for {', '.join(sorted(missing))}")
    found = [x for p in chosen for x in registry.problems(p)]
    if not args.offline:
        pages = fetch([u for p in chosen for u in (*p.pages, *(s.source for s in p.sunsets))])
        found += [f"{p.slug}/{s.id}: {x}" for p in chosen for s in p.sunsets for x in check_entry(s, pages[s.source])]
        found += [f"{p.slug}: could not read {u}: {pages[u]}" for p in chosen for u in p.pages if isinstance(pages[u], str)]
    for line in found:
        print(line)
    today = dt.date.today()
    entries = [s for p in chosen for s in p.sunsets]
    print(f"{len(chosen)} providers, {len(entries)} entries ({sum(s.days_left(today) >= 0 for s in entries)} still ahead), {len(found)} problems")
    return 1 if found else 0


def read(args) -> int:
    page = fetch([args.url])[args.url]
    if isinstance(page, str):
        print(f"could not read: {page}")
        return 1
    today, lines = dt.date.today(), page.text.split("\n")
    keep = set()
    for i, line in enumerate(lines):
        future = any(d >= f"{today:%Y-%m}" for d in registry.dates_in(line))
        if (not args.grep or re.search(args.grep, line, re.I)) and (not args.dates or future):
            keep.update(range(i - args.around, i + args.around + 1))
    shown = [i for i in range(len(lines)) if i in keep]
    for i in shown[:args.limit]:
        print(f"{i + 1}: {lines[i][:400]}")
    print(f"{len(shown)} of {len(lines)} lines" + (f", first {args.limit} shown" if len(shown) > args.limit else ""))
    return 0


def daily(args) -> int:
    """Entries whose proof is gone, and dated lines that nobody has recorded or ignored."""
    providers, today = registry.load_all(), dt.date.today()
    pages = fetch([u for p in providers for u in (*p.pages, *(s.source for s in p.sunsets))])
    broken, unread, new = [], {}, []
    for p in providers:
        for s in p.sunsets:
            if isinstance(pages[s.source], str):
                unread[s.source] = pages[s.source]
            elif why := check_entry(s, pages[s.source]):
                broken.append(f"{p.slug}/{s.id}: {'; '.join(why)}")
        known = {s.date for s in p.sunsets}
        for url in p.pages:
            if isinstance(pages[url], str):
                unread[url] = pages[url]
                continue
            for line in dict.fromkeys(pages[url].text.split("\n")):
                ahead = {d for d in registry.dates_in(line) if len(d) == 10 and d > today.isoformat()}
                if ahead - known and not any(text in line for text in p.ignore):
                    new.append(f"{p.slug}: {', '.join(sorted(ahead - known))} | {line[:160]} | {url}")

    def block(title: str, rows: list[str]) -> str:
        # Page text is written by strangers. Inside a code block it cannot mention people or add links.
        text = "\n".join(re.sub(r"`{3,}", "'''", r) for r in rows[:100])
        return f"## {title} ({len(rows)})\n\n```text\n{text}\n```\n" if rows else ""
    report = "\n".join(filter(None, [
        block("Entries whose proof has moved or changed", broken),
        block("New dates that nobody has looked at", new),
        block("Pages that could not be read", [f"{u}: {why}" for u, why in sorted(unread.items())]),
    ]))
    Path(args.out).write_text(report or "Nothing to look at today.\n", "utf-8")
    print(f"{len(broken)} broken, {len(new)} new, {len(unread)} unreadable")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True)
    p = commands.add_parser("read")
    p.add_argument("url")
    p.add_argument("--grep", metavar="REGEX")
    p.add_argument("--dates", action="store_true", help="only lines with a date from this month on")
    p.add_argument("--around", type=int, default=0, metavar="N", help="also show N lines before and after")
    p.add_argument("--limit", type=int, default=150)
    p.set_defaults(func=read)
    p = commands.add_parser("check")
    p.add_argument("providers", nargs="*")
    p.add_argument("--offline", action="store_true")
    p.set_defaults(func=check)
    p = commands.add_parser("daily")
    p.add_argument("--out", required=True)
    p.set_defaults(func=daily)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
