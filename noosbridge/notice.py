"""Đọc và kiểm tra tệp thông báo (YAML)."""
import datetime as dt
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import InputError
from .names import split_cell

KEYS = {"id", "title", "provider", "announced", "deadline", "source", "match", "actions", "names", "note", "draft", "quotes"}


class _Loader(yaml.SafeLoader):
    """YAML giữ nguyên chữ người dùng gõ: 2.10 không thành 2.1, và mục trùng là lỗi thay vì mất mục đầu."""

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):  # vài dòng *a lồng nhau có thể phình ra hàng tỉ mục
            raise InputError("Tệp thông báo không được dùng tham chiếu YAML (dấu & và *). Giá trị bắt đầu bằng * hãy đặt trong ngoặc kép.")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        keys = [str(self.construct_object(k, deep=True)) for k, _ in node.value]
        if repeated := [k for k, n in Counter(keys).items() if n > 1]:
            raise InputError(f"Tệp thông báo ghi mục {repeated[0]} hai lần. Nhiều giá trị thì viết dạng [A, B].")
        return super().construct_mapping(node, deep)


_KEEP = ("tag:yaml.org,2002:null", "tag:yaml.org,2002:merge")
_Loader.yaml_implicit_resolvers = {
    first: kept for first, pairs in yaml.SafeLoader.yaml_implicit_resolvers.items() if (kept := [p for p in pairs if p[0] in _KEEP])
}


@dataclass
class Notice:
    id: str
    title: str
    provider: str
    match: dict[str, list[str]]
    actions: list[str]
    names: dict[str, dict[str, list[str]]]
    announced: dt.date | None = None
    deadline: dt.date | None = None
    source: str | None = None
    note: str | None = None
    draft: bool = False  # trợ lý AI soạn, chưa có người xác nhận
    quotes: dict[str, str] = field(default_factory=dict)  # mục -> câu trong thông báo gốc, ví dụ match.api_version


def _text(value, key: str) -> str:
    if isinstance(value, (dict, list)) or value is None or not str(value).strip():
        raise InputError(f"Tệp thông báo: mục {key} phải là chữ, không để trống.")
    return str(value).strip()


def _list(value, key: str) -> list[str]:
    items = value if isinstance(value, list) else [value]
    if not items:
        raise InputError(f"Tệp thông báo: mục {key} đang trống.")
    return [_text(v, key) for v in items]


def _date(value, key: str) -> dt.date | None:
    if value is None:
        return None
    try:
        return dt.datetime.strptime(str(value).strip(), "%Y-%m-%d").date()
    except ValueError:
        raise InputError(f'Tệp thông báo: {key} "{value}" sai dạng. Hãy viết năm-tháng-ngày, ví dụ 2027-01-31.') from None


def load(path: Path) -> Notice:
    try:
        return parse(path.read_text("utf-8-sig"), path.stem)
    except OSError as e:
        raise InputError(f"Không đọc được tệp thông báo {path}: {e.strerror}.") from None
    except UnicodeDecodeError:
        raise InputError("Tệp thông báo không phải UTF-8.") from None


def parse(text: str, default_id: str = "thong-bao", allow_draft: bool = False) -> Notice:
    """allow_draft: chỉ dùng để mở bản nháp cho người xem và sửa, không dùng để rà."""
    try:
        data = yaml.load(text, _Loader)
    except (yaml.YAMLError, ValueError, RecursionError) as e:
        raise InputError(f"Tệp thông báo không phải YAML hợp lệ: {e}") from None
    if not isinstance(data, dict):
        raise InputError("Tệp thông báo trống hoặc sai cấu trúc. Xem examples/thong-bao.yaml.")
    # Gõ nhầm "dealine" mà bỏ qua thì báo cáo sẽ mất hạn, nên mục lạ là lỗi.
    if unknown := [str(k) for k in data if k not in KEYS]:
        raise InputError(f"Tệp thông báo có mục lạ: {', '.join(unknown)}. Các mục dùng được: {', '.join(sorted(KEYS))}.")
    draft = "draft" in data and str(data["draft"]).strip().casefold() not in ("false", "no")
    if draft and not allow_draft:
        raise InputError("Đây là bản nháp, chưa có người xác nhận. Hãy so từng mục với thông báo gốc, nhất là match, rồi xoá dòng draft. "
                         "Hoặc mở tệp này trong noosbridge serve để xác nhận.")
    missing = [k for k in ("title", "provider", "match", "actions") if data.get(k) is None]
    if missing and not draft:
        raise InputError(f"Tệp thông báo thiếu mục: {', '.join(missing)}.")
    data |= {k: {"match": {}, "actions": []}.get(k, "") for k in missing}
    if not isinstance(data["match"], dict) or not (data["match"] or draft):
        raise InputError("Mục match phải có ít nhất một điều kiện, ví dụ carrier: SuperShip.")
    names = data.get("names") or {}
    if not isinstance(names, dict) or not all(isinstance(v, dict) for v in names.values()):
        raise InputError("Mục names phải có dạng: cột -> tên chuẩn -> danh sách cách viết khác.")
    quotes = data.get("quotes") or {}
    if not isinstance(quotes, dict):
        raise InputError("Mục quotes phải có dạng: tên mục -> câu trích.")
    source = None if data.get("source") is None else _text(data["source"], "source")
    title = "" if "title" in missing else _text(data["title"], "title")
    return Notice(
        id=re.sub(r"[^\w-]+", "-", _text(data.get("id") or default_id, "id")).strip("-") or "thong-bao",
        title=title,
        provider="" if "provider" in missing else _text(data["provider"], "provider"),
        match={str(k): [t for v in _list(v, f"match.{k}") for t in split_cell(v) or [v]] for k, v in data["match"].items()},
        actions=[] if "actions" in missing else _list(data["actions"], "actions"),
        names={
            str(f): {str(c): _list(a, f"names.{f}.{c}") if a else [] for c, a in group.items()}
            for f, group in names.items()
        },
        announced=_date(data.get("announced"), "announced"),
        deadline=_date(data.get("deadline"), "deadline"),
        source=source,
        note=None if data.get("note") is None else _text(data["note"], "note"),
        draft=draft,
        quotes={str(k): _text(v, f"quotes.{k}") for k, v in quotes.items()},
    )
