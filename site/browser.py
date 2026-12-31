"""The page "Check your code": the same scan as on the command line, run by Python inside the visitor's browser.

site/build.py packs this file with noosbridge/, itself and the record into static/engine.zip; static/worker.js calls it.
Nothing here knows about the browser, so tests/test_site.py runs it as it is.
"""
import datetime as dt
import json
import pickle
import re
from html import escape
from pathlib import Path
from urllib.parse import quote

import build

from noosbridge import registry, sunsets
from noosbridge.scan import SKIP_FOLDERS

MOST = 2000   # files of a repository on GitHub. They come one by one, so more would take minutes
PLACES = 6    # places of a finding before the rest is folded away
GAP = 40      # lines put between pasted names, more than sunsets.TABLE_LINES, because a list of names is no table here
CODE = "code"
SPEC = re.compile(r"[\"'`]?@?[\w./:-]+(?:\[[\w, -]*\])?[\"'`]?\s*(?:(?:[=<>~!^]=?=?|\s|:|@)\s*[\"'`]?[\w.*^~<>=, -]+[\"'`]?)?\s*,?")
PYTHON = re.compile(r"^\s*(?:from [\w.]+ import |import [\w., ]+$|def \w+\(|class \w+.*:\s*$|@\w+)", re.M)


class Check:
    def __init__(self, lang: str, today: str, providers):
        self.page = build.Page(lang, "check/", dt.date.fromisoformat(today), {})
        self.search, self.say = sunsets.Search(providers), sunsets.Words(lang)
        self.entries = sum(any((s.find.tokens, s.find.urls, s.find.packages)) for p in providers for s in p.sunsets)
        self.total = self.missed = 0
        self.gaps, self.link = 1, None

    def choose(self, paths: list[str], most: int = 0) -> list[int]:
        """Which files to read, as places in the list. What a project depends on comes first and tests come last, in case it is cut."""
        homes = {p.rpartition("/")[0] for p in paths if p.endswith("/pyvenv.cfg")}

        def out(path: str) -> bool:
            folders = path.split("/")[:-1]
            return not SKIP_FOLDERS.isdisjoint(folders) or any("/".join(folders[:i + 1]) in homes for i in range(len(folders) if homes else 0))

        chosen = [i for i, path in enumerate(paths) if sunsets._wanted(path) and not out(path)]
        self.total = len(chosen)
        chosen.sort(key=lambda i: (sunsets._is_test(paths[i]), not sunsets._reader(paths[i].rpartition("/")[2]), paths[i].count("/")))
        return chosen[:most] if most else chosen

    def read(self, path: str, raw: bytes) -> int:
        """Look into one file. Returns how many dates have been found in code so far."""
        self.missed += not self.search.read(path, raw)
        return sum(any(p.where == CODE for p in f.places) for f in self.search.found.values())

    def paste(self, text: str) -> None:
        """Text without a file name: what it looks like decides how it is read."""
        text = text.replace("\r\n", "\n")
        lines = [line.strip() for line in text.split("\n")]
        lines = [re.sub(r"^[-*•]\s+", "", line) for line in lines]
        said = [line for line in lines if line and not line.startswith("#")]
        python = PYTHON.search(text)
        name = "code.py" if python or any(line.startswith("# ") for line in lines) else "code.ts"  # they differ in what a comment is
        if text.lstrip().startswith("{") and re.search(r'"(?:\w+D|d)ependencies"\s*:', text):
            name = "package.json"
        elif text.lstrip().startswith("{") and re.search(r'"require(?:-dev)?"\s*:', text):
            name = "composer.json"
        elif re.search(r"^\[(?:project|tool\.poetry|build-system|dependency-groups)\b", text, re.M):
            name = "pyproject.toml"
        elif re.search(r"^module \S+$", text, re.M) and re.search(r"^(?:require|go) ", text, re.M):
            name = "go.mod"
        elif re.search(r"<(?:project|dependencies)\b", text):
            name = "pom.xml"
        elif re.search(r"^\s*gem ['\"]", text, re.M):
            name = "Gemfile"
        elif said and not python and all(len(line) < 200 and SPEC.fullmatch(line) for line in said):
            name, self.gaps = "requirements.txt", GAP
            text = ("\n" * GAP).join(line.rstrip(",").strip("\"'` ") for line in lines)
        self.search.read(name, text.encode("utf-8", "replace"), alone=True)
        self.link = ""

    # --- What the visitor sees

    def place(self, place: sunsets.Place) -> str:
        line = (place.line - 1) // self.gaps + 1
        where = "" if place.where == CODE else f" ({escape(self.say(place.where))})"
        if self.link == "":  # pasted, so there is no file to name
            return f"<li>{self.page.t('line', n=line)}: <code>{escape(place.name)}</code>{where}</li>"
        text = f"<code>{escape(place.file)}:{line}</code>"
        if self.link:
            text = f'<a href="{escape(self.link + quote(place.file))}#L{line}" rel="noopener">{text}</a>'
        return f"<li>{text}{where}</li>"

    def finding(self, f: sunsets.Finding) -> str:
        places = [self.place(p) for p in f.places]
        shown = f"<ul>{''.join(places[:PLACES])}</ul>"
        if rest := places[PLACES:]:
            shown += f"<details><summary>{self.page.t('more_places', n=len(rest))}</summary><ul>{''.join(rest[:500])}</ul></details>"
        name = f"{build.entry_link(self.page, f.provider, f.sunset)} <small>{escape(f.provider.name)}</small>"
        return build.stop(self.page, f.sunset, name, places=shown)

    def html(self, repo: str = "") -> str:
        """The answer. repo: owner/name on GitHub, whose lines can be linked."""
        self.link = f"https://github.com/{quote(repo)}/blob/HEAD/" if repo else self.link
        page, report = self.page, self.search.report({})
        real, minor = [f for f in report.findings if f.real], [f for f in report.findings if not f.real]
        out = [f'<h2 tabindex="-1">{escape(sunsets._result(report, self.say, page.today))}</h2>']
        if self.total > report.files + self.missed:
            out.append(f"<p>{page.t('cut', files=f'{report.files:,}', total=f'{self.total:,}')}</p>")
        if real:
            out.append(f'<div class="stops">{"".join(map(self.finding, real))}</div>')
        if minor:
            out.append(f'<details class="minor"{"" if real else " open"}><summary>{escape(self.say("minor"))} {len(minor)}</summary><div class="stops">{"".join(map(self.finding, minor))}</div></details>')
        read = page.t("read_text", entries=self.entries) if self.link == "" else page.t("read_files", files=self.say.count(report.files, "file"), entries=self.entries)
        out.append(f'<p class="read">{read} {escape(self.say("honest"))}</p>')
        return "\n".join(out)


def load(today: str = "") -> tuple[registry.Provider, ...]:
    """The record as it was packed. Reading 74 YAML files again would keep the visitor waiting for seconds."""
    return pickle.loads((Path(__file__).parent / "record.pickle").read_bytes())


def choose(check: Check, paths: str, most: int) -> str:
    return json.dumps(check.choose(json.loads(paths), most))
