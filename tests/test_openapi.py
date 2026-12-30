import json
import time
from pathlib import Path

import pytest

from noosbridge import InputError
from noosbridge.cli import main
from noosbridge.openapi import BREAK, REVIEW, SKIPPED, compare, parse

SAMPLES = Path(__file__).parent.parent / "examples/openapi"


def spec(paths, **top):
    return {"openapi": "3.0.3", "info": {"title": "Mẫu", "version": "1"}, "paths": paths, **top}


def diff(old, new):
    return compare(*(parse(s if isinstance(s, str) else json.dumps(s), n) for s, n in ((old, "cu"), (new, "moi"))))


def rules(result):
    return [(c["severity"], c["rule"], c["where"]) for c in result["changes"]]


def body(schema, required=False):
    return {"/x": {"post": {"requestBody": {"required": required, "content": {"application/json": {"schema": schema}}}, "responses": {}}}}


def reply(schema, code="200"):
    return {"/x": {"get": {"responses": {code: {"description": "", "content": {"application/json": {"schema": schema}}}}}}}


def query(*params):
    return {"/x": {"get": {"parameters": [{"in": "query", "schema": {"type": "string"}, **p} for p in params], "responses": {}}}}


def obj(required=(), **props):
    return {"type": "object", "required": list(required), "properties": props}


S, I, N = {"type": "string"}, {"type": "integer"}, {"type": "number"}


@pytest.mark.parametrize("old, new, in_request, in_response", [
    # cùng một thay đổi schema có nghĩa khác nhau ở hai chiều
    (obj(a=S, b=S), obj(a=S), (REVIEW, "request-field-removed", ".b"), (BREAK, "response-field-removed", ".b")),
    (obj(a=S), obj(["b"], a=S, b=S), (BREAK, "required-field-added", ".b"), None),
    (obj(a=S), obj(a=S, b=S), None, None),
    (obj(a=S), obj(["a"], a=S), (BREAK, "field-now-required", ".a"), None),
    (obj(["a"], a=S), obj(a=S), None, (REVIEW, "field-now-optional", ".a")),
    (I, S, (BREAK, "type-changed", ""), (BREAK, "type-changed", "")),
    (I, N, None, (BREAK, "type-changed", "")),
    (N, I, (BREAK, "type-changed", ""), None),
    ({**S, "enum": ["a", "b"]}, {**S, "enum": ["b"]}, (BREAK, "enum-value-removed", ""), None),
    ({**S, "enum": ["a"]}, {**S, "enum": ["b", "a"]}, None, (REVIEW, "enum-value-added", "")),
    (S, {**S, "enum": ["a"]}, (REVIEW, "enum-added", ""), None),
    ({**S, "enum": ["a"]}, S, None, (REVIEW, "enum-opened", "")),
    (S, {**S, "nullable": True}, None, (REVIEW, "null-possible", "")),
    ({**S, "nullable": True}, S, (REVIEW, "null-refused", ""), None),
    ({"type": "array", "items": S}, {"type": "array", "items": I}, (BREAK, "type-changed", "[]"), (BREAK, "type-changed", "[]")),
    ({"type": "object", "additionalProperties": S}, {"type": "object", "additionalProperties": I}, (BREAK, "type-changed", ".*"), (BREAK, "type-changed", ".*")),
    (obj(a={**S, "readOnly": True}, b=S), obj(b=S), None, (BREAK, "response-field-removed", ".a")),
    (obj(a={**S, "writeOnly": True}, b=S), obj(b=S), (REVIEW, "request-field-removed", ".a"), None),
    (obj(order_id=S, b=S), obj(orderId=S, b=S), (BREAK, "request-field-removed", ".order_id"), (BREAK, "response-field-removed", ".order_id")),
    (obj(a=S), obj(a={**S, "deprecated": True}), (REVIEW, "field-deprecated", ".a"), (REVIEW, "field-deprecated", ".a")),
    # gộp allOf, và "X hoặc null" của 3.1
    ({"allOf": [obj(a=S), obj(b=S)]}, obj(a=S, b=S), None, None),
    ({"allOf": [obj(a=S), obj(b=S)]}, obj(a=S), (REVIEW, "request-field-removed", ".b"), (BREAK, "response-field-removed", ".b")),
    ({**S, "nullable": True}, {"anyOf": [S, {"type": "null"}]}, None, None),
    ({**S, "nullable": True}, {"type": ["string", "null"]}, None, None),
])
def test_direction(old, new, in_request, in_response):
    for wrap, start, expected in ((body, "request.body", in_request), (reply, "response.200", in_response)):
        result = diff(spec(wrap(old)), spec(wrap(new)))
        found = rules(result)
        if expected is None:
            assert found == [] and result["not_compared"] == []
        else:
            assert (expected[0], expected[1], start + expected[2]) in found


def test_closed_object_refuses_a_removed_field():
    result = diff(spec(body(obj(a=S, b=S))), spec(body({**obj(a=S), "additionalProperties": False})))
    assert (BREAK, "request-field-removed", "request.body.b") in rules(result)


@pytest.mark.parametrize("old, new, expected", [
    ([{"name": "a"}], [], (REVIEW, "param-removed", "request.query.a")),
    ([{"name": "from_date"}], [{"name": "fromDate"}], (BREAK, "param-renamed", "request.query.from_date")),
    ([{"name": "a"}], [{"name": "a", "in": "header"}], (BREAK, "param-moved", "request.query.a")),
    ([], [{"name": "a", "required": True}], (BREAK, "required-param-added", "request.query.a")),
    ([], [{"name": "a"}], None),
    ([{"name": "a"}], [{"name": "a", "required": True}], (BREAK, "param-now-required", "request.query.a")),
    ([{"name": "a"}], [{"name": "a", "schema": I}], (BREAK, "type-changed", "request.query.a")),
    ([{"name": "a", "schema": I}], [{"name": "a"}], None),  # trên URL, số cũng là chữ
    ([{"name": "a", "schema": {**S, "enum": ["x", "y"]}}], [{"name": "a", "schema": {**S, "enum": ["y"]}}], (BREAK, "enum-value-removed", "request.query.a")),
    ([{"name": "X-A", "in": "header"}], [{"name": "x-a", "in": "header"}], None),
])
def test_parameters(old, new, expected):
    assert rules(diff(spec(query(*old)), spec(query(*new)))) == ([expected] if expected else [])


def test_reserved_headers():
    def old_style(*params):
        return {"swagger": "2.0", "info": {"title": "a"}, "paths": {"/x": {"get": {"parameters": [{"in": "header", "type": "string", **p} for p in params], "responses": {}}}}}
    header = {"name": "Authorization", "in": "header", "required": True}
    assert rules(diff(old_style(), old_style(header))) == [(BREAK, "required-param-added", "request.header.Authorization")]
    for old, new in ((spec(query()), spec(query(header))), (spec(query(header)), spec(query())), (old_style(header), spec(query()))):
        result = diff(old, new)
        if "swagger" in old:  # bản 3.x không khai báo gì
            assert rules(result) == [(REVIEW, "param-removed", "request.header.Authorization")]
        else:
            assert result["changes"] == [] and [s["where"] for s in result["not_compared"]] == ["request.header.Authorization"]
    assert diff(spec(query(header)), spec(query(header)))["counts"][SKIPPED] == 0


def test_required_without_a_declared_property():
    for start in (obj(a=S), {"type": "object"}):
        assert rules(diff(spec(body(start)), spec(body({**start, "required": ["customer_id"]})))) == [(BREAK, "required-field-added", "request.body.customer_id")]
    assert rules(diff(spec(body({**obj(a=S), "required": ["b"]})), spec(body(obj(["b"], a=S, b=S))))) == []
    assert rules(diff(spec(reply({**obj(a=S), "required": ["b"]})), spec(reply(obj(a=S))))) == [(REVIEW, "field-now-optional", "response.200.b")]


def media(name, schema=S, **rest):
    return {"/x": {"post": {"requestBody": {"content": {name: {"schema": schema, **rest}}}, "responses": {}}}}


@pytest.mark.parametrize("old, new, word", [
    (media("application/json; version=1"), media("application/json;version=2"), "version=1"),
    (media("multipart/form-data", obj(a=S), encoding={"a": {"contentType": "image/png"}}), media("multipart/form-data", obj(a=S)), "encoding"),
    (query({"name": "f", "content": {"application/json": {"schema": S}}}), query({"name": "f", "content": {"text/csv": {"schema": S}}}), "content"),
    (body({"allOf": [{**obj(a=S), "additionalProperties": False}, obj(b=S)]}),
     body({"allOf": [{**obj(a=S), "additionalProperties": False}, {**obj(b=S), "additionalProperties": False}]}), "additionalProperties"),
    (body({"allOf": [{**S, "format": "date"}, S]}), body({"allOf": [{**S, "format": "date"}, {**S, "format": "uuid"}]}), "format"),
])
def test_small_print_is_listed(old, new, word):
    result = diff(spec(old), spec(new))
    assert any(word in s["message"] for s in result["not_compared"])
    assert diff(spec(old), spec(old))["counts"] == {BREAK: 0, REVIEW: 0, SKIPPED: 0}


def test_form_collection_format_is_listed():
    text = SWAGGER.replace("name: code, in: formData, type: string", "name: code, in: formData, type: array, items: {type: string}, collectionFormat: csv")
    assert "collectionFormat" in diff(text, text.replace("csv", "multi"))["not_compared"][0]["message"]


def test_path_item_with_a_ref_and_its_own_operations():
    op = {"responses": {}}
    def shared(*own, target="#/x-shared"):
        return spec({"/x": {"$ref": target, **{m: op for m in own}}}, **{"x-shared": {"get": op}})
    assert [(c["rule"], c["method"]) for c in diff(shared("post"), shared())["changes"]] == [("method-removed", "POST")]
    assert [(c["rule"], c["method"]) for c in diff(shared("post"), spec({"/x": {"post": op}}))["changes"]] == [("method-removed", "GET")]
    unread = diff(shared("post"), shared(target="other.yaml"))  # POST có thể nằm trong tệp kia
    assert unread["changes"] == [] and "other.yaml" in unread["not_compared"][0]["message"]
    assert [c["rule"] for c in diff(shared("post", target="other.yaml"), spec({"/y": {}}))["changes"]] == ["path-removed"]


def test_paths_match_by_position_of_parameters():
    def path(template, *names, kind=S):
        return {template: {"get": {"parameters": [{"name": n, "in": "path", "required": True, "schema": kind} for n in names], "responses": {}}}}
    assert diff(spec(path("/o/{id}/i/{n}", "id", "n")), spec(path("/o/{orderId}/i/{line}", "line", "orderId")))["counts"] == {BREAK: 0, REVIEW: 0, SKIPPED: 0}
    result = diff(spec(path("/o/{id}", "id")), spec(path("/o/{orderId}", "orderId", kind=I)))
    assert rules(result) == [(BREAK, "type-changed", "request.path.id")]
    assert (result["changes"][0]["path"], result["changes"][0]["new_path"]) == ("/o/{id}", "/o/{orderId}")


def test_removed_paths_and_methods():
    op = {"responses": {}}
    old = spec({"/v1/a": {"get": op, "post": op}, "/b": {"get": op, "delete": op}, "/c": {"get": op}})
    result = diff(old, spec({"/v2/a": {"get": op}, "/b": {"get": op}, "/c": {"get": op}}))
    assert [(c["rule"], c["method"], c["path"]) for c in result["changes"]] == [("path-removed", None, "/v1/a"), ("method-removed", "DELETE", "/b")]
    assert "GET, POST" in result["changes"][0]["message"] and "/v2/a" in result["changes"][0]["message"]


def test_deprecation_and_sunset():
    def op(**extra):
        return spec({"/x": {"get": {"responses": {}, **extra}}})
    change = diff(op(), op(deprecated=True, **{"x-sunset": "2027-03-01"}))["changes"][0]
    assert (change["severity"], change["rule"], change["sunset"]) == (REVIEW, "operation-deprecated", "2027-03-01")
    assert diff(op(deprecated=True), op(deprecated=True))["changes"] == []
    assert rules(diff(op(deprecated=True), op(deprecated=True, **{"x-sunset": "2027-03-01"}))) == [(REVIEW, "sunset-changed", "operation")]


@pytest.mark.parametrize("old, new, expected", [
    (["200"], ["201"], [(BREAK, "success-status-removed", "response.200")]),
    (["200"], ["200", "202"], [(REVIEW, "success-status-added", "response.202")]),
    (["200", "404"], ["200"], [(REVIEW, "error-status-removed", "response.404")]),
    (["200", "404"], ["200", "default"], []),
    (["200"], ["2XX"], []),
    (["default"], ["200"], []),
    (["200"], ["default"], []),
])
def test_statuses(old, new, expected):
    def answers(codes):
        return spec({"/x": {"get": {"responses": {c: {"description": ""} for c in codes}}}})
    assert rules(diff(answers(old), answers(new))) == expected


def test_error_bodies_are_only_worth_a_look():
    assert rules(diff(spec(reply(obj(a=S, b=S), "400")), spec(reply(obj(a=S), "400")))) == [(REVIEW, "response-field-removed", "response.400.b")]


def test_fields_are_compared_when_the_status_changes():
    assert (BREAK, "response-field-removed", "response.200.b") in rules(diff(spec(reply(obj(a=S, b=S))), spec(reply(obj(a=S), "201"))))


def test_bodies_and_media_types():
    nothing = {"/x": {"post": {"responses": {}}}}
    assert rules(diff(spec(nothing), spec(body(S, True)))) == [(BREAK, "body-now-required", "request.body")]
    assert rules(diff(spec(nothing), spec(body(S)))) == []
    assert rules(diff(spec(body(S)), spec(body(S, True)))) == [(BREAK, "body-now-required", "request.body")]
    assert rules(diff(spec(body(S)), spec(nothing))) == [(REVIEW, "body-removed", "request.body")]
    xml = json.loads(json.dumps(spec(body(S))).replace("application/json", "application/xml"))
    assert rules(diff(spec(body(S)), xml)) == [(BREAK, "media-type-removed", "request.body")]
    assert diff(json.loads(json.dumps(spec(body(S))).replace("/json", "/json; charset=utf-8")), spec(body(S)))["changes"] == []


@pytest.mark.parametrize("old, new, expected", [
    (["https://a.vn/v1"], ["https://a.vn/v2"], ["https://a.vn/v1"]),
    (["https://a.vn/v1/", "https://b.vn"], ["https://a.vn/v1"], ["https://b.vn"]),
    (["http://a.vn"], ["https://a.vn"], ["http://a.vn"]),
    (["https://A.vn"], ["https://a.vn", "https://b.vn"], []),
])
def test_servers(old, new, expected):
    result = diff(*(spec({"/x": {}}, servers=[{"url": u} for u in urls]) for urls in (old, new)))
    assert [c["server"] for c in result["changes"]] == expected


def test_base_path_moved_into_the_paths_is_not_a_change():
    op = {"get": {"responses": {}}}
    old, new = spec({"/o": op}, servers=[{"url": "https://a.vn/v1"}]), spec({"/v1/o": op}, servers=[{"url": "https://a.vn"}])
    assert diff(old, new)["counts"] == diff(new, old)["counts"] == {BREAK: 0, REVIEW: 0, SKIPPED: 0}


def test_new_host_is_reported_even_when_the_base_path_moved():
    op = {"get": {"responses": {}}}
    old, new = spec({"/orders": op}, servers=[{"url": "https://api.cu.vn/v1"}]), spec({"/v1/orders": op}, servers=[{"url": "https://gateway.moi.vn"}])
    assert [(c["rule"], c["server"]) for c in diff(old, new)["changes"]] == [("server-changed", "https://api.cu.vn/v1")]


def server(url, **variables):
    return spec({"/x": {}}, servers=[{"url": url, "variables": variables}])


def test_server_variables():
    def env(*names):
        return server("https://{env}.x.vn/{v}", env={"enum": list(names), "default": names[0]}, v={"default": "v1"})
    assert [c["server"] for c in diff(env("api", "sandbox"), env("api"))["changes"]] == ["https://sandbox.x.vn/v1"]
    assert diff(env("api"), env("api", "sandbox"))["counts"] == {BREAK: 0, REVIEW: 0, SKIPPED: 0}
    shop = server("https://{shop}.x.vn/admin", shop={"default": "a"})
    assert parse(json.dumps(shop), "a").bases == [("https", "{shop}.x.vn", "/admin")]
    assert diff(shop, server("https://{store}.x.vn/admin"))["changes"] == []
    assert [c["server"] for c in diff(shop, server("https://x.vn/admin"))["changes"]] == ["https://{shop}.x.vn/admin"]
    assert diff(shop, server("https://{shop}.x.vn/admin", shop={"default": "b"}))["counts"] == {BREAK: 0, REVIEW: 0, SKIPPED: 1}
    assert diff(server("https://api.x.vn"), server("https://{shop}.x.vn"))["counts"] == {BREAK: 0, REVIEW: 0, SKIPPED: 1}
    many = [str(i) for i in range(50)]
    big = {"a": {"enum": many}, "b": {"enum": many}, "c": {"enum": many}}
    assert diff(server("https://x.vn/{a}/{b}/{c}", **big), server("https://x.vn/{a}/{b}/{c}", **{**big, "a": {"enum": many[1:]}}))["counts"][SKIPPED] == 1


def test_trailing_slash():
    op = {"get": {"responses": {}}}
    result = diff(spec({"/o/": op}), spec({"/o": op}))
    assert rules(result) == [(REVIEW, "trailing-slash-changed", "path")] and result["changes"][0]["new_path"] == "/o"
    assert diff(spec({"/o/{id}/": op, "/o/{id}": op}), spec({"/o/{x}": op, "/o/{x}/": op}))["changes"] == []


def test_security():
    def secured(security, op=None, **schemes):
        paths = {"/x": {"get": {"responses": {}, **({"security": op} if op is not None else {})}}, "/y": {"get": {"responses": {}}}}
        return spec(paths, security=security, components={"securitySchemes": schemes})
    key = {"type": "apiKey", "in": "header", "name": "Token"}
    bearer = {"type": "http", "scheme": "bearer"}
    result = diff(secured([{"k": []}], k=key), secured([{"b": []}], b=bearer))
    assert rules(result) == [(BREAK, "security-changed", "security")] and result["changes"][0]["path"] is None  # báo một lần, không lặp từng thao tác
    assert diff(secured([{"k": []}], k=key), secured([{"renamed": []}, {"b": []}], renamed=key, b=bearer))["changes"] == []
    assert rules(diff(secured([]), secured([{"k": []}], k=key))) == [(BREAK, "security-changed", "security")]
    assert [c["path"] for c in diff(secured([], []), secured([], [{"k": []}], k=key))["changes"]] == ["/x"]
    assert rules(diff(secured([{"o": ["a"]}], o={"type": "oauth2"}), secured([{"o": ["a", "b"]}], o={"type": "oauth2"}))) == [(BREAK, "security-changed", "security")]


def test_recursive_schemas_and_escaped_refs():
    def tree(**extra):
        node = obj(name=S, children={"type": "array", "items": {"$ref": "#/components/schemas/a~1b%20c"}}, **extra)
        return spec(reply({"$ref": "#/components/schemas/a~1b%20c"}), components={"schemas": {"a/b c": node}})
    assert diff(tree(), tree())["counts"] == {BREAK: 0, REVIEW: 0, SKIPPED: 0}
    assert rules(diff(tree(old=S), tree())) == [(BREAK, "response-field-removed", "response.200.old")]


@pytest.mark.parametrize("schema", [
    {"$ref": "other.yaml#/Order"},                                       # nội dung không nằm trong tệp, dù hai bản ghi giống nhau
    {"$ref": "#/components/schemas/KhongCo"},
    {"$ref": "#/components/schemas/Loop"},
])
def test_unreadable_refs_are_listed_even_when_identical(schema):
    parts = {"schemas": {"Loop": {"$ref": "#/components/schemas/Loop"}}}
    result = diff(spec(reply(obj(a=schema)), components=parts), spec(reply(obj(a=schema)), components=parts))
    assert [s["where"] for s in result["not_compared"]] == ["response.200.a"]


def test_schema_that_contains_itself_through_all_of():
    parts = {"schemas": {"Self": {"allOf": [{"$ref": "#/components/schemas/Self"}, obj(a=S)]}}}
    result = diff(spec(reply({"$ref": "#/components/schemas/Self"}), components=parts), spec(reply(obj(a=S))))
    assert "trỏ vòng" in result["not_compared"][0]["message"]


@pytest.mark.parametrize("old, new, word", [
    ({"oneOf": [S, I]}, {"oneOf": [S, I, N]}, "oneOf"),
    (S, {"anyOf": [S, I]}, "anyOf"),
    (S, {**S, "maxLength": 5}, "maxLength"),
    (S, {"not": S, **S}, "not"),
    ({**S, "default": "a"}, {**S, "default": "b"}, "default"),
    (obj(a=S, b=S), {"type": "object"}, "mô tả các trường"),
    ({"type": "object"}, {"type": "object", "additionalProperties": S}, "additionalProperties"),
])
def test_what_is_not_understood_is_listed(old, new, word):
    result = diff(spec(body(old)), spec(body(new)))
    assert [s for s in result["not_compared"] if word in s["message"]] and not [c for c in result["changes"] if c["severity"] == BREAK]


def test_unions_are_compared_branch_by_branch_when_they_pair_up():
    def customer(**fields):
        return spec(reply(obj(customer={"anyOf": [S, {"$ref": "#/components/schemas/C"}]})), components={"schemas": {"C": obj(**fields)}})
    assert diff(customer(a=S), customer(a=S))["counts"][SKIPPED] == 0
    result = diff(customer(a=S, b=S), customer(a=S))
    assert rules(result) == [(BREAK, "response-field-removed", "response.200.customer.b")] and result["not_compared"] == []


def test_fields_moved_into_a_union_are_not_called_removed():
    result = diff(spec(reply(obj(a=S, b=S))), spec(reply({**obj(a=S), "oneOf": [obj(b=S), obj(c=S)]})))
    assert result["changes"] == [] and "oneOf" in result["not_compared"][0]["message"]


def test_other_parts_are_listed():
    old = spec({"/x": {"get": {"responses": {}}, "query": {}}})
    new = spec({"/x": {"get": {"responses": {}, "callbacks": {"a": {}}}}}, webhooks={"w": {}})
    assert {s["where"] for s in diff(old, new)["not_compared"]} == {"operation", "path", "webhooks"}


SWAGGER = """
swagger: "2.0"
info: {title: Mẫu, version: 1}
host: a.vn
basePath: /v1
schemes: [https]
consumes: [application/json]
produces: [application/json]
securityDefinitions: {t: {type: apiKey, in: header, name: Token}}
security: [{t: []}]
paths:
  /o:
    post:
      parameters:
        - {name: q, in: query, type: string, enum: [NO, on]}
        - {name: body, in: body, required: true, schema: {$ref: "#/definitions/O"}}
      responses:
        200: {description: ok, schema: {$ref: "#/definitions/O"}}
  /form:
    post:
      consumes: [multipart/form-data]
      parameters:
        - {name: code, in: formData, type: string, required: true}
        - {name: image, in: formData, type: file}
      responses: {200: {description: ok}}
definitions:
  O: {type: object, properties: {id: {type: string}, day: {type: string, enum: [2027-01-01]}}}
"""


def test_swagger_2():
    assert diff(SWAGGER, SWAGGER)["counts"] == {BREAK: 0, REVIEW: 0, SKIPPED: 0}
    new = SWAGGER.replace("enum: [NO, on]", "enum: [on]").replace("id: {type: string}, ", "").replace("image, in: formData", "photo, in: formData, required: true")
    assert rules(diff(SWAGGER, new)) == [
        (BREAK, "enum-value-removed", "request.query.q"),
        (BREAK, "response-field-removed", "response.200.id"),
        (BREAK, "required-field-added", "request.body.photo"),
        (REVIEW, "request-field-removed", "request.body.id"),
        (REVIEW, "request-field-removed", "request.body.image"),
    ]


def test_swagger_2_against_its_openapi_3_version():
    order = obj(id=S, day={**S, "enum": ["2027-01-01"]})
    json_order = {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/O"}}}}
    new = spec({
        "/o": {"post": {"parameters": [{"name": "q", "in": "query", "schema": {**S, "enum": ["NO", "on"]}}],
                        "requestBody": {"required": True, **json_order}, "responses": {"200": {"description": "", **json_order}}}},
        "/form": {"post": {"requestBody": {"required": True, "content": {"multipart/form-data": {"schema": obj(["code"], code=S, image={**S, "format": "binary"})}}},
                           "responses": {"200": {"description": ""}}}},
    }, servers=[{"url": "https://{h}/v1", "variables": {"h": {"default": "a.vn"}}}], security=[{"t": []}],
        components={"schemas": {"O": order}, "securitySchemes": {"t": {"type": "apiKey", "in": "header", "name": "Token"}}})
    assert diff(SWAGGER, new)["counts"] == {BREAK: 0, REVIEW: 0, SKIPPED: 0}


@pytest.mark.parametrize("text, message", [
    ("", "không phải OpenAPI"),
    ("[1, 2]", "không phải OpenAPI"),
    ("a: [", "không phải JSON hoặc YAML"),
    ('{"swagger": "1.2", "paths": {}}', "không phải OpenAPI"),
    ("[" * 100_000, "lồng nhau quá sâu|không phải JSON"),
    ("openapi: 3.0.0\npaths: &a {/x: *a}", "alias"),
    ("openapi: 3.0.0\na0: &a0 [x]\n" + "".join(f"a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * 9)}]\n" for i in range(1, 30)), "alias"),
    ('{"openapi": "3.0.0", "paths": []}', None),
    ('{"openapi": "3.0.0", "paths": [1]}', "paths sai cấu trúc"),
])
def test_bad_files(text, message):
    if message is None:
        assert "không có đường dẫn nào" in compare(parse(text, "a"), parse(text, "a"))["warnings"][0]
    else:
        with pytest.raises(InputError, match=message):
            parse(text, "a")


@pytest.mark.parametrize("item", [
    None, 5, {"get": None}, {"get": []}, {"get": {"parameters": {"a": 1}, "responses": [1]}}, {"get": {"parameters": [None, {"$ref": 5}], "responses": {"200": None}}},
    {"get": {"requestBody": 3, "responses": {"200": {"content": {"application/json": None}}}}}, {"get": {"responses": {"": {}, "200": {"schema": 3}}}},
    {"get": {"responses": {"200": {"content": {"application/json": {"schema": {"type": 3, "enum": {}, "properties": [], "items": [], "required": 1, "allOf": 2, "oneOf": 1}}}}}}},
])
def test_malformed_parts_do_not_crash(item):
    diff(spec({"/x": item}), spec({"/x": item}))
    diff(spec({"/x": item}), spec(reply(obj(a=S))))
    diff(spec(reply(obj(a=S))), spec({"/x": item}))


def test_control_characters_do_not_reach_the_terminal():
    result = diff(spec(query({"name": "a\x1b[2J"})), spec(query()))
    assert "\x1b" not in result["changes"][0]["message"] + result["changes"][0]["where"]


def test_cli_on_the_samples(tmp_path, capsys):
    files, out = [str(SAMPLES / "cu.yaml"), str(SAMPLES / "moi.yaml")], tmp_path / "td.json"
    assert main(["openapi", *files, "--out", str(out)]) == 0
    assert "request.query.from_date" in capsys.readouterr().out
    assert main(["openapi", *files, "--json"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed == json.loads(out.read_text("utf-8")) and printed["counts"] == {BREAK: 10, REVIEW: 4, SKIPPED: 1}
    assert main(["openapi", *files, "--out", files[0]]) == 2  # không ghi đè lên tệp đầu vào
    assert main(["openapi", files[0], str(tmp_path / "khong-co.yaml")]) == 2
    with pytest.raises(SystemExit):
        main(["openapi", "--help"])
    assert "oasdiff" in capsys.readouterr().out


def test_nested_references_stay_small(tmp_path):
    levels = "".join(f"  a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * 9)}]\n" for i in range(1, 9))
    bomb = tmp_path / "bom.yaml"
    bomb.write_text(f"x:\n  a0: &a0 ['{'x' * 1000}']\n{levels}openapi: 3.0.0\ninfo: {{title: *a8, version: '1'}}\npaths: {{}}\n", "utf-8")
    variables = {f"v{i}": {"default": f"{{v{i + 1}}}" * 2} for i in range(40)}
    servers = tmp_path / "may-chu.json"
    servers.write_text(json.dumps({"openapi": "3.0.0", "info": {}, "paths": {}, "servers": [{"url": "https://{v0}.vn", "variables": variables}]}), "utf-8")
    start = time.monotonic()
    for file in (bomb, servers):
        assert main(["openapi", str(file), str(file)]) in (0, 2)
    assert time.monotonic() - start < 10
