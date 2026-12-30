"""Everything around the AI roles that is not AI. company/README.md explains the whole.

The AI roles get no shell, no web and no GitHub token: they read and edit files, nothing else. This program prepares
their work, decides with fixed rules what may be merged without a person, and merges it. When a rule is in doubt, the
change waits for a person.
"""
import argparse
import ast
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
from noosbridge import registry  # noqa: E402

WORK = Path("work")
DATA = "noosbridge/data/sunsets/"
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
    elif until and dt.date.today().isoformat() > until:
        why = f"COMPANY_UNTIL ended on {until}"
    elif args.code and (resting := [i for i in gh("issue", "list", "--label", REST, "--state", "open", "--json", "number,createdAt")
                                    if dt.datetime.now(dt.UTC) - dt.datetime.fromisoformat(i["createdAt"]) < dt.timedelta(days=LIMITS["rest_days"])]):
        why = f"a change was taken back, see issue {resting[0]['number']}"
    elif args.code and waiting() >= LIMITS["waiting_most"]:
        why = f"{LIMITS['waiting_most']} changes already wait for a person"
    print(why or "the company may work")
    output(go=not why)


def waiting() -> int:
    """Changes that wait for a person."""
    return len(gh("pr", "list", "--state", "open", "--label", PERSON, "--limit", "100", "--json", "number"))


def branches() -> set[str]:
    return {p["headRefName"] for p in gh("pr", "list", "--state", "open", "--limit", "100", "--json", "headRefName")}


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
        return output(ran=False)
    used = claude(args.folder, "Say ok.", "--tools", "", "--model", "haiku", "--max-turns", "1", seconds=120).get("used") or {}
    if (used.get("seven_day") or 0) >= LIMITS["leave_week"] or (used.get("five_hour") or 0) >= LIMITS["leave_now"]:
        print(f"::notice::The company rests: {used} of the plan is used, and the rest belongs to its owner.")
        return output(ran=False)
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
    output(ran=good, passed="schema" in role and (result.get("structured_output") or {}).get("verdict") == "pass")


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
    (WORK / "report.md").write_text(tool.report(broken, new, unread), "utf-8")
    begun = branches() if "GH_TOKEN" in os.environ else set()  # a change of this provider already waits for a person
    order = [slug for slug, *_ in broken] + [n[0] for n in sorted(new, key=lambda n: n[1][0])]
    chosen = [slug for slug in dict.fromkeys(order) if f"company/data-{slug}" not in begun][:args.providers]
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


# --- What may be merged without a person ---

def hosts(p: registry.Provider) -> set[str]:
    return {urlsplit(u).hostname for u in (p.homepage, *p.pages, *(s.source for s in p.sunsets))}


MARKUP = re.compile(r"https?:|www\.|[<>\[\]`]|\.(?:com|net|org|io|xyz|ru|cn)/", re.I)


def judge_data(old: dict[str, registry.Provider], new: dict[str, registry.Provider], verdicts: dict[str, bool], known: list[dict], limit: int = LIMITS["entries_a_day"]) -> list[str]:
    """Why these changes to the record need a person; empty when they do not. The proof itself is checked by tools/sunsets.py."""
    why, changed = [], 0
    allowed = {c["slug"]: c for c in known}
    for slug, before in old.items():
        if slug not in new:
            why.append(f"{slug}: the file is gone")
    for slug, p in new.items():
        before = old.get(slug)
        if p == before:
            continue
        if before is None:
            c = allowed.get(slug)
            if c is None:
                why.append(f"{slug}: a provider that is not in company/candidates.yaml")
                continue
            if any(getattr(p, k) != c.get(k) for k in ("name", "category", "homepage", "country")) or not set(p.pages) <= set(c["pages"]):
                why.append(f"{slug}: name, category, homepage or pages differ from company/candidates.yaml")
            trusted, entries = {urlsplit(u).hostname for u in (c["homepage"], *c["pages"])}, {}
        else:
            if (p.name, p.category, p.homepage, p.country) != (before.name, before.category, before.homepage, before.country):
                why.append(f"{slug}: name, category, homepage or country changed")
            trusted, entries = hosts(before), {s.id: s for s in before.sunsets}
        if foreign := {h for h in hosts(p) if h not in trusted}:
            why.append(f"{slug}: pages on a new host: {', '.join(sorted(map(str, foreign)))}")
        old_ignore = before.ignore if before else ()
        if added := [t for t in p.ignore if t not in old_ignore]:
            if any(len(t.strip()) < 8 for t in added):
                why.append(f"{slug}: a new text in `ignore` is too short")
            if not verdicts.get(f"{slug}/ignore"):
                why.append(f"{slug}: the reviewer did not confirm the new texts in `ignore`")
        now = {s.id: s for s in p.sunsets}
        for id in entries.keys() - now.keys():
            changed += 1
            why.append(f"{slug}/{id}: the entry was removed")
        for id, s in now.items():
            if s == entries.get(id):
                continue
            changed += 1
            if not verdicts.get(f"{slug}/{id}"):
                why.append(f"{slug}/{id}: the reviewer did not confirm it")
            if any(MARKUP.search(t or "") for t in (s.title, s.instead, s.note)):
                why.append(f"{slug}/{id}: a link or markup in title, instead or note")
        why += registry.problems(p)
    if changed > limit:
        why.append(f"{changed} entries changed at once, the most is {limit}")
    return why


CLOSED = re.compile(r"\.github/|company/|\.claude|CLAUDE\.md|AGENTS\.md|\.mcp\.json|action\.yml|pyproject\.toml|uv\.lock|LICENSE|\.git|.*\.(?:sh|bat|ps1|exe|so|dll|pyc|pth)$")
OPEN = re.compile(r"(?:noosbridge|tests|tools|site|docs|examples)/[\w./-]+\.(?:py|md|yaml|yml|js|css|html|txt|csv|json)|README(?:\.vi)?\.md|CHANGELOG\.md|CONTRIBUTING\.md")
HARMLESS = {"re", "json", "datetime", "collections", "dataclasses", "itertools", "functools", "pathlib", "typing", "textwrap", "bisect", "math", "string",
            "enum", "unicodedata", "calendar", "statistics", "operator", "pytest", "html", "csv", "io", "yaml", "noosbridge", "__future__"}
POWERS = {"eval", "exec", "compile", "__import__", "getattr", "setattr", "globals", "vars", "open", "system", "popen", "Popen", "spawn", "fork", "kill", "urlopen", "urlretrieve",
          "Request", "connect", "create_connection", "socket", "import_module", "unlink", "remove", "rmtree", "rmdir", "rename", "chmod", "symlink", "write_text", "write_bytes",
          "putenv", "Unpickler", "unsafe_load", "full_load", "UnsafeLoader", "FullLoader", "Loader", "FileIO", "load_module", "breakpoint", "settrace", "environ", "modules", "Web"}
REACHING = {"watch", "server", "mcp_server"}  # our own modules that open connections
SECRET = re.compile(r"sk-ant-|gh[pousr]_\w{20}|github_pat_|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY")


def powers(source: str) -> Counter:
    """How often a Python file imports or uses something that reaches beyond the program."""
    found = Counter()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(f"import {a.name}" for a in node.names if a.name.partition(".")[0] not in HARMLESS or a.name.rpartition(".")[2] in REACHING)
        elif isinstance(node, ast.ImportFrom) and not node.level and (node.module or "").partition(".")[0] not in HARMLESS:
            found[f"import {node.module}"] += 1
        elif isinstance(node, ast.ImportFrom):
            found.update(f"import {a.name}" for a in node.names if a.name in REACHING or node.module in REACHING)
        elif isinstance(node, ast.Name) and (node.id in POWERS or re.fullmatch(r"__\w+__", node.id) and node.id not in ("__name__", "__file__", "__package__", "__doc__", "__version__")):
            found[node.id] += 1
        elif isinstance(node, ast.Attribute) and (node.attr in POWERS or re.fullmatch(r"__\w+__", node.attr) and node.attr not in ("__name__", "__file__", "__doc__", "__class__")):
            found[f".{node.attr}"] += 1
    return found


def judge_code(files: dict[str, tuple[str | None, str | None]], modes: set[str], known_hosts: set[str], needs_test: bool = True) -> tuple[list[str], list[str]]:
    """(why the change is refused, why it needs a person). files: path -> (text before, text after), None when absent or not text."""
    refuse, person, added_lines = [], [], 0
    if modes - {"100644"}:
        refuse.append(f"file modes {', '.join(sorted(modes - {'100644'}))}: links and executables are not accepted")
    for path, (before, after) in files.items():
        if CLOSED.match(path):
            refuse.append(f"{path} belongs to the machinery")
            continue
        if not OPEN.fullmatch(path) or ".." in path:
            refuse.append(f"{path} is not a place or a type of file the company works on")
            continue
        if after is None:
            person.append(f"{path} is deleted or is not text")
            continue
        if path.startswith("noosbridge/data/") and not path.startswith("noosbridge/data/web/"):
            person.append(f"{path} is data, which has its own way in")
        fresh = list((Counter(after.split("\n")) - Counter((before or "").split("\n"))).elements())
        added_lines += len(fresh)
        text = "\n".join(fresh)
        if SECRET.search(text):
            refuse.append(f"{path} contains something that looks like a key")
        if strange := {h.lower() for h in re.findall(r"//([\w-]+(?:\.[\w-]+)*\.[a-zA-Z]{2,})", text)} - known_hosts:
            person.append(f"{path}: new web addresses: {', '.join(sorted(strange)[:5])}")
        if path.endswith(".py"):
            try:
                more = powers(after) - powers(before or "")
            except (SyntaxError, ValueError):
                refuse.append(f"{path} is not valid Python")
                continue
            if more:
                person.append(f"{path} uses {', '.join(sorted(more))}")
        elif re.search(r"\.(?:js|html)$", path) and re.search(r"\b(?:fetch|eval|Function|import|XMLHttpRequest|WebSocket|sendBeacon|innerHTML|outerHTML|insertAdjacentHTML|cookie|localStorage)\b|\bsrc=|\bon\w+=", text):
            person.append(f"{path} loads, stores or injects something new")
    code = [p for p in files if p.startswith(("noosbridge/", "tools/", "site/")) and p.endswith((".py", ".js"))]
    if needs_test and code and not any(p.startswith("tests/") for p in files):
        person.append("the code changed and no test did")
    if len(files) > LIMITS["files"] or added_lines > LIMITS["lines"]:
        person.append(f"{len(files)} files and {added_lines} new lines are too much for one step")
    return refuse, person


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


def apply(patch: Path) -> bool:
    if not patch.is_file() or not patch.read_bytes().strip():
        return False
    run("git", "apply", "--index", "--whitespace=nowarn", str(patch))
    return bool(run("git", "diff", "--cached", "--name-only"))


def take(args) -> None:
    """Put the change of a role into the files, unless it touches the machinery that the next steps run."""
    if apply(Path(args.patch)):
        if closed := [f for f in staged()[0] if CLOSED.match(f)]:
            raise SystemExit(f"refused: {', '.join(closed)}")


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


def finish(branch: str, title: str, body: str, person: list[str], labels: tuple[str, ...] = (), patience: int = 1200) -> bool:
    """Commit the index to a branch, open the pull request and merge it when all tests pass and no rule asks for a person."""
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
    if not gh("pr", "list", "--head", branch, "--state", "open", "--json", "number"):
        run("gh", "pr", "create", "--base", "main", "--head", branch, "--title", title, "--body-file", str(WORK / "body.md"))
    for label in (*labels, *([PERSON] if person else [])):
        run("gh", "label", "create", label, "--force")
        run("gh", "pr", "edit", branch, "--add-label", label)
    # A push with the workflow token starts no tests by itself, so they are started by hand on the same commit.
    run("gh", "workflow", "run", "tests.yml", "--ref", branch)
    if person:
        return False
    state = tests_of(head, patience)
    print(f"tests of {head[:9]}: {state}")
    if state != "success":
        run("gh", "label", "create", PERSON, "--force")
        run("gh", "pr", "edit", branch, "--add-label", PERSON)
        run("gh", "pr", "comment", branch, "--body", f"The tests ended with: {state}. The company does not merge this.")
        return False
    run("gh", "pr", "merge", branch, "--squash", "--delete-branch", "--match-head-commit", head, "--subject", title, "--body", f"Merged by the company after the tests passed on {head}.")
    after_merge()
    return True


def tests_of(commit: str, patience: int) -> str:
    end = time.time() + patience
    while time.time() < end:
        time.sleep(20)
        runs = [r for r in gh("run", "list", "--workflow", "tests.yml", "--commit", commit, "--json", "status,conclusion,event") if r["event"] == "workflow_dispatch"]
        if runs and all(r["status"] == "completed" for r in runs):
            return "success" if all(r["conclusion"] == "success" for r in runs) else runs[0]["conclusion"]
    return "no result in time"


PROGRAM = ("noosbridge", "action.yml", "pyproject.toml", f":(exclude){DATA}")


def after_merge(released: bool = False) -> None:
    """The website follows main. The tag v0, which runs in the workflows of other people, follows the record, but it gets new code
    only with a release, that is when the code has been on main for some days."""
    run("git", "fetch", "--force", "--tags", "origin", "main")
    if released or not run("git", "diff", "--name-only", "refs/tags/v0", "origin/main", "--", *PROGRAM):
        run("git", "push", "--force", "origin", "origin/main:refs/tags/v0")
    # Workflows do not start by themselves after a merge by the workflow token.
    run("gh", "workflow", "run", "site.yml", "--ref", "main")


def publish_data(args) -> None:
    if not apply(Path(args.patch)):
        return print("nothing changed today")
    files, modes = staged()
    if strange := [f for f in files if not re.fullmatch(re.escape(DATA) + r"[a-z0-9.-]+\.yaml", f)] or modes - {"100644"}:
        raise SystemExit(f"refused: {strange}")
    old, new = providers_at("HEAD"), providers_at("")
    answer = json.loads(Path(args.review).read_text("utf-8")) if Path(args.review).is_file() else None
    entries = (answer or {}).get("entries", [])
    verdicts = {e["id"]: e["ok"] for e in entries}
    notes = Path(args.answer).read_text("utf-8") if Path(args.answer).is_file() else ""
    good, bad = [], {}  # each provider for itself, so that one doubt does not hold up the others
    for slug in sorted(Path(f).stem for f in files):
        why = judge_data({s: p for s, p in old.items() if s == slug}, {s: p for s, p in new.items() if s == slug}, verdicts, candidates())
        if slug in new:
            proof = subprocess.run([sys.executable, "tools/sunsets.py", "check", slug], capture_output=True, text=True, encoding="utf-8")
            why += (proof.stdout.strip().splitlines()[:-1] or ["the check failed"]) if proof.returncode else []
        if why:
            bad[slug] = why
        else:
            good.append(slug)
    texts = {path: after for path, (_, after) in files.items()}
    start = run("git", "rev-parse", "HEAD").strip()

    def publish(slugs: list[str], branch: str, person: list[str]) -> bool:
        run("git", "switch", "--detach", "--discard-changes", start)
        for path in (f"{DATA}{slug}.yaml" for slug in slugs):
            Path(path).unlink(missing_ok=True)
            if texts[path] is not None:
                Path(path).write_text(texts[path], "utf-8", newline="")
            run("git", "add", path)
        doubts = "\n".join(f"{e['id']}: {e['why']}" for e in entries if not e["ok"] and e["id"].partition("/")[0] in slugs)
        body = (f"The daily look at the providers' pages changed: {', '.join(slugs)}.\n\n" + ("" if person else "Every quote was found again on its page just before this was opened.\n\n")
                + f"What the data role says:\n\n{plain(notes)}\n" + (f"\nWhat the reviewer doubts:\n\n{plain(doubts)}\n" if doubts else ""))
        return finish(branch, f"Record: {', '.join(slugs)[:60]}", body, person, ("record",))
    for slug, why in bad.items():
        publish([slug], f"company/data-{slug}", why)
    output(merged=bool(good) and publish(good, f"company/data-day-{dt.date.today()}", []))


def publish_code(args) -> None:
    if not apply(Path(args.patch)):
        run("gh", "label", "create", STUCK, "--force", "--description", "The company tried and changed nothing. Remove the label to try again")
        run("gh", "issue", "edit", args.issue, "--add-label", STUCK)
        return print("the engineer changed nothing")
    files, modes = staged()
    known = {h.lower() for h in re.findall(r"//([\w-]+(?:\.[\w-]+)*\.[a-zA-Z]{2,})", run("git", "grep", "-hIoE", r"//[A-Za-z0-9._-]+", "HEAD"))}
    refuse, person = judge_code(files, modes, known)
    if refuse:
        raise SystemExit("refused:\n" + "\n".join(refuse))
    if args.trusted != "true":
        person.append("the task was written by somebody outside the team")
    review = json.loads(Path(args.review).read_text("utf-8")) if Path(args.review).is_file() else None
    if not review or review["verdict"] != "pass":
        person.append("the reviewer still sees a problem" if review else "there is no review")
    problems = "\n".join(f"- {p['file']}: {p['input']} -> {p['goes_wrong']}" for p in (review or {}).get("problems", []))
    title = gh("issue", "view", args.issue, "--json", "title")["title"]
    body = (f"Closes #{args.issue}\n\nWritten by an AI role, reviewed by a second one that did not see the first one's reasons.\n\n{plain(Path(args.answer).read_text('utf-8'))}\n"
            + (f"\nWhat the reviewer found last:\n\n{plain(problems)}\n" if problems else ""))
    output(merged=finish(f"company/issue-{args.issue}", re.sub(r"[^\w .,:()/'-]", "", title)[:70].strip() or f"Issue {args.issue}", body, person))


def health(args) -> None:
    """After the tests failed on main: take back the newest code change of the company, if it is younger than two weeks, and let the engineer rest."""
    log = run("git", "log", "--first-parent", "-n", "40", "--since=14 days ago", "--fixed-strings", f"--author={BOT[1]}", "--format=%H%x09%s", "HEAD").splitlines()
    mine = [line.split("\t", 1) for line in log if not line.split("\t", 1)[1].startswith(("Record: ", "Take back: ", "Release "))]
    mine = [c for c in mine if c[1] not in {line.split("Take back: ", 1)[1] for line in log if "Take back: " in line}]
    WORK.mkdir(exist_ok=True)
    tail = Path(args.log).read_text("utf-8", "replace")[-3000:]
    run("gh", "label", "create", REST, "--force", "--description", "The engineer rests for a week. Close the issue to end it now")
    commit, title = mine[0] if mine else ("", "")
    about = f"Taken back: {title}" if mine else "The tests fail on main"
    if about not in {i["title"] for i in gh("issue", "list", "--label", REST, "--state", "open", "--json", "title")}:  # once, not every day
        why = f"The tests fail on main, so {commit} is being taken back." if mine else "No change of the company explains it."
        run("gh", "issue", "create", "--title", about, "--label", REST, "--body", f"{why}\n\n{plain(tail)}")
    if not mine:
        return
    run("git", "config", "user.name", BOT[0])
    run("git", "config", "user.email", BOT[1])
    run("git", "revert", "--no-commit", commit)
    run("git", "revert", "--quit")  # the change stays in the index, and git can switch to a branch again
    finish(f"company/revert-{commit[:9]}", f"Take back: {title}", f"The tests fail on main. This takes back {commit}.", [])


def release(args) -> None:
    """A new version when users can notice something, main is healthy, and the newest code change is at least three days old."""
    text = Path("CHANGELOG.md").read_text("utf-8")
    m = re.search(r"(?ms)^## \[Unreleased\]\n(.*?)(?=^## \[)", text)
    if not m or not m[1].strip():
        return print("nothing to release")
    newest = int(run("git", "log", "-n", "1", "--format=%ct", "HEAD", "--", "noosbridge/*.py", "noosbridge/data/web", "action.yml") or 0)
    if time.time() - newest < LIMITS["soak_days"] * 86400:
        return print(f"the newest code is younger than {LIMITS['soak_days']} days")
    old = re.search(r'^version = "(\d+)\.(\d+)\.(\d+)"$', Path("pyproject.toml").read_text("utf-8"), re.M)
    major, minor, patch = map(int, old.groups())
    new = f"{major}.{minor + 1}.0" if "### Added" in m[1] else f"{major}.{minor}.{patch + 1}"
    for path, before, after in (("pyproject.toml", old[0], f'version = "{new}"'), ("noosbridge/__init__.py", f'"{".".join(old.groups())}"', f'"{new}"'),
                                ("uv.lock", f'name = "noosbridge"\n{old[0]}', f'name = "noosbridge"\nversion = "{new}"'),
                                ("CHANGELOG.md", "## [Unreleased]\n", f"## [Unreleased]\n\n## [{new}] - {dt.date.today()}\n")):
        content = Path(path).read_text("utf-8")
        assert content.count(before) == 1, path
        Path(path).write_text(content.replace(before, after), "utf-8")
        run("git", "add", path)
    WORK.mkdir(exist_ok=True)
    if finish(f"company/release-{new}", f"Release {new}", f"Version {new}.\n\n{m[1].strip()}", []):
        (WORK / "notes.md").write_text(m[1].strip(), "utf-8")
        run("gh", "release", "create", f"v{new}", "--target", "main", "--title", f"v{new}", "--notes-file", str(WORK / "notes.md"))
        after_merge(released=True)


def tidy(args) -> None:
    """Close what nobody decided for a month, so that the company does not get stuck when no person looks."""
    for pr in gh("pr", "list", "--state", "open", "--label", PERSON, "--limit", "100", "--json", "number,createdAt,headRefName,isCrossRepository"):
        age = dt.datetime.now(dt.UTC) - dt.datetime.fromisoformat(pr["createdAt"])
        if pr["isCrossRepository"] or not pr["headRefName"].startswith("company/") or age < dt.timedelta(days=LIMITS["waiting_days"]):
            continue
        run("gh", "pr", "close", str(pr["number"]), "--delete-branch", "--comment", f"Nobody decided this in {LIMITS['waiting_days']} days, so the company closes it. Reopen it when you want it.")
        if m := re.fullmatch(r"company/issue-(\d+)", pr["headRefName"]):
            run("gh", "label", "create", STUCK, "--force")
            run("gh", "issue", "edit", m[1], "--add-label", STUCK)
    for i in gh("issue", "list", "--label", REST, "--state", "open", "--json", "number,createdAt"):  # this runs only when main is healthy
        if dt.datetime.now(dt.UTC) - dt.datetime.fromisoformat(i["createdAt"]) >= dt.timedelta(days=LIMITS["rest_days"]):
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
    command("take", take, ("patch", {}))
    command("pick", pick)
    command("publish-data", publish_data, ("--patch", need), ("--answer", need), ("--review", need))
    command("publish-code", publish_code, ("--patch", need), ("--answer", need), ("--review", need), ("--issue", need), ("--trusted", need))
    command("health", health, ("--log", need))
    command("release", release)
    command("tidy", tidy)
    command("ideas", ideas)
    command("plan", plan, ("--answer", need))
    command("trial", trial, ("--usage", {"default": "usage"}))
    command("week", week, ("--usage", {"default": "usage"}))
    command("report", report, ("--answer", need))
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
