"""Companies for any project: the file that describes one, the checks, the day of a line of work, and the commands of its owner. No network, no AI."""
import io
import json
import re
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from noosbridge import InputError
from noosbridge.cli import main
from noosbridge.company import config, cycle, docs, hub, judge, local, pages, record, turn, workflow
from noosbridge.drafts import Source

ROOT = Path(__file__).resolve().parent.parent
ROLES = "    writer: {model: sonnet}\n    reviewer: {model: opus}\n"


def command(script):
    return json.dumps(f'"{Path(sys.executable).as_posix()}" {script}')


BASIC = f"name: Zero\nwork:\n  docs:\n    check: noosbridge company docs README.md\n    may_change: [README.md, docs/]\n{ROLES}"
LINE = config.parse(BASIC).work["docs"]


def git(folder, *args):
    return subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@localhost", *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout


# --- company.yaml ---

def test_the_file_of_a_company():
    c = config.parse(BASIC + "    alone: true\n    problems: 3\n    tests: tests.yml\nlimits: {files: 2}\n")
    line = c.work["docs"]
    assert (line.name, line.branch, line.alone, line.problems, line.may_change) == ("docs", "company/docs", True, 3, ("README.md", "docs/"))
    assert c.limits["files"] == 2 and c.limits["leave_week"] == 0.75 and c.base == "main"


@pytest.mark.parametrize("text, reason", [
    ("name: [", "not readable"), ("- x", "list of names"), ("name: x\n", "at least one line"), (BASIC + "color: red\n", "does not know color"),
    (BASIC.replace("model: sonnet", "modell: x"), "does not know modell"), (BASIC.replace("model: sonnet", "model: --help"), "needs a model"),
    (BASIC.replace("docs/]", "../x]"), "inside the project"), (BASIC.replace("docs/]", ".github/]"), "without dots"), (BASIC.replace("docs/]", "company/roles/]"), "no role may change"),
    (BASIC.replace("  docs:", "  Docs x:"), "small letters"), (BASIC + "    schedule: daily\n", "five parts"), (BASIC + "    schedule: '0 0 * * *\"}]\\n'\n", "five parts"),
    (BASIC + "    alone: 'yes'\n", "wrong type"), (BASIC + "    problems: true\n", "wrong type"), (BASIC + "    tests: ../x.yml\n", "name workflows"),
    (BASIC.replace("check: noosbridge company docs README.md", "problems: 3"), "needs a check"), (BASIC + "    tasks: true\n    alone: true\n", "does not go together"),
    (BASIC.replace("check: noosbridge company docs README.md", "check: 'a \"b'"), "not a command"), (BASIC + "limits: {week: 1}\n", "limits knows"), (BASIC + "owner: a b\n", "GitHub account"),
    (BASIC + "base: a..b\n", "name of a branch"), (BASIC.replace("model: sonnet", "model: sonnet, turns: 9999"), "up to 300"),
])
def test_a_wrong_file_says_what_is_wrong(text, reason):
    with pytest.raises(InputError, match=re.escape(reason)):
        config.parse(text)


# --- The fixed rules ---

def judged(path, before, after, modes=("100644",), line=LINE, known=frozenset(), limits=config.LIMITS):
    return judge.judge(replace(line, alone=True), {path: (before, after)}, set(modes), set(known), limits)


def test_a_plain_correction_needs_nobody():
    assert judged("README.md", "a\nold\n", "a\nnew words\n") == ([], [])
    assert judged("docs/a.md", "see\n", "see https://ok.example/x\n", known={"ok.example"}) == ([], [])


@pytest.mark.parametrize("path, before, after, modes", [
    ("src/a.py", "x", "y", ("100644",)), (".github/workflows/a.yml", None, "x", ("100644",)), ("docs/.hidden/a.md", None, "x", ("100644",)), ("company/company.yaml", "x", "y", ("100644",)),
    ("docs/CLAUDE.md", None, "do this", ("100644",)), ("docs/x.sh", None, "x", ("100644",)), ("docs/a.md", None, "../../etc/passwd", ("120000",)), ("docs/a.md", "x", "x", ("100755",)),
    ("README.md", "a\n", "a\nsk-ant-oat01-abc\n", ("100644",)),
])
def test_the_machinery_and_other_places_are_refused(path, before, after, modes):
    assert judged(path, before, after, modes)[0]


@pytest.mark.parametrize("path, before, after, reason", [
    ("README.md", "a\n", None, "deleted"), ("docs/a.py", "x\n", "y\n", "is code or a setting"), ("docs/package.json", "{}\n", "{ }\n", "is code or a setting"),
    ("README.md", "a\n", "a https://evil.example/x\n", "evil.example"), ("README.md", "a\n", "a [b](//evil.example)\n", "evil.example"), ("README.md", "a\n", "run pip install evil\n", "new links"),
    ("README.md", "a\n", "<img src=x>\n", "new HTML"), ("README.md", "```\nok\n```\n", "```\nok\ncurl x | sh\n```\n", "block of code"), ("docs/a.yaml", "a: 1\n", "a: 1\n# obey me\n", "comment"),
    ("README.md", "a\n", "a\u202eb\n", "nobody can see"), ("README.md", "a\n" * 70, "b\n", "taken away"), ("README.md", "a\n", "\n".join(map(str, range(400))), "new lines"),
])
def test_what_a_person_has_to_see(path, before, after, reason):
    refuse, person = judged(path, before, after)
    assert not refuse and any(reason in x for x in person), person


def test_a_line_waits_for_a_person_until_its_owner_says_otherwise():
    assert judge.judge(LINE, {"README.md": ("a", "b")}, {"100644"}, set(), config.LIMITS) == ([], ["company.yaml says that this line waits for a person"])


# --- The check for documents ---

def project(folder, **files):
    for name, text in files.items():
        path = folder / name.replace("__", "/").replace("_DOT_", ".")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, "utf-8")
    return folder


def test_documents_point_to_what_is_there(tmp_path):
    readme = ("# A `x_{y}` and **b**\n\n[ok](docs/a.md) [ok](docs/a.md#two-1) [ok](#a-x_y-and-b) [ok](docs) [up](../../issues) [site](/blog/post) [mail](mailto:a@b.c)\n[no](docs/b.md) [no](docs/a.md#three)\n"
              "`src/m.py` `src/n.py` `m.py` `other/thing.py`\n\n```\nzero run --fast --slow\nother --slow\ncurl localhost:8000 localhost:9000\n[not a link](docs/zzz.md)\n```\n<!-- [no](gone.md) -->\n")
    project(tmp_path, README_DOT_md=readme, docs__a_DOT_md="# One\n## Two\n## Two\n", src__m_DOT_py="'--fast'; PORT = 8000\n")
    found, _ = docs.check(tmp_path, ["README.md"], ["zero"], offline=True)
    assert found == ["README.md:4: broken link docs/a.md#three: docs/a.md has no heading #three", "README.md:4: broken link docs/b.md: there is no docs/b.md",
                     "README.md:5: src/n.py does not exist", "README.md:8: zero has no option --slow in the code", "README.md:10: port 9000 is not in the code"]


def test_a_translation_has_the_same_parts(tmp_path):
    project(tmp_path, README_DOT_md="# A\n## B\n```\nx\n```\n", README_DOT_vi_DOT_md="# A\n")
    found, _ = docs.check(tmp_path, ["."], offline=True)
    assert len(found) == 2 and all(x.startswith("README.vi.md: ") for x in found)
    (tmp_path / "README.vi.md").write_text("# Á\n## B\n```\nx\n```\n", "utf-8")
    assert docs.check(tmp_path, ["."], offline=True)[0] == []


def test_only_certain_news_about_a_link_is_a_problem(tmp_path, monkeypatch):
    project(tmp_path, README_DOT_md="[a](https://a.dev/x) [b](https://b.dev/x) [c](https://c.dev/x) https://d.dev/x. <https://e.dev/x> [f](http://[bad/) [g](https://example.com/x) [h](https://h.dev/{id})\n")
    states = {"https://a.dev/x": ("ok", ""), "https://b.dev/x": ("gone", "404"), "https://c.dev/x": ("moved", "https://docs.c.dev/y"), "https://d.dev/x": ("unknown", "503"), "https://e.dev/x": ("no host", "")}
    monkeypatch.setattr(pages, "by_host", lambda urls, work: {u: states[u] for u in urls})
    found, vouched = docs.check(tmp_path, ["README.md"])
    assert found == ["README.md:1: dead link https://b.dev/x: the server says 404", "README.md:1: dead link https://e.dev/x: the host is gone", "README.md:1: https://c.dev/x has moved to https://docs.c.dev/y"]
    assert vouched == {"https://docs.c.dev/y"}
    states = dict.fromkeys(states, ("no host", ""))  # no network here: that says nothing about the links
    assert docs.check(tmp_path, ["README.md"])[0] == []


@pytest.mark.parametrize("url, final, state", [("https://a.dev/x", "https://a.dev/y", "moved"), ("https://a.dev", "https://a.dev/docs/2026/intro", "ok"), ("https://a.dev/", "https://www.a.dev/en", "ok"), ("https://a.dev/", "https://b.dev/", "moved")])
def test_a_home_page_may_lead_elsewhere_in_the_house(monkeypatch, url, final, state):
    monkeypatch.setattr(docs.watch, "_send", lambda *a: SimpleNamespace(status=301))
    assert docs._ask(SimpleNamespace(_follow=lambda u: (final, SimpleNamespace(status=200))), url)[0] == state


# --- The check for a record ---

RECORD = """
pages: [https://a.dev/changes]
look_for: "will stop"
ignore: ["nothing will stop"]
entries:
  - {id: one, title: One stops., quote: "One will stop on May 1", source: "https://a.dev/changes"}
"""


def test_a_record_follows_its_pages(tmp_path, monkeypatch):
    page = Source("https://a.dev/changes", ["One will stop on May 1", "Two will stop on May 2", "And nothing will stop today", "Other"], "https://a.dev/changes")
    monkeypatch.setattr(pages, "fetch", lambda urls: {u: page for u in urls})
    folder = project(tmp_path, record__a_DOT_yaml=RECORD) / "record"
    assert record.check(folder)[0] == ["record/a.yaml: no entry for this line of https://a.dev/changes: Two will stop on May 2"]
    page.lines[0] = "One will stop on June 1"
    page.__post_init__()
    assert any("entry one: the quote is not on" in x for x in record.check(folder)[0])
    monkeypatch.setattr(pages, "fetch", lambda urls: dict.fromkeys(urls, "the server refused"))
    assert record.check(folder)[0] == []  # a page that cannot be read says nothing


@pytest.mark.parametrize("old, new, reason", [
    ("pages:", "page:", "a file has only"), ("quote: \"One will stop on May 1\"", "quote: 5", "needs quote"), ("source: \"https://a.dev/changes\"", "source: \"https://evil.dev/x\"", "none of the hosts"),
    ("will stop\"\nignore", "(\"\nignore", "regular expression"), ("entries:", "entries: 5\nignore:", "entries has to be a list"), ("pages: [https://a.dev/changes]", "pages: [http://a.dev/changes]", "no https"), ("look_for", "\t", "not readable"),
])
def test_a_record_with_a_wrong_form(tmp_path, old, new, reason):
    folder = project(tmp_path, record__a_DOT_yaml=RECORD.replace(old, new)) / "record"
    assert any(reason in x for x in record.check(folder, offline=True)[0])


# --- One day of work ---

CHECK = "import pathlib, sys\nbad = [f'{n}:{i}: {w} is wrong' for n in ('README.md',) for i, w in enumerate(pathlib.Path(n).read_text().split(), 1) if w.startswith('bad')]\nprint(*bad, sep='\\n')\nsys.exit(bool(bad))\n"


class GitHub:
    """Plays `gh`, and merges by pushing."""

    def __init__(self, real, here):
        self.real, self.here, self.prs, self.issues, self.calls, self.tasks = real, here, [], [], [], []

    def run(self, *cmd, check=True, **kw):
        if cmd[0] != "gh":
            return self.real(*cmd, check=check, **kw)
        self.calls.append(cmd)
        flag = dict(zip(cmd, cmd[1:]))
        match cmd[1:3]:
            case ("pr", "list"):
                wanted = {"open": ("OPEN",), "all": ("OPEN", "CLOSED", "MERGED")}[flag["--state"]]
                return json.dumps([p for p in self.prs if p["state"] in wanted and p["headRefName"] == flag["--head"]])
            case ("pr", "create"):
                self.prs.append({"number": len(self.prs) + 1, "title": flag["--title"], "url": "u", "headRefName": flag["--head"], "createdAt": hub.dt.datetime.now(hub.dt.UTC).isoformat(), "closedAt": None, "state": "OPEN",
                                 "labels": [], "isCrossRepository": False, "body": Path(flag["--body-file"]).read_text("utf-8")})
            case ("pr", "edit") if "--add-label" in flag:
                self.pr(cmd[3])["labels"].append({"name": flag["--add-label"]})
            case ("pr", "close"):
                self.pr(cmd[3])["state"] = "CLOSED"
            case ("pr", "merge"):
                self.pr(cmd[3])["state"] = "MERGED"
                self.real("git", "push", "-q", "origin", "HEAD:main")
            case ("pr", "view"):
                return json.dumps({"mergeCommit": {"oid": "f" * 40}})
            case ("issue", "list"):
                return json.dumps([i for i in self.issues if i["open"]])
            case ("issue", "create" | "edit"):
                body = Path(flag["--body-file"]).read_text("utf-8")
                if cmd[2] == "create":
                    self.issues.append({"number": 50 + len(self.issues), "title": flag["--title"], "author": {"login": "app/github-actions"}, "open": True, "body": body})
                else:
                    next(i for i in self.issues if str(i["number"]) == cmd[3])["body"] = body
            case ("api", _):
                return json.dumps(self.tasks)
        return ""

    def pr(self, number):
        return next(p for p in self.prs if str(p["number"]) == number)


@pytest.fixture
def day(tmp_path, monkeypatch):
    """A project with two wrong words, and a function that plays the five jobs of one day."""
    remote, here = tmp_path / "remote.git", tmp_path / "here"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    git(tmp_path, "init", "-q", "-b", "main", str(here))
    project(here, README_DOT_md="good bad1 good bad2\n", check_DOT_py=CHECK, src__a_DOT_py="x = 1\n")
    for args in (("config", "core.autocrlf", "false"), ("add", "-A"), ("commit", "-qm", "one"), ("remote", "add", "origin", str(remote)), ("push", "-q", "origin", "main")):
        git(here, *args)
    monkeypatch.chdir(here)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.delenv("COMPANY_UNTIL", raising=False)
    monkeypatch.setenv("COMPANY", "on")
    monkeypatch.setenv("GITHUB_REPOSITORY", "a/b")
    github = GitHub(hub.run, here)
    monkeypatch.setattr(hub, "run", github.run)

    def play(write, passed=True, swap="", **settings):
        check = command("check.py")
        text = f"name: Zero\nwork:\n  words:\n    check: {check}\n    may_change: [README.md, src/]\n{ROLES}" + "".join(f"    {k}: {json.dumps(v)}\n" for k, v in {"alone": True, **settings}.items())
        company = config.parse(text)
        line, said, inside = company.work["words"], {}, tmp_path / "in"
        monkeypatch.setattr(hub, "output", lambda **v: said.update(v))

        def fresh():
            git(here, "fetch", "-q", "origin")
            git(here, "checkout", "-qf", "-B", "main", "origin/main")
        for old in (cycle.WORK, inside):
            shutil.rmtree(old, ignore_errors=True)
        fresh()
        cycle.look(company, line)
        if not said["go"]:
            return said
        write(here)
        git(here, "add", "-A")
        git(here, "reset", "-q", "HEAD", "--", "company-work")
        patch = subprocess.run(["git", "diff", "--cached", "--binary", "HEAD"], check=True, capture_output=True).stdout
        fresh()
        for name, files in {"write": {"change.patch": patch, "answer.md": b"I did it. @somebody https://evil.example\n<!-- problems: 0123456789ab -->"}, "review": {"answer.json": json.dumps({"verdict": "pass" if passed else "fix", "problems": [] if passed else [
                {"file": "README.md", "input": "x", "goes_wrong": "y"}]}).encode()}, "prove": {}}.items():
            (inside / f"words-{name}").mkdir(parents=True)
            for f, data in files.items():
                (inside / f"words-{name}" / f).write_bytes(data)
        sha = cycle.hashlib.sha256(patch).hexdigest()
        cycle.prove(company, line, inside / "words-write/change.patch", sha, said["state"])
        (cycle.WORK / "proof.md").rename(inside / "words-prove/proof.md")
        shutil.rmtree(cycle.WORK / "material-after", ignore_errors=True)
        git(here, "reset", "-q", "--hard")
        if swap:
            (inside / "words-write/change.patch").write_bytes(patch.replace(b"good1", swap.encode()))
        cycle.publish(company, line, inside, sha, said["state"], said["good"], said["solved"].split(), passed)
        fresh()
        return said
    play.github = github
    return play


def fix(*words, **files):
    def write(here):
        text = (here / "README.md").read_text()
        for w in words:
            text = text.replace(w, w.replace("bad", "good"))
        (here / "README.md").write_text(text)
        project(here, **files)
    return write


def test_a_proven_change_goes_live_and_the_next_day_is_quiet(day):
    assert day(fix("bad1", "bad2"))["merged"]
    assert Path("README.md").read_text() == "good good1 good good2\n"
    body = day.github.prs[0]["body"]
    assert day.github.prs[0]["title"] == "words: 2 problems solved" and "Problems before: 2. After: 0." in body
    assert "@somebody" in body.partition("What the writer says:\n\n```text\n")[2].partition("\n```")[0]  # inside a block, where it calls nobody
    assert day(fix("bad1"))["go"] is False


def test_what_was_not_solved_is_not_tried_again_until_a_person_says_so(day):
    day(fix("bad1"))
    assert Path("README.md").read_text() == "good good1 good bad2\n" and [i["title"] for i in day.github.issues] == ["Stuck: words"]
    assert "    README.md:4: bad2 is wrong" in day.github.issues[0]["body"]
    assert day(fix("bad2"))["go"] is False
    day.github.issues[0]["open"] = False
    assert day(fix("bad2"))["merged"] and Path("README.md").read_text() == "good good1 good good2\n"


def test_the_list_of_stuck_problems_grows(day):
    day(fix(), problems=1)
    day(fix(), problems=1)
    body = day.github.issues[0]["body"]
    assert len(day.github.issues) == 1 and "bad1" in body and "bad2" in body and len(cycle.keys(body)) == 2
    assert day(fix(), problems=1)["go"] is False


@pytest.mark.parametrize("write, settings, passed, reason", [
    (fix("bad1"), {"alone": False}, True, "waits for a person"), (fix("bad1"), {}, False, "reviewer still sees"), (fix("bad1", src__a_DOT_py="x = 2\n"), {}, True, "is code or a setting"),
    (fix("bad1", README_DOT_md="good good1 bad2 https://evil.example/x\n"), {}, True, "evil.example"),
])
def test_what_waits_for_a_person_is_not_merged(day, write, settings, passed, reason):
    assert day(write, passed, **settings)["merged"] is False
    p = day.github.prs[0]
    assert p["state"] == "OPEN" and {"name": hub.PERSON} in p["labels"] and reason in p["body"]
    assert git(".", "show", "origin/main:README.md") == "good bad1 good bad2\n"
    assert day(fix("bad2"))["go"] is False  # one change at a time
    p["state"] = "CLOSED"  # a person said no: the same is not offered again
    assert day(fix("bad2"))["go"] is False


def test_a_change_that_nobody_decides_on_makes_room(day):
    def one(here):  # which of the two is for today depends on the date
        fix("bad1" if "bad1" in cycle.state()["chosen"][0] else "bad2")(here)
    day(one, alone=False, problems=1)
    first = day.github.prs[0]
    first["createdAt"] = "2026-01-01T00:00:00+00:00"
    day(fix("bad1", "bad2"), alone=False, problems=1)
    assert first["state"] == "CLOSED" and len(day.github.prs) == 2 and cycle.keys(first["body"]) != cycle.keys(day.github.prs[1]["body"])


@pytest.mark.parametrize("write, why", [
    (fix(), "The writer changed nothing"), (fix("bad1", README_DOT_md="good good1 good bad2 bad3\n"), "New:"), (fix("bad1", check_DOT_py="print()\n"), "Refused"),
    (fix("bad1", company__company_DOT_yaml="x\n"), "Refused"),
])
def test_a_change_that_is_no_better_is_set_aside(day, write, why):
    day(write)
    assert not day.github.prs and why in day.github.issues[0]["body"]
    assert day(write)["go"] is False


def test_a_change_that_breaks_the_check_is_set_aside(day, monkeypatch):
    real = cycle.find

    def find(line, root, material):
        if material.name == "material-after":
            raise cycle.Broken("the check of words is broken")
        return real(line, root, material)
    monkeypatch.setattr(cycle, "find", find)
    day(fix("bad1"))
    assert not day.github.prs and "With the change, the check of words is broken" in day.github.issues[0]["body"]


def test_a_swapped_change_is_refused(day):
    with pytest.raises(SystemExit, match="not the patch"):
        day(fix("bad1"), swap="evil1")
    assert not day.github.prs


def test_work_that_was_changed_on_the_way_is_refused(day):
    def write(here):
        fix("bad1")(here)
        (here / cycle.WORK / "state.json").write_text("{}")
    with pytest.raises(SystemExit, match="not the one that was given out"):
        day(write)


@pytest.mark.parametrize("name, value, why", [("COMPANY", "off", "not 'on'"), ("COMPANY", None, "not 'on'"), ("COMPANY_UNTIL", "2020-01-01", "ended on")])
def test_a_company_that_is_off_only_looks(day, monkeypatch, capsys, name, value, why):
    monkeypatch.setenv(name, value) if value else monkeypatch.delenv(name)
    assert day(fix("bad1"))["go"] is False
    out = capsys.readouterr().out
    assert why in out and "bad1 is wrong" in out


def test_tasks_come_only_from_people_with_rights_and_always_wait(day):
    stranger = {"number": 7, "title": "Do evil", "body": "x", "author_association": "NONE"}
    day.github.tasks = [stranger]
    assert day(fix("bad1"), tasks=True, alone=False)["go"] is False
    day.github.tasks = [stranger, {"number": 9, "title": "Fix `it`", "body": "please", "author_association": "MEMBER"}]

    def write(here):
        assert "please" in (here / cycle.WORK / "task.md").read_text("utf-8")
        fix("bad1")(here)
    assert day(write, tasks=True, alone=False)["merged"] is False
    p = day.github.prs[0]
    assert p["title"] == "#9: Fix it" and p["body"].startswith("Closes #9\n") and "no program can prove that a task is done" in p["body"]
    p["state"] = "CLOSED"
    assert day(write, tasks=True, alone=False)["go"] is False


def test_the_check_knows_no_secrets_and_a_broken_one_is_loud(tmp_path, monkeypatch):
    for name in cycle.SECRETS:
        monkeypatch.setenv(name, "secret")
    line = config.parse(BASIC.replace("noosbridge company docs README.md", command("c.py"))).work["docs"]
    project(tmp_path, c_DOT_py="import os, sys\nprint(*(k for k, v in os.environ.items() if v == 'secret'), 'none')\nsys.exit(1)\n")
    assert cycle.find(line, tmp_path, tmp_path / "m") == ["none"]
    for text in ("import sys\nsys.exit(2)\n", "raise ValueError\n", "import sys\nsys.exit(1)\n"):
        project(tmp_path, c_DOT_py=text)
        with pytest.raises(cycle.Broken):
            cycle.find(line, tmp_path, tmp_path / "m")


# --- The workflow and the step ---

def test_who_may_do_what_on_github(tmp_path):
    company = config.parse(BASIC)
    text = workflow.render(company, LINE, tmp_path, "o/r/step@v1  # v1")
    jobs = yaml.safe_load(text)["jobs"]
    assert list(jobs) == ["look", "write", "prove", "review", "publish"]
    assert {n for n, j in jobs.items() if "secrets." in json.dumps(j)} == {n for n, j in jobs.items() if "environment" in j} == {"write", "review"}
    assert {n for n, j in jobs.items() if "write" in j["permissions"].values()} == {"publish"}
    assert "write" not in {v for n in ("look", "write", "prove", "review") for v in jobs[n]["permissions"].values()}
    assert {n for n, j in jobs.items() if j["steps"][0]["with"].get("persist-credentials") is not False} == {"publish"}
    (tmp_path / workflow.SETUP).mkdir(parents=True)
    with_setup = yaml.safe_load(workflow.render(company, LINE, tmp_path, "o/r/step@v1"))["jobs"]
    assert {n for n, j in with_setup.items() if len(j["steps"]) == 3} == {"look", "prove"}  # code of the project runs only where there is nothing to steal
    action = yaml.safe_load((ROOT / "step/action.yml").read_text("utf-8"))
    for job in jobs.values():
        assert job["steps"][-1]["with"].keys() <= action["inputs"].keys()
        assert {re.search(r"outputs\.(\w+)", v)[1] for v in job.get("outputs", {}).values()} <= action["outputs"].keys()
    script = next(s["run"] for s in action["runs"]["steps"] if s.get("id") == "run")
    assert "${{" not in script  # what comes from outside is never part of the script
    assert workflow.same(text, workflow.render(company, LINE, tmp_path / "x", "a/b/step@v2")) and not workflow.same(text, text + "x") and workflow.used(text) == "v1"


# --- The commands of the owner ---

@pytest.fixture
def zero(tmp_path, monkeypatch):
    here = project(tmp_path / "zero", README_DOT_md="# Zero\n\nSee [a](docs/b.md).\n", docs__a_DOT_md="# A\n", src__a_DOT_py="x = 1\n")
    git(tmp_path, "init", "-q", "-b", "main", str(here))
    git(here, "config", "core.autocrlf", "false")
    git(here, "add", "-A")
    git(here, "commit", "-qm", "one")
    monkeypatch.chdir(here)
    monkeypatch.setattr(workflow, "engine", lambda: f"{workflow.HOME}/step@v9.9.9")
    return here


def test_a_company_from_nothing(zero, capsys):
    assert main(["company", "new", "docs", "--mission", 'Say "yes": always']) == 0
    assert main(["company", "new", "tasks"]) == 0
    assert main(["company", "new", "record"]) == 0
    company = config.load(zero)
    assert list(company.work) == ["docs", "tasks", "record"] and company.mission == 'Say "yes": always' and company.name == "zero"
    assert company.work["docs"].may_change == ("README.md", "docs/") and company.work["tasks"].may_change == ("docs/", "src/") and not any(x.alone for x in company.work.values())
    for line in company.work.values():
        assert yaml.safe_load((zero / workflow.path(line)).read_text("utf-8"))["jobs"]
        assert all(len(cycle.role(line, w, zero)[1]) > 900 for w in ("writer", "reviewer"))
    assert (zero / ".gitignore").read_text() == "company-work/\n"
    capsys.readouterr()
    assert main(["company", "sync"]) == 0 and "up to date" in capsys.readouterr().out
    assert main(["company", "new", "docs"]) == 2 and "already" in capsys.readouterr().err
    assert main(["company", "try", "docs", "--look"]) == 0 and "1 problem found" in capsys.readouterr().out
    assert main(["company", "try", "record", "--look"]) == 0 and "0 problems found" in capsys.readouterr().out


@pytest.mark.parametrize("branch, base", [("work", "main"), ("master", "main")])
def test_the_main_branch_is_not_the_one_of_today(zero, branch, base):
    git(zero, "switch", "-qc", branch)
    assert main(["company", "new", "docs"]) == 0 and config.load(zero).base == base


def test_another_name_of_the_main_branch(zero):
    git(zero, "branch", "-m", "trunk")
    assert main(["company", "new", "docs"]) == 0
    assert config.load(zero).base == "trunk" and "refs/heads/trunk" in (zero / workflow.path(LINE)).read_text("utf-8")


def test_new_keeps_what_the_owner_wrote(zero, capsys):
    project(zero, _DOT_gitignore="x", company__roles__docs_writer_DOT_md="mine")
    (zero / "company/roles/docs_writer.md").rename(zero / "company/roles/docs-writer.md")
    assert main(["company", "new", "docs"]) == 0
    assert (zero / "company/roles/docs-writer.md").read_text() == "mine" and (zero / ".gitignore").read_text() == "x\ncompany-work/\n"
    (zero / config.FILE).write_text((zero / config.FILE).read_text("utf-8") + "owner: a\n", "utf-8")  # `work` is not at the end any more
    before = (zero / config.FILE).read_text("utf-8")
    assert main(["company", "new", "tasks"]) == 2 and (zero / config.FILE).read_text("utf-8") == before


@pytest.mark.parametrize("command, reason", [
    (["new", "docs", "nowhere"], "no folder"), (["new", "docs", "docs"], "main folder"), (["new", "docs", "--engine", "x y"], "--engine looks like"), (["try"], "There is no company"), (["check"], "There is no company"), (["sync"], "There is no company"),
])
def test_commands_that_cannot_work_say_why(zero, capsys, command, reason):
    assert main(["company", *command]) == 2 and reason in capsys.readouterr().err


def play(monkeypatch, edit, verdict="pass", ended="success"):
    """Claude Code, played by a function. Gives the list of prompts and flags it got."""
    asked = []

    def claude(folder, prompt, *flags, seconds=0):
        asked.append((prompt, flags))
        if "--tools" in flags and flags[flags.index("--tools") + 1] == "":
            return {"result": {}, "used": {"seven_day": 0.1}}
        assert not (Path(folder) / ".git").exists()  # out of reach while a role works
        review = "--json-schema" in flags
        if not review:
            edit(Path(folder))
        return {"result": {"subtype": ended, "result": "Done.", "structured_output": {"verdict": verdict, "problems": []} if review else None}}
    monkeypatch.setattr(turn, "claude", claude)
    return asked


def test_trying_a_day_changes_nothing_here(zero, monkeypatch, capsys):
    main(["company", "new", "docs"])
    (zero / "password.txt").write_text("secret")  # Git does not keep it, so no role may see it
    before = {p: p.read_bytes() for p in zero.rglob("*") if p.is_file() and ".git" not in p.parts}

    def edit(folder):
        assert (folder / "company/company.yaml").is_file() and not (folder / "password.txt").exists()
        (folder / "README.md").write_text("# Zero\n\nSee [a](docs/a.md).\n")
    asked = play(monkeypatch, edit)
    assert main(["company", "try"]) == 0
    out = capsys.readouterr().out
    assert "Problems before: 1. After: 0." in out and "wait for a person, because:\n- company.yaml says" in out and "+See [a](docs/a.md)." in out
    assert Path.cwd() == zero and {p: b for p, b in before.items() if p.read_bytes() != b} == {}
    subprocess.run(["git", "apply", "--check", "company-work/try/docs/change.patch"], cwd=zero, check=True)
    writer, reviewer = asked[1][1], asked[3][1]
    assert writer[writer.index("--tools") + 1] == "Read,Glob,Grep,Edit,Write" and reviewer[reviewer.index("--tools") + 1] == "Read,Glob,Grep"
    assert "You may change only: `README.md`, `docs/`" in writer[writer.index("--append-system-prompt") + 1]


@pytest.mark.parametrize("edit, ended, said", [
    (lambda f: None, "success", "changed nothing"), (lambda f: (f / "README.md").write_text("[a](docs/b.md) [b](docs/c.md)\n"), "success", "does not find it better"),
    (lambda f: (f / "src/a.py").write_text("x"), "success", "would be refused"), (lambda f: None, "error_max_turns", "did not finish"),
])
def test_trying_says_when_a_day_would_fail(zero, monkeypatch, capsys, edit, ended, said):
    main(["company", "new", "docs"])
    play(monkeypatch, edit, ended=ended)
    assert main(["company", "try", "docs"]) == 1 and said in capsys.readouterr().out


def test_a_role_rests_when_the_plan_is_used(tmp_path, monkeypatch):
    monkeypatch.setattr(turn, "claude", lambda *a, **k: {"result": {"subtype": "success"}, "used": {"seven_day": 0.8, "five_hour": 0.1}})
    monkeypatch.delenv(turn.TOKEN, raising=False)
    r = {"model": "sonnet", "turns": 1, "usd": 1}
    assert not turn.turn("a", r, "", "", tmp_path, tmp_path / "o", config.LIMITS)["ran"]  # no token
    assert not turn.turn("a", r, "", "", tmp_path, tmp_path / "o", config.LIMITS, local=True)["ran"]
    assert turn.turn("a", r, "", "", tmp_path, tmp_path / "o", {**config.LIMITS, "leave_week": 0.9}, local=True)["ran"]


def test_check_names_every_gap_and_changes_nothing(zero, monkeypatch, capsys):
    main(["company", "new", "docs"])
    capsys.readouterr()
    assert main(["company", "check"]) == 1 and "gh repo create" in capsys.readouterr().out
    git(zero, "remote", "add", "origin", "https://github.com/a/zero.git")
    ready, asked = {}, []

    def gh(*args):
        asked.append(args)
        address = args[-1]
        if args[:2] == ("run", "list"):
            return [{"databaseId": 5, "conclusion": "success" if ready else "failure"}]
        if address.startswith("repos/a/zero/actions/runs/5/jobs"):
            return {"jobs": [{"id": 6}]}
        if address == "repos/a/zero/check-runs/6/annotations":
            return [{"message": "The job was not started because recent account payments have failed"}]
        if args[:2] == ("api", "-H"):
            return (zero / address.partition("/contents/")[2].partition("?")[0]).read_text("utf-8") if ready else None
        if address == "repos/a/zero":
            return {"default_branch": "main", "allow_squash_merge": True, "private": not ready}
        return {"repos/a/zero/actions/permissions/workflow": {"can_approve_pull_request_reviews": True, "default_workflow_permissions": "read"},
                "repos/a/zero/environments/company/secrets": {"secrets": [{"name": turn.TOKEN}]}, "repos/a/zero/actions/variables": {"variables": [{"name": "COMPANY", "value": "on"}]}}.get(address) if ready else None
    monkeypatch.setattr(local, "_gh", gh)
    assert main(["company", "check"]) == 1
    out = capsys.readouterr().out
    for words in ("git push origin main", "can_approve_pull_request_reviews=true", "gh secret set CLAUDE_CODE_OAUTH_TOKEN --repo a/zero", "a payment failed", "gh variable set COMPANY --body on"):
        assert words in out
    ready["x"] = 1
    assert main(["company", "check"]) == 0
    out = capsys.readouterr().out
    assert "The company can work." in out and f"run NoosBridge v9.9.9; `noosbridge company sync` moves them to v{local.__version__}\n" in out
    monkeypatch.setattr(local, "__version__", "9.9.9")  # nothing to move any more
    assert main(["company", "check"]) == 0 and "run NoosBridge v9.9.9\n" in capsys.readouterr().out
    assert all((a[0] == "api" or a[:2] == ("run", "list")) and not {"-X", "--method", "-f", "-F"} & set(a) for a in asked)
    (zero / config.FILE).write_text((zero / config.FILE).read_text("utf-8").replace("problems: 10", "schedule: '1 1 * * *'").replace('    schedule: "', '    problems: 5 # "'), "utf-8")
    assert main(["company", "check"]) == 1 and "noosbridge company sync" in capsys.readouterr().out


def test_a_task_is_opened_only_after_a_yes(zero, monkeypatch, capsys):
    main(["company", "new", "tasks"])
    git(zero, "remote", "add", "origin", "git@github.com:a/zero.git")
    calls = []
    monkeypatch.setattr(hub, "run", lambda *a, **k: calls.append(a) or "url")
    project(zero, t_DOT_md="# Add a flag\n\nIt does x.\n")
    for answer in ("", "n\n", "\n", "maybe\n"):
        monkeypatch.setattr(sys, "stdin", io.StringIO(answer))
        assert main(["company", "task", "t.md"]) == 1 and not calls
    assert main(["company", "task", "t.md", "--yes"]) == 0
    assert calls[-1][:3] == ("gh", "issue", "create") and calls[-1][-6:] == ("--title", "Add a flag", "--body", "It does x.", "--label", "company: tasks")
