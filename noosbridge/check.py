"""noosbridge check: đối chiếu một thông báo với danh sách khách hàng."""
import argparse
import datetime as dt
import json
from pathlib import Path

from . import InputError, customers, notice, report, rules
from .openapi import clean


def _column(text: str) -> tuple[str, str]:
    name, sep, header = text.partition("=")
    if not sep or not name.strip() or not header.strip():
        raise argparse.ArgumentTypeError('viết theo dạng carrier="Tiêu đề trong tệp"')
    return name.strip(), header.strip()


def register(commands) -> None:
    p = commands.add_parser("check", help="rà danh sách khách theo một thông báo")
    p.add_argument("--notice", type=Path, required=True, help="tệp thông báo YAML")
    p.add_argument("--customers", type=Path, required=True, help="CSV cấu hình khách hàng")
    p.add_argument("--column", type=_column, action="append", default=[], metavar='CỘT="TIÊU ĐỀ"', help="chỉ định cột khi tiêu đề không theo mẫu")
    p.add_argument("--out", type=Path, help="thư mục kết quả (mặc định: ket-qua/<thông báo>-<ngày>)")
    p.add_argument("--json", action="store_true", help="in kết quả JSON ra màn hình, không ghi tệp")
    p.add_argument("--today", type=dt.date.fromisoformat, default=None, help="tính hạn theo ngày này (năm-tháng-ngày)")
    p.set_defaults(func=run)


def _new_folder(base: Path) -> Path:
    """Không ghi đè báo cáo cũ, vì người dùng có thể đã ghi chú vào đó."""
    folder, n = base, 1
    while folder.exists() and any(folder.iterdir()):
        n += 1
        folder = base.with_name(f"{base.name}-{n}")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def review(n: notice.Notice, path: Path, columns: dict[str, str]) -> rules.Review:
    if wrong := [c for c in columns if c not in ("customer", "status", *n.match)]:
        raise InputError(f"--column {wrong[0]}: thông báo này không dùng cột đó. Dùng được: customer, status, {', '.join(n.match)}.")
    result = rules.review(n, customers.load(path, list(n.match), columns))
    result.file = path.name
    return result


def save(base: Path, n: notice.Notice, result: rules.Review, today: dt.date) -> Path:
    try:
        folder = _new_folder(base)
        (folder / "bao-cao.html").write_text(report.to_html(n, result, today), "utf-8")
        (folder / "ket-qua.csv").write_bytes(report.to_csv(n, result).encode("utf-8-sig"))
    except OSError as e:
        raise InputError(f"Không ghi được kết quả: {e.strerror}.") from None
    return folder


def run(args) -> int:
    today = args.today or dt.date.today()
    n = notice.load(args.notice)
    result = review(n, args.customers, dict(args.column))
    if args.json:
        print(json.dumps(report.as_dict(n, result, today), ensure_ascii=False, indent=2))
        return 0
    folder = save(args.out or Path("ket-qua") / f"{n.id}-{today}", n, result, today)
    print(f"{clean(n.title)}\n{report.time_left(n.deadline, today)}.\n")
    for verdict in rules.SEVERITY:
        print(f"{len(result.group(verdict)):6}  {verdict}")
    for w in result.warnings:
        print(f"Lưu ý: {clean(w)}")
    print(f"\nBáo cáo: {(folder / 'bao-cao.html').resolve()}")
    return 0
