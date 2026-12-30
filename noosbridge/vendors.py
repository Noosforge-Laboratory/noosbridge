"""Danh bạ nhà cung cấp: mỗi tệp YAML trong data/vendors là một nhà cung cấp.

Tên không có trong danh bạ sẽ vào nhóm "thiếu dữ liệu", không bị đoán.
"""
import datetime as dt
from dataclasses import dataclass, field
from functools import cache
from importlib import resources

import yaml

# Cột trong CSV khách hàng mà tên nhà cung cấp có thể xuất hiện.
KINDS = ("platform", "carrier", "payment", "invoice")
PAGE_TYPES = ("changelog", "docs", "news", "status", "openapi")


@dataclass(frozen=True)
class Page:
    url: str
    type: str  # một trong PAGE_TYPES


@dataclass(frozen=True)
class Vendor:
    slug: str
    name: str
    kinds: tuple[str, ...]
    aliases: tuple[str, ...] = ()
    homepage: str | None = None
    docs: str | None = None
    api_hosts: tuple[str, ...] = ()   # tên miền API, dùng để quét mã nguồn
    watch: tuple[Page, ...] = ()      # trang công khai nên theo dõi
    checked: dt.date | None = None    # ngày có người mở và xác nhận các link trên
    note: str | None = None


def parse(slug: str, text: str) -> Vendor:
    data = yaml.safe_load(text)
    if unknown := set(data) - set(Vendor.__dataclass_fields__) | ({"slug"} & set(data)):
        raise ValueError(f"{slug}: mục lạ {sorted(unknown)}")
    if not data.get("name") or not data.get("kinds") or set(data["kinds"]) - set(KINDS):
        raise ValueError(f"{slug}: cần name và kinds thuộc {KINDS}")
    pages = tuple(Page(**p) for p in data.get("watch") or [])
    for url in [data.get("homepage"), data.get("docs"), *(p.url for p in pages)]:
        if url and not url.startswith("https://"):
            raise ValueError(f"{slug}: {url} phải là https")
    if bad := [p.type for p in pages if p.type not in PAGE_TYPES]:
        raise ValueError(f"{slug}: loại trang {bad} không thuộc {PAGE_TYPES}")
    lists = {k: tuple(str(v) for v in data.get(k) or ()) for k in ("kinds", "aliases", "api_hosts")}
    return Vendor(slug=slug, **{**data, **lists, "watch": pages})


@cache
def load_all() -> tuple[Vendor, ...]:
    folder = resources.files(__package__).joinpath("data/vendors")
    files = sorted((f for f in folder.iterdir() if f.name.endswith(".yaml")), key=lambda f: f.name)
    return tuple(parse(f.name.removesuffix(".yaml"), f.read_text("utf-8")) for f in files)


def names(kind: str) -> dict[str, tuple[str, ...]]:
    return {v.name: v.aliases for v in load_all() if kind in v.kinds}
