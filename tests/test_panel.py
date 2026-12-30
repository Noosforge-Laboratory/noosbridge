"""The control panel: what the page may ask and do. A stand-in plays GitHub."""
import io
import json
import re
import subprocess
import zipfile
from pathlib import Path

import pytest

from noosbridge import InputError
from noosbridge.cli import main
from noosbridge.company import config, local, panel, turn

from test_platform import zero  # noqa: F401
from test_server import WEB, ask, post, web  # noqa: F401

HEAD = "a" * 40
PR = {"number": 12, "title": "docs: 1 problem solved", "url": "https://github.com/a/zero/pull/12", "body": "x", "state": "OPEN", "headRefName": "company/docs", "headRefOid": HEAD, "isCrossRepository": False,
      "createdAt": "2026-12-30T00:00:00Z", "additions": 1, "deletions": 1, "changedFiles": 1, "labels": [], "mergedAt": None}


@pytest.fixture
def hub(zero, monkeypatch):  # noqa: F811
    """A company on GitHub. Gives the pull request and the list of what was changed there."""
    main(["company", "new", "docs"])
    subprocess.run(["git", "remote", "add", "origin", "https://github.com/a/zero.git"], cwd=zero, check=True)
    pr, done = dict(PR), []

    def gh(*args):
        if args[:2] == ("pr", "view"):
            return {**pr, "statusCheckRollup": [{"name": "test", "conclusion": "SUCCESS"}, {"context": "old", "state": "PENDING"}]}
        if args[:2] == ("pr", "list"):
            return [pr, {**pr, "number": 13, "headRefName": "company/data-x"}, {**pr, "number": 14, "isCrossRepository": True}, {**pr, "number": 15, "headRefName": "other"}]
        if args == ("api", "user"):
            return {"id": 5, "login": "me"}
        return {"variables": [{"name": "COMPANY", "value": "on"}]} if "variables" in args[-1] else None

    def do(meta, *args):
        done.append(args)
        return "diff --git a/x b/x\n"
    monkeypatch.setattr(local, "_gh", gh)
    monkeypatch.setattr(panel, "_do", do)
    return {"folder": str(zero)}, pr, done


def test_a_company_is_on_the_list_after_its_first_command(hub):
    meta = hub[0]
    assert panel.companies({})["companies"] == [{"folder": meta["folder"], "name": "zero", "mission": "What zero says and does stays right.", "repository": "a/zero"}]
    assert panel.forget(meta)["companies"] == [] and Path(meta["folder"], config.FILE).is_file()
    assert [c["name"] for c in panel.add(meta)["companies"]] == ["zero"] and len(panel.add(meta)["companies"]) == 1


def test_a_damaged_list_or_company_stops_nothing(hub, tmp_path):
    panel.remember(tmp_path / "gone")
    assert "error" in panel.companies({})["companies"][1]
    panel._store().write_text("{")
    assert panel.companies({}) == {"companies": []}


@pytest.mark.parametrize("folder", ["", "relative", "/nowhere/at/all", None, 5])
def test_only_a_real_company_can_be_added(folder):
    with pytest.raises(InputError):
        panel.add({"folder": folder})


@pytest.mark.parametrize("call", [panel.company, panel.change, panel.decide, panel.switch, panel.usage])
def test_only_companies_of_the_list_can_be_asked_about(hub, call, tmp_path):
    with pytest.raises(InputError, match="not on the list"):
        call({"folder": str(tmp_path), "number": 12, "on": True, "approve": True, "head": HEAD})
    assert not hub[2]


def test_what_waits_is_shown(hub):
    data = panel.company(hub[0])
    assert data["on"] is True and [p["number"] for p in data["lines"][0]["waiting"]] == [12] and [p["number"] for p in data["others"]] == [13]
    change = panel.change({**hub[0], "number": 12})
    assert change["diff"].startswith("diff") and change["checks"] == [{"name": "test", "state": "success"}, {"name": "old", "state": "pending"}] and not change["cut"]


def test_a_yes_merges_exactly_what_was_seen(hub):
    meta, pr, done = hub
    panel.decide({**meta, "number": 12, "head": HEAD, "approve": True})
    said = done[0]
    assert said[:5] == ("pr", "merge", "12", "--repo", "a/zero") and said[said.index("--match-head-commit") + 1] == HEAD
    assert said[said.index("--author-email") + 1] == "5+me@users.noreply.github.com" and "Company-Change: docs" in said[said.index("--body") + 1]


@pytest.fixture
def shy(hub, monkeypatch):
    """An account whose address without a mailbox GitHub refuses in a merge. Gives also what GitHub knows, to be changed."""
    meta, pr, done = hub
    known = {"pulls": {"mergeable_state": "clean", "merge_commit_sha": "t" * 40, "base": {"ref": "main"}}, "main": "m" * 40, "parents": ["m" * 40, HEAD]}
    before, do = local._gh, panel._do

    def gh(*args):
        if args[-1].endswith("/pulls/12"):
            return known["pulls"]
        if args[-1].endswith("/git/ref/heads/main"):
            return {"object": {"sha": known["main"]}}
        if args[-1].endswith("/git/commits/" + "t" * 40):
            return {"tree": {"sha": "e" * 40}, "parents": [{"sha": x} for x in known["parents"]]}
        return before(*args)

    def refuse(meta, *args):
        if args[:2] == ("pr", "merge"):
            raise InputError(known.get("said", "GitHub said no: GraphQL: Invalid email address (mergePullRequest)"))
        do(meta, *args)
        if args[2] == "PATCH":
            pr["state"] = "MERGED"
        return '{"sha": "' + "n" * 40 + '"}'
    monkeypatch.setattr(local, "_gh", gh)
    monkeypatch.setattr(panel, "_do", refuse)
    monkeypatch.setattr(panel.time, "sleep", lambda s: None)
    return meta, known, done


def test_a_yes_never_brings_a_private_address_into_the_history(shy):
    meta, _, done = shy
    panel.decide({**meta, "number": 12, "head": HEAD, "approve": True})
    commit, ref, branch = done
    assert commit[:4] == ("api", "-X", "POST", "repos/a/zero/git/commits") and [x for x in commit if x.startswith("parents")] == ["parents[]=" + "m" * 40, "parents[]=" + HEAD]
    assert [x for x in commit if "email" in x] == ["author[email]=5+me@users.noreply.github.com", "committer[email]=5+me@users.noreply.github.com"] and "tree=" + "e" * 40 in commit
    assert ref[2:4] == ("PATCH", "repos/a/zero/git/refs/heads/main") and "sha=" + "n" * 40 in ref and "force=false" in ref
    assert branch[2:] == ("DELETE", "repos/a/zero/git/refs/heads/company/docs")


def test_a_yes_waits_until_github_has_tried_the_new_version(shy, monkeypatch):
    meta, known, done = shy
    known["parents"], waited = ["m" * 40, "b" * 40], []

    def sleep(seconds):
        assert not done
        waited.append(seconds)
        if len(waited) == 3:
            known["parents"] = ["m" * 40, HEAD]
    monkeypatch.setattr(panel.time, "sleep", sleep)
    panel.decide({**meta, "number": 12, "head": HEAD, "approve": True})
    assert len(waited) == 3 and len(done) == 3


@pytest.mark.parametrize("change", [{"said": "GitHub said no: not mergeable"}, {"main": "x" * 40}, {"parents": ["m" * 40, "b" * 40]}, {"parents": []}, {"main": None},
                                    *({"pulls": {"mergeable_state": s, "merge_commit_sha": "t" * 40, "base": {"ref": "main"}}} for s in ("blocked", "dirty", "draft", "behind", "unknown", None))])
def test_what_github_would_not_merge_is_not_merged_by_hand(shy, change):
    meta, known, done = shy
    known.update(change)
    with pytest.raises(InputError):
        panel.decide({**meta, "number": 12, "head": HEAD, "approve": True})
    assert not done


def test_a_no_closes_it(hub):
    panel.decide({**hub[0], "number": 12, "head": HEAD, "approve": False})
    assert [d[:3] for d in hub[2]] == [("pr", "close", "12")]


@pytest.mark.parametrize("change, meta", [
    ({}, {"head": "b" * 40}), ({}, {"head": None}), ({"state": "MERGED"}, {}), ({"headRefName": "main"}, {}), ({"headRefName": "feature/company/docs"}, {}), ({"isCrossRepository": True}, {}),
    ({}, {"number": "12"}), ({}, {"number": True}), ({}, {"approve": "yes"}), ({}, {"approve": None}), ({}, {"approve": 1}),
])
def test_anything_else_changes_nothing(hub, change, meta):
    hub[1].update(change)
    with pytest.raises(InputError):
        panel.decide({**hub[0], "number": 12, "head": HEAD, "approve": True, **meta})
    assert not hub[2]


def test_the_switch(hub):
    panel.switch({**hub[0], "on": False})
    assert hub[2] == [("variable", "set", "COMPANY", "--repo", "a/zero", "--body", "off")]
    with pytest.raises(InputError):
        panel.switch({**hub[0], "on": "off"})


def test_the_used_plan_comes_from_the_newest_day(hub, monkeypatch):
    def packed(text):
        with zipfile.ZipFile(out := io.BytesIO(), "w") as z:
            z.writestr("usage.json", text)
        return out.getvalue()
    good = json.dumps({"role": "docs-writer", "day": "2026-12-30", "minutes": 2, "used_after": {"seven_day": .5}})
    files = {"1": packed(good), "2": packed(good.replace("12-30", "12-29")), "3": b"no zip", "4": packed("[]")}
    names = {"1": "docs-write", "2": "docs-write", "3": "docs-review", "4": "other"}
    monkeypatch.setattr(local, "_gh", lambda *a: {"artifacts": [{"id": int(i), "name": names[i], "expired": False, "size_in_bytes": 9} for i in files]})
    real = subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, files[re.search(r"artifacts/(\d+)/zip", cmd[2])[1]]) if cmd[0] == "gh" else real(cmd, **k))
    assert panel.usage(hub[0])["usage"] == [{"role": "docs-writer", "day": "2026-12-30", "minutes": 2.0, "week": .5, "now": None}]


def test_the_page_is_served_and_guarded(web):  # noqa: F811
    for path in ("/company", "/company.js", "/company.css"):
        assert ask(web, "GET", path)[0].status == 200
    assert post(web, "companies", {}) == (200, {"companies": []})
    status, answer = post(web, "company", {"folder": "/x", "lang": "vi"})
    assert status == 422 and answer["error"].startswith("Công ty này không có")
    assert ask(web, "POST", "/api/companies", b"{}\n", headers={"X-NoosBridge-Token": "x"})[0].status == 403
    assert ask(web, "POST", "/api/companies", b"{}\n", headers={"Origin": "https://evil.example"})[0].status == 403


def test_both_languages_say_the_same_things():
    text = (WEB / "company.js").read_text("utf-8")
    vi, en = (set(re.findall(r"(\w+): \"", re.search(rf"^  {x}: {{\n(.*?)^  }},", text, re.S | re.M)[1])) for x in ("vi", "en"))
    assert vi == en and len(vi) > 50
    page = (WEB / "company.html").read_text("utf-8")
    assert set(re.findall(r'data-t="(\w+)"', page)) <= vi and "innerHTML" not in text


def test_what_the_engine_writes_is_known_to_the_page():
    text = (WEB / "company.js").read_text("utf-8")
    source = "".join((Path(turn.__file__).parent / n).read_text("utf-8") for n in ("cycle.py", "judge.py", "hub.py"))
    for phrase in re.findall(r'^  "([^"]+)": "', text[text.index("const SAID"):text.index("const said")], re.M):
        assert phrase in source.replace("**", ""), phrase
