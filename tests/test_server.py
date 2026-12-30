import http.client
import json
import re
import socket
import threading
from pathlib import Path

import pytest

from noosbridge import customers, notice, report, rules, server
from noosbridge.cli import main

ROOT = Path(__file__).parent.parent
WEB = ROOT / "noosbridge/data/web"
CSV = "Mã khách,Nền tảng,Hãng vận chuyển\nA,Nhanh.vn,SuperShip\nB,Nhanh.vn,Hãng nhà\nC,Sapo,GHN\n".encode()
FORM = {
    "id": "", "title": "Thông báo thử: đổi cách tạo đơn", "provider": "SuperShip", "announced": "", "deadline": "2027-01-01",
    "source": "", "note": "", "actions": ["Đổi cấu hình", ""], "names": [],
    "match": [{"column": "platform", "values": ["Nhanh.vn"]}, {"column": "carrier", "values": ["SuperShip", ""]}],
}


@pytest.fixture(scope="module")
def web():
    s = server.Server(0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s
    s.shutdown()
    s.server_close()


def ask(s, method, path, body=b"", headers=None, drop=()):
    """Gửi như trình duyệt mở đúng trang; headers ghi đè, drop bỏ bớt."""
    host = f"127.0.0.1:{s.server_port}"
    sent = {"Host": host, "Origin": f"http://{host}", server.TOKEN_HEADER: s.token, "Content-Length": str(len(body)), **(headers or {})}
    c = http.client.HTTPConnection("127.0.0.1", s.server_port, timeout=5)
    c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
    for name, value in sent.items():
        if name not in drop:
            c.putheader(name, value)
    c.endheaders(body or None)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r, data


def post(s, name, meta, raw=b"", **kw):
    r, data = ask(s, "POST", f"/api/{name}", json.dumps(meta).encode() + b"\n" + raw, **kw)
    return r.status, json.loads(data)


def review(s, form=FORM, raw=CSV, columns=None):
    return post(s, "review", {"form": form, "columns": columns or {}}, raw)


# ---------- Chặn trang khác điều khiển ----------

def test_listens_on_this_machine_only(web):
    assert web.server_address[0] == "127.0.0.1"


@pytest.mark.parametrize("host", ["evil.example", "evil.example:{port}", "127.0.0.1", "127.0.0.1:1", "localhost.evil.example:{port}", ""])
@pytest.mark.parametrize("method, path", [("GET", "/"), ("GET", "/api/start"), ("POST", "/api/review")])
def test_foreign_host_is_refused(web, method, path, host):
    r, data = ask(web, method, path, headers={"Host": host.format(port=web.server_port)})
    assert r.status == 403 and web.token.encode() not in data


def test_localhost_name_works(web):
    host = f"localhost:{web.server_port}"
    assert post(web, "columns", {"fields": [], "columns": {}}, CSV, headers={"Host": host, "Origin": f"http://{host}"})[0] == 200


@pytest.mark.parametrize("headers, drop", [
    ({"Origin": "https://evil.example"}, ()),
    ({"Origin": "null"}, ()),
    ({"Origin": "http://127.0.0.1:1"}, ()),   # một trang khác cũng chạy trên máy này
    ({}, ("Origin",)),
    ({server.TOKEN_HEADER: "sai"}, ()),
    ({server.TOKEN_HEADER: "ê".encode()}, ()),
    ({}, (server.TOKEN_HEADER,)),
])
def test_post_needs_same_origin_and_token(web, headers, drop):
    status, data = post(web, "review", {"form": FORM, "columns": {}}, CSV, headers=headers, drop=drop)
    assert status == 403 and set(data) == {"error"}


@pytest.mark.parametrize("site, status", [("same-origin", 200), ("none", 200), ("same-site", 403), ("cross-site", 403)])
def test_other_sites_cannot_ask_for_the_token(web, site, status):
    r, _ = ask(web, "GET", "/api/start", headers={"Sec-Fetch-Site": site})
    assert r.status == status and r.headers["Access-Control-Allow-Origin"] is None


def test_token_changes_every_run(web):
    other = server.Server(0)
    other.server_close()
    assert other.token != web.token and len(web.token) >= 40


def test_size_limits(web):
    assert ask(web, "POST", "/api/review", headers={"Content-Length": str(server.MAX_BODY + 1)})[0].status == 413
    assert ask(web, "POST", "/api/review", drop=("Content-Length",))[0].status == 411
    assert ask(web, "POST", "/api/review", headers={"Content-Length": "-1"})[0].status == 411


@pytest.mark.parametrize("path", [
    "/../server.py", "/..%2fserver.py", "/sample/../../vendors/sapo.yaml", "//etc/passwd", "/%2e%2e/%2e%2e/server.py", "/sample/", "/app.js/", "/api/review",
])
def test_only_listed_files_are_served(web, path):
    assert ask(web, "GET", path)[0].status == 404


@pytest.mark.parametrize("method, path", [("GET", "/"), ("GET", "/app.js"), ("GET", "/api/start"), ("GET", "/khong-co"), ("POST", "/api/khong-co"), ("PUT", "/")])
def test_security_headers_are_on_every_answer(web, method, path):
    r, _ = ask(web, method, path)
    policy = r.headers["Content-Security-Policy"]
    assert "default-src 'none'" in policy and "frame-ancestors 'none'" in policy and "unsafe" not in policy
    assert r.headers["X-Content-Type-Options"] == "nosniff" and r.headers["Cache-Control"] == "no-store"


def test_page_has_no_inline_code_external_link_or_html_injection():
    html, js, css = ((WEB / f).read_text("utf-8") for f in ("index.html", "app.js", "style.css"))
    assert not re.search(r"<style|\sstyle=|\son\w+=|<script(?! src=)", html)
    assert not re.search(r"https?://", html + js + css)
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\b|localStorage|sessionStorage|indexedDB|console\.", js)


def test_every_id_used_by_the_script_exists():
    html, js = ((WEB / f).read_text("utf-8") for f in ("index.html", "app.js"))
    assert set(re.findall(r'\$\("([\w-]+)"\)', js)) <= set(re.findall(r'id="([\w-]+)"', html))


def test_nothing_is_written_or_logged(web, tmp_path, monkeypatch, capfd):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(rules, "review", lambda *a: 1 / 0 if a[1].rows[0].customer == "BI-MAT" else None)
    status, data = review(web, raw=CSV.replace(b"\nA,", b"\nBI-MAT,"))
    out = "".join(capfd.readouterr())
    assert status == 500 and "BI-MAT" not in json.dumps(data) + out
    assert "ZeroDivisionError tại test_server.py" in out
    assert review(web, raw=b"\xff\xff")[0] == 422
    assert "".join(capfd.readouterr()) == "" and not list(tmp_path.iterdir())


# ---------- Luồng làm việc ----------

def test_review_matches_the_command_line(web):
    n = notice.load(ROOT / "examples/thong-bao.yaml")
    raw = (ROOT / "examples/khach.csv").read_bytes()
    status, opened = post(web, "open", {"name": "thong-bao.yaml"}, (ROOT / "examples/thong-bao.yaml").read_bytes())
    assert status == 200
    status, data = review(web, opened["form"], raw)
    assert status == 200
    expected = report.as_dict(n, rules.review(n, customers.parse(raw, list(n.match))), server.dt.date.today())
    assert data == json.loads(json.dumps(expected))


def test_sample_is_the_published_example():
    for name in ("thong-bao.yaml", "khach.csv"):
        assert (WEB / "sample" / name).read_bytes() == (ROOT / "examples" / name).read_bytes()


def test_form_survives_saving_and_opening(web):
    form = {**FORM, "announced": "2026-12-17", "source": "https://example.com/a", "note": "Ghi: chú #1", "actions": ["- Hỏi khách", "Đổi: cấu hình"],
            "match": [{"column": "api_version", "values": ["2.0", "1"]}, {"column": "Kho hàng", "values": ["yes"]}],
            "names": [{"column": "api_version", "alias": "v2", "name": "2.0"}, {"column": "api_version", "alias": "3.0", "name": "3.0"}]}
    status, saved = post(web, "file", {"kind": "yaml", "form": form, "columns": {}})
    assert status == 200 and saved["name"] == "thong-bao-thu-doi-cach-tao-don.yaml"
    status, opened = post(web, "open", {"name": saved["name"]}, saved["text"].encode())
    assert status == 200 and opened["form"] == {**form, "id": "thong-bao-thu-doi-cach-tao-don", "draft": False, "quotes": {}}


def test_a_draft_needs_a_person_before_it_can_be_used(web):
    text = "draft: true\ntitle: Đổi API\nprovider: SuperShip\nmatch: {carrier: SuperShip}\nactions:\nquotes: {match.carrier: SuperShip đổi API đơn hàng}\n"
    status, data = post(web, "open", {"name": "a.yaml"}, text.encode())
    form = data["form"]
    assert status == 200 and form["draft"] and form["quotes"] == {"match.carrier": "SuperShip đổi API đơn hàng"} and form["actions"] == []
    form["actions"] = ["Đổi cấu hình"]
    for name, meta in (("review", {}), ("file", {"kind": "yaml"})):
        status, data = post(web, name, {"form": form, "columns": {}, **meta}, CSV)
        assert status == 422 and data["fields"].keys() == {"draft"}
    status, data = post(web, "file", {"form": {**form, "draft": False}, "columns": {}, "kind": "yaml"})
    assert status == 200 and "draft" not in data["text"] and notice.parse(data["text"]).title == "Đổi API"


def test_file_name_becomes_the_id_when_the_notice_has_none(web):
    text = "title: A\nprovider: B\nmatch: {carrier: C}\nactions: [D]\n"
    assert post(web, "open", {"name": "supership 01.yaml"}, text.encode())[1]["form"]["id"] == "supership-01"


def test_empty_form_points_at_each_field(web):
    form = {**FORM, "title": " ", "provider": "", "actions": [""], "match": [{"column": "carrier", "values": [""]}, {"column": "", "values": ["x"]}],
            "names": [{"column": "carrier", "alias": "Hãng nhà", "name": ""}, {"column": "carrier", "alias": "", "name": ""}]}
    status, data = review(web, form)
    assert status == 422 and data["where"] == "notice"
    assert set(data["fields"]) == {"title", "provider", "actions", "match-0", "match-1", "name-0"}
    assert review(web, {**FORM, "match": []})[1]["fields"].keys() == {"match"}
    assert review(web, {**FORM, "match": FORM["match"] * 2})[1]["fields"].keys() == {"match-2", "match-3"}


@pytest.mark.parametrize("form, raw, where, message", [
    ({"deadline": "2027-13-01"}, CSV, "notice", "năm-tháng-ngày"),
    ({}, b"", "customers", "trống"),
    ({}, CSV.replace("Mã khách".encode(), b"API key"), "customers", "khóa hoặc mật khẩu"),
    ({"names": [{"column": "carrier", "alias": "X", "name": n} for n in ("SuperShip", "GHN")]}, CSV, "names", "được gán cho cả"),
])
def test_errors_say_where(web, form, raw, where, message):
    status, data = review(web, {**FORM, **form}, raw)
    assert status == 422 and data["where"] == where and message in data["error"]


@pytest.mark.parametrize("name, verdict", [("Hãng nhà", rules.CLEAR), ("SuperShip", rules.AFFECTED), ("ghn", rules.CLEAR)])
def test_unknown_name_is_settled_from_the_page(web, name, verdict):
    data = review(web)[1]
    assert data["unknown_names"] == [{"column": "carrier", "name": "Hãng nhà", "rows": 1}]
    data = review(web, {**FORM, "names": [{"column": "carrier", "alias": "Hãng nhà", "name": name}]})[1]
    assert {r["customer"]: r["verdict"] for r in data["results"]}["B"] == verdict and not data["unknown_names"]


def test_same_name_in_two_spellings(web):
    names = [{"column": "carrier", "alias": a, "name": a} for a in ("Hãng nhà", "HANG NHA")]
    assert review(web, {**FORM, "names": names})[0] == 200


# ---------- Cột trong tệp khách ----------

def test_columns_are_recognised_like_the_core_does(web):
    for field, headers in customers.HEADERS.items():
        for header in headers:
            raw = f"{header},x\nA,\n" if field == "customer" else f"Mã khách,{header}\nA,Đang dùng\n"
            assert post(web, "columns", {"fields": [field], "columns": {}}, raw.encode())[1]["found"][field] == [header]
            customers.parse(raw.encode(), [] if field == "customer" else [field])  # lõi cũng phải nhận


def test_missing_column_is_mapped_by_hand(web):
    raw = "Mã KH,Sàn,Giao bởi,Tình trạng\nA,Nhanh.vn,SuperShip,Đang dùng\nA,Nhanh.vn,GHN,Đang dùng\nB,Nhanh.vn,SuperShip,Đã ngừng\n".encode()
    _, data = post(web, "columns", {"fields": ["platform", "carrier"], "columns": {}}, raw)
    assert data == {"headers": ["Mã KH", "Sàn", "Giao bởi", "Tình trạng"], "customers": 2,
                    "found": {"customer": ["Mã KH"], "platform": [], "carrier": [], "status": []}}
    status, data = review(web, raw=raw, columns={"platform": "Sàn", "carrier": "Giao bởi", "status": "Tình trạng"})
    assert status == 200 and [r["verdict"] for r in data["results"]] == [rules.AFFECTED, rules.CLEAR]


def test_customer_count_matches_the_result(web):
    raw = CSV + "a,Sapo,GHN\n,Sapo,GHN\n,Sapo,GHN\n".encode()
    count = post(web, "columns", {"fields": [], "columns": {}}, raw)[1]["customers"]
    assert count == len(review(web, raw=raw)[1]["results"])


def test_choice_from_an_earlier_file_is_ignored(web):
    status, data = post(web, "columns", {"fields": [], "columns": {"status": "Tình trạng", "customer": "Mã cũ"}}, CSV)
    assert status == 200 and data["customers"] == 3


def test_two_matching_columns(web):
    status, data = post(web, "columns", {"fields": ["carrier"], "columns": {}}, "Mã khách,ĐVVC,Vận chuyển,Trạng thái,status\nA,GHN,GHN,,\n".encode())
    assert status == 200 and data["found"]["carrier"] == ["ĐVVC", "Vận chuyển"]
    status, data = post(web, "columns", {"fields": ["carrier"], "columns": {}}, "Mã khách,ĐVVC,đvvc\nA,GHN,GHN\n".encode())
    assert status == 422 and "2 cột cùng tên" in data["error"]


def test_secret_is_caught_when_the_file_is_chosen(web):
    for raw in ("Mã khách,API key\nA,bi-mat-123\n", "Mã khách,Ghi chú\nA,sk-abcdefghijklmnop1234\n"):
        status, data = post(web, "columns", {"fields": [], "columns": {}}, raw.encode())
        assert status == 422 and data["where"] == "customers"
        assert "bi-mat-123" not in str(data) and "abcdefghijklmnop" not in str(data)


# ---------- Tệp tải về và lệnh ----------

def test_downloads(web):
    meta = {"form": {**FORM, "title": "../<b>x</b>"}, "columns": {}}
    files = {kind: post(web, "file", {**meta, "kind": kind}, CSV)[1] for kind in ("html", "csv", "yaml")}
    assert {k: f["name"] for k, f in files.items()} == {"html": "b-x-b-bao-cao.html", "csv": "b-x-b-ket-qua.csv", "yaml": "b-x-b.yaml"}
    assert files["html"]["text"].startswith("<!doctype html>") and "<b>x" not in files["html"]["text"]
    assert files["csv"]["text"].startswith("\ufeffMã khách") and notice.parse(files["yaml"]["text"]).provider == "SuperShip"


def test_busy_port_is_explained(web, capsys):
    assert main(["serve", "--no-browser", "--port", str(web.server_port)]) == 2
    assert f"Cổng {web.server_port} đang được chương trình khác dùng" in capsys.readouterr().err
    assert main(["serve", "--no-browser", "--port", "70000"]) == 2


def test_serve_opens_the_page_and_stops_on_ctrl_c(monkeypatch, capsys):
    opened, waiting = [], threading.Event()
    monkeypatch.setattr(server.webbrowser, "open", lambda url: (opened.append(url), waiting.set()))

    def interrupted(self):
        waiting.wait(5)
        raise KeyboardInterrupt
    monkeypatch.setattr(server.Server, "serve_forever", interrupted)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert main(["serve", "--port", str(port)]) == 0
    assert opened == [f"http://127.0.0.1:{port}/"] and opened[0] in capsys.readouterr().out
