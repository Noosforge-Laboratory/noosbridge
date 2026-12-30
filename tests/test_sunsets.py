"""noosbridge without a command: what counts as a match, where it counts, and what is printed. Uses its own small record."""
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time

import pytest

from noosbridge import cli, registry, sunsets

HEAD = "name: {name}\ncategory: ai\nhomepage: https://example.com\npages: [https://example.com/x]\nsunsets:\n"
ENTRY = """  - id: {id}
    title: "{title}"
    kind: {kind}
    date: {date}
    quote: "{title} | {date}"
    source: https://example.com/{id}
    checked: 2026-12-01
    {more}
"""


def entry(id, date="2026-08-05", kind="model", title=None, more="", **find):
    return ENTRY.format(id=id, title=title or id.title(), kind=kind, date=date, more="\n    ".join(filter(None, [more, f"find: {json.dumps(find)}"])))


RECORD = tuple(registry.parse(slug, HEAD.format(name=name) + "".join(entries)) for slug, name, entries in [
    ("acme", "Acme AI", [
        entry("mini", tokens=["gpt-4o-mini"], more="instead: gpt-9"),
        entry("four", "2027-01-11", tokens=["gpt-4-0613", "gpt-4"]),
        entry("dated", "2027-06", tokens=["claude-opus-4-1-20250805"]),
        entry("slash", tokens=["models/embed-004"]),
        entry("ctx", tokens=["whisper-1"], context=["Acme.com"]),
        entry("own", tokens=["voice-1"], context=["acme"], unless=["Acme.Azure.com"]),
        *(entry(f"t{n}", tokens=[f"table-model-{n}"]) for n in range(6))]),
    ("azure-openai", "Azure", [entry("az", tokens=["o3-pro"])]),
    ("amazon-bedrock", "Bedrock", [entry("br", tokens=["anthropic.claude-v9-v1:0"])]),
    ("shop", "Shop", [
        entry("ver", "2027-01", "version", tokens=["2025-10"], urls=["*.myshop.com/admin/api/2025-10"], context=["shop"]),
        entry("old", kind="endpoint", urls=["api.shop.dev/v1/old"]),
        entry("item", kind="endpoint", urls=["api.shop.dev/v2/{}/items/{}/tax"]),
        entry("host", kind="api", urls=["legacy.shop.dev"]),
        entry("bare", kind="endpoint", urls=["/v7/orders"], context=["ShopKit"]),
        entry("git", kind="feature", tokens=["git@bucket.org"]),
        entry("soft", kind="endpoint", more="effect: unsupported", urls=["api.shop.dev/{}/v3"]),
        entry("swap", "2027-01-05", more="effect: replaced", tokens=["swap-model-1"]),
        entry("gone", more="gone: 2026-12-20", tokens=["gone-model-1"])]),
    ("pay", "Pay", [
        entry("sdk", kind="sdk", packages=["npm:old-pay", "npm:@pay/old", "pypi:Old.Pay", "packagist:pay/old", "rubygems:old_pay", "maven:com.pay:old", "nuget:Old.Pay", "go:github.com/pay/old"]),
        entry("range", kind="sdk", packages=[f"{k}<3.2" for k in ("npm:pay", "pypi:pay", "packagist:pay/pay", "rubygems:pay", "maven:com.pay:pay", "nuget:Pay", "go:pay.dev/pay")]),
        entry("web4", kind="sdk", packages=["npm:pay-web>=4<5"])]),
])
TODAY = dt.date(2026, 12, 30)


def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())


def look(root, files, record=RECORD):
    """[(entry, file, line, where)]"""
    write(root, files)
    report = sunsets.search([root], record)
    return [(f.sunset.id, p.file.removeprefix(root.as_posix() + "/"), p.line, p.where) for f in report.findings for p in f.places]


def ids(root, text, name="app.py"):
    return {id: where for id, _, _, where in look(root, {name: text})}


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(registry, "load_all", lambda: RECORD)
    monkeypatch.chdir(tmp_path)
    for name in ("LC_ALL", "LC_MESSAGES", "NO_COLOR", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    monkeypatch.setenv("COLUMNS", "80")

    def command(*argv, files=None):
        write(tmp_path, files or {})
        code = cli.main([*argv, *(["--today", "2026-12-30"] if "--today" not in argv else [])])
        out = capsys.readouterr()
        return code, out.out, out.err
    return command


# --- Tokens ---

@pytest.mark.parametrize("text", [
    'x = "gpt-4o-mini"', "x = 'openai/gpt-4o-mini'", "x = 'openai:gpt-4o-mini'", "x = 'openrouter/openai/gpt-4o-mini:free'", "x = 'gpt-4o-mini:nitro'",
    "u = f'{BASE}/models/gpt-4o-mini:generateContent'", "u = 'https://api.acme.com/v1/models/gpt-4o-mini:streamGenerateContent?alt=sse'", "u = '?model=gpt-4o-mini&x=1'",
    "run('ask --model gpt-4o-mini --fast')", "run('ask -m gpt-4o-mini hello')", "body = '{\"model\": \"gpt-4o-mini\"}'", "ms = 'gpt-4o-mini, other-1'", "m = a if b else 'gpt-4o-mini'",
    "f(model='gpt-4o-mini')", "m = os.getenv('M', 'gpt-4o-mini')", "for m in ['gpt-4o-mini']: go(m)", 'x = "gpt-4o-mini[1m]"',
    'data = {"model": "gpt-4o-mini", "input": text, "voice": voice, "speed": 1}',
])
def test_a_model_in_use(tmp_path, text):
    assert ids(tmp_path, text) == {"mini": "code"}


@pytest.mark.parametrize("text", [
    "gpt-4o-mini-2024-07-18", "gpt-4o-mini-tts", "my-gpt-4o-mini", "x.gpt-4o-mini", "gpt-4o-mini.json", "gpt-4o-mini_v2", "GPT-4O-MINI", "gpt-4o-minis", "_gpt-4o-mini",
    "gpt-4o-mini:7b", "gpt-4o-mini@001", "gpt-4o-mini-v1:0", "gpt-4o-mini:0", "ft:gpt-4o-mini:org::id", "ft:gpt-4o-mini",
    "azure/gpt-4o-mini", "azure_ai/gpt-4o-mini", "azure/eu/gpt-4o-mini", "bedrock/us-west-2/gpt-4o-mini", "vertex_ai/gpt-4o-mini", "github_copilot/gpt-4o-mini",
    "./prompts/gpt-4o-mini", "../gpt-4o-mini/x", "https://docs.acme.com/models/gpt-4o-mini", "https://example.com/blog/gpt-4o-mini", "https://huggingface.co/acme/gpt-4o-mini",
    "publishers/acme/models/gpt-4o-mini", "gptx4oxmini",
])
def test_another_thing(tmp_path, text):
    assert ids(tmp_path, f'x = "{text}"') == {}


@pytest.mark.parametrize("name, text", [
    ("a.py", 'if m == "gpt-4o-mini": pass'), ("a.py", 'if "gpt-4o-mini" in model: pass'), ("a.py", 'if m.startswith(("x-1", "gpt-4o-mini")): pass'), ("a.py", 'if m in ("gpt-4o-mini", "b"): pass'),
    ("a.ts", 'if (m.startsWith("gpt-4o-mini")) {}'), ("a.ts", 'switch (m) { case "gpt-4o-mini": return 1 }'), ("a.go", 'strings.HasPrefix(model, "gpt-4o-mini")'), ("a.ts", "m !== 'gpt-4o-mini'"),
    ("a.py", 'SIZES = {"gpt-4o-mini": 8192}'), ("a.rb", '{ "gpt-4o-mini" => 8192 }'), ("a.yaml", "gpt-4o-mini:\n  size: 1"), ("a.py", 'price["gpt-4o-mini"]'), ("a.toml", '[models."gpt-4o-mini"]'),
    ("a.py", 'help = "Works best with gpt-4o-mini today"'), ("a.py", 'help = "e.g. {\'gpt-4o-mini\': 1}"'), ("a.json", '{"hint": "e.g., gpt-4o-mini"}'), ("a.yaml", "about: OpenAI model gpt-4o-mini"),
    ("a.py", 'RULES = (r"(^|[/:.])gpt-4o-mini($|[-/:])",)'), ("a.py", 're.match("^gpt-4o-mini$", m)'),
    ("a.py", 'x = f("""\nuse "gpt-4o-mini"\n""")'), ("a.html", "<p>Powered by gpt-4o-mini</p>"),
])
def test_only_a_mention(tmp_path, name, text):
    assert ids(tmp_path, text, name) == {"mini": "mention"}


@pytest.mark.parametrize("name, text", [
    ("a.ts", 'const m = fast ? "gpt-4o-mini" : "gpt-9"'), ("a.ts", 'case "fast": return "gpt-4o-mini"'), ("a.ts", 'm.includes("x") ? "gpt-4o-mini" : y'), ("a.yaml", "model: gpt-4o-mini"),
    ("a.yaml", "models:\n  - gpt-4o-mini # cheap"), (".env", "MODEL=gpt-4o-mini"), ("a.html", '<option value="gpt-4o-mini">'), ("run.sh", "ask --model gpt-4o-mini"),
    ("Dockerfile", "ENV MODEL=gpt-4o-mini"), ("a.json", '{"model": "gpt-4o-mini"}'), ("a.tf", 'model = "gpt-4o-mini"'),
])
def test_use_in_other_languages(tmp_path, name, text):
    assert ids(tmp_path, text, name) == {"mini": "code"}


def test_another_seller_in_the_file_rules_the_entry_out(tmp_path):
    assert ids(tmp_path, 'import acme\nmodel = "voice-1"\n') == {"own": "code"}
    assert ids(tmp_path, 'import acme\nurl = "https://x.acme.azure.com"\nmodel = "voice-1"\n') == {}


@pytest.mark.parametrize("text, where", [
    ('if name.startswith(PREFIX) or name in FAMILIES: pass\nFAMILIES = ("gpt-4", "gpt-5", "o1", "o3")', "mention"), ('MODELS = ["gpt-4", "gpt-5", "o1"]', "code"),
    ('call(["a", "b", "c"], model="gpt-4", stop=["x", "y"])', "code"), ('RULE = /^gpt-4\\.5/', None),
])
def test_families_are_not_a_use(tmp_path, text, where):
    assert ids(tmp_path, text).get("four") == where


def test_a_link_to_a_place_on_a_page_is_no_use(tmp_path):
    assert ids(tmp_path, '{"source": "https://acme.example/pricing#gpt-4"}', "a.json") == {}
    assert ids(tmp_path, 'color = "#gpt-4"') == {"four": "code"}


def test_data_folders_hold_examples(tmp_path):
    assert {f: w for _, f, _, w in look(tmp_path, {"a/__data__/x.json": '{"model": "gpt-4"}', "site/_data/x.yml": "model: gpt-4", "user_data/x.yml": "model: gpt-4"})} == {
        "a/__data__/x.json": "test", "site/_data/x.yml": "test", "user_data/x.yml": "code"}


@pytest.mark.parametrize("text, where", [
    ('SHOP_API_VERSION = "2025-10"', "code"), ('{"shop": 1,\n "version":\n "2025-10"}', "code"), ('fetch(`https://${shop}/admin/api/2025-10/x.json`)', "code"),
    ('shop.report(month="2025-10")', "mention"),
])
def test_a_version_that_looks_like_a_month(tmp_path, text, where):
    assert ids(tmp_path, text, "a.js") == {"ver": where}


def test_a_table_of_models(tmp_path):
    table = "MODELS = [\n" + "".join(f'  "table-model-{n}",\n' for n in range(5)) + "]\n"
    assert {where for *_, where in look(tmp_path, {"a.py": table})} == {"mention"}
    far = table + "\n" * 60 + 'default = "table-model-5"\n'
    assert [(id, where) for id, _, _, where in look(tmp_path, {"a.py": far}) if where == "code"] == [("t5", "code")]
    assert {where for *_, where in look(tmp_path, {"a.py": table.replace('  "table-model-4",\n', "")})} == {"code"}


def test_tokens_with_slash_context_and_platform(tmp_path):
    assert ids(tmp_path, 'm = "models/embed-004"') == {"slash": "code"}
    assert ids(tmp_path, 'm = "whisper-1"') == {}
    assert ids(tmp_path, 'u = "https://API.ACME.COM"; m = "whisper-1"') == {"ctx": "code"}
    assert ids(tmp_path, 'HOST = "acme.com"; u = "https://other.dev/api/whisper-1"') == {}
    assert ids(tmp_path, 'HOST = "acme.com"; u = "https://api.acme.com/v1/whisper-1"') == {"ctx": "code"}
    assert ids(tmp_path, 'm = "azure/o3-pro"') == {"az": "code"} == ids(tmp_path, 'm = "o3-pro"') == ids(tmp_path, 'u = f"{base}/openai/deployments/o3-pro/chat"')
    assert ids(tmp_path, 'm = "openai/o3-pro"') == {}
    assert ids(tmp_path, "url = git@bucket.org:team/repo.git", "a.cfg") == {"git": "code"}


@pytest.mark.parametrize("before, found", [
    ("", 1), ("us.", 1), ("eu.", 1), ("apac.", 1), ("global.", 1), ("us-gov.", 1), ("jp.", 1), ("au.", 1), ("bedrock/us.", 1), ("bedrock/converse/us-east-1/", 1), ("bedrock:", 1),
    ("arn:aws:bedrock:us-east-1::foundation-model/", 1), ("arn:aws:bedrock:us-east-1:123456789012:inference-profile/us.", 1), ("https://bedrock-runtime.us-east-1.amazonaws.com/model/", 1),
    ("xx.", 0), ("bus.", 0), ("my-us.", 0), ("vertex_ai/", 0),
])
def test_bedrock_regions(tmp_path, before, found):
    assert len(ids(tmp_path, f'm = "{before}anthropic.claude-v9-v1:0"')) == found


# --- URLs ---

@pytest.mark.parametrize("text, found", [
    ('"https://api.shop.dev/v1/old"', "old"), ('"https://api.shop.dev/v1/old/7?x=1"', "old"), ('"https://API.Shop.dev:443/v1/old#x"', "old"), (r'"https:\/\/api.shop.dev\/v1\/old\/7"', "old"),
    ("api.shop.dev/v1/old", "old"), ("<u>https://api.shop.dev/v1/old</u>", "old"), ('"https://api.shop.dev/v1/older"', None), ('"https://api.shop.dev/v1/old-2"', None),
    ('"https://api.shop.dev/v1/old.json"', None), ('"https://api.shop.dev/v1/old${x}"', None), ('"https://api.shop.dev/v1"', None), ('"https://api.shop.dev/V1/OLD"', None),
    ('"https://my-api.shop.dev/v1/old"', None), ('"https://x.api.shop.dev/v1/old"', None), ('"https://api.shop.dev.evil.com/v1/old"', None), ('"me@api.shop.dev/v1/old"', None),
    ('"https://api.shop.dev/v2/7/items/8/tax"', "item"), ('`https://api.shop.dev/v2/${a.b("c/d")}/items/${id}/tax`', "item"), ('"https://api.shop.dev/v2/%s/items/%d/tax/9"', "item"),
    ('"https://api.shop.dev/v2/{}/items/{id}/taxes"', None), ('"https://api.shop.dev/v2/items/8/tax"', None),
    ('"https://legacy.shop.dev"', "host"), ('"legacy.shop.dev:8080/any/thing"', "host"), ('"mail@legacy.shop.dev"', None), ('"notlegacy.shop.dev"', None), ('"legacy.shop.device"', None),
    ('`https://${shop}.myshop.com/admin/api/2025-10/orders.json`', "ver"), ('"https://a.myshop.com/admin/api/2025-10"', "ver"), ('"https://" + s + ".myshop.com/admin/api/2025-10/x"', "ver"),
    ('"https://{}.myshop.com/admin/api/2025-10/x".format(s)', "ver"), ('`https://${shop}.myshop.com/admin/api/${v}/orders.json`', None), ('"https://myshop.com/admin/api/2026-01/x"', None),
])
def test_urls(tmp_path, text, found):
    assert ids(tmp_path, text, "a.ts") == ({found: "code"} if found else {})


@pytest.mark.parametrize("text, found", [
    ('get("/v7/orders")', True), ("get(`${BASE}/v7/orders/${id}`)", True), ('get(BASE + "/v7/orders?x")', True), (r'"\/v7\/orders"', True), ('"https://eu.shopkit.dev/v7/orders"', True),
    ('get("/v7/orders-export")', False), ('get("/api/v7/orders")', False), ('"https://other.com/v7/orders"', False), ('"http://localhost:80/v7/orders"', False), ('"//v7/orders"', False),
])
def test_bare_paths_need_their_context(tmp_path, text, found):
    assert "shopkit" in text or ids(tmp_path, text, "a.ts") == {}
    assert ids(tmp_path, "// uses SHOPKIT\n" + text, "a.ts") == ({"bare": "code"} if found else {})


def test_bare_versions(tmp_path):
    assert ids(tmp_path, 'v = "2025-10"') == {}
    assert ids(tmp_path, 'shop = 1\nversion = "2025-10"') == {"ver": "code"}
    assert ids(tmp_path, 'shop = 1\nday = "2025-10-01"; r = "1999-2025-10"; u = "https://cdn.dev/2025-10/x.js"') == {}


@pytest.mark.parametrize("text, where", [
    ("x = 'This was turned off, see https://legacy.shop.dev/news'", "mention"), ("x = 'curl -s -H \"a: b\" https://legacy.shop.dev/x'", "code"), ("x = 'Please send now: POST https://legacy.shop.dev/x'", "code"),
    ("x = 'host https://legacy.shop.dev/x'", "code"), ("x = 'Please do not use git@bucket.org'", "mention"),
])
def test_an_address_in_a_sentence(tmp_path, text, where):
    assert list(ids(tmp_path, text).values()) == [where]


# --- Where ---

@pytest.mark.parametrize("name, text, where", [
    ("a.py", '# gpt-4o-mini', "comment"), ("a.py", 'x = 1  # "gpt-4o-mini"', "comment"), ("a.py", 'x = "#"; y = "gpt-4o-mini"', "code"),
    ("a.py", 'def f():\n    """Uses\n    model="gpt-4o-mini"\n    """', "comment"), ("a.ts", '/* a\n * "gpt-4o-mini"\n */', "comment"), ("a.ts", '// "gpt-4o-mini"', "comment"),
    ("a.ts", 'const u = "https://x.dev"; const m = "gpt-4o-mini"', "code"), ("a.ts", 'const g = "src/**/*.ts";\nconst m = "gpt-4o-mini"', "code"), ("a.ts", "const s = `a // ${b}`; m('gpt-4o-mini')", "code"),
    ("a.yaml", "a: 1 # gpt-4o-mini", "comment"), ("a.sql", "-- 'gpt-4o-mini'", "comment"), ("a.go", 'p := `C:\\`\nm := "gpt-4o-mini"', "code"), ("a.html", '<!-- "gpt-4o-mini" -->', "comment"), ("a.ini", "; m=gpt-4o-mini", "comment"),
    ("tests/a.py", 'm = "gpt-4o-mini"', "test"), ("src/__tests__/a.ts", 'm = "gpt-4o-mini"', "test"), ("pkg/llm_test.go", 'm := "gpt-4o-mini"', "test"), ("a.spec.ts", 'm = "gpt-4o-mini"', "test"),
    ("integration_tests/a.py", 'm = "gpt-4o-mini"', "test"), ("examples/a.py", 'm = "gpt-4o-mini"', "test"), ("Shop.Tests/A.cs", 'm = "gpt-4o-mini";', "test"), ("docs/conf.py", 'm = "gpt-4o-mini"', "test"),
    ("src/a.rs", '#[cfg(test)]\nmod t { let m = "gpt-4o-mini"; }', "test"), ("latest/contest.py", 'm = "gpt-4o-mini"', "code"),
])
def test_where(tmp_path, name, text, where):
    assert [w for *_, w in look(tmp_path, {name: text})] == [where]


def test_what_is_not_read(tmp_path):
    use = 'm = "gpt-4o-mini"'
    names = ["README.md", "a.rst", "notes.txt", "CHANGELOG.yaml", "CHANGES", "a.svg", "a.js.map", "app.min.js", "package-lock.json", "yarn.lock", "uv.lock", "data.csv", "node_modules/a.js",
             ".git/config", "third_party/a.py", "noosbridge/data/sunsets/x.yaml", "logo.png"]
    assert look(tmp_path, {**dict.fromkeys(names, use), "bundle.js": f"{use};" + "a=1;" * 400, "bin.dat": b"\0\1" + use.encode()}) == []
    assert [f for _, f, _, _ in look(tmp_path, {"history.py": use, "requirements/base.txt": "x==1"})] == ["history.py"]


def test_encodings_and_line_endings(tmp_path):
    use = 'a\r\nm = "gpt-4o-mini"\r\n'
    found = look(tmp_path, {"a.py": use, "b.py": use.encode("utf-16"), "c.py": b"\xef\xbb\xbf" + use.encode(), "d.py": "\u0130\u1e9e ".encode() + use.encode(), "e.py": b"\xff\xfd " + use.encode()})
    assert [(f, line) for _, f, line, _ in found] == [(f"{x}.py", 2) for x in "abcde"]


def test_a_notebook(tmp_path):
    cells = [{"cell_type": "markdown", "source": ["gpt-4o-mini"]},
             {"cell_type": "code", "source": ["import x\n", 'm = "gpt-4o-mini"'], "outputs": [{"text": ['m = "gpt-4-0613"\n']}]},
             {"cell_type": "code", "source": '# caf\u00e9\nk = "claude-opus-4-1-20250805"', "outputs": []}]
    text = json.dumps({"cells": cells}, indent=1)
    line = next(i for i, x in enumerate(text.split("\n"), 1) if "m = " in x)
    found = look(tmp_path, {"a.ipynb": text})
    assert [(id, where) for id, _, _, where in found] == [("mini", "code"), ("dated", "code")]
    assert found[0][2] == line and "claude-opus" in text.split("\n")[found[1][2] - 1]
    assert look(tmp_path, {"a.ipynb": "[" * 100_000}) == [] == look(tmp_path, {"a.ipynb": '{"cells": 7}'})


# --- Packages ---

@pytest.mark.parametrize("name, text", [
    ("package.json", '{\n "dependencies": {"old-pay": "^1"}}'), ("package.json", '{\n "devDependencies": {"@pay/old": "1"}}'), ("package.json", '{\n "dependencies": {"p": "npm:old-pay@1"}}'),
    ("requirements.txt", "\nold_pay==1.0"), ("requirements-dev.txt", "\nOLD.pay[x]>=1 ; python_version > '3'"), ("requirements/base.txt", "\nold-pay"),
    ("pyproject.toml", '[project]\ndependencies = ["old-pay>=1"]'), ("pyproject.toml", '[tool.poetry.group.x.dependencies]\nold-pay = "^1"'), ("Pipfile", '[packages]\nold-pay = "*"'),
    ("composer.json", '{\n"require": {"Pay/Old": "1"}}'), ("Gemfile", "\ngem 'old_pay', '~> 1'"), ("x.gemspec", "\n  s.add_dependency 'old_pay'"),
    ("App.csproj", '<Project>\n<PackageReference Version="1" Include="old.pay" />'), ("pom.xml", "<dependency>\n<groupId>com.pay</groupId>\n<artifactId>old</artifactId>"),
    ("build.gradle", '\nimplementation "com.pay:old:1.0"'), ("build.gradle.kts", '\nimplementation("com.pay:old:1.0")'), ("libs.versions.toml", '\nx = { group = "com.pay", name = "old", version = "1" }'),
    ("go.mod", "require (\n\tgithub.com/pay/old v1.2.3\n)"),
    ("setup.py", 'raise SystemExit  # never run\nsetup(name="x", install_requires=["old-pay>=1", "requests"])'), ("setup.py", 'import setuptools\r\nsetuptools.setup(extras_require={"x": ["Old.Pay[y]"]})'),
    ("setup.py", 'NEEDS = [\n    "old-pay",  # why\n]\nsetup(install_requires=NEEDS)'), ("setup.py", '\nsetup(install_requires="""old-pay\n  requests""")'),
    ("setup.cfg", "[options]\ninstall_requires = old-pay>=1"), ("setup.cfg", "[options.extras_require]\nx = old-pay"),
])
def test_packages(tmp_path, name, text):
    assert look(tmp_path, {name: text}) == [("sdk", name, 2, "code")]


@pytest.mark.parametrize("name, text", [
    ("package.json", '{"name": "old-pay", "scripts": {"old-pay": "x"}}'), ("package.json", '{"dependencies": {"old-pay-x": "1"}}'), ("package.json", '{"dependencies": ["old-pay"]}'), ("package.json", "[" * 99999),
    ("requirements.txt", "old-pay-extra==1\n# old-pay\nnot-old-pay"), ("Gemfile", "# gem 'old_pay_x'"), ("go.mod", "require github.com/pay/old v1.2.3 // indirect"), ("go.mod", "require github.com/pay/old/v2 v2.0.0"),
    ("pyproject.toml", "dependencies = [old-pay"), ("app.py", '"old-pay"'),
    ("setup.py", 'setup(name="old-pay", packages=["old-pay"], install_requires=["old-pay-x"], extras_require={"old-pay": ["x"]})'), ("setup.py", '# setup(install_requires=["old-pay"])'),
    ("setup.py", 'needs = ["old-pay"]\nneeds = []\nsetup(install_requires=needs)'), ("setup.py", 'check(install_requires=["old-pay"])'), ("setup.py", 'setup(install_requires=["old-pay"]'),
    ("app.py", 'setup(install_requires=["old-pay"])'),
    ("setup.cfg", "[metadata]\nname = old-pay\n[options]\ninstall_requires =\n  old-pay-x\n  # old-pay\npackages =\n  old-pay\n[options.extras_require]\nold-pay = x\n[other]\ninstall_requires = old-pay"),
])
def test_not_a_dependency(tmp_path, name, text):
    assert look(tmp_path, {name: text}) == []


def test_setup_py_is_read_without_warnings(tmp_path, recwarn):
    assert look(tmp_path, {"setup.py": 'x = "\\d"\nsetup(install_requires=["old-pay"])'}) == [("sdk", "setup.py", 2, "code")]
    assert not recwarn.list


def test_setup_cfg_lists_go_on_in_indented_lines(tmp_path):
    text = "[options]\r\ninstall_requires =\r\n  requests\r\n\r\n# why\r\n  old-pay>=1\r\n[options.extras_require]\r\nx =\r\n  y\r\n  pay<3\r\n"
    assert look(tmp_path, {"setup.cfg": text}) == [("range", "setup.cfg", 10, "code"), ("sdk", "setup.cfg", 6, "code")]


@pytest.mark.parametrize("kind, spec, below", [
    ("npm", "3.1.0", 1), ("npm", "3.2.0", 0), ("npm", "^2.9.1", 1), ("npm", "^3.1.0", 0), ("npm", "~3.1.0", 1), ("npm", "~3.2", 0), ("npm", "3.1", 1), ("npm", "3.1.x", 1), ("npm", "3", 0), ("npm", "2", 1),
    ("npm", ">=2 <3", 1), ("npm", ">=2", 0), ("npm", "<3.2", 1), ("npm", "<=3.1", 1), ("npm", "<=3", 0), ("npm", "1 - 2", 1), ("npm", "1.0.0 - 3.5.0", 0), ("npm", "^1 || ^2", 1), ("npm", "^2 || ^3", 0),
    ("npm", "*", 0), ("npm", "latest", 0), ("npm", "workspace:^1.0.0", 0), ("npm", "git+https://x.dev/pay#1.0.0", 0), ("npm", "", 0), ("npm", "3.1.0-beta.2", 1), ("npm", "^0.3.1", 1),
    ("pypi", "==3.1", 1), ("pypi", "~=3.1.2", 1), ("pypi", "~=3.1", 0), ("pypi", ">=2,<3", 1), ("pypi", ">=2,!=2.5", 0), ("pypi", "==3.1.*", 1), ("pypi", "==3.10", 0), ("pypi", "", 0),
    ("packagist", "~3.1", 0), ("packagist", "~3.1.4", 1), ("packagist", "^2.0|^1.0", 1), ("packagist", "dev-main", 0), ("rubygems", "~> 3.1", 0), ("rubygems", "~> 3.1.4", 1), ("rubygems", ">= 2, < 3", 1),
    ("maven", "3.1.9", 1), ("maven", "[2,3)", 1), ("maven", "[2,3.2]", 0), ("maven", "(,3.1]", 1), ("maven", "[3.1]", 1), ("maven", "[2,)", 0), ("maven", "3.+", 0), ("maven", "2.+", 1), ("maven", "${x}", 0),
    ("nuget", "3.1.0", 1), ("nuget", "3.*", 0), ("go", "v3.1.4", 1), ("go", "v3.2.0", 0), ("npm", "9" * 300, 0),
])
def test_versions_below(kind, spec, below):
    assert sunsets._concerned(kind, spec, None, "3.2") == bool(below)


@pytest.mark.parametrize("spec, found", [("^4.7.1", 1), ("4.0.0", 1), ("~4.9", 1), ("^3.9.0", 0), ("^5.0.0", 0), ("<5", 0), (">=4", 0), (">=4 <5", 1), ("4", 1), ("3 || 4", 0)])
def test_versions_from_and_below(tmp_path, spec, found):
    assert ids(tmp_path, json.dumps({"dependencies": {"pay-web": spec}}), "package.json") == ({"web4": "code"} if found else {})


@pytest.mark.parametrize("name, text", [
    ("package.json", '{"dependencies": {"pay": "%s"}}'), ("requirements.txt", "pay==%s  # pinned"), ("requirements.txt", "pay==%s --hash=sha256:9"), ("pyproject.toml", '[project]\ndependencies = ["pay[x] (==%s) ; os_name"]'),
    ("pyproject.toml", '[tool.poetry.dependencies]\npay = {version = "%s", extras = ["x"]}'), ("composer.json", '{"require": {"pay/pay": "%s"}}'), ("Gemfile", 'gem "pay", "%s", require: false'),
    ("a.csproj", '<PackageReference Include="Pay" Version="%s" />'), ("a.csproj", '<PackageReference Include="Pay">\n  <Version>%s</Version>'), ("go.mod", "require pay.dev/pay v%s"),
    ("pom.xml", "<groupId>com.pay</groupId><artifactId>pay</artifactId>\n<version>%s</version>"),
    ("pom.xml", "<pay.version>%s</pay.version><groupId>com.pay</groupId><artifactId>pay</artifactId><version>${pay.version}</version>"),
    ("build.gradle", "api 'com.pay:pay:%s'"), ("a.versions.toml", '[versions]\npay = "%s"\n[libraries]\nx = { group = "com.pay", name = "pay", version.ref = "pay" }'),
    ("setup.py", 'setup(install_requires=["pay==%s ; os_name"])'), ("setup.cfg", "[options]\ninstall_requires =\n  pay==%s ; os_name"),
])
def test_versions_in_manifests(tmp_path, name, text):
    assert ids(tmp_path, text % "3.1.0", name) == {"range": "code"}
    assert ids(tmp_path, text % "3.2.0", name) == {}
    assert ids(tmp_path, text.replace("%s", "latest"), name) == {}


# --- Hostile input ---

@pytest.mark.parametrize("name, text", [
    ("a.ts", '/*' * 400_000 + ' gpt-4o-mini'), ("a.ts", '`${' * 300_000 + ' gpt-4o-mini'), ("a.py", '"""' * 300_001 + 'gpt-4o-mini'), ("a.ts", "https://api.shop.dev/v2/" + "%s" * 400_000 + "!"),
    ("a.ts", "https://api.shop.dev/v2/{" * 40_000), ("a.py", "/gpt-4o-mini" * 80_000), ("a.py", "http://" * 100_000 + "/gpt-4o-mini"), ("a.html", "<!--" * 300_000 + "gpt-4o-mini"),
    ("a.py", '"' + "\\" * 900_001 + "gpt-4o-mini"), ("a.json", '{"a":' * 200_000 + '"gpt-4o-mini"'), ("a.ts", "shop " + ".myshop.com/admin/api/2025-10" * 30_000), ("a.py", '"' + "a, " * 300_000 + 'gpt-4o-mini"'),
    ("requirements.txt", "a" * 900_000 + "!\npay" + " " * 900_000 + "!"), ("pom.xml", "<groupId>" * 100_000), ("a.csproj", "<PackageReference " * 60_000), ("Gemfile", "gem 'pay'" + ", 'x'" * 200_000),
    ("build.gradle", "'a:" * 300_000), ("package.json", '{"dependencies": {"pay": "' + "1 || " * 100_000 + '"}}'), ("pyproject.toml", "a.b." * 100_000), ("pyproject.toml", "[" + '"a" . ' * 100_000), ("pyproject.toml", 'x."' + '\\"' * 400_000), ("a.py", "gpt-4o-mini:" + "a" * 900_000),
    ("setup.py", "install_requires=" + "[" * 900_000), ("setup.py", "r = [" + '"pay",' * 20_000 + "]\n" + "setup(install_requires=r)\n" * 10_000),
    ("setup.cfg", "[options]\ninstall_requires =\n  pay" + " " * 900_000 + "!"),
    ("a.json", '{"shop": [' + '"2025-10", ' * 150_000 + '""]}'), ("a.py", "".join(f'm = "table-model-{n % 6}"\n' for n in range(75_000))), ("a.py", 'x = ["' + '", "'.join(["gpt-4o-mini"] * 100_000) + '"]'),
    ("pyproject.toml", "[project]\ndependencies = [" + '"\\u0070ay==3.1", ' * 80_000 + "]"), ("package.json", '{"dependencies": {' + ", ".join(f'"a{n}": "npm:pay@3.1"' for n in range(60_000)) + "}}"),
    ("build.gradle", "".join(f"group: 'com.pay', name: 'pay', version.ref = 'v{n}'\n" for n in range(30_000))),
    ("pom.xml", "".join(f"<groupId>com.pay</groupId><artifactId>pay</artifactId><version>${{v{n}}}</version>\n" for n in range(20_000))),
])
def test_nothing_hangs(tmp_path, name, text):
    started = time.process_time()
    look(tmp_path, {name: text})
    assert time.process_time() - started < 5


# --- The command ---

APP = {"app/llm.py": 'import x\nMODEL = "gpt-4o-mini"\n', "app/b.ts": 'const a = "gpt-4o-mini"\nconst b = "gpt-4o-mini"\nconst c = "gpt-4"\n', "tests/test_llm.py": 'm = "claude-opus-4-1-20250805"\n'}


def test_text(run):
    code, out, err = run(files=APP)
    assert code == 0 and err == "" and "\x1b" not in out
    assert out.startswith("""\
STOPPED 147 days ago  2026-08-05  Acme AI: Mini
  used in  app/b.ts:1, 2
           app/llm.py:2
  instead  gpt-9
  proof    "Mini | 2026-08-05"
           https://example.com/mini

12 DAYS LEFT          2027-01-11  Acme AI: Four
  used in  app/b.ts:3
  proof    "Four | 2027-01-11"
           https://example.com/four

Not used, only named in tests, examples, comments, conditions or texts:

182 DAYS LEFT  end of 2027-06  Acme AI: Dated
  tests/test_llm.py:1  1 in tests or examples

2 stop dates found in the code, 1 already past. Next: 2027-01-11, in 12 days. 1
more only named, in tests, comments or texts.
Read 3 files in """)
    assert "last checked\non 2026-12-01" in out or "last checked on" in out.replace("\n", " ")
    assert "does not prove" in out.replace("\n", " ") and "import x" not in out
    assert max(map(len, out.split("\n"))) <= 80


def test_effects_are_never_called_stopped(run):
    code, out, _ = run(files={"a.py": 'u = "https://api.shop.dev/crm/v3/x"\nm = "swap-model-1"\n'})
    assert code == 0 and "STOPPED" not in out
    assert "SUPPORT ENDED 147 days ago" in out and "REPLACED IN 6 days" in out and out.index("SUPPORT ENDED") < out.index("REPLACED IN")
    assert "does not say that calls fail" in out and "Nothing in the code has a known day on which it stops. 2 more without a stop" in out.replace("\n", " ")
    _, out, _ = run(files={"b.py": 'm = "gpt-4"\n'})
    assert out.index("12 DAYS LEFT") < out.index("SUPPORT ENDED")
    assert run("--fail-within", "5")[0] == 0 and run("--fail-within", "5", "--strict")[0] == 1
    code, _, err = run("--strict")
    assert code == 2 and "--strict needs --fail-within" in err


def test_a_quote_that_is_gone(run):
    files = {"a.py": 'm = "gone-model-1"\n'}
    assert "https://example.com/gone\n           the page no longer shows this quote (seen until 2026-12-01)" in run(files=files)[1]
    assert json.loads(run("--json")[1])["findings"][0]["gone"] == "2026-12-20"
    assert "no longer shows this quote" in run("--format", "github")[1]


def test_many_places_stay_readable(run):
    line = 'u = "https://api.shop.dev/crm/v3/x"\n'
    out = run(files={f"src/f{n}.py": line * 50 for n in range(30)})[1]
    assert "src/f0.py:1, 2, 3, +47" in out and "and 26 files more" in out.replace("and 26 more files", "and 26 files more") and len(out.split("\n")) < 25


def test_colors_only_on_a_terminal(run, monkeypatch):
    run(files=APP)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
    monkeypatch.setenv("TERM", "xterm")
    assert "\x1b[1;31mSTOPPED" in run()[1]
    assert "\x1b" not in run("--no-color")[1]
    monkeypatch.setenv("NO_COLOR", "1")
    assert "\x1b" not in run()[1]


def test_nothing_found(run):
    out = run(files={"a.py": "x = 1"})[1].replace("\n", " ")
    assert out.startswith("No known stop date touches this code. Read 1 file in") and "from 5 providers" in out and "does not prove" in out
    assert "No source files" in run("empty", files={"empty/README.md": "gpt-4"})[1]


def test_fail_within(run):
    run(files=APP)
    assert [run("--fail-within", n)[0] for n in ("0", "11", "12")] == [1, 1, 1]
    assert [run("app", "--fail-within", n, "--today", "2026-08-01")[0] for n in ("3", "4")] == [0, 1]
    assert run("tests", "--fail-within", "9999")[0] == 0
    assert run("--fail-within", "9999", "c", files={"c/a.py": '# gpt-4o-mini\nif m == "gpt-4": pass\n'})[0] == 0
    assert "Exit code 1" in run("--fail-within", "0")[1]


def test_json(run):
    code, out, _ = run("--json", "--fail-within", "0", files=APP)
    data = json.loads(out)
    assert code == 1 and data["failed"] and data["version"] == 1 and data["files"] == 3 and data["today"] == "2026-12-30"
    assert data["record"] == {"providers": 5, "entries": 26, "searched": 26, "checked": "2026-12-01"}
    first = data["findings"][0]
    assert {k: first[k] for k in ("provider", "id", "effect", "status", "date", "day", "days_left", "instead")} == {
        "provider": "acme", "id": "mini", "effect": "stops", "status": "past", "date": "2026-08-05", "day": "2026-08-05", "days_left": -147, "instead": "gpt-9"}
    assert first["places"][0] == {"file": "app/b.ts", "line": 1, "name": "gpt-4o-mini", "in": "code"}
    assert data["findings"][-1]["day"] == "2027-06-30" and data["findings"][-1]["places"][0]["in"] == "test"
    assert set(data["skipped"]) == {"folders", "large", "links", "unreadable", "binary"}
    listed = json.loads(run("--list", "--json")[1])
    assert len(listed["sunsets"]) == 26 and "find" in listed["sunsets"][0]


def test_github(run, monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    (tmp_path / "summary.md").write_text("before\n")
    code, out, _ = run("--format", "github", "--fail-within", "5", files={**APP, "app/a,b%0A.py": 'm = "gpt-4o-mini"\n'} if os.name != "nt" else APP)
    lines = out.split("\n")
    assert code == 1
    if os.name != "nt":
        assert lines[0].startswith("::error file=app/a%2Cb%250A.py,line=1,title=Acme AI%3A Mini::Mini (Acme AI) stopped on 2026-08-05, 147 days ago. Use instead: gpt-9.")
    assert any(x.startswith("::warning file=app/b.ts,line=3,title=Acme AI%3A Four::") for x in lines)
    summary = (tmp_path / "summary.md").read_text("utf-8")
    assert summary.startswith("before\n## NoosBridge") and "| **STOPPED 147 days ago**<br>2026-08-05 | Acme AI: Mini |" in summary
    assert r"\| 2026-08-05](https://example.com/mini)" in summary


def test_github_escapes():
    line = sunsets._command("error", "a:b,c", "x\r\n::set-output::%", "a\nb,c:d.py", 3)
    assert line == "::error file=a b%2Cc%3Ad.py,line=3,title=a%3Ab%2Cc::x  ::set-output::%25" and "\n" not in line
    assert sunsets._markdown("a|b<img>[x](y)`") == r"a\|b&lt;img&gt;\[x\]\(y\)\`"


@pytest.mark.skipif(os.name == "nt", reason="Windows does not allow such names")
def test_control_characters_never_reach_the_terminal(run):
    evil = registry.parse("evil", HEAD.format(name='"E\\e[31m"') + entry("x", title="T\\e]0;x\\a", tokens=["evil-model-1"], more='instead: "\\e[2J"'))
    files = {"a\x1b[2J\n.py": 'm = "evil-model-1"\n', os.fsdecode(b"b\xff.py"): 'm = "evil-model-1"\n'}
    registry_load = registry.load_all
    registry.load_all = lambda: (evil,)
    try:
        for how in ("text", "json", "github"):
            code, out, _ = run("--format", how, files=files)
            assert code == 0 and "\x1b" not in out and "\a" not in out and "evil.model" not in out
            out.encode()
    finally:
        registry.load_all = registry_load


def test_vietnamese(run, monkeypatch):
    out = run("--lang", "vi", files=APP)[1]
    assert out.startswith("ĐÃ DỪNG 147 ngày") and "dùng ở" in out and "CÒN 12 NGÀY" in out
    monkeypatch.setenv("LANG", "vi_VN.UTF-8")
    assert run()[1] == out or run()[1].startswith("ĐÃ DỪNG")
    assert run("--lang=en")[1].startswith("STOPPED")
    monkeypatch.setenv("LC_ALL", "C")
    assert run()[1].startswith("STOPPED")
    assert "không phải thư mục" in run("app", "nope", "--lang", "vi")[2]


def test_both_languages_have_the_same_blanks():
    for key, (english, vietnamese) in sunsets.WORDS.items():
        assert set(re.findall(r"\{(\w+)\}", english)) == set(re.findall(r"\{(\w+)\}", vietnamese)), key


def test_list(run):
    out = run("--list")[1]
    assert "Acme AI: Mini" in out and "26 stop dates, 5 providers." in out
    out = run("--list", "acme")[1]
    assert "names    gpt-4-0613, gpt-4" in out and "Shop" not in out
    code, _, err = run("--list", "acmee")
    assert code == 2 and "Did you mean acme?" in err


def test_routes(run, tmp_path):
    run(files=APP)
    assert run("app")[1] != "" and run("sunsets", "app")[0] == 0
    code, _, err = run("chekc")
    assert code == 2 and err.startswith('Error: "chekc" is neither a command nor a folder. Did you mean check?') and "Lỗi" not in err
    code, _, err = run("app", "nope")
    assert code == 2 and err == "Error: nope is not a folder.\n"
    for argv in (["--today", "30/12/2026"], ["--fail-within", "soon"], ["--fail-within", "-1"]):
        with pytest.raises(SystemExit) as e:
            cli.main(argv)
        assert e.value.code == 2


def test_help_is_english_and_leads_with_this_command(capsys, monkeypatch):
    monkeypatch.setenv("LANG", "vi_VN.UTF-8")
    assert cli.main(["--help"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("usage: noosbridge [DIR ...]") and "speak Vietnamese for now" in out and all(f"  {name} " in out for name in cli.HELP)
    assert "Shows which APIs" in out


def test_the_other_commands_are_still_there(capsys):
    for name in cli.HELP:
        with pytest.raises(SystemExit) as e:
            cli.main([name, "--help"])
        assert e.value.code == 0 and (name if name != "sunsets" else "--fail-within") in capsys.readouterr().out
    assert cli.main(["scan", "no-such-folder"]) == 2
    assert capsys.readouterr().err.startswith("Lỗi: ")


def test_the_same_folder_twice_and_paths_outside(run, tmp_path, monkeypatch):
    run(files=APP)
    assert run("app", "./app")[1].count("app/llm.py") == 1
    monkeypatch.chdir(tmp_path / "tests")
    assert "../app/llm.py:2" in run("../app")[1]
    assert f"{(tmp_path / 'app').as_posix()}/llm.py:2" in run(str(tmp_path / "app"))[1]


def test_a_cp1252_terminal(tmp_path):
    write(tmp_path, {"a.py": 'm = "claude-opus-4-1-20250805"\n'})
    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "LC_ALL": "C", "PYTHONUTF8": "0"}
    done = subprocess.run([sys.executable, "-m", "noosbridge", str(tmp_path), "--lang", "vi"], capture_output=True, env=env)
    assert done.returncode == 0 and "Bộ dữ liệu".encode() in done.stdout.replace(b"\r\n", b" ")


def test_the_real_record_can_be_searched(tmp_path):
    providers = registry.load_all()
    index = sunsets.Index(providers)
    assert all(index.words) and sum(map(len, index.words.values())) >= sum(len(s.find.tokens) + len(s.find.urls) for p in providers for s in p.sunsets)


@pytest.mark.parametrize("name, text", [
    ("a.py", 'from openai import AsyncOpenAI\nx = f(model="gpt-4o-mini")'), ("a.py", 'from langchain_openai import ChatOpenAI\nllm = ChatOpenAI(model="gpt-4o-mini")'), ("a.ts", 'import { ChatOpenAI } from "@langchain/openai";\nf({ model: "gpt-4o-mini" })'),
    ("a.go", 'c := openai.NewClient(key)\nr := R{Model: "gpt-4o-mini"}'), ("a.rb", 'c = OpenAI::Client.new\nc.chat(parameters: { model: "gpt-4o-mini" })'), ("a.php", "$c = OpenAI::client($k);\n$c->chat()->create(['model' => 'gpt-4o-mini']);"),
    ("A.java", 'import com.openai.client.okhttp.OpenAIOkHttpClient;\nvar p = b.model("gpt-4o-mini");'), (".env.example", "OPENAI_API_KEY=\nOPENAI_MODEL=gpt-4o-mini"),
])
def test_the_usual_ways_to_call_openai(tmp_path, name, text):
    write(tmp_path, {name: text})
    assert {f.sunset.id for f in sunsets.search([tmp_path], registry.load_all()).findings if f.real} == {"gpt-4o-gpt-4.1"}


@pytest.mark.parametrize("text", [
    'import OpenAI, { AzureOpenAI } from "openai";\nconst c = new AzureOpenAI({});\nc.chat({ model: "gpt-4o" })', 'from langchain_openai import AzureChatOpenAI\nm = AzureChatOpenAI(model="gpt-4o")',
    'import openai\nc = openai.AzureOpenAI()\nc.chat(model="gpt-4o")',
])
def test_models_on_azure_have_the_dates_of_azure(tmp_path, text):
    write(tmp_path, {"a.ts": text})
    assert {f.provider.slug for f in sunsets.search([tmp_path], registry.load_all()).findings} <= {"azure-openai"}


@pytest.mark.parametrize("name, text, found", [
    ("a.py", 'from google import genai\nc = genai.Client()\nc.models.generate_content(model="gemini-2.5-flash")', True), ("a.ts", 'import { GoogleGenAI } from "@google/genai";\nai.models.generateContent({ model: "gemini-2.5-flash" })', True),
    ("a.py", 'from google import genai\nc = genai.Client(vertexai=True)\nc.models.generate_content(model="gemini-2.5-flash")', False),
])
def test_gemini_and_not_vertex(tmp_path, name, text, found):
    write(tmp_path, {name: text})
    assert ("google-gemini" in {f.provider.slug for f in sunsets.search([tmp_path], registry.load_all()).findings if f.real}) == found


@pytest.mark.skipif(os.name == "nt", reason="Windows does not allow such names")
def test_a_file_name_is_no_command_for_github(run):
    _, out, _ = run(files={"::stop-commands::x.py": 'm = "gpt-4o-mini"\n', "a ##[add-mask]e.py": 'm = "gpt-4o-mini"\n'})
    assert "./::stop-commands::x.py" in out and "##[" not in out and not any(line.strip().startswith("::") for line in out.splitlines())
