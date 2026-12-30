"""Git and GitHub for a company: patches that are judged before anything of them is unpacked, pull requests and merges. No AI."""
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

# What no change and no question to another service may contain.
SECRET = re.compile(r"sk-ant-|gh[pousr]_\w{20}|github_pat_|hf_\w{20}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY")
HIDDEN = re.compile(r"[\u202a-\u202e\u2066-\u2069\u200b-\u200f\ufeff]")

BOT = ("github-actions[bot]", "41898282+github-actions[bot]@users.noreply.github.com")
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
PERSON, STUCK = "needs a person", "company: stuck"
MARK = "Company-Change"


def run(*cmd: str, check: bool = True, **kw) -> str:
    done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", **kw)
    if check and done.returncode:
        raise SystemExit(f"{' '.join(cmd[:4])} failed: {done.stderr.strip()[-600:]}")
    return done.stdout


def gh(*args: str):
    out = run("gh", *args)
    return json.loads(out) if out[:1] in "[{" and out else out


def output(**values) -> None:
    """For the next step or job."""
    text = "".join(f"{k}={str(v).lower() if isinstance(v, bool) else v}\n" for k, v in values.items())
    assert text.count("\n") == len(values)
    print(text, end="")
    if path := os.environ.get("GITHUB_OUTPUT"):
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)


def plain(text: str, limit: int = 4000) -> str:
    """Words of an AI or a stranger, for a code block on GitHub: no mentions, no links, no way out of the block."""
    return "```text\n" + re.sub(r"`{3,}", "'''", text.replace("\r", ""))[:limit].strip() + "\n```"


def days_since(time: str | None) -> float:
    return (dt.datetime.now(dt.UTC) - dt.datetime.fromisoformat(time)) / dt.timedelta(days=1) if time else 0


def by_us(thing: dict) -> bool:
    """Written by a workflow of this repository. Nobody can register a name with brackets or a slash."""
    return thing["author"]["login"] in (BOT[0], "app/github-actions")


def ours(*flags: str) -> list[dict]:
    """Pull requests from branches of this repository. Anybody can name a branch of a fork like ours."""
    return [p for p in gh("pr", "list", *flags, "--limit", "1000", "--json", "number,title,url,headRefName,createdAt,closedAt,state,labels,isCrossRepository") if not p["isCrossRepository"]]


def label(name: str, about: str = "") -> None:
    run("gh", "label", "create", name, "--force", *(["--description", about] if about else []))


# --- Patches ---

def text_at(ref: str, path: str) -> str | None:
    done = subprocess.run(["git", "show", f"{ref}:{path}"], capture_output=True)
    try:
        return None if done.returncode else done.stdout.decode("utf-8")
    except UnicodeDecodeError:
        return None


def staged() -> tuple[dict[str, tuple[str | None, str | None]], set[str]]:
    """The change in the index against HEAD: path -> (before, after), and the file modes it uses."""
    files, modes = {}, set()
    fields = run("git", "diff", "--cached", "--raw", "-z", "--no-renames", "HEAD").split("\0")
    for info, path in zip(fields[::2], fields[1::2]):
        mode, state = info.split()[1], info.split()[-1]
        if state != "D":
            modes.add(mode)
        files[path] = (text_at("HEAD", path), None if state == "D" else text_at("", path))
    return files, modes


def apply(patch: Path, sha: str | None = None) -> bool:
    """Put a patch into the index only. The files stay those of main, so nothing of an unjudged change can be run or imported."""
    if not patch.is_file() or not patch.read_bytes().strip():
        return False
    if sha is not None and hashlib.sha256(patch.read_bytes()).hexdigest() != sha:
        raise SystemExit("refused: this is not the patch that was tested and reviewed")
    run("git", "apply", "--cached", "--whitespace=nowarn", str(patch))
    return bool(run("git", "diff", "--cached", "--name-only"))


def unpack(files) -> None:
    """Bring files from the index to the disk."""
    for path in files:
        Path(path).unlink(missing_ok=True)
        if run("git", "ls-files", "--", path):
            run("git", "checkout-index", "--force", "--", path)


# --- Pull requests ---

def finish(kind: str, branch: str, title: str, body: str, person: list[str], labels: tuple[str, ...] = (), patience: int = 1200, *,
           base: str = "main", tests: str = "tests.yml", trailers: str = "", foot: str = "", work: Path = Path("work")) -> str:
    """Commit the index to a branch, open the pull request and merge it when no rule asks for a person and the tests pass, if there are any.
    `foot` stays the end of the text. Gives the commit on main, or nothing."""
    run("git", "config", "user.name", BOT[0])
    run("git", "config", "user.email", BOT[1])
    work.mkdir(exist_ok=True)
    run("git", "switch", "-C", branch)
    run("git", "commit", "-m", title)
    run("git", "push", "--force", "origin", branch)
    head = run("git", "rev-parse", "HEAD").strip()
    if person:
        body += "\n\n**A person has to decide**, because:\n\n" + plain("\n".join(person))
    (work / "body.md").write_text(body + (f"\n\n{foot}" if foot else ""), "utf-8")
    if there := ours("--state", "open", "--head", branch):
        run("gh", "pr", "edit", str(there[0]["number"]), "--title", title, "--body-file", str(work / "body.md"))
    else:
        run("gh", "pr", "create", "--base", base, "--head", branch, "--title", title, "--body-file", str(work / "body.md"))
    pr = ours("--state", "open", "--head", branch)[0]
    number = str(pr["number"])

    def leave(why: str) -> str:
        """For a person. The comment comes once, not on every day on which it fails again."""
        label(PERSON)
        run("gh", "pr", "edit", number, "--add-label", PERSON)
        if PERSON not in {x["name"] for x in pr["labels"]}:
            run("gh", "pr", "comment", number, "--body", f"{why} The company does not merge this.")
        return ""
    for name in (*labels, *([PERSON] if person else [])):
        label(name)
        run("gh", "pr", "edit", number, "--add-label", name)
    if tests:  # a push with the workflow token starts no tests by itself, so they are started by hand on the same commit
        run("gh", "workflow", "run", tests, "--ref", branch)
    if person:
        return ""
    if tests:
        state = tests_of(head, patience, tests)
        print(f"tests of {head[:9]}: {state}")
        if state != "success":
            return leave(f"The tests ended with: {state}.")
    # The last lines are how the company knows its own changes later. No AI writes them.
    try:
        run("gh", "pr", "merge", number, "--squash", "--delete-branch", "--match-head-commit", head, "--subject", title,
            "--body", f"Merged by the company after {'the tests passed on' if tests else 'its check passed for'} {head}.\n\n{MARK}: {kind}" + (f"\n{trailers}" if trailers else ""))
    except SystemExit as e:  # for example a conflict with something that was merged in the meantime
        print(e)
        return leave("GitHub could not merge it.")
    return gh("pr", "view", number, "--json", "mergeCommit")["mergeCommit"]["oid"]


def tests_of(commit: str, patience: int, workflow: str = "tests.yml") -> str:
    end = time.time() + patience
    while time.time() < end:
        time.sleep(20)
        runs = [r for r in gh("run", "list", "--workflow", workflow, "--commit", commit, "--json", "status,conclusion,event") if r["event"] == "workflow_dispatch"]
        if runs and all(r["status"] == "completed" for r in runs):
            return "success" if all(r["conclusion"] == "success" for r in runs) else runs[0]["conclusion"]
    return "no result in time"
