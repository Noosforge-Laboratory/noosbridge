"""Trợ lý AI trong các bài này là đoạn mã gọi công cụ qua giao thức MCP thật, trong bộ nhớ hoặc qua stdin/stdout."""
import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("mcp", reason="cần noosbridge[mcp]")
from mcp.client import Client  # noqa: E402

from noosbridge import mcp_server, watch  # noqa: E402
from noosbridge.cli import main  # noqa: E402

from test_drafts import CASSO, GOOD, PAGE, SENTENCE  # noqa: E402

EXAMPLES = Path(__file__).parent.parent / "examples"


@pytest.fixture
def web(monkeypatch):
    """Trang Casso giả. Trả về danh sách địa chỉ đã được mở."""
    asked, page = [], {"html": PAGE}

    def send(url, headers):
        asked.append(url)
        if url.endswith("/robots.txt"):
            return watch.Reply(404, {})
        return watch.Reply(200, {"content-type": "text/html; charset=utf-8"}, page["html"].encode())
    monkeypatch.setattr(watch, "_send", send)
    monkeypatch.setattr(watch, "GAP", 0)
    return asked, page


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "du-lieu"
    folder.mkdir()
    (folder / "khach.csv").write_bytes((EXAMPLES / "khach.csv").read_bytes())
    (folder / "thong-bao.yaml").write_bytes((EXAMPLES / "thong-bao.yaml").read_bytes())
    return folder.resolve()


@pytest.fixture
def ask(root):
    """Gọi một công cụ. Trả về (có lỗi không, câu trả lời)."""
    servers = {}

    def call(name, show=False, **arguments):
        async def go():
            async with Client(servers.setdefault(show, mcp_server.build(root, show))) as c:
                return await c.call_tool(name, arguments)
        result = asyncio.run(go())
        text = result.content[0].text
        return result.is_error, text if result.is_error else json.loads(text)
    return call


CHECK = {"notice_file": "thong-bao.yaml", "customers_file": "khach.csv"}


def test_tools_say_what_they_do(root):
    async def go():
        async with Client(mcp_server.build(root)) as c:
            return (await c.list_tools()).tools
    tools = {t.name: t for t in asyncio.run(go())}
    assert {n for n, t in tools.items() if t.annotations.read_only_hint} == {"find_vendor", "read_notice", "scan_projects", "company_status"}
    assert {n for n, t in tools.items() if not t.annotations.read_only_hint} == {"save_draft", "check_customers", "compare_openapi", "draft_company_task"}
    assert all(t.description and t.input_schema["additionalProperties"] is False and not t.annotations.destructive_hint for t in tools.values())


def test_from_page_to_report(ask, root, web):
    asked, _ = web
    assert ask("find_vendor", query="Casso")[1]["vendors"][0]["pages"][0]["url"] == CASSO
    read = ask("read_notice", source=CASSO)[1]
    assert SENTENCE in read["text"] and read["next_line"] is None and read["warning"] == mcp_server.STRANGER
    failed, saved = ask("save_draft", **GOOD)
    assert not failed and saved["left_out"] == [] and saved["must_fill"] == [] and asked.count(CASSO) == 1  # dò trên đúng bản AI đã đọc

    failed, message = ask("check_customers", notice_file=saved["draft"], customers_file="khach.csv")
    assert failed and "chưa có người xác nhận" in message and not (root / "ket-qua").exists()
    path = root / saved["draft"]
    path.write_text(path.read_text("utf-8").replace("draft: true\n", ""), "utf-8")
    failed, result = ask("check_customers", notice_file=saved["draft"], customers_file="khach.csv")
    assert not failed and sum(result["counts"].values()) == 10 and (root / result["report"]).is_file()


def test_customer_codes_stay_on_this_machine(ask, root):
    failed, result = ask("check_customers", **CHECK)
    assert not failed and result["counts"]["bị ảnh hưởng"] == 3
    assert "KH0" not in json.dumps(result) and str(root) not in json.dumps(result)
    shown = ask("check_customers", show=True, **CHECK)[1]
    assert {c["customer"] for c in shown["customers"]} >= {"KH001", "KH005"}


@pytest.mark.parametrize("text", [
    "KH001,Casso,V2\nKH002,Casso,V3\n",                                   # không có dòng tiêu đề
    "KH001;Mã khách;mã khách;Cổng thanh toán;Phiên bản API\n1;2;3;4;5\n",  # cột trùng
    "Mã khách,Cổng thanh toán,Phiên bản API,KH001 token\nKH001,Casso,V2,x\n",
    "Mã khách,Cổng thanh toán,Phiên bản API\nKH001,Casso,sk_live_KH001abcdefghijk\n",
    'Mã khách,Cổng thanh toán,Phiên bản API\nKH001,"Casso,V2\n',
    "KH001\0",
    "",
])
def test_errors_do_not_quote_the_customer_file(ask, root, text):
    (root / "khach.csv").write_text(text, "utf-8")
    failed, message = ask("check_customers", **CHECK)
    assert failed and "KH001" not in message and "sk_live" not in message


def test_the_customer_list_cannot_be_read_as_something_else(ask, root):
    ask("check_customers", **CHECK)
    report = next(root.glob("ket-qua/*/bao-cao.html"))
    (root / "chep.html").write_bytes(report.read_bytes())
    (root / "khach.txt").write_bytes((root / "khach.csv").read_bytes())
    tries = [("read_notice", {"source": s}) for s in ("khach.csv", "khach.txt", "chep.html", report.relative_to(root).as_posix())]
    tries += [("check_customers", {**CHECK, "notice_file": "khach.csv"}), ("compare_openapi", {"old_file": "khach.csv", "new_file": "khach.csv"}),
              ("scan_projects", {"folders": ["."], "changes_file": "khach.csv"})]
    for name, arguments in tries:
        failed, message = ask(name, **arguments)
        assert failed and "KH0" not in message, name


LIST = "Mã khách,Cổng thanh toán,Phiên bản API\nKH001,Casso,V2\n"


@pytest.mark.parametrize("name, text", [
    ("a.txt", LIST.replace("API\n", "API,sk_live_abcdefghijkl\n", 1)), ("a.txt", '"' + LIST), ("a.txt", "Danh sách khách 2026\n\n" + LIST),
    ("a.txt", LIST.replace("Mã khách", "Khách hàng")), ("a.txt", "Mã khách\nKH001\n"), ("a.md", "| Mã khách | Tên |\n|---|---|\n| KH001 | A |\n"),
    ("a.html", "<p>x</p>" * 50 + "<table><tr><th>Mã khách</th><th>Trạng thái</th></tr><tr><td>KH001</td><td>Đang dùng</td></tr></table>"),
    ("a.html", "<!--" + "x" * 3000 + "--><p>KH001</p><p>Rà ngày 30/12/2026 bằng NoosBridge 0.1.0.</p>"),
    ("a.txt", LIST.replace(",", "\t")), ("a.md", LIST.replace(",", "\t")), ("a.eml", "Subject: a\nContent-Type: text/plain; charset=utf-8\n\n" + LIST.replace(",", "\t")),
    ("a.txt", "Mã shop,Cổng thanh toán,Phiên bản API\nKH001,Casso,V2\n".replace("Mã shop", "Mã shop,Trạng thái")),
    ("a.html", "<h1>A</h1><table><tr><td><p>Mã khách</p></td><td><p>Trạng thái</p></td></tr><tr><td><p>KH001</p></td><td><p>Đang dùng</p></td></tr></table>"),
    ("a.txt", "KH001\nRà ngày 30/12/2026 bằng NoosBridge 0.2.0.\n"),
])
def test_a_customer_list_in_disguise(ask, root, name, text):
    (root / name).write_text(text, "utf-8")
    failed, message = ask("read_notice", source=name)
    assert failed and "KH001" not in message


@pytest.mark.parametrize("text", ["Khách hàng, đối tác lưu ý,\nAPI V2 sẽ ngừng.", "Kính gửi Quý khách hàng\nA\nB\nC\nD\ncustomer_id | string | Mã khách hàng\nstatus | string | Trạng thái"])
def test_an_ordinary_notice_is_not_mistaken_for_a_list(ask, root, text):
    (root / "a.txt").write_text(text, "utf-8")
    assert not ask("read_notice", source="a.txt")[0]


def test_scanning_does_not_open_the_customer_list_or_reports(ask, root):
    (root / "khach.csv").write_text(LIST + "KH002,Casso,https://openapi.casso.vn/v2/hooks/KH002\n", "utf-8")
    (root / "khach.txt").write_text(LIST + "KH002,Casso,https://openapi.casso.vn/v2/hooks/KH002\n", "utf-8")
    copies = ["khach.csv.bak", "khach.csv~", "khach.dat", "khach", "tab.txt"]
    for name in copies:
        (root / name).write_text((LIST + "KH002,Casso,https://openapi.casso.vn/v2/hooks/KH002\n").replace(",", "\t" if name == "tab.txt" else ","), "utf-8")
    (root / "thong-bao.yaml").write_text("title: a\nprovider: Casso\nmatch: {payment: Casso}\nactions: [a]\n", "utf-8")
    assert not ask("check_customers", **CHECK)[0]
    (root / "app.py").write_text('KEYS = ["customer", "status", "platform"]\nrequests.get("https://openapi.casso.vn/v2/transactions")', "utf-8")
    failed, found = ask("scan_projects", folders=[".", "ket-qua"], hosts=["kh.001"])
    assert not failed and [u["file"] for p in found["projects"] for u in p["usages"]] == ["app.py"] and "KH00" not in json.dumps(found)
    assert found["projects"][0]["not_scanned"]["private"] == 4 + len(copies) and "khach.csv.bak" in found["projects"][0]["not_opened_as_private"]
    failed, message = ask("scan_projects", folders=["."], hosts=["KH001"])
    assert failed and "không phải tên miền" in message


def test_the_app_cannot_point_a_column_elsewhere(ask, root):
    """"Đã báo khách" là Không, nếu bị coi là trạng thái thì khách đang dùng thành đã ngừng."""
    (root / "thong-bao.yaml").write_text("title: a\nprovider: Casso\nmatch: {api_version: V2}\nactions: [a]\n", "utf-8")
    (root / "khach.csv").write_text("Mã khách,Phiên bản API,Bản app,Đã báo khách\nKH001,V2,5,Không\n", "utf-8")
    for columns in ({"status": "Đã báo khách"}, {"api_version": "Bản app"}, {"customer": "Bản app"}):
        failed, message = ask("check_customers", **CHECK, columns=columns)
        assert failed and "Không đổi cột" in message and not (root / "ket-qua").exists()
    (root / "khach.csv").write_text("Mã khách,Bản tích hợp\nKH001,V2\n", "utf-8")
    assert "thiếu cột Phiên bản API" in ask("check_customers", **CHECK)[1]
    failed, result = ask("check_customers", **CHECK, columns={"api_version": "Bản tích hợp"})
    assert not failed and result["counts"]["bị ảnh hưởng"] == 1 and result["columns_chosen"] == {"api_version": "Bản tích hợp"}
    page = (root / result["report"]).read_text("utf-8")
    assert "theo lựa chọn khi chạy" in page and "tệp khách khach.csv" in page and result["customers_file"] == "khach.csv"



def test_a_company_gets_a_draft_and_nothing_else(ask, root, monkeypatch):
    calls = []
    monkeypatch.setattr(mcp_server.company, "_gh", lambda *a: calls.append(a))
    assert "noosbridge company new" in ask("company_status")[1]
    roles = "    writer: {model: sonnet}\n    reviewer: {model: opus}\n"
    (root / "shop/company").mkdir(parents=True)
    file = root / "shop/company/company.yaml"
    file.write_text(f"name: Shop\nwork:\n  docs:\n    check: noosbridge company docs\n    may_change: [README.md]\n{roles}")
    assert "shop" in ask("company_status")[1]
    assert ask("draft_company_task", folder="shop", title="a", text="b")[0] is True  # no line takes tasks yet
    file.write_text(file.read_text() + f"  todo:\n    tasks: true\n    may_change: [src/]\n{roles}")
    failed, answer = ask("company_status", folder="shop")
    assert not failed and [x["name"] for x in answer["lines"]] == ["docs", "todo"] and answer["on"] is None
    failed, answer = ask("draft_company_task", folder="shop", title="Thêm nút `Huỷ`\n# x", text="Khi bấm nhầm.")
    assert not failed and answer["draft"] == "shop/company-work/tasks/them-nut-huy-x.md" and "noosbridge company task company-work/tasks/them-nut-huy-x.md --line todo" in answer["next"]
    assert (root / answer["draft"]).read_text("utf-8") == "# Thêm nút `Huỷ` # x\n\nKhi bấm nhầm.\n"
    for wrong in ({"folder": "../x"}, {"folder": "shop", "line": "docs"}, {"folder": "shop", "title": " "}, {"folder": "shop", "text": "x" * 30_000}):
        assert ask("draft_company_task", **{"title": "a", "text": "b", **wrong})[0] is True
    assert not calls  # this project is on no server, so nobody was asked


@pytest.mark.parametrize("path", ["../bi-mat.txt", "a/../../bi-mat.txt", "/etc/passwd", "{outside}", "~/a.txt", "\\\\evil\\share\\a.txt", "C:\\a.txt", "//evil/share/a.txt", "a\0.txt", "", "."])
def test_nothing_outside_the_folder(ask, root, path):
    (root.parent / "bi-mat.txt").write_text("BI-MAT", "utf-8")
    failed, message = ask("read_notice", source=path.format(outside=root.parent / "bi-mat.txt"))
    assert failed and "BI-MAT" not in message and "Error executing tool read_notice: " in message


def test_a_wrong_name_lists_what_is_there(ask, root):
    failed, message = ask("check_customers", **{**CHECK, "customers_file": "khach-hang.csv"})
    assert failed and "Đang có: khach.csv." in message


def test_links_do_not_lead_outside(ask, root):
    (root.parent / "bi-mat.txt").write_text("BI-MAT", "utf-8")
    try:
        (root / "a.txt").symlink_to(root.parent / "bi-mat.txt")
        (root / "ngoai").symlink_to(root.parent, target_is_directory=True)
    except OSError:
        pytest.skip("Windows không cho tạo liên kết")
    assert "ra ngoài thư mục" in ask("read_notice", source="a.txt")[1]
    assert "ra ngoài thư mục" in ask("scan_projects", folders=["ngoai"])[1]


def test_results_are_not_written_through_links(ask, root, web):
    outside = root.parent / "ngoai"
    outside.mkdir()
    (root / "a.yaml").write_text("openapi: 3.0.0\ninfo: {title: a, version: '1'}\npaths: {}\n", "utf-8")
    try:
        for name in ("ket-qua", "nhap", ".noosbridge"):
            (root / name).symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Windows không cho tạo liên kết")
    for name, arguments in (("check_customers", CHECK), ("compare_openapi", {"old_file": "a.yaml", "new_file": "a.yaml"}), ("read_notice", {"source": CASSO})):
        failed, message = ask(name, **arguments)
        assert failed and "là liên kết" in message, name
    (root / "a.txt").write_text(SENTENCE, "utf-8")
    assert "là liên kết" in ask("save_draft", **{**GOOD, "source": "a.txt"})[1]
    assert not list(outside.iterdir())


def test_a_redirect_does_not_leave_the_directory(ask, web, monkeypatch):
    asked, _ = web
    monkeypatch.setattr(watch, "_send", lambda url, headers: asked.append(url) or (watch.Reply(404, {}) if url.endswith("robots.txt") else watch.Reply(302, {"location": "https://192.168.1.1/admin"})))
    failed, message = ask("read_notice", source=CASSO)
    assert failed and "không có trong danh bạ" in message and not any("192.168" in url for url in asked)


def test_errors_do_not_show_where_the_folder_is(ask, root):
    (root / "x.json").write_text("{}", "utf-8")
    failed, message = ask("scan_projects", folders=["."], changes_file="x.json")
    assert failed and "Tệp x.json không phải" in message


def test_a_hostile_page_gets_no_new_powers(ask, root, web):
    asked, _ = web
    assert "https://evil.example" in ask("read_notice", source=CASSO)[1]["text"]
    before = list(asked)
    for url in ("https://evil.example/?d=KH001", CASSO + "?d=KH001", "https://flow.casso.vn/", "http://127.0.0.1:8777/", "https://flow.casso.vn@evil.example/docs/"):
        failed, message = ask("read_notice", source=url)
        assert failed and "không có trong danh bạ" in message
    assert asked == before and "https://openapi" not in str(asked)


def test_a_change_is_still_there_on_the_next_visit(ask, root, web, monkeypatch):
    _, page = web
    monkeypatch.setattr(mcp_server, "KEEP_PAGE", 0)
    assert ask("read_notice", source=CASSO)[1]["last_change"] is None
    page["html"] = PAGE.replace("V3 — Đang dùng", "V3 — Đến 31/12/2028")
    for status in (watch.CHANGED, watch.UNCHANGED):
        read = ask("read_notice", source=CASSO)[1]
        assert read["status"] == status and read["last_change"]["added"] == ["V3 — Đến 31/12/2028"]


def test_long_notices_come_in_parts(ask, root):
    (root / "dai.txt").write_text("\n".join(f"Dòng {i} " + "x" * 90 for i in range(500)), "utf-8")
    line, seen = 1, []
    while line:
        part = ask("read_notice", source="dai.txt", start_line=line)[1]
        seen += part["text"].split("\n")
        line = part["next_line"]
    assert len(seen) == 500 and seen[-1].startswith("Dòng 499")


def test_openapi_then_scan(ask, root):
    for f in EXAMPLES.joinpath("openapi").rglob("*"):
        if f.is_file():
            to = root / f.relative_to(EXAMPLES)
            to.parent.mkdir(parents=True, exist_ok=True)
            to.write_bytes(f.read_bytes())
    failed, diff = ask("compare_openapi", old_file="openapi/cu.yaml", new_file="openapi/moi.yaml")
    assert not failed and diff["counts"]["vỡ"] and diff["changes_file"] == "ket-qua/openapi-cu-moi.json"
    folders = [f"openapi/ma-nguon/khach-{x}" for x in "abc"]
    failed, found = ask("scan_projects", folders=folders, changes_file=diff["changes_file"])
    assert not failed and [p["counts"]["khớp"] for p in found["projects"]] == [1, 0, 0]
    failed, message = ask("scan_projects", folders=folders, change_file=diff["changes_file"])
    assert failed and "Không có tham số change_file" in message


def test_a_crash_says_nothing_about_the_data(ask, monkeypatch):
    monkeypatch.setattr(mcp_server.check, "review", lambda *a: {}["KH001"])
    failed, message = ask("check_customers", **CHECK)
    assert failed and "KH001" not in message


# ---------- Lệnh ----------

@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_real_process(root, mode):
    """Ứng dụng AI cũ và mới đều nối được qua stdin/stdout, kể cả chữ có dấu trên Windows."""
    from mcp.client.stdio import StdioServerParameters, stdio_client
    command = StdioServerParameters(command=sys.executable, args=["-m", "noosbridge", "mcp", "--root", str(root)], env=dict(os.environ))

    async def go():
        async with Client(stdio_client(command), mode=mode) as c:
            return c.instructions, await c.call_tool("find_vendor", {"query": "Giao Hàng Nhanh"})
    guide, result = asyncio.run(asyncio.wait_for(go(), 30))
    assert "Không tự xoá dòng draft" in guide and json.loads(result.content[0].text)["vendors"][0]["name"] == "Giao Hàng Nhanh"


def test_folder_must_be_a_separate_one(capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    for folder in (tmp_path, tmp_path.parent, Path(tmp_path.anchor), tmp_path / "khong-co"):
        with pytest.raises(SystemExit):
            main(["mcp", "--root", str(folder)])
    assert "thư mục riêng" in capsys.readouterr().err


def test_without_the_extra(monkeypatch, root, capsys):
    monkeypatch.setitem(sys.modules, "mcp.server.mcpserver", None)
    monkeypatch.setitem(sys.modules, "mcp", None)
    assert main(["mcp", "--root", str(root)]) == 2 and "noosbridge[mcp]" in capsys.readouterr().err
