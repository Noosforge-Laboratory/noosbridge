"""Bản nháp thông báo do trợ lý AI soạn.

AI được phép đọc nhầm, nên chương trình không tin giá trị nào thiếu bằng chứng: mỗi mục phải kèm một câu trích nguyên văn,
câu đó phải có thật trong nguồn, và ngày hay tên phải nằm ngay trong câu. Không đạt thì để trống mục đó.
Bản nháp luôn mang dòng draft, nên không dùng để rà được cho tới khi có người xác nhận.
"""
import datetime as dt
import email
import email.policy
import functools
import html
import itertools
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import InputError, vendors, watch
from .customers import label
from .names import normalise, slug

FILES = (".txt", ".md", ".html", ".htm", ".eml")
MIN_QUOTE = 12  # câu ngắn hơn, như "V2", thì chỗ nào cũng có: phải là trọn một dòng của nguồn
MAX_VALUE, MAX_QUOTE = 500, 2000
WRAP = " ⏎ "  # chỗ xuống dòng trong câu trích, để người xác nhận thấy hai dòng đã bị ghép lại
COMMON = {"nhanh", "best", "ninja"}  # tên gọi tắt trùng với từ thường gặp, nên phải thấy tên đầy đủ
STRUCK = re.compile(r"~~.*?(?:~~|\Z)")
VIETNAMESE = re.compile("[ăđơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]")


@dataclass
class Claim:
    """Một mục của bản nháp. quote: câu chép nguyên văn từ nguồn."""
    value: str
    quote: str


@dataclass
class Condition:
    """Khách bị ảnh hưởng khi cột này có một trong các giá trị. quote phải chứa mọi giá trị."""
    column: str
    values: list[str]
    quote: str


@dataclass
class Source:
    name: str
    lines: list[str]
    url: str | None = None
    wrapped: bool = False  # email, tệp chữ: một câu có thể bị ngắt thành nhiều dòng. Trên trang web, hai dòng là hai mục khác nhau

    def __post_init__(self):
        self.text = "\n".join(map(_flat, self.lines))
        low = self.text.lower()
        self.vietnamese = len(VIETNAMESE.findall(low)) * 20 > sum(map(str.isalpha, low)) and not re.search(r"(?<!yy[/-])mm[/-]dd", low)

    def find(self, quote: str) -> str | None:
        """Câu trích như trong nguồn. Không nhận câu bị cắt giữa một từ hay một số: "API V2" cắt từ "API V20" là sai nghĩa."""
        words, text = _flat(quote).split(), self.text
        if not words or len(quote) > MAX_QUOTE:
            return None
        found = re.finditer(("[ \n]" if self.wrapped else " ").join(map(re.escape, words)), text)
        for m in itertools.islice(found, 1000):  # quá nhiều chỗ trùng thì thôi, để một trang cố ý lặp chữ không làm treo máy chủ
            start, end = m.span()
            before, after = text[max(0, start - 2):start], text[end:end + 3]
            if re.search(r"\w[+/-]?\Z", before) or m[0][0].isdigit() and re.search(r"\d[.,]\Z", before) or re.match(r"\w|\+|[/-]\w|[.,]\d|\.x\b", after):
                continue
            whole_line = before[-1:] in ("", "\n") and after[:1] in ("", "\n")
            if (whole_line or len(m[0]) >= MIN_QUOTE) and text.count("~~", text.rfind("\n", 0, start) + 1, start) % 2 == 0:  # ~~chữ bị gạch~~
                return m[0].replace("\n", WRAP)
        return None


def _flat(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


class _ShortHeaders(type(email.policy.default)):
    """Bộ đọc địa chỉ của Python chậm theo bình phương độ dài, mà dòng From thật thì không dài."""
    def header_fetch_parse(self, name, value):
        return super().header_fetch_parse(name, value[:1000])


def read_text(path: Path, limit: int | None = None) -> tuple[str, bool]:
    """(nội dung, có phải HTML không). limit: chỉ đọc chừng này byte đầu."""
    with path.open("rb") as f:
        raw = f.read(limit)
    kind = path.suffix.lower()
    if kind == ".eml":
        try:
            message = email.message_from_bytes(raw, policy=_ShortHeaders())
            body = message.get_body(("plain", "html"))
            text = body.get_content() if body else ""
            is_html = body is not None and body.get_content_type() == "text/html"
            head = [f"{name}: {message[name]}" for name in ("From", "Date", "Subject") if message[name]]
        except (LookupError, ValueError, AttributeError, RecursionError):
            raise InputError(f"Email {path.name} hỏng hoặc dùng bảng mã lạ. Hãy chép phần chữ vào một tệp .txt.") from None
        return ("".join(f"<p>{html.escape(h)}</p>" for h in head) if is_html else "\n".join(head) + "\n") + text, is_html
    try:
        text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig", "strict" if limit is None else "replace")
    except UnicodeDecodeError:
        raise InputError(f"Tệp {path.name} không phải UTF-8.") from None
    return text, kind in (".html", ".htm")


def read_file(path: Path) -> tuple[list[str], bool]:
    """(các dòng chữ của thông báo người dùng đã lưu về máy, câu có thể bị ngắt dòng không)"""
    text, is_html = read_text(path)
    return watch.html_lines(text) if is_html else watch.lines_of(text), not is_html


@functools.cache
def _directory() -> dict[str, vendors.Vendor]:
    return {normalise(s): v for v in vendors.load_all() for s in (v.name, *v.aliases)}


def _letters(name: str) -> str:
    """Bỏ dấu cách và hoa thường nhưng giữ dấu tiếng Việt: "nhật tin" khác "Nhất Tín"."""
    return "".join(c for c in unicodedata.normalize("NFC", name).casefold() if c.isalnum())


@functools.cache
def _spellings() -> tuple[set[str], set[str]]:
    """(cách viết có dấu của mọi tên, tên gọi tắt chưa đủ để biết là nhà cung cấp nào: MISA, Viettel, VNPT, Grab)"""
    every = vendors.load_all()
    vague = {normalise(a) for v in every for a in v.aliases if any(w is not v and normalise(w.name).startswith(normalise(a)) for w in every)}
    return {_letters(s) for v in every for s in (v.name, *v.aliases)}, vague | COMMON


def _named(quote: str) -> set[str]:
    """Mã các nhà cung cấp được nhắc. Lấy tên dài nhất: "MISA eShop" không phải là nhắc MISA meInvoice, "Zalo Pay" không phải Zalo."""
    accented, vague = _spellings()
    words = list(re.finditer(r"[^\W_]+(?:[.&][^\W_]+)*", quote))
    found, i = set(), 0
    while i < len(words):
        step = 1
        for n in range(min(6, len(words) - i), 0, -1):
            group = words[i:i + n]
            text = quote[group[0].start():group[-1].end()]
            name = normalise(text)
            if (name in _directory() and (text.isascii() or _letters(text) in accented)
                    and all(re.fullmatch(r"\s+|-|\s*&\s*", quote[x.end():y.start()]) for x, y in itertools.pairwise(group))):
                vendor = _directory()[name]
                # Tên nhiều chữ phải viết hoa: "thống nhất tín hiệu" và "giao hàng nhanh" cũng là chữ thường ngày. "ví MoMo" thì đã có sẵn MoMo.
                clear = (n == 1 or all(re.search(r"\d", w) or w != w.lower() for w in text.split() if w != "&")
                         or any(_directory().get(one) is vendor and one not in vague for one in (normalise(w[0]) for w in group)))
                if name not in vague and clear:
                    found.add(vendor.slug)
                step = n
                break
        i += step
    return found


def _mentions(value: str, quote: str) -> bool:
    """Câu trích có nhắc đúng giá trị này không. V2 không phải V20, V2.1, V2.x hay V2+. Chữ bị gạch thì không tính."""
    quote = STRUCK.sub(" ", _flat(quote))
    if vendor := _directory().get(normalise(value)):
        return vendor.slug in _named(quote)
    before = r"(?<![^\W_])" + (r"(?<!\d[.,-])" if value.strip()[:1].isdigit() else "")
    return bool(re.search(before + r"\s+".join(map(re.escape, _flat(value).split())) + r"(?![^\W_]|\+|[.,]\d|\.x\b|-\w)", quote, re.IGNORECASE))


def _dates(source: Source, quote: str) -> set[dt.date]:
    """Các ngày ghi đủ ngày, tháng, năm trong câu trích.

    06/07/2027 là ngày 6 tháng 7 trong tiếng Việt, nhưng có thể là ngày 7 tháng 6 trong tiếng Anh. Không rõ thì bỏ.
    """
    found = [(text, day) for text, day, exact in watch.dates(STRUCK.sub(" ", _flat(quote))) if exact]
    return {day for text, day in found
            if source.vietnamese or day.day > 12 or day.day == day.month or not re.fullmatch(r"\d{1,2}[/.-]\d{1,2}[/.-]\d{4}", text)}


def build(source: Source, title: Claim, provider: Claim, match: list[Condition], actions: list[Claim],
          deadline: Claim | None, announced: Claim | None) -> tuple[dict, list[dict], list[str]]:
    """Trả về (nội dung bản nháp, các mục bị bỏ trống kèm lý do, các tên không có trong danh bạ)."""
    data: dict = {"draft": True, "title": None, "provider": None}
    quotes: dict[str, str] = {}
    left_out: list[dict] = []

    def keep(field: str, value: str, quote: str, doubt=lambda: None) -> bool:
        """doubt: lý do riêng của từng loại mục, chỉ xét khi câu trích có thật."""
        found = None
        if not any(c.isalnum() for c in value):
            reason = "không có giá trị"
        elif len(value) > MAX_VALUE or len(quote) > MAX_QUOTE:
            reason = "giá trị hoặc câu trích quá dài"
        elif not quote.strip():
            reason = "không có câu trích"
        elif not (found := source.find(quote)):
            reason = "câu trích không có nguyên văn trong nguồn, bị cắt giữa từ, hoặc quá ngắn để làm bằng chứng"
        else:
            reason = doubt()
        if reason:
            left_out.append({"field": field, "value": _flat(value)[:MAX_VALUE], "reason": reason})
        else:
            quotes[field] = found
        return not reason

    if keep("title", title.value, title.quote):
        data["title"] = _flat(title.value)
    if keep("provider", provider.value, provider.quote, lambda: None if _mentions(provider.value, provider.quote) else "câu trích không nhắc tên này"):
        data["provider"] = _flat(provider.value)
    for field, claim in (("announced", announced), ("deadline", deadline)):
        if claim is None:
            continue
        try:
            day = dt.date.fromisoformat(claim.value.strip())
        except ValueError:
            day = None
        if keep(field, claim.value, claim.quote, lambda: (
                "ngày phải viết dạng năm-tháng-ngày" if day is None
                else None if day in _dates(source, claim.quote)
                else "câu trích không ghi đủ đúng ngày, tháng, năm này, hoặc không rõ số nào là tháng")):
            data[field] = day
    if source.url:
        data["source"] = source.url

    conditions: dict[str, str | list[str]] = {}
    unlisted: list[str] = []

    def doubt_condition(column: str, values: list[str], quote: str) -> str | None:
        # Bỏ riêng một giá trị sẽ làm điều kiện hẹp lại và sót khách, nên thiếu bằng chứng cho một giá trị là bỏ cả điều kiện.
        if not column or column in conditions:
            return "cột này đã có điều kiện ở trên" if column else "chưa ghi cột"
        if missing := [v for v in values if not _mentions(v, quote)]:
            return f"câu trích không nhắc {', '.join(missing)}"
        known = {v: _directory().get(normalise(v)) for v in values if column in vendors.KINDS}
        if wrong := [v for v, vendor in known.items() if vendor and column not in vendor.kinds]:
            return f"{', '.join(wrong)} không thuộc loại {label(column)} trong danh bạ"
        unlisted.extend(v for v, vendor in known.items() if not vendor)
        return None

    for c in match:
        column, values = _flat(c.column), list(dict.fromkeys(v for v in map(_flat, c.values) if any(x.isalnum() for x in v)))
        if keep(f"match.{column}", ", ".join(values), c.quote, lambda: doubt_condition(column, values, c.quote)):
            conditions[column] = values[0] if len(values) == 1 else values
    data["match"] = conditions or None
    todo = [_flat(a.value) for i, a in enumerate(actions, 1) if keep(f"actions.{i}", a.value, a.quote)]
    data["actions"] = todo or None

    notes = [] if source.url else [f"Soạn từ tệp {source.name}."]
    if left_out:
        notes.append("Đã bỏ vì thiếu bằng chứng: " + "; ".join(
            f"{_label(x['field'])}{' là ' + x['value'] if x['value'] else ''} ({x['reason']})" for x in left_out) + ".")
    if unlisted:
        notes.append(f"Không có trong danh bạ, hãy kiểm tra cách viết: {', '.join(unlisted)}.")
    if notes:
        data["note"] = " ".join(notes)
    if quotes:
        data["quotes"] = quotes
    return data, left_out, unlisted


def _label(field: str) -> str:
    group, _, name = field.partition(".")
    return {"match": f"điều kiện {label(name)}", "actions": f"việc {name}", "title": "tiêu đề", "provider": "nhà cung cấp",
            "announced": "ngày thông báo", "deadline": "hạn"}[group]


def write(folder: Path, data: dict, today: dt.date) -> Path:
    text = (f"# Bản nháp do trợ lý AI soạn ngày {today:%d/%m/%Y}. Còn dòng draft thì chưa dùng để rà được.\n"
            "# So từng mục với câu trích ở quotes và với thông báo gốc. Dấu ⏎ là chỗ xuống dòng trong nguồn. Thừa một điều kiện trong match là có thể sót khách.\n"
            "# Đúng hết rồi thì xoá dòng draft, hoặc mở tệp này trong noosbridge serve để xác nhận.\n"
            + yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1000))
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path = watch._unused(folder / f"{slug(data['title'] or '') or 'thong-bao'}.yaml")
        with path.open("x", encoding="utf-8") as f:
            f.write(text)
    except OSError as e:
        raise InputError(f"Không ghi được bản nháp: {e.strerror}.") from None
    return path
