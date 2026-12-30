"""Quy tắc kết luận. Mỗi điều kiện có ba kết quả: khớp (True), không khớp (False), chưa rõ (None).

- Mọi điều kiện đều khớp: bị ảnh hưởng.
- Có ít nhất một điều kiện chắc chắn không khớp: không ảnh hưởng.
- Còn lại: thiếu dữ liệu.
Một khách có nhiều dòng thì lấy kết quả nặng nhất, theo thứ tự: ảnh hưởng, thiếu dữ liệu, không ảnh hưởng.
"""
from collections import Counter
from dataclasses import dataclass, field

from .customers import Customers, Row, key, label
from .names import Directory, normalise, split_cell
from .notice import Notice
from .vendors import KINDS

AFFECTED, UNKNOWN, CLEAR = "bị ảnh hưởng", "thiếu dữ liệu", "không ảnh hưởng"
SEVERITY = [AFFECTED, UNKNOWN, CLEAR]
ACTIVE = {"active", "on", "true", "1", "yes", "dangdung", "danghoatdong", "hoatdong", "bat", "co"}
INACTIVE = {"inactive", "off", "false", "0", "no", "ngung", "dangung", "ngunghoatdong", "ngungdung", "tat", "datat", "dahuy", "khong"}


@dataclass
class Result:
    customer: str
    verdict: str
    reasons: list[str]
    lines: list[int]


@dataclass
class Review:
    results: list[Result]
    warnings: list[str]
    strange: Counter = field(default_factory=Counter)  # (cột, tên lạ) -> số dòng
    file: str | None = None  # tên tệp khách, để biết báo cáo rà danh sách nào

    def group(self, verdict: str) -> list[Result]:
        return [r for r in self.results if r.verdict == verdict]


def _condition(name: str, cell: str, directory: Directory, strange: Counter) -> tuple[bool | None, str]:
    parts = split_cell(cell)
    if not parts:
        return None, f"{label(name)} để trống" if not cell else f'{label(name)} ghi "{cell}", chưa rõ là tên nào'
    known = {p: directory.lookup(p) for p in parts}
    hits = [c for c in known.values() if c in directory.targets]
    if hits:
        return True, f"{label(name)} là {hits[0]}"
    unknown = [p for p, c in known.items() if c is None]
    if near := [c for c in known.values() if c in directory.related]:
        return None, f'{label(name)} là {near[0]}, chưa rõ có phải "{directory.related[near[0]]}" trong thông báo không'
    if not unknown:
        return False, f"{label(name)} là {', '.join(dict.fromkeys(known.values()))}"
    for p in unknown:
        strange[(name, p)] += 1
    if target := directory.resembles_target(unknown[0]):
        return None, f'{label(name)} ghi "{unknown[0]}", gần giống {target} nhưng không khớp hẳn'
    return None, f'{label(name)} ghi "{unknown[0]}", tên này chưa có trong danh bạ'


def _misplaced(row: Row, name: str, directory: Directory) -> str | None:
    """Tên trong thông báo nằm ở cột khác: cột thứ hai cùng loại, hoặc dòng bị lệch vì dấu phẩy."""
    if name not in KINDS:
        return None
    cells = row.others | ({label("status"): row.values["status"]} if "status" in row.values else {})
    for header, cell in cells.items():
        for part in split_cell(cell):
            if directory.lookup(part) in directory.targets:
                return f'{label(name)} không khớp, nhưng cột "{header}" lại ghi {directory.lookup(part)}'
    return None


def _row(row: Row, directories: dict[str, Directory], has_status: bool, strange: Counter) -> tuple[str, str]:
    if row.broken:
        return UNKNOWN, "Dòng có nhiều ô hơn tiêu đề, có thể ô chứa dấu phẩy chưa đặt trong ngoặc kép"
    checks = []
    for n, d in directories.items():
        state, text = _condition(n, row.values[n], d, strange)
        if state is False and (found := _misplaced(row, n, d)):
            state, text = None, found
        checks.append((state, text))
    if has_status:
        status = normalise(row.values["status"])
        state = True if status in ACTIVE else False if status in INACTIVE else None
        said = f'ghi "{row.values["status"]}"' if status else "để trống"
        checks.append((state, {True: "Đang dùng", False: "Kết nối đã ngừng dùng",
                               None: f"Trạng thái {said}, chưa rõ còn dùng không"}[state]))
    if no := [text for state, text in checks if state is False]:
        return CLEAR, "; ".join(no)
    if unsure := [text for state, text in checks if state is None]:
        return UNKNOWN, "; ".join(unsure)
    several = [n for n in directories if len(split_cell(row.values[n])) > 1]
    if len(several) > 1:
        return UNKNOWN, f"Một dòng ghi nhiều giá trị ở {' và '.join(label(n) for n in several)}, chưa rõ cặp nào đi với nhau. Hãy tách mỗi kết nối một dòng"
    return AFFECTED, "; ".join(text for _, text in checks)


def review(notice: Notice, customers: Customers) -> Review:
    directories = {f: Directory(f, notice.names.get(f, {}), targets) for f, targets in notice.match.items()}
    strange: Counter = Counter()
    warnings = list(customers.warnings)
    for f, d in directories.items():
        if f in KINDS and d.new:
            warnings.append(f"Thông báo ghi {', '.join(d.new.values())}, tên này chưa có trong danh bạ. Chỉ khớp khi tệp khách ghi đúng như vậy.")
    above = None  # mã khách gần nhất phía trên
    grouped: dict[str, list[tuple[Row, str, str]]] = {}
    for row in customers.rows:
        verdict, reason = _row(row, directories, customers.has_status, strange)
        if not row.customer:
            warnings.append(f"Dòng {row.line} thiếu mã khách.")
            if above and verdict != CLEAR:  # ô mã khách bị gộp trong Excel thì chỉ dòng đầu còn mã
                grouped[above].append((row, UNKNOWN, f"Dòng {row.line} phía dưới thiếu mã khách, có thể cũng là của khách này: {reason}"))
            if verdict == AFFECTED:  # khớp thông báo nhưng không biết là ai
                verdict, reason = UNKNOWN, f"Thiếu mã khách, trong khi {reason}"
        above = key(row.customer) or above
        grouped.setdefault(key(row.customer) or f"\0{row.line}", []).append((row, verdict, reason))
    results = []
    for rows in grouped.values():
        worst = min((v for _, v, _ in rows), key=SEVERITY.index)
        spellings = list(dict.fromkeys(r.customer for r, _, _ in rows))
        if len(spellings) > 1:
            warnings.append(f"Các mã {', '.join(spellings)} được coi là một khách.")
        deciding = [(r, reason) for r, v, reason in rows if v == worst]
        results.append(Result(
            customer=spellings[0] or f"(dòng {rows[0][0].line}, thiếu mã)",
            verdict=worst,
            reasons=list(dict.fromkeys(reason for _, reason in deciding)),
            lines=[r.line for r, _ in deciding],
        ))
    return Review(results, warnings, strange)
