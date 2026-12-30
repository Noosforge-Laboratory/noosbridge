"""noosbridge serve: mở giao diện web trên máy này.

Máy chủ không giữ gì giữa hai lần gọi: trang gửi lại thông báo và tệp khách mỗi lần rà,
kết quả chỉ nằm trong câu trả lời. Không ghi ra đĩa, không ghi nhật ký.
"""
import datetime as dt
import errno
import json
import os
import re
import secrets
import sys
import threading
import webbrowser
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources

import yaml

from . import InputError, customers, notice, report, rules, vendors
from .company import panel
from .names import normalise, slug

HOST = "127.0.0.1"
MAX_CSV = 10 * 1024 * 1024
MAX_BODY = MAX_CSV + 1024 * 1024
TOKEN_HEADER = "X-NoosBridge-Token"
# Chỉ các đường dẫn này được phục vụ, nên không phần nào của URL chạm tới hệ thống tệp.
STATIC = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
    "/company": ("company.html", "text/html"),
    "/company.js": ("company.js", "text/javascript"),
    "/company.css": ("company.css", "text/css"),
    "/sample/thong-bao.yaml": ("sample/thong-bao.yaml", "text/plain"),
    "/sample/khach.csv": ("sample/khach.csv", "text/csv"),
}
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
                               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'; require-trusted-types-for 'script'",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
    "Referrer-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
}


class FormError(InputError):
    """Lỗi ở từng ô của biểu mẫu: tên ô -> lời nhắc."""

    def __init__(self, fields: dict[str, str]):
        super().__init__("Còn mục chưa điền đúng.")
        self.fields = fields


@contextmanager
def _at(where: str):
    """Gắn chỗ xảy ra lỗi để trang đặt lời nhắc đúng nơi."""
    try:
        yield
    except InputError as e:
        e.where = where
        raise


def _text(item: dict, key: str) -> str:
    return str(item.get(key) or "").strip()


def _to_yaml(form: dict) -> str:
    errors: dict[str, str] = {}
    title, provider = _text(form, "title"), _text(form, "provider")
    if not title:
        errors["title"] = "Nhập tiêu đề thông báo."
    if not provider:
        errors["provider"] = "Nhập tên nhà cung cấp ra thông báo."

    match: dict[str, list[str]] = {}
    for i, condition in enumerate(form["match"]):
        column = _text(condition, "column")
        values = list(dict.fromkeys(v.strip() for v in condition["values"] if v.strip()))
        if not column:
            errors[f"match-{i}"] = "Ghi tiêu đề cột trong tệp khách."
        elif column in match:
            errors[f"match-{i}"] = f"{customers.label(column)} đã có điều kiện ở trên. Nếu chỉ cần đúng một trong các giá trị, hãy ghi chung một điều kiện."
        elif not values:
            errors[f"match-{i}"] = "Nhập giá trị, hoặc xoá điều kiện này."
        else:
            match[column] = values
    if not form["match"]:
        errors["match"] = "Cần ít nhất một điều kiện."

    actions = [a.strip() for a in form["actions"] if a.strip()]
    if not actions:
        errors["actions"] = "Ghi ít nhất một việc cần làm."

    names: dict[str, dict[str, list[str]]] = {}
    for i, item in enumerate(form["names"]):
        column, alias, name = (_text(item, k) for k in ("column", "alias", "name"))
        if not alias and not name:
            continue
        if not column or not name:
            errors[f"name-{i}"] = f'Cho biết "{alias}" là nhà cung cấp nào, hoặc xoá dòng này.' if column else "Chọn cột."
            continue
        group = names.setdefault(column, {})
        name = next((n for n in group if normalise(n) == normalise(name)), name)
        aliases = group.setdefault(name, [])
        if alias and alias not in aliases and normalise(alias) != normalise(name):
            aliases.append(alias)

    if form.get("draft"):
        errors["draft"] = "Hãy so với thông báo gốc rồi đánh dấu vào đây."
    if errors:
        raise FormError(errors)
    data = {"id": _text(form, "id") or slug(title), "title": title, "provider": provider}
    for key in ("announced", "deadline"):
        if value := _text(form, key):
            try:
                data[key] = dt.date.fromisoformat(value)
            except ValueError:
                data[key] = value  # notice.parse sẽ báo lỗi
    data |= {key: _text(form, key) for key in ("source", "note") if _text(form, key)}
    data["match"] = {k: v[0] if len(v) == 1 else v for k, v in match.items()}
    data["actions"] = actions
    if names:
        data["names"] = names
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1000)


def _to_form(n: notice.Notice) -> dict:
    return {
        "id": n.id, "title": n.title, "provider": n.provider, "source": n.source or "", "note": n.note or "",
        "announced": n.announced.isoformat() if n.announced else "",
        "deadline": n.deadline.isoformat() if n.deadline else "",
        "match": [{"column": k, "values": v} for k, v in n.match.items()],
        "actions": [" ".join(a.split()) for a in n.actions],
        "names": [{"column": f, "alias": a, "name": name} for f, group in n.names.items()
                  for name, aliases in group.items() for a in aliases or [name]],
        "draft": n.draft, "quotes": n.quotes,
    }


def _review(meta: dict, raw: bytes) -> tuple[notice.Notice, rules.Review]:
    with _at("notice"):
        n = notice.parse(_to_yaml(meta["form"]))
    with _at("customers"):
        c = customers.parse(raw, list(n.match), meta["columns"])
    with _at("names"):
        return n, rules.review(n, c)


def api_open(meta: dict, raw: bytes) -> dict:
    """Tệp YAML -> biểu mẫu."""
    with _at("notice"):
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise InputError("Tệp thông báo không phải UTF-8.") from None
        return {"form": _to_form(notice.parse(text, _text(meta, "name").rpartition(".")[0] or "thong-bao", allow_draft=True))}


def api_columns(meta: dict, raw: bytes) -> dict:
    """Tiêu đề trong tệp khách, và cột nào đã nhận ra được."""
    with _at("customers"):
        header = customers.headers(raw)
        found: dict[str, list[str]] = {}
        for name in dict.fromkeys(["customer", *meta["fields"], "status"]):
            found[name] = [header[i] for i in customers.recognised(header, name)]
            if len(found[name]) > 1 and len({normalise(h) for h in found[name]}) == 1:
                raise InputError(f'Tệp có {len(found[name])} cột cùng tên "{found[name][0]}". Hãy đổi tên hoặc xoá bớt rồi chọn lại tệp.')
        # Đọc thử cả tệp để báo sớm cột chứa khóa, dòng hỏng, thay vì đợi tới lúc rà.
        picked = {n: h for n, h in meta["columns"].items() if h in header}  # lựa chọn cũ có thể thuộc về tệp trước
        chosen = {n: picked.get(n) or found[n][0] for n in ("customer", "status") if n in picked or found[n]}
        amount = None
        if "customer" in chosen:
            rows = customers.parse(raw, [], chosen).rows
            amount = len({customers.key(r.customer) or r.line for r in rows})
        return {"headers": list(dict.fromkeys(header)), "found": found, "customers": amount}


def api_review(meta: dict, raw: bytes) -> dict:
    return report.as_dict(*_review(meta, raw), dt.date.today())


def api_file(meta: dict, raw: bytes) -> dict:
    """Nội dung tệp tải về."""
    if meta["kind"] == "yaml":
        with _at("notice"):
            text = _to_yaml(meta["form"])
            return {"name": f"{notice.parse(text).id}.yaml", "text": text}
    n, review = _review(meta, raw)
    if meta["kind"] == "csv":
        return {"name": f"{n.id}-ket-qua.csv", "text": "\ufeff" + report.to_csv(n, review)}
    return {"name": f"{n.id}-bao-cao.html", "text": report.to_html(n, review, dt.date.today())}


API = {"/api/open": api_open, "/api/columns": api_columns, "/api/review": api_review, "/api/file": api_file}
API |= {path: lambda meta, raw, answer=answer: answer(meta) for path, answer in panel.API.items()}


class Server(ThreadingHTTPServer):
    allow_reuse_port = False
    allow_reuse_address = os.name != "nt"  # trên Windows, bật lên thì hai chương trình chiếm chung một cổng

    def __init__(self, port: int):
        folder = resources.files(__package__).joinpath("data/web")
        self.static = {path: (folder.joinpath(name).read_bytes(), kind) for path, (name, kind) in STATIC.items()}
        self.token = secrets.token_urlsafe(32)
        super().__init__((HOST, port), Handler)
        self.hosts = {f"{HOST}:{self.server_port}", f"localhost:{self.server_port}"}
        if self.server_port == 80:  # trình duyệt bỏ số cổng mặc định
            self.hosts |= {HOST, "localhost"}

    @property
    def url(self) -> str:
        return f"http://{HOST}:{self.server_port}/"

    def handle_error(self, request, client_address):
        _log_kind(sys.exc_info()[1])


def _log_kind(error: BaseException) -> None:
    """Chỉ in loại lỗi và chỗ xảy ra: nội dung lỗi có thể chứa dữ liệu khách."""
    if isinstance(error, (ConnectionError, TimeoutError)):  # trình duyệt đóng kết nối giữa chừng
        return
    tb = error.__traceback__
    while tb.tb_next:
        tb = tb.tb_next
    print(f"Lỗi nội bộ: {type(error).__name__} tại {os.path.basename(tb.tb_frame.f_code.co_filename)}:{tb.tb_lineno}", file=sys.stderr)


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "NoosBridge", ""
    timeout = 30

    def log_message(self, *args):
        pass

    def end_headers(self):
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        super().end_headers()

    def _reply(self, status: int, body: bytes, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, data: dict) -> None:
        self._reply(status, json.dumps(data, ensure_ascii=False).encode(), "application/json")

    def _refuse(self, status: int, message: str) -> None:
        self._json(status, {"error": message})

    def _host_ok(self) -> bool:
        # Trang lạ có thể trỏ tên miền của họ về 127.0.0.1; khi đó Host vẫn là tên miền của họ.
        if self.headers.get("Host", "").lower() in self.server.hosts:
            return True
        self._refuse(403, "Sai địa chỉ. Hãy mở đúng địa chỉ in trong cửa sổ lệnh.")
        return False

    def do_GET(self):
        if not self._host_ok():
            return
        path = self.path.partition("?")[0]
        if path == "/api/start":
            if self.headers.get("Sec-Fetch-Site", "none") not in ("none", "same-origin"):
                return self._refuse(403, "Yêu cầu đến từ trang khác.")
            return self._json(200, {
                "token": self.server.token,
                "limit": MAX_CSV,
                "labels": customers.LABELS,
                "names": {kind: sorted(vendors.names(kind), key=str.casefold) for kind in vendors.KINDS},
            })
        if path not in self.server.static:
            return self._refuse(404, "Không có trang này.")
        self._reply(200, *self.server.static[path])

    def do_POST(self):
        if not self._host_ok():
            return
        length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,12}", length):
            return self._refuse(411, "Yêu cầu thiếu độ dài.")
        if int(length) > MAX_BODY:
            return self._refuse(413, f"Tệp quá lớn. Giới hạn là {MAX_CSV // 1024 // 1024} MB.")
        # Đọc hết phần thân trước khi từ chối, nếu không trình duyệt báo mất kết nối thay vì nhận câu trả lời.
        body = self.rfile.read(int(length))
        if self.headers.get("Origin") != f"http://{self.headers['Host'].lower()}":
            return self._refuse(403, "Yêu cầu đến từ trang khác.")
        if not secrets.compare_digest(self.headers.get(TOKEN_HEADER, "").encode(), self.server.token.encode()):
            return self._refuse(403, "Phiên làm việc đã hết. Hãy tải lại trang.")
        if self.path not in API:
            return self._refuse(404, "Không có trang này.")
        # Thân yêu cầu: một dòng JSON, sau đó là nguyên văn tệp.
        head, _, raw = body.partition(b"\n")
        try:
            result = API[self.path](json.loads(head), raw)
        except InputError as e:
            return self._json(422, {"error": str(e), "where": getattr(e, "where", ""), "fields": getattr(e, "fields", {})})
        except Exception as e:
            _log_kind(e)
            return self._refuse(500, "NoosBridge gặp lỗi khi xử lý yêu cầu này. Cửa sổ lệnh có ghi chỗ xảy ra lỗi.")
        self._json(200, result)


def register(commands) -> None:
    p = commands.add_parser("serve", help="mở giao diện web, chỉ dùng được trên máy này")
    p.add_argument("--port", type=int, default=8777, help="cổng (mặc định: 8777)")
    p.add_argument("--no-browser", action="store_true", help="không tự mở trình duyệt")
    p.set_defaults(func=run)


def run(args) -> int:
    try:
        server = Server(args.port)
    except OverflowError:
        raise InputError("Cổng phải từ 1 đến 65535.") from None
    except OSError as e:
        if e.errno == errno.EADDRINUSE:
            raise InputError(f"Cổng {args.port} đang được chương trình khác dùng. Nếu NoosBridge đang mở sẵn, vào http://{HOST}:{args.port}/. "
                             f"Nếu không, chạy lại với --port và một số khác, ví dụ --port {args.port % 65535 + 1}.") from None
        raise InputError(f"Không mở được cổng {args.port}: {e.strerror}.") from None
    print(f"NoosBridge đang mở tại {server.url}\nChỉ máy này vào được. Nhấn Ctrl+C để dừng.", flush=True)
    if not args.no_browser:  # luồng riêng, vì trình duyệt dạng chữ chỉ trả lại quyền điều khiển khi đóng
        threading.Thread(target=webbrowser.open, args=(server.url,), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nĐã dừng.")
    finally:
        server.server_close()
    return 0
