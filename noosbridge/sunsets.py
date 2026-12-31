"""noosbridge [DIR ...]: which APIs, versions and models in this code will stop, on which day and on which line.

Reads files on this machine only. Nothing is sent anywhere, and no line of the code is ever printed: a finding shows the
file, the line number and the name from the record (registry.py), never the text around it.

What counts as a match. A wrong alarm costs more than a missed one, so every doubt is decided against a match.
  Tokens    The whole name, case-sensitive. gpt-4o-mini is not found in gpt-4o-mini-tts, my-gpt-4o-mini or gpt-4o-mini.json.
            openai/NAME, models/NAME and openai:NAME count. For models, so do NAME:free (a router's variant) and
            NAME:generateContent (a REST method); any other NAME:x or NAME@x is another thing: an Ollama tag, a version on
            Bedrock or Vertex AI.
            Names on Bedrock such as anthropic.claude-... are also found behind a region: us.anthropic.claude-...
            azure/NAME, bedrock/NAME, vertex_ai/NAME and ft:NAME are left out, because those platforms set their own dates.
            Inside a written-out web address a name counts only when the address is an API, not a page about the model.
  URLs      Host and path up to a whole segment: /v1/old covers /v1/old/7 but not /v1/older. ${shop}.example.com fits
            *.example.com. A variable never proves a version: /api/${version}/orders does not match /api/2025-10.
  Packages  Direct dependencies in manifests; lock files are not read. When only some releases are concerned (name<3.2),
            the manifest must exclude all others: 3.1.0, ~3.1 and ^2.0 are found, ^3.0 and >=2 are not.
            setup.py is parsed and never run, so a list that it puts together from pieces is not seen.
  context   Tokens and bare paths then need one of these words in the same file. When they stand in an address with a
            written-out host, the host itself must contain one of them.

What is not read: documentation, changelogs, lock files, minified files, source maps, data dumps, outputs of notebooks,
files over 2 MB, and the folders in scan.SKIP_FOLDERS and SKIP_PARTS. Of one name in one file, MAX_HITS places are looked at.

Where a match is ("in"). Only "code" can cause exit code 1, because in the other places an old name is normal and harmless.
  code      all the rest
  mention   only talked about. For models: in a condition (model == "NAME", startswith, in [...]), as the key of a table
            ("NAME": 8192), in a sentence or a longer text. For all: in a sentence, or among TABLE_NAMES different names
            from the record within TABLE_LINES lines
  test      in a folder or file for tests, examples, fixtures or docs
  comment   in a comment or a docstring

Exit code: 0, also with findings. 1 with --fail-within DAYS when something in "code" has stopped or stops within DAYS;
what only loses support or is answered by another version counts with --strict. 2 when the command itself is wrong.

JSON (--json). Fields may be added; these keep their name and meaning while "version" is 1:
  {"version": 1, "today": "2026-12-30", "files": 120, "failed": false,          failed: this run ends with exit code 1
   "record": {"providers": 31, "entries": 212, "searched": 190, "checked": "2026-12-30"},
                                                                 searched: entries that can be seen in code, checked: the newest check
   "findings": [{"provider": "acme", "provider_name": "Acme", "id": "old-1", "title": "Old model 1", "kind": "model",
                 "effect": "stops" | "unsupported" (support ends) | "replaced" (another version answers),
                 "status": "past" | "soon" (90 days) | "later", "date": "2027-01" (as the provider wrote it),
                 "day": "2027-01-31", "days_left": 32, "instead": null, "note": null, "quote": "...",
                 "source": "https://...", "gone": null | the day the source was seen without the quote,
                 "places": [{"file": "app/llm.py", "line": 7, "name": "old-1", "in": "code"}]}],
   "skipped": {"folders": [...], "large": [...], "links": [...], "unreadable": [...], "binary": [...]}}
With --list: {"version", "today", "record", "sunsets": [the same without "places", with "find"]}.
"""
import argparse
import ast
import bisect
import datetime as dt
import difflib
import json
import locale
import os
import re
import shutil
import string
import sys
import textwrap
import time
import tomllib
import warnings
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from functools import cache
from itertools import islice
from pathlib import Path

from . import InputError, registry
from .openapi import clean
from .scan import _files

CODE, MENTION, TEST, COMMENT = PLACES = ("code", "mention", "test", "comment")
TABLE_NAMES, TABLE_LINES = 5, 20
MAX_HITS = 300     # of one pattern in one file, so that a hostile file costs seconds and not hours
SHOWN = 4          # files per finding on the screen
ANNOTATED = 3      # places per finding on GitHub, which shows only ten errors and ten warnings per step
OLD_RECORD = 45    # days

# --- Words ---

WORDS = {  # English, Vietnamese
    "about": ("Shows which APIs, versions and models in your code will stop, on which day and on which line, with the provider's own words as proof.",
              "Cho biết API, phiên bản và mô hình nào trong mã của bạn sẽ dừng, ngày nào, ở dòng nào, kèm nguyên văn thông báo của nhà cung cấp."),
    "private": ("It only reads files on this machine and sends nothing.", "Chỉ đọc tệp trên máy này, không gửi gì đi."),
    "help_dir": ("folders to look at (default: the current one)", "thư mục cần xem (mặc định: thư mục hiện tại)"),
    "help_format": ("text (default), json, or github: annotations and a summary for GitHub Actions", "text (mặc định), json, hoặc github: chú thích và bảng tóm tắt cho GitHub Actions"),
    "help_json": ("the same as --format json", "giống --format json"),
    "help_fail": ("exit with 1 when the code uses something that has stopped or stops within DAYS days; tests, comments and mere mentions do not count",
                  "kết thúc với mã 1 khi mã nguồn dùng thứ đã dừng hoặc sẽ dừng trong DAYS ngày; không tính tệp thử, chú thích và chỗ chỉ nhắc tên"),
    "help_strict": ("with --fail-within: also count what loses support or is answered by another version", "dùng với --fail-within: tính cả thứ hết hỗ trợ hoặc được phiên bản khác trả lời thay"),
    "strict_alone": ("--strict needs --fail-within DAYS.", "--strict cần đi cùng --fail-within DAYS."),
    "help_list": ("print the record itself, or one provider of it", "in chính bộ dữ liệu, hoặc một nhà cung cấp trong đó"),
    "help_lang": ("language of the words (default: from the system)", "ngôn ngữ (mặc định: theo hệ thống)"),
    "help_today": ("count the days from this date", "tính số ngày từ ngày này"),
    "help_color": ("no colours; NO_COLOR works too", "không tô màu; đặt NO_COLOR cũng được"),
    "help_help": ("show this help", "in phần trợ giúp này"),
    "bad_date": ("{value} is not a date like 2027-01-31", "{value} không phải ngày dạng 2027-01-31"),
    "bad_days": ("{value} is not a number of days", "{value} không phải số ngày"),
    "no_folder": ("{name} is not a folder.", "{name} không phải thư mục."),
    "no_provider": ('The record has no "{name}".{hint} It has: {all}.', 'Bộ dữ liệu không có "{name}".{hint} Đang có: {all}.'),
    "did_you_mean": (" Did you mean {name}?", " Có phải ý bạn là {name}?"),
    "no_summary": ("Could not write the summary to {name}: {why}.", "Không ghi được bảng tóm tắt vào {name}: {why}."),
    "stops_past": ("STOPPED {n} ago", "ĐÃ DỪNG {n}"), "stops_today": ("STOPS TODAY", "DỪNG HÔM NAY"), "stops_left": ("{N} LEFT", "CÒN {N}"),
    "unsupported_past": ("SUPPORT ENDED {n} ago", "HẾT HỖ TRỢ {n}"), "unsupported_today": ("SUPPORT ENDS TODAY", "HẾT HỖ TRỢ HÔM NAY"),
    "unsupported_left": ("SUPPORT ENDS IN {n}", "HẾT HỖ TRỢ SAU {n}"),
    "replaced_past": ("REPLACED {n} ago", "ĐÃ BỊ THAY {n}"), "replaced_today": ("REPLACED TODAY", "BỊ THAY HÔM NAY"), "replaced_left": ("REPLACED IN {n}", "BỊ THAY SAU {n}"),
    "unsupported": ("Support ends, but the provider does not say that calls fail:", "Hết hỗ trợ, nhưng nhà cung cấp không nói lời gọi sẽ lỗi:"),
    "replaced": ("Calls still get an answer, from another version or model:", "Lời gọi vẫn có trả lời, nhưng từ phiên bản hoặc mô hình khác:"),
    "gone": ("the page no longer shows this quote (seen until {date})", "trang không còn câu trích này (thấy đến ngày {date})"),
    "end_of": ("end of {date}", "cuối {date}"),
    "used": ("used in", "dùng ở"),
    "instead": ("instead", "thay bằng"),
    "note": ("note", "lưu ý"),
    "proof": ("proof", "nguồn"),
    "names": ("names", "tên"),
    MENTION: ("mention", "nhắc tên"), TEST: ("test or example", "tệp thử, ví dụ"), COMMENT: ("comment", "chú thích"),
    "mentions": ("texts or conditions", "câu chữ hoặc điều kiện"), "tests": ("tests or examples", "tệp thử hoặc ví dụ"), "comments": ("comments", "chú thích"),
    "more": ("and {n} more, --json lists all", "và {n} nữa, xem hết bằng --json"),
    "also": ("also {what}", "còn {what}"),
    "in": ("{n} in {where}", "{n} trong {where}"),
    "minor": ("Not used, only named in tests, examples, comments, conditions or texts:", "Không dùng, chỉ nhắc tên trong tệp thử, ví dụ, chú thích, điều kiện hoặc câu chữ:"),
    "found": ("{n} found in the code", "Tìm thấy {n} trong mã nguồn"),
    "found_minor": (" {n} more only named, in tests, comments or texts.", " Thêm {n} chỉ được nhắc tên, trong tệp thử, chú thích hoặc câu chữ."),
    "found_soft": (" {n} more without a stop: support ends, or another version answers.", " Thêm {n} không dừng hẳn: hết hỗ trợ, hoặc phiên bản khác trả lời thay."),
    "no_stop": ("Nothing in the code has a known day on which it stops.", "Không có gì trong mã nguồn có ngày dừng đã biết."),
    "only_minor": ("Nothing used in the code itself. {n} only named, in tests, comments or texts.", "Mã nguồn không dùng gì. {n} chỉ được nhắc tên, trong tệp thử, chú thích hoặc câu chữ."),
    "found_stopped": (", {n} already past", ", {n} đã qua"),
    "next": (" Next: {date}, in {n}.", " Gần nhất: {date}, còn {n}."),
    "next_today": (" Next: today.", " Gần nhất: hôm nay."),
    "nothing": ("No known stop date touches this code.", "Không có ngày dừng nào đã biết chạm tới mã này."),
    "no_files": ("No source files to read here.", "Không có tệp mã nguồn nào để đọc ở đây."),
    "read": ("Read {files} in {seconds} s and looked for {entries} from {providers}.", "Đã đọc {files} trong {seconds} giây, tìm {entries} của {providers}."),
    "silent": ("{n} more cannot be recognised in code, --list shows them.", "Còn {n} không nhận ra được từ mã, xem bằng --list."),
    "age": ("The record was last checked on {date}.", "Bộ dữ liệu được kiểm tra lần cuối ngày {date}."),
    "old": ("That is {n} ago: update noosbridge to get newer dates.", "Đã {n} trước: hãy cập nhật noosbridge để có ngày mới hơn."),
    "skipped": ("Not read: {what}.", "Không đọc: {what}."),
    "honest": ("Finding nothing does not prove that nothing is used: a name can come from a database, an environment variable or an SDK.",
               "Không tìm thấy không chứng minh là không dùng: tên có thể nằm trong cơ sở dữ liệu, biến môi trường hoặc SDK."),
    "failed": ("Exit code 1: the code uses something that has stopped or stops within {n}.", "Mã kết thúc 1: mã nguồn dùng thứ đã dừng hoặc sẽ dừng trong {n}."),
    "reading": ("Reading {files}", "Đang đọc {files}"),
    "note_stops_past": ("{what} stopped on {date}, {n} ago.", "{what} đã dừng ngày {date}, {n} trước."),
    "note_stops_today": ("{what} stops today, {date}.", "{what} dừng hôm nay, {date}."),
    "note_stops_left": ("{what} stops on {date}, in {n}.", "{what} dừng ngày {date}, còn {n}."),
    "note_unsupported_past": ("Support for {what} ended on {date}, {n} ago. The provider does not say that calls fail.", "{what} hết hỗ trợ từ ngày {date}, {n} trước. Nhà cung cấp không nói lời gọi sẽ lỗi."),
    "note_unsupported_today": ("Support for {what} ends today, {date}. The provider does not say that calls fail.", "{what} hết hỗ trợ hôm nay, {date}. Nhà cung cấp không nói lời gọi sẽ lỗi."),
    "note_unsupported_left": ("Support for {what} ends on {date}, in {n}. The provider does not say that calls fail.", "{what} hết hỗ trợ ngày {date}, còn {n}. Nhà cung cấp không nói lời gọi sẽ lỗi."),
    "note_replaced_past": ("{what} has been answered by another version or model since {date}.", "{what} được phiên bản hoặc mô hình khác trả lời thay từ ngày {date}."),
    "note_replaced_today": ("{what} is answered by another version or model from today, {date}.", "{what} được phiên bản hoặc mô hình khác trả lời thay từ hôm nay, {date}."),
    "note_replaced_left": ("{what} will be answered by another version or model from {date}, in {n}.", "{what} sẽ được phiên bản hoặc mô hình khác trả lời thay từ ngày {date}, còn {n}."),
    "note_instead": (" Use instead: {instead}.", " Thay bằng: {instead}."),
    "table": ("| Status | What | Where | Instead | Proof |", "| Tình trạng | Thứ sẽ dừng | Ở đâu | Thay bằng | Nguồn |"),
    "file": ("file|files", "tệp"), "day": ("day|days", "ngày"), "DAY": ("DAY|DAYS", "NGÀY"), "place": ("place|places", "chỗ"),
    "sunset": ("stop date|stop dates", "ngày dừng"), "provider": ("provider|providers", "nhà cung cấp"),
    "large": ("file over 2 MB|files over 2 MB", "tệp trên 2 MB"), "links": ("link out of the folder|links out of the folder", "liên kết ra ngoài thư mục"),
    "unreadable": ("unreadable item|unreadable items", "mục không đọc được"),
}


class Words:
    def __init__(self, lang: str):
        self.lang = lang

    def __call__(self, key: str, **values) -> str:
        return WORDS[key][self.lang == "vi"].format(**values)

    def count(self, n: int, noun: str) -> str:
        one, _, many = self(noun).partition("|")
        number = f"{n:,}" if self.lang == "en" else f"{n:,}".replace(",", ".")
        return f"{number} {one if n == 1 else many or one}"


def language(argv=()) -> str:
    """--lang decides, then the language of the system. Needed before argparse runs, because the help has words too."""
    for i, word in enumerate(argv):
        if word == "--lang" or word.startswith("--lang="):
            asked = word.partition("=")[2] or "".join(argv[i + 1:i + 2])
            return "vi" if asked == "vi" else "en"
    system = next((v for k in ("LC_ALL", "LC_MESSAGES", "LANG") if (v := os.environ.get(k))), "")
    if not system and os.name == "nt":
        import ctypes
        system = locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), "")
    return "vi" if system.lower().startswith("vi") else "en"


# --- Which files ---

DOCS = {".md", ".mdx", ".markdown", ".rst", ".adoc", ".txt", ".svg", ".map", ".lock", ".csv", ".tsv", ".jsonl", ".log", ".po", ".pot", ".tex", ".bib"}
BINARY = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".pdf", ".zip", ".gz", ".tgz", ".xz", ".bz2", ".7z", ".jar", ".class", ".so", ".dll", ".exe", ".pyc",
          ".woff", ".woff2", ".ttf", ".otf", ".eot", ".mp3", ".mp4", ".wav", ".ogg", ".webm", ".mov", ".wasm", ".onnx", ".pt", ".bin", ".parquet", ".sqlite", ".db"}
NOISE = re.compile(r"(?:package-lock|npm-shrinkwrap|packages\.lock|pnpm-lock|deno\.lock)\.(?:json|yaml)|go\.sum|bun\.lockb?|gradle\.lockfile|changelog.*|"
                   r"(?:changes|history|news|authors|contributors|licen[cs]e|copying|notice|readme)|.*\.min\.\w+", re.I)
REQUIREMENTS = re.compile(r"(?:requirements|constraints)[\w.-]*\.(?:txt|in)|[\w.-]*requirements\.(?:txt|in)", re.I)
SKIP_PARTS = {"third_party", "third-party", ".yarn", ".cache", ".turbo", ".svelte-kit", ".output", ".vercel", ".serverless", ".angular", ".parcel-cache", ".direnv", ".ruff_cache"}
_TESTS = "tests?|testing|testdata|specs?|e2e|fixtures?|mocks?|examples?|samples?|demos?|snapshots?|cassettes|cookbooks?|tutorials?|docs?|data__|_data"  # Jest and Jekyll keep example data in __data__ and _data
TEST_FOLDER = re.compile(rf"(?i:(?:.*[._-])?(?:{_TESTS})(?:[._-].*)?)|.*[a-z0-9]Tests?")  # also integration_tests, __mocks__, Shop.Tests
TEST_FILE = re.compile(r"(?:test|mock|example|sample|fixture)s?[_-].*|conftest\.py|.*[._-](?:tests?|spec|mocks?|stories|examples?|samples?|fixtures?)\.\w+|"
                       r".*[a-z0-9](?:Test|Tests|Spec)\.(?:java|kt|cs|swift|scala|php|groovy)|.*\.(?:snap|ambr)")
MINIFIED = {".js", ".mjs", ".cjs", ".css"}


def _wanted(rel: str) -> bool:
    *folders, name = rel.split("/")
    suffix = os.path.splitext(name)[1].lower()
    if suffix in BINARY or NOISE.fullmatch(name) or not SKIP_PARTS.isdisjoint(folders):
        return False
    if suffix in DOCS and not (REQUIREMENTS.fullmatch(name) or suffix == ".txt" and folders and folders[-1].lower() == "requirements"):
        return False
    return folders[-3:] != ["noosbridge", "data", "sunsets"]  # the record names everything that is in it


def _is_test(rel: str) -> bool:
    *folders, name = rel.split("/")
    return any(map(TEST_FOLDER.fullmatch, folders)) or bool(TEST_FILE.fullmatch(name))


def _notebook(text: str) -> tuple[str, list[int], list[int]] | None:
    """The code cells of a notebook as one text, the offsets where its pieces start, and the line of each piece in the file."""
    try:
        sources = [c["source"] for c in json.loads(text)["cells"] if c["cell_type"] == "code"]
        pieces = [str(piece) for s in sources for piece in (*([s] if isinstance(s, str) else s), "\n")]
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    at, line, size, missed, starts, lines = 0, 1, 0, 0, [], []
    for piece in pieces:
        if piece != "\n" and missed < 20:  # a file that spells its letters in another way would be searched to its end each time
            where = max(text.find(json.dumps(piece, ensure_ascii=ascii), at) for ascii in {True, piece.isascii()})
            missed += where < 0
            line += text.count("\n", at, max(where, at))
            at = max(where, at)
        starts.append(size)
        lines.append(line)
        size += len(piece)
    return "".join(pieces), starts, lines


# --- Comments and strings ---
# One pass over strings and comments, so that "https://x" is not a comment. No pattern can backtrack: *+ keeps what it
# took, and what is never closed runs to the end of the line or the file.

_DOUBLE, _SINGLE, _BACKTICK = r'"(?:[^"\\\n]|\\[\s\S])*+"?', r"'(?:[^'\\\n]|\\[\s\S])*+'?", r"`(?:[^`\\]|\\[\s\S])*+`?"
_TRIPLE = r'(?P<doc>"""[\s\S]*?(?:"""|\Z)|' + r"'''[\s\S]*?(?:'''|\Z))"
_SLASHES, _BLOCK, _XML = r"(?<!:)//[^\n]*+", r"/\*[\s\S]*?(?:\*/|\Z)", r"<!--[\s\S]*?(?:-->|\Z)"
_HASH, _ANY_HASH, _DASHES, _SEMICOLON = r"(?<!\S)#[^\n]*+", r"#[^\n]*+", r"--[^\n]*+", r"(?<!\S);[^\n]*+"


def _lexer(comments: list[str], *strings: str) -> re.Pattern:
    return re.compile("|".join([*strings, f"(?P<comment>{'|'.join(comments)})"]))


_C, _JS, _PLAIN = _lexer([_SLASHES, _BLOCK], _DOUBLE, _SINGLE), _lexer([_SLASHES, _BLOCK], _DOUBLE, _SINGLE, _BACKTICK), _lexer([_HASH], _DOUBLE, _SINGLE)
_PHP, _SQL = _lexer([_SLASHES, _BLOCK, _HASH], _DOUBLE, _SINGLE), _lexer([_DASHES, _BLOCK], _DOUBLE, _SINGLE)
LEXERS = {
    **dict.fromkeys(".c .h .cc .cpp .hpp .cs .java .kt .kts .scala .groovy .gradle .rs .swift .dart .m .mm .proto .sol .zig .json .json5 .jsonc .css .scss .less .prisma".split(), _C),
    **dict.fromkeys(".js .jsx .ts .tsx .mjs .cjs .mts .cts".split(), _JS), ".go": _lexer([_SLASHES, _BLOCK], _DOUBLE, _SINGLE, r"`[^`]*+`?"),
    **dict.fromkeys(".html .htm .vue .svelte .astro".split(), _lexer([_XML, _SLASHES, _BLOCK], _DOUBLE, _SINGLE, _BACKTICK)),
    **dict.fromkeys(".xml .csproj .fsproj .vbproj .props .targets .config .plist .xaml".split(), _lexer([_XML])),
    **dict.fromkeys(".py .pyi .ipynb".split(), _lexer([_ANY_HASH], _TRIPLE, _DOUBLE, _SINGLE)),
    **dict.fromkeys(".sql .lua .hs .elm".split(), _SQL), **dict.fromkeys(".php .tf .hcl".split(), _PHP),
    **dict.fromkeys(".ini .cfg .conf .properties .el .clj".split(), _lexer([_HASH, _SEMICOLON], _DOUBLE)),
}


def _spans(text: str, suffix: str, offsets: list[int]) -> dict[int, tuple[bool, int, int, bool]]:
    """offset -> (is it a comment, start, end, has it several lines) of the comment or string around it. offsets are sorted."""
    found, i = {}, 0
    for m in LEXERS.get(suffix, _PLAIN).finditer(text, 0, offsets[-1] + 1):
        while i < len(offsets) and offsets[i] < m.start():
            i += 1
        if i < len(offsets) and offsets[i] < m.end():
            start, end = m.span()
            if not m["comment"] and end == offsets[-1] + 1:  # the search stopped there, so look for the real end of the string
                end = m.re.match(text, start).end()
            span = bool(m["comment"] or (m.groupdict().get("doc") and _is_docstring(text, start))), start, end, text.find("\n", start, end) >= 0
            while i < len(offsets) and offsets[i] < end:
                found[offsets[i]] = span
                i += 1
    return found


def _is_docstring(text: str, start: int) -> bool:
    """A string that is a statement of its own, not a value: nothing before it on the line, no open bracket or operator."""
    before = text[max(0, start - 300):start]
    head, _, line = before.rpartition("\n")
    return line.strip().lower() in ("", "r", "u", "f", "b", "fr", "rf") and not head.rstrip().endswith(("(", "[", "{", ",", "=", "+", "%", "|", "\\"))


# --- Is a model used, or only mentioned? ---

PREFIX_CHARS = string.ascii_letters + string.digits + "_.@/:-"
CONDITION_BEFORE = re.compile(r"(?:(?:starts?_?with|ends?_?with|includes|contains|has_?(?:pre|suf)fix|index_?of|equals|equals_?ignore_?case|matches)\s?\(\s{0,9}[\[({]?|(?<!\w)in\s?[\[({])"
                              r"[^()\[\]{}]{0,200}$|[!=]==?\s{0,9}$|\b(?:case|when)\s{1,9}$", re.I)
CONDITION_AFTER = re.compile(r"\s{0,9}(?:[!=]==?|(?:not\s{1,9})?in\b)")
DATED = re.compile(r"v?20\d\d-?[01]\d(?:-?[0-3]\d)?")
CHOICES = re.compile(r"[(\[{][^()\[\]{}\n]*$")  # an open bracket on the same line
LOOP = re.compile(r"\bfor\b[^\n]*$")
KEY = re.compile(r"\s{0,9}(?::(?!:)|=>)")
SUBSCRIPT = re.compile(r"[\w)\]]\[$|(?:^|\n)\s{0,9}\[{1,2}[\w.-]{1,99}\.$")  # prices["NAME"], and [overrides."NAME"] in TOML
NAMES_ONLY = re.compile(r"[\"'`]?[\w./:@-]++(?:\s{0,3}[,;|]\s{0,3}[\w./:@-]++)*+[\"'`]?")
REQUEST = re.compile(r"\b(?:curl|wget|https?|GET|POST|PUT|PATCH|DELETE)\s")
EXAMPLE = re.compile(r"\be\.?g\b|\bexamples?\b|\bsuch as\b|\bví dụ\b", re.I)


def _line_end(text: str, at: int, most: int) -> int:
    """Never far away: a file of one long line asks this for every name in it."""
    end = text.find("\n", at, at + most)
    return end if end >= 0 else min(len(text), at + most)


def _before_prefix(before: str) -> str:
    """What stands before openrouter/openai/ when that stands before the name."""
    return before.rstrip(PREFIX_CHARS) if before.endswith(("/", ":")) else before


def _in_sentence(text: str, at: int, span) -> bool:
    """For all that is not a model: a string where three words or more come first, and no curl or GET, is a text for people."""
    if not span or span[3]:
        return False
    before = text[max(span[1] + 1, at - 200):at]
    return len(re.findall(r"(?<!\S)[^\W\d_]+[.,:;]?(?!\S)", before)) >= 3 and not REQUEST.search(before)


def _only_a_date(text: str, at: int, name: str) -> bool:
    """Versions such as 2025-04 and 202509 look like any month in a report, so the word version or an address has to be near."""
    return bool(DATED.fullmatch(name)) and not re.search(r"version|/api/", text[max(0, at - 160):_line_end(text, at, 160)], re.I)


def _is_mention(text: str, at: int, end: int, span) -> bool:
    """For the name of a model at text[at:end], which stands in the string text[span[1]:span[2]] or in no string at all."""
    if span:
        _, start, close, several_lines = span
        if several_lines or EXAMPLE.search(text[max(start, at - 200):at]):
            return True
        before, after = text[max(start + 1, at - 200):at], text[end:min(close, end + 100)]
        if before.endswith((")", "^")) or re.match(r"\(|\$(?!\{)", after):  # a regular expression
            return True
        if (" " in before or " " in after) and not NAMES_ONLY.fullmatch(text[max(start, at - 200):min(close, end + 100)]):  # a sentence, JSON or a command in a string
            before = _before_prefix(before)
            quoted, flag = before[-1:] in ("\"", "'", "`"), re.search(r"(?:^|\s)--?\w[\w-]*[ =]$", before)
            return not (quoted or flag)
        before, after = text[max(0, start - 200):start], text[close:close + 20]
    else:
        before, after = _before_prefix(text[max(0, at - 200):at]), text[end:end + 20]
        words = before.rpartition("\n")[2].split()
        if words and before[-1:].isspace() and not words[-1].startswith("-") and not words[-1].endswith(tuple(":=,[{(|>&*")):  # follows a plain word
            return True
    if span and (m := CHOICES.search(before)):
        choices = m[0] + re.split(r"[)\]}]", text[max(start, at - 2000):_line_end(text, at, 2000)], maxsplit=1)[0]
        if len(re.findall(r"([\"'`])[\w./:@-]+\1(?!\s{0,9}:)", choices)) >= 4:  # so many in one line are families or choices, not the one in use
            return True
    if KEY.match(after) and not before.rstrip().endswith("?"):  # not a ? "x" : "y"
        return True
    if SUBSCRIPT.search(before) or CONDITION_AFTER.match(after):
        return True
    return bool(CONDITION_BEFORE.search(before) and not LOOP.search(before))


# --- Matching ---

HOLE = r"(?:[$#]?\{[^{}\n]{0,200}\}|\{\{[^{}\n]{0,200}\}\}|\$\w+|%[sdv]|\\\(\w+\)|<[\w:]{1,40}>)"  # ${id} #{id} {id} {{id}} $id %s \(id) <id>
SLASH = r"(?:\\{0,3}/){1,2}"  # also "\/" in JSON and "\\/" in JSON inside a string
SEGMENT = rf"(?:{HOLE}|[\w\-.~%+*:!@,;=])++"
PATH_END = r"(?![\w~%{$@*+=-]|<[^/]|[.:][\w{$]|\\\()"
HOST_END = r"(?![\w@-]|\.\w)(?::(?:\d{1,5}|" + HOLE + r")(?!\w))?"
TOKEN_END = r"(?![\w-]|\\?\.\w)"  # "\." is how a regular expression writes the dot
# Behind the name of a model, routers' variants and REST methods keep the model. Any other ":x" or "@x" is another thing.
MODEL_END = TOKEN_END + r"(?!@\w|:(?!(?:free|nitro|floor|online|extended|thinking|beta|exacto|predict)\b|[a-z]+[A-Z]\w*)\w)"
# Other companies that serve the same model until a day of their own -> parts of the provider's slug for which it is not another company.
RESELLERS = {"azure": ("azure", "microsoft"), "bedrock": ("aws", "amazon", "bedrock"), "sagemaker": ("aws", "amazon"), "vertex": ("vertex",),
             "copilot": ("github", "copilot"), "github": ("github",)}
RESOLD = re.compile(rf"({'|'.join(RESELLERS)})[\w-]*[/:](?:[\w.-]{{1,60}}[/:]){{0,2}}$", re.I)
ON_VERTEX = re.compile(r"publishers/[\w{}$.-]{1,60}/models/$")
FILE_PATH = re.compile(r"(?:^|[^\w./~@-])(?:\.{1,2}|~|@)/[\w./-]*$")
ADDRESS = re.compile(r"\w:(?:\\{0,3}/){2}([^\s\"'`/\\]*)([^\s\"'`]*)$")
SHORT_ADDRESS = re.compile(r"(?:^|[^\w./~-])((?:[\w-]+\.)+[a-z]{2,}(?::\d{1,5})?)((?:/[^\s\"'`/]*)*/)$", re.I)  # without https://
WRITTEN_OUT = re.compile(r"[\w-]\.[a-z]{2,}(?![\w-])|^[\w.:-]+$", re.I)  # {region}.example.com and localhost, not {host}
REGION = re.compile(r"(?<![\w.-])(?:us|eu|apac|global|us-gov|jp|au)\.$")  # us.anthropic.claude-... on Bedrock
PAGE = re.compile(r"(?:^|\.)(?:www|docs?|blog|help|support|platform|console|learn|developers?|cookbook|github|gitlab|huggingface|hf|arxiv|medium|wikipedia)\.|/(?:docs?|blog|wiki|news|guides?|pricing|playground)/", re.I)
IS_API = re.compile(r"(?:^|[./-])api|googleapis\.|bedrock|gateway|/v\d", re.I)
_WORD_CHARS = b"abcdefghijklmnopqrstuvwxyz0123456789_-"
_FOLD = bytes(c if c in _WORD_CHARS else c + 32 if 65 <= c <= 90 else 32 for c in range(256))  # lower case, and a space for all that is not in a word


@dataclass(frozen=True)
class Pattern:
    provider: registry.Provider
    sunset: registry.Sunset
    name: str
    test: object                # (text, lower-case text) -> offsets
    context: tuple[str, ...] = ()
    unless: tuple[str, ...] = ()
    model: bool = False
    since: str | None = None    # for packages: only these releases
    below: str | None = None


@dataclass(frozen=True)
class Place:
    file: str
    line: int
    name: str   # from the record, never from the file
    where: str


@dataclass
class Finding:
    provider: registry.Provider
    sunset: registry.Sunset
    places: list[Place] = field(default_factory=list)

    @property
    def real(self) -> bool:
        return self.places[0].where == CODE  # places are sorted


@dataclass
class Report:
    findings: list[Finding]
    files: int
    skipped: dict[str, list[str]]


def _anchor(text: str) -> bytes:
    """The longest word of a pattern. A match always has it as a whole word too, so one set lookup per word of a file is enough
    to pass over nearly every file, however many patterns there are."""
    return max(text.encode().translate(_FOLD).split(), key=len, default=b"")


def _host_before(text: str, start: int) -> tuple[str, str] | None:
    """(host, path) when the text up to start is an address with a written-out host."""
    before = text[max(0, start - 300):start]
    m = ADDRESS.search(before) or SHORT_ADDRESS.search(before)
    return (m[1].lower(), m[2]) if m and WRITTEN_OUT.search(m[1]) else None


def _token(token: str, slug: str, model: bool, context: tuple[str, ...]):
    regex = re.compile(re.escape(token) + (MODEL_END if model else TOKEN_END))
    vendor = model and re.match(r"[a-z][a-z0-9-]*\.[a-z]", token)  # anthropic.claude-... is a name on Bedrock and nowhere else
    platform = model and not vendor and any(own in slug for own in ("azure", "bedrock", "vertex"))

    def test(text: str, lower: str):
        for m in islice(regex.finditer(text), MAX_HITS):
            start = m.start()
            if vendor and (region := REGION.search(text[max(0, start - 8):start])):
                start -= len(region[0])
            last = text[start - 1:start]
            if last and (last.isalnum() or last in "_.-"):
                continue
            if last == "#" and re.search(r"https?://[^\s\"'`<>]*#$", text[max(0, start - 300):start]):  # a link to a place on a page
                continue
            if last and last in "/:":
                before = text[max(0, start - 200):start]
                if re.search(r"(?<!\w)ft:$", before) or FILE_PATH.search(before) or (ON_VERTEX.search(before) and "vertex" not in slug):
                    continue
                seller = RESOLD.search(before)
                if seller and not any(own in slug for own in RESELLERS[seller[1].lower()]):
                    continue
                if platform and not seller and not re.search(r"(?:^|[^\w-])(?:models|deployments)/$", before):  # openai/NAME is not on Azure
                    continue
                if last == "/" and (address := _host_before(text, start)):
                    host, path = address
                    if (PAGE.search(host + path) and "googleapis" not in host) or not (any(c in host for c in context) if context else IS_API.search(host + path)):
                        continue
            yield start, m.end()
    return test


def _path(path: str) -> str:
    return "".join(SLASH + (SEGMENT if s == "{}" else re.escape(s)) for s in path.split("/") if s)


def _with_host(url: str):
    host, _, path = url.partition("/")
    core, below = host.removeprefix("*."), host.startswith("*.")
    rest = re.compile(HOST_END + (_path(path) + PATH_END if path else ""))

    def test(text: str, lower: str):
        at = lower.find(core)
        for _ in range(MAX_HITS):
            if at < 0:
                break
            if below:
                fits = text[at - 1:at] == "." and re.match(r"[\w}\"'`>)\]]", text[at - 2:at - 1] if at > 1 else "")
            else:
                fits = not re.match(r"[\w.@-]", text[at - 1:at] if at else "")
            if fits and rest.match(text, at + len(core)):
                yield at, at
            at = lower.find(core, at + len(core))
    return test


def _bare_path(path: str, context: tuple[str, ...]):
    regex = re.compile("/" + _path(path).removeprefix(SLASH) + PATH_END)

    def test(text: str, lower: str):
        for m in islice(regex.finditer(text), MAX_HITS):
            before = text[max(0, m.start() - 260):m.start()].rstrip("\\")
            if re.search(r"[/.~%-]$", before):
                continue
            if re.search(r"\w$", before):  # right after a host, or in the middle of a longer path
                host = re.search(r"[\w.-]+(?::\d{1,5})?$", before)[0].lower()
                if "." not in host or not any(c in host for c in context):
                    continue
            yield m.start(), m.start()
    return test


def _pypi(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _package(key: str) -> str:
    kind, _, name = key.partition(":")
    return f"pypi:{_pypi(name)}" if kind == "pypi" else f"{kind}:{name.lower()}" if kind in ("nuget", "packagist") else key


class Index:
    def __init__(self, providers):
        self.words: dict[bytes, list[Pattern]] = defaultdict(list)
        self.packages: dict[str, list[Pattern]] = defaultdict(list)
        for p in providers:
            for s in p.sunsets:
                context, unless = (tuple(c.lower() for c in words) for words in (s.find.context, s.find.unless))
                model = s.kind == "model"
                for token in s.find.tokens:
                    self.words[_anchor(token)].append(Pattern(p, s, token, _token(token, p.slug, model, context), context, unless, model))
                for url in s.find.urls:
                    host = url.partition("/")[0]
                    pattern = Pattern(p, s, url, _with_host(url)) if host else Pattern(p, s, url, _bare_path(url, context), context, unless)
                    self.words[_anchor(host or url)].append(pattern)
                for text in s.find.packages:
                    m = registry.PACKAGE.fullmatch(text)
                    self.packages[_package(m["name"])].append(Pattern(p, s, text.partition(":")[2], None, since=m["from"], below=m["below"]))
        self.words.pop(b"", None)
        self.anchors = frozenset(self.words)

    def matches(self, name: str, raw: bytes, test: bool = False, alone: bool = False):
        """(pattern, line, where) for each match in one file. In a test file nothing else matters, so the slower questions are not asked.
        alone: the text is a piece without its file. The name of a model then counts for everybody who has it, unless the text says whose it is."""
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            raw = raw.decode("utf-16", "replace").encode("utf-8", "replace")
        hits = self.anchors.intersection(raw.translate(_FOLD).split())
        reader = self.packages and _reader(name)
        if not hits and not reader:
            return
        text, notebook, suffix = raw.decode("utf-8", "replace").removeprefix("\ufeff"), None, os.path.splitext(name)[1].lower()
        if suffix == ".ipynb":
            if not (notebook := _notebook(text)):
                return
            text = notebook[0]
        if suffix in MINIFIED and len(text) > 500 * (text.count("\n") + 1):
            return
        lower = text.encode().lower().decode()  # str.lower() can change the length of letters outside ASCII
        present = cache(lambda words: any(w in lower for w in words))  # many patterns share the same words
        fits = [p for word in hits for p in self.words[word] if (not p.context or present(p.context)) and not present(p.unless)]
        if alone:
            known = {p.name for p in fits}
            fits += [p for word in hits for p in self.words[word] if p.model and p.name not in known and not present(p.unless)]
        found = [(at, end, p) for p in fits for at, end in p.test(text, lower)]
        if reader:
            found += [(at, at, p) for key, at, spec in islice(reader(text, self.packages), MAX_HITS) for p in self.packages[key] if _concerned(key.partition(":")[0], spec, p.since, p.below)]
        if not found:
            return
        found.sort(key=lambda x: x[0])
        spans, line, last = {} if test else _spans(text, suffix, [at for at, _, _ in found]), 1, 0
        tests = text.find("#[cfg(test)]") if suffix == ".rs" else -1  # Rust keeps tests at the end of the same file
        for at, end, p in found:
            line, last = line + text.count("\n", last, at), at
            span = spans.get(at)
            if test or 0 <= tests < at:
                where = TEST
            elif span and span[0]:
                where = COMMENT
            else:
                where = MENTION if p.test and (_is_mention(text, at, end, span) if p.model else _in_sentence(text, at, span) or _only_a_date(text, at, p.name)) else CODE
            yield p, notebook[2][bisect.bisect_right(notebook[1], at) - 1] if notebook else line, where


# --- Packages: each reader gives (key in the record, offset, the versions that the manifest allows) ---

COMPARATOR = re.compile(r"[\s,]*(\^|~>|~=|~|>=|<=|!=|={1,3}|<|>)?\s{0,9}[vV]?(\d{1,9}(?:\.\d{1,9}){0,3})(\.[*xX+](?:\.[*xX])?)?"
                        r"(?:[-+.]?[A-Za-z][\w.+-]*|[-+][\w.+-]*)?(?:@\w+)?(?=[\s,]|$)")
INTERVAL = re.compile(r"([\[(])\s*([\d.]*)\s*(?:(,)\s*([\d.]*)\s*)?[\])]")  # Maven, Gradle and NuGet: [2,3)
LOWEST, HIGHEST = (0,) * 4, (10 ** 10,) * 4


def _version(number: str) -> tuple[int, ...]:
    parts = tuple(int(n) for n in number.split(".") if n)[:4]
    return parts + (0,) * (4 - len(parts))


def _allowed(kind: str, spec: str) -> list[tuple[tuple, tuple]] | None:
    """(lowest, first one too high) for each alternative in a version requirement. None when it does not say."""
    if m := INTERVAL.fullmatch(spec):
        low, high = _version(m[2]), _version(m[4]) if m[4] else HIGHEST
        if not m[3]:  # [2.1] is exactly this one
            high = low
        return [(low, high if m[3] and spec[-1] == ")" else (*high[:3], high[3] + 1))] if m[2] or m[4] else None
    out = []
    for part in re.split(r"\|\|?", re.sub(r"(\d\S*)\s{1,9}-\s{1,9}(?=\d)", r">=\1 <=", spec)):
        low, high, at, part = LOWEST, HIGHEST, 0, part.strip().removesuffix("!!")
        while at < len(part):
            if not (m := COMPARATOR.match(part, at)):
                return None
            at, op, numbers, any_after = m.end(), m[1] or "", [int(n) for n in m[2].split(".")], m[3]
            exact = _version(m[2])
            if op in (">", ">="):
                low = max(low, exact)
                continue
            if op == "!=":
                continue
            last = len(numbers) - 1
            if op == "<":
                top = exact
            elif any_after or (kind == "npm" and last < 2 and op in ("", "=", "<=")):  # 3 and 3.1.x
                top = _next(numbers, last)
            elif op == "^":
                top = _next(numbers, next((i for i, n in enumerate(numbers) if n), last))
            elif op in ("~=", "~>") or (op == "~" and kind == "packagist"):
                top = _next(numbers, max(last - 1, 0))
            elif op == "~":
                top = _next(numbers, min(last, 1))
            else:
                top = (*exact[:3], exact[3] + 1)
            low, high = low if op in ("<", "<=") else max(low, exact), min(high, top)
        if (low, high) == (LOWEST, HIGHEST):
            return None
        out.append((low, high))
    return out


def _next(numbers: list[int], i: int) -> tuple[int, ...]:
    return _version(".".join(map(str, [*numbers[:i], numbers[i] + 1])))


def _concerned(kind: str, spec: str | None, since: str | None, below: str | None) -> bool:
    """Whether every release that the manifest allows lies in the range of the record. A doubt means no."""
    if not since and not below:
        return True
    allowed = _allowed(kind, (spec or "").strip()[:200])
    return bool(allowed) and all(low >= _version(since or "0") and (not below or high <= _version(below)) for low, high in allowed)


def _find_name(text: str, name: str) -> int:
    """Where a package stands. The parsed file does not say, and may have written the name in another way."""
    pattern = "[-_.]+".join(map(re.escape, re.split(r"[-_.]+", name)))
    m = re.search(rf"(?<![\w./@-]){pattern}(?![\w./-])", text, re.I)
    return m.start() if m else 0


def _json_manifest(kind: str, *sections: str):
    def read(text, wanted):
        try:
            data = json.loads(text)
            for section in sections:
                for name, spec in (data.get(section) or {}).items():
                    alias = re.match(r"npm:(@?[^@]+)@?(.*)", str(spec))  # "old": "npm:new@^3"
                    if (key := _package(f"{kind}:{alias[1] if alias else name}")) in wanted:
                        start = max(text.find(f'"{section}"'), 0)
                        yield key, max(text.find(f'"{name}"', start), start), alias[2] if alias else str(spec)
        except (ValueError, AttributeError, RecursionError):
            return
    return read


def _requirement(line: str) -> tuple[str, str]:
    m = re.match(r"\s*([A-Za-z0-9][\w.-]*)\s*(?:\[[^\]\n]{0,200}\]\s*)?(?=$|[<>=!~;@,#(]|--)", line)
    return (f"pypi:{_pypi(m[1])}", re.split(r"[;#]|\s--", line[m.end():])[0].strip(" ()\t\r\\")) if m else ("", "")


def _requirements(text, wanted):
    at = 0
    for line in text.split("\n"):
        key, spec = _requirement(line.rstrip("\r"))
        if key in wanted:
            yield key, at + len(line) - len(line.lstrip()), spec
        at += len(line) + 1


def _pyproject(text, wanted):
    def tables(node, *path):
        for key in path:
            node = node.get(key) if isinstance(node, dict) else None
        return node if isinstance(node, dict) else {}

    # Up to 3.11.9 tomllib needs a minute for a key of many thousand parts. No real key has more than a few.
    if any(line.count(".") > 200 and re.sub(r"\"(?:[^\"\\]|\\.)*+\"?|'[^']*'?", "", line).count(".") > 200 for line in text.splitlines()):
        return
    try:
        data = tomllib.loads(text)
    except (ValueError, RecursionError):
        return
    project, tool = tables(data, "project"), tables(data, "tool")
    lists = [project.get("dependencies"), tables(data, "build-system").get("requires"), tables(tool, "uv").get("dev-dependencies"),
             *tables(project, "optional-dependencies").values(), *tables(data, "dependency-groups").values(), *tables(tool, "pdm", "dev-dependencies").values()]
    poetry = tables(tool, "poetry")
    keyed = [tables(poetry, "dependencies"), tables(poetry, "dev-dependencies"), *(tables(g, "dependencies") for g in tables(poetry, "group").values()),
             tables(data, "packages"), tables(data, "dev-packages")]  # the last two: Pipfile
    place = cache(lambda key: _find_name(text, key.partition(":")[2]))
    for key, spec in [*(_requirement(x) for group in lists if isinstance(group, list) for x in group if isinstance(x, str)),
                      *((f"pypi:{_pypi(name)}", str(v.get("version", "") if isinstance(v, dict) else v)) for table in keyed for name, v in table.items())]:
        if key in wanted:
            yield key, place(key), spec


def _setup_py(text, wanted):
    """Parsed, never run: only lists written out in setup(...), or under a name that gets its value once."""
    if "install_requires" not in text and "extras_require" not in text:
        return
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # Python would print one for "\d" in the file
            tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return
    nodes = list(ast.walk(tree))
    stored = Counter(n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store))
    named = {t.id: n.value for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name) and stored[t.id] == 1}

    def value(node):
        return named.get(node.id) if isinstance(node, ast.Name) else node

    def called(func):
        return func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""

    given = {(k.arg, value(k.value)) for n in nodes if isinstance(n, ast.Call) and called(n.func) == "setup" for k in n.keywords}
    lists = {v for arg, v in given if arg == "install_requires"}
    lists |= {value(v) for arg, extras in given if arg == "extras_require" and isinstance(extras, ast.Dict) for v in extras.values}
    starts = [0, *(m.end() for m in re.finditer(r"\r\n?|\n", text))]
    for group in lists:
        for item in group.elts if isinstance(group, (ast.List, ast.Tuple)) else [group]:
            if isinstance(item, ast.Constant) and isinstance(item.value, str):
                for key, spec in map(_requirement, item.value.splitlines()):
                    if key in wanted:
                        yield key, starts[item.lineno - 1], spec


def _setup_cfg(text, wanted):
    at, section, listed = 0, "", False
    for line in text.split("\n"):
        entry = line
        if line.startswith("["):
            section, listed = line[1:].partition("]")[0], False
        elif line.strip() and not line[0].isspace() and line[0] not in "#;":  # a new option; its value may go on in indented lines
            option, *rest = re.split("[=:]", line, maxsplit=1)
            listed, entry = section == "options.extras_require" or (section == "options" and option.strip().lower() == "install_requires"), "".join(rest)
        key, spec = _requirement(entry) if listed else ("", "")
        if key in wanted:
            yield key, at, spec
        at += len(line) + 1


_Q = "[\"']"
_GEM = re.compile(rf"(?:^[ \t]*gem|\.add(?:_runtime|_development)?_dependency)[ \t]*\(?[ \t]*{_Q}([\w.-]+){_Q}((?:\s{{0,9}},\s{{0,9}}{_Q}[^\"'\n]{{1,40}}{_Q}){{0,3}})", re.M)
_NUGET = re.compile(r"<(?:PackageReference|PackageVersion|package)\s([^<>]{0,500})>(?:\s{0,99}<Version>([^<>]{1,100})<)?")
_MAVEN = re.compile(r"<groupId>\s*([\w.-]+)\s*</groupId>\s*<artifactId>\s*([\w.-]+)\s*</artifactId>(?:\s*<version>\s*([^<>\s]{1,100}))?")
_GRADLE = re.compile(rf"{_Q}([\w.-]+):([\w.-]+)(?::([^\"'\n@:]*)[^\"'\n]*)?{_Q}|\bgroup\s*[=:]\s*{_Q}([\w.-]+){_Q}\s*,\s*name\s*[=:]\s*{_Q}([\w.-]+){_Q}")
_GRADLE_VERSION = re.compile(rf"\s*,\s*version(\.ref)?\s*[=:]\s*{_Q}([^\"'\n]*){_Q}")
_GO = re.compile(r"^(?:[ \t]*|require[ \t]+)([\w./~-]+)[ \t]+(v\d[\w.+-]*)[ \t]*(?://(?![^\n]*\bindirect\b)[^\n]*)?\r?$", re.M)


def _gems(text, wanted):
    for m in _GEM.finditer(text):
        if (key := f"rubygems:{m[1]}") in wanted:
            yield key, m.start(1), re.sub(_Q, "", m[2]).strip(" ,\n")


def _nuget(text, wanted):
    for m in _NUGET.finditer(text):
        name, version = re.search(rf"\b(?:Include|Update|id)\s?=\s?{_Q}([\w.-]+)", m[1]), re.search(rf"\b[Vv]ersion\s?=\s?{_Q}([^\"']+)", m[1])
        if name and (key := _package(f"nuget:{name[1]}")) in wanted:
            yield key, m.start(1) + name.start(1), version[1] if version else m[2]


def _first(pairs) -> dict[str, str]:
    out = {}
    for name, value in pairs:
        out.setdefault(name, value)
    return out


def _maven(text, wanted):
    properties = cache(lambda: _first(re.findall(r"<([\w.-]+)>\s{0,99}([^<>\s]{1,100})", text)))
    for m in _MAVEN.finditer(text):
        if (key := f"maven:{m[1]}:{m[2]}") in wanted:
            spec = m[3]
            if spec and (named := re.fullmatch(r"\$\{([\w.-]+)\}", spec)):
                spec = properties().get(named[1])
            yield key, m.start(1), spec


def _gradle(text, wanted):
    versions = cache(lambda: _first(re.findall(rf"^\s{{0,9}}([^\s=\"']+)\s{{0,9}}=\s{{0,9}}{_Q}([^\"'\n]+)", text, re.M)))
    for m in _GRADLE.finditer(text):
        if (key := f"maven:{m[1] or m[4]}:{m[2] or m[5]}") in wanted:
            spec = m[3]
            if not spec and (version := _GRADLE_VERSION.match(text, m.end())):
                spec = version[2]
                if version[1]:  # version.ref = "name" in a version catalogue
                    spec = versions().get(spec)
            yield key, m.start(1) if m[1] else m.start(4), spec


def _go(text, wanted):
    for m in _GO.finditer(text):
        if (key := f"go:{m[1]}") in wanted:
            yield key, m.start(1), m[2]


_npm = _json_manifest("npm", "dependencies", "devDependencies", "peerDependencies", "optionalDependencies")
_composer = _json_manifest("packagist", "require", "require-dev")


def _reader(name: str):
    lower = name.lower()
    if REQUIREMENTS.fullmatch(name) or lower.endswith(".txt"):  # requirements/base.txt; other .txt files are not opened
        return _requirements
    if lower.endswith((".csproj", ".fsproj", ".vbproj")) or lower in ("directory.packages.props", "directory.build.props", "packages.config"):
        return _nuget
    if lower.endswith((".gradle", ".gradle.kts", ".versions.toml")):
        return _gradle
    if lower == "gemfile" or lower.endswith(".gemspec"):
        return _gems
    return {"package.json": _npm, "composer.json": _composer, "pyproject.toml": _pyproject, "pipfile": _pyproject, "setup.py": _setup_py, "setup.cfg": _setup_cfg,
            "pom.xml": _maven, "go.mod": _go}.get(lower)


# --- Search ---

def _shown(folder: Path) -> str:
    """How paths of this folder begin: from the current folder when it is inside, else as the user wrote it."""
    try:
        inside = folder.resolve().relative_to(Path.cwd()).as_posix()
    except ValueError:
        inside = folder.as_posix()
    return "" if inside == "." else inside.rstrip("/") + "/"


def _places(matches):
    """One place per line for each entry, what is in code first."""
    code = sorted({(line, p.name) for p, line, where in matches if where == CODE})
    tables = set()  # lines of tables
    for i, (line, _) in enumerate(code):
        names, last = set(), line
        for other, name in code[i:i + 200]:
            if other - line >= TABLE_LINES:
                break
            names.add(name)
            last = other
        if len(names) >= TABLE_NAMES:
            tables.update(range(line, last + 1))
    best: dict[tuple, tuple] = {}
    for p, line, where in matches:
        if where == CODE and line in tables:
            where = MENTION
        key = p.provider.slug, p.sunset.id, line
        if key not in best or PLACES.index(where) < PLACES.index(best[key][2]):
            best[key] = p, line, where
    return best.values()


class Search:
    """What has been found so far. search() brings the files of a folder one by one, the website (site/browser.py) those of a visitor."""

    def __init__(self, providers):
        self.index, self.files = Index(providers), 0
        self.found: dict[tuple[str, str], Finding] = {}

    def read(self, rel: str, raw: bytes, shown: str | None = None, alone: bool = False) -> bool:
        """Look into one file that _wanted() lets through. False when it is no text."""
        if b"\0" in raw[:8192] and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            return False
        self.files += 1
        if matches := list(self.index.matches(rel.rpartition("/")[2], raw, _is_test(rel), alone)):
            # GitHub's runner obeys lines that begin with :: or hold ##[, and anybody can name a file like that
            file = clean(shown or rel).replace("##[", "## [")
            file = f"./{file}" if file.startswith("::") else file
            for p, line, where in _places(matches):
                self.found.setdefault((p.provider.slug, p.sunset.id), Finding(p.provider, p.sunset)).places.append(Place(file, line, p.name, where))
        return True

    def report(self, skipped: dict[str, list[str]]) -> Report:
        for f in self.found.values():
            f.places.sort(key=lambda x: (PLACES.index(x.where), x.file, x.line))
        order = sorted(self.found.values(), key=lambda f: (not f.real, registry.EFFECTS.index(f.sunset.effect), f.sunset.day, f.provider.slug, f.sunset.id))
        return Report(order, self.files, skipped)


def search(dirs, providers, progress=lambda files: None) -> Report:
    found = Search(providers)
    skipped: dict[str, list[str]] = defaultdict(list)
    for root, start in {Path(d).resolve(): _shown(Path(d)) for d in dirs}.items():
        missed = defaultdict(list)
        for path in _files(root, missed):
            rel = path.as_posix()[len(root.as_posix().rstrip("/")) + 1:]
            if not _wanted(rel):
                continue
            try:
                raw = path.read_bytes()
            except OSError:
                missed["unreadable"].append(clean(rel))
                continue
            if found.read(rel, raw, start + rel):
                progress(found.files)
            else:
                missed["binary"].append(clean(rel))
        for why, names in missed.items():
            skipped[why] += [start + name for name in names if why != "large" or _wanted(name)]
    return found.report(dict(skipped))


# --- Output ---

STYLES = {registry.STOPPED: "1;31", registry.SOON: "1;33", registry.LATER: "36", "bold": "1", "dim": "2", "good": "32"}


class Screen:
    """Everything on the terminal goes through line(), which removes control characters from every piece."""

    def __init__(self, color: bool):
        self.color, self.width = color, max(50, min(shutil.get_terminal_size((80, 24)).columns, 100))

    def line(self, *pieces) -> None:
        out = ""
        for piece in pieces:
            text, style = piece if isinstance(piece, tuple) else (piece, None)
            out += f"\x1b[{STYLES[style]}m{clean(text)}\x1b[0m" if text and style and self.color else clean(text)
        print(out.rstrip())

    def wrap(self, text: str, indent: int = 0) -> list[str]:
        return textwrap.wrap(clean(text), self.width - indent, break_long_words=False, break_on_hyphens=False) or [""]

    def paragraph(self, text: str, style: str | None = None) -> None:
        for part in self.wrap(text):
            self.line((part, style))

    def row(self, label: str, lines, indent: int, style: str | None = None) -> None:
        for i, text in enumerate(lines):
            self.line(("  " + (label if i == 0 else "")).ljust(indent), (text, style))


def _colors(args) -> bool:
    if args.no_color or os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb" or not sys.stdout.isatty():
        return False
    if os.name == "nt":
        os.system("")  # turns on colour codes in the old Windows console
    return True


def _when(s: registry.Sunset, today: dt.date) -> str:
    left = s.days_left(today)
    return f"{s.effect}_{'past' if left < 0 else 'left' if left else 'today'}"


def _status(say: Words, s: registry.Sunset, today: dt.date) -> str:
    days = abs(s.days_left(today))
    return say(_when(s, today), n=say.count(days, "day"), N=say.count(days, "DAY"))


def _style(s: registry.Sunset, today: dt.date) -> str:
    status = s.status(today)
    return status if s.effect == registry.STOPS else registry.SOON if status == registry.STOPPED else registry.LATER


def _date(say: Words, s: registry.Sunset) -> str:
    return s.date if len(s.date) == 10 else say("end_of", date=s.date)


def _record(providers) -> dict:
    entries = [s for p in providers for s in p.sunsets]
    searched = sum(any((s.find.tokens, s.find.urls, s.find.packages)) for s in entries)
    return {"providers": len(providers), "entries": len(entries), "searched": searched, "checked": max(s.checked for s in entries).isoformat() if entries else None}


def _heading(screen: Screen, say: Words, entries, today: dt.date):
    """The first line of a block: status, date and title in columns that are the same for all of them."""
    status = max((len(_status(say, s, today)) for _, s in entries), default=0) + 2
    date = max((len(_date(say, s)) for _, s in entries), default=0) + 2

    def show(s: registry.Sunset, name: str, bold: str | None = "bold") -> None:
        for i, part in enumerate(screen.wrap(f"{name}: {s.title}" if name else s.title, status + date)):
            if i:
                screen.line(" " * (status + date), (part, bold))
            else:
                screen.line((_status(say, s, today).ljust(status), _style(s, today)), _date(say, s).ljust(date), (part, bold))
    return show


def _details(screen: Screen, say: Words, s: registry.Sunset, indent: int) -> None:
    for key, text in (("instead", s.instead), ("note", s.note)):
        if text:
            screen.row(say(key), screen.wrap(text, indent), indent)
    screen.row(say("proof"), screen.wrap(f'"{s.quote}"', indent), indent)
    screen.row("", [s.source], indent, "dim")
    if s.gone:
        screen.row("", screen.wrap(_gone(say, s), indent), indent)


def _gone(say: Words, s: registry.Sunset) -> str:
    return say("gone", date=min(s.gone, s.checked))


def _label_width(say: Words) -> int:
    return max(len(say(k)) for k in ("used", "instead", "note", "proof", "names")) + 4


def _others(say: Words, places: list[Place]) -> str:
    """12 in tests or examples, 3 in comments"""
    counts = Counter(p.where for p in places)
    return ", ".join(say("in", n=counts[w], where=say(f"{w}s")) for w in PLACES if counts[w])


def _text(report: Report, providers, say: Words, args, seconds: float, failed: bool) -> None:
    screen, today, indent = Screen(_colors(args)), args.today, _label_width(say)
    group = None
    for f in (f for f in report.findings if f.real):
        if f.sunset.effect != group:
            group = f.sunset.effect
            heading = _heading(screen, say, [(g.provider, g.sunset) for g in report.findings if g.real and g.sunset.effect == group], today)
            if group != registry.STOPS:
                screen.paragraph(say(group), "bold")
                screen.line()
        heading(f.sunset, f.provider.name)
        files: dict[str, list[Place]] = defaultdict(list)
        for p in f.places:
            if p.where == CODE:
                files[p.file].append(p)
        rows, several = [], len({p.name for places in files.values() for p in places}) > 1
        for file, places in list(files.items())[:SHOWN]:
            lines = [str(p.line) for p in places[:3]] + [f"+{len(places) - 3}"] * (len(places) > 3)
            names = list(dict.fromkeys(p.name for p in places)) if several else []
            rows.append((f"{file}:{', '.join(lines)}", ", ".join(names[:2] + [f"+{len(names) - 2}"] * (len(names) > 2))))
        column = max(len(at) for at, _ in rows) + 2
        fits = indent + column + max(len(names) for _, names in rows) <= screen.width
        for i, (at, names) in enumerate(rows):
            screen.line(("  " + (say("used") if i == 0 else "")).ljust(indent), at.ljust(column) if fits else at + "  ", (names, "dim"))
        if len(files) > SHOWN:
            screen.row("", [say("more", n=say.count(len(files) - SHOWN, "file"))], indent)
        if others := _others(say, [p for p in f.places if p.where != CODE]):
            screen.row("", [say("also", what=others)], indent, "dim")
        _details(screen, say, f.sunset, indent)
        screen.line()
    if minor := [f for f in report.findings if not f.real]:
        heading = _heading(screen, say, [(f.provider, f.sunset) for f in minor], today)
        screen.paragraph(say("minor"), "bold")
        screen.line()
        for f in minor:
            heading(f.sunset, f.provider.name, None)
            screen.line(f"  {f.places[0].file}:{f.places[0].line}  ", (_others(say, f.places), "dim"))
        screen.line()
    screen.paragraph(_result(report, say, today), "bold" if report.findings else "good" if report.files else None)
    screen.paragraph(_read(report, providers, say, seconds, today))
    screen.paragraph(say("honest"), "dim")
    if failed:
        screen.paragraph(say("failed", n=say.count(args.fail_within, "day")), "bold")


def _result(report: Report, say: Words, today: dt.date) -> str:
    if not report.findings:
        return say("nothing" if report.files else "no_files")
    real = [f for f in report.findings if f.real]
    left = sorted((f.sunset.days_left(today), _date(say, f.sunset)) for f in real if f.sunset.effect == registry.STOPS)
    soft, minor = len(real) - len(left), len(report.findings) - len(real)
    if not real:
        return say("only_minor", n=say.count(minor, "sunset"))
    past = sum(days < 0 for days, _ in left)
    text = say("found", n=say.count(len(left), "sunset")) + (say("found_stopped", n=past) if past else "") + "." if left else say("no_stop")
    if coming := left[past:]:
        days, date = coming[0]
        text += say("next", date=date, n=say.count(days, "day")) if days else say("next_today")
    return text + (say("found_soft", n=soft) if soft else "") + (say("found_minor", n=minor) if minor else "")


def _read(report: Report, providers, say: Words, seconds: float, today: dt.date) -> str:
    record = _record(providers)
    parts = [say("read", files=say.count(report.files, "file"), seconds=f"{seconds:.1f}", entries=say.count(record["searched"], "sunset"), providers=say.count(record["providers"], "provider"))]
    if silent := record["entries"] - record["searched"]:
        parts.append(say("silent", n=silent))
    if missed := [say.count(len(report.skipped[k]), k) for k in ("large", "links", "unreadable") if report.skipped.get(k)]:
        parts.append(say("skipped", what=", ".join(missed)))
    if record["checked"]:
        parts.append(say("age", date=record["checked"]))
        if (age := (today - dt.date.fromisoformat(record["checked"])).days) > OLD_RECORD:
            parts.append(say("old", n=say.count(age, "day")))
    return " ".join(parts)


def _facts(p: registry.Provider, s: registry.Sunset, today: dt.date) -> dict:
    return {"provider": p.slug, "provider_name": p.name, "id": s.id, "title": s.title, "kind": s.kind, "effect": s.effect,
            "status": "past" if s.status(today) == registry.STOPPED else s.status(today), "date": s.date, "day": s.day.isoformat(),
            "days_left": s.days_left(today), "instead": s.instead, "note": s.note, "quote": s.quote, "source": s.source,
            "gone": s.gone and s.gone.isoformat()}


def _cleaned(value):
    if isinstance(value, dict):
        return {k: _cleaned(v) for k, v in value.items()}
    return [_cleaned(v) for v in value] if isinstance(value, (list, tuple)) else clean(value) if isinstance(value, str) else value


def _json(data: dict) -> None:
    print(json.dumps(_cleaned(data), ensure_ascii=False, indent=2))


def _command(level: str, title: str, message: str, file: str, line: int) -> str:
    def escape(text, more=()):
        text = clean(text).replace("%", "%25")
        for char, code in more:
            text = text.replace(char, code)
        return text
    inside = ((":", "%3A"), (",", "%2C"))
    return f"::{level} file={escape(file, inside)},line={line},title={escape(title, inside)}::{escape(message)}"


def _markdown(text: str) -> str:
    return re.sub(r"([\\`*_{}\[\]()#+!|~@$])", r"\\\1", clean(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _counts(f: Finding, args, days: int) -> bool:
    return f.real and (args.strict or f.sunset.effect == registry.STOPS) and f.sunset.days_left(args.today) <= days


def _github(report: Report, providers, say: Words, args, seconds: float, failed: bool) -> None:
    today, rows = args.today, []
    for f in report.findings:
        s, left = f.sunset, f.sunset.days_left(args.today)
        message = say(f"note_{_when(s, today)}", what=f"{s.title} ({f.provider.name})", date=_date(say, s), n=say.count(abs(left), "day"))
        message += (say("note_instead", instead=s.instead.rstrip(".")) if s.instead else "") + (f" {s.note}" if s.note else "") + f' "{s.quote}" {s.source}'
        message += f" ({_gone(say, s)})" if s.gone else ""
        level = "error" if _counts(f, args, -1 if args.fail_within is None else args.fail_within) else "warning"
        for p in [p for p in f.places if p.where in (CODE, TEST)][:ANNOTATED if f.real else 1]:
            print(_command(level if p.where == CODE else "warning", f"{f.provider.name}: {s.title}", message, p.file, p.line))
        where = "<br>".join(_markdown(f"{p.file}:{p.line}") + ("" if p.where == CODE else f" ({say(p.where)})") for p in f.places[:10])
        where += f"<br>+{len(f.places) - 10}" if len(f.places) > 10 else ""
        link = re.sub(r"[\s()<>|\\]", lambda m: f"%{ord(m[0]):02X}", clean(s.source))
        rows.append(f"| **{_markdown(_status(say, s, today))}**<br>{_markdown(_date(say, s))} | {_markdown(f.provider.name)}: {_markdown(s.title)} | {where} "
                    f"| {_markdown(s.instead or '')} | [{_markdown(s.quote)}]({link}){'<br>' + _markdown(_gone(say, s)) if s.gone else ''} |")
    end = [_result(report, say, today), _read(report, providers, say, seconds, today), *([say("failed", n=say.count(args.fail_within, "day"))] if failed else []), say("honest")]
    print("\n".join(map(clean, end)))
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        table = [say("table"), "|---|---|---|---|---|", *rows, ""] if rows else []
        try:
            with open(path, "a", encoding="utf-8") as out:
                out.write("\n".join(["## NoosBridge", "", _markdown(end[0]), "", *table, *(line for text in end[1:] for line in (_markdown(text), "")), ""]))
        except OSError as e:
            raise InputError(say("no_summary", name=path, why=e.strerror)) from None


def _list(args, providers, say: Words) -> None:
    one = args.list
    if one:
        chosen = [p for p in providers if p.slug == one.lower() or p.name.lower() == one.lower()]
        if not chosen:
            near = difflib.get_close_matches(one.lower(), [p.slug for p in providers], 1)
            raise InputError(say("no_provider", name=one, hint=say("did_you_mean", name=near[0]) if near else "", all=", ".join(p.slug for p in providers)))
        providers = chosen
    entries = sorted(((p, s) for p in providers for s in p.sunsets), key=lambda e: (e[1].day, e[0].slug, e[1].id))
    if args.format == "json":
        return _json({"version": 1, "today": args.today.isoformat(), "record": _record(providers), "sunsets": [{**_facts(p, s, args.today), "find": asdict(s.find)} for p, s in entries]})
    screen, indent = Screen(_colors(args)), _label_width(say)
    heading = _heading(screen, say, entries, args.today)
    for p, s in entries:
        heading(s, "" if one else p.name, "bold" if one else None)
        if one:
            names = [*s.find.tokens, *s.find.urls, *s.find.packages]
            screen.row(say("names"), screen.wrap(", ".join(names), indent) if names else [], indent)
            _details(screen, say, s, indent)
            screen.line()
    record = _record(providers)
    if not one:
        screen.line()
    screen.paragraph(f"{say.count(record['entries'], 'sunset')}, {say.count(record['providers'], 'provider')}. " + (say("age", date=record["checked"]) if entries else ""), "bold")


# --- Command ---

def add_arguments(p: argparse.ArgumentParser, lang: str) -> None:
    say = Words(lang)

    def date(value: str) -> dt.date:
        try:
            return dt.datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError:
            raise argparse.ArgumentTypeError(say("bad_date", value=clean(value))) from None

    def days(value: str) -> int:
        if not re.fullmatch(r"[0-9]{1,5}", value):
            raise argparse.ArgumentTypeError(say("bad_days", value=clean(value)))
        return int(value)

    p.add_argument("dirs", type=Path, nargs="*", metavar="DIR", default=[Path(".")], help=say("help_dir"))
    p.add_argument("--fail-within", type=days, metavar="DAYS", help=say("help_fail"))
    p.add_argument("--strict", action="store_true", help=say("help_strict"))
    p.add_argument("--format", choices=("text", "json", "github"), default="text", help=say("help_format"))
    p.add_argument("--json", action="store_const", const="json", dest="format", help=say("help_json"))
    p.add_argument("--list", nargs="?", const="", metavar="PROVIDER", help=say("help_list"))
    p.add_argument("--lang", choices=("en", "vi"), default=lang, help=say("help_lang"))
    p.add_argument("--today", type=date, metavar="YYYY-MM-DD", default=dt.date.today(), help=say("help_today"))
    p.add_argument("--no-color", action="store_true", help=say("help_color"))
    p.add_argument("-h", "--help", action="help", help=say("help_help"))
    p.set_defaults(func=run)


def parser_settings(lang: str) -> dict:
    say = Words(lang)
    return {"usage": "noosbridge [DIR ...] [--fail-within DAYS] [--json] [...]", "description": f"{say('about')} {say('private')}", "add_help": False}


def register(commands, lang: str = "en") -> None:
    add_arguments(commands.add_parser("sunsets", **parser_settings(lang)), lang)


def _progress(say: Words):
    """A counter on the terminal when reading takes more than a moment. Returns (count, clear)."""
    if not sys.stderr.isatty():
        return lambda files: None, lambda: None
    last = time.monotonic() + 0.4
    shown = 0

    def count(files: int) -> None:
        nonlocal last, shown
        if files % 50 == 0 and (now := time.monotonic()) > last:
            last, text = now + 0.1, say("reading", files=say.count(files, "file"))
            shown = max(shown, len(text))
            print(f"\r{text}", end="", file=sys.stderr, flush=True)

    def clear() -> None:
        if shown:
            print("\r" + " " * shown + "\r", end="", file=sys.stderr, flush=True)
    return count, clear


def run(args) -> int:
    say, providers = Words(args.lang), registry.load_all()
    if args.list is not None:
        _list(args, providers, say)
        return 0
    for d in args.dirs:
        if not d.is_dir():
            raise InputError(say("no_folder", name=d))
    if args.strict and args.fail_within is None:
        raise InputError(say("strict_alone"))
    started = time.perf_counter()
    count, clear = _progress(say)
    try:
        report = search(args.dirs, providers, count)
    finally:
        clear()
    seconds = time.perf_counter() - started
    failed = args.fail_within is not None and any(_counts(f, args, args.fail_within) for f in report.findings)
    if args.format == "json":
        _json({"version": 1, "today": args.today.isoformat(), "files": report.files, "failed": failed, "record": _record(providers),
               "findings": [{**_facts(f.provider, f.sunset, args.today), "places": [{"file": p.file, "line": p.line, "name": p.name, "in": p.where} for p in f.places]} for f in report.findings],
               "skipped": {k: report.skipped.get(k, []) for k in ("folders", "large", "links", "unreadable", "binary")}})
    else:
        (_github if args.format == "github" else _text)(report, providers, say, args, seconds, failed)
    return int(failed)
