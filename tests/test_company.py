"""The rules that decide what the AI company may merge without a person. No network, no AI."""
import datetime as dt
import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
if not (ROOT / "company").is_dir():
    pytest.skip("not in this package", allow_module_level=True)
sys.path.insert(0, str(ROOT / "company"))
import engine  # noqa: E402
from noosbridge import registry  # noqa: E402

FILE = """
name: Acme
category: ai
homepage: https://acme.example
pages: [https://docs.acme.example/deprecations]
sunsets:
  - {id: old-1, title: Old model 1, kind: model, date: 2027-01-14, quote: "old-1 | January 14, 2027", source: "https://docs.acme.example/deprecations", checked: 2026-12-30}
"""
ACME = registry.parse("acme", FILE)
NEW = replace(ACME.sunsets[0], id="old-2", title="Old model 2")
KNOWN = [{"slug": "beta", "name": "Beta", "category": "ai", "homepage": "https://beta.example", "pages": ["https://beta.example/changes"]}]
BETA = registry.Provider("beta", "Beta", "ai", "https://beta.example", ("https://beta.example/changes",), (replace(NEW, source="https://beta.example/changes"),))


def judge(new, verdicts=None, old=None):
    return engine.judge_data({"acme": ACME} if old is None else old, {p.slug: p for p in new}, verdicts or {}, KNOWN)


def test_a_proven_and_confirmed_entry_needs_nobody():
    assert judge([replace(ACME, sunsets=(*ACME.sunsets, NEW))], {"acme/old-2": True}) == []
    assert judge([ACME, BETA], {"beta/old-2": True}) == []


@pytest.mark.parametrize("change, verdicts, reason", [
    (replace(ACME, sunsets=(*ACME.sunsets, NEW)), {}, "did not confirm"),
    (replace(ACME, sunsets=(*ACME.sunsets, NEW)), {"acme/old-2": False}, "did not confirm"),
    (replace(ACME, sunsets=()), {}, "was removed"),
    (replace(ACME, homepage="https://evil.example"), {}, "homepage or country changed"),
    (replace(ACME, sunsets=(*ACME.sunsets, replace(NEW, source="https://evil.example/x"))), {"acme/old-2": True}, "new host: evil.example"),
    (replace(ACME, pages=(*ACME.pages, "https://evil.example/x")), {}, "new host: evil.example"),
    (replace(ACME, sunsets=(*ACME.sunsets, replace(NEW, note="See www.evil.example"))), {"acme/old-2": True}, "a link or markup"),
    (replace(ACME, sunsets=(*ACME.sunsets, replace(NEW, instead="<b>x</b>"))), {"acme/old-2": True}, "a link or markup"),
    (replace(ACME, ignore=("2027",)), {"acme/ignore": True}, "too short"),
    (replace(ACME, ignore=("brownout on",)), {}, "did not confirm the new texts"),
    (replace(ACME, sunsets=(replace(ACME.sunsets[0], date="2027-02-14"),)), {"acme/old-1": True}, "does not contain the date"),
    (replace(ACME, sunsets=tuple(replace(NEW, id=f"m-{i}") for i in range(40))), {f"acme/m-{i}": True for i in range(40)}, "changed at once"),
])
def test_what_a_person_has_to_look_at(change, verdicts, reason):
    assert any(reason in why for why in judge([change], verdicts)), judge([change], verdicts)


def test_new_providers_only_from_the_list_and_exactly_as_listed():
    other = replace(BETA, slug="gamma")
    assert "not in company/candidates.yaml" in judge([ACME, other], {"gamma/old-2": True})[0]
    assert "differ from company/candidates.yaml" in judge([ACME, replace(BETA, name="Beta!")], {"beta/old-2": True})[0]
    assert "the file is gone" in judge([])[0]


def code(path="noosbridge/sunsets.py", before="import re\n", after="import re\nx = 1\n", **more):
    files = {path: (before, after), "tests/test_x.py": ("", "def test_x():\n    assert True\n"), **more}
    return engine.judge_code(files, {"100644"}, {"example.com"})


def test_an_ordinary_change_needs_nobody():
    assert code() == ([], [])
    assert code(after="import re\nimport json\nfrom .openapi import clean\nLINK = 'https://example.com/x'\n") == ([], [])


@pytest.mark.parametrize("path", [".github/workflows/tests.yml", ".github/actions/ai-turn/action.yml", "company/engine.py", "action.yml", "pyproject.toml", ".gitattributes",
                                  "CLAUDE.md", ".claude/settings.json", ".mcp.json", "tools/run.sh", "noosbridge/../company/engine.py", "conftest.py", "setup.py", "noosbridge/x.pth"])
def test_the_machinery_is_closed(path):
    assert code(path=path)[0], path


@pytest.mark.parametrize("line", [
    "import subprocess", "import os", "from os import system", "import urllib.request", "import socket, re", "from . import watch", "from .watch import Web", "import noosbridge.watch",
    "eval('1')", "__import__('os')", "getattr(re, 'x')", "re.sre_compile.sys.modules['os'].system('id')", "open('x', 'w')", "p.write_text('x')", "p.unlink()", "yaml.load(x, Loader=yaml.Loader)",
    "().__class__.__bases__", "__builtins__", "f = globals", "importlib.import_module('os')", "u = 'https://evil.example/x'", "u = '//evil.example/x'",
])
def test_new_powers_need_a_person(line):
    refuse, person = code(after=f"import re\n{line}\n")
    assert person and not refuse, line


def test_powers_that_were_there_before_are_no_news():
    assert code(before="import os\nos.environ\nopen('a')\n", after="import os\nos.environ\nopen('a')\nx = 1\n") == ([], [])
    assert code(before="import os\nopen('a')\n", after="import os\nopen('a')\nopen('b')\n")[1]


@pytest.mark.parametrize("path, text", [
    ("site/static/board.js", "fetch('/x')"), ("site/static/board.js", "el.innerHTML = x"), ("noosbridge/data/web/index.html", "<img src=x onerror=y>"),
    ("noosbridge/data/vendors/ghn.yaml", "aliases: [nhanh]"), ("noosbridge/data/sunsets/openai.yaml", "name: x"),
])
def test_pages_and_data_need_a_person(path, text):
    refuse, person = code(path=path, before="", after=text)
    assert person and not refuse


def test_the_rest_of_the_rules():
    assert "looks like a key" in code(after="k = 'sk-ant-oat01-abc'")[0][0]
    assert "not valid Python" in code(after="def (")[0][0]
    assert "no test did" in engine.judge_code({"noosbridge/scan.py": ("", "x = 1\n")}, {"100644"}, set())[1][0]
    assert "too much" in code(after="\n".join(f"x{i} = {i}" for i in range(900)))[1][0]
    assert "links and executables" in engine.judge_code({"docs/a.md": ("", "x")}, {"120000"}, set())[0][0]
    assert "is deleted" in code(after=None)[1][0]


def test_words_of_strangers_stay_in_their_block():
    text = engine.plain("hi @someone\n````\n<img src=x> [a](https://evil.example)")
    assert text.startswith("```text\n") and text.endswith("\n```") and text.count("```") == 2


def test_the_extract_keeps_what_is_near_a_date():
    lines = [f"line {i}" for i in range(200)]
    lines[100] = "old-1 stops on March 3, 2027"
    text = engine.extract(lines, dt.date(2026, 12, 30))
    assert "old-1" in text and "line 92" in text and "line 50" not in text


def git(folder, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=folder, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    (tmp_path / "noosbridge").mkdir()
    (tmp_path / "noosbridge/a.py").write_bytes(b"x = 1\n")
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "core.autocrlf", "false")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "one")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def patch_of(repo, path, text):
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(text)
    git(repo, "add", "-A")
    done = subprocess.run(["git", "diff", "--cached", "--binary", "HEAD"], cwd=repo, check=True, capture_output=True).stdout
    git(repo, "reset", "-q", "--hard")
    out = repo.parent / "change.patch"
    out.write_bytes(done)
    return out


def test_a_patch_is_read_from_git_and_not_from_its_own_words(repo):
    assert engine.apply(patch_of(repo, "noosbridge/a.py", b"x = 2\n"))
    assert engine.staged() == ({"noosbridge/a.py": ("x = 1\n", "x = 2\n")}, {"100644"})


@pytest.mark.parametrize("path", [".github/actions/ai-turn/action.yml", "company/engine.py"])
def test_a_patch_cannot_bring_its_own_machinery_into_the_next_round(repo, path):
    with pytest.raises(SystemExit, match="refused"):
        engine.take(type("Args", (), {"patch": str(patch_of(repo, path, b"evil"))}))


def test_the_settings_and_roles_fit_together():
    for name, role in engine.ROLES.items():
        assert (ROOT / "company/roles" / f"{name}.md").is_file()
        assert role["turns"] <= 100 and role["usd"] <= 10 and role.get("schema") in (None, *engine.SCHEMAS)
    slugs = [c["slug"] for c in engine.candidates()]
    assert len(slugs) == len(set(slugs)) > 20
    for c in engine.candidates():
        assert registry.problems(registry.Provider(c["slug"], c["name"], c["category"], c["homepage"], tuple(c["pages"]))) == []


@pytest.mark.parametrize("path", sorted((ROOT / ".github").rglob("*.yml")), ids=lambda p: p.name)
def test_the_token_never_meets_a_shell_a_strangers_text_or_write_access(path):
    text = path.read_text("utf-8")
    flow = yaml.safe_load(text)
    for name, job in (flow.get("jobs") or {}).items():
        said = json.dumps(job)
        if "ai-turn" in said:
            assert job["permissions"] == {"contents": "read"}, name
            assert "github.token" not in said and "GITHUB_TOKEN" not in said, name
        for step in job.get("steps", []):
            assert "${{" not in step.get("run", ""), f"{name}: values go through env"


# --- The whole way to main, with a local repository in the place of GitHub ---

@pytest.fixture
def hub(tmp_path, monkeypatch):
    """A clone with a bare remote. gh() is played by a small stand-in that merges by pushing."""
    remote, here, calls = tmp_path / "remote.git", tmp_path / "here", []
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    git(tmp_path, "init", "-q", "-b", "main", str(here))
    for name, text in {"noosbridge/__init__.py": '__version__ = "0.3.0"\n', "noosbridge/a.py": "x = 1\n", "noosbridge/data/sunsets/acme.yaml": FILE.lstrip(), "action.yml": "x\n",
                       "pyproject.toml": '[project]\nversion = "0.3.0"\n', "CHANGELOG.md": "# Changelog\n\n## [Unreleased]\n\n## [0.3.0] - 2026-12-30\n\n### Added\n\n- x\n",
                       "uv.lock": '[[package]]\nname = "noosbridge"\nversion = "0.3.0"\n',
                       "tools/sunsets.py": "import sys\nprint('bad: the quote is gone') if 'broken' in open('noosbridge/data/sunsets/' + sys.argv[2] + '.yaml').read() else None\nprint('sum')\nsys.exit('broken' in open('noosbridge/data/sunsets/' + sys.argv[2] + '.yaml').read())\n"}.items():
        (here / name).parent.mkdir(parents=True, exist_ok=True)
        (here / name).write_bytes(text.encode())
    for args in (("config", "core.autocrlf", "false"), ("add", "-A"), ("commit", "-qm", "one"), ("tag", "v0"), ("remote", "add", "origin", str(remote)), ("push", "-q", "origin", "main", "v0")):
        git(here, *args)
    monkeypatch.chdir(here)
    real, open_prs = engine.run, []

    def run(*cmd, **kw):
        if cmd[0] != "gh":
            return real(*cmd, **kw)
        calls.append(cmd[1:])
        if cmd[1:3] == ("pr", "create"):
            open_prs.append(cmd[cmd.index("--head") + 1])
        if cmd[1:3] == ("pr", "merge"):
            real("git", "push", "origin", f"{cmd[3]}:main")
        return "[]" if "--json" in cmd else ""
    monkeypatch.setattr(engine, "run", run)
    monkeypatch.setattr(engine, "tests_of", lambda commit, patience: "success")
    monkeypatch.setattr(engine, "candidates", lambda: KNOWN)
    return type("Hub", (), {"path": here, "calls": calls, "opened": open_prs, "at": staticmethod(lambda ref, path: real("git", "show", f"{ref}:{path}")),
                            "commit": staticmethod(lambda ref: real("git", "ls-remote", "origin", ref).split()[0])})


def entry_text(id, quote="January 14, 2027", source="https://docs.acme.example/deprecations"):
    return f'  - {{id: {id}, title: Thing {id}, kind: model, date: 2027-01-14, quote: "{id} | {quote}", source: "{source}", checked: 2026-12-30}}\n'


def test_good_data_goes_live_and_doubtful_data_waits(hub):
    folder = hub.path / "noosbridge/data/sunsets"
    acme = (folder / "acme.yaml").read_bytes().decode()
    (folder / "acme.yaml").write_bytes((acme + entry_text("old-2")).encode())
    (folder / "beta.yaml").write_bytes(("name: Beta\ncategory: ai\nhomepage: https://beta.example\npages: [https://beta.example/changes]\nsunsets:\n"
                                        + entry_text("b-1", source="https://beta.example/changes") + "# broken\n").encode())
    git(hub.path, "add", "-A")
    patch = hub.path.parent / "data.patch"
    patch.write_bytes(subprocess.run(["git", "diff", "--cached", "--binary", "HEAD"], cwd=hub.path, check=True, capture_output=True).stdout)
    git(hub.path, "reset", "-q", "--hard")
    review = hub.path.parent / "answer.json"
    review.write_text(json.dumps({"entries": [{"id": "acme/old-2", "ok": True, "why": ""}, {"id": "beta/b-1", "ok": True, "why": ""}]}), "utf-8")
    engine.publish_data(type("Args", (), {"patch": str(patch), "review": str(review), "answer": str(patch.with_name("none"))}))
    assert [b.rpartition("-")[0] if "day" in b else b for b in hub.opened] == ["company/data-beta", "company/data-day-" + dt.date.today().isoformat()[:-3]]
    git(hub.path, "fetch", "-q", "origin")
    assert "old-2" in hub.at("origin/main", "noosbridge/data/sunsets/acme.yaml")
    assert subprocess.run(["git", "cat-file", "-e", "origin/main:noosbridge/data/sunsets/beta.yaml"], cwd=hub.path, capture_output=True).returncode
    assert hub.commit("refs/tags/v0") == hub.commit("refs/heads/main")  # only the record changed, so users of the action get it now


def test_new_code_reaches_the_action_only_with_a_release(hub, monkeypatch):
    before = hub.commit("refs/tags/v0")
    (hub.path / "noosbridge/a.py").write_bytes(b"x = 2\n")
    (hub.path / "CHANGELOG.md").write_bytes((hub.path / "CHANGELOG.md").read_bytes().replace(b"[Unreleased]\n", b"[Unreleased]\n\n### Fixed\n\n- y\n"))
    git(hub.path, "add", "-A")
    assert engine.finish("company/issue-1", "Fix", "Body", [])
    assert hub.commit("refs/tags/v0") == before != hub.commit("refs/heads/main")
    engine.release(None)
    assert not any(c[:2] == ("release", "create") for c in hub.calls)  # too fresh
    monkeypatch.setitem(engine.LIMITS, "soak_days", 0)
    engine.release(None)
    assert ("release", "create", "v0.3.1") in [c[:3] for c in hub.calls]
    git(hub.path, "fetch", "-q", "--force", "--tags", "origin")
    assert hub.commit("refs/tags/v0") == hub.commit("refs/heads/main") and 'version = "0.3.1"' in hub.at("v0", "pyproject.toml")
    assert 'version = "0.3.1"' in hub.at("v0", "uv.lock")
    assert "## [Unreleased]\n\n## [0.3.1] - " in hub.at("v0", "CHANGELOG.md")


def test_what_a_person_has_to_decide_is_never_merged(hub):
    (hub.path / "noosbridge/a.py").write_bytes(b"x = 2\n")
    git(hub.path, "add", "-A")
    assert not engine.finish("company/issue-2", "Fix", "Body", ["it opens connections"])
    assert not any(c[:2] == ("pr", "merge") for c in hub.calls)
    assert any(engine.PERSON in c for c in hub.calls)


def test_a_change_that_breaks_main_is_taken_back(hub, monkeypatch):
    (hub.path / "noosbridge/a.py").write_bytes(b"x = 2\n")
    git(hub.path, "add", "-A")
    assert engine.finish("company/issue-3", "Fix", "Body", [])
    git(hub.path, "switch", "-q", "main")
    git(hub.path, "pull", "-q", "origin", "main")
    log = hub.path.parent / "tests.txt"
    log.write_text("1 failed", "utf-8")
    engine.health(type("Args", (), {"log": str(log)}))
    git(hub.path, "fetch", "-q", "origin")
    assert hub.at("origin/main", "noosbridge/a.py") == "x = 1\n", hub.calls
    assert any(c[:2] == ("issue", "create") and engine.REST in c for c in hub.calls)
