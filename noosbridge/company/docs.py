"""A check for the documents of a project: what they point to exists, what they say is in the code, and translations fit together."""
import os
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from urllib.parse import unquote, urldefrag, urlsplit

from .. import InputError, watch
from . import pages

SKIP = {".git", "node_modules", ".venv", "venv", "dist", "build", "target", "__pycache__", "company-work", "vendor"}
FENCE = re.compile(r"^\s*(?:>\s*)*(?P<mark>`{3,}|~{3,})")
SPAN = re.compile(r"(?<!`)(`{1,2})(?!`)(.+?)(?<!`)\1(?!`)")
LINK = re.compile(r"\]\(\s*(?:<([^<>\n]*)>|((?:[^\s()<>]|\([^\s()]*\))+))(?:\s+[\"'(][^\n]*?)?\s*\)")
REFERENCE = re.compile(r"^\s{0,3}\[[^\]\n]+\]:\s*<?([^\s<>]+)>?")
TAG = re.compile(r"""<(?:a|img|source)\b[^>]*?\s(?:href|src|srcset)\s*=\s*["']([^"'\s]+)["']""", re.I)
ANCHOR = re.compile(r"""\s(?:id|name)\s*=\s*["']([^"']+)["']""", re.I)
BARE = re.compile(r"<(https?://[^\s<>]+)>|(?<![\w(\"'<=\]/])(https?://[^\s<>()\"'`|]+)")
HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
FILE = re.compile(r"(?:\./)?((?:[\w][\w.-]*/)+[\w][\w.-]*\.[a-z][a-z0-9]{0,9})(?![\w-])")
PORT = re.compile(r"(?:localhost|127\.0\.0\.1):(\d{2,5})\b")
OPTION = re.compile(r"(?<![\w-])(--[a-z][a-z0-9-]+)")
EXAMPLES = re.compile(r"(?:^|\.)(?:example(?:\.(?:com|org|net))?|test|invalid|localhost|local)$|^(?:\d+\.){3}\d+$", re.I)
LANGUAGE = re.compile(r"(.+)\.([a-z]{2})(\.md)", re.I)
DOWNLOAD = re.compile(r"\.(?:sh|ps1|zip|gz|exe|msi|deb|rpm|dmg|AppImage|apk|whl|jar)$|/latest(?:/|$)", re.I)  # such an address stays, and leads to another file with every version
BINARY = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz", ".woff", ".woff2", ".mp4", ".so", ".exe", ".lock"}


def slug(heading: str) -> str:
    """The anchor GitHub gives to a heading."""
    parts = re.split(r"(`+)(.+?)\1", heading)  # words, mark, code, words, ...
    for i in range(0, len(parts), 3):
        words = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", re.sub(r"</?[a-zA-Z][^>]*>", "", parts[i]))
        parts[i] = re.sub(r"(?<!\w)(_{1,3})(?=\S)(.+?)(?<=\S)\1(?!\w)", r"\2", words)
    text = "".join(x for i, x in enumerate(parts) if i % 3 != 1).strip().lower()
    return "".join("-" if c == " " else c for c in text if c in " -_" or unicodedata.category(c)[0] in "LMN")


class Document:
    def __init__(self, text: str):
        self.links: list[tuple[int, str]] = []
        self.code: list[tuple[int, str]] = []
        self.anchors: set[str] = set()
        self.levels: list[int] = []
        self.blocks, seen, mark = 0, Counter(), ""
        for number, line in enumerate(re.sub(r"<!--.*?-->", lambda m: "\n" * m[0].count("\n"), text, flags=re.S).split("\n"), 1):
            fence = FENCE.match(line)
            if mark:
                if fence and fence["mark"].startswith(mark) and not line.strip(" >`~"):
                    mark = ""
                else:
                    self.code.append((number, line))
                continue
            if fence:
                mark, self.blocks = fence["mark"], self.blocks + 1
                continue
            self.code += [(number, m[2]) for m in SPAN.finditer(line)]
            self.anchors.update(ANCHOR.findall(line))
            if h := HEADING.match(line):
                self.levels.append(len(h[1]))
                name = slug(h[2])
                self.anchors.add(f"{name}-{seen[name]}" if seen[name] else name)
                seen[name] += 1
            clean = SPAN.sub(lambda m: " " * len(m[0]), line)
            found = [m[1] or m[2] for m in LINK.finditer(clean)] + REFERENCE.findall(clean) + TAG.findall(clean)
            found += [(m[1] or m[2]).rstrip(".,;:!?*_") for m in BARE.finditer(clean)]
            self.links += [(number, x) for x in dict.fromkeys(filter(None, found))]


def _host(url: str) -> str | None:
    try:
        return urlsplit(url).hostname
    except ValueError:  # such as http://[your-server]/
        return None


def _files(root: Path, hidden: bool = False):
    for folder, names, files in os.walk(root):
        names[:] = sorted(n for n in names if n not in SKIP and (hidden or not n.startswith(".")))
        yield from (Path(folder, f) for f in sorted(files))


def _same(a: str, b: str) -> bool:
    def bare(url):
        p = urlsplit(url)
        return (p.hostname or "").removeprefix("www."), unquote(p.path).rstrip("/").lower(), p.query
    return bare(a) == bare(b)


def _related(a: str, b: str) -> bool:
    a, b = ((_host(x) or "").removeprefix("www.") for x in (a, b))
    return a == b or a.endswith(f".{b}") or b.endswith(f".{a}")


def _ask(web: watch.Web, url: str) -> tuple[str, str]:
    """(state, address): ok, gone, moved to an address, no host, or unknown. Only what is certain counts as a problem."""
    try:
        final, reply = web._follow(url)
        if reply.status in (404, 410):
            return "gone", str(reply.status)
        if reply.status != 200:
            return "unknown", str(reply.status)
        home = urlsplit(url).path in ("", "/") and _related(url, final)  # a front door may lead to another room every month
        if not home and not _same(url, final) and "?" not in final and not DOWNLOAD.search(urlsplit(url).path) and not watch.LOGIN.search(final) and watch._send(url, watch.HEADERS).status in (301, 308):
            return "moved", final
        return "ok", final
    except watch.Unreadable as e:
        return ("no host" if "tên miền" in str(e) and "danh bạ" not in str(e) else "unknown"), str(e)


def check(root: Path, places: list[str], commands: list[str] = (), offline: bool = False) -> tuple[list[str], set[str]]:
    """(problems, addresses that the pages themselves gave as their new place)."""
    chosen = {}
    for place in places:
        path = root / place
        if not path.exists():
            raise InputError(f"There is no {place} here.")
        for f in [path] if path.is_file() else _files(path):
            if f.suffix.lower() == ".md":
                chosen[f.relative_to(root).as_posix()] = f
    docs = {name: Document(f.read_text("utf-8", "replace")) for name, f in chosen.items()}
    everything = list(_files(root, hidden=True))
    names = {f.relative_to(root).as_posix() for f in everything}
    folders = {p.as_posix() for n in names for p in Path(n).parents}
    tails = {n.split("/", i)[-1] for n in names for i in range(1, n.count("/") + 1)}  # files as they are called from inside a folder
    basenames = Counter(Path(n).name for n in names)
    code = "\n".join(f.read_text("utf-8", "replace") for f in everything if f.suffix.lower() not in BINARY | {".md", ".rst"} and f.stat().st_size < 2_000_000) if commands or any(PORT.search(c) for d in docs.values() for _, c in d.code) else ""
    out: list[tuple[str, int, str]] = []
    web: dict[str, list[tuple[str, int]]] = {}
    other: dict[str, Document] = dict(docs)
    for name, doc in docs.items():
        for number, link in doc.links:
            if re.match(r"https?://", link, re.I):
                host = _host(link)
                url = urldefrag(link).url if host else ""
                if host and not EXAMPLES.search(host) and url.startswith("https://") and not re.search(r"[<>{}$*]|\.\.\.", link):
                    web.setdefault(url, []).append((name, number))
                continue
            if re.match(r"[a-z][a-z0-9+.-]*:|//", link, re.I) or re.search(r"[{}$]", link):
                continue
            path, _, anchor = link.partition("#")
            path = unquote(path.partition("?")[0])
            target = name if not path else os.path.normpath(path.lstrip("/") if path.startswith("/") else os.path.join(os.path.dirname(name), path)).replace("\\", "/")
            if target.startswith("../"):
                continue  # on GitHub this leads to issues, releases and other pages of the project
            if target not in names | folders and (path.startswith("/") and not Path(target).suffix or path.startswith("/") and target.partition("/")[0] not in folders
                                                  or path.endswith(".html") and f"{target[:-5]}.md" in names):
                continue  # an address on the website that is made from these files
            if target not in names and target not in folders:
                out.append((name, number, f"broken link {link}: there is no {target}"))
            elif anchor and target.endswith(".md"):
                if target not in other:
                    other[target] = Document((root / target).read_text("utf-8", "replace"))
                if unquote(anchor).lower() not in {a.lower() for a in other[target].anchors} and not re.fullmatch(r"L\d+(?:-L\d+)?", anchor):
                    out.append((name, number, f"broken link {link}: {target} has no heading #{anchor}"))
        for number, text in doc.code:
            for m in FILE.finditer(text):
                path = m[1]
                # Only a file that has moved or gone from a folder of this project. Documents also name files of other projects.
                start = path.partition("/")[0]
                near = f"{os.path.dirname(name)}/{start}".lstrip("/")
                if path not in names and path not in tails and not re.search(r"[<>{}$*~]|://", text) and (basenames[Path(path).name] == 1 or Path(path).parent.as_posix() in folders) \
                        and {start, near} & folders and (m.start() == 0 or text[m.start() - 1] in " \"'="):
                    hint = next((n for n in names if basenames[Path(path).name] == 1 and Path(n).name == Path(path).name), "")
                    out.append((name, number, f"{path} does not exist" + (f", but {hint} does" if hint else "")))
            for port in PORT.findall(text):
                if port not in code:
                    out.append((name, number, f"port {port} is not in the code"))
            words = text.strip().removeprefix("$ ").split()
            if words and words[0] in commands:
                out += [(name, number, f"{words[0]} has no option {o} in the code") for o in OPTION.findall(text) if o not in code]
        if m := LANGUAGE.fullmatch(name):
            if first := docs.get(m[1] + m[3]):
                if first.levels != doc.levels:
                    out.append((name, 0, f"other headings than {m[1]}{m[3]}: {len(doc.levels)} here and {len(first.levels)} there, or in another order"))
                if first.blocks != doc.blocks:
                    out.append((name, 0, f"{doc.blocks} blocks of code, and {m[1]}{m[3]} has {first.blocks}"))
    vouched = set()
    if web and not offline:
        states = pages.by_host(web, _ask)
        online = any(state in ("ok", "gone", "moved") for state, _ in states.values())
        for url, (state, detail) in states.items():
            if state == "gone":
                text = f"dead link {url}: the server says {detail}"
            elif state == "moved":
                text = f"{url} has moved to {detail}"
                if _related(url, detail):
                    vouched.add(detail)
            elif state == "no host" and online:
                text = f"dead link {url}: the host is gone"
            else:
                continue
            out += [(name, number, text) for name, number in web[url]]
    return [f"{name}:{number}: {text}" if number else f"{name}: {text}" for name, number, text in sorted(set(out))], vouched


def run(args) -> int:
    found, vouched = check(Path(args.root).resolve(), args.places or ["."], args.commands or [], args.offline)
    if folder := os.environ.get("COMPANY_MATERIAL"):
        Path(folder, "addresses.txt").write_text("\n".join(sorted(vouched)), "utf-8")
    for line in found:
        print(line)
    print(f"{len(found)} problem{'s' * (len(found) != 1)} in the documents", file=sys.stderr)
    return 1 if found else 0
