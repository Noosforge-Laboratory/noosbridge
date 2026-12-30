"""Không test nào ra Internet: phần lớn thay _send bằng trang giả, còn _send thật chỉ gọi máy chủ trên máy này."""
import datetime as dt
import gzip
import http.server
import json
import socket
import threading
import time

import pytest

from noosbridge import InputError, notice, vendors, watch
from noosbridge.cli import main
from noosbridge.watch import Reply, Unreadable

TODAY = dt.date(2026, 12, 30)
DOCS = "https://docs.a.vn/api"
FILLER = "<p>Tài liệu kết nối dành cho đối tác bán hàng, mô tả cách tạo đơn và tra cước.</p>" * 5


def html(body, status=200, **headers):
    return Reply(status, {"content-type": "text/html; charset=utf-8", **headers}, f"<html><body>{FILLER}{body}</body></html>".encode())


@pytest.fixture
def site(monkeypatch):
    """Trang giả: địa chỉ -> Reply, hoặc lỗi, hoặc hàm nhận tiêu đề yêu cầu."""
    class Site(dict):
        pass
    fake = Site()
    fake.calls, fake.sleeps = [], []

    def send(url, headers):
        fake.calls.append((url, headers))
        answer = fake.get(url, Reply(404, {}))
        if callable(answer):
            answer = answer(headers)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(watch, "_send", send)
    monkeypatch.setattr(watch.time, "sleep", fake.sleeps.append)
    monkeypatch.setattr(vendors, "load_all", lambda: (
        vendors.Vendor("supership", "SuperShip", ("carrier",), ("Super Ship",), watch=(vendors.Page(DOCS, "docs"),)),
        vendors.Vendor("ghtk", "Giao Hàng Tiết Kiệm", ("carrier",), ("GHTK",)),
    ))
    return fake


@pytest.fixture
def run(site, tmp_path, capsys):
    def go(*args):
        code = main(["watch", "--state", str(tmp_path / "moc"), "--json", *args])
        out, err = capsys.readouterr()
        return code, json.loads(out) if out else err
    return go


def lines(page):
    return watch.read(DOCS, DOCS, page)


# --- Vòng đời của một trang ---

def test_baseline_then_unchanged_then_changed_once(site, run):
    site[DOCS] = html("<p>Hỗ trợ Nhanh.vn</p>")
    code, out = run()
    assert code == 0 and out["pages"][0]["status"] == watch.BASELINE and out["pages"][0]["added"] == []
    assert out["vendors_without_pages"] == ["ghtk"]
    assert run()[1]["pages"][0]["status"] == watch.UNCHANGED

    site[DOCS] = html("<p>Từ 01/01/2099 ngừng nhận đơn từ Nhanh.vn</p>")
    code, out = run()
    page = out["pages"][0]
    assert code == watch.EXIT_CHANGED and page["status"] == watch.CHANGED
    assert page["added"] == ["Từ 01/01/2099 ngừng nhận đơn từ Nhanh.vn"] and page["removed"] == ["Hỗ trợ Nhanh.vn"]
    assert page["notable"] and page["hints"] == ["ngừng", "01/01/2099"]
    assert run()[0] == 0


@pytest.mark.parametrize("broken, reason", [
    (Reply(404, {}), "mã 404"),
    (Reply(503, {}), "mã 503"),
    (Unreadable("máy chủ không trả lời trong 20 giây"), "không trả lời"),
    (ValueError("lạ"), "công cụ gặp lỗi"),
    (Reply(200, {"content-type": "text/html"}, b"<nav>" + FILLER.encode() + b"</nav><div id=app></div><script>" + b"x" * 999 + b"</script>"), "gần như không có chữ"),
    (Reply(200, {"content-type": "text/html"}, f"{FILLER}<form><input type=password></form>".encode()), "đòi đăng nhập"),
    (Reply(200, {"content-type": "application/pdf"}, b"%PDF" * 200), "application/pdf"),
])
def test_unreadable_is_not_unchanged_and_keeps_the_last_good_snapshot(site, run, broken, reason):
    other = "https://b.vn/tin"
    site[DOCS] = site[other] = html("<p>Bản cũ</p>")
    run("--url", other)
    site[DOCS] = broken
    code, out = run("--url", other)
    bad, good = out["pages"]
    assert code == watch.EXIT_UNSURE
    assert bad["status"] == watch.UNREADABLE and reason in bad["reason"] and bad["last_read"]
    assert good["status"] == watch.UNCHANGED  # trang hỏng không chặn trang sau
    site[DOCS] = html("<p>Bản mới</p>")
    assert run()[1]["pages"][0]["removed"] == ["Bản cũ"]


def test_first_visit_that_fails_stores_nothing(site, run, tmp_path):
    site[DOCS] = Reply(500, {})
    assert run()[0] == watch.EXIT_UNSURE
    assert list((tmp_path / "moc").iterdir()) == []


@pytest.mark.parametrize("damaged", [
    '{"format": 2, "li', "", "[]", '{"format": 1, "lines": []}',
    '{"format": 2, "final": "x", "seen": "hôm qua", "etag": null, "modified": null, "lines": ["a"]}',
    '{"format": 2, "final": "x", "seen": "2026-12-01", "etag": null, "modified": null, "lines": [1]}',
])
def test_damaged_snapshot_is_loud_and_kept(site, run, tmp_path, capsys, damaged):
    site[DOCS] = html("<p>Cũ</p>")
    run()
    path = watch.snapshot_path(tmp_path / "moc", DOCS)
    site[DOCS] = html("<p>Mới</p>")
    for n in range(1, 3):  # hỏng lần nữa thì không đè lên tệp giữ lần trước
        path.write_text(damaged, "utf-8")
        code, out = run()
        assert code == watch.EXIT_UNSURE and out["pages"][0]["status"] == watch.LOST and out["counts"][watch.LOST] == 1
        kept = [f for f in path.parent.iterdir() if f != path]
        assert len(kept) == n and all(f.read_text("utf-8") == damaged for f in kept)
        assert any(str(f) in out["pages"][0]["reason"] for f in kept)
    assert run()[0] == 0  # đã có mốc mới để so
    path.write_text(damaged, "utf-8")
    main(["watch", "--state", str(path.parent)])
    assert "MẤT MỐC CŨ: 1 trang" in capsys.readouterr().out


def test_failed_write_leaves_the_old_snapshot(tmp_path, monkeypatch):
    path = tmp_path / "a.json"
    watch._save(path, {"lines": ["cũ"]})

    def fail(*_):
        raise OSError(28, "hết chỗ")
    monkeypatch.setattr(watch.os, "replace", fail)
    with pytest.raises(OSError):
        watch._save(path, {"lines": ["mới"]})
    assert json.loads(path.read_text("utf-8")) == {"lines": ["cũ"]} and list(tmp_path.iterdir()) == [path]


def test_change_shows_again_when_the_report_did_not_get_out(site, run, monkeypatch, tmp_path):
    site[DOCS] = html("<p>Cũ</p>")
    run()
    site[DOCS] = html("<p>Mới</p>")
    with monkeypatch.context() as m:
        m.setattr(watch, "_write_draft", lambda *_: (_ for _ in ()).throw(OSError(28, "hết chỗ")))
        assert run("--drafts", str(tmp_path / "nhap"))[0] == 2
    assert run()[0] == watch.EXIT_CHANGED


# --- Mạng ---

def test_https_only_before_and_after_redirects(site, run):
    site[DOCS] = Reply(302, {"location": "http://docs.a.vn/api"})
    page = run()[1]["pages"][0]
    assert page["status"] == watch.UNREADABLE and "không phải https" in page["reason"]
    assert all(url.startswith("https://") for url, _ in site.calls)
    for bad in ("http://a.vn", "file:///etc/passwd", "https://", "https://u:p@a.vn/", "a.vn", "https://a.vn:x/"):
        with pytest.raises(SystemExit) as e:
            main(["watch", "--url", bad])
        assert e.value.code == 2


@pytest.mark.parametrize("url", ["http://127.0.0.1/", "file:///etc/hostname", "ftp://a.vn/x", "data:,x"])
def test_web_never_sends_anything_but_https(site, url):
    with pytest.raises(Unreadable, match="https"):
        watch.Web().get(url)
    assert site.calls == []


def test_redirect_is_followed_and_a_new_address_is_mentioned(site, run):
    site[DOCS] = html("")
    run()
    site["https://moi.a.vn/t%C3%A0i-li%E1%BB%87u"] = html("")
    site[DOCS] = Reply(301, {"location": "https://moi.a.vn/tài-liệu#dau".encode().decode("latin-1")})
    assert "moi.a.vn" in run()[1]["pages"][0]["reason"]
    site[DOCS] = Reply(302, {"location": "/login?next=/api"})
    site["https://docs.a.vn/login?next=/api"] = html("")
    assert "đăng nhập" in run()[1]["pages"][0]["reason"]
    site[DOCS] = Reply(302, {"location": "/design-intro"})
    site["https://docs.a.vn/design-intro"] = html("")
    assert run()[1]["pages"][0]["status"] == watch.UNCHANGED
    site[DOCS] = Reply(302, {"location": "/api"})
    assert "quá nhiều lần" in run()[1]["pages"][0]["reason"]


def test_robots_and_neutral_agent(site, run):
    site["https://docs.a.vn/robots.txt"] = Reply(200, {}, b"User-agent: *\nDisallow: /api")
    site[DOCS] = html("")
    assert "robots.txt" in run()[1]["pages"][0]["reason"]
    assert [url for url, _ in site.calls] == ["https://docs.a.vn/robots.txt"]
    assert {h["User-Agent"] for _, h in site.calls} == {"api-notice-watcher/0.1"}
    site["https://docs.a.vn/robots.txt"] = Reply(500, {})  # chưa biết có cấm không thì không vào
    assert "robots.txt trả mã 500" in run()[1]["pages"][0]["reason"]
    assert DOCS not in [url for url, _ in site.calls]


def test_robots_is_checked_again_after_a_redirect(site, run):
    site[DOCS] = Reply(302, {"location": "https://b.vn/kin"})
    site["https://b.vn/robots.txt"] = Reply(200, {}, b"User-agent: *\nDisallow: /kin")
    assert "robots.txt" in run()[1]["pages"][0]["reason"]
    assert "https://b.vn/kin" not in [url for url, _ in site.calls]


@pytest.mark.parametrize("rules, path, allowed", [
    ("", "/a", True),
    ("<html>không phải robots</html>", "/a", True),
    ("User-agent: *\nDisallow:", "/a", True),
    ("User-agent: *\nDisallow: /", "/a", False),
    ("User-agent: *\nDisallow: /\nAllow: /docs", "/docs/v1", True),
    ("User-agent: *\nAllow: /\nDisallow: /docs", "/docs/v1", False),
    ("User-agent: *\nDisallow: /*?page=", "/tin?page=2", False),
    ("User-agent: *\nDisallow: /*.pdf$", "/a.pdf", False),
    ("User-agent: *\nDisallow: /*.pdf$", "/a.pdf/xem", True),
    ("User-agent: *\nDisallow: /\n\nUser-agent: Api-Notice-Watcher\nDisallow: /kin", "/a", True),
    ("User-agent: khac\nUser-agent: *\nDisallow: /  # tất cả", "/a", False),
    ("User-agent: khac\nDisallow: /", "/a", True),
])
def test_robots_rules(rules, path, allowed):
    assert watch.robots_allow(rules, f"https://a.vn{path}") is allowed


def test_one_request_per_second_per_host(site, run):
    for url in (DOCS, "https://docs.a.vn/tin", "https://b.vn/"):
        site[url] = html("")
    run("--url", "https://docs.a.vn/tin", "--url", "https://b.vn/")
    assert [url for url, _ in site.calls].count("https://docs.a.vn/robots.txt") == 1
    # docs.a.vn có 3 yêu cầu nên chờ 2 lần, b.vn có 2 yêu cầu nên chờ 1 lần
    assert len(site.sleeps) == 3 and all(0.9 < s <= 2 for s in site.sleeps)


def test_etag(site, run):
    site[DOCS] = html("", etag='"v1"', **{"last-modified": "Tue, 29 Dec 2026 08:00:00 GMT"})
    run()
    site[DOCS] = lambda headers: Reply(304, {}) if headers.get("If-None-Match") == '"v1"' and headers.get("If-Modified-Since") else html("sai")
    assert run()[1]["pages"][0]["status"] == watch.UNCHANGED
    site[DOCS] = html("<p>Thêm</p>")
    assert run()[1]["pages"][0]["added"] == ["Thêm"]  # 304 không làm mất nội dung mốc


@pytest.fixture
def server():
    """Máy chủ http trên máy này, để thử _send thật. Người dùng không gọi được http vì Web chặn trước."""
    pages = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            status, headers, body = pages[self.path](self.headers)
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.handle_error = lambda *_: None  # test hết giờ chờ ngắt kết nối trước khi máy chủ kịp trả lời
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield pages, f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


def test_send(server, monkeypatch):
    pages, base = server
    pages["/gzip"] = lambda h: (200, {"Content-Encoding": h["Accept-Encoding"], "ETag": "x"}, gzip.compress("chào".encode()))
    reply = watch._send(f"{base}/gzip", watch.HEADERS)
    assert (reply.status, reply.body.decode(), reply.headers["etag"]) == (200, "chào", "x")
    pages["/nhieu"] = lambda h: (200, {"Content-Encoding": "gzip"}, gzip.compress(b"a" * 400) + gzip.compress(b"b" * 400))
    assert watch._send(f"{base}/nhieu", {}).body == b"a" * 400 + b"b" * 400
    pages["/chuyen"] = lambda h: (302, {"Location": f"{base}/gzip"}, b"")
    assert watch._send(f"{base}/chuyen", {}).status == 302  # không tự đi theo
    pages["/304"] = lambda h: (304, {}, b"")
    assert watch._send(f"{base}/304", {}).status == 304

    monkeypatch.setattr(watch, "MAX_BYTES", 1000)
    pages["/to"] = lambda h: (200, {}, b"a" * 5000)
    pages["/bom"] = lambda h: (200, {"Content-Encoding": "gzip"}, gzip.compress(b"a" * 100_000))
    pages["/cut"] = lambda h: (200, {"Content-Length": "500"}, b"a" * 100)
    pages["/gzip-cut"] = lambda h: (200, {"Content-Encoding": "gzip"}, gzip.compress(b"abcdef" * 9)[:-9])
    pages["/nhieu-cut"] = lambda h: (200, {"Content-Encoding": "gzip"}, gzip.compress(b"a") + gzip.compress(b"b" * 99)[:-4])
    pages["/nhieu-to"] = lambda h: (200, {"Content-Encoding": "gzip"}, gzip.compress(b"a" * 600) * 2)
    pages["/nhieu-la"] = lambda h: (200, {"Content-Encoding": "gzip"}, gzip.compress(b"a") + b"khong phai gzip")
    pages["/br"] = lambda h: (200, {"Content-Encoding": "br"}, b"abc")
    for path, reason in {"/to": "lớn hơn", "/bom": "lớn hơn", "/cut": "chưa tải hết", "/gzip-cut": "chưa tải hết",
                         "/nhieu-cut": "chưa tải hết", "/nhieu-to": "lớn hơn", "/nhieu-la": "kết nối hỏng", "/br": "nén"}.items():
        with pytest.raises(Unreadable, match=reason):
            watch._send(base + path, {})


def test_send_timeouts(server, monkeypatch):
    pages, base = server
    release = threading.Event()
    pages["/cham"] = lambda h: (release.wait(5), (200, {}, b""))[1]
    monkeypatch.setattr(watch, "TIMEOUT", 0.2)
    with pytest.raises(Unreadable, match="không trả lời"):
        watch._send(f"{base}/cham", {})
    release.set()
    with pytest.raises(Unreadable, match="kết nối hỏng|không trả lời"):  # Windows chờ thay vì từ chối ngay
        watch._send("http://127.0.0.1:1/", {})


def test_slow_headers_cannot_hold_the_run(monkeypatch):
    """Mỗi byte đến đúng hạn, nhưng cả phần đầu trả lời thì mãi không xong."""
    monkeypatch.setattr(watch, "TOTAL_TIME", 0.5)
    stop = threading.Event()

    def drip(listener):
        with listener.accept()[0] as c:
            c.sendall(b"HTTP/1.1 200 OK\r\nX: ")
            for _ in range(100):  # 5 giây, để khi lỗi quay lại thì bài này hỏng chứ không treo
                if stop.wait(0.05):
                    break
                c.sendall(b"a")
    with socket.create_server(("127.0.0.1", 0)) as listener:
        slow = threading.Thread(target=drip, args=(listener,), daemon=True)
        slow.start()
        began = time.monotonic()
        with pytest.raises(Unreadable, match="chưa xong"):
            watch._send(f"http://127.0.0.1:{listener.getsockname()[1]}/", {})
        assert time.monotonic() - began < 3
        stop.set()
        slow.join(5)


# --- Tách chữ và so sánh ---

def test_visible_text():
    page = html("""<head><title>API v2</title><style>p{}</style></head><script>var a = "<p>ẩn</p>"</script><noscript>Bật JS</noscript>
      <nav><ul><li>Đơn hàng</li><li>Webhook&nbsp;v3</li></ul></nav><h1>Tạo <b>đơn</b>\n  mới</h1>
      <table><tr><th>v1<th>Hết hỗ trợ</tr><tr><td>v2<td>\u200bĐang\u00a0dùng\u001b[31m</table><pre>{\n  "id": 1\n}</pre><svg><title>x</title></svg><p>›</p>""")
    assert lines(page)[5:] == ["API v2", "Đơn hàng", "Webhook v3", "Tạo đơn mới", "| v1 | Hết hỗ trợ", "| v2 | Đang dùng[31m", "{", '"id": 1', "}", "›"]


def test_badges_do_not_stick_to_the_name_before_them():
    line = lines(html("<li><a>API v1</a><span>Deprecated</span></li>"))[-1]
    assert line == "API v1 Deprecated" and watch.hints(line, TODAY) == ["deprecated"]


def test_unclosed_menu_does_not_swallow_the_page():
    assert lines(Reply(200, {"content-type": "text/html"}, f"<div><nav><a>Menu</div>{FILLER}".encode()))[0] == "Menu"


def test_encodings_and_plain_formats():
    old = f'<meta charset="windows-1258">{"<p>Đơn hàng</p>" * 40}'.encode("cp1258")
    assert lines(Reply(200, {"content-type": "text/html"}, old))[0] == "Đơn hàng"
    spec = json.dumps({"openapi": "3.0", "paths": {f"/don-hang-{i}": {} for i in range(30)}}).encode()
    assert '"/don-hang-7": {},' in lines(Reply(200, {"content-type": "application/json"}, spec))
    assert lines(Reply(200, {"content-type": "text/markdown"}, b"# API\n\n" + b"abc " * 100))[0] == "# API"
    with pytest.raises(Unreadable, match="JSON hỏng"):
        lines(Reply(200, {"content-type": "application/json"}, b"{" * 100_000))


@pytest.mark.parametrize("old, new, same", [
    ("5 phút trước", "2 giờ trước", True),
    ("Cập nhật lần cuối: 5 phút trước", "Cập nhật vừa xong", True),
    ("Last updated 3 days ago", "Updated an hour ago", True),
    ("Giờ máy chủ: 08:15:30", "Giờ máy chủ: 09:00:01", True),
    ("1.204 lượt xem", "1.310 lượt xem", True),
    ("3 ngày trước · Lượt xem: 12", "4 ngày trước · Lượt xem: 15", True),
    ("Đối tác phải nâng cấp 30 ngày trước", "Đối tác phải nâng cấp 7 ngày trước", False),
    ("Được hủy 24 giờ trước, nếu không sẽ tính phí", "Được hủy 48 giờ trước, nếu không sẽ tính phí", False),
    ("Đăng ký 30 ngày trước", "Đăng ký 15 ngày trước", False),
    ("| Hủy đơn | 24 giờ trước", "| Hủy đơn | 48 giờ trước", False),
    ("| 24 giờ trước", "| 48 giờ trước", False),
    ("Support ended 3 days ago", "Support ended 30 days ago", False),
    ("Gói miễn phí: 1000 views", "Gói miễn phí: 100 views", False),
    ("Bảo trì từ 22:00:00", "Bảo trì từ 20:00:00", False),
    ("Hạn 01/01/2027", "Hạn 15/01/2027", False),
    ("Lấy hàng trước 17:00", "Lấy hàng trước 16:00", False),
    ("Tối đa 60 yêu cầu", "Tối đa 30 yêu cầu", False),
    ("API v2", "API v3", False),
    ("✓", "✗", False),
])
def test_only_clear_noise_is_ignored(old, new, same):
    assert (watch._extra([new], [old]) == []) is same


@pytest.mark.parametrize("old, new, added", [
    ("<table><tr><td><p>Webhook</p></td><td><p>✓</p></td></tr></table>", "<table><tr><td><p>Webhook</p></td><td><p>✗</p></td></tr></table>", ["✗"]),
    ("<table><tr><td>Webhook</td><td>✓</td></tr></table>", "<table><tr><td>Webhook</td><td></td></tr></table>", ["| Webhook |"]),
    ("<p>Hỗ trợ API v1</p>", "<p><s>Hỗ trợ <b>API</b> v1</s></p>", ["~~Hỗ trợ API v1~~"]),
    ("<p>API v1</p><p>v2</p>", "<del><p>API v1</p></del><p>v2</p>", ["~~API v1~~"]),
    ("<ul><li>API v1</li></ul>", "<ul><li><strike>API v1</strike></li></ul>", ["~~API v1~~"]),
    ("<pre>GET /v1\nGET /v2</pre>", "<pre><del>GET /v1\nGET /v2</del></pre>", ["~~GET /v1~~", "~~GET /v2~~"]),
])
def test_symbols_and_struck_text_are_changes(site, run, old, new, added):
    site[DOCS] = html(old)
    run()
    site[DOCS] = html(new)
    code, out = run()
    assert code == watch.EXIT_CHANGED and out["pages"][0]["added"] == added
    assert ("chữ bị gạch" in out["pages"][0]["hints"]) is ("~~" in added[0])


COOKIE = "<div>" + "Trang này dùng cookie để ghi nhớ lựa chọn của bạn. " * 12 + "</div>"


@pytest.mark.parametrize("body, readable", [
    (f'<div id="root"></div>{COOKIE}<script>noi_dung()</script>', False),
    (f'<div id="app"><nav>Menu</nav>Đang tải...</div>{COOKIE}', False),
    (f"<app-root></app-root>{COOKIE}", False),
    (f"<main><h1>Changelog</h1></main>{COOKIE * 9}", False),
    (f'<div role="main"></div>{COOKIE * 9}', False),
    (f'<div id="__next">{FILLER}</div>{COOKIE}', True),
    (f"<main>{FILLER}</main>{COOKIE}", True),
    ("<main><h1>Change log</h1><h2>2026-12-26</h2><p>Tạo link in phiếu gửi: bỏ khổ giấy A4, còn A5, A6, A7.</p>"
     "<h2>2026-12-14</h2><p>Hỗ trợ hai định dạng pdf, html.</p></main>", True),  # trang thật, mới có hai mục
    (f"<main>You need to enable JavaScript to run this app.</main>{COOKIE * 9}", False),
    (f'<div id="app"></div>{FILLER * 9}', True),  # ô nhỏ trên một trang có sẵn nội dung
    (COOKIE, True),  # giới hạn đã ghi trong --help: không có gì để biết đây không phải nội dung
])
def test_empty_content_area_is_unreadable(body, readable):
    page = Reply(200, {"content-type": "text/html; charset=utf-8"}, f"<body>{body}</body>".encode())
    if readable:
        assert lines(page)
    else:
        with pytest.raises(Unreadable, match="gần như không có chữ"):
            lines(page)


def test_repeated_lines_are_counted():
    # "Ngừng hỗ trợ" đã có sẵn ở chỗ khác trên trang, thêm một lần nữa vẫn là thay đổi
    assert watch._extra(["v1", "Ngừng hỗ trợ", "v2", "Ngừng hỗ trợ"], ["v1", "Ngừng hỗ trợ", "v2", "Hỗ trợ"]) == ["Ngừng hỗ trợ"]


def test_reordering_is_mentioned_but_is_not_a_change(site, run):
    site[DOCS] = html("<p>A</p><p>B</p>")
    run()
    site[DOCS] = html("<p>B</p><p>A</p>")
    page = run()[1]["pages"][0]
    assert page["status"] == watch.UNCHANGED and page["reason"] == "chỉ đổi thứ tự dòng"


@pytest.mark.parametrize("line, found", [
    ("Hãng ngừng nhận đơn từ 01/01/2027", ["ngừng", "01/01/2027"]),
    ("Dừng hỗ trợ phiên bản cũ", ["dừng", "phiên bản"]),
    ("API v1 is DEPRECATED, sunset on January 15, 2027", ["deprecated", "sunset", "january 15, 2027"]),
    ("End-of-life: 15 Mar 2027", ["end-of-life", "15 mar 2027"]),
    ("Áp dụng từ ngày 5 tháng 1 năm 2027", ["ngày 5 tháng 1 năm 2027"]),
    ("Áp dụng từ tháng 1/2027", ["tháng 1/2027"]),
    ("Hiệu lực 2027-02-01T00:00:00Z", ["2027-02-01"]),
    ("Họp ngày 30/12/2026, 31/02/2027 và 01/12/2026", []),
    ("Chúng tôi không ngừng phát triển", []),
    ("Đơn hàng thử nghiệm", []),
    ("~~Tạo đơn hỏa tốc~~", ["chữ bị gạch"]),
    ("~~~", []),
])
def test_hints(line, found):
    assert [h.lower() for h in watch.hints(line, TODAY)] == found


# --- Bản nháp và lệnh ---

def test_draft_is_refused_until_completed(site, run, tmp_path):
    folder = tmp_path / "nhap"
    site[DOCS] = html("<p>Hỗ trợ: Nhanh.vn</p>")
    assert run("--drafts", str(folder))[0] == 0 and list(folder.iterdir()) == []
    site[DOCS] = html("<p>match: {carrier: x} # ngừng</p>")
    path = run("--drafts", str(folder))[1]["pages"][0]["draft"]
    text = (folder / path).read_text("utf-8")
    assert "carrier: Tên hãng" in text
    assert "# + match: {carrier: x} # ngừng" in text and "# - Hỗ trợ: Nhanh.vn" in text
    with pytest.raises(InputError, match="thiếu mục: title, match, actions"):
        notice.load(folder / path)
    filled = text
    for key, value in {"title": " Ngừng Nhanh.vn", "match": "\n  carrier: SuperShip", "actions": "\n  - Báo khách"}.items():
        assert f"\n{key}:\n" in filled
        with pytest.raises(InputError, match=key):
            notice.parse(filled)
        filled = filled.replace(f"\n{key}:\n", f"\n{key}:{value}\n")
    done = notice.parse(filled)
    assert (done.provider, done.source, done.deadline) == ("SuperShip", DOCS, None)


def test_draft_never_overwrites(site, run, tmp_path):
    for text in ("a", "b", "c"):
        site[DOCS] = html(f"<p>{text}</p>")
        run("--drafts", str(tmp_path / "nhap"))
    assert len(list((tmp_path / "nhap").iterdir())) == 2


def test_text_output(site, tmp_path, capsys):
    args = ["watch", "--state", str(tmp_path / "moc"), "--url", "https://b.vn/"]
    site[DOCS] = html("")
    assert main(args) == watch.EXIT_UNSURE
    out = capsys.readouterr().out
    assert "LƯU MỐC LẦN ĐẦU: 1 trang" in out and "KHÔNG ĐỌC ĐƯỢC: 1 trang" in out and "KHÔNG ĐỔI" not in out
    assert "chưa có trang theo dõi cho 1 nhà cung cấp: ghtk" in out and "cron" in out and "schtasks" in out
    site[DOCS] = html("".join(f"<p>Mục {i}</p>" for i in range(20)) + f"<p>{'dài ' * 200}API v1 deprecated</p>")
    assert main(args) == watch.EXIT_CHANGED
    out = capsys.readouterr().out.splitlines()
    first = next(line for line in out if line.startswith("    + "))
    assert "deprecated" in first and len(first) < 220  # dòng đáng chú ý lên đầu, cắt quanh từ khoá
    more = next(line for line in out if "... còn 11 dòng" in line)
    kept = json.loads(open(more.partition(" trong ")[2], encoding="utf-8").read())
    assert len(kept["change"]["added"]) == 21


def test_choosing_vendors(site, run, monkeypatch):
    code, err = run("--vendor", "super-shp")
    assert code == 2 and "Gần giống: supership" in err
    assert "Gần giống: ghtk" in run("--vendor", "Giao hang tiet kiem")[1]
    assert "chưa có trang nào" in run("--vendor", "ghtk")[1]
    site[DOCS] = html("")
    assert len(run("--vendor", "supership", "--vendor", "supership", "--url", DOCS)[1]["pages"]) == 1


def test_default_state_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", "")
    monkeypatch.setattr(watch.sys, "platform", "linux")
    assert watch.default_state() == tmp_path / ".local/state/noosbridge/watch"
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "x"))
    assert watch.default_state() == tmp_path / "x/noosbridge/watch"
    monkeypatch.setattr(watch.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    assert watch.default_state() == tmp_path / "local/noosbridge/watch"


def test_slow_patterns_finish():
    start = time.monotonic()
    watch.NOISE.fullmatch("views: 1, " * 24 + "x")
    watch.robots_allow("User-agent: *\nDisallow: /*a*a*a*a*ab", "https://x.vn/" + "a" * 300)
    reader = watch._Reader()
    reader.feed("<b>" * 10000 + "</x>" * 10000)
    page = watch.Reply(200, {"content-type": "text/html; charset=punycode"}, ("<main>" + "chữ " * 100000 + "</main>").encode())
    assert watch.read("https://x.vn/", "https://x.vn/", page)
    assert time.monotonic() - start < 10


@pytest.mark.parametrize("rule, path, allowed", [("/a*b", "/axxb/c", False), ("/a*b$", "/axxb/c", True), ("/a[1]", "/a1", True), ("/q?x", "/q?x=1", False)])
def test_robots_wildcards(rule, path, allowed):
    assert watch.robots_allow(f"User-agent: *\nDisallow: {rule}\n", "https://x.vn" + path) is allowed
