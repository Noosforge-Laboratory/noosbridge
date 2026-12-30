"""Đọc CSV cấu hình khách hàng. Chỉ giữ các cột cần cho việc đối chiếu."""
import csv
import io
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from . import InputError
from .names import normalise

HEADERS = {
    "customer": ["customer", "customer id", "customer code", "mã khách", "mã khách hàng", "mã KH"],
    "platform": ["platform", "nền tảng", "kênh bán", "phần mềm bán hàng"],
    "carrier": ["carrier", "hãng vận chuyển", "đơn vị vận chuyển", "ĐVVC", "vận chuyển"],
    "payment": ["payment", "cổng thanh toán", "thanh toán"],
    "invoice": ["invoice", "hóa đơn điện tử", "nhà cung cấp hóa đơn"],
    "api_version": ["api_version", "phiên bản API"],
    "status": ["status", "trạng thái"],
}
LABELS = {
    "customer": "Mã khách", "platform": "Nền tảng", "carrier": "Hãng vận chuyển", "payment": "Cổng thanh toán",
    "invoice": "Hóa đơn điện tử", "api_version": "Phiên bản API", "status": "Trạng thái",
}
SECRET_HEADER = re.compile(r"(?:api|app|access|private|public|client|hash|checksum|encrypt\w*)key|khoa(?:api|bimat|truycap)|token|secret|passw|matkhau|^pwd$|credential")
SECRET_VALUE = re.compile(
    r"(?<![\w-])eyJ[\w-]{10,}\.[\w-]+|(?:sk|pk|rk|ghp|gho|xox[abp]|github_pat|glpat|shp(?:at|ss|ca))[-_][\w-]{12,}"
    r"|\bAIza[\w-]{30,}|\bAKIA[A-Z0-9]{12,}|\b[0-9a-fA-F]{32,}\b|^[\w+/-]{40,}={0,2}$|^(?:Basic|Bearer) \S{8,}|://[^/\s:@]+:[^/\s@]+@"
)
UUID = re.compile(r"\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b")  # có hãng dùng làm khóa, nhưng cũng là mã thường gặp
CONTACT = re.compile(r"[^@\s]+@[^@\s]+\.\w+|(?:\+?84|0)\d{9}")


@dataclass
class Row:
    line: int
    customer: str
    values: dict[str, str]
    others: dict[str, str]  # các ô không dùng tới, chỉ để dò tên bị đặt nhầm cột
    broken: bool = False


@dataclass
class Customers:
    rows: list[Row]
    has_status: bool
    warnings: list[str] = field(default_factory=list)


def key(customer: str) -> str:
    """Mã khách chỉ bỏ qua hoa thường và khoảng trắng: KH1-1 khác KH11, Hồng khác Hông."""
    return " ".join(unicodedata.normalize("NFC", customer).casefold().split())


def label(name: str) -> str:
    return LABELS.get(name, name)


def load(path: Path, fields: list[str], columns: dict[str, str] | None = None) -> Customers:
    try:
        raw = path.read_bytes()
    except OSError as e:
        raise InputError(f"Không đọc được tệp khách hàng {path}: {e.strerror}.") from None
    return parse(raw, fields, columns)


def _plain_error(message: str) -> InputError:
    """Lỗi không trích gì từ tệp khách."""
    return InputError(message, public=message)


def _decode(raw: bytes) -> str:
    if raw.startswith((b"PK\x03\x04", b"\xd0\xcf\x11\xe0")):
        raise _plain_error("Đây là tệp Excel. Trong Excel, chọn Lưu thành > CSV UTF-8 rồi chạy lại.")
    try:
        return raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
    except UnicodeDecodeError:
        raise _plain_error("Tệp khách hàng không phải UTF-8. Trong Excel, chọn Lưu thành > CSV UTF-8 rồi chạy lại.") from None


def _open(raw: bytes):
    """Trả về (tiêu đề, bộ đọc các dòng còn lại)."""
    text = _decode(raw)
    first = text.lstrip("\r\n").split("\n", 1)[0]
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=max(",;\t|", key=first.count), strict=True)
    try:
        for header in reader:
            if any(h.strip() for h in header):
                if any(SECRET_VALUE.search(h.strip()) for h in header):
                    raise InputError("Dòng đầu của tệp khách phải là tiêu đề cột, nhưng có ô giống khóa hoặc mật khẩu. Hãy thêm dòng tiêu đề và xoá cột đó.",
                                     public="Dòng đầu của tệp khách không phải tiêu đề cột, và có ô giống khóa hoặc mật khẩu.")
                return [h.strip() for h in header], reader
    except csv.Error as e:
        raise InputError(f"Tệp CSV hỏng ở dòng {reader.line_num}: {e}.") from None
    raise _plain_error("Tệp khách hàng trống.")


def recognised(header: list[str], name: str) -> list[int]:
    """Vị trí các cột có tiêu đề quen thuộc của mục này."""
    wanted = {normalise(h) for h in HEADERS.get(name, [name])}
    return [i for i, h in enumerate(header) if normalise(h) in wanted]


def looks_like_a_list(lines: list[str]) -> bool:
    """Đoán xem các dòng chữ này có phải danh sách khách không. Danh sách không có dòng tiêu đề thì không nhận ra được."""
    known = {normalise(h): name for name, titles in HEADERS.items() for h in titles} | {"khachhang": "customer", "tenkhach": "customer", "tenkhachhang": "customer"}
    codes = {normalise(h) for h in HEADERS["customer"]}
    for i, line in enumerate(lines):
        # Bỏ ô có dấu của mã lệnh, để ["customer", "status"] trong mã nguồn không bị coi là dòng tiêu đề.
        cells = [normalise(c) for c in re.split(r"[,;|\t]", line) if c.strip() and not re.search(r"[\[\](){}=<>:']", c)]
        kinds = {known[c] for c in cells if c in known}
        if len(kinds) > 2 or "customer" in kinds and (len(kinds) > 1 or i < 5 and codes & set(cells) and (len(cells) > 1 or i == 0)):
            return True
    return False


def headers(raw: bytes) -> list[str]:
    return [h for h in _open(raw)[0] if h]


def parse(raw: bytes, fields: list[str], columns: dict[str, str] | None = None) -> Customers:
    """fields: các cột mà thông báo cần. columns: cột -> tiêu đề thật, khi tiêu đề không theo mẫu."""
    header, reader = _open(raw)
    for h in header:
        if SECRET_HEADER.search(normalise(h)):
            raise InputError(f'Cột "{h}" có vẻ chứa khóa hoặc mật khẩu. NoosBridge không cần cột này, hãy xoá rồi chạy lại.',
                             public="Tệp khách có cột giống khóa hoặc mật khẩu. Người dùng cần tự xoá cột đó.")

    index: dict[str, int] = {}
    for name in dict.fromkeys(["customer", *fields, "status"]):
        if columns and name in columns:
            found = [i for i, h in enumerate(header) if normalise(h) == normalise(columns[name])]
        else:
            found = recognised(header, name)
        if len(found) > 1:
            raise InputError(f"Có {len(found)} cột cùng là {label(name)}: {', '.join(header[i] for i in found)}. "
                             f'Hãy chọn một cột bằng --column {name}="Tiêu đề", sau khi đổi tên cột trùng nếu cần.',
                             public=f"Tệp khách có {len(found)} cột cùng là {label(name)}. Hỏi người dùng dùng cột nào.")
        if found:
            index[name] = found[0]
        elif name != "status" or (columns and name in columns):
            raise InputError(f"Tệp khách hàng thiếu cột {label(name)}. Các cột đang có: {', '.join(h for h in header if h)}. "
                             f'Nếu cột có tên khác, thêm --column {name}="Tiêu đề trong tệp".',
                             public=f"Tệp khách thiếu cột {label(name)}. Hỏi người dùng tiêu đề của cột này trong tệp.")

    # Chọn nhầm cột có thể biến khách bị ảnh hưởng thành không ảnh hưởng, nên báo cáo phải ghi rõ.
    warnings = [f'Cột {label(name)} lấy từ "{header[index[name]]}" theo lựa chọn khi chạy.' for name in columns or {} if name in index and index[name] not in recognised(header, name)]
    ignored = [h for i, h in enumerate(header) if h and i not in index.values()]
    if ignored:
        warnings.append(f"Các cột không dùng tới và không đưa vào báo cáo: {', '.join(ignored)}.")
    width = max(i for i, h in enumerate(header) if h) + 1
    rows: list[Row] = []
    seen: dict[tuple, int] = {}
    try:
        for cells in reader:
            line = reader.line_num
            cells = [c.strip() for c in cells]
            if not any(cells):
                continue
            for i, cell in enumerate(cells):
                if i != index["customer"] and (SECRET_VALUE.search(cell) or i in index.values() and UUID.search(cell)):
                    where = header[i] if i < len(header) and header[i] else f"thứ {i + 1}"
                    raise InputError(f"Dòng {line}, cột {where} có vẻ chứa khóa hoặc mật khẩu. Hãy xoá rồi chạy lại.",
                                     public=f"Dòng {line} của tệp khách có ô giống khóa hoặc mật khẩu. Người dùng cần tự xoá.")
            values = {n: cells[i] if i < len(cells) else "" for n, i in index.items()}
            customer = values.pop("customer")
            broken = any(cells[width:])
            others = {h: cells[i] for i, h in enumerate(header) if h and i not in index.values() and i < len(cells) and cells[i]}
            if customer and tuple(cells) in seen:
                warnings.append(f"Dòng {line} trùng hoàn toàn dòng {seen[tuple(cells)]} (khách {customer}), chỉ tính một lần.")
                continue
            seen[tuple(cells)] = line
            rows.append(Row(line, customer, values, others, broken))
    except csv.Error as e:
        raise InputError(f"Tệp CSV hỏng ở dòng {reader.line_num}: {e}.") from None
    if not rows:
        raise _plain_error("Tệp khách hàng chỉ có dòng tiêu đề, chưa có khách nào.")
    if any(CONTACT.fullmatch(r.customer) for r in rows):
        warnings.append("Cột mã khách có giá trị giống email hoặc số điện thoại. Nên thay bằng mã nội bộ trước khi gửi báo cáo cho người khác.")
    return Customers(rows, "status" in index, warnings)
