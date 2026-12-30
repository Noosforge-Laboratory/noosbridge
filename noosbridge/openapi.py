"""noosbridge openapi: so hai bản OpenAPI 3.x hoặc Swagger 2.0, tìm thay đổi làm hỏng mã đang gọi API.

Đường dẫn được ghép theo vị trí tham số, nên /orders/{id} và /orders/{orderId} là một.

"vỡ": lời gọi cũ sẽ lỗi, hoặc mã cũ đọc sai kết quả.
  - mất đường dẫn, phương thức, máy chủ hay đường dẫn gốc; cách xác thực cũ không còn được nhận
  - yêu cầu: tham số có vẻ đổi tên hoặc đổi chỗ; thêm tham số, trường, thân yêu cầu bắt buộc;
    kiểu dữ liệu không còn nhận giá trị cũ; bỏ giá trị enum; bỏ content type
  - kết quả: mất trường, mã thành công hoặc content type; kiểu dữ liệu có thể ra giá trị lạ
"cần xem": tuỳ mã của bạn có dùng tới hay không.
  - thao tác, tham số, trường mới bị đánh dấu deprecated (kèm x-sunset nếu có)
  - đường dẫn thêm hoặc bớt dấu / ở cuối
  - yêu cầu: bỏ tham số hoặc trường mà không thấy tên thay thế; không còn nhận null; thêm enum; đổi format
  - kết quả: thêm giá trị enum; trường có thể vắng mặt hoặc null; đổi format; thêm mã thành công;
    mất mã lỗi, mất header; mọi thay đổi trong thân của mã lỗi
"chưa so được": $ref ra tệp khác hoặc hỏng; và khi hai bản khác nhau ở oneOf, anyOf, not, discriminator,
  minLength, pattern, default, style, encoding, tham số của content type (version=1), callbacks, webhooks,
  header Accept, Content-Type, Authorization khai báo như tham số trong OpenAPI 3 (chuẩn quy định bỏ qua).
  Mục này không có nghĩa là an toàn.
Không xét: phần mô tả, ví dụ, operationId và các mục x-* khác x-sunset, x-nullable.

Đây là bản nhỏ, có sẵn trong NoosBridge. Cần phủ đầy đủ, hãy dùng oasdiff: https://github.com/oasdiff/oasdiff
"""
import argparse
import difflib
import itertools
import json
import math
import re
import reprlib
from collections import Counter, deque
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from urllib.parse import unquote, urlsplit

import yaml

from . import InputError

BREAK, REVIEW, SKIPPED = "vỡ", "cần xem", "chưa so được"
METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
ANNOTATIONS = {"description", "title", "summary", "example", "examples", "externalDocs", "xml", "$comment"}
NAME_MAPS = {"properties", "patternProperties", "dependentSchemas", "$defs", "definitions", "encoding"}  # khoá là tên do người viết đặt
RAW = {"enum", "const", "default"}
UNIONS = {"oneOf", "anyOf"}
SCHEMA_KEYS = {"$ref", "allOf", "type", "nullable", "x-nullable", "properties", "items", "additionalProperties", "format",
               "readOnly", "writeOnly", "deprecated", "enum", "const", "$defs", "definitions"}
RESERVED_HEADERS = {"accept", "content-type", "authorization"}
PARAM_KEYS = {"name", "in", "required", "schema", "content", "deprecated", *ANNOTATIONS}
MAX_REPEATS, MAX_NODES = 3, 20_000  # mỗi thao tác
MAX_EXPANDED = 20_000_000


def clean(value) -> str:
    """Chữ lấy từ tệp của người khác, có thể chứa ký tự điều khiển cửa sổ lệnh."""
    if isinstance(value, (dict, list)):  # tệp vài KB có thể tham chiếu lồng nhau thành chuỗi hàng GB
        value = reprlib.repr(value)
    return "".join(c if c.isprintable() else " " for c in str(value))


def _word(value) -> str:
    return str(value) if isinstance(value, (str, int, float)) else ""


def _show(value) -> str:
    return clean(value)[:80]


# --- Đọc tệp ---

_Base = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class _Loader(_Base):
    """YAML 1.2 như OpenAPI yêu cầu: NO và on là chữ, ngày tháng là chữ, khoá luôn là chữ (200 -> "200")."""

    def construct_mapping(self, node, deep=False):
        return {k if isinstance(k, str) else str(k): v for k, v in super().construct_mapping(node, deep).items()}


_BOOL, _TIME = "tag:yaml.org,2002:bool", "tag:yaml.org,2002:timestamp"
_Loader.yaml_implicit_resolvers = {
    first: [(tag, rx) for tag, rx in found if tag not in (_BOOL, _TIME)] for first, found in _Base.yaml_implicit_resolvers.items()
}
_Loader.add_implicit_resolver(_BOOL, re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF"))


def _refuse_bombs(root, name: str) -> None:
    """Alias của YAML dùng chung nút: một tệp vài dòng có thể mở ra hàng tỉ nút, hoặc chứa chính nó."""
    sizes: dict[int, int] = {}

    def size(node) -> int:
        if not isinstance(node, (dict, list)):
            return 1
        if id(node) not in sizes:
            sizes[id(node)] = MAX_EXPANDED  # gặp lại khi chưa tính xong nghĩa là alias trỏ vòng
            sizes[id(node)] = 1 + sum(map(size, node.values() if isinstance(node, dict) else node))
        return sizes[id(node)]

    if size(root) >= MAX_EXPANDED:
        raise InputError(f"Tệp {name} dùng alias YAML trỏ vòng hoặc mở ra quá lớn.")


def load(path: Path) -> "Spec":
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except OSError as e:
        raise InputError(f"Không đọc được tệp {path}: {e.strerror}.") from None
    except UnicodeDecodeError:
        raise InputError(f"Tệp {path} không phải UTF-8.") from None
    return parse(text, path.name)


def parse(text: str, name: str) -> "Spec":
    try:
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = yaml.load(text, _Loader)
            _refuse_bombs(data, name)
    except (yaml.YAMLError, ValueError) as e:
        raise InputError(f"Tệp {name} không phải JSON hoặc YAML hợp lệ: {e}") from None
    except RecursionError:
        raise InputError(f"Tệp {name} lồng nhau quá sâu.") from None
    version = str((data.get("openapi") or data.get("swagger") or "") if isinstance(data, dict) else "")
    if not version.startswith("3." if isinstance(data, dict) and "openapi" in data else "2"):
        raise InputError(f"Tệp {name} không phải OpenAPI 3.x hoặc Swagger 2.0 (thiếu mục openapi hoặc swagger ở đầu tệp).")
    if not isinstance(data.get("paths") or {}, dict):
        raise InputError(f"Tệp {name}: mục paths sai cấu trúc.")
    return Spec(data, name)


# --- Đưa hai định dạng về một mô hình chung ---

@dataclass
class View:
    """Một schema sau khi đã mở $ref và gộp allOf."""
    types: frozenset | None = None
    nullable: bool = False
    props: dict = field(default_factory=dict)
    required: set = field(default_factory=set)
    enum: list | None = None
    format: str | None = None
    items: object = None
    extra: object = None                         # additionalProperties
    flags: set = field(default_factory=set)      # readOnly, writeOnly, deprecated
    other: dict = field(default_factory=dict)    # từ khoá không có quy tắc riêng
    problems: list = field(default_factory=list)
    pieces: int = 0


@dataclass
class Param:
    name: str
    place: str
    required: bool
    deprecated: bool
    schema: object
    rest: dict
    ignored: bool = False  # OpenAPI 3 quy định bỏ qua khai báo này


@dataclass
class Response:
    content: dict  # content type -> (schema, phần còn lại như encoding)
    headers: dict
    rest: dict


@dataclass
class Operation:
    params: dict
    body: tuple[bool, dict] | None  # (bắt buộc, content như trên)
    responses: dict
    security: list | None
    deprecated: bool
    sunset: str | None
    rest: dict
    problems: list


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _list(value) -> list:
    return value if isinstance(value, list) else []


def _rest(node: dict, known) -> dict:
    return {k: v for k, v in node.items() if k not in known and not k.startswith("x-")}


def _media(name: str) -> str:
    """Giữ lại tham số như version=1, trừ charset."""
    kind, *params = (p.strip().lower() for p in name.split(";"))
    return ";".join([kind, *sorted(p for p in params if p and not p.startswith("charset"))])


def _kind(media: str) -> str:
    return media.split(";")[0]


def _content(node) -> dict:
    return {_media(m): (_dict(c).get("schema"), _rest(_dict(c), ANNOTATIONS | {"schema"})) for m, c in _dict(node).items()}


def _json_type(value) -> str:
    for kind, name in ((bool, "boolean"), (int, "integer"), (float, "number"), (str, "string"), (list, "array")):
        if isinstance(value, kind):
            return name
    return "object"


def _narrow(a: frozenset, b: frozenset) -> frozenset:
    """Giao của hai tập kiểu; integer nằm trong number."""
    return a & b | {t for x, y in ((a, b), (b, a)) for t in x if t == "integer" and "number" in y}


def _blank(template: str) -> str:
    """Bỏ tên tham số: /orders/{id} -> /orders/{}"""
    return re.sub(r"\{[^{}]*\}", "{}", template)


def shape(template: str) -> str:
    return _blank(template).rstrip("/") or "/"


class Spec:
    def __init__(self, data: dict, file: str):
        self.data, self.file = data, clean(file)
        self.swagger = "openapi" not in data
        info = _dict(data.get("info"))
        self.title, self.version = clean(info.get("title") or file), clean(info.get("version") or "")
        self.paths = {"/" + k.lstrip("/"): v for k, v in (data.get("paths") or {}).items() if not k.startswith("x-")}
        self.free: list[str] = []  # giá trị mặc định của các biến được giữ nguyên trong địa chỉ máy chủ
        self.bases = self._bases()
        self._views: dict[int, tuple[View, object]] = {}

    def _bases(self) -> list[tuple[str, str, str]]:
        """(giao thức, tên miền, đường dẫn gốc). Phần nào tệp không ghi thì để trống."""
        if self.swagger:
            if not self.data.get("host") and not self.data.get("basePath"):
                return []
            host, base = _word(self.data.get("host")).lower(), _word(self.data.get("basePath")).rstrip("/")
            return [(str(s).lower(), host, base) for s in _list(self.data.get("schemes")) or [""]]
        found = []
        for server in _list(self.data.get("servers")):
            for url in self._addresses(_word(_dict(server).get("url")), _dict(_dict(server).get("variables"))):
                try:
                    parts = urlsplit(url)
                except ValueError:
                    continue
                found.append((parts.scheme.lower(), parts.netloc.rpartition("@")[2].lower(), parts.path.rstrip("/")))
        return list(dict.fromkeys(found))

    def _addresses(self, url: str, variables: dict) -> list[str]:
        """Biến có enum: mở ra từng giá trị. Biến là một phần tên miền, như {shop}.x.vn: giữ nguyên, vì mỗi khách một giá trị."""
        host = re.sub(r"^\w+://", "", url).split("/")[0].split(":")[0]
        options = {}
        for name, var in variables.items():
            slot, default = "{%s}" % name, str(_dict(var).get("default", ""))
            values = [str(v) for v in _list(_dict(var).get("enum"))]
            if not values and slot in host and slot != host:
                self.free.append(default)
                continue
            options[slot] = list(dict.fromkeys([v for v in (*values, default) if v])) or [slot]
        if math.prod(map(len, options.values())) > 100:
            self.free.append(json.dumps(variables, sort_keys=True, default=str))
            options = {slot: values[-1:] for slot, values in options.items()}
        urls = []
        for values in itertools.product(*options.values()):
            chosen = dict(zip(options, values))
            urls.append(re.sub(r"\{[^{}]*\}", lambda m: chosen.get(m[0], m[0]), url))
        return urls

    def target(self, ref: str):
        """Trả về (nút được trỏ tới, lý do không đọc được)."""
        if not ref.startswith("#/"):
            return None, f"$ref ra ngoài tệp hoặc không hỗ trợ: {_show(ref)}"
        node = self.data
        for part in unquote(ref[2:]).split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            if isinstance(node, dict) and part in node:
                node = node[part]
            elif isinstance(node, list) and part.isdecimal() and int(part) < len(node):
                node = node[int(part)]
            else:
                return None, f"$ref không có trong tệp: {_show(ref)}"
        return node, None

    def deref(self, node, siblings: bool = False):
        """Đi theo $ref. siblings=True: dừng lại khi cạnh $ref còn mục khác, vì khi đó $ref chưa phải là tất cả."""
        seen = set()
        while isinstance(node, dict) and isinstance(node.get("$ref"), str):
            if siblings and set(node) - ANNOTATIONS - {"$ref"}:
                return node, "cạnh $ref còn mục khác"
            if id(node) in seen:
                return node, f"$ref trỏ vòng: {_show(node['$ref'])}"
            seen.add(id(node))
            target, problem = self.target(node["$ref"])
            if problem:
                return node, problem
            node = target
        return node, None

    def path_item(self, node) -> tuple[dict, str | None]:
        """Mục đường dẫn có thể vừa trỏ $ref vừa tự khai báo thêm thao tác, nên phải gộp cả hai."""
        merged, seen, problem = {}, set(), None
        while isinstance(node, dict) and isinstance(node.get("$ref"), str) and not problem:
            merged = {**node, **merged}
            seen.add(id(node))
            node, problem = self.target(node["$ref"])
            if id(node) in seen:
                problem = f"$ref trỏ vòng: {_show(merged['$ref'])}"
        if not problem and not isinstance(node, dict):
            problem = "sai cấu trúc"
        merged = {**_dict(node), **merged}
        merged.pop("$ref", None)
        return merged, problem

    def view(self, node) -> View:
        if id(node) not in self._views:
            v = View()
            self._collect(node, v, ())
            if v.types is None:
                v.types = (frozenset({"object"}) if v.props else frozenset({"array"}) if v.items is not None
                           else frozenset(map(_json_type, v.enum)) if v.enum else None)
            self._views[id(node)] = v, node  # giữ node để id không bị dùng lại
        return self._views[id(node)][0]

    def _collect(self, node, v: View, seen: tuple) -> None:
        if node is True:
            return
        v.pieces += 1
        if not isinstance(node, dict) or id(node) in seen or v.pieces > 300:
            v.problems.append("schema sai cấu trúc hoặc cấm mọi giá trị" if not isinstance(node, dict)
                              else "allOf hoặc $ref trỏ vòng về chính nó" if id(node) in seen else "allOf quá lớn")
            return
        seen = (*seen, id(node))
        if isinstance(node.get("$ref"), str):
            target, problem = self.target(node["$ref"])
            if problem:
                v.problems.append(problem)
            else:
                self._collect(target, v, seen)
        for sub in _list(node.get("allOf")):
            self._collect(sub, v, seen)
        for word in UNIONS & set(node):
            branches = _list(node[word])
            real = [b for b in branches if _dict(b).get("type") != "null"]
            v.nullable |= len(real) < len(branches)
            if len(real) == 1:  # cách viết "X hoặc null" của OpenAPI 3.1
                self._collect(real[0], v, seen)
            else:
                v.other.setdefault(word, []).append(real)

        kinds = frozenset(str(t) for t in _list(node.get("type")) or [node.get("type")] if t is not None)
        v.nullable |= node.get("nullable") is True or node.get("x-nullable") is True or "null" in kinds
        kinds = kinds - {"null"} or kinds
        style = node.get("format")
        if "file" in kinds:  # cách ghi của Swagger 2.0 cho string/binary
            kinds, style = kinds - {"file"} | {"string"}, "binary"
        if kinds:
            v.types = kinds if v.types is None else _narrow(v.types, kinds)
            if not v.types:
                v.problems.append("allOf có các kiểu dữ liệu mâu thuẫn")
        enum = [node["const"]] if "const" in node else node.get("enum")
        if isinstance(enum, list):
            v.nullable |= None in enum
            enum = [e for e in enum if e is not None]
            v.enum = enum if v.enum is None else [e for e in v.enum if e in enum]
        for name, sub in _dict(node.get("properties")).items():
            v.props[name] = {"allOf": [v.props[name], sub]} if name in v.props else sub
        if isinstance(node.get("required"), list):
            v.required |= {str(r) for r in node["required"]}
        elif "required" in node:
            v.other.setdefault("required", []).append(node["required"])
        if isinstance(node.get("items"), (dict, bool)):
            v.items = node["items"] if v.items is None else {"allOf": [v.items, node["items"]]}
        elif "items" in node:
            v.other.setdefault("items", []).append(node["items"])
        # Chỉ phần đầu tiên của allOf có quy tắc riêng. Phần sau vào other để ít nhất được liệt kê khi khác nhau.
        if (extra := node.get("additionalProperties")) not in (None, True, {}):
            if v.extra is None:
                v.extra = extra
            else:
                v.other.setdefault("additionalProperties", []).append(extra)
        if style and v.format is None:
            v.format = str(style)
        elif style and str(style) != v.format:
            v.other.setdefault("format", []).append(str(style))
        v.flags |= {f for f in ("readOnly", "writeOnly", "deprecated") if node.get(f) is True}
        for word, value in _rest(node, SCHEMA_KEYS | ANNOTATIONS | UNIONS | {"required", "items"}).items():
            v.other.setdefault(word, []).append(value)

    def operation(self, template: str, item: dict, method: str) -> Operation:
        op, problems = _dict(item.get(method)), []

        def read(node, where: str) -> dict:
            node, problem = self.deref(node)
            if problem or not isinstance(node, dict):
                problems.append((where, problem or "sai cấu trúc"))
                return {}
            return node

        order = re.findall(r"\{([^{}]*)\}", template)
        params, form, body = {}, [], None
        consumes = [_media(str(m)) for m in _list(op.get("consumes", self.data.get("consumes")))]
        for raw in [*_list(item.get("parameters")), *_list(op.get("parameters"))]:
            p = read(raw, "request")
            name, place = str(p.get("name") or ""), str(p.get("in") or "")
            if place == "body":
                body = p.get("required") is True, {m: (p.get("schema"), {}) for m in consumes or ["*/*"]}
            elif place == "formData":
                form = [f for f in form if f.get("name") != name] + [p]
            elif place:
                inline = {k: v for k, v in p.items() if k not in PARAM_KEYS and k not in ("collectionFormat", "allowEmptyValue")}
                content = _content(p.get("content"))
                key = order.index(name) if place == "path" and name in order else name.lower() if place == "header" else name
                params[place, key] = Param(
                    name, place, p.get("required") is True, p.get("deprecated") is True,
                    inline if self.swagger else p.get("schema", next(iter(content.values()))[0] if content else True),
                    {**_rest(p, PARAM_KEYS | (set(inline) if self.swagger else set())), **({"content": sorted(content)} if content else {})},
                    not self.swagger and place == "header" and name.lower() in RESERVED_HEADERS)
        if form:
            fields = {str(f.get("name")): {k: v for k, v in f.items() if k not in PARAM_KEYS} for f in form}
            needed = [str(f.get("name")) for f in form if f.get("required") is True]
            kind = "multipart/form-data" if any(f.get("type") == "file" for f in form) else "application/x-www-form-urlencoded"
            schema = {"type": "object", "properties": fields, "required": needed}
            body = bool(needed), {m: (schema, {}) for m in consumes or [kind]}
        if op.get("requestBody") is not None:
            raw = read(op["requestBody"], "request.body")
            if raw:
                body = raw.get("required") is True, _content(raw.get("content"))

        produces = [_media(str(m)) for m in _list(op.get("produces", self.data.get("produces")))]
        responses = {}
        for code, raw in _dict(op.get("responses")).items():
            if code.startswith("x-"):
                continue
            r = read(raw, f"response.{code}")
            content = _content(r.get("content"))
            if r.get("schema") is not None:
                content = {m: (r["schema"], {}) for m in produces or ["*/*"]}
            headers = {str(h).lower(): v for h, v in _dict(r.get("headers")).items()}
            responses[code if code == "default" else code.upper()] = Response(content, headers, _rest(r, ANNOTATIONS | {"content", "headers", "schema"}))
        sunset = op.get("x-sunset") or item.get("x-sunset")
        known = {"parameters", "requestBody", "responses", "security", "deprecated", "consumes", "produces", "schemes", "tags", "operationId"}
        rest = {**{k: item[k] for k in ("servers",) if k in item}, **_rest(op, known | ANNOTATIONS)}
        if "schemes" in op:
            rest["schemes"] = op["schemes"]
        return Operation(params, body, responses, op.get("security"), op.get("deprecated") is True,
                         _show(sunset) if sunset else None, rest, problems)

    def schemes(self) -> dict:
        return _dict(self.data.get("securityDefinitions") if self.swagger else _dict(self.data.get("components")).get("securitySchemes"))

    def access(self, security) -> list[frozenset]:
        """Các cách xác thực được nhận; tập rỗng nghĩa là không cần xác thực."""
        security = self.data.get("security") if security is None else security
        ways = []
        for need in _list(security):
            way = set()
            for name, scopes in _dict(need).items():
                s, _ = self.deref(self.schemes().get(name))
                s = _dict(s)
                kind = str(s.get("type") or f"{name} (không có định nghĩa)")
                if kind == "apiKey":
                    kind = f"khoá ở {s.get('in')} {str(s.get('name')).lower() if s.get('in') == 'header' else s.get('name')}"
                elif kind in ("http", "basic"):
                    kind = f"http {str(s.get('scheme') or 'basic').lower()}"
                way |= {_show(kind), *(_show(f"{kind} quyền {scope}") for scope in _list(scopes))}
            ways.append(frozenset(way))
        return ways or [frozenset()]


# --- So sánh ---

class Diff:
    def __init__(self, old: Spec, new: Spec):
        self.old, self.new = old, new
        self.changes: list[dict] = []
        self.skipped: list[dict] = []
        self._said: set = set()
        self._same: dict[tuple, bool] = {}
        self._alive: list = []  # giữ các nút đã so, để id của chúng không bị dùng lại
        self.path = self.new_path = self.method = None
        self.soft = False  # đang ở phần mà mã gọi API hiếm khi phụ thuộc (thân của mã lỗi)
        self.queue: deque = deque()  # đi theo chiều rộng, để chỗ được báo là chỗ gần gốc nhất
        self.visits: Counter = Counter()
        self._run()

    def add(self, severity: str, rule: str, where: str, message: str, sunset: str | None = None, server: str | None = None) -> None:
        entry = {
            "severity": REVIEW if self.soft else severity, "rule": rule, "method": self.method, "path": self.path,
            "new_path": self.new_path if self.new_path != self.path else None,
            "where": clean(where), "message": clean(message), "sunset": sunset, "server": server,
        }
        self._once(self.changes, entry)

    def skip(self, where: str, message: str) -> None:
        self._once(self.skipped, {"method": self.method, "path": self.path, "where": clean(where), "message": clean(message)})

    def _once(self, into: list, entry: dict) -> None:
        key = tuple(entry.values())  # cùng schema dưới nhiều content type chỉ báo một lần
        if key not in self._said:
            self._said.add(key)
            into.append(entry)

    def same(self, a, b) -> bool:
        """Giống hệt sau khi mở $ref, bỏ qua mô tả. Dùng vòng lặp vì schema thật có thể nối nhau hàng nghìn tầng."""
        todo, seen = [(a, b, False)], set()
        first = (id(a), id(b), False)
        if first in self._same:
            return self._same[first]
        self._alive.append((a, b))
        while todo:
            a, b, names = todo.pop()
            if not names:
                (a, bad_a), (b, bad_b) = self.old.deref(a, siblings=True), self.new.deref(b, siblings=True)
                if bad_a or bad_b:
                    self._same[first] = False
                    return False
            key = (id(a), id(b), names)
            if key in seen or self._same.get(key):
                continue
            equal = type(a) is type(b)
            if equal and isinstance(a, dict):
                seen.add(key)
                keys = [set(n) if names else set(n) - ANNOTATIONS for n in (a, b)]
                equal = keys[0] == keys[1]
                for k in keys[0] if equal else ():
                    if k in RAW and not names:
                        equal = equal and a[k] == b[k]
                    else:
                        todo.append((a[k], b[k], not names and k in NAME_MAPS))
            elif equal and isinstance(a, list):
                equal = len(a) == len(b)
                todo.extend((x, y, False) for x, y in zip(a, b))
            elif equal:
                equal = a == b
            if not equal or self._same.get(key) is False:
                self._same[first] = False
                return False
        self._same.update(dict.fromkeys({first, *seen}, True))
        return True

    def schema(self, old, new, side: str, where: str, above: tuple = (), text: bool = False) -> None:
        """Xếp hàng một cặp schema để so.

        above: các cặp chứa cặp này, để nhận ra kiểu dữ liệu đệ quy.
        text: giá trị đi dưới dạng chữ (query, header, form), nên nơi nhận string cũng nhận số.
        """
        if (old is None) != (new is None):
            self.skip(where, f"chỉ bản {'mới' if old is None else 'cũ'} mô tả nội dung")
        if old is not None and new is not None and not self.same(old, new):
            self.queue.append((old, new, side, where, above, text, self.soft))

    def _drain(self) -> None:
        soft = self.soft
        while self.queue:
            *pair, self.soft = self.queue.popleft()
            self._compare(*pair)
        self.soft = soft

    def _compare(self, old, new, side: str, where: str, above: tuple, text: bool) -> None:
        (plain_old, bad), (plain_new, bad_too) = self.old.deref(old, siblings=True), self.new.deref(new, siblings=True)
        old, new = old if bad else plain_old, new if bad_too else plain_new
        pair = id(old), id(new)
        if pair in above:
            return
        # Schema thật nối nhau chằng chịt: mở hết mọi nhánh thì số chỗ tăng theo cấp số nhân.
        self.visits[pair, side] += 1
        self.visits[None] += 1
        if self.visits[pair, side] > MAX_REPEATS:
            return self.skip("", f"có kiểu dữ liệu lặp lại ở nhiều chỗ, chỉ báo {MAX_REPEATS} chỗ đầu")
        if self.visits[None] > MAX_NODES:
            return self.skip("", "thao tác này quá lớn, phần còn lại chưa so")
        above = (*above, pair)
        a, b = self.old.view(old), self.new.view(new)
        if problems := dict.fromkeys(a.problems + b.problems):
            return self.skip(where, "; ".join(problems))

        request = side == "request"
        if a.types and b.types:
            sent, expected = (a.types, b.types) if request else (b.types, a.types)
            fits = set(expected) | ({"integer"} if "number" in expected else set())
            if text and "string" in expected:
                fits |= {"integer", "number", "boolean"}
            if sent - fits:
                return self.add(BREAK, "type-changed", where, f"kiểu dữ liệu đổi từ {'/'.join(sorted(a.types))} thành {'/'.join(sorted(b.types))}")
        elif (a.types or b.types) and not UNIONS & {*a.other, *b.other}:
            self.skip(where, f"chỉ bản {'cũ' if a.types else 'mới'} ghi kiểu dữ liệu")
        if request and a.nullable and not b.nullable:
            self.add(REVIEW, "null-refused", where, "không còn nhận null")
        if not request and b.nullable and not a.nullable:
            self.add(REVIEW, "null-possible", where, "nay có thể trả về null")
        if (b.format if request else a.format) and a.format != b.format:
            self.add(REVIEW, "format-changed", where, f"format đổi từ {a.format or 'không ghi'} thành {b.format or 'không ghi'}")
        self._enum(a, b, request, where)

        unclear = False
        for word in sorted({*a.other, *b.other}):
            x, y = a.other.get(word), b.other.get(word)
            if x and y and self.same(x, y):
                continue
            if word in UNIONS and (pairs := self._branches(x, y)) is not None:
                for one, other in pairs:
                    self.schema(one, other, side, where, above, text)
                continue
            unclear |= word in UNIONS
            simple = all(v is None or (len(v) == 1 and not isinstance(v[0], (dict, list))) for v in (x, y))
            self.skip(where, f"{word} đổi từ {_show(x[0]) if x else 'không ghi'} thành {_show(y[0]) if y else 'không ghi'}" if simple
                      else f"{word} ở hai bản khác nhau hoặc có phần không đọc được")
        self._fields(a, b, side, where, above, text, unclear)
        if a.items is not None and b.items is not None:
            self.schema(a.items, b.items, side, f"{where}[]", above, text)
        elif (a.items is not None or b.items is not None) and a.types == b.types:
            self.skip(where, f"chỉ bản {'mới' if a.items is None else 'cũ'} mô tả phần tử của mảng")
        if isinstance(a.extra, dict) and isinstance(b.extra, dict):
            self.schema(a.extra, b.extra, side, f"{where}.*", above, text)
        elif isinstance(a.extra, dict) or isinstance(b.extra, dict):
            self.skip(where, "additionalProperties ở hai bản khác nhau")
        elif request and b.extra is False and a.extra is not False:
            self.add(REVIEW, "extra-fields-refused", where, "không còn nhận trường ngoài danh sách")

    def _branches(self, x: list | None, y: list | None) -> list | None:
        """Ghép nhánh của oneOf/anyOf: nhánh cùng $ref, rồi cặp duy nhất còn lại. None: không ghép được chắc chắn."""
        if not x or not y or len(x) != 1 or len(y) != 1 or len(x[0]) != len(y[0]):
            return None
        before, after, pairs = list(x[0]), list(y[0]), []
        for match in (self.same, lambda a, b: _dict(a).get("$ref") is not None and a == b):
            for a in list(before):
                b = next((b for b in after if match(a, b)), None)
                if b is not None:
                    before.remove(a)
                    after.remove(b)
                    pairs.append((a, b))
        return pairs + list(zip(before, after)) if len(before) <= 1 else None

    def _enum(self, a: View, b: View, request: bool, where: str) -> None:
        before, after = ([str(e) if v.types == {"string"} else json.dumps(e, ensure_ascii=False, sort_keys=True) for e in v.enum]
                         if v.enum is not None else None for v in (a, b))
        if request and after is not None:
            if before is None:
                self.add(REVIEW, "enum-added", where, f"nay chỉ nhận: {_show(', '.join(after))}")
            elif gone := [e for e in before if e not in after]:
                self.add(BREAK, "enum-value-removed", where, f"không còn nhận giá trị: {_show(', '.join(gone))}")
        if not request and before is not None:
            if after is None:
                self.add(REVIEW, "enum-opened", where, "không còn giới hạn danh sách giá trị")
            elif fresh := [e for e in after if e not in before]:
                self.add(REVIEW, "enum-value-added", where, f"có thể trả về giá trị mới: {_show(', '.join(fresh))}")

    def _fields(self, a: View, b: View, side: str, where: str, above: tuple, text: bool, unclear: bool) -> None:
        request = side == "request"
        hidden = "readOnly" if request else "writeOnly"
        before = {n: s for n, s in a.props.items() if hidden not in self.old.view(s).flags}
        after = {n: s for n, s in b.props.items() if hidden not in self.new.view(s).flags}
        if request and not unclear and bool(a.props) == bool(b.props):
            for name in sorted(b.required - a.required - set(b.props)):  # bắt buộc mà không được mô tả
                self.add(BREAK, "required-field-added", f"{where}.{name}", f'thêm trường bắt buộc "{name}", bản mới không mô tả trường này')
        if not request and not unclear and bool(a.props) == bool(b.props):
            for name in sorted(a.required - b.required - set(a.props)):
                self.add(REVIEW, "field-now-optional", f"{where}.{name}", f'trường "{name}" có thể không còn được trả về')
        if bool(a.props) != bool(b.props):
            harmless = not a.props and not (request and b.required)  # mới chỉ mô tả thêm
            if not unclear and not harmless:
                self.skip(where, f"chỉ bản {'cũ' if a.props else 'mới'} mô tả các trường")
            return
        # Khi oneOf/anyOf đã khác, trường "mất" có thể chỉ được dời vào một nhánh, nên không kết luận.
        for name in () if unclear else [n for n in before if n not in after]:
            twin = _twin(name, {n: self.new.view(s).types for n, s in after.items() if n not in before}, self.old.view(before[name]).types)
            hint = f', có vẻ đổi tên thành "{twin}"' if twin else ""
            if request:
                self.add(BREAK if twin or b.extra is False else REVIEW, "request-field-removed", f"{where}.{name}", f'không còn nhận trường "{name}"{hint}')
            else:
                self.add(BREAK, "response-field-removed", f"{where}.{name}", f'kết quả không còn trường "{name}"{hint}')
        for name, sub in after.items():
            spot = f"{where}.{name}"
            if name not in before:
                if request and name in b.required - a.required and not unclear:
                    self.add(BREAK, "required-field-added", spot, f'thêm trường bắt buộc "{name}"')
                continue
            if request and name in b.required - a.required:
                self.add(BREAK, "field-now-required", spot, f'trường "{name}" trở thành bắt buộc')
            if not request and name in a.required - b.required:
                self.add(REVIEW, "field-now-optional", spot, f'trường "{name}" có thể không còn được trả về')
            if "deprecated" in self.new.view(sub).flags - self.old.view(before[name]).flags:
                self.add(REVIEW, "field-deprecated", spot, f'trường "{name}" bị đánh dấu ngừng dùng')
            self.schema(before[name], sub, side, spot, above, text)

    def _contents(self, old: dict, new: dict, side: str, where: str, text: bool = False) -> None:
        for media, (schema, rest) in old.items():
            kind = _kind(media)
            near = [m for m in new if _kind(m) == kind] + [m for m in new if fnmatchcase(kind, _kind(m)) or fnmatchcase(_kind(m), kind)]
            if not near:
                verb = "nhận" if side == "request" else "trả về"
                self.add(BREAK, "media-type-removed", where, f"không còn {verb} {media}" + (f", nay là {', '.join(new)}" if new else ", nay không có nội dung"))
                continue
            match = media if media in new else near[0]
            if match.partition(";")[2] != media.partition(";")[2]:
                self.skip(where, f"content type đổi từ {media} thành {match}")
            if not self.same(rest, new[match][1]):
                self.skip(where, f"{', '.join(sorted({*rest, *new[match][1]}))} ở hai bản khác nhau")
            self.schema(schema, new[match][0], side, where, text="form" in kind)

    def _params(self, a: Operation, b: Operation) -> None:
        ignored = {k for op in (a, b) for k, p in op.params.items() if p.ignored}
        for key in sorted(ignored):
            p, q = a.params.get(key), b.params.get(key)
            if p is None or q is None or p.required != q.required or not self.same(p.schema, q.schema):
                self.skip(f"request.header.{(p or q).name}", "khai báo header này khác nhau. OpenAPI 3 quy định bỏ qua khai báo kiểu này, hãy xem lại cách xác thực")
        a, b = ({k: p for k, p in op.params.items() if k not in ignored} for op in (a, b))
        for key, p in a.items():
            where = f"request.{p.place}.{p.name}"
            q = b.get(key)
            if q is None:
                if p.place == "path":
                    self.skip(where, "bản mới không mô tả tham số đường dẫn này")
                    continue
                fresh = {k: v for k, v in b.items() if k not in a}
                moved = next((v for v in fresh.values() if v.name.lower() == p.name.lower()), None)
                twin = _twin(p.name, {v.name: self.new.view(v.schema).types for v in fresh.values() if v.place == p.place}, self.old.view(p.schema).types)
                if moved:
                    self.add(BREAK, "param-moved", where, f'tham số "{p.name}" chuyển từ {p.place} sang {moved.place}')
                elif twin:
                    self.add(BREAK, "param-renamed", where, f'không còn tham số "{p.name}", có vẻ đổi tên thành "{twin}"')
                else:
                    self.add(REVIEW, "param-removed", where, f'không còn tham số "{p.name}"')
                continue
            if q.required and not p.required and p.place != "path":
                self.add(BREAK, "param-now-required", where, f'tham số "{p.name}" trở thành bắt buộc')
            if q.deprecated and not p.deprecated:
                self.add(REVIEW, "param-deprecated", where, f'tham số "{p.name}" bị đánh dấu ngừng dùng')
            if not self.same(p.rest, q.rest):
                self.skip(where, f"cách ghi tham số khác nhau: {', '.join(sorted({*p.rest, *q.rest}))}")
            self.schema(p.schema, q.schema, "request", where, text=True)
        for key, q in b.items():
            if key not in a and q.required and q.place != "path":
                self.add(BREAK, "required-param-added", f"request.{q.place}.{q.name}", f'thêm tham số bắt buộc "{q.name}" ở {q.place}')

    def _responses(self, old: dict, new: dict) -> None:
        good_old, good_new = _successes(old), _successes(new)
        replaced = False
        for code, r in old.items():
            where, good = f"response.{code}", code in good_old
            found = _counterparts(code, [c for c in new if (c in good_new) == good])
            if not found and good:
                fresh = [c for c in new if c in good_new and c not in old]
                self.add(BREAK, "success-status-removed", where, f"không còn trả mã {code}" + (f", nay có {', '.join(fresh)}" if fresh else ""))
                found, replaced = fresh[:1], True
            elif not found:
                self.add(REVIEW, "error-status-removed", where, f"không còn mô tả mã lỗi {code}")
            self.soft = not good
            for s in (new[c] for c in found):
                self._contents(r.content, s.content, "response", where)
                for name, header in r.headers.items():
                    if name not in s.headers:
                        self.add(REVIEW, "response-header-removed", f"{where}.header.{name}", f'kết quả không còn header "{name}"')
                    elif not self.same(header, s.headers[name]):
                        self.skip(f"{where}.header.{name}", "mô tả header khác nhau")
                if not self.same(r.rest, s.rest):
                    self.skip(where, f"khác nhau ở {', '.join(sorted({*r.rest, *s.rest}))}")
            self.soft = False
        for code in new:
            if code in good_new and good_old and not replaced and not _counterparts(code, list(good_old)):
                self.add(REVIEW, "success-status-added", f"response.{code}", f"thêm mã thành công {code}")

    def _access(self, a: list | None, b: list | None) -> None:
        before, after = self.old.access(a), self.new.access(b)
        lost = [way for way in before if not any(other <= way for other in after)]
        if lost:
            self.add(BREAK, "security-changed", "security", f"cách xác thực cũ không còn được nhận: {_ways(lost)}. Nay cần: {_ways(after)}")

    def _operation(self, a: Operation, b: Operation) -> None:
        self.visits.clear()
        for where, problem in dict.fromkeys(a.problems + b.problems):
            self.skip(where, problem)
        if b.deprecated and not a.deprecated:
            self.add(REVIEW, "operation-deprecated", "operation", "bị đánh dấu ngừng dùng" + (f", tắt từ {b.sunset}" if b.sunset else ", chưa ghi ngày tắt"), sunset=b.sunset)
        elif b.sunset and b.sunset != a.sunset:
            self.add(REVIEW, "sunset-changed", "operation", f"ngày tắt đổi từ {a.sunset or 'không ghi'} thành {b.sunset}", sunset=b.sunset)
        self._params(a, b)
        self._drain()
        if a.body and b.body:
            if b.body[0] and not a.body[0]:
                self.add(BREAK, "body-now-required", "request.body", "thân yêu cầu trở thành bắt buộc")
            self._contents(a.body[1], b.body[1], "request", "request.body")
        elif b.body and b.body[0]:
            self.add(BREAK, "body-now-required", "request.body", "nay bắt buộc có thân yêu cầu")
        elif a.body and not b.body:
            self.add(REVIEW, "body-removed", "request.body", "không còn nhận thân yêu cầu")
        self._drain()
        self._responses(a.responses, b.responses)
        self._drain()
        for key in sorted({*a.rest, *b.rest}):
            if key not in a.rest or key not in b.rest or not self.same(a.rest[key], b.rest[key]):
                self.skip("operation", f"{key} ở hai bản khác nhau")
        if a.security is not None or b.security is not None:
            self._access(a.security, b.security)

    def _run(self) -> None:
        by_names = {_blank(t): t for t in reversed(self.new.paths)}
        by_shape = {shape(t): t for t in reversed(self.new.paths)}
        by_full = {shape(base + t): t for t in self.new.paths for _, _, base in self.new.bases}
        unversioned = {re.sub(r"/v\d+(?=/)", "", s): t for s, t in by_shape.items()}
        direct = moved = shared_access = 0
        for template, raw in self.old.paths.items():
            self.path, self.new_path, self.method = clean(template), None, None
            item, unread = self.old.path_item(raw)
            if unread:
                self.skip("", unread)
            found = template if template in self.new.paths else by_names.get(_blank(template)) or by_shape.get(shape(template))
            direct += found is not None
            if found is None:  # phần gốc có thể vừa được dời từ servers vào từng đường dẫn, hoặc ngược lại
                found = next((by_full[s] for _, _, base in self.old.bases if (s := shape(base + template)) in by_full), None)
                moved += found is not None
            methods = [m for m in METHODS if m in item]
            if found is None:
                hint = unversioned.get(re.sub(r"/v\d+(?=/)", "", shape(template)))
                self.add(BREAK, "path-removed", "path", f"đường dẫn bị bỏ ({', '.join(methods).upper() or ('chưa đọc được phương thức' if unread else 'không có phương thức')})"
                         + (f", có thể đã chuyển sang {hint}" if hint else ""))
                continue
            self.new_path = clean(found)
            if template.endswith("/") != found.endswith("/"):
                self.add(REVIEW, "trailing-slash-changed", "path", f"đường dẫn đổi từ {template} thành {found}, có máy chủ coi là hai địa chỉ khác nhau")
            other, unread = self.new.path_item(self.new.paths[found])
            if unread:
                self.skip("", unread)
            for method in methods:
                self.method = method.upper()
                if method not in other:
                    if unread:  # có thể nằm trong phần chưa đọc được, đã liệt kê ở trên
                        continue
                    self.add(BREAK, "method-removed", "path", f"không còn phương thức {self.method}")
                    continue
                a, b = self.old.operation(template, item, method), self.new.operation(found, other, method)
                shared_access += a.security is None and b.security is None
                self._operation(a, b)
            self.method = None
            known = {*METHODS, *ANNOTATIONS, "parameters", "servers", "$ref"}
            if strange := {*_rest(item, known), *_rest(other, known)}:
                self.skip("path", f"có mục không hiểu: {', '.join(sorted(strange))}")
        self.path = self.new_path = self.method = None
        self._servers(hosts_only=bool(moved and not direct))
        if shared_access:
            self._access(None, None)
        for name, scheme in self.old.schemes().items():
            known = {"type", "in", "name", "scheme", *ANNOTATIONS}
            if name in self.new.schemes() and not self.same(_rest(_dict(scheme), known), _rest(_dict(self.new.schemes()[name]), known)):
                self.skip(f"security.{name}", "chi tiết xác thực khác nhau, ví dụ địa chỉ lấy token")
        if not self.same(self.old.data.get("webhooks") or {}, self.new.data.get("webhooks") or {}):
            self.skip("webhooks", "webhooks ở hai bản khác nhau")

    def _servers(self, hosts_only: bool) -> None:
        """hosts_only: phần gốc đã dời vào từng đường dẫn và được ghép lại ở đó, nên chỉ còn so tên miền."""
        old, new = self.old.bases, self.new.bases
        if bool(old) != bool(new):
            return self.skip("server", f"chỉ bản {'cũ' if old else 'mới'} ghi địa chỉ máy chủ")
        if len(self.old.free) == len(self.new.free) and sorted(self.old.free) != sorted(self.new.free):
            self.skip("server", "biến trong địa chỉ máy chủ có giá trị khác nhau")
        listed = ", ".join(_url(*n) for n in new[:5]) + (f" và {len(new) - 5} địa chỉ khác" if len(new) > 5 else "")
        for scheme, host, base in old:
            near = [h for s, h, p in new if (hosts_only or _blank(p) == _blank(base)) and (s == scheme or not s or not scheme)]
            if any(_blank(h) == _blank(host) for h in near):
                continue
            url = _url(scheme, host, base)
            if not host and any(h for _, h, _ in new) or host and not any(h for _, h, _ in new):
                self.skip("server", f"một bản ghi địa chỉ tương đối, không so được với {url}")
            elif wide := next((h for h in near if "{" in h and fnmatchcase(host, _blank(h).replace("{}", "*"))), None):
                self.skip("server", f"chưa rõ {url} có còn nằm trong {wide} không")
            else:
                self.add(BREAK, "server-changed", "server", f"địa chỉ {url} không còn trong danh sách, nay là {listed}", server=url)


def _url(scheme: str, host: str, base: str) -> str:
    return clean(f"{scheme + ':' if scheme else ''}//{host}{base}" if host else base or "/")


def _ways(ways: list[frozenset]) -> str:
    return " hoặc ".join(" + ".join(sorted(w)) or "không cần xác thực" for w in ways)


def _successes(responses: dict) -> set[str]:
    """Mã 2xx và 3xx. Tệp chỉ ghi "default" thì đó là kết quả thành công."""
    return {c for c in responses if c.startswith(("2", "3"))} or {"default"} & set(responses)


def _counterparts(code: str, others: list[str]) -> list[str]:
    """Các mã ở bản kia mô tả cùng kết quả, kể cả khi một bản ghi gộp là 2XX hoặc default."""
    if code in others:
        return [code]
    if code == "default":
        return others[:1]
    return [c for c in others if c[:1] == code[:1] and "XX" in c + code] or [c for c in others if c == "default"]


def _twin(name: str, candidates: dict, types: frozenset | None) -> str | None:
    """Tên mới trông giống tên cũ và cùng kiểu. Chỉ là phỏng đoán, nên thông điệp luôn ghi "có vẻ"."""
    def bare(text: str) -> str:
        return re.sub(r"[\W_]", "", text).lower()

    best, score = None, 0.8
    for other, kinds in candidates.items():
        a, b = bare(name), bare(other)
        if types and kinds and not types & kinds:
            continue
        near = 1.0 if a == b else 0.9 if min(len(a), len(b)) >= 3 and (a in b or b in a) else difflib.SequenceMatcher(None, a, b).ratio()
        if near >= score:
            best, score = other, near + 1e-9
    return best


def compare(old: Spec, new: Spec) -> dict:
    try:
        diff = Diff(old, new)
    except RecursionError:
        raise InputError("Tệp có phần lồng nhau quá sâu, không so được.") from None
    changes = sorted(diff.changes, key=lambda c: (c["severity"] != BREAK))
    warnings = []
    if old.paths and new.paths and sum(c["rule"] == "path-removed" for c in changes) == len(old.paths):
        warnings.append("Hai tệp không có đường dẫn nào chung. Kiểm tra lại có đúng là hai bản của cùng một API không.")
    if not old.paths or not new.paths:
        warnings.append(f"Tệp {old.file if not old.paths else new.file} không có đường dẫn nào.")
    return {
        **{side: {"file": s.file, "title": s.title, "version": s.version, "servers": [_url(*b) for b in s.bases]} for side, s in (("old", old), ("new", new))},
        "counts": {BREAK: sum(c["severity"] == BREAK for c in changes), REVIEW: sum(c["severity"] == REVIEW for c in changes), SKIPPED: len(diff.skipped)},
        "changes": changes,
        "not_compared": diff.skipped,
        "warnings": warnings,
    }


# --- Lệnh ---

def register(commands) -> None:
    p = commands.add_parser("openapi", help="so hai bản OpenAPI, liệt kê thay đổi làm hỏng mã đang gọi",
                            description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("old", type=Path, metavar="OLD", help="bản cũ (JSON hoặc YAML)")
    p.add_argument("new", type=Path, metavar="NEW", help="bản mới (JSON hoặc YAML)")
    p.add_argument("--json", action="store_true", help="in kết quả JSON ra màn hình")
    p.add_argument("--out", type=Path, help="ghi JSON ra tệp, dùng được cho noosbridge scan --changes")
    p.set_defaults(func=run)


def _print(result: dict) -> None:
    old, new = result["old"], result["new"]
    print(f"{old['title']}: {clean(old['file'])} ({old['version'] or 'không ghi phiên bản'}) → {clean(new['file'])} ({new['version'] or 'không ghi phiên bản'})\n")
    for name, count in result["counts"].items():
        print(f"{count:6}  {name}")
    for w in result["warnings"]:
        print(f"Lưu ý: {clean(w)}")
    groups = [(level, [c for c in result["changes"] if c["severity"] == level]) for level in (BREAK, REVIEW)]
    for level, entries in [*groups, (SKIPPED, result["not_compared"])]:
        if entries:
            print(f"\n== {level} ==")
        last = None
        for c in entries:
            place = " ".join(x for x in (c["method"], c["path"]) if x) or "Toàn bộ API"
            if c.get("new_path"):
                place += f" (bản mới: {c['new_path']})"
            if place != last:
                print(place)
                last = place
            print(f"  {c['where'] + ': ' if c['where'] else ''}{c['message']}")
    if not result["changes"]:
        print("\nKhông thấy thay đổi nào thuộc các quy tắc đang kiểm tra. Xem noosbridge openapi --help để biết phạm vi.")
    if result["not_compared"]:
        print('\nMục "chưa so được" cần người đọc lại, đừng coi là an toàn.')


def run(args) -> int:
    if args.out:
        for source in (args.old, args.new):
            if args.out.resolve() == source.resolve():
                raise InputError(f"--out trùng với tệp đầu vào {source}.")
    result = compare(load(args.old), load(args.new))
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        try:
            args.out.write_text(text + "\n", "utf-8")
        except OSError as e:
            raise InputError(f"Không ghi được {args.out}: {e.strerror}.") from None
    if args.json:
        print(text)
    else:
        _print(result)
        if args.out:
            print(f"\nĐã ghi: {args.out.resolve()}")
    return 0
