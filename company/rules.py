"""What may go live without a person. Fixed rules, no AI. company/engine.py asks them, tests/test_company.py attacks them.

A list of forbidden things always has a hole, so these are lists of what is allowed. Whatever they do not know waits for a
person. The parts that the publishing jobs run themselves (KERNEL) can never change without one.
"""
import ast
import builtins
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from urllib.parse import urldefrag

from noosbridge import registry

DATA = "noosbridge/data/sunsets/"

# --- The record ---

def places(p: registry.Provider) -> set[str]:
    return {registry.place(u) for u in (p.homepage, *p.pages, *(s.source for s in p.sunsets))}


STOP_WORD = re.compile(r"deprecat|retir|sunset|shut|discontinu|remov|end[- ]of|no longer|stop|ngừng|dừng|kết thúc", re.I)
MARKUP = re.compile(r"https?:|www\.|[<>\[\]`]|\.(?:com|net|org|io|xyz|ru|cn|test)/", re.I)
COMMENT = re.compile(r"(?:^|\s)#")


def judge_data(old: dict[str, registry.Provider], new: dict[str, registry.Provider], verdicts: dict[str, bool], known: list[dict],
               limit: int, texts: dict[str, tuple[str, str]] | None = None) -> list[str]:
    """Why these changes to the record need a person; empty when they do not. The proof itself is checked by tools/sunsets.py.
    texts: slug -> (file before, file after), for what the parsed record does not show."""
    why, changed = [], 0
    allowed = {c["slug"]: c for c in known}
    why += [f"{slug}: the file is gone" for slug in old if slug not in new]
    for slug, (before, after) in (texts or {}).items():
        if any(COMMENT.search(line) for line in (Counter((after or "").split("\n")) - Counter((before or "").split("\n")))):
            why.append(f"{slug}: a new comment; later roles would read it")
    for slug, p in new.items():
        before = old.get(slug)
        if p == before:
            continue
        if before is None:
            c = allowed.get(slug)
            if c is None:
                why.append(f"{slug}: a provider that is not in company/candidates.yaml")
                continue
            if any(getattr(p, k) != c.get(k) for k in ("name", "category", "homepage", "country")) or not p.pages or not set(p.pages) <= set(c["pages"]):
                why.append(f"{slug}: name, category, homepage or pages differ from company/candidates.yaml")
            trusted, entries = set(c["pages"]), {}
        else:
            if (p.name, p.category, p.homepage, p.country, p.pages) != (before.name, before.category, before.homepage, before.country, before.pages):
                why.append(f"{slug}: name, category, homepage, country or pages changed")
            trusted, entries = {*before.pages, *(s.source for s in before.sunsets)}, {s.id: s for s in before.sunsets}
        # The role has read nothing else, so any other address was made up or suggested by somebody.
        if strange := {urldefrag(u).url for u in (*p.pages, *(s.source for s in p.sunsets))} - {urldefrag(u).url for u in trusted}:
            why.append(f"{slug}: a page that the role was not given: {', '.join(sorted(strange))}")
        if added := [t for t in p.ignore if t not in (before.ignore if before else ())]:
            if any(len(t.strip()) < 8 for t in added):
                why.append(f"{slug}: a new text in `ignore` is too short")
            if any(STOP_WORD.search(t) for t in added) or any(t in s.quote for t in added for s in p.sunsets):
                why.append(f"{slug}: a new text in `ignore` could hide a line about something that stops")
            if verdicts.get(f"{slug}/ignore") is not True:
                why.append(f"{slug}: the reviewer did not confirm the new texts in `ignore`")
        now = {s.id: s for s in p.sunsets}
        for id in entries.keys() - now.keys():
            changed += 1
            why.append(f"{slug}/{id}: the entry was removed")
        for id, s in now.items():
            was = entries.get(id)
            if s == was:
                continue
            changed += 1
            if verdicts.get(f"{slug}/{id}") is not True:
                why.append(f"{slug}/{id}: the reviewer did not confirm it")
            if any(MARKUP.search(t or "") for t in (s.title, s.instead, s.note)) or addresses(s.quote) - places(p):
                why.append(f"{slug}/{id}: a link or markup in title, instead or note, or a link to another place in the quote")
            # The daily check skips an entry with `gone`, so nothing would prove what else is in it.
            if s.gone and (was is None or replace(s, gone=was.gone, checked=was.checked) != was):
                why.append(f"{slug}/{id}: `gone` is set and something else is new too")
            if wide := [u for u in s.find.urls if "/" not in u.strip("/") and u not in (was.find.urls if was else ())]:
                why.append(f"{slug}/{id}: a whole host in `find`: {', '.join(wide)}")
        why += registry.problems(p)
    if changed > limit:
        why.append(f"{changed} entries changed at once, the most is {limit}")
    return why


# --- Code ---

# Settings that tools obey, in any folder. A change there is refused, and no later step even unpacks it.
NETWORK = {"server", "mcp_server", "watch", "drafts"}  # our own modules that open connections
CLOSED = re.compile(r"(?:\.github|company)/|action\.yml$|pyproject\.toml$|uv\.lock$|LICENSE$|(?:.*/)?(?:\.[^/]*(?:/|$)|CLAUDE\.md$|AGENTS\.md$|pytest\.ini$|tox\.ini$|setup\.(?:py|cfg)$)|.*\.(?:sh|bat|cmd|ps1|exe|so|dll|pyd|pyc|pyo|pth|whl|zip)$", re.I)
OPEN = re.compile(r"(?:noosbridge|tests|tools|site|docs|examples)/(?:[\w-][\w.-]*/)*[\w-][\w.-]*\.(?:py|md|yaml|yml|js|css|html|txt|csv|json)|README(?:\.vi)?\.md|CHANGELOG\.md|CONTRIBUTING\.md")
# What the publishing jobs import while they hold a token, and what decides whether a change is good.
KERNEL = {"noosbridge/__init__.py", "noosbridge/registry.py", "noosbridge/watch.py", "noosbridge/vendors.py", "noosbridge/names.py", "noosbridge/drafts.py", "noosbridge/customers.py",
          "tools/sunsets.py", "tests/test_company.py"}
WAITS = re.compile(r"(?:site|tools)/|noosbridge/data/|README|CONTRIBUTING|(?:.*/)?conftest\.py$|noosbridge/(?:server|mcp_server|__main__)\.py$")

_ALL = None
# Modules a change may start to use, with the names it may take from them. None: every public name of the module.
SAFE = {
    "re": "compile escape sub subn match fullmatch search findall finditer split Pattern Match I M S X A IGNORECASE MULTILINE DOTALL VERBOSE ASCII error",
    "json": "loads dumps JSONDecodeError", "datetime": "date datetime timedelta timezone time UTC", "collections": "Counter defaultdict deque namedtuple OrderedDict",
    "collections.abc": _ALL, "dataclasses": "dataclass field replace asdict astuple fields", "itertools": _ALL, "math": _ALL, "bisect": _ALL, "heapq": "heappush heappop heapify nlargest nsmallest merge",
    "functools": "cache lru_cache partial reduce wraps total_ordering cached_property", "string": "ascii_letters ascii_lowercase ascii_uppercase digits hexdigits punctuation whitespace",
    "enum": "Enum IntEnum StrEnum auto", "unicodedata": "normalize category name combining east_asian_width", "textwrap": "dedent indent wrap fill shorten",
    "calendar": "monthrange isleap month_name month_abbr", "html": "escape unescape", "difflib": "get_close_matches SequenceMatcher unified_diff ndiff", "fnmatch": "fnmatch fnmatchcase translate",
    "tomllib": "loads TOMLDecodeError", "ast": "parse walk literal_eval Module Expr Assign AnnAssign AugAssign Call Name Attribute Constant List Tuple Dict Set Starred keyword Store Load FunctionDef If",
    "warnings": "catch_warnings simplefilter filterwarnings", "pathlib": "Path PurePath PurePosixPath PureWindowsPath", "typing": "Any NamedTuple Literal", "statistics": "mean median",
    "urllib.parse": "urlsplit quote unquote parse_qs", "__future__": "annotations",
}
SAFE_IN_TESTS = {"pytest": "mark raises param fixture approx", "io": "StringIO BytesIO", "time": "process_time perf_counter time", "yaml": "safe_load safe_dump"}
BUILTINS = set(dir(builtins)) - set("eval exec compile __import__ open input breakpoint help exit quit getattr setattr delattr vars globals locals dir copyright credits license "
                                    "__build_class__ __loader__ __spec__ SystemExit KeyboardInterrupt".split())
DUNDER_NAMES, DUNDER_ATTRIBUTES = {"__name__", "__file__", "__doc__", "__version__", "__package__"}, {"__name__", "__doc__"}
# On any object, whatever it is: files, processes, frames, and names under which modules carry other modules.
REACH = re.compile(r"__\w+__|open|read_\w+|write\w*|unlink|remove(?:dirs)?|rmtree|rmdir|rename|touch|mkdir|makedirs|\w*link(?:_to)?|l?chmod|l?chown|iterdir|glob|rglob|walk|scandir|listdir|home|expanduser|cwd|move\w*|copy\w+|"
                   r"system|popen|Popen|exec[lv]\w*|\w*spawn\w*|fork\w*|kill\w*|startfile|environb?|getenv|putenv|modules|import_module|load_module|exec_module|get_type_hints|attrgetter|methodcaller|Formatter|get_field|"
                   r"(?:gi|cr|ag|tb|f)_\w+|obj|parser|os|sys|subprocess|shutil|builtins|importlib|socket|ssl|io|codecs|pickle|marshal|ctypes|posix|nt|inspect|types|gc|threading|"
                   r"setattr|syspath_prepend|chdir|skip\w*|xfail|exit|importorskip|hookimpl|autouse|connect\w*|urlopen|urlretrieve|request|Web|fetch", re.ASCII)
FINE_IN_TESTS = {"write_text", "write_bytes", "read_text", "read_bytes", "mkdir", "setattr", "syspath_prepend", "chdir"}
HEADING = re.compile(r"^## .*$", re.M)
SECRET = re.compile(r"sk-ant-|gh[pousr]_\w{20}|github_pat_|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY")
LINK = re.compile(r"(?:https?|ftp|wss?|git\+\w+|ssh|file|data|javascript):\\*/?|\\*/\\*/(?=[\w-]+\.)|www\.|\b(?:pip|pipx|uvx?|npm|npx|curl|wget)\s+(?:install|tool|run|-|https?)", re.I)
ADDRESS = re.compile(r"(?<![\w.])(?:https?:)?//([\w-]+(?:\.[\w-]+)*\.[a-z]{2,})(?::\d+)?(/[\w.~-]*)?", re.I)


def addresses(text: str) -> set[str]:
    return {registry.place(f"https://{m[1]}{m[2] or ''}") for m in ADDRESS.finditer(text)}


def own_names(source: str) -> set[str]:
    """What one of our own modules defines itself. A module it has imported is not one of them."""
    found = set()
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            found.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            found |= {n.id for t in (node.targets if isinstance(node, ast.Assign) else [node.target]) for n in ast.walk(t) if isinstance(n, ast.Name)}
    return found


WRITES = re.compile(r"open|write_\w+|unlink|removedirs|rmtree|rename|touch|mkdir|makedirs")  # not remove: lists have it too, and os.remove shows as a use of os


def writers(tree: ast.AST) -> dict[str, str]:
    """The functions of a file that write files: name -> their whole text."""
    return {f.name: ast.unparse(f) for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and
            any(isinstance(n, ast.Name) and n.id == "open" or isinstance(n, ast.Attribute) and WRITES.fullmatch(n.attr) for n in ast.walk(f))}


def _parts(statement: ast.stmt) -> tuple[list[ast.AST], str]:
    """The nodes of one statement without the statements inside it, and their text."""
    nodes, texts, queue = [], [], [(statement, False)]
    while queue:
        node, inside = queue.pop()
        nodes.append(node)
        if not inside and isinstance(node, (ast.expr, ast.pattern)):
            texts.append(ast.unparse(node))
            inside = True
        queue += [(n, inside) for n in ast.iter_child_nodes(node) if not isinstance(n, ast.stmt)]
    return nodes, f"{type(statement).__name__} {' | '.join(texts)}"


# Here the arguments decide what happens: which file, which program, which address.
STRONG = re.compile(r"open|write_\w+|unlink|removedirs|rmtree|rename|touch|mkdir|makedirs|\w*link_to|symlink|system|popen|Popen|exec\w*|\w*spawn\w*|fork\w*|kill\w*|startfile|putenv|getenv|environb?|"
                    r"eval|__import__|import_module|urlopen|urlretrieve|request|connect\w*")


def _names(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def origins(tree: ast.Module, writing: dict[str, str]) -> set[str]:
    """Where the arguments of strong calls come from: every definition in this file that leads to them. A path or a command can also
    be changed far away from the call that uses it, for example in a constant."""
    top: dict[str, list[ast.stmt]] = {}
    for node in tree.body:
        for name in {node.name} if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}:
            top.setdefault(name, []).append(node)
    imported = {a.asname or a.name.partition(".")[0] for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}

    def strong(func: ast.expr) -> bool:
        if isinstance(func, ast.Name):
            return bool(STRONG.fullmatch(func.id)) or func.id in writing or func.id == "compile"
        return isinstance(func, ast.Attribute) and (bool(STRONG.fullmatch(func.attr)) or func.attr in writing
                                                    or func.attr in ("remove", "replace") and isinstance(func.value, ast.Name) and func.value.id in imported)
    found = set()
    for scope in tree.body:
        local: dict[str, list[ast.stmt]] = {"self": [scope]} if isinstance(scope, ast.ClassDef) else {}
        for statement in ast.walk(scope):
            if isinstance(statement, ast.stmt) and statement is not scope:
                for n in _parts(statement)[0]:
                    if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                        local.setdefault(n.id, []).append(statement)
        queue, seen = [], set()
        for n in ast.walk(scope):
            if isinstance(n, ast.Call) and strong(n.func):
                method = isinstance(n.func, ast.Attribute) and n.func.attr.startswith("write_")  # what is written is no path
                queue += _names(n.func.value) if method else _names(n)
            elif isinstance(n, ast.Subscript) and isinstance(n.value, ast.Attribute) and STRONG.fullmatch(n.value.attr):
                queue += _names(n)
        while queue:
            if (name := queue.pop()) in seen:
                continue
            seen.add(name)
            for node in (*local.get(name, ()), *top.get(name, ())):
                whole = node in tree.body
                found.add(f"{name} = {ast.unparse(node) if whole else _parts(node)[1]}")
                queue += _names(node) if whole else {n.id for n in _parts(node)[0] if isinstance(n, ast.Name)}
    return found


def powers(source: str, own: Callable[[str], str | None], test: bool = False) -> Counter:
    """Everything in a Python file that the lists above do not know, with the text of the statement it stands in: the same call with
    other arguments is another power. A function that writes files counts as a whole. own: name of one of our modules -> its source."""
    tree = ast.parse(source)
    safe = {k: set(v.split()) if v else None for k, v in {**SAFE, **(SAFE_IN_TESTS if test else {})}.items()}
    modules: dict[str, tuple[str, set[str] | None]] = {}  # name in this file -> (module, names it may use from it; None is every public one)
    found, writing = Counter(), {} if test else writers(tree)
    found.update(f"{name}, which writes files: {text}" for name, text in writing.items())
    if not test:
        found.update(f"what a strong call is given: {text}" for text in origins(tree, writing))

    def ours(module: str) -> set[str]:
        text = own(module)
        return set() if text is None or module in NETWORK else own_names(text) - (set() if test else writers(ast.parse(text)).keys())

    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        where = "" if isinstance(node, ast.Import) else (node.module or "") if not node.level else f"noosbridge.{node.module}" if node.module else "noosbridge"
        for a in node.names:
            name, fine = a.asname or a.name.partition(".")[0], False
            if isinstance(node, ast.Import):
                fine = a.name in safe and ("." not in a.name or bool(a.asname))
                modules[name] = a.name, safe[a.name] if fine else set()
            elif node.level > 1:
                pass
            elif where == "noosbridge" and own(a.name) is not None:
                modules[name] = a.name, ours(a.name)
                fine = a.name not in NETWORK
            elif where == "noosbridge":
                fine = a.name in own_names(own("__init__") or "")
            elif where.startswith("noosbridge."):
                fine = a.name in ours(where.removeprefix("noosbridge."))
            elif where in safe:
                fine = a.name in safe[where] if safe[where] is not None else a.name != "*" and not a.name.startswith("_")
            if not fine:
                found[f"import {where + '.' if where else ''}{a.name}{' as ' + a.asname if a.asname else ''}"] += 1

    defined = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.ClassDef))} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store)}
    for statement in ast.walk(tree):
        if not isinstance(statement, ast.stmt) or isinstance(statement, (ast.Import, ast.ImportFrom)):
            continue
        nodes, text = _parts(statement)
        bases = {id(n.value) for n in nodes if isinstance(n, ast.Attribute)}
        calls = {id(n.func): n for n in nodes if isinstance(n, ast.Call)}
        used = set()
        for n in nodes:
            if isinstance(n, ast.Name):
                if n.id in modules and (id(n) not in bases or not isinstance(n.ctx, ast.Load)) and not (test and own(modules[n.id][0]) is not None):
                    used.add(f"the module {n.id} as a value")
                elif n.id in writing or n.id not in DUNDER_NAMES and (hasattr(builtins, n.id) and n.id not in BUILTINS or re.fullmatch(r"__\w+__", n.id)):
                    used.add(n.id)
            elif isinstance(n, ast.Attribute):
                base = modules.get(n.value.id) if isinstance(n.value, ast.Name) else None
                if base:
                    if n.attr.startswith("_") and n.attr not in DUNDER_ATTRIBUTES or base[1] is not None and n.attr not in base[1] or not isinstance(n.ctx, ast.Load):
                        used.add(f"{base[0]}.{n.attr}")
                elif REACH.fullmatch(n.attr) and n.attr not in DUNDER_ATTRIBUTES and not (test and n.attr in FINE_IN_TESTS):
                    used.add(f".{n.attr}")
                elif n.attr.startswith("_") and n.attr not in defined | DUNDER_ATTRIBUTES | {"_replace", "_asdict"}:
                    used.add(f".{n.attr}")
                elif n.attr == "replace" and not ((c := calls.get(id(n))) and (len(c.args) >= 2 or c.keywords)):
                    used.add(".replace")  # of a path: it moves a file
            elif isinstance(n, ast.MatchClass):
                used |= {f".{a}" for a in n.kwd_attrs if REACH.fullmatch(a) or a.startswith("_")}
            elif isinstance(n, ast.keyword) and n.arg == "autouse":
                used.add("autouse")
        found.update(f"{u} in {text}" for u in used)
    return found


def judge_code(files: dict[str, tuple[str | None, str | None]], modes: set[str], known: set[str], own: Callable[[str], str | None], most_files: int, most_lines: int) -> tuple[list[str], list[str]]:
    """(why the change is refused, why it needs a person). files: path -> (text before, text after), None when absent or not text.
    known: addresses that are in the repository already. own: name of one of our modules -> its source."""
    refuse, person, added = [], [], 0
    if modes - {"100644"}:
        refuse.append(f"file modes {', '.join(sorted(modes - {'100644'}))}: links and executables are not accepted")
    for path, (before, after) in files.items():
        if CLOSED.match(path):
            refuse.append(f"{path} belongs to the machinery")
            continue
        if not OPEN.fullmatch(path):
            refuse.append(f"{path} is not a place or a type of file the company works on")
            continue
        if after is None:
            person.append(f"{path} is deleted or is not text")
            continue
        if path in KERNEL or WAITS.match(path):
            person.append(f"{path} always needs a person")
        old, new = Counter((before or "").split("\n")), Counter(after.split("\n"))
        fresh = "\n".join((new - old).elements())
        added += fresh.count("\n") + 1
        if SECRET.search(fresh):
            refuse.append(f"{path} contains something that looks like a key")
        strange = addresses(fresh) - known
        if strange or LINK.search(ADDRESS.sub(" ", fresh)):
            person.append(f"{path}: new links: {', '.join(sorted(strange)[:5]) or 'hidden or for an installer'}")
        test = path.startswith("tests/")
        if test and before and any(line.strip() for line in old - new):
            person.append(f"{path}: lines of a test were changed or removed")
        if test and not re.fullmatch(r"tests/test_\w+\.py", path):
            person.append(f"{path} is not a file of tests, but tests may load it")
        if path == "CHANGELOG.md" and (HEADING.findall(before or "") != HEADING.findall(after) or after.count("\n## [Unreleased]\n") != 1):
            person.append("CHANGELOG.md: the headings of the versions changed, and releases need them")
        if path.endswith(".py"):
            try:
                more = powers(after, own, test) - powers(before or "", own, test)
            except Exception as e:  # the parser itself fails on hostile files, with MemoryError and others
                refuse.append(f"{path} cannot be read as Python: {type(e).__name__}")
                continue
            if more:
                person.append(f"{path} uses " + "; ".join(x[:160] for x in sorted(more)[:8]))
        elif re.search(r"\.(?:js|html|css)$", path):
            person.append(f"{path} runs in a browser")
    if any(p.startswith("noosbridge/") and p.endswith(".py") for p in files) and not any(p.startswith("tests/") for p in files):
        person.append("the code changed and no test did")
    if len(files) > most_files or added > most_lines:
        person.append(f"{len(files)} files and {added} new lines are too much for one step")
    return refuse, person
