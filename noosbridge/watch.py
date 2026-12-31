"""noosbridge watch: xem trang công khai của nhà cung cấp có gì khác lần trước.

Đa số nhà cung cấp không có trang thay đổi API, nên khác biệt văn bản thường là dấu hiệu công khai duy nhất.
Đó chỉ là gợi ý để mở trang gốc ra đọc, không phải kết luận.
"""
import argparse
import datetime as dt
import difflib
import glob
import gzip
import hashlib
import http.client
import io
import json
import os
import queue
import re
import shlex
import socket
import ssl
import string
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.request
import zlib
from collections import Counter
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urldefrag, urljoin, urlsplit

import yaml

from . import InputError, vendors
from .names import normalise

CHANGED, UNREADABLE, LOST = "có thay đổi", "không đọc được", "mất mốc cũ"
BASELINE, UNCHANGED = "lưu mốc lần đầu", "không đổi"
STATUSES = (CHANGED, UNREADABLE, LOST, BASELINE, UNCHANGED)
# Không dùng mã 1, vì Python cũng trả 1 khi chương trình hỏng giữa chừng.
EXIT_CHANGED, EXIT_UNSURE = 3, 4

AGENT = "api-notice-watcher"
HEADERS = {"User-Agent": f"{AGENT}/0.1", "Accept": "text/html, application/json, text/*;q=0.9, */*;q=0.5",
           "Accept-Language": "vi, en;q=0.8", "Accept-Encoding": "gzip"}
TIMEOUT, TOTAL_TIME = 20, 60  # giây: cho mỗi lần chờ máy chủ, và cho cả trang
MAX_BYTES = 5_000_000
MAX_HOPS = 5
GAP = 1.0  # giây giữa hai yêu cầu tới cùng một máy chủ
MIN_TEXT = 200  # ít chữ hơn mức này thì coi là chưa thấy nội dung trang
MIN_MAIN = 80  # khi trang tự đánh dấu phần chính: nhật ký mới chỉ một, hai mục vẫn là trang thật
SNAPSHOT_FORMAT = 2  # tăng khi đổi cách tách chữ, để không báo nhầm là trang thay đổi

HINT = re.compile(
    r"(?<!\w)(?:(?<!không )(?:ngừng|dừng|ngưng)|chấm dứt|khai tử|không còn|hết hỗ trợ|thay đổi|thay thế|nâng cấp"
    r"|chuyển đổi|bắt buộc|phiên bản|versions?|action required|deprecat\w*|discontinu\w*|sunset\w*|breaking|retire[ds]?|migrat\w*"
    r"|end[ -]of[ -](?:life|support))(?!\w)", re.I)
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_MONTH = rf"(?P<m>{'|'.join(MONTHS)})[a-z]*\.?"
DATES = [re.compile(p, re.I) for p in (
    r"(?<![\d/.-])(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})(?!\d)",
    r"(?<![\d/.-])(?P<d>\d{1,2})[/.-](?P<m>\d{1,2})[/.-](?P<y>\d{4})(?!\d)",
    r"(?:ngày (?P<d>\d{1,2}) )?tháng (?P<m>\d{1,2})(?: năm |[/-])(?P<y>\d{4})(?!\d)",
    rf"\b{_MONTH} (?P<d>\d{{1,2}})(?:st|nd|rd|th)?,{{0,2}} (?P<y>\d{{4}})\b",
    rf"\b(?P<d>\d{{1,2}})(?:st|nd|rd|th)? {_MONTH},? (?P<y>\d{{4}})\b",
)]
# Chỉ bỏ qua dòng mà cả dòng là dấu thời gian hoặc bộ đếm. "Phải báo 30 ngày trước" là thời hạn thật, nên không cắt lẻ trong câu.
_AGO = (r"(?:\d+|một|vài) (?:giây|phút|giờ|ngày|tuần|tháng|năm) trước|vừa xong"
        r"|(?:\d+|an?) (?:second|minute|hour|day|week|month|year)s? ago|just now")
_CLOCK = r"\d{1,2}:\d{2}:\d{2}(?: ?[ap]m)?"
_VIEWS = r"\d+(?:[.,]\d+)*[km]? (?:lượt (?:xem|đọc|truy cập)|views?)|(?:lượt (?:xem|đọc|truy cập)|views?) ?: ?\d+(?:[.,]\d+)*[km]?"
_LABEL = r"(?:cập nhật|đăng|giờ máy chủ|(?:last )?updated|posted|published|server time)(?: lần cuối| lúc| at)?:? ?"
NOISE = re.compile(rf"(?:(?:{_LABEL})?(?:{_AGO}|{_CLOCK}|{_VIEWS})(?:$|[ ·•,-]+))+", re.I)


class Unreadable(Exception):
    """Không lấy được nội dung trang; thông điệp là lý do cho người dùng."""


# --- Tải trang ---

@dataclass
class Reply:
    status: int
    headers: dict[str, str]  # tên viết thường
    body: bytes = b""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Web tự đi theo chuyển hướng, để kiểm tra https và robots.txt ở từng bước."""
    def redirect_request(self, *args):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _headers(message) -> dict[str, str]:
    return {k.lower(): v for k, v in message.items()}


def _send(url: str, headers: dict[str, str]) -> Reply:
    """Một yêu cầu, một trả lời, trong TOTAL_TIME giây. Chỉ gọi qua Web, nơi kiểm tra https và giữ nhịp.

    Chạy ở luồng riêng vì TIMEOUT tính lại sau mỗi byte: máy chủ nhỏ giọt phần đầu trả lời có thể giữ cả lượt xem mãi mãi.
    """
    done = queue.SimpleQueue()

    def work():
        try:
            done.put(_fetch(url, headers))
        except BaseException as e:
            done.put(e)
    threading.Thread(target=work, daemon=True).start()
    try:
        got = done.get(timeout=TOTAL_TIME)
    except queue.Empty:
        raise Unreadable(f"tải quá {TOTAL_TIME} giây chưa xong") from None
    if isinstance(got, BaseException):
        raise got
    return got


def _fetch(url: str, headers: dict[str, str]) -> Reply:
    stop = time.monotonic() + TOTAL_TIME
    try:
        with _OPENER.open(urllib.request.Request(url, headers=headers), timeout=TIMEOUT) as r:
            got = _headers(r.headers)
            body = bytearray()
            while chunk := r.read1(65536):
                body += chunk
                if len(body) > MAX_BYTES:
                    raise Unreadable(f"trang lớn hơn {MAX_BYTES // 1_000_000} MB")
                if time.monotonic() > stop:
                    raise Unreadable(f"tải quá {TOTAL_TIME} giây chưa xong")
            # Trang tải dở mà đem so thì phần thiếu sẽ bị hiểu là đã xoá.
            if got.get("content-length", "").isdigit() and int(got["content-length"]) != len(body):
                raise Unreadable("kết nối đứt khi chưa tải hết trang")
            return Reply(r.status, got, _unzip(bytes(body), got.get("content-encoding", "")))
    except urllib.error.HTTPError as e:
        with e:
            return Reply(e.code, _headers(e.headers))
    except (OSError, http.client.HTTPException, zlib.error) as e:
        cause = getattr(e, "reason", e)
        if isinstance(cause, TimeoutError):
            raise Unreadable(f"máy chủ không trả lời trong {TIMEOUT} giây") from None
        if isinstance(cause, socket.gaierror):
            raise Unreadable("không tìm thấy tên miền, hoặc máy đang không có mạng") from None
        if isinstance(cause, ssl.SSLError):
            raise Unreadable("kết nối https không hợp lệ, có thể chứng chỉ đã hết hạn") from None
        raise Unreadable(f"kết nối hỏng ({type(cause).__name__})") from None


def _unzip(body: bytes, encoding: str) -> bytes:
    if encoding.lower() in ("", "identity"):
        return body
    if encoding.lower() not in ("gzip", "x-gzip"):
        raise Unreadable("máy chủ nén trang theo kiểu công cụ này chưa đọc được")
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(body)) as f:  # đọc cả khi trang gồm nhiều đoạn gzip nối nhau
            text = f.read(MAX_BYTES + 1)
    except EOFError:
        raise Unreadable("kết nối đứt khi chưa tải hết trang") from None
    if len(text) > MAX_BYTES:
        raise Unreadable(f"trang lớn hơn {MAX_BYTES // 1_000_000} MB")
    return text


def robots_allow(text: str, url: str) -> bool:
    """RFC 9309. Không dùng urllib.robotparser vì nó bỏ qua dấu * và không lấy quy tắc dài nhất."""
    groups: dict[str, list[tuple[str, bool]]] = {}
    agents: list[str] = []
    in_rules = False
    for line in text.splitlines():
        key, _, value = line.partition("#")[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if in_rules:
                agents, in_rules = [], False
            agents.append(value.lower().partition("/")[0])
            groups.setdefault(agents[-1], [])
        elif key in ("allow", "disallow"):
            in_rules = True
            for agent in agents if value else ():
                groups[agent].append((unquote(value), key == "allow"))
    parts = urlsplit(url)
    path = unquote((parts.path or "/") + (f"?{parts.query}" if parts.query else ""))
    matching = [(len(rule), allow) for rule, allow in groups.get(AGENT, groups.get("*", []))
                if fnmatchcase(path, "*".join(map(glob.escape, rule.removesuffix("$").split("*"))) + ("" if rule.endswith("$") else "*"))]
    return max(matching, default=(0, True))[1]


class Web:
    """Chỉ https kể cả sau chuyển hướng, theo robots.txt, không dồn dập một máy chủ."""

    def __init__(self, hosts: set[str] | None = None):
        """hosts: các tên miền được phép mở, kể cả sau chuyển hướng. None là mọi tên miền."""
        self.hosts = hosts
        self.robots: dict[str, str | Unreadable] = {}
        self.last: dict[str, float] = {}

    def get(self, url: str, old: dict | None = None) -> tuple[str, Reply]:
        """Trả về (địa chỉ cuối, trả lời). old: mốc đã lưu, để hỏi máy chủ trang có đổi từ đó không."""
        url, reply = self._follow(url, old)
        if reply.status not in (200, 304):
            raise Unreadable(f"máy chủ trả mã {reply.status}")
        return url, reply

    def _follow(self, url: str, old: dict | None = None, robots: bool = True) -> tuple[str, Reply]:
        for _ in range(MAX_HOPS + 1):
            url = urldefrag(url).url
            if not is_https(url):
                raise Unreadable("trang chuyển sang địa chỉ không phải https")
            if self.hosts is not None and urlsplit(url).netloc.lower() not in self.hosts:
                raise Unreadable(f"trang chuyển sang {urlsplit(url).netloc}, tên miền này không có trong danh bạ")
            if robots and not self._allowed(url):
                raise Unreadable("robots.txt của trang không cho công cụ tự động đọc")
            asked = {}
            if old and old["final"] == url:
                asked = {h: old[k] for h, k in (("If-None-Match", "etag"), ("If-Modified-Since", "modified")) if old.get(k)}
            host = urlsplit(url).hostname
            if (wait := self.last.get(host, -GAP) + GAP - time.monotonic()) > 0:
                time.sleep(wait)
            self.last[host] = time.monotonic()
            reply = _send(url, {**HEADERS, **asked})
            if reply.status == 304 and not asked:
                raise Unreadable("máy chủ trả mã 304 dù chưa từng gửi nội dung")
            if reply.status not in (301, 302, 303, 307, 308):
                return url, reply
            url = urljoin(url, quote(reply.headers.get("location", ""), safe=string.punctuation, encoding="latin-1"))
        raise Unreadable("trang chuyển hướng quá nhiều lần")

    def _allowed(self, url: str) -> bool:
        site = f"https://{urlsplit(url).netloc}"
        if site not in self.robots:
            try:
                _, reply = self._follow(f"{site}/robots.txt", robots=False)
                if reply.status == 200:
                    self.robots[site] = reply.body.decode("utf-8-sig", "replace")
                elif 400 <= reply.status < 500 and reply.status != 429:
                    self.robots[site] = ""  # không có robots.txt nghĩa là không cấm
                else:
                    self.robots[site] = Unreadable(f"robots.txt trả mã {reply.status} nên không vào trang")
            except Unreadable as e:
                self.robots[site] = e
        rules = self.robots[site]
        if isinstance(rules, Unreadable):
            raise rules
        return robots_allow(rules, url)


def is_https(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return parts.scheme == "https" and bool(parts.hostname) and parts.port != 0  # .port báo ValueError nếu cổng sai
    except ValueError:
        return False


# --- Tách chữ ---

MARKS = {
    "skip": {"script", "style", "noscript", "template", "svg"},
    "menu": {"title", "nav", "footer"},
    "struck": {"s", "del", "strike"},
    "pre": {"pre"},
    "main": {"main"},
    "root": {"app-root"},
}
ROOTS = {"root", "app", "__next", "__nuxt", "___gatsby"}  # id của ô mà JavaScript dựng trang vào
INLINE = {"a", "abbr", "b", "bdi", "bdo", "cite", "code", "data", "del", "dfn", "em", "font", "i", "img", "ins", "kbd", "label",
          "mark", "q", "s", "samp", "small", "span", "strike", "strong", "sub", "sup", "time", "u", "var", "wbr"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}

LOGIN = re.compile(r"(?<![a-z])(?:log-?in|sign-?in|dang-?nhap|passport)(?![a-z])", re.I)


class _Reader(HTMLParser):
    """Chữ trong menu và chân trang vẫn được so, vì phiên bản mới thường hiện ở menu tài liệu trước tiên.

    Nhưng chúng không được tính vào size: trang dựng bằng JavaScript thường chỉ có sẵn menu.
    """

    def __init__(self):
        super().__init__()
        self.stack: list[tuple[str, frozenset]] = [("", frozenset())]  # (thẻ, các dấu thừa hưởng từ thẻ ngoài)
        self.text: list[str] = []
        self.size: Counter = Counter()  # số chữ của cả trang, của vùng "main" và vùng "root"
        self.areas: set[str] = set()
        self.password = False

    def handle_starttag(self, tag, attrs):
        marks = self.stack[-1][1]
        if tag in ("td", "th"):
            self.text.append(" | ")
        elif tag not in INLINE:
            self.text.append("\n")
        elif tag in ("a", "label", "span") and "pre" not in marks:
            self.text.append(" ")  # nhãn viết liền sau tên: <a>API v1</a><span>Deprecated</span>
        values = {k: (v or "").lower() for k, v in attrs}
        self.password |= tag == "input" and values.get("type") == "password"
        if tag in VOID:
            return
        new = {mark for mark, tags in MARKS.items() if tag in tags}
        if values.get("role") == "main":
            new.add("main")
        if values.get("id") in ROOTS:
            new.add("root")
        self.areas |= new
        self.stack.append((tag, marks | new))

    def handle_endtag(self, tag):
        # Đóng luôn các thẻ con quên đóng, để một <nav> thiếu thẻ đóng không nuốt cả trang.
        if at := next((i for i in range(len(self.stack) - 1, max(0, len(self.stack) - 500), -1) if self.stack[i][0] == tag), 0):
            del self.stack[at:]
        if tag not in INLINE and tag not in ("td", "th"):
            self.text.append("\n")

    def handle_data(self, data):
        marks = self.stack[-1][1]
        if "skip" in marks:
            return
        if "menu" not in marks:
            for area in {"page"} | marks & {"main", "root"}:
                self.size[area] += len("".join(data.split()))
        if "pre" not in marks:
            data = re.sub(r"\s+", " ", data)
        if "struck" in marks:  # chữ vừa bị gạch là thay đổi, dù từng chữ vẫn như cũ
            data = "\n".join(f"~~{x}~~" if x.strip() else x for x in data.split("\n"))
        self.text.append(data)

    def has_content(self) -> bool:
        """Có <main> thì đếm chữ trong đó. Không có thì đếm cả trang, trừ khi ô để JavaScript dựng trang còn trống."""
        if "main" in self.areas:
            return self.size["main"] >= MIN_MAIN
        empty_root = "root" in self.areas and self.size["root"] < MIN_TEXT
        return self.size["page"] >= (5 * MIN_TEXT if empty_root else MIN_TEXT)


def _tidy(line: str) -> str:
    """Bỏ ký tự ẩn: chúng gây khác biệt giả, và có thể điều khiển cửa sổ lệnh khi in ra."""
    line = "".join(c if c.isprintable() or unicodedata.category(c) == "Co" else " " if c.isspace() else ""  # Co: biểu tượng riêng của trang
                   for c in unicodedata.normalize("NFC", line))
    return " ".join(line.split())


def lines_of(text: str) -> list[str]:
    return [line for line in map(_tidy, text.split("\n")) if line.strip("| ")]


def _parse_html(text: str) -> tuple[str, _Reader]:
    reader = _Reader()
    reader.feed(text)
    reader.close()
    return "".join(reader.text).replace("~~~~", ""), reader


def html_lines(text: str) -> list[str]:
    """Các dòng chữ của một tệp HTML có sẵn trên máy, không xét trang có đủ nội dung hay không."""
    return lines_of(_parse_html(text)[0])


def read(url: str, final: str, reply: Reply) -> list[str]:
    """Các dòng chữ của trang. Không thấy nội dung thì báo Unreadable, không trả về danh sách gần trống."""
    declared = reply.headers.get("content-type", "")
    kind = declared.partition(";")[0].strip().lower()
    head = reply.body[:2048].decode("latin-1")
    charset = re.search(r"charset=[\"']?([\w-]+)", f"{declared}\n{head}", re.I)
    # Không để trang tự chọn bộ giải mã bất kỳ: punycode mất hàng chục giây với trang vài trăm KB.
    known = charset and re.fullmatch(r"utf-?(?:8|16(?:le|be)?)|us-ascii|iso-8859-\d{1,2}|(?:windows-|cp)125\d|gb\w+|big5|shift_jis|euc-\w\w", charset[1], re.I)
    try:
        text = reply.body.decode(charset[1] if known else "utf-8", "replace").removeprefix("\ufeff")
    except LookupError:
        text = reply.body.decode("utf-8", "replace")
    login = False
    if "html" in kind or (not kind and head.lstrip().startswith("<")):
        text, reader = _parse_html(text)
        readable = reader.has_content()
        login = reader.password and reader.size["page"] < 5 * MIN_TEXT
    elif "json" in kind or "yaml" in kind or (kind.startswith("text/") and "xml" not in kind):
        if "json" in kind:
            try:
                text = json.dumps(json.loads(text), ensure_ascii=False, indent=1)
            except (ValueError, RecursionError):
                raise Unreadable("tệp JSON hỏng") from None
        readable = len("".join(text.split())) >= MIN_TEXT
    else:
        raise Unreadable(f"trang trả về kiểu {_tidy(kind)[:60] or 'không rõ'}, công cụ chưa đọc được")
    if login or (LOGIN.search(urlsplit(final).path) and not LOGIN.search(url)):
        raise Unreadable("trang đòi đăng nhập")
    if not readable:
        raise Unreadable("phần nội dung của trang gần như không có chữ, có thể hiện bằng JavaScript hoặc cần đăng nhập")
    return lines_of(text)


# --- So với lần trước ---

def _extra(lines: list[str], other: list[str]) -> list[str]:
    """Các dòng có trong lines mà other không có, tính cả số lần lặp, bỏ qua thứ tự."""
    left = Counter(other)
    out = []
    for line in lines:
        if left[line] > 0:
            left[line] -= 1
        elif not NOISE.fullmatch(line):
            out.append(line)
    return out


def dates(line: str):
    """Các ngày viết trong một dòng: (chữ, ngày, có ghi rõ ngày trong tháng không)."""
    for pattern in DATES:
        for m in pattern.finditer(line):
            month = int(m["m"]) if m["m"].isdigit() else MONTHS.index(m["m"].lower()) + 1
            try:
                yield m[0], dt.date(int(m["y"]), month, int(m["d"] or 1)), bool(m["d"])
            except ValueError:
                pass


def hints(line: str, today: dt.date) -> list[str]:
    """Từ khoá và ngày trong tương lai có trong một dòng."""
    found = [m[0].lower() for m in HINT.finditer(line)] + (["chữ bị gạch"] if re.search(r"(?<!~)~~[^~]", line) else [])
    return list(dict.fromkeys(found + [text for text, day, _ in dates(line) if day > today]))


@dataclass(frozen=True)
class Target:
    url: str
    type: str | None = None
    slug: str | None = None
    vendor: str | None = None


@dataclass
class Result:
    page: Target
    status: str
    reason: str | None = None
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)
    last_read: str | None = None  # lần đọc được gần nhất trước lần này
    draft: Path | None = None
    snapshot: dict | None = None  # mốc mới, chỉ ghi sau khi đã báo xong
    keep_as: Path | None = None  # tên mới cho tệp mốc cũ không dùng được

    def as_dict(self) -> dict:
        return {"vendor": self.page.slug, "type": self.page.type, "url": self.page.url, "status": self.status, "reason": self.reason,
                "notable": bool(self.hints), "hints": self.hints, "added": self.added, "removed": self.removed,
                "last_read": self.last_read, "draft": self.draft and str(self.draft)}


def _short_hash(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:12]


def snapshot_path(state: Path, url: str) -> Path:
    return state / f"{urlsplit(url).hostname}-{_short_hash(url)}.json"


def _load(path: Path) -> tuple[dict | None, str | None]:
    """Trả về (mốc cũ, lý do không dùng được mốc cũ)."""
    try:
        old = json.loads(path.read_text("utf-8"))
        if old["format"] != SNAPSHOT_FORMAT:
            return None, "mốc cũ do phiên bản khác của công cụ lưu"
        dt.date.fromisoformat(old["seen"])
        texts = [old["final"], *old["lines"], *(old[k] for k in ("etag", "modified") if old[k] is not None)]
        if old["lines"] and all(isinstance(x, str) for x in texts):
            return old, None
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass
    return None, "tệp mốc cũ bị hỏng"


def _unused(path: Path) -> Path:
    """Tên này, hoặc tên-2, tên-3... nếu đã có tệp."""
    n, free = 1, path
    while free.exists():
        n += 1
        free = path.with_name(f"{path.stem}-{n}{path.suffix}")
    return free


def _save(path: Path, snapshot: dict) -> None:
    """Ghi ra tệp tạm rồi đổi tên, để mất điện giữa chừng không làm hỏng mốc cũ."""
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=".", suffix=".tmp")
    try:
        with open(handle, "w", encoding="utf-8") as f:
            json.dump(snapshot, f, ensure_ascii=False, indent=0)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def visit(page: Target, web: Web, state: Path, today: dt.date) -> Result:
    path = snapshot_path(state, page.url)
    old, broken = _load(path)
    last_read = old and old["seen"]
    try:
        final, reply = web.get(page.url, old)
        lines = old["lines"] if reply.status == 304 else read(page.url, final, reply)
    except Unreadable as e:
        return Result(page, UNREADABLE, str(e), last_read=last_read)
    except Exception as e:  # một trang lạ không được làm hỏng lượt xem các trang còn lại
        return Result(page, UNREADABLE, f"công cụ gặp lỗi khi đọc trang ({type(e).__name__})", last_read=last_read)
    if reply.status == 304:
        return Result(page, UNCHANGED, last_read=last_read, snapshot={**old, "seen": today.isoformat()})
    new = {"format": SNAPSHOT_FORMAT, "url": page.url, "final": final, "seen": today.isoformat(),
           "etag": reply.headers.get("etag"), "modified": reply.headers.get("last-modified"),
           "change": old and old.get("change"), "lines": lines}
    if broken:
        kept = _unused(path.with_suffix(".cu.json"))
        return Result(page, LOST, f"{broken}, đã giữ lại ở {kept}", snapshot=new, keep_as=kept)
    if not old:
        return Result(page, BASELINE, snapshot=new)
    added, removed = _extra(lines, old["lines"]), _extra(old["lines"], lines)
    moved = f"trang nay chuyển sang {final}" if final != old["final"] else None
    if not added and not removed:
        now, before = ([x for x in some if not NOISE.fullmatch(x)] for some in (lines, old["lines"]))
        return Result(page, UNCHANGED, moved or ("chỉ đổi thứ tự dòng" if now != before else None), last_read=last_read, snapshot=new)
    # Lần sau thay đổi này không hiện lại, nên giữ bản đầy đủ của thay đổi gần nhất trong mốc.
    new["change"] = {"date": today.isoformat(), "since": last_read, "added": added, "removed": removed}
    added.sort(key=lambda line: not hints(line, today))
    found = list(dict.fromkeys(h for line in added for h in hints(line, today)))
    return Result(page, CHANGED, moved, added, removed, found, last_read, snapshot=new)


# --- Bản nháp thông báo ---

def draft(result: Result, today: dt.date) -> str:
    """Để trống title, match, actions: noosbridge check sẽ từ chối tệp cho tới khi có người điền."""
    def item(key, value):
        return yaml.safe_dump({key: value}, allow_unicode=True, width=10_000).strip()

    def comments(title, sign, lines):
        rest = [f"# ... còn {len(lines) - 200} dòng"] if len(lines) > 200 else []
        return ["#", f"# {title}", *(f"# {sign} {line}" for line in lines[:200]), *rest] if lines else []

    page = result.page
    return "\n".join([
        f"# Bản nháp do noosbridge watch tạo ngày {today:%d/%m/%Y}, vì chữ trên trang nguồn khác lần xem ngày {_day(result.last_read)}.",
        "# Khác biệt chưa chắc là thay đổi API. Hãy đọc trang nguồn, rồi điền các mục trống hoặc xoá tệp này.",
        "title:",
        item("provider", page.vendor) if page.vendor else "provider:",
        "announced:                      # ngày thông báo, năm-tháng-ngày",
        "deadline:                       # hạn, năm-tháng-ngày",
        item("source", page.url),
        "",
        "# Khách bị ảnh hưởng khi MỌI điều kiện dưới đây đúng, ví dụ carrier: Tên hãng",
        "match:",
        "",
        "# Danh sách việc cần làm cho từng khách",
        "actions:",
        "",
        f"# Đáng chú ý vì có: {', '.join(result.hints)}" if result.hints else "# Không thấy từ khoá đáng chú ý.",
        *comments("Dòng mới trên trang:", "+", result.added),
        *comments("Dòng không còn trên trang:", "-", result.removed),
    ]) + "\n"


def _write_draft(folder: Path, result: Result, today: dt.date) -> Path:
    name = f"{result.page.slug or urlsplit(result.page.url).hostname}-{today}-{_short_hash(result.page.url)[:6]}"
    path = _unused(folder / f"{name}.yaml")  # không ghi đè bản nháp có thể đã được điền
    with path.open("x", encoding="utf-8") as f:
        f.write(draft(result, today))
    return path


# --- Lệnh ---

def default_state() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        xdg = Path(os.environ.get("XDG_STATE_HOME", ""))
        base = xdg if xdg.is_absolute() else Path.home() / ".local/state"
    return base / "noosbridge/watch"


def _url(text: str) -> str:
    text = urldefrag(text.strip()).url if is_https(text.strip()) else ""
    if not text or urlsplit(text).username is not None:
        raise argparse.ArgumentTypeError("cần địa chỉ bắt đầu bằng https:// và không kèm tên đăng nhập")
    parts = urlsplit(text)
    try:
        netloc = parts.netloc.encode("idna").decode()
    except UnicodeError:
        raise argparse.ArgumentTypeError("tên miền không hợp lệ") from None
    return quote(parts._replace(netloc=netloc).geturl(), safe=string.punctuation)


def targets(slugs: list[str], urls: list[str]) -> tuple[list[Target], list[str]]:
    """Trả về (các trang cần xem, slug các nhà cung cấp chưa có trang nào)."""
    known = {v.slug: v for v in vendors.load_all()}
    for slug in slugs:
        if slug not in known:
            spellings = {normalise(s): v.slug for v in known.values() for s in (v.slug, v.name, *v.aliases)}
            near = dict.fromkeys(spellings[k] for k in difflib.get_close_matches(normalise(slug), spellings, n=5))
            raise InputError(f'Không có nhà cung cấp "{slug}" trong danh bạ. '
                             + (f"Gần giống: {', '.join(near)}." if near else f"Các tên dùng được: {', '.join(known)}."))
    chosen = [known[s] for s in dict.fromkeys(slugs)] or list(known.values())
    pages: dict[str, Target] = {}
    for page in [*(Target(p.url, p.type, v.slug, v.name) for v in chosen for p in v.watch), *map(Target, urls)]:
        pages.setdefault(page.url, page)
    return list(pages.values()), [v.slug for v in chosen if not v.watch]


def _clip(line: str, limit: int = 200) -> str:
    """Cắt dòng dài, giữ lại chỗ có từ khoá đầu tiên."""
    if len(line) <= limit:
        return line
    start = max(0, m.start() - limit // 3) if (m := HINT.search(line)) else 0
    return ("…" if start else "") + line[start:start + limit] + ("…" if start + limit < len(line) else "")


def _day(iso: str) -> str:
    return f"{dt.date.fromisoformat(iso):%d/%m/%Y}"


def to_text(results: list[Result], uncovered: list[str], state: Path) -> str:
    out = []
    for status in STATUSES:
        group = sorted((r for r in results if r.status == status), key=lambda r: not r.hints)
        if not group:
            continue
        out.append(f"{status.upper()}: {len(group)} trang")
        if status == UNREADABLE:
            out.append("  Chưa biết các trang này có đổi hay không, hãy tự mở xem.")
        if status == LOST:
            out.append("  Không so được với lần trước nên có thể đã sót thay đổi, hãy tự mở xem. Từ lần sau sẽ so với mốc vừa lưu.")
        for r in group:
            who = ", ".join(x for x in (r.page.vendor, r.page.type) if x)
            out.append(f"  {f'{who}: ' if who else ''}{r.page.url}")
            if r.hints:
                out.append(f"    ĐÁNG CHÚ Ý, vì dòng mới có: {', '.join(r.hints)}")
            if r.reason:
                out.append(f"    {r.reason[0].upper()}{r.reason[1:]}.")
            if status == UNREADABLE and r.last_read:
                out.append(f"    Lần đọc được gần nhất: {_day(r.last_read)}.")
            for sign, lines in (("+", r.added), ("-", r.removed)):
                out += [f"    {sign} {_clip(line)}" for line in lines[:10]]
                if len(lines) > 10:
                    out.append(f"    {sign} ... còn {len(lines) - 10} dòng, xem mục change trong {snapshot_path(state, r.page.url)}")
            if r.draft:
                out.append(f"    Bản nháp: {r.draft}")
        out.append("")
    if any(r.status == CHANGED for r in results):
        out.append("Khác biệt chỉ là gợi ý, chưa chắc là thay đổi API. Mỗi khác biệt chỉ báo một lần, hãy mở trang gốc để đọc.")
    if uncovered:
        out.append(f"Danh bạ chưa có trang theo dõi cho {len(uncovered)} nhà cung cấp: {', '.join(uncovered)}.")
    windows = sys.platform == "win32"
    out += [
        f"Mốc so sánh lưu ở {state}",
        "Chạy tự động 8 giờ mỗi sáng:",
        f"  cron (Linux, macOS): 0 8 * * * {'python3' if windows else shlex.quote(sys.executable)} -m noosbridge watch"
        " --drafts ~/noosbridge-nhap >> ~/noosbridge-watch.log 2>&1",
        rf'  Windows (cmd): schtasks /Create /SC DAILY /ST 08:00 /TN NoosBridge /TR "\"{sys.executable if windows else "python"}\"'
        r' -m noosbridge watch --drafts \"%USERPROFILE%\noosbridge-nhap\""',
    ]
    return "\n".join(out)


def register(commands) -> None:
    p = commands.add_parser(
        "watch", help="xem trang tài liệu, tin tức của nhà cung cấp có gì khác lần trước",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Mở các trang công khai trong danh bạ nhà cung cấp và báo dòng chữ mới, dòng chữ mất so với lần trước.\n"
                    "Lần đầu chỉ lưu mốc để so. Khác biệt là gợi ý để đọc trang gốc, không phải kết luận.",
        epilog=f"""\
mã trả về:
  0  mọi trang đều đọc được, không có thay đổi (kể cả lần đầu lưu mốc)
  2  sai tham số, hoặc không ghi được tệp
  {EXIT_CHANGED}  có ít nhất một trang thay đổi (có thể kèm trang không đọc được)
  {EXIT_UNSURE}  không thấy thay đổi, nhưng có trang chưa kết luận được: không đọc được, hoặc tệp mốc cũ bị hỏng

không coi là thay đổi: đổi thứ tự dòng, và dòng chỉ gồm "Cập nhật 5 phút trước", "120 lượt xem" hay đồng hồ có giây.
chữ bị gạch ngang được ghi thành ~~chữ~~.
giới hạn: trang dựng bằng JavaScript thường được báo "không đọc được", nhưng nếu phần có sẵn (menu, thông báo cookie)
đủ dài và trang không có vùng nội dung rõ ràng thì có thể bị coi là đọc được. Hãy mở thử trang một lần khi mới theo dõi.
nơi lưu mốc mặc định: ~/.local/state/noosbridge/watch (Linux), ~/Library/Application Support/noosbridge/watch (macOS),
%LOCALAPPDATA%\\noosbridge\\watch (Windows).""")
    p.add_argument("--vendor", action="append", default=[], metavar="TÊN", help="chỉ xem nhà cung cấp này, viết thường và nối bằng gạch ngang (lặp lại được; mặc định: cả danh bạ)")
    p.add_argument("--url", type=_url, action="append", default=[], metavar="https://...", help="xem thêm trang này ngoài danh bạ (lặp lại được)")
    p.add_argument("--state", type=Path, metavar="THƯ MỤC", help="nơi lưu mốc so sánh")
    p.add_argument("--drafts", type=Path, metavar="THƯ MỤC", help="ghi một bản nháp thông báo cho mỗi trang thay đổi")
    p.add_argument("--json", action="store_true", help="in kết quả JSON ra màn hình")
    p.set_defaults(func=run)


def run(args) -> int:
    today = dt.date.today()
    pages, uncovered = targets(args.vendor, args.url)
    if not pages:
        raise InputError("Danh bạ chưa có trang nào để theo dõi cho lựa chọn này. Thêm trang bằng --url https://...")
    state = args.state or default_state()
    try:
        for folder in filter(None, (state, args.drafts)):
            folder.mkdir(parents=True, exist_ok=True)
        web, results = Web(), []
        for i, page in enumerate(pages, 1):
            if sys.stderr.isatty():
                print(f"Đang xem {i}/{len(pages)}: {page.url}", file=sys.stderr)
            results.append(visit(page, web, state, today))
        for r in results:
            if args.drafts and r.status == CHANGED:
                r.draft = _write_draft(args.drafts, r, today)
        if args.json:
            print(json.dumps({
                "date": today.isoformat(), "state": str(state), "counts": {s: sum(r.status == s for r in results) for s in STATUSES},
                "pages": [r.as_dict() for r in results], "vendors_without_pages": uncovered,
            }, ensure_ascii=False, indent=2), flush=True)
        else:
            print(to_text(results, uncovered, state), flush=True)
        # Lưu mốc sau cùng: nếu bị ngắt trước khi báo xong thì lần sau thay đổi vẫn hiện lại.
        for r in results:
            if r.keep_as:
                os.replace(snapshot_path(state, r.page.url), r.keep_as)
            if r.snapshot:
                _save(snapshot_path(state, r.page.url), r.snapshot)
    except OSError as e:
        raise InputError(f"Không ghi được {e.filename or 'kết quả'}: {e.strerror}.") from None
    found = {r.status for r in results}
    return EXIT_CHANGED if CHANGED in found else EXIT_UNSURE if found & {UNREADABLE, LOST} else 0
