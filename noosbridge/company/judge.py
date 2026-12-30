"""What a line of work may put live without a person. Fixed rules, no AI.

The check of the line proves that a change solves something. These rules make sure that the change is nothing else as well. They are
lists of what is allowed: words and data in the places that company.yaml names. Everything else waits for a person, and the machinery
is never touched.
"""
import re
from collections import Counter

from .. import InputError, registry
from . import tools
from .config import Line
from .hub import HIDDEN, SECRET

# Settings that tools obey, in any folder. A change there is refused, and no later step even unpacks it.
MACHINERY = (r"(?:\.github|company)/|(?:.*/)?(?:\.[^/]*(?:/|$)|CLAUDE\.md$|AGENTS\.md$|GEMINI\.md$|action\.ya?ml$|pyproject\.toml$|pytest\.ini$|tox\.ini$|setup\.(?:py|cfg)$)|"
             r".*\.(?:sh|bat|cmd|ps1|exe|so|dll|pyd|pyc|pyo|pth|whl|zip)$")
CLOSED = re.compile(MACHINERY, re.I)
WORDS = re.compile(r".*\.(?:md|txt|rst|csv|ya?ml|json)", re.I)
# Files with such an ending that a program obeys all the same.
SETTINGS = re.compile(r"(?:.*/)?(?:[^/]*(?:config|settings|compose|lock|package|manifest|workflow|pipeline|schema|requirements|constraints)[^/]*|_[^/]*|mkdocs\.ya?ml|composer\.json|"
                      r"vercel\.json|netlify\.\w+|openapi\.\w+|renovate\.json|tasks\.json|launch\.json|CMakeLists\.txt|robots\.txt|codecov\.ya?ml|book\.\w+)", re.I)
LINK = re.compile(r"(?:https?|ftp|wss?|git\+\w+|ssh|file|data|javascript):\\*/?|\\*/\\*/(?=[\w-]+\.)|www\.|\b(?:pip|pipx|uvx?|npm|npx|curl|wget)\s+(?:install|tool|run|-|https?)", re.I)
ADDRESS = re.compile(r"(?<![\w.])(?:https?:)?//([\w-]+(?:\.[\w-]+)*\.[a-z]{2,})(?::\d+)?(/[\w.~-]*)?", re.I)
TAG = re.compile(r"<[a-z!/?][^<>]*>?", re.I)
COMMENT = re.compile(r"(?:^|\s)#")
FENCE = re.compile(r"^\s*(?:>\s*)*(?:```|~~~)")


def addresses(text: str) -> set[str]:
    return {registry.place(f"https://{m[1]}{m[2] or ''}") for m in ADDRESS.finditer(text)}


def inside(path: str, places: tuple[str, ...]) -> bool:
    return any(path.startswith(p) if p.endswith("/") else path == p for p in places)


def _code(text: str) -> Counter:
    """The lines of a document that people copy into a terminal or a file."""
    found, fenced = Counter(), False
    for line in text.split("\n"):
        if FENCE.match(line):
            fenced = not fenced
        elif fenced or line.startswith(("    ", "\t")):
            found[line.strip()] += 1
    return found


def judge(line: Line, files: dict[str, tuple[str | None, str | None]], modes: set[str], known: set[str], limits: dict) -> tuple[list[str], list[str]]:
    """(why the change is refused, why it needs a person). files: path -> (text before, text after), None when absent or not text.
    known: addresses that are in the project already, or that the check itself has seen."""
    refuse, person, added, removed = [], [], 0, 0
    if modes - {"100644"}:
        refuse.append(f"file modes {', '.join(sorted(modes - {'100644'}))}: links, executables and other projects are not accepted")
    if not line.alone:
        person.append("company.yaml says that this line waits for a person")
    for path, (before, after) in files.items():
        if path.startswith(tools.CALLS):
            try:
                calls = tools.judge(line, path, before, after)
            except InputError as e:
                refuse.append(str(e))
            else:
                person.append("after your yes it calls other services: " + ", ".join(dict.fromkeys(f"{c['service']} {c['tool']}" for c in calls)))
            continue
        if CLOSED.match(path) or not inside(path, line.may_change):
            refuse.append(f"{path} is not in may_change, or belongs to the machinery")
            continue
        if after is None:
            person.append(f"{path} is deleted or is not text")
            continue
        old, new = Counter((before or "").split("\n")), Counter(after.split("\n"))
        fresh = "\n".join((new - old).elements())
        added += fresh.count("\n") + 1
        removed += (old - new).total() if before else 0
        if SECRET.search(fresh):
            refuse.append(f"{path} contains something that looks like a key")
        if not WORDS.fullmatch(path) or SETTINGS.fullmatch(path):
            person.append(f"{path} is code or a setting, and those always wait for a person")
            continue
        if "\0" in after or HIDDEN.search(fresh):
            person.append(f"{path} contains signs that nobody can see")
        strange = addresses(fresh) - known
        if strange or LINK.search(ADDRESS.sub(" ", fresh)):
            person.append(f"{path}: new links: {', '.join(sorted(strange)[:5]) or 'hidden or for an installer'}")
        if tags := {t for t in TAG.findall(fresh) if t not in (before or "")}:
            person.append(f"{path}: new HTML: {', '.join(sorted(tags)[:3])[:160]}")
        if path.lower().endswith((".md", ".rst", ".txt")) and (more := _code(after) - _code(before or "")):
            person.append(f"{path}: new lines in a block of code, which people copy: {'; '.join(sorted(more)[:3])[:160]}")
        if path.lower().endswith((".yaml", ".yml")) and any(COMMENT.search(x) for x in (new - old)):
            person.append(f"{path}: a new comment; later roles would read it")
    for count, most, what in ((len(files), limits["files"], "files"), (added, limits["lines"], "new lines"), (removed, limits["removed"], "lines taken away")):
        if count > most:
            person.append(f"{count} {what} are too much for one step, the most is {most}")
    return refuse, person
