"""A check for a record: facts from public pages, each with the words that prove it."""
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from .. import InputError, registry, watch
from ..drafts import Source
from . import pages

NEEDED = ("id", "title", "quote", "source")
FIELDS = {"about", "pages", "look_for", "ignore", "entries"}


def load(folder: Path) -> tuple[dict[str, dict], list[str]]:
    """Every file of the record that has the right form, and what is wrong with the others."""
    good, wrong = {}, []
    files = sorted(folder.glob("*.yaml"))
    if not files:
        raise InputError(f"There is no .yaml file in {folder}.")
    for f in files:
        name = f"{folder.name}/{f.name}"
        try:
            data = yaml.safe_load(f.read_text("utf-8"))
        except (yaml.YAMLError, UnicodeDecodeError, RecursionError, ValueError) as e:
            wrong.append(f"{name}: not readable as YAML: {' '.join(str(e).split())[:200]}")
            continue
        found = _form(data)
        wrong += [f"{name}: {x}" for x in found]
        if not found:
            good[name] = data
    return good, wrong


def _form(data) -> list[str]:
    if not isinstance(data, dict) or not data.keys() <= FIELDS:
        return [f"a file has only {', '.join(sorted(FIELDS))}"]
    out = [f"{k} has to be a list of texts" for k in ("pages", "ignore") if not isinstance(data.get(k) or [], list) or not all(isinstance(x, str) and x.strip() for x in data.get(k) or [])]
    if not isinstance(data.get("entries") or [], list) or not all(isinstance(e, dict) for e in data.get("entries") or []):
        return [*out, "entries has to be a list"]
    try:
        re.compile(data.get("look_for") or "")
    except (re.error, TypeError):
        out.append("look_for is not a regular expression")
    if out:
        return out
    seen = set()
    for e in data.get("entries") or []:
        if missing := [k for k in NEEDED if not isinstance(e.get(k), str) or not e[k].strip()]:
            out.append(f"entry {e.get('id', '?')} needs {', '.join(missing)}, as text")
        elif e["id"] in seen:
            out.append(f"entry {e['id']} is there twice")
        elif not watch.is_https(e["source"]) or registry.place(e["source"]) not in {registry.place(u) for u in data.get("pages") or []}:
            out.append(f"entry {e['id']}: its source is on none of the hosts in pages")
        seen.add(e.get("id"))
    return out + [f"{u} is no https address" for u in data.get("pages") or [] if not watch.is_https(u)]


def check(folder: Path, offline: bool = False) -> tuple[list[str], dict[str, Source | str]]:
    """(problems, pages). A page that cannot be read is no problem of the record: it is only said."""
    good, out = load(folder)
    texts = {} if offline else pages.fetch([u for d in good.values() for u in (*(d.get("pages") or []), *(e["source"] for e in d.get("entries") or []))])
    for name, data in good.items():
        entries = data.get("entries") or []
        for e in entries:
            page = texts.get(e["source"])
            if isinstance(page, Source) and not page.find(e["quote"]):
                out.append(f"{name}: entry {e['id']}: the quote is not on {e['source']} any more")
        if not data.get("look_for"):
            continue
        wanted, done = re.compile(data["look_for"], re.I), [" ".join(q.split()) for q in (*(e["quote"] for e in entries), *(data.get("ignore") or []))]
        for url in data.get("pages") or []:
            if isinstance(page := texts.get(url), Source):
                out += [f"{name}: no entry for this line of {url}: {line[:300]}" for line in dict.fromkeys(page.text.split("\n")) if wanted.search(line) and not any(q in line for q in done)]
    return out, texts


def run(args) -> int:
    out, texts = check(Path(args.folder), args.offline)
    if material := os.environ.get("COMPANY_MATERIAL"):
        for number, (url, page) in enumerate(p for p in texts.items() if isinstance(p[1], Source)):
            if any(url in x for x in out):  # only what the roles need today
                Path(material, f"page-{number}-{re.sub(r'[^a-z0-9]+', '-', (urlsplit(url).hostname or '').lower())}.txt").write_text(f"{url}\n\n{page.text[:200_000]}", "utf-8")
    for line in out:
        print(line)
    for url, why in texts.items():
        if isinstance(why, str):
            print(f"could not read {url}: {why}", file=sys.stderr)
    print(f"{len(out)} problem{'s' * (len(out) != 1)} in the record", file=sys.stderr)
    return 1 if out else 0
