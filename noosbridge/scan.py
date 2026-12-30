"""noosbridge scan: tìm chỗ gọi API của nhà cung cấp trong mã nguồn, mỗi thư mục là một dự án (một khách).

Chỉ đọc tệp trên máy, không gửi gì đi. Kết quả chỉ có tên miền, đường dẫn, tên tệp và số dòng; không in dòng mã,
phần sau dấu ? hay user:password@. Phần nối chuỗi in thành {}, đoạn giống khoá hoặc mã dài in thành {…}.

Khi có --changes (tệp do noosbridge openapi --out ghi ra):
  "khớp": tên miền của nhà cung cấp và đường dẫn đã đổi nằm trong cùng một chuỗi.
  "có thể liên quan": chỉ thấy đường dẫn mà không thấy tên miền, hoặc đường dẫn mới khớp một phần.
Phương thức (GET, POST...) không xét, vì thường nằm ở chỗ khác trong mã.
Phần đầu như /api hay /v1 có thể nằm trong biến BASE_URL, nên đường dẫn thiếu phần này vẫn được báo "có thể liên quan".
Bỏ qua vì quá dễ trùng: từ đơn không có dấu /, như get("orders"); đường dẫn đi cùng một tên miền khác không phải của hãng.
Tệp .env: chỉ báo tên miền và số dòng, không in đường dẫn.

Không tìm thấy không chứng minh là không dùng: tên miền có thể nằm trong cơ sở dữ liệu, biến môi trường trên máy chủ,
thư viện của hãng, hoặc được ghép từ nhiều mảnh.
"""
import argparse
import bisect
import glob
import json
import os
import re
import stat
from dataclasses import asdict, dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from urllib.parse import urlsplit

from . import InputError, vendors
from .openapi import BREAK, REVIEW, SKIPPED, clean

MATCH, MAYBE = "khớp", "có thể liên quan"
NOTE = ("Không tìm thấy không chứng minh là không dùng: tên miền có thể nằm trong cơ sở dữ liệu, biến môi trường, "
        "thư viện của hãng hoặc được ghép từ nhiều mảnh.")
MAX_BYTES = 2_000_000
SKIP_FOLDERS = {
    ".git", ".hg", ".svn", "node_modules", "bower_components", "vendor", "site-packages", "Pods", "build", "dist", "out", "target",
    "__pycache__", ".venv", "venv", ".tox", ".next", ".nuxt", ".gradle", ".terraform", ".pytest_cache", ".mypy_cache", "coverage",
}

# Chỗ chèn biến trong chuỗi: ${id} #{id} {{ id }} {id} $id $a->b %s %1$s %(id)s \(id) <int:id>
HOLE = (r"(?:[$#]?\{[^{}\n]{0,200}\}|\{\{[^{}\n]{0,200}\}\}|\$\w+(?:->\w+|\[[^\]\n]{0,60}\])*"
        r"|%[sv]|%d(?![0-9a-fA-F])|%\d\$[sd]|%\(\w+\)[sd]|\\\(\w+\)|(?<=/)<[\w:]{1,40}>)")
PIECE = rf"(?:{HOLE}|[\w\-.~%+*:!])"
PATH = rf"(?:\\?/{PIECE}*)*"
# Không mẫu nào bắt buộc phần đuôi, nên không có chuyện dò lại theo cấp số nhân trên tệp lạ.
AFTER_HOST = re.compile(rf"(?::\d+|:{HOLE})?({PATH})")
SCHEME = r"(?:\w{1,10}:\\?/\\?/)"
LONE_PATH = re.compile(rf"(?:(?<=[\"'`])|(?<![^\s=:(>,\[])(?={SCHEME}?{HOLE}{{0,3}}\\?/))({HOLE})?((?:\\?/){{0,2}}{PIECE}+{PATH})")
HOST_IN_PATH = re.compile(r"(?:[\w{}]*:)?//([^/]*)")  # "https://{}/v1/orders" sau khi đã làm sạch
JOINED = re.compile(r"[\"'`]\s*(?:\+|\.\.|\.(?!\w)|~|&|<<)")  # chuỗi còn được nối tiếp: "/orders/" + id


# --- Thay đổi cần đối chiếu ---

@dataclass
class Route:
    path: list[str]
    changes: list[dict] = field(default_factory=list)


@dataclass
class Changes:
    routes: list[Route]
    everywhere: list[dict]   # đổi máy chủ hoặc cách xác thực
    hosts: set[str]
    bases: list[list[str]]
    title: str


def _segments(path: str) -> list[str]:
    return [s for s in path.split("/") if s]


def load_changes(path: Path) -> Changes:
    try:
        data = json.loads(path.read_bytes().decode("utf-8-sig"))
        servers = [urlsplit(s) for s in data["old"]["servers"]]
        found = [*data["changes"], *({**c, "severity": SKIPPED, "rule": "not-compared", "server": None} for c in data["not_compared"])]
        routes: dict[str, Route] = {}
        everywhere = []
        for c in found:
            entry = {k: clean(c[k]) if isinstance(c[k], str) else c[k] for k in ("severity", "rule", "method", "path", "where", "message", "server")}
            if c["path"]:
                routes.setdefault(c["path"], Route(_segments(c["path"]))).changes.append(entry)
            elif c["severity"] != SKIPPED:
                everywhere.append(entry)
        bases = {s.path.rstrip("/"): _segments(s.path) for s in servers}
        # "https://{host}/v1" không cho biết tên miền nào cả.
        hosts = {s.hostname for s in servers if s.hostname and ("{" not in s.hostname or "." in re.sub(r"\{[^{}]*\}", "", s.hostname).strip("."))}
        return Changes(list(routes.values()), everywhere, hosts, list(bases.values()), clean(data["old"]["title"]))
    except OSError as e:
        raise InputError(f"Không đọc được tệp thay đổi {path}: {e.strerror}.") from None
    except (ValueError, KeyError, TypeError, AttributeError):
        raise InputError(f"Tệp {path} không phải kết quả của noosbridge openapi --out.") from None


# --- So đường dẫn ---

# Phần đầu hay nằm sẵn trong BASE_URL: /v1, /2024-01, /{version}, /api
API_ROOT = re.compile(r"v\d[\w.]*|\d{4}-\d{2}(?:-\d{2})?|\{(?:api[_-]?)?v(?:er(?:sion)?)?\}|apis?|openapi|rest", re.IGNORECASE)


def _roots(route: list[str]) -> list[int]:
    """Các chỗ mà đường dẫn có thể bắt đầu khi phần đầu nằm trong biến. /admin/api/2024-01/orders: 0, 2, 3."""
    found = [0]
    for i, segment in enumerate(route[:-1][:4]):
        if API_ROOT.fullmatch(segment):
            found.append(i + 1)
        elif "{" in segment:
            break
    return found


def _like(text: str, template: str) -> bool:
    """Dùng fnmatch vì nó không dò lại theo cấp số nhân khi mẫu có nhiều chỗ chèn."""
    return fnmatchcase(text, "*".join(glob.escape(p) for p in re.split(r"\{[^{}]*\}", template)))


def _fit(want: str, seen: str) -> int | None:
    """2: đúng chữ, 1: đúng chỗ của tham số, 0: chỉ có thể đúng, None: khác."""
    if want == seen:
        return 2
    if "{" in want:
        if not _like(seen, want):
            return None
        return 1 if "{" in seen or re.search(r"\d", seen) else 0  # /orders/search chưa chắc là /orders/{id}
    return 0 if "{" in seen and _like(want, seen) else None


def match_path(base: list[str], route: list[str], seen: list[str], joined: bool, slash: bool) -> str | None:
    """joined: chuỗi còn được nối tiếp. slash: chuỗi kết thúc bằng /."""
    want = base + route
    if not seen or len(seen) > len(want) or (len(seen) < len(want) and not (joined or slash)):
        return None
    fits = [_fit(w, s) for w, s in zip(want, seen)]
    if None in fits:
        return None
    start = len(base) + _roots(route)[-1]
    if all("{" in w for w in want[start:]):
        start = 0
    if 2 not in fits[start:]:  # chỉ trùng phần gốc như /v1 thì chưa nói lên điều gì
        return None
    return MATCH if len(seen) == len(want) and 0 not in fits and not (joined and slash) else MAYBE


# --- Quét ---

@dataclass(frozen=True)
class Target:
    host: str                 # "*.x.vn" khớp mọi tên miền con, "{shop}.x.vn" khớp đúng một nhãn
    vendors: tuple[str, ...]  # mã trong danh bạ; nhiều mã khi các hãng dùng chung tên miền, rỗng khi không có trong danh bạ
    name: str
    limit: str | None = None  # MATCH: thay đổi là của tên miền này, MAYBE: chưa chắc, None: của hãng khác


@dataclass
class Usage:
    vendors: tuple[str, ...]
    name: str
    host: str | None
    path: str | None
    file: str
    line: int
    match: str | None = None
    changes: list[dict] = field(default_factory=list)


@dataclass
class Project:
    name: str
    dir: str
    files: int = 0
    usages: list[Usage] = field(default_factory=list)
    skipped: dict[str, list[str]] = field(default_factory=lambda: {"folders": [], "large": [], "binary": [], "links": [], "unreadable": []})

    def counts(self) -> dict[str, int]:
        return {"usages": sum(u.host is not None for u in self.usages), **{m: sum(u.match == m for u in self.usages) for m in (MATCH, MAYBE)}}


def host_name(text: str) -> str:
    """Nhận cả "https://api.x.vn/v1" lẫn "api.x.vn"."""
    host = re.sub(r"^\w+://", "", text.strip().lower()).split("/")[0].rpartition("@")[2].split(":")[0]
    if not re.fullmatch(r"(?:\*\.)?[\w-]+(?:\.[\w-]+)*", host):
        raise InputError(f'"{clean(text)}" không phải tên miền.')
    return host


def _covers(pattern: str, host: str) -> bool:
    if pattern == host:
        return True
    labels = r"[^.]+".join(re.escape(p) for p in re.split(r"\{[^{}]*\}", pattern.removeprefix("*.")))
    return re.fullmatch((r"(?:.+\.)" if pattern.startswith("*.") else "") + labels, re.sub(r"\{[^{}]*\}", "x", host)) is not None


def _host_regex(host: str) -> re.Pattern:
    """Ranh giới hai đầu: api.x.vn không khớp myapi.x.vn, a.api.x.vn, api.x.vn.evil.com hay api.x.vn@evil.com."""
    if host.startswith("*."):
        body = rf"(?<=[\w}}\"'`]\.){re.escape(host[2:])}"
    else:  # nhãn trống khi tên miền được nối chuỗi: "https://" + shop + ".x.vn"
        body = rf"(?:[\w-]+|{HOLE}|(?<=[\"'`]))".join(re.escape(p) for p in re.split(r"\{[^{}]*\}", host))
        body = rf"(?:(?<![\w.-])|(?<=%2F)){body}"
    return re.compile(rf"{body}(?![\w-])(?!\.[\w-])(?!@)(?!:[^\s/@\"'`]{{0,200}}@)", re.IGNORECASE)


def _like_secret(part: str) -> bool:
    """Số hoặc mã dài, hay chữ và số xen kẽ nhiều lần như aB3xK9mQ2p."""
    return bool(re.search(r"\d{8,}|[0-9a-fA-F]{16,}", part) or (len(part) >= 20 and re.search(r"\d", part))
                or (len(part) >= 10 and len(re.findall(r"[A-Za-z]\d", part)) >= 3))


def _tidy(raw: str, public=frozenset()) -> str:
    """Đường dẫn an toàn để in: bỏ mã nằm trong chỗ chèn biến, che đoạn giống khoá.

    public: các đoạn có sẵn trong tài liệu API. Chúng không phải khoá, và nếu che thì sẽ sót chỗ gọi bị ảnh hưởng.
    """
    path = re.sub(HOLE, "{}", raw.replace("\\/", "/"))
    path = re.split(r"%(?:3f|23|26|3d|40)", path, flags=re.IGNORECASE)[0].rstrip(".:!*")
    parts = []
    for part in path.split("/"):
        if re.fullmatch(r":[A-Za-z_]\w*", part):
            part = "{}"
        elif part not in public and _like_secret(part):
            part = "{…}"
        parts.append(part)
    return clean("/".join(parts))


class Scanner:
    def __init__(self, targets: list[Target], changes: Changes | None = None, owner: tuple[tuple[str, ...], str] = ((), ""), private=lambda path: False):
        """owner: (các mã, tên) nhà cung cấp của tệp thay đổi, ghi vào các chỗ chỉ thấy đường dẫn. private: tệp nào không được mở."""
        self.private = private
        exact_first = sorted(targets, key=lambda t: (t.host.startswith("*."), "{" in t.host))
        self.targets = [(t, max(re.split(r"\{[^{}]*\}|^\*", t.host), key=len), _host_regex(t.host)) for t in exact_first]
        self.changes, self.owner = changes, owner
        self.lone: dict[tuple, list[dict]] = {}  # cùng một đường dẫn lặp lại nhiều lần trong mã
        self.words = {s for r in changes.routes for s in r.path if "{" not in s} if changes else set()
        self.public = self.words.union(*changes.bases) if changes else set()

    def project(self, root: Path) -> Project:
        found = Project(clean(root.resolve().name or root), clean(root))
        for path in _files(root.resolve(), found.skipped):
            name = clean(path.relative_to(root.resolve()).as_posix())
            try:
                if self.private(path):
                    found.skipped.setdefault("private", []).append(name)
                    continue
                raw = path.read_bytes()
            except OSError:
                found.skipped["unreadable"].append(name)
                continue
            wide = raw.startswith((b"\xff\xfe", b"\xfe\xff"))
            if not wide and b"\0" in raw[:8192]:
                found.skipped["binary"].append(name)
                continue
            found.files += 1
            found.usages += self.text(raw.decode("utf-16" if wide else "utf-8", "replace"), name)
        return found

    def text(self, text: str, file: str) -> list[Usage]:
        base = file.rpartition("/")[2]
        secret = base == ".envrc" or base.startswith(".env") or base.endswith(".env")  # chỉ báo tên miền, không đụng tới giá trị
        lines = [m.start() for m in re.finditer("\n", text)]
        found: dict[tuple, Usage] = {}
        for usage, start in [*self._hosts(text, file), *self._lone_paths(text, file)]:
            usage.line = bisect.bisect_left(lines, start) + 1
            if secret:
                usage.path = None
            known = found.setdefault((usage.host, usage.path, usage.line, usage.match), usage)
            if known is not usage:  # hai chỗ trên một dòng .env
                known.changes += [c for c in usage.changes if c not in known.changes]
        return sorted(found.values(), key=lambda u: u.line)

    def _hosts(self, text: str, file: str):
        lower, taken = text.lower(), set()
        for target, core, regex in self.targets:
            for m in regex.finditer(text) if core in lower else ():
                before = text[max(0, m.start() - 200):m.start()]
                scheme = re.search(r"(\w+):\\?/\\?/[^/\s\"'`]*$", before)
                if m.end() in taken or (before.endswith("@") and not scheme):  # đã báo, hoặc là địa chỉ email
                    continue
                taken.add(m.end())
                rest = AFTER_HOST.match(text, m.end())
                usage = Usage(target.vendors, target.name, target.host, _tidy(rest[1], self.public) or None, file, 0)
                if target.limit:
                    hits = self._judge(usage, target.limit, bool(JOINED.match(text, rest.end())), scheme and scheme[1].lower())
                    usage.changes = [{**c, "match": MAYBE if target.limit == MAYBE else level} for level, c in hits]
                    usage.match = min((c["match"] for c in usage.changes), key=(MATCH, MAYBE).index, default=None)
                yield usage, m.start()

    def _judge(self, usage: Usage, limit: str, joined: bool, scheme: str | None) -> list[tuple[str, dict]]:
        path, slash = usage.path or "", (usage.path or "").endswith("/")
        seen = _segments(path)
        hits = []
        # Chưa chắc thay đổi là của tên miền này thì chỉ đường dẫn mới là dấu hiệu, còn đổi xác thực thì không.
        for c in self.changes.everywhere if limit == MATCH else ():
            level = MATCH
            if c["server"]:
                server = urlsplit(c["server"])
                base = _segments(server.path)
                if (server.hostname and not _covers(usage.host, server.hostname)) or (server.scheme and scheme and server.scheme != scheme):
                    continue
                fits = [_fit(w, s) for w, s in zip(base, seen)]
                if None in fits:
                    continue
                if len(seen) < len(base) or 0 in fits:  # chưa thấy hết đường dẫn gốc
                    level = MAYBE
            hits.append((level, c))
        for route in self.changes.routes:
            levels = [match_path(base, route.path, seen, joined, slash) for base in self.changes.bases or [[]]]
            if not any(levels):  # thiếu phần gốc, hoặc bản cũ không ghi phần gốc
                starts = range(len(seen)) if not self.changes.bases else (0,)
                levels = [MAYBE for i in starts for root in _roots(route.path) if match_path([], route.path[root:], seen[i:], joined, slash)]
            if any(levels):
                hits += [(MATCH if MATCH in levels else MAYBE, c) for c in route.changes]
        return hits

    def _lone_paths(self, text: str, file: str):
        if not any(w in text for w in self.words):
            return
        for m in LONE_PATH.finditer(text):
            path = _tidy(m[2], self.public)
            if host := HOST_IN_PATH.match(path):
                if re.fullmatch(r"(?:\{\})+(?::(?:\d+|\{\}))?", host[1]):
                    path = path[host.end():]
                elif not (m[1] and path.startswith("//")):  # tên miền viết rõ: của hãng thì _hosts đã báo, còn lại là của nơi khác
                    continue
            seen = _segments(path)
            if not (path.startswith("/") or m[1] or len(seen) > 1) or not self.words.intersection(seen):
                continue
            joined, slash = bool(JOINED.match(text, m.end())), path.endswith("/")
            key = path, joined, slash
            if key not in self.lone:
                holes = next((i for i, s in enumerate(seen) if s.replace("{}", "")), 0)  # {BASE}/{VERSION}/orders: phần đầu là biến
                routes = [r for r in self.changes.routes if any(self._lone_match(r.path, tail, joined, slash) for tail in (seen, seen[holes:]))]
                self.lone[key] = [{**c, "match": MAYBE} for r in routes for c in r.changes]
            if self.lone[key]:
                yield Usage(*self.owner, None, path, file, 0, MAYBE, list(self.lone[key])), m.start(2)

    def _lone_match(self, route: list[str], seen: list[str], joined: bool, slash: bool) -> bool:
        """Đường dẫn đứng một mình dễ trùng tình cờ, nên đòi từng đoạn phải khớp rõ."""
        for base, want in [*((b, route) for b in self.changes.bases), *(([], route[root:]) for root in _roots(route))]:
            if match_path(base, want, seen, joined, slash) and all(_fit(w, s) for w, s in zip(base + want, seen)):
                return True
        return False


def _files(root: Path, skipped: dict[str, list[str]]):
    def name(path: str) -> str:
        return clean(Path(path).relative_to(root).as_posix())

    def leaves(path: str) -> bool:
        try:
            return not Path(path).resolve().is_relative_to(root)
        except (OSError, RuntimeError):  # liên kết vòng, không có đích
            return False

    for folder, folders, files in os.walk(root, onerror=lambda e: skipped["unreadable"].append(name(e.filename))):
        keep = []
        for d in sorted(folders):
            path = os.path.join(folder, d)
            if os.path.islink(path):  # đích nằm trong dự án thì đằng nào cũng được quét
                if leaves(path):
                    skipped["links"].append(name(path))
            elif d in SKIP_FOLDERS or os.path.exists(os.path.join(path, "pyvenv.cfg")):
                skipped["folders"].append(name(path))
            else:
                keep.append(d)
        folders[:] = keep
        for f in sorted(files):
            path = os.path.join(folder, f)
            try:
                info = os.lstat(path)
            except OSError:
                skipped["unreadable"].append(name(path))
                continue
            if stat.S_ISLNK(info.st_mode):
                if leaves(path):
                    skipped["links"].append(name(path))
            elif stat.S_ISREG(info.st_mode):  # đọc pipe hay thiết bị có thể treo mãi
                if info.st_size > MAX_BYTES:
                    skipped["large"].append(name(path))
                else:
                    yield Path(path)


# --- Lệnh ---

def register(commands) -> None:
    p = commands.add_parser("scan", help="tìm chỗ gọi API của nhà cung cấp trong mã nguồn",
                            description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("dirs", type=Path, nargs="+", metavar="DIR", help="thư mục mã nguồn, mỗi thư mục là một dự án")
    p.add_argument("--changes", type=Path, metavar="FILE", help="kết quả của noosbridge openapi --out, để đánh dấu chỗ bị ảnh hưởng")
    p.add_argument("--vendor", metavar="SLUG", help="chỉ tìm một nhà cung cấp trong danh bạ, ví dụ sapo")
    p.add_argument("--host", action="append", default=[], metavar="NAME", help="tìm thêm tên miền chưa có trong danh bạ, dùng được nhiều lần")
    p.add_argument("--json", action="store_true", help="in kết quả JSON")
    p.set_defaults(func=run)


TEST_HOST = re.compile(r"(?:^|[.-])(?:localhost|local|test|dev|develop|staging|stg|uat|sandbox|sbx|mock|demo)\d*(?=[.-]|$)|^[^.]*$|^[\d.]+$|(?:^|\.)example\.(?:com|org|net)$")


def _site(host: str) -> str:
    """sandbox.x.com.vn và api.x.com.vn cùng thuộc x.com.vn."""
    labels = host.split(".")
    return ".".join(labels[-3 if labels[-2:-1] and labels[-2] in ("com", "net", "org", "gov", "edu", "co") else -2:])


def plan(directory, vendor: str | None = None, hosts=(), changes: Changes | None = None) -> tuple[list[Target], tuple[tuple[str, ...], str]]:
    """Chọn tên miền cần tìm, và quyết định thay đổi trong tệp thuộc về nhà cung cấp nào."""
    if vendor:
        chosen = [v for v in directory if v.slug == vendor]
        if not chosen:
            raise InputError(f'Danh bạ không có "{clean(vendor)}". Các mã đang có: {", ".join(v.slug for v in directory)}.')
        directory = chosen
    users: dict[str, list] = {}
    for v in directory:
        for h in v.api_hosts:
            users.setdefault(host_name(h), []).append(v)
    known = {h: (tuple(v.slug for v in vs), " hoặc ".join(v.name for v in vs)) for h, vs in users.items()}
    asked = {host_name(h): ((), host_name(h)) for h in hosts}
    declared = changes.hosts if changes else set()
    owners = {who for h, who in known.items() if any(_covers(h, d) or _covers(d, h) for d in declared)}
    extra = {d: ((), changes.title) for d in declared if not any(_covers(h, d) for h in {**known, **asked})}
    # Tệp chỉ ghi localhost hay máy chủ thử thì chưa biết tên miền thật: xét hãng có cùng tên miền gốc, không có thì xét mọi hãng.
    siblings = {h for h in known if _site(h) in map(_site, declared)}
    guesses = () if owners else siblings or (known if all(map(TEST_HOST.search, declared)) else ())
    targets = []
    for host, who in {**extra, **asked, **known}.items():
        certain = changes and (vendor or who in owners or host in asked or host in declared)
        targets.append(Target(host, *who, MATCH if certain else MAYBE if changes and host in guesses else None))
    if owners:
        return targets, min(owners)
    return targets, ((directory[0].slug,), directory[0].name) if vendor else ((), changes.title if changes else "")


def _warnings(targets: list[Target], changes: Changes | None) -> list[str]:
    if not changes or any(t.limit == MATCH and not TEST_HOST.search(t.host) for t in targets):
        return []
    text = "Tệp thay đổi không cho biết tên miền thật của API" + (f" (chỉ ghi {', '.join(sorted(changes.hosts))})" if changes.hosts else "")
    if changes.everywhere:
        text += f", nên chưa đánh dấu {len(changes.everywhere)} thay đổi áp dụng cho toàn bộ API"
    return [f"{text}. Thêm --vendor hoặc --host để đối chiếu đúng nơi."]


def _print(projects: list[Project], silent: list[str], warnings: list[str], changes: bool) -> None:
    for p in projects:
        print(f"== {p.name} ==  {p.files} tệp")
        groups: dict[str, list[Usage]] = {}  # một đường dẫn hay lặp lại ở nhiều tệp
        for u in p.usages:
            groups.setdefault(repr((u.match, u.name, u.host, u.path, u.changes)), []).append(u)
        for u, *others in groups.values():
            called = f"{u.host or ''}{u.path or ''}" or "(đường dẫn trong .env, không in ra)"
            print(f"  {f'[{u.match}] ' if u.match else ''}{u.name or 'chưa rõ hãng'}  {called}  {', '.join(f'{x.file}:{x.line}' for x in (u, *others))}")
            shown = sorted(u.changes, key=lambda c: (c["match"] != MATCH, (BREAK, REVIEW, SKIPPED).index(c["severity"])))
            for c in shown[:3]:
                print(f"      {c['severity']}{' (có thể)' if c['match'] != u.match else ''}: {' '.join(x for x in (c['method'], c['path']) if x) or 'toàn bộ API'}, {c['message']}")
            if len(shown) > 3:
                print(f"      và {len(shown) - 3} thay đổi khác, xem --json")
        if not p.usages:
            print("  Không thấy chỗ nào.")
        labels = {"folders": f"thư mục ({', '.join(sorted({f.rpartition('/')[2] for f in p.skipped['folders']}))})", "large": f"tệp trên {MAX_BYTES // 1_000_000} MB", "binary": "tệp nhị phân",
                  "links": "liên kết ra ngoài dự án", "unreadable": "mục không đọc được"}
        if missed := [f"{len(v)} {labels[k]}" for k, v in p.skipped.items() if v]:
            print(f"  Không quét: {', '.join(missed)}.")
        print()
    if len(projects) > 1:
        print(f"{'chỗ dùng':>8}  " + (f"{MATCH:>5}  {MAYBE:>16}  " if changes else "") + "dự án")
        for p in projects:
            c = p.counts()
            print(f"{c['usages']:>8}  " + (f"{c[MATCH]:>5}  {c[MAYBE]:>16}  " if changes else "") + p.name)
        print()
    for w in warnings:
        print(f"Lưu ý: {w}")
    if silent:
        print(f"Danh bạ chưa có tên miền API của: {', '.join(silent)}. Thêm --host để tìm.")
    print(NOTE)


@dataclass
class Found:
    projects: list[Project]
    hosts: list[str]
    silent: list[str]  # nhà cung cấp chưa có tên miền API trong danh bạ
    warnings: list[str]


def search(dirs: list[Path], changes: Changes | None = None, vendor: str | None = None, hosts=(), private=lambda path: False) -> Found:
    for d in dirs:
        if not d.is_dir():
            raise InputError(f"{d} không phải thư mục.")
    directory = vendors.load_all()
    targets, owner = plan(directory, vendor, hosts, changes)
    if not targets and not (changes and changes.routes):
        raise InputError("Chưa có tên miền API nào để tìm. Thêm --host, ví dụ --host api.example.vn.")
    scanner = Scanner(targets, changes, owner, private)
    projects = [scanner.project(d) for d in {d.resolve(): d for d in dirs}.values()]
    silent = [v.name for v in directory if not v.api_hosts and vendor in (None, v.slug)]
    return Found(projects, [t.host for t in targets], silent, _warnings(targets, changes))


def run(args) -> int:
    changes = load_changes(args.changes) if args.changes else None
    found = search(args.dirs, changes, args.vendor, args.host)
    if args.json:
        print(json.dumps({
            "projects": [{"name": p.name, "dir": p.dir, "files": p.files, "counts": p.counts(), "usages": [asdict(u) for u in p.usages],
                          "skipped": p.skipped} for p in found.projects],
            "hosts": found.hosts, "vendors_without_hosts": found.silent, "warnings": found.warnings, "note": NOTE,
        }, ensure_ascii=False, indent=2))
    else:
        _print(found.projects, found.silent, found.warnings, bool(changes))
    return 0
