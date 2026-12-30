import json
import os
import time
from pathlib import Path

import pytest

from noosbridge import InputError, scan, vendors
from noosbridge.cli import main
from noosbridge.openapi import compare, parse
from noosbridge.scan import MATCH, MAYBE
from noosbridge.vendors import Vendor

SAMPLES = Path(__file__).parent.parent / "examples/openapi"
DIRECTORY = (
    Vendor("mau", "Hãng Mẫu", ("carrier",), api_hosts=("api.x.vn",)),
    Vendor("shop", "Sàn Mẫu", ("platform",), api_hosts=("*.shop.vn",)),
    Vendor("chung-1", "Chung Một", ("carrier",), api_hosts=("api.chung.vn",)),
    Vendor("chung-2", "Chung Hai", ("platform",), api_hosts=("api.chung.vn",)),
    Vendor("trong", "Chưa Có Host", ("carrier",)),
)


def spec(paths, server="https://api.x.vn/v1"):
    text = json.dumps({"openapi": "3.0.0", "info": {"title": "API Mẫu"}, "servers": [{"url": server}] if server else [],
                       "paths": {p: {"get": {"responses": {}}} for p in paths}})
    return parse(text, "a.json")


@pytest.fixture
def changes(tmp_path):
    """Tệp thay đổi trong đó mọi đường dẫn đưa vào đều bị bỏ."""
    def make(*removed, server="https://api.x.vn/v1", new_server=None):
        path = tmp_path / "td.json"
        path.write_text(json.dumps(compare(spec(["/con", *removed], server), spec(["/con"], new_server or server))), "utf-8")
        return scan.load_changes(path)
    return make


def find(text, changed=None, file="a.py", **options):
    targets, owner = scan.plan(DIRECTORY, changes=changed, **options)
    return scan.Scanner(targets, changed, owner).text(text, file)


def hits(*args, **options):
    return [(u.host, u.path, u.match) for u in find(*args, **options)]


@pytest.mark.parametrize("text, host, path", [
    ('get("https://api.x.vn/v1/orders?token=BIMAT")', "api.x.vn", "/v1/orders"),
    ("API.X.VN", "api.x.vn", None),
    ("url: https://api.x.vn:8443/v1/a#b", "api.x.vn", "/v1/a"),
    ("https://user:BIMAT@api.x.vn/v1", "api.x.vn", "/v1"),
    (r'"https:\/\/api.x.vn\/v1\/a"', "api.x.vn", "/v1/a"),
    ("callback=https%3A%2F%2Fapi.x.vn%2Fv1", "api.x.vn", None),
    ("Xem https://api.x.vn/v1/a.", "api.x.vn", "/v1/a"),
    ("https://cua-hang.shop.vn/admin", "*.shop.vn", "/admin"),
    ("`https://${shop}.shop.vn/admin`", "*.shop.vn", "/admin"),
])
def test_hosts(text, host, path):
    assert [(u.host, u.path) for u in find(text)] == [(host, path)]


@pytest.mark.parametrize("text", [
    "https://myapi.x.vn", "https://my-api.x.vn", "https://a.api.x.vn", "https://api.x.vn.evil.com/v1", "https://api.x.vn-evil.com",
    "https://api.x.vn@evil.com", "https://api.x.vn:pass@evil.com", "https://apixxxvn", "ho-tro@api.x.vn", "https://shop.vn", "https://myshop.vn", "api.x.vnſ",
])
def test_host_boundaries(text):
    assert find(text) == []


@pytest.mark.parametrize("raw, path", [
    ("/orders/${order.id}/items", "/orders/{}/items"),
    ("/orders/{order_id}", "/orders/{}"),
    ("/orders/{{ id }}", "/orders/{}"),
    ("/orders/%s/%d", "/orders/{}/{}"),
    ("/orders/$id", "/orders/{}"),
    ("/orders/{$o['id']}", "/orders/{}"),
    ("/orders/#{id}.json", "/orders/{}.json"),
    ("/orders/:id/a", "/orders/{}/a"),
    ("/orders/\\(id)", "/orders/{}"),
    ("/orders/<int:id>", "/orders/{}"),
    ("/orders<br>", "/orders"),
    ("/hook/${key('BIMAT')}", "/hook/{}"),
    ("/hook/a1B2c3D4e5F6g7H8i9J0k", "/hook/{…}"),
    ("/bot123456:AAbbCCddEEff/send", "/{…}/send"),
    ("/hook/aB3xK9mQ2pL7", "/hook/{…}"),
    ("/oauth2/v2/s3-upload/2024-01/getOrderV2List", "/oauth2/v2/s3-upload/2024-01/getOrderV2List"),
    ("/users/0901234567", "/users/{…}"),
    ("/a%3Fkey=BIMAT", "/a"),
    ("/a;s=BIMAT", "/a"),
    ("/a=BIMAT", "/a"),
])
def test_paths_are_safe_to_print(raw, path):
    assert find(f"`https://api.x.vn{raw}`")[0].path == path


def test_published_path_is_not_masked_as_a_secret(changes):
    """Che đoạn này thì lời gọi bị ảnh hưởng sẽ không được báo."""
    path = "/lay-danh-sach-don-hang-v2"
    td = changes(path, server="https://api.x.vn/cong-ket-noi-doi-tac-2024")
    assert hits(f'"https://api.x.vn/cong-ket-noi-doi-tac-2024{path}"', td) == [("api.x.vn", f"/cong-ket-noi-doi-tac-2024{path}", MATCH)]
    assert hits(f'get("{path}")', td) == [(None, path, MAYBE)]
    assert find('"https://api.x.vn/lay-danh-sach-don-hang-v3"', td)[0].path == "/{…}"


@pytest.mark.parametrize("text, expected", [
    ('"https://api.x.vn/v1/orders/42/cancel"', MATCH),
    ('f"https://api.x.vn/v1/orders/{oid}/cancel"', MATCH),
    ('"https://api.x.vn/v1/orders/abc/cancel"', MAYBE),        # chưa chắc abc là mã đơn
    ('"https://api.x.vn/{version}/orders/{oid}/cancel"', MAYBE),
    ('"https://api.x.vn/v1/orders/" + oid + "/cancel"', MAYBE),
    ('"https://api.x.vn/orders/42/cancel"', MAYBE),            # thiếu phần gốc /v1
    ('"https://api.x.vn/v1/orders/42"', None),
    ('"https://api.x.vn/v1/orders/42/cancel/all"', None),
    ('"https://api.x.vn/v1"', None),
    ('"https://api.x.vn/v1/" + path', None),
    ('"https://a.shop.vn/v1/orders/42/cancel"', None),         # cùng đường dẫn nhưng hãng khác
])
def test_changed_paths(changes, text, expected):
    assert [u.match for u in find(text, changes("/orders/{id}/cancel"))] == [expected]


@pytest.mark.parametrize("text, expected", [
    ("base + '/orders/' + id", "/orders/"),
    ("`${BASE}/orders/${id}/cancel`", "/orders/{}/cancel"),
    ("'v1/orders/{0}/cancel'", "v1/orders/{}/cancel"),
    ("CANCEL_PATH=/v1/orders/%s/cancel", "/v1/orders/{}/cancel"),
    ("'/orders/list/cancel'", None),
    ("from 'orders/api'", None),
    ("'./orders/1/cancel'", None),
    ("'https://khac.vn/v1/orders/1/cancel'", None),
    ("{'orders': 1}", None),
])
def test_paths_without_a_host(changes, text, expected):
    found = find(text, changes("/orders/{id}/cancel"))
    assert [(u.vendors, u.host, u.path, u.match) for u in found] == ([(("mau",), None, expected, MAYBE)] if expected else [])


def test_a_single_word_needs_a_slash(changes):
    assert hits("{'fee': 1}", changes("/fee")) == []
    assert hits("post('/fee')", changes("/fee")) == [(None, "/fee", MAYBE)]


def test_changed_server_marks_only_its_own_addresses(changes):
    moved = changes(server="https://api.x.vn/v1", new_server="https://api.x.vn/v2")
    text = '"https://api.x.vn/v1/a"\n"https://api.x.vn/v2/a"\n"https://api.x.vn"\n"http://api.x.vn/v1/a"\n"https://a.shop.vn/v1/a"'
    assert [u.match for u in find(text, moved)] == [MATCH, None, MAYBE, None, None]


def test_a_weaker_hit_is_kept_beside_a_stronger_one(changes):
    usage = find('"https://api.x.vn/v1/orders/" + id', changes("/orders/{id}", new_server="https://api.x.vn/v2"))[0]
    assert usage.match == MATCH and {c["rule"]: c["match"] for c in usage.changes} == {"server-changed": MATCH, "path-removed": MAYBE}


def test_spec_without_servers_is_only_a_hint_unless_the_vendor_is_named(changes):
    unknown = changes("/orders", server=None)
    text = '"https://api.x.vn/orders"'
    assert find(text, unknown)[0].match == MAYBE
    assert find(text, unknown, vendor="mau")[0].match == MATCH
    assert find('"https://api.x.vn/v1/orders"', unknown, vendor="mau")[0].match == MAYBE


def test_vendors_that_share_a_host():
    assert [(u.vendors, u.name) for u in find("https://api.chung.vn")] == [(("chung-1", "chung-2"), "Chung Một hoặc Chung Hai")]
    assert [u.vendors for u in find("https://api.chung.vn", vendor="chung-2")] == [("chung-2",)]


def test_grab_in_the_real_directory_is_reported_as_both_services():
    targets, owner = scan.plan(vendors.load_all())
    usage = scan.Scanner(targets, None, owner).text("https://partner-api.grab.com/a", "a.py")[0]
    assert usage.vendors == ("grabexpress", "grabfood") and usage.name == "GrabExpress hoặc GrabFood"


def test_hosts_outside_the_directory(changes):
    assert hits("https://api.la.vn/a") == []
    assert hits("https://api.la.vn/a", hosts=["https://API.la.vn/v1"]) == [("api.la.vn", "/a", None)]
    found = find('"https://api.la.vn/orders"', changes("/orders", server="https://api.la.vn"))[0]  # lấy từ mục servers
    assert (found.name, found.match) == ("API Mẫu", MATCH)
    with pytest.raises(InputError):
        find("", hosts=["không phải"])
    with pytest.raises(InputError, match="mau, shop"):
        find("", vendor="sai")


def test_env_files_are_marked_but_paths_are_not_printed(changes):
    text = "KEY=BIMAT\nA=https://u:BIMAT@api.x.vn/v1/orders/BIMAT1\nB=$HOST/orders/BIMAT1\nC=https://api.x.vn/BIMAT\n"
    for name in (".env", "cfg/.env.production", "prod.env"):
        found = find(text, changes("/orders/{id}"), file=name)
        assert [(u.host, u.path, u.line, u.match) for u in found] == [("api.x.vn", None, 2, MATCH), (None, None, 3, MAYBE), ("api.x.vn", None, 4, None)]
        assert "BIMAT" not in str(found)


@pytest.mark.parametrize("text, marked", [
    ('f"{BASE}/orders/{oid}"', True),
    ("'/orders/' + id", True),
    ('"https://api.x.vn/v1/orders/42"', True),
    ('"https://api.x.vn/orders/42"', True),
    ('"https://api.x.vn/v1/" + path', False),   # chỉ thấy /v1 thì chưa biết gọi gì
    ('"https://api.x.vn/v1/fees"', False),
    ('f"{BASE}/fees/{oid}"', False),
])
def test_version_written_in_the_spec_path(changes, text, marked):
    """Spec ghi /v1/orders còn mã để /v1 trong BASE_URL, hoặc ngược lại."""
    found = find(text, changes("/v1/orders/{id}", server="https://api.x.vn"))
    assert any(u.match for u in found) == marked


@pytest.mark.parametrize("route, starts", [
    ("/admin/api/2024-01/orders", [0, 2, 3]), ("/api/v2/orders/{id}", [0, 1, 2]), ("/{api_version}/orders", [0, 1]),
    ("/{delivery_id}/v1/x", [0]), ("/orders/{id}/v1/x", [0]), ("/v1", [0]),
])
def test_where_a_path_may_start(route, starts):
    assert scan._roots(scan._segments(route)) == starts


@pytest.mark.parametrize("text, path", [
    ("`${HOST}/${VER}/orders/${id}`", "/{}/orders/{}"),
    ("`${BASE}${VER}/orders/${id}`", "{}/orders/{}"),
    ('f"{BASE}/{API_VERSION}/orders/{oid}"', "/{}/orders/{}"),
    ("`https://${HOST}/v1/orders/${id}`", "/v1/orders/{}"),
    ("`${SCHEME}://${HOST}:${PORT}/v1/orders/${id}`", "/v1/orders/{}"),
    ("url: https://${HOST}/v1/orders/1", "/v1/orders/1"),
    ("ORDERS_URL=$BASE/orders/1", "/orders/1"),
    ("curl $BASE_URL/orders/123", "/orders/123"),
    ("GET {{baseUrl}}/orders/123", "/orders/123"),
    ("orders-url: ${vendor.base}/orders/{id}", "/orders/{}"),
    ('fmt.Sprintf("%s/orders/%v", base, id)', "/orders/{}"),
    ("`${BASE}//orders/${id}`", "//orders/{}"),
    ("`https://khac.vn/v1/orders/${id}`", None),
    ("curl https://khac.vn/orders/123", None),
    ("`https://${shop}.khac.vn/v1/orders/${id}`", None),
    ("`//khac.vn/orders/${id}`", None),
    ("`${BASE}/users/${id}`", None),
])
def test_placeholders_before_the_path(changes, text, path):
    assert hits(text, changes("/orders/{id}")) == ([(None, path, MAYBE)] if path else [])


def test_one_host_per_shop(changes):
    changed = changes("/orders/{id}", server="https://{shop}.sapo.vn/admin")
    for host in ("cuahang-a.sapo.vn", "${shop}.sapo.vn", "{0}.sapo.vn"):
        assert hits(f'"https://{host}/admin/orders/1"', changed) == [("{shop}.sapo.vn", "/admin/orders/1", MATCH)]
    assert hits('"https://" + shop + ".sapo.vn/admin/orders/1"', changed) == [("{shop}.sapo.vn", "/admin/orders/1", MATCH)]
    for host in ("a.b.sapo.vn", "sapo.vn", "a.sapo.vn.evil.com", "asapo.vn", "a.sapo.vn@evil.com"):
        assert hits(f'"https://{host}/admin/orders/1"', changed) == []


def test_server_that_is_only_a_placeholder_says_nothing(changes):
    changed = changes("/orders", server="https://{host}/v1")
    assert changed.hosts == set() and hits("khong lien quan", changed) == []


@pytest.mark.parametrize("server, mau, shop", [
    ("https://api.x.vn/v1", MATCH, None),
    ("http://localhost:8080/v1", MAYBE, MAYBE),
    ("https://sandbox.x.vn/v1", MAYBE, None),        # cùng x.vn nên biết là hãng nào
    ("https://thu-nghiem.x.vn/v1", MAYBE, None),
    ("https://sandbox.noikhac.dev/v1", MAYBE, MAYBE),
    ("https://api.noikhac.vn/v1", None, None),       # một API thật khác, không có trong danh bạ
])
def test_which_vendor_a_spec_belongs_to(changes, server, mau, shop):
    changed = changes("/orders/{id}", server=server, new_server="https://moi.vn")
    for host, expected in (("api.x.vn", mau), ("a.shop.vn", shop)):
        assert [u.match for u in find(f'"https://{host}/v1/orders/1"', changed)] == [expected]
        assert [u.match for u in find(f'"https://{host}/v1/khac"', changed)] == [expected if expected == MATCH else None]
    targets, _ = scan.plan(DIRECTORY, changes=changed)
    assert bool(scan._warnings(targets, changed)) == ("localhost" in server or "sandbox" in server)


def test_walk_is_safe(tmp_path):
    line = b'"https://api.x.vn/a"\n'
    outside, root = tmp_path / "ngoai", tmp_path / "du-an"
    files = {"src/a.py": b"\n\n" + line, "latin.php": b"// \xe9\xff\n" + line, "utf16.cs": line.decode().encode("utf-16"), "crlf.py": b"\r\n" + line,
             "node_modules/x/i.js": line, ".git/config": line, "vendor/a.php": line, "moitruong/pyvenv.cfg": b"", "moitruong/a.py": line,
             "anh.png": b"\x89PNG\0" + line, "lon.sql": line * 150_000}
    for name, data in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    outside.mkdir()
    (outside / "b.py").write_bytes(line)
    (root / "lien-ket").symlink_to(outside)
    (root / "lien-ket.py").symlink_to(outside / "b.py")
    (root / "trong.py").symlink_to(root / "src/a.py")
    (root / "vong").symlink_to(root / "vong")
    if hasattr(os, "mkfifo"):  # Windows không có
        os.mkfifo(root / "ong")  # đọc vào là treo
    before = {p: p.lstat().st_mtime_ns for p in root.rglob("*")}
    project = scan.Scanner(scan.plan(DIRECTORY)[0]).project(root)
    assert {(u.file, u.line) for u in project.usages} == {("src/a.py", 3), ("latin.php", 2), ("utf16.cs", 1), ("crlf.py", 2)}
    assert project.skipped == {"folders": [".git", "moitruong", "node_modules", "vendor"], "large": ["lon.sql"], "binary": ["anh.png"],
                               "links": ["lien-ket", "lien-ket.py"], "unreadable": []}
    assert before == {p: p.lstat().st_mtime_ns for p in root.rglob("*")}


@pytest.mark.parametrize("text", ["%s" * 200_000, "'" + "/{" * 100_000, "${" * 100_000, "api.x.vn:" * 20_000, "'/" + "a/" * 200_000, " /a" * 100_000,
                                  "https://api.x.vn/v1/" + "{a}-" * 100_000, "'/orders/" + "a-" * 100_000, "$" + "a" * 500_000, "%(" * 200_000, "<a:" * 200_000])
def test_hostile_text_is_fast(changes, text):
    start = time.monotonic()
    find(text + " /orders", changes("/orders/{a}-{b}-{c}-{d}-{e}x"))
    assert time.monotonic() - start < 5


def test_cli_on_the_samples(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(vendors, "load_all", lambda: DIRECTORY)
    out, projects = tmp_path / "td.json", [str(SAMPLES / "ma-nguon" / k) for k in ("khach-a", "khach-b", "khach-c")]
    assert main(["openapi", str(SAMPLES / "cu.yaml"), str(SAMPLES / "moi.yaml"), "--out", str(out)]) == 0
    capsys.readouterr()
    assert main(["scan", *projects, projects[0] + "/", "--changes", str(out), "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert {p["name"]: p["counts"] for p in result["projects"]} == {
        "khach-a": {"usages": 1, MATCH: 1, MAYBE: 0}, "khach-b": {"usages": 1, MATCH: 0, MAYBE: 0}, "khach-c": {"usages": 1, MATCH: 0, MAYBE: 1}}
    assert result["vendors_without_hosts"] == ["Chưa Có Host"]
    assert main(["scan", *projects, "--changes", str(out)]) == 0
    text = capsys.readouterr().out
    assert "không chứng minh là không dùng" in text and "/orders/{}/cancel  ship.py:6" in text
    assert "requests.post" not in text and "headers" not in text


def test_repeated_paths_are_printed_once(changes, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(vendors, "load_all", lambda: DIRECTORY)
    changes("/orders/{id}")
    root = tmp_path / "du-an"
    root.mkdir()
    (root / "a.js").write_text("get(`/orders/${id}`)\n\nget(`/orders/${x}`)", "utf-8")
    (root / ".env").write_text("U=$BASE/orders/BIMAT1", "utf-8")
    assert main(["scan", str(root), "--changes", str(tmp_path / "td.json")]) == 0
    text = capsys.readouterr().out
    assert "/orders/{}  a.js:1, a.js:3\n" in text and "không in ra)  .env:1" in text and "BIMAT" not in text


def test_help_says_what_is_skipped(capsys):
    with pytest.raises(SystemExit):
        main(["scan", "--help"])
    assert 'get("orders")' in capsys.readouterr().out


def test_cli_mistakes(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(vendors, "load_all", lambda: DIRECTORY[-1:])
    assert main(["scan", str(tmp_path / "khong-co")]) == 2
    assert main(["scan", str(tmp_path)]) == 2
    assert "--host" in capsys.readouterr().err
    for bad in ("{", "[]", '{"changes": []}', '{"old": {"servers": [], "title": ""}, "changes": [1], "not_compared": []}'):
        (tmp_path / "td.json").write_text(bad, "utf-8")
        assert main(["scan", str(tmp_path), "--host", "a.vn", "--changes", str(tmp_path / "td.json")]) == 2
