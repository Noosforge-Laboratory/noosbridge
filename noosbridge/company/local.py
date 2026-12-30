"""What an owner does on the own machine: make a company, try it, see what is missing, look at it, give it a task. Nothing is changed on GitHub, except by `task`."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import zlib
from dataclasses import replace
from importlib import resources
from pathlib import Path

from .. import InputError, __version__
from . import config, cycle, hub, judge, model, tools, turn, workflow

DRAFTS = "company-work/tasks"  # where an AI app leaves tasks for a person to read
TEMPLATES = {"docs": "keeps links, files, options and translations in the documents right", "record": "keeps facts from public pages, each with the words that prove it",
             "tasks": "does the tasks that you write in issues; you approve every change", "answers": "drafts answers to issues; each is sent only after your yes",
             "model": "trains a small model on your texts and publishes it only when it is better"}


def _git(root: Path, *args: str, check: bool = False) -> str:
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and done.returncode:
        raise InputError(done.stderr.strip()[-300:])
    return "" if done.returncode else done.stdout.strip()


def _gh(*args: str):
    """What GitHub says, or None when it does not say it to this account."""
    try:
        done = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode:
        return None
    try:
        return json.loads(done.stdout)
    except ValueError:
        return done.stdout


def repository(root: Path) -> str:
    """owner/name on GitHub, or nothing."""
    found = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", _git(root, "remote", "get-url", "origin"))
    return found[1] if found else ""


# --- new and sync ---

def _template(name: str) -> str:
    return resources.files(__package__).joinpath("templates", name).read_text("utf-8")


def _places(root: Path) -> list[str]:
    """The documents that a project has."""
    return [p.name for p in sorted(root.glob("README*.md"))] + [f"{n}/" for n in ("docs", "doc", "documentation") if (root / n).is_dir()]


def _sources(root: Path) -> list[str]:
    """The folders with files of the project, apart from hidden ones and the company itself."""
    names = {x.partition("/")[0] for x in _git(root, "ls-files").splitlines() if "/" in x}
    return [f"{n}/" for n in sorted(names) if config.PATH.fullmatch(n) and n not in ("company", "company-work")]


def _base(root: Path) -> str:
    """The branch that everybody gets, which is not always the one that is checked out now."""
    if remote := _git(root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD"):
        return remote.partition("/")[2]
    names = _git(root, "for-each-ref", "--format=%(refname:short)", "refs/heads").splitlines()
    return next((n for n in ("main", "master") if n in names), "") or _git(root, "symbolic-ref", "--short", "HEAD") or "main"


def new(args) -> int:
    root = Path(args.folder).resolve()
    if not root.is_dir():
        raise InputError(f"There is no folder {args.folder}.")
    if not _git(root, "rev-parse", "--git-dir"):
        raise InputError("A company lives in a Git repository. Run `git init` here first.")
    if Path(_git(root, "rev-parse", "--show-toplevel")).resolve() != root:
        raise InputError("Run this in the main folder of the repository.")
    file, repo, name = root / config.FILE, repository(root), args.template
    if name == "docs" and not _places(root):
        raise InputError("This project has no README.md and no docs folder yet, so there is nothing to keep right.")
    base = _base(root)
    places = {"docs": _places(root), "tasks": _sources(root) or ["src/"], "answers": [p for p in _places(root) if p.endswith("/")] or ["docs/"]}.get(name, [])
    minute = zlib.crc32(f"{repo or root.name}/{name}".encode()) % 50 + 5  # not all companies of the world in the same minute
    block = _template(f"{name}.yaml").format(places=" ".join(p.rstrip("/") for p in places), list=", ".join(places), minute=minute)
    if file.is_file():
        old = file.read_text("utf-8")
        if name in config.parse(old).work:
            raise InputError(f"{config.FILE} has a line `{name}` already.")
        text = old.rstrip() + "\n" + block
    else:
        head = _template("head.yaml").format(name=json.dumps(args.name or root.name, ensure_ascii=False), mission=json.dumps(args.mission or f"What {root.name} says and does stays right.", ensure_ascii=False),
                                             owner=args.owner or repo.partition("/")[0] or '""')
        text = head.replace("\nlimits:", f"\nbase: {base}\nlimits:", 1) if base != "main" else head
        text += block
    company = config.parse(text)  # before anything is written: when the old file ends with something else than `work`, this says so
    files = {config.FILE: text, **{f"company/roles/{name}-{r}.md": _template(f"{name}-{r}.md") for r in ("writer", "reviewer")}}
    if name == "record" and not list((root / "record").glob("*.yaml")):
        files["record/example.yaml"] = _template("record-example.yaml")
    if name == "model" and not (root / "model/model.yaml").exists():
        files |= {f"model/{x}": _template(f"model-{x}") for x in ("model.yaml", "recipe.yaml", "data.py")} | {"model/examples.csv": "text,label\n"}
    ignore = root / ".gitignore"
    ignored = ignore.read_text("utf-8") if ignore.is_file() else ""
    if "company-work/" not in ignored.split():
        files[".gitignore"] = ignored + ("\n" if ignored and not ignored.endswith("\n") else "") + "company-work/\n"
    for path, words in files.items():
        if path.startswith("company/roles/") and (root / path).exists():
            continue
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(words, "utf-8", newline="\n")
        print(f"wrote {path}")
    _sync(root, company, args.engine)
    first = "Put your own texts into model/examples.csv, with labels by people and not by an AI. Read model/model.yaml." if name == "model" else f"Read {config.FILE} and company/roles/. They are yours to change."
    print(f"\nNext:\n  1. {first}\n  2. noosbridge company try {name}     one day of work in a copy on this machine; nothing is published\n"
          "  3. noosbridge company check        what is still missing on GitHub, with the commands")
    return 0


def _sync(root: Path, company: config.Company, engine: str | None) -> None:
    step = engine or workflow.engine()
    if not re.fullmatch(r"[\w.-]+/[\w./-]+@[\w./-]+(  # \S+)?", step):
        raise InputError("--engine looks like owner/repository/step@version")
    old, wanted = 0, workflow.files(company, root, step)
    for name, text in wanted.items():
        path = root / name
        old += path.is_file() and path.read_text("utf-8") == text
        if not path.is_file() or path.read_text("utf-8") != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, "utf-8", newline="\n")
            print(f"wrote {name}")
    if old == len(wanted):
        print("The workflows are up to date.")
    for name in _strays(root, company):
        print(f"{name} belongs to no line of work any more. Delete it when you do not need it.")


def _strays(root: Path, company: config.Company) -> list[str]:
    known = workflow.files(company, root, "")
    return [n for f in sorted((root / ".github/workflows").glob("company-*.yml")) if (n := f.relative_to(root).as_posix()) not in known and f.read_text("utf-8", "replace").startswith("# Made by `noosbridge company sync`")]


def sync(args) -> int:
    root = Path(args.folder).resolve()
    _sync(root, config.load(root), args.engine)
    return 0


# --- try ---

def attempt(args) -> int:
    root = Path.cwd()
    company = config.load(root)
    line = _line(company, args.line)
    if line.tasks and not args.task and not args.look:
        raise InputError('This line works on tasks. Give one: --task "what has to be done"')
    # Only what Git keeps, and new files of the company and of the places where the line works. Another file here may hold a password that nobody meant to show to an AI.
    listed = _git(root, "ls-files", "-z").split("\0") + _git(root, "ls-files", "-o", "--exclude-standard", "-z", "--", "company", *line.may_change).split("\0")
    names = [n for n in dict.fromkeys(listed) if n and (root / n).is_file() and not (root / n).is_symlink()]
    if not names:
        raise InputError("Git keeps no files here yet. Run `git add` for the files of the project first.")
    if line.tools and not args.look:
        tools.offer(line)  # says now what is missing, and not after the first turn has begun
    with tempfile.TemporaryDirectory(prefix="company-", ignore_cleanup_errors=True) as tmp:
        copy, aside = Path(tmp, root.name or "project"), Path(tmp, "aside")
        for n in names:
            (copy / n).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / n, copy / n)
        for command in (("init", "-q", "-b", company.base), ("config", "core.autocrlf", "false"), ("add", "-A"), ("-c", "user.name=company", "-c", "user.email=company@localhost", "-c", "commit.gpgsign=false", "commit", "-qm", "copy")):
            _git(copy, *command, check=True)
        os.chdir(copy)
        try:
            return _attempt(company, line, copy, aside, root / "company-work/try" / line.name, args, repository(root))
        finally:
            os.chdir(root)


def _attempt(company: config.Company, line: config.Line, copy: Path, aside: Path, keep: Path, args, repo: str = "") -> int:
    work = cycle.WORK
    before = cycle.find(line, copy, work / "material")
    print(*[f"- {p}" for p in before], sep="\n")
    if not line.tasks:
        print(f"{len(before)} problem{'s' * (len(before) != 1)} found")
    if args.look or not (before or line.tasks):
        return 0
    chosen = ["the task"] if line.tasks else before[:line.problems]
    was = {"before": before, "chosen": chosen}
    work.mkdir(exist_ok=True)
    (work / "task.md").write_text(cycle.task(line, chosen, args.task or ""), "utf-8")
    aside.mkdir()

    def role(which: str) -> dict:
        shutil.move(copy / ".git", aside / "git")  # Git reads commands from there, so it is out of reach meanwhile
        try:
            return cycle.ask(line, which, aside, copy, aside / which, company.limits, local=True, repo=repo)
        finally:
            shutil.rmtree(copy / ".git", ignore_errors=True)
            shutil.move(aside / "git", copy / ".git")
    shutil.copytree(copy / "company", aside / "company")
    print(f"\nThe writer ({line.writer.model}) works. This uses your own Claude plan and can take some minutes.", flush=True)
    if not role("writer")["ran"]:
        print("The writer did not finish. Nothing was changed.")
        return 1
    out = aside / "writer"
    subprocess.run(["git", "add", "-A"], check=True)
    if (out / "calls.json").is_file():
        waiting = copy / tools.CALLS / f"{line.name}-0-0.json"
        waiting.parent.mkdir(exist_ok=True)
        shutil.copy2(out / "calls.json", waiting)
        subprocess.run(["git", "add", "-f", str(waiting)], check=True)
    subprocess.run(["git", "reset", "-q", "HEAD", "--", "company-work"], check=True)
    patch = subprocess.run(["git", "diff", "--cached", "--binary", "HEAD"], check=True, capture_output=True).stdout
    keep.mkdir(parents=True, exist_ok=True)
    (keep / "change.patch").write_bytes(patch)
    print("\n" + (out / "answer.md").read_text("utf-8").strip())
    if not patch.strip():
        print("\nThe writer changed nothing.")
        return 1
    files, modes = hub.staged()
    refuse, person = judge.judge(line, files, modes, cycle.known(work / "material"), company.limits)
    print("\n" + patch.decode("utf-8", "replace")[:12_000])
    if refuse:
        print("On GitHub this would be refused:\n" + "\n".join(f"- {x}" for x in refuse))
        return 1
    good, _, proof = cycle.verdict(line, was, cycle.find(line, copy, work / "material-after"), bool(calls := tools.of(line, files)))
    print(proof)
    if not good:
        print("\nOn GitHub this would not go on: the check does not find it better.")
        return 1
    (work / "proof.md").write_text(proof, "utf-8")
    (work / "change.patch").write_bytes(patch)
    print(f"\nThe reviewer ({line.reviewer.model}) reads it.", flush=True)
    review = role("reviewer")
    problems = json.loads((aside / "reviewer/answer.json").read_text("utf-8") or "null") if (aside / "reviewer/answer.json").is_file() else None
    for p in (problems or {}).get("problems", []):
        print(f"- {p['file']}: {p['input']} -> {p['goes_wrong']}")
    person += ([] if review["passed"] else ["the reviewer still sees a problem" if review["ran"] else "there is no review"]) + (["no program can prove that a task is done"] if line.tasks else [])
    print("\nOn GitHub this would " + ("wait for a person, because:\n" + "\n".join(f"- {x}" for x in dict.fromkeys(person)) if person else "go live by itself."))
    if calls:
        print(f"\nAfter a yes these calls would be made. Here nothing was called:\n{tools.tell(calls)}")
    print(f"\nThe change is in {keep.relative_to(keep.parents[2]).as_posix()}/change.patch. To use it: git apply company-work/try/{line.name}/change.patch")
    return 0


def _line(company: config.Company, name: str | None) -> config.Line:
    if name is None and len(company.work) == 1:
        return next(iter(company.work.values()))
    if name not in company.work:
        raise InputError(f"Which line of work? There is {', '.join(company.work)}.")
    return company.work[name]


# --- check ---

def check(args) -> int:
    """Everything that a company needs, looked at only. Every gap comes with the command that closes it."""
    root = Path(args.folder).resolve()
    company = config.load(root)
    gaps: list[tuple[str, str]] = []

    def need(good, text: str, fix: str) -> bool:
        print(("ok       " if good else "missing  ") + text)
        if not good:
            gaps.append((text, fix))
        return bool(good)
    print(f"{company.name}: {', '.join(company.work)}\n")
    step, versions = f"{workflow.HOME}/step@x", set()
    for name, wanted in workflow.files(company, root, step).items():
        text = (root / name).read_text("utf-8") if (root / name).is_file() else ""
        versions.add(workflow.used(text))
        need(workflow.same(text, wanted), f"{name} fits to {config.FILE}", "noosbridge company sync")
    for line in company.work.values():
        for name, why in ((line.tests, "tests"), *((w, "after_merge") for w in line.after_merge)):
            if name:
                file = root / ".github/workflows" / name
                need(file.is_file() and "workflow_dispatch" in file.read_text("utf-8", "replace"), f"{name} ({why}) can be started by hand", f"Add `workflow_dispatch:` under `on:` in .github/workflows/{name}")
        for place in line.may_change:
            need((root / place).exists(), f"{place} is there, for the line {line.name}", f"Create {place}, or take it out of may_change in {config.FILE}")
        for service in line.tools:
            if service.token and not os.environ.get(service.token):
                print(f"         {service.name} was not asked, because {service.token} is not on this machine")
                continue
            try:
                tools.offer(replace(line, tools=(service,)))
                need(True, f"{service.name} has the tools of the line {line.name}", "")
            except InputError as e:
                need(False, f"{service.name} has the tools of the line {line.name}", str(e))
    if own := {v for v in versions if v}:
        print(f"         the workflows run NoosBridge {', '.join(sorted(own))}" + ("" if own == {f"v{__version__}"} else f"; `noosbridge company sync` moves them to v{__version__}"))
    for name in _strays(root, company):
        need(False, f"{name} belongs to a line of work", f"git rm {name}")
    repo = repository(root)
    if not need(repo, "the project is on GitHub", "gh repo create --source . --push"):
        return _end(gaps)
    info = _gh("api", f"repos/{repo}")
    if not need(isinstance(info, dict), "this machine can ask GitHub", "gh auth login"):
        return _end(gaps)
    paths = [config.FILE, *workflow.files(company, root, step)]
    here = {p: (root / p).read_text("utf-8").replace("\r", "") if (root / p).is_file() else "" for p in paths}
    need(all(_gh_file(repo, p, company.base) == text for p, text in here.items()), f"the branch {company.base} on GitHub has the same files", f"git add company .github .gitignore && git commit -m \"Add the company\" && git push origin {company.base}")
    need(info["default_branch"] == company.base, f"{company.base} is the default branch, where GitHub looks for schedules", f"Write base: {info['default_branch']} in {config.FILE}, then noosbridge company sync")
    need(info.get("allow_squash_merge") is not False, "changes can be merged as one commit", f"gh repo edit {repo} --enable-squash-merge")
    rights = _gh("api", f"repos/{repo}/actions/permissions/workflow") or {}
    need(rights.get("can_approve_pull_request_reviews"), "workflows may open pull requests",
         f"gh api -X PUT repos/{repo}/actions/permissions/workflow -f default_workflow_permissions={rights.get('default_workflow_permissions', 'read')} -F can_approve_pull_request_reviews=true\n"
         "      (when the organization forbids it, its owner allows it first under Settings > Actions > General)")
    def stored(environment: str) -> set[str]:
        return {s["name"] for where in ("/actions", f"/environments/{environment}") for s in (_gh("api", f"repos/{repo}{where}/secrets") or {}).get("secrets", [])}
    # In a private repository an environment keeps secrets only on paid plans, so there the secret belongs to the repository.
    where = "" if info.get("private") else " --env company"
    fix = ("claude setup-token      (in another terminal; it prints a token of your Claude plan)\n      " + (f"gh api -X PUT repos/{repo}/environments/company --silent\n      " if where else "")
           + f"gh secret set {turn.TOKEN}{where} --repo {repo}")
    secrets = stored("company")
    need(turn.TOKEN in secrets, "the AI roles have a token of your Claude plan", fix)
    services = [s for x in company.work.values() for s in x.tools if s.token and s.token != "GITHUB_TOKEN"]
    for s in services:
        need(s.token in secrets, f"the AI roles can ask {s.name}", f"gh secret set {s.token}{where} --repo {repo}      (for {s.name}: one that can only read)")
    if later := [s for s in services if s.propose]:
        after = "" if info.get("private") else " --env company-tools"
        kept = stored("company-tools") if after else secrets
        for s in later:
            need(s.token in kept, f"calls to {s.name} can be made after your yes", (f"gh api -X PUT repos/{repo}/environments/company-tools --silent\n      " if after else "")
                 + f"gh secret set {s.token}{after} --repo {repo}      (for {s.name}: one that may do what the line proposes, and nothing else)")
    for line in (x for x in company.work.values() if x.model):
        try:
            plan = model.load(root / line.model)
        except InputError as e:
            need(False, f"the model of the line {line.name} is described", str(e))
            continue
        if plan.hub:
            after = "" if info.get("private") else " --env company-tools"
            need("HF_TOKEN" in (stored("company-tools") if after else secrets), f"the model of the line {line.name} can go to Hugging Face", (f"gh api -X PUT repos/{repo}/environments/company-tools --silent\n      " if after else "")
                 + f"gh secret set HF_TOKEN{after} --repo {repo}      (from https://huggingface.co/settings/tokens: one that may write to {plan.hub}, and nothing else)")
        else:
            print(f"         the model of the line {line.name} is trained and measured, but not published: hub in {line.model}{model.FILE} is empty")
    variables = {v["name"]: v["value"] for v in (_gh("api", f"repos/{repo}/actions/variables") or {}).get("variables", [])}
    need(variables.get("COMPANY") == "on", "the company is switched on", f"gh variable set COMPANY --body on --repo {repo}      (do this last; `--body off` stops everything)")
    last = (_gh("run", "list", "--repo", repo, "--limit", "1", "--json", "databaseId,conclusion") or [{}])[0]
    if last.get("conclusion") == "failure" and any("payments have failed" in (n.get("message") or "") for j in (_gh("api", f"repos/{repo}/actions/runs/{last['databaseId']}/jobs") or {}).get("jobs", [])[:1]
                                                   for n in _gh("api", f"repos/{repo}/check-runs/{j['id']}/annotations") or []):
        need(False, "GitHub starts the jobs of this repository", "GitHub did not start the last run: a payment failed or the spending limit is reached. See Settings > Billing. Public repositories run for free")
    return _end(gaps)


def _gh_file(repo: str, path: str, ref: str) -> str:
    return str(_gh("api", "-H", "Accept: application/vnd.github.raw+json", f"repos/{repo}/contents/{path}?ref={ref}") or "").replace("\r", "")


def _end(gaps: list[tuple[str, str]]) -> int:
    if not gaps:
        print("\nThe company can work.")
        return 0
    print("\nTo do, in this order. This command changed nothing.")
    for number, fix in enumerate(dict.fromkeys(f for _, f in gaps), 1):
        print(f"  {number}. {fix}")
    return 1


# --- status and task ---

def status(root: Path) -> dict:
    """What a company does now, as far as this account may see it."""
    company, repo = config.load(root), repository(root)
    lines = {x.branch for x in company.work.values()}
    out = {"name": company.name, "mission": company.mission, "repository": repo, "on": None, "lines": []}
    variables = _gh("api", f"repos/{repo}/actions/variables") if repo else None
    if variables is not None:
        known = {v["name"]: v["value"] for v in variables["variables"]}
        out |= {"on": known.get("COMPANY") == "on", "until": known.get("COMPANY_UNTIL", "")}
    changes = (_gh("pr", "list", "--repo", repo, "--state", "all", "--limit", "200", "--json", "number,title,url,headRefName,state,labels,isCrossRepository,mergedAt") if repo else None) or []
    issues = (_gh("issue", "list", "--repo", repo, "--state", "open", "--label", hub.STUCK, "--json", "number,title,url") if repo else None) or []
    for line in company.work.values():
        runs = (_gh("run", "list", "--repo", repo, "--workflow", workflow.path(line).rpartition("/")[2], "--limit", "1", "--json", "status,conclusion,createdAt,url") if repo else None) or []
        mine = [p for p in changes if p["headRefName"] == line.branch and not p["isCrossRepository"]]
        out["lines"].append({
            "name": line.name, "check": line.check, "may_change": list(line.may_change), "alone": line.alone, "tools": {s.name: {"reads": list(s.read), "waits_for_you": list(s.propose)} for s in line.tools}, "schedule_utc": line.schedule, "last_run": runs[0] if runs else None,
            "waiting": [{k: p[k] for k in ("number", "title", "url")} for p in mine if p["state"] == "OPEN"],
            "merged": sum(p["state"] == "MERGED" for p in mine), "closed_by_a_person": sum(p["state"] == "CLOSED" for p in mine),
            "stuck": next((i["url"] for i in issues if i["title"] == f"Stuck: {line.name}"), None)})
    if any(s.propose for x in company.work.values() for s in x.tools):
        runs = (_gh("run", "list", "--repo", repo, "--workflow", workflow.AFTER.rpartition("/")[2], "--limit", "1", "--json", "status,conclusion,createdAt,url") if repo else None) or []
        out["last_calls"] = runs[0] if runs else None
    # Changes of other roles in the same project, such as those of a company that brings an engine of its own.
    out["others"] = [{k: p[k] for k in ("number", "title", "url")} for p in changes if p["state"] == "OPEN" and not p["isCrossRepository"] and p["headRefName"].startswith("company/") and p["headRefName"] not in lines]
    return out


def show(args) -> int:
    data = status(Path(args.folder).resolve())
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    print(f"{data['name']}: {'GitHub does not say whether it is on' if data['on'] is None else 'on' if data['on'] else 'off'}" + (f", until {data['until']}" if data.get("until") else ""))
    for p in data["others"]:
        print(f"  open: {p['title']}  {p['url']}")
    if last := data.get("last_calls"):
        print(f"  last calls to other services: {last['createdAt'][:16].replace('T', ' ')} {last['conclusion'] or last['status']}  {last['url']}")
    for x in data["lines"]:
        last = x["last_run"]
        print(f"\n{x['name']}  ({'may go live alone' if x['alone'] else 'waits for you'}, {x['schedule_utc']} UTC)\n  last run: " + (f"{last['createdAt'][:16].replace('T', ' ')} {last['conclusion'] or last['status']}  {last['url']}" if last else "none"))
        print(f"  merged {x['merged']}, closed by a person {x['closed_by_a_person']}")
        for p in x["waiting"]:
            print(f"  open: {p['title']}  {p['url']}")
        if x["stuck"]:
            print(f"  could not solve: {x['stuck']}")
    return 0


def _yes(question: str) -> bool:
    try:
        return input(question).strip().lower() in ("y", "yes")
    except EOFError:  # nobody is there to answer
        print()
        return False


def give(args) -> int:
    """Open an issue as a task, after a person has seen it and said yes."""
    root = Path.cwd()
    company, repo = config.load(root), repository(root)
    line = next((x for x in company.work.values() if x.tasks and args.line in (None, x.name)), None)
    if not line:
        raise InputError("No line here works on tasks. `noosbridge company new tasks` adds one.")
    if not repo:
        raise InputError("This project is not on GitHub yet.")
    title, _, text = Path(args.file).read_text("utf-8").strip().partition("\n")
    title = title.lstrip("# ").strip()
    if not title:
        raise InputError(f"{args.file} is empty. The first line is the title of the task.")
    print(f"{title}\n{text.rstrip()}\n\nThis becomes a public issue if {repo} is public. The line `{line.name}` works on it on its next day.")
    if not args.yes and not _yes(f"Open it in {repo}? [y/N] "):
        print("Nothing was opened.")
        return 1
    hub.run("gh", "label", "create", cycle.label(line), "--force", "--repo", repo, "--description", "Work for the company")
    print(hub.run("gh", "issue", "create", "--repo", repo, "--title", title, "--body", text.strip() or title, "--label", cycle.label(line)).strip())
    return 0
