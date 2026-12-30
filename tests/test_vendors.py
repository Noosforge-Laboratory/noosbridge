import datetime as dt
import re
from pathlib import Path

import pytest
import yaml

from noosbridge import names, vendors

FOLDER = Path(vendors.__file__).parent / "data/vendors"
FILES = sorted(FOLDER.glob("*.yaml"))
ALL = [vendors.parse(f.stem, f.read_text("utf-8")) for f in FILES]
# Tên miền API được phép thuộc nhiều nhà cung cấp, vì tài liệu của họ ghi như vậy.
SHARED_HOSTS = {"partner-api.grab.com"}

each = pytest.mark.parametrize("vendor", ALL, ids=lambda v: v.slug)


def test_directory_loads_every_file():
    assert not [p.name for p in FOLDER.iterdir() if p.suffix != ".yaml"]
    assert [v.slug for v in vendors.load_all()] == [f.stem for f in FILES]


@pytest.mark.parametrize("kind", vendors.KINDS)
def test_each_name_belongs_to_one_vendor(kind):
    owner = {}
    for vendor in ALL:
        if kind in vendor.kinds:
            for name in (vendor.name, *vendor.aliases):
                first = owner.setdefault(names.normalise(name), vendor.slug)
                assert first == vendor.slug, f'"{name}" thuộc cả {first} và {vendor.slug}'


@each
def test_names_are_usable(vendor):
    keys = [names.normalise(n) for n in (vendor.name, *vendor.aliases)]
    assert len(set(keys)) == len(keys), "có tên trùng sau khi bỏ dấu, khoảng trắng, dấu câu"
    for name in (vendor.name, *vendor.aliases):
        # Nếu ô bị tách, hoặc bị coi là để trống, thì tên này không bao giờ khớp.
        assert names.split_cell(name) == [name]


@pytest.mark.parametrize("file", FILES, ids=lambda f: f.stem)
def test_yaml_did_not_turn_names_into_other_types(file):
    raw = yaml.safe_load(file.read_text("utf-8"))  # ví dụ: no -> False, 247 -> số
    for value in [raw["name"], *(raw.get("aliases") or []), *(raw.get("api_hosts") or [])]:
        assert isinstance(value, str), f"{value!r} cần đặt trong ngoặc kép"


@each
def test_slug(vendor):
    assert re.fullmatch(r"[a-z0-9-]+", vendor.slug)


@each
def test_api_hosts_are_bare_host_names(vendor):
    for host in vendor.api_hosts:
        assert re.fullmatch(r"([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}", host), host


def test_api_host_belongs_to_one_vendor():
    hosts = [h for v in ALL for h in v.api_hosts]
    assert {h for h in hosts if hosts.count(h) > 1} <= SHARED_HOSTS


@each
def test_links_have_a_checked_date(vendor):
    if vendor.homepage or vendor.docs or vendor.api_hosts or vendor.watch:
        assert type(vendor.checked) is dt.date


def test_watched_pages_are_listed_once():
    urls = [p.url for v in ALL for p in v.watch]
    assert len(urls) == len(set(urls))


@pytest.mark.parametrize("kind, text", [
    ("carrier", "nhanh"),        # Nhanh.vn hay Giao Hàng Nhanh
    ("carrier", "EMS"),          # EMS Việt Nam hay dịch vụ EMS của VNPost
    ("carrier", "DHL"),          # DHL Express hay DHL eCommerce
    ("carrier", "Viettel"),
    ("carrier", "Goship"),       # đơn đi qua nhiều hãng, chưa rõ hãng nào
    ("carrier", "SuperAI"),
    ("platform", "MISA"),        # MISA có nhiều phần mềm
    ("invoice", "e-invoice"),    # cách gọi chung
    ("invoice", "e-hóa đơn"),
    ("invoice", "hóa đơn điện tử"),
])
def test_ambiguous_names_stay_unknown(kind, text):
    assert names.Directory(kind, {}, []).lookup(text) is None


@pytest.mark.parametrize("kind, text, expected", [
    ("carrier", "GHN", "Giao Hàng Nhanh"),
    ("carrier", "Xanh SM", "Green SM Express"),
    ("platform", "Bizweb", "Sapo"),
    ("payment", "AirPay", "ShopeePay"),
    ("payment", "ViettelPay", "Viettel Money"),
    ("invoice", "Viettel", "Viettel SInvoice"),
    ("invoice", "M-Invoice", "M-Invoice"),
    ("invoice", "meInvoice", "MISA meInvoice"),
])
def test_common_and_former_names(kind, text, expected):
    assert names.Directory(kind, {}, []).lookup(text) == expected
