"""Everything around the AI roles that is not AI. company/README.md explains the whole.

The AI roles get no shell, no web and no GitHub token: they read and edit files, nothing else. This program prepares
their work, decides with fixed rules what may be merged without a person, and merges it. When a rule is in doubt, the
change waits for a person.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path += [str(ROOT), str(ROOT / "tools")]  # at the end, so that no file there can pose as a module of Python
import rules  # noqa: E402
from noosbridge import registry  # noqa: E402

WORK = Path("work")
DATA = rules.DATA
BOT = ("github-actions[bot]", "41898282+github-actions[bot]@users.noreply.github.com")
COMPANY = yaml.safe_load((ROOT / "company/company.yaml").read_text("utf-8"))
LIMITS, ROLES, ORDER = COMPANY["limits"], COMPANY["roles"], COMPANY["order"]
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
PERSON, REST, STUCK = "needs a person", "company: resting", "company: stuck"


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


# --- May the company work today? ---

def go(args) -> None:
    until, why = os.environ.get("COMPANY_UNTIL", ""), ""
    if os.environ.get("COMPANY") != "on":
        why = "the variable COMPANY is not 'on'"
    elif not any(r["ref"] == "refs/tags/v0" for r in gh("api", f"repos/{os.environ['GITHUB_REPOSITORY']}/git/matching-refs/tags/v0")):
        why = "the tag v0 is missing, and publishing needs it"
    elif until and dt.date.today().isoformat() > until:
        why = f"COMPANY_UNTIL ended on {until}"
    elif args.code and (resting := gh("issue", "list", "--label", REST, "--state", "open", "--json", "number")):  # tidy closes it
        why = f"a change was taken back, see issue {resting[0]['number']}"
    elif args.code and waiting() >= LIMITS["waiting_most"]:
        why = f"{LIMITS['waiting_most']} changes already wait for a person"
    print(why or "the company may work")
    output(go=not why)


def waiting() -> int:
    """Changes of the code that wait for a person. A date that waits holds up nobody else."""
    return sum(p["headRefName"].startswith("company/issue-") for p in ours("--state", "open", "--label", PERSON))


def days_since(time: str | None) -> float:
    return (dt.datetime.now(dt.UTC) - dt.datetime.fromisoformat(time)) / dt.timedelta(days=1) if time else 0


def ours(*flags: str) -> list[dict]:
    """Pull requests from branches of this repository. Anybody can name a branch of a fork like ours."""
    return [p for p in gh("pr", "list", *flags, "--limit", "1000", "--json", "number,headRefName,createdAt,closedAt,state,labels,isCrossRepository") if not p["isCrossRepository"]]


def branches() -> set[str]:
    return {p["headRefName"] for p in ours("--state", "open")}


# --- One turn of an AI role ---

def claude(folder: str, prompt: str, *flags: str, seconds: int = 1500) -> dict:
    """The events that matter of one run: the result, and how much of the plan is used."""
    done = subprocess.run(["claude", "-p", prompt, *flags, "--restricted", "--strict-mcp-config", "--no-session-persistence", "--output-format", "stream-json", "--verbose"],
                          capture_output=True, text=True, encoding="utf-8", timeout=seconds, stdin=subprocess.DEVNULL, cwd=folder)
    found = {}
    for line in done.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "result":
            found["result"] = event
        elif event.get("type") == "rate_limit_event":
            windows = event["rate_limit_info"].get("unifiedWindows") or {}
            found["used"] = {k: v.get("utilization") for k, v in windows.items()}
    if "result" not in found:
        raise SystemExit(f"claude gave no result: {done.stderr.strip()[-400:]}")
    return found


def ask(args) -> None:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if not os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") and not args.local:
        print("::notice::The secret CLAUDE_CODE_OAUTH_TOKEN is missing, so the AI roles cannot work. See company/README.md.")
        return output(ran=False, rested=True)
    used = claude(args.folder, "Say ok.", "--tools", "", "--model", "haiku", "--max-turns", "1", seconds=120).get("used") or {}
    if (used.get("seven_day") or 0) >= LIMITS["leave_week"] or (used.get("five_hour") or 0) >= LIMITS["leave_now"]:
        print(f"::notice::The company rests: {used} of the plan is used, and the rest belongs to its owner.")
        return output(ran=False, rested=True)
    role, text = ROLES[args.role], (ROOT / "company/roles" / f"{args.role}.md").read_text("utf-8")
    write = role.get("write", False)
    flags = ["--tools", "Read,Glob,Grep" + (",Edit,Write" if write else ""), "--permission-mode", "acceptEdits" if write else "dontAsk",
             "--settings", json.dumps({"permissions": {"deny": ["Read(//proc/**)", "Read(//sys/**)"], "blockReadsOutsideWorkingDirectories": True}}),
             "--append-system-prompt", text, "--model", role["model"], "--effort", "high", "--max-turns", str(role["turns"]), "--max-budget-usd", str(role["usd"])]
    if "schema" in role:
        flags += ["--json-schema", json.dumps(SCHEMAS[role["schema"]])]
    started = time.time()
    found = claude(args.folder, args.prompt, *flags)
    result = found["result"]
    good = result.get("subtype") == "success" and not result.get("is_error")
    (out / "answer.md").write_text(str(result.get("result") or ""), "utf-8")
    if "schema" in role:
        (out / "answer.json").write_text(json.dumps(result.get("structured_output")), "utf-8")
    usage = {"role": args.role, "day": dt.date.today().isoformat(), "minutes": round((time.time() - started) / 60, 1), "turns": result.get("num_turns"),
             "list_price_usd": round(result.get("total_cost_usd") or 0, 2), "used_after": found.get("used"), "ended": result.get("subtype")}
    (out / "usage.json").write_text(json.dumps(usage), "utf-8")
    print(json.dumps(usage))
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as f:
            f.write(f"### {args.role}\n\n{plain((out / 'answer.md').read_text('utf-8'))}\n\n{plain(json.dumps(usage))}\n")
    output(ran=good, rested=False, passed="schema" in role and (result.get("structured_output") or {}).get("verdict") == "pass")


_TEXT = {"type": "string"}
SCHEMAS = {
    "review": {"type": "object", "required": ["verdict", "problems"], "additionalProperties": False, "properties": {
        "verdict": {"enum": ["pass", "fix"]},
        "problems": {"type": "array", "items": {"type": "object", "required": ["file", "input", "goes_wrong"], "additionalProperties": False,
                                                "properties": {"file": _TEXT, "input": _TEXT, "goes_wrong": _TEXT}}}}},
    "data": {"type": "object", "required": ["entries"], "additionalProperties": False, "properties": {
        "entries": {"type": "array", "items": {"type": "object", "required": ["id", "ok", "why"], "additionalProperties": False,
                                               "properties": {"id": _TEXT, "ok": {"type": "boolean"}, "why": _TEXT}}}}},
    "tasks": {"type": "object", "required": ["tasks"], "additionalProperties": False, "properties": {
        "tasks": {"type": "array", "items": {"type": "object", "required": ["title", "problem", "example", "done_when"], "additionalProperties": False,
                                             "properties": {"title": _TEXT, "problem": _TEXT, "example": _TEXT, "done_when": _TEXT}}}}},
}


# --- Work for the data role ---

def candidates() -> list[dict]:
    return yaml.safe_load((ROOT / "company/candidates.yaml").read_text("utf-8"))


def data_task(args) -> None:
    import sunsets as tool  # tools/sunsets.py
    today = dt.date.today()
    providers = registry.load_all()
    pages = tool.fetch([u for p in providers for u in (*p.pages, *(s.source for s in p.sunsets))])
    broken, new, unread = tool.look(providers, pages, today)
    WORK.mkdir(exist_ok=True)
    (WORK / "report.md").write_text(tool.report(broken, new, unread), "utf-8", newline="\n")
    begun = branches() if "GH_TOKEN" in os.environ else set()  # a change of this provider already waits for a person
    order = [slug for slug, *_ in broken] + [n[0] for n in sorted(new, key=lambda n: n[1][0])]
    order = [slug for slug in dict.fromkeys(order) if f"company/data-{slug}" not in begun]
    turn = today.toordinal() * args.providers % max(len(order), 1)  # another part every day, so that no provider hides the others for ever
    chosen = (order[turn:] + order[:turn])[:args.providers]
    lines, texts = [], {}
    by_slug = {p.slug: p for p in providers}
    for slug in chosen:
        lines += [f"\n## {slug} (noosbridge/data/sunsets/{slug}.yaml)\n"]
        lines += [f"- {slug}/{id}: {why}" for s, id, why in broken if s == slug]
        lines += [f"- new date {', '.join(dates)} on {url}: {text}" for s, dates, text, url in new if s == slug]
        for url in dict.fromkeys((*by_slug[slug].pages, *(s.source for s in by_slug[slug].sunsets if (slug, s.id) in {b[:2] for b in broken}))):
            texts[f"{slug}-{len(texts)}"] = (url, pages[url])
    # One new provider a day, from a list that people wrote. Only a page that can be read and names a future date is worth a turn.
    left = [c for c in candidates() if c["slug"] not in by_slug and f"company/data-{c['slug']}" not in begun]
    left = left[(shift := today.toordinal() % max(len(left), 1)):] + left[:shift]
    for c in left[:args.tries]:
        read = tool.fetch(c["pages"])
        good = {u: p for u, p in read.items() if not isinstance(p, str) and any(d > today.isoformat() for line in p.text.split("\n") for d in registry.dates_in(line))}
        if good:
            lines += [f"\n## New provider {c['slug']}\n", "Use exactly these fields:\n", yaml.safe_dump({k: v for k, v in c.items() if k != "slug"}, allow_unicode=True, sort_keys=False)]
            chosen.append(c["slug"])
            for url, page in good.items():
                texts[f"{c['slug']}-{len(texts)}"] = (url, page)
            break
    (WORK / "pages").mkdir(exist_ok=True)
    for name, (url, page) in texts.items():
        if not isinstance(page, str):
            (WORK / "pages" / f"{name}.txt").write_text(f"{url}\n\n{extract(page.text.split(chr(10)), today)}", "utf-8")
    (WORK / "today.md").write_text(f"# Work for {today}\n{chr(10).join(lines)}\n", "utf-8")
    (WORK / "slugs.json").write_text(json.dumps(chosen), "utf-8")
    output(todo=bool(chosen))


def extract(lines: list[str], today: dt.date, around: int = 8, limit: int = 700) -> str:
    """The parts of a page near a date of this year or later. A whole change log would bury them."""
    keep = set()
    for i, line in enumerate(lines):
        if any(d[:4] >= str(today.year) for d in registry.dates_in(line)):
            keep.update(range(max(0, i - around), min(len(lines), i + around + 1)))
    out, last = [], -1
    for i in sorted(keep)[:limit]:
        out += (["[...]"] if i != last + 1 else []) + [lines[i][:600]]
        last = i
    return "\n".join(out)


# --- Git and GitHub ---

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


def providers_at(ref: str | None) -> dict[str, registry.Provider]:
    """The record in the index (""), or at a commit."""
    names = run("git", "ls-files", "--", DATA) if ref == "" else run("git", "ls-tree", "--name-only", ref, DATA)
    return {(slug := Path(n).stem): registry.parse(slug, text_at(ref, n)) for n in names.splitlines() if n.endswith(".yaml")}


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


def take(args) -> None:
    """Put the change of a role into the files, unless it touches the machinery that the next steps run."""
    if apply(Path(args.patch), args.sha):
        files, modes = staged()
        if closed := [f for f in files if rules.CLOSED.match(f)] or sorted(modes - {"100644"}):
            raise SystemExit(f"refused: {', '.join(closed)}")
        unpack(files)


def pick(args) -> None:
    """The most urgent issue nobody is working on. Issues of people outside the team are done too, but never merged without a person."""
    issues = gh("issue", "list", "--state", "open", "--limit", "200", "--json", "number,title,body,labels,author,createdAt")
    begun, best, busy = branches(), None, waiting() >= LIMITS["waiting"]
    for i in issues:
        labels = {x["name"] for x in i["labels"]}
        labels |= {name for name in ORDER if "bug" in labels and f"\nA {name} /" in (i["body"] or "")}  # chosen in the form
        rank = min((ORDER.index(x) for x in labels if x in ORDER), default=None)
        if rank is None or labels & {STUCK, PERSON} or f"company/issue-{i['number']}" in begun:
            continue
        if any(days_since(p["closedAt"]) < 2 for p in ours("--state", "closed", "--head", f"company/issue-{i['number']}")):
            continue  # done or turned down a moment ago; housekeeping sorts it out
        repo = os.environ["GITHUB_REPOSITORY"]
        full = gh("api", f"repos/{repo}/issues/{i['number']}")
        # Nobody can register a name with brackets, so this really is the planner. A label alone proves nothing.
        trusted = full["author_association"] in TRUSTED or full["user"]["login"] == BOT[0]
        if busy and not trusted:
            continue
        key = (not trusted, rank, i["createdAt"])
        if best is None or key < best[0]:
            best = (key, i, trusted)
    if not best:
        print("no open task")
        return output(issue="", trusted=False)
    _, issue, trusted = best
    WORK.mkdir(exist_ok=True)
    (WORK / "task.md").write_text(f"# {issue['title']}\n\n{(issue['body'] or '')[:8000]}\n", "utf-8")
    output(issue=issue["number"], trusted=trusted)


def finish(kind: str, branch: str, title: str, body: str, person: list[str], labels: tuple[str, ...] = (), patience: int = 1200) -> str:
    """Commit the index to a branch, open the pull request and merge it when all tests pass and no rule asks for a person.
    Gives the commit on main, or nothing."""
    run("git", "config", "user.name", BOT[0])
    run("git", "config", "user.email", BOT[1])
    WORK.mkdir(exist_ok=True)
    run("git", "switch", "-C", branch)
    run("git", "commit", "-m", title)
    run("git", "push", "--force", "origin", branch)
    head = run("git", "rev-parse", "HEAD").strip()
    if person:
        body += "\n\n**A person has to decide**, because:\n\n" + plain("\n".join(person))
    (WORK / "body.md").write_text(body, "utf-8")
    if there := ours("--state", "open", "--head", branch):
        run("gh", "pr", "edit", str(there[0]["number"]), "--title", title, "--body-file", str(WORK / "body.md"))
    else:
        run("gh", "pr", "create", "--base", "main", "--head", branch, "--title", title, "--body-file", str(WORK / "body.md"))
    pr = ours("--state", "open", "--head", branch)[0]
    number = str(pr["number"])

    def leave(why: str) -> str:
        """For a person. The comment comes once, not on every day on which it fails again."""
        run("gh", "label", "create", PERSON, "--force")
        run("gh", "pr", "edit", number, "--add-label", PERSON)
        if PERSON not in {x["name"] for x in pr["labels"]}:
            run("gh", "pr", "comment", number, "--body", f"{why} The company does not merge this.")
        return ""
    for label in (*labels, *([PERSON] if person else [])):
        run("gh", "label", "create", label, "--force")
        run("gh", "pr", "edit", number, "--add-label", label)
    # A push with the workflow token starts no tests by itself, so they are started by hand on the same commit.
    run("gh", "workflow", "run", "tests.yml", "--ref", branch)
    if person:
        return ""
    state = tests_of(head, patience)
    print(f"tests of {head[:9]}: {state}")
    if state != "success":
        return leave(f"The tests ended with: {state}.")
    # The last lines are how the company knows its own changes later. No AI writes them.
    issue = re.fullmatch(r"company/issue-(\d+)", branch)
    try:
        run("gh", "pr", "merge", number, "--squash", "--delete-branch", "--match-head-commit", head, "--subject", title,
            "--body", f"Merged by the company after the tests passed on {head}.\n\n{MARK}: {kind}" + (f"\n{ISSUE}: {issue[1]}" if issue else ""))
    except SystemExit as e:  # for example a conflict with something that was merged in the meantime
        print(e)
        return leave("GitHub could not merge it.")
    after_merge()
    return gh("pr", "view", number, "--json", "mergeCommit")["mergeCommit"]["oid"]


MARK, ISSUE = "Company-Change", "Company-Issue"


def tests_of(commit: str, patience: int) -> str:
    end = time.time() + patience
    while time.time() < end:
        time.sleep(20)
        runs = [r for r in gh("run", "list", "--workflow", "tests.yml", "--commit", commit, "--json", "status,conclusion,event") if r["event"] == "workflow_dispatch"]
        if runs and all(r["status"] == "completed" for r in runs):
            return "success" if all(r["conclusion"] == "success" for r in runs) else runs[0]["conclusion"]
    return "no result in time"


PROGRAM = ("noosbridge", "action.yml", "pyproject.toml", f":(exclude){DATA}")


def after_merge(released: str = "") -> None:
    """The website follows main. The tag v0 runs in the workflows of other people: it gets new dates at once, and new code only with a
    release, that is when the code has been on main for some days. released: the commit of a release."""
    run("git", "fetch", "--force", "--tags", "origin", "main")
    if released or (released := new_dates()):
        run("git", "push", "--force", "origin", f"{released}:refs/tags/v0")
    # Workflows do not start by themselves after a merge by the workflow token.
    run("gh", "workflow", "run", "site.yml", "--ref", "main")


def new_dates() -> str:
    """A commit with the program of v0 and the record of main. Nothing when they are the same, or when main has changed how the record
    is read: then the dates wait for the release."""
    if not run("git", "tag", "--list", "v0").strip() or run("git", "diff", "--name-only", "refs/tags/v0", "origin/main", "--", "noosbridge/registry.py"):
        return ""
    if not run("git", "diff", "--name-only", "refs/tags/v0", "origin/main", "--", DATA):
        return ""
    WORK.mkdir(exist_ok=True)
    index = (WORK / "v0.index").resolve()
    index.unlink(missing_ok=True)
    env = {**os.environ, "GIT_INDEX_FILE": str(index)}
    run("git", "read-tree", "refs/tags/v0", env=env)
    run("git", "rm", "-r", "-q", "-f", "--cached", "--", DATA, env=env)
    run("git", "read-tree", f"--prefix={DATA}", f"origin/main:{DATA.rstrip('/')}", env=env)
    return run("git", "commit-tree", run("git", "write-tree", env=env).strip(), "-p", "refs/tags/v0^{commit}", "-m", "The record of main").strip()


def publish_data(args) -> None:
    if not apply(Path(args.patch), args.sha):
        return print("nothing changed today")
    files, modes = staged()
    if strange := [f for f in files if not re.fullmatch(re.escape(DATA) + r"[a-z0-9][a-z0-9.-]*\.yaml", f)] or sorted(modes - {"100644"}):
        raise SystemExit(f"refused: {strange}")
    old, new = providers_at("HEAD"), providers_at("")
    answer = json.loads(Path(args.review).read_text("utf-8")) if Path(args.review).is_file() else None
    entries = (answer or {}).get("entries", [])
    verdicts = {e["id"]: e["ok"] for e in entries}
    notes = Path(args.answer).read_text("utf-8") if Path(args.answer).is_file() else ""
    today = json.loads(Path(args.today).read_text("utf-8"))
    unpack(files)  # YAML in one folder, which is only read
    good, bad = [], {}  # each provider for itself, so that one doubt does not hold up the others
    for slug in sorted(Path(f).stem for f in files):
        why = rules.judge_data({s: p for s, p in old.items() if s == slug}, {s: p for s, p in new.items() if s == slug}, verdicts, candidates(), LIMITS["entries_a_day"],
                               {slug: files[f"{DATA}{slug}.yaml"]})
        why += [] if slug in today else [f"{slug}: not part of today's work"]
        if slug in new:
            proof = subprocess.run([sys.executable, "tools/sunsets.py", "check", slug], capture_output=True, text=True, encoding="utf-8")
            why += (proof.stdout.strip().splitlines()[:-1] or ["the check failed"]) if proof.returncode else []
        if why:
            bad[slug] = why
        else:
            good.append(slug)
    start = run("git", "rev-parse", "HEAD").strip()

    def publish(slugs: list[str], branch: str, person: list[str]) -> str:
        run("git", "switch", "--detach", "--discard-changes", start)
        for path in (f"{DATA}{slug}.yaml" for slug in slugs):
            Path(path).unlink(missing_ok=True)
            if (after := files[path][1]) is not None:
                Path(path).write_text(after, "utf-8", newline="")
            run("git", "add", path)
        doubts = "\n".join(f"{e['id']}: {e['why']}" for e in entries if not e["ok"] and e["id"].partition("/")[0] in slugs)
        body = (f"The daily look at the providers' pages changed: {', '.join(slugs)}.\n\n" + ("" if person else "Every quote was found again on its page just before this was opened.\n\n")
                + f"What the data role says:\n\n{plain(notes)}\n" + (f"\nWhat the reviewer doubts:\n\n{plain(doubts)}\n" if doubts else ""))
        return finish("data", branch, f"Record: {', '.join(slugs)[:60]}", body, person, ("record",))
    for slug, why in bad.items():
        publish([slug], f"company/data-{slug}", why)
    output(merged=bool(good) and bool(publish(good, "company/data-day", [])))


def stuck(args) -> None:
    """The company tried this issue and has nothing to show. Without the label it would try the same again every day."""
    mark_stuck(args.issue)


def mark_stuck(issue: str) -> None:
    run("gh", "label", "create", STUCK, "--force", "--description", "The company tried and could not do it. Remove the label to try again")
    run("gh", "issue", "edit", issue, "--add-label", STUCK)


def own_source(module: str) -> str | None:
    """Source of one of our modules, as it would be after the change in the index."""
    return text_at("", f"noosbridge/{module}.py")


def publish_code(args) -> None:
    if not apply(Path(args.patch), args.sha):
        print("the engineer changed nothing")
        return stuck(args)
    files, modes = staged()
    known = rules.addresses(run("git", "grep", "-hIoE", r"(https?:)?//[A-Za-z0-9._~/:-]+", "HEAD"))
    refuse, person = rules.judge_code(files, modes, known, own_source, LIMITS["files"], LIMITS["lines"])
    if refuse:
        print("refused:\n" + "\n".join(refuse))
        return stuck(args)
    if COMPANY.get("code_alone") is not True:
        person.append("company.yaml says that code waits for a person")
    if args.trusted != "true":
        person.append("the task was written by somebody outside the team")
    review = json.loads(Path(args.review).read_text("utf-8")) if Path(args.review).is_file() else None
    if args.passed != "true":  # said by the reviewer's own job; the file is only for people to read
        person.append("the reviewer still sees a problem" if review else "there is no review")
    problems = "\n".join(f"- {p['file']}: {p['input']} -> {p['goes_wrong']}" for p in (review or {}).get("problems", []))
    title = gh("issue", "view", args.issue, "--json", "title")["title"]
    body = (f"Closes #{args.issue}\n\nWritten by an AI role, reviewed by a second one that did not see the first one's reasons.\n\n{plain(Path(args.answer).read_text('utf-8'))}\n"
            + (f"\nWhat the reviewer found last:\n\n{plain(problems)}\n" if problems else ""))
    output(merged=bool(finish("code", f"company/issue-{args.issue}", re.sub(r"[^\w .,:()/'-]", "", title)[:70].strip() or f"Issue {args.issue}", body, person)))


def health(args) -> None:
    """After the tests failed on main: take back the newest code change of the company, if it is younger than two weeks, and let the
    engineer rest. When no such change is there, the cause is somewhere else, and the engineer gets it as a task."""
    log = run("git", "log", "--first-parent", "-n", "60", "--since=14 days ago", "--fixed-strings", f"--author={BOT[1]}",
              f"--format=%H%x09%(trailers:key={MARK},valueonly,separator=%x20)%x09%(trailers:key={ISSUE},valueonly,separator=%x20)%x09%s", "HEAD").splitlines()
    changes = [line.split("\t", 3) for line in log]
    back = {kind.removeprefix("revert ") for _, kind, _, _ in changes if kind.startswith("revert ")}
    mine = [(commit, issue, title) for commit, kind, issue, title in changes if kind == "code" and commit not in back]
    WORK.mkdir(exist_ok=True)
    tail = Path(args.log).read_text("utf-8", "replace")[-3000:]
    commit, issue, title = mine[0] if mine else ("", "", "")
    label = REST if mine else "bug"
    run("gh", "label", "create", label, "--force", *(["--description", "The engineer rests for a week. Close the issue to end it now"] if mine else []))
    about = f"Taken back: {title}" if mine else "The tests fail on main"
    if about not in {i["title"] for i in gh("issue", "list", "--label", label, "--state", "open", "--limit", "200", "--json", "title")}:  # once, not every day
        why = f"The tests fail on main, so {commit} is being taken back." if mine else "No change of the company explains it, so something outside may have changed: a day, a library, a tool."
        run("gh", "issue", "create", "--title", about, "--label", label, "--body", f"{why}\n\n{plain(tail)}")
    if not mine:
        return
    # The change log stays out: releases have moved its lines since.
    (WORK / "back.patch").write_bytes(subprocess.run(["git", "diff", "--binary", commit, f"{commit}^", "--", ".", ":(exclude)CHANGELOG.md"], check=True, capture_output=True).stdout)
    run("git", "apply", "--index", "--3way", str(WORK / "back.patch"))
    if finish(f"revert {commit}", f"company/revert-{commit[:9]}", f"Take back: {title}", f"The tests fail on main. This takes back {commit}.", []) and issue:
        run("gh", "issue", "reopen", issue, "--comment", f"The change for this made the tests fail on main, so {commit} was taken back.")
        mark_stuck(issue)


def release(args) -> None:
    """A new version when the program is not the one people use any more, main is healthy, and the newest code is at least three days old."""
    text = Path("CHANGELOG.md").read_text("utf-8")
    parts = re.findall(r"(?ms)^## \[Unreleased\]\n(.*?)(?=^## \[)", text)
    if len(parts) != 1 or not run("git", "tag", "--list", "v0").strip():
        raise SystemExit("A release needs the tag v0, and exactly one heading ## [Unreleased] above the versions in CHANGELOG.md.")
    notes = parts[0].strip()
    if not run("git", "diff", "--name-only", "refs/tags/v0", "HEAD", "--", *PROGRAM):
        return print("nothing to release")
    newest = run("git", "log", "-n", "1", f"--format=%ct %(trailers:key={MARK},valueonly,separator=%x20)", "HEAD", "--", *PROGRAM).strip()
    if time.time() - int(newest.split()[0]) < LIMITS["soak_days"] * 86400 and " revert " not in newest:  # a mistake that was taken back goes out at once
        return print(f"the newest code is younger than {LIMITS['soak_days']} days")
    old = re.search(r'^version = "(\d+)\.(\d+)\.(\d+)"$', Path("pyproject.toml").read_text("utf-8"), re.M)
    major, minor, patch = map(int, old.groups())
    new = f"{major}.{minor + 1}.0" if "### Added" in notes else f"{major}.{minor}.{patch + 1}"
    more = "" if notes else "\n### Changed\n\n- Small fixes.\n"
    for path, before, after in (("pyproject.toml", old[0], f'version = "{new}"'), ("noosbridge/__init__.py", f'"{".".join(old.groups())}"', f'"{new}"'),
                                ("uv.lock", f'name = "noosbridge"\n{old[0]}', f'name = "noosbridge"\nversion = "{new}"'),
                                ("CHANGELOG.md", "## [Unreleased]\n", f"## [Unreleased]\n\n## [{new}] - {dt.date.today()}\n{more}")):
        content = Path(path).read_text("utf-8")
        assert content.count(before) == 1, path
        Path(path).write_text(content.replace(before, after), "utf-8", newline="\n")
        run("git", "add", path)
    WORK.mkdir(exist_ok=True)
    if commit := finish("release", f"company/release-{new}", f"Release {new}", f"Version {new}.\n\n{notes}", []):
        run("git", "fetch", "origin", "main")
        if run("git", "diff", "--name-only", "HEAD", commit, "--", *PROGRAM):
            return print("other code reached main at the same moment, so this waits for the next release")
        (WORK / "notes.md").write_text(notes or "Small fixes.", "utf-8")
        run("gh", "release", "create", f"v{new}", "--target", commit, "--title", f"v{new}", "--notes-file", str(WORK / "notes.md"))
        after_merge(released=commit)


def tidy(args) -> None:
    """Close what nobody decided for a month, so that the company does not get stuck when no person looks."""
    for pr in ours("--state", "open", "--label", PERSON):
        if not pr["headRefName"].startswith("company/") or days_since(pr["createdAt"]) < LIMITS["waiting_days"]:
            continue
        run("gh", "pr", "close", str(pr["number"]), "--delete-branch", "--comment", f"Nobody decided this in {LIMITS['waiting_days']} days, so the company closes it. Reopen it when you want it.")
    for pr in ours("--state", "closed"):  # closed by the lines above or by a person: the same task is not tried again
        if (m := re.fullmatch(r"company/issue-(\d+)", pr["headRefName"])) and pr["state"] == "CLOSED" and days_since(pr["closedAt"]) < 2:
            mark_stuck(m[1])
    for i in gh("issue", "list", "--label", REST, "--state", "open", "--json", "number,createdAt") if args.healthy == "true" else []:
        if days_since(i["createdAt"]) >= LIMITS["rest_days"]:
            run("gh", "issue", "close", str(i["number"]), "--comment", "The tests pass again and the rest is over.")


def plan(args) -> None:
    """Turn the tasks of the planner into issues. Its text is written without a word from a stranger: it reads the code and our own numbers."""
    tasks = (json.loads(Path(args.answer).read_text("utf-8")) or {}).get("tasks", [])
    issues = gh("issue", "list", "--state", "all", "--label", "idea", "--limit", "300", "--json", "title,state")
    room = LIMITS["ideas"] - sum(i["state"] == "OPEN" for i in issues)
    known = {i["title"].lower() for i in issues}
    run("gh", "label", "create", "idea", "--force", "--description", "A task the company gave itself. Close it when you do not want it")
    for t in tasks[:max(room, 0)]:
        title = re.sub(r"[^\w .,:()/'-]", "", t["title"])[:90].strip()
        if not title or title.lower() in known:
            continue
        body = "\n\n".join(f"**{name}**\n\n{plain(t[key], 1500)}" for name, key in (("Problem", "problem"), ("Example", "example"), ("Done when", "done_when")))
        run("gh", "issue", "create", "--title", title, "--label", "idea", "--body", body)


def trial(args) -> None:
    """On the last day of a trial: what it used and what it did, in numbers, for the owner."""
    if os.environ.get("COMPANY_UNTIL") != dt.date.today().isoformat():
        return
    turns = usage_of(args.usage)
    weekly = [u["used_after"]["seven_day"] for u in turns if (u.get("used_after") or {}).get("seven_day") is not None]
    merged = [p for p in gh("pr", "list", "--state", "merged", "--limit", "60", "--json", "number,title,headRefName") if p["headRefName"].startswith("company/")]
    lines = [f"Đợt chạy thử của công ty AI kết thúc hôm nay ({dt.date.today():%d/%m/%Y}), nên các vai AI đã tự nghỉ.", "",
             f"- Lượt AI: {len(turns)}, mất {sum(u['minutes'] for u in turns):.0f} phút",
             f"- Hạn mức tuần của gói Claude: từ {min(weekly):.0%} lên {max(weekly):.0%}, tính cả phần bạn tự dùng" if weekly else "- Hạn mức tuần: không đo được",
             f"- Thay đổi đã tự hợp nhất: {len(merged)}" + "".join(f"\n  - #{p['number']} {re.sub(chr(64), '', p['title'])}" for p in merged[:15]),
             f"- Thay đổi đang chờ người: {waiting()}", "",
             "Muốn chạy tiếp lâu dài: vào Settings, Secrets and variables, Actions, Variables, rồi xóa `COMPANY_UNTIL`. Không làm gì thì công ty nghỉ luôn."]
    owner = COMPANY.get("owner")
    run("gh", "issue", "create", "--title", "Kết quả chạy thử", "--body", "\n".join(lines), *(["--assignee", owner] if owner else []))


def usage_of(folder: str) -> list[dict]:
    return [json.loads(f.read_text("utf-8")) for f in sorted(Path(folder).rglob("usage.json"))] if Path(folder).is_dir() else []


def ideas(args) -> None:
    """What the planner starts from: our own numbers and our own old tasks. No word from a stranger."""
    providers = registry.load_all()
    unseen = [f"{p.slug}/{s.id}" for p in providers for s in p.sunsets if not (s.find.tokens or s.find.urls or s.find.packages)]
    ours = [i for i in gh("issue", "list", "--state", "all", "--label", "idea", "--limit", "200", "--json", "title,state,stateReason,author,labels") if i["author"]["login"] in (BOT[0], "app/github-actions")]
    WORK.mkdir(exist_ok=True)
    (WORK / "ideas.md").write_text("\n".join([
        f"# Numbers of {dt.date.today()}", "", f"{len(providers)} providers, {sum(len(p.sunsets) for p in providers)} entries.",
        f"{len(unseen)} entries have no `find`, so the scan cannot see them: {', '.join(unseen[:60])}", "", "## Tasks you gave before", "",
        *(f"- {i['title']}: {i['state'].lower()} {(i['stateReason'] or '').lower()}{', the engineer got stuck' if STUCK in {x['name'] for x in i['labels']} else ''}" for i in ours)]) + "\n", "utf-8")
    output(room=LIMITS["ideas"] > sum(i["state"] == "OPEN" for i in ours))


def week(args) -> None:
    """Numbers for the weekly report. Nothing here comes from an AI."""
    since = (dt.date.today() - dt.timedelta(days=7)).isoformat()
    fields = "number,title,labels,createdAt,mergedAt,author"
    repo = os.environ["GITHUB_REPOSITORY"]
    about = gh("api", f"repos/{repo}")
    entries = [s for p in registry.load_all() for s in p.sunsets]
    today = dt.date.today()
    WORK.mkdir(exist_ok=True)
    (WORK / "week.json").write_text(json.dumps({
        "from": since, "to": today.isoformat(), "stars": about["stargazers_count"], "forks": about["forks_count"],
        "record": {"providers": len(registry.load_all()), "entries": len(entries), "ahead": sum(s.days_left(today) >= 0 for s in entries)},
        "merged": [p for p in gh("pr", "list", "--state", "merged", "--limit", "60", "--json", fields) if p["mergedAt"][:10] >= since],
        "waiting": gh("pr", "list", "--state", "open", "--json", "number,title,labels,createdAt,author"),
        "issues": [{**i, "body": (i["body"] or "")[:1500]} for i in gh("issue", "list", "--state", "open", "--limit", "50", "--json", "number,title,labels,createdAt,author,body")],
        "turns_of_ai": usage_of(args.usage)}, ensure_ascii=False, indent=1), "utf-8")


def report(args) -> None:
    text = Path(args.answer).read_text("utf-8")
    text = re.sub(r"(?<=\W)@(?=\w)", "@\u200b", " " + text).strip()  # nobody is called by an AI
    run("gh", "label", "create", "company: report", "--force")
    for old in gh("issue", "list", "--label", "company: report", "--state", "open", "--json", "number"):
        run("gh", "issue", "close", str(old["number"]))
    owner = COMPANY.get("owner")
    WORK.mkdir(exist_ok=True)
    (WORK / "report.md").write_text(text, "utf-8")
    run("gh", "issue", "create", "--title", f"Báo cáo tuần {dt.date.today():%d/%m/%Y}", "--label", "company: report", "--body-file", str(WORK / "report.md"), *(["--assignee", owner] if owner else []))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True)

    def command(name, func, *options):
        p = commands.add_parser(name)
        p.set_defaults(func=func)
        for flag, kw in options:
            p.add_argument(flag, **kw)
    flag, need = {"action": "store_true"}, {"required": True}
    command("go", go, ("--code", flag))
    command("ask", ask, ("role", {"choices": list(ROLES)}), ("--prompt", need), ("--in", {"dest": "folder", "default": "."}), ("--out", need), ("--local", flag))
    command("data-task", data_task, ("--providers", {"type": int, "default": 6}), ("--tries", {"type": int, "default": 5}))
    command("take", take, ("patch", {}), ("--sha", {}))
    command("pick", pick)
    command("publish-data", publish_data, ("--patch", need), ("--sha", need), ("--answer", need), ("--review", need), ("--today", need))
    command("publish-code", publish_code, ("--patch", need), ("--sha", need), ("--answer", need), ("--review", need), ("--passed", need), ("--issue", need), ("--trusted", need))
    command("stuck", stuck, ("--issue", need))
    command("health", health, ("--log", need))
    command("release", release)
    command("tidy", tidy, ("--healthy", need))
    command("ideas", ideas)
    command("plan", plan, ("--answer", need))
    command("trial", trial, ("--usage", {"default": "usage"}))
    command("week", week, ("--usage", {"default": "usage"}))
    command("report", report, ("--answer", need))
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
