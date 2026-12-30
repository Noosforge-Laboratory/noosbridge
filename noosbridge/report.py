"""Ghi kết quả ra HTML, CSV và JSON."""
import csv
import datetime as dt
import io
import re
from html import escape

from . import __version__
from .customers import label
from .notice import Notice
from .rules import AFFECTED, CLEAR, UNKNOWN, Result, Review

CSS = """
:root{color-scheme:light dark;--bg:#fbfaf7;--ink:#1d1f1e;--mute:#62665f;--line:#dcdbd3;--hot:#a8321a;--warn:#85600a}
@media(prefers-color-scheme:dark){:root{--bg:#161817;--ink:#ecebe5;--mute:#a3a79f;--line:#343835;--hot:#ff9479;--warn:#e5bd5c}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 system-ui,"Segoe UI",sans-serif}
main{max-width:60rem;margin:auto;padding:2.5rem 1.25rem 4rem}
h1{font-size:1.7rem;line-height:1.25;margin:0 0 .5rem;text-wrap:balance}
h2{font-size:1.15rem;margin:2.5rem 0 .5rem}
p{margin:.35rem 0;max-width:70ch}a{color:inherit}.mute{color:var(--mute)}
.counts{display:flex;flex-wrap:wrap;gap:.5rem 2.5rem;margin:1.75rem 0 0;padding:1rem 0;border-block:1px solid var(--line)}
.counts b{font-size:1.9rem;line-height:1.1;display:block;font-variant-numeric:tabular-nums}
.hot{color:var(--hot)}.warn{color:var(--warn)}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%}
th,td{text-align:left;vertical-align:top;padding:.5rem 1rem .5rem 0;border-bottom:1px solid var(--line);overflow-wrap:anywhere}
th{font-weight:600;color:var(--mute);font-size:.875rem;white-space:nowrap}td:first-child{font-weight:600;min-width:7rem}
td:last-child{white-space:nowrap;color:var(--mute)}
li{margin:.25rem 0}summary{cursor:pointer;font-weight:600;padding:.5rem 0}details{margin-top:2.5rem}
@media print{:root{--bg:#fff;--ink:#000;--mute:#444;--line:#bbb}main{padding:0}tr{break-inside:avoid}}
"""


def time_left(deadline: dt.date | None, today: dt.date) -> str:
    if deadline is None:
        return "Thông báo không ghi hạn"
    days = (deadline - today).days
    return "Hạn là hôm nay" if days == 0 else f"Còn {days} ngày" if days > 0 else f"Đã quá hạn {-days} ngày"


def as_dict(notice: Notice, review: Review, today: dt.date) -> dict:
    return {
        "notice": {
            "id": notice.id, "title": notice.title, "provider": notice.provider, "source": notice.source, "note": notice.note,
            "announced": notice.announced and notice.announced.isoformat(),
            "deadline": notice.deadline and notice.deadline.isoformat(),
            "time_left": time_left(notice.deadline, today),
            "match": notice.match, "actions": notice.actions,
        },
        "date": today.isoformat(), "customers_file": review.file,
        "counts": {v: len(review.group(v)) for v in (AFFECTED, UNKNOWN, CLEAR)},
        "results": [{"customer": r.customer, "verdict": r.verdict, "reasons": r.reasons, "lines": r.lines} for r in review.results],
        "unknown_names": [{"column": f, "name": n, "rows": c} for (f, n), c in review.strange.most_common()],
        "warnings": review.warnings,
    }


def _safe(cell: str) -> str:
    """Excel coi ô bắt đầu bằng các ký tự này là công thức."""
    return re.sub(r"(^|[;\t\r\n])(\s*)(?=[=+\-@])", r"\1\2'", cell)


def to_csv(notice: Notice, review: Review) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Mã khách", "Kết luận", "Lý do", "Dòng trong tệp", "Hạn", "Việc cần làm"])
    for verdict in (AFFECTED, UNKNOWN, CLEAR):
        todo = {AFFECTED: "; ".join(notice.actions), UNKNOWN: "Bổ sung dữ liệu rồi rà lại", CLEAR: ""}[verdict]
        for r in review.group(verdict):
            deadline = notice.deadline.isoformat() if notice.deadline and verdict != CLEAR else ""
            writer.writerow([_safe(c) for c in (r.customer, r.verdict, "; ".join(r.reasons), ", ".join(map(str, r.lines)), deadline, todo)])
    return out.getvalue()


def _table(results: list[Result]) -> str:
    rows = "".join(
        f"<tr><td>{escape(r.customer)}</td><td>{'<br>'.join(escape(x) for x in r.reasons)}</td><td>{', '.join(map(str, r.lines))}</td></tr>"
        for r in results)
    return f'<div class="scroll"><table><thead><tr><th>Mã khách</th><th>Lý do</th><th>Dòng</th></tr></thead><tbody>{rows}</tbody></table></div>'


def to_html(notice: Notice, review: Review, today: dt.date) -> str:
    hot, unsure, clear = (review.group(v) for v in (AFFECTED, UNKNOWN, CLEAR))
    if notice.source and notice.source.startswith(("https://", "http://")):
        source = f'Nguồn: <a href="{escape(notice.source)}" rel="noreferrer">{escape(notice.source)}</a>'
    else:
        source = f"Nguồn: {escape(notice.source)}" if notice.source else '<span class="warn">Thông báo này chưa ghi nguồn. Hãy đối chiếu bản gốc trước khi báo khách.</span>'
    facts = [f"Nhà cung cấp: {escape(notice.provider)}"]
    if notice.announced:
        facts.append(f"thông báo ngày {notice.announced:%d/%m/%Y}")
    if notice.deadline:
        facts.append(f"hạn {notice.deadline:%d/%m/%Y}")
    parts = [
        f"<h1>{escape(notice.title)}</h1><p>{', '.join(facts)}. <b>{time_left(notice.deadline, today)}.</b></p><p class=\"mute\">{source}</p>",
        f'<p class="mute">{escape(notice.note)}</p>' if notice.note else "",
        f'<div class="counts"><div class="hot"><b>{len(hot)}</b>bị ảnh hưởng</div><div class="warn"><b>{len(unsure)}</b>thiếu dữ liệu</div>'
        f"<div><b>{len(clear)}</b>không ảnh hưởng</div></div>",
        "<h2>Khách bị ảnh hưởng</h2>",
        (_table(hot) + "<h2>Việc cần làm cho từng khách</h2><ol>" + "".join(f"<li>{escape(a)}</li>" for a in notice.actions) + "</ol>")
        if hot else "<p>Không có khách nào khớp đủ điều kiện.</p>",
    ]
    if unsure:
        parts.append("<h2>Thiếu dữ liệu</h2><p>Chưa kết luận được các khách này. Hãy bổ sung rồi rà lại, đừng coi là an toàn.</p>" + _table(unsure))
    if review.strange:
        items = "".join(f"<li>{escape(label(f))}: <b>{escape(n)}</b> ({c} dòng)</li>" for (f, n), c in review.strange.most_common())
        parts.append(f"<h2>Tên chưa có trong danh bạ</h2><p>Thêm các tên này vào mục <code>names</code> của tệp thông báo để kết luận được.</p><ul>{items}</ul>")
    if review.warnings:
        parts.append("<h2>Lưu ý về tệp dữ liệu</h2><ul>" + "".join(f"<li>{escape(w)}</li>" for w in review.warnings) + "</ul>")
    if clear:
        parts.append(f"<details><summary>{len(clear)} khách không ảnh hưởng, kèm lý do</summary>{_table(clear)}</details>")
    rule = " và ".join(f"{escape(label(f))} là {escape(' hoặc '.join(t))}" for f, t in notice.match.items())
    parts.append(f'<p class="mute" style="margin-top:2.5rem">Bị ảnh hưởng khi {rule}, trên cùng một kết nối. Rà ngày {today:%d/%m/%Y} bằng NoosBridge {__version__}{f", tệp khách {escape(review.file)}" if review.file else ""}.</p>')
    return (f'<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="generator" content="NoosBridge"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{escape(notice.title)}</title><style>{CSS}</style></head><body><main>{''.join(parts)}</main></body></html>")
