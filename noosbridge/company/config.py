"""company/company.yaml: what a company does, who works in it, and where it stops by itself."""
import re
import shlex
from dataclasses import dataclass, field, fields
from pathlib import Path

import yaml

from .. import InputError

FILE = "company/company.yaml"
LIMITS = {"leave_week": 0.75, "leave_now": 0.80, "files": 10, "lines": 300, "removed": 60, "waiting_days": 30}
MODEL = re.compile(r"[a-z][a-z0-9.\[\]-]{1,60}")
PATH = re.compile(r"(?:[\w][\w.-]*/)*[\w][\w.-]*/?")  # no leading dot or dash, no way up
CRON = re.compile(r"[\d*/,-]+(?: [\d*/,-]+){4}")


@dataclass(frozen=True)
class Role:
    model: str
    turns: int = 60
    usd: float = 3.0  # list price at which a turn is cut off; on a subscription nothing is billed


@dataclass(frozen=True)
class Service:
    """Another service whose tools a line of work may use, through MCP."""
    name: str
    server: str
    token: str = ""                         # name of a secret. GITHUB_TOKEN is the one that every workflow has
    read: tuple[str, ...] = ()              # tools that answer at once. The service has to promise that they only read
    propose: tuple[str, ...] = ()           # tools that change or send something. A call waits until a person has merged it


@dataclass(frozen=True)
class Line:
    """One line of work: a command that says what is wrong, and two roles that make it say less."""
    name: str
    may_change: tuple[str, ...]             # files, and folders that end with /
    writer: Role
    reviewer: Role
    check: str = ""                         # exit 0: nothing is wrong. exit 1: every line it prints is one problem. Anything else: the check is broken
    tasks: bool = False                     # true: the work is what people of this repository wrote in issues with the label `company: NAME`
    schedule: str = "13 22 * * *"           # cron, UTC
    alone: bool = False                     # true: words and data go live without a person when check, reviewer and rules agree. Code never does
    problems: int = 10                      # given to the writer in one go
    tests: str = ""                         # a workflow that also has to pass on the change, such as tests.yml
    after_merge: tuple[str, ...] = ()       # workflows to start after a merge: GitHub starts none by itself after a merge by a workflow
    tools: tuple[Service, ...] = ()
    model: str = ""                         # a folder with model.yaml. The line then trains a model, and a merge publishes it when it is better

    @property
    def branch(self) -> str:
        return f"company/{self.name}"


@dataclass(frozen=True)
class Company:
    name: str
    mission: str = ""
    owner: str = ""
    base: str = "main"
    limits: dict = field(default_factory=dict)
    work: dict[str, Line] = field(default_factory=dict)


def _fail(text: str):
    raise InputError(f"{FILE}: {text}")


def _known(data, cls, where: str, skip: tuple[str, ...] = ()) -> dict:
    if not isinstance(data, dict):
        _fail(f"{where} has to be a list of names and values")
    names = [f.name for f in fields(cls) if f.name not in skip]
    if strange := [str(k) for k in data if k not in names]:
        _fail(f"{where} does not know {', '.join(strange)}. It knows {', '.join(names)}")
    return data


def _role(data, where: str) -> Role:
    data = _known(data, Role, where)
    if not isinstance(data.get("model"), str) or not MODEL.fullmatch(data["model"]):
        _fail(f"{where} needs a model, such as sonnet")
    for key, most in (("turns", 300), ("usd", 50)):
        if key in data and (isinstance(data[key], bool) or not isinstance(data[key], (int, float)) or not 0 < data[key] <= most):
            _fail(f"{where}: {key} has to be a number up to {most}")
    return Role(**data)


def _service(name, data, where: str) -> Service:
    where = f"{where}: tools: {name}"
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9]{0,19}", name):
        _fail(f"{where}: a name has small letters and digits")
    data = _known(data, Service, where, ("name",))
    if not isinstance(data.get("server"), str) or not re.fullmatch(r"https://[\w-]+(?:\.[\w-]+)+(?::\d+)?(?:/[\w./~-]*)?", data["server"]):
        _fail(f"{where} needs a server, the https address of an MCP server without anything secret in it")
    if not isinstance(data.get("token", ""), str) or data.get("token") and not re.fullmatch(r"(?!CLAUDE|ANTHROPIC|ACTIONS_|RUNNER_)[A-Z][A-Z0-9_]{2,60}", data["token"]):
        _fail(f"{where}: token is the name of a secret, such as HF_TOKEN, and never the one of your Claude plan")
    lists = {key: data.get(key) or [] for key in ("read", "propose")}
    for key, value in lists.items():
        if not isinstance(value, list) or not all(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", x) for x in value) or len(set(value)) != len(value):
            _fail(f"{where}: {key} is a list of names of tools")
        if long := [x for x in value if len(name) + len(x) > 48]:
            _fail(f"{where}: {long[0]} is too long a name for an AI role")
    if not lists["read"] + lists["propose"] or set(lists["read"]) & set(lists["propose"]):
        _fail(f"{where} names every tool once, under read or under propose")
    return Service(name, **{**data, "token": data.get("token") or "", **{k: tuple(v) for k, v in lists.items()}})


def _meet(place: str, folder: str) -> bool:
    """Is a place inside of a folder, or the folder inside of the place?"""
    return place.startswith(folder) or folder.startswith(place if place.endswith("/") else place + "/")


def _line(name, data) -> Line:
    where = f"work: {name}"
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,30}", name) or name in ("calls", "models"):
        _fail(f"{where}: a name has small letters, digits and dashes, and is not `calls` or `models`")
    data = _known(data, Line, where, ("name",))
    if data.get("model"):
        if not isinstance(data["model"], str) or not PATH.fullmatch(data["model"]) or not data["model"].endswith("/") or data["model"].startswith("company"):
            _fail(f"{where}: model is a folder of the project, such as model/")
        recipe = f"{data['model']}recipe.yaml"
        data = {"check": f"noosbridge company model check {data['model']}", "may_change": [recipe], "schedule": "23 20 * * 6", **data}
        if any(isinstance(x, str) and x != recipe and _meet(x, data["model"]) for x in data["may_change"] or []):
            _fail(f"{where}: in {data['model']} a role may only change recipe.yaml, how the model learns. What it learns from and what it is measured by belongs to people")
    for key in ("may_change", "writer", "reviewer"):
        if not data.get(key):
            _fail(f"{where} needs {key}")
    if not data.get("check") and data.get("tasks") is not True:
        _fail(f"{where} needs a check, a command that says what is wrong. Without one it can only do tasks: true")
    if data.get("tasks") and data.get("alone"):
        _fail(f"{where}: no program can prove that a task is done, so alone does not go together with tasks")
    lists = {key: data.get(key, []) for key in ("may_change", "after_merge")}
    for key, value in lists.items():
        if not isinstance(value, list) or not all(isinstance(x, str) and PATH.fullmatch(x) for x in value):
            _fail(f"{where}: {key} is a list of names inside the project, without dots at the start")
    if bad := [x for x in lists["may_change"] if x.partition("/")[0] in ("company", "company-work")]:
        _fail(f"{where}: no role may change {bad[0]}")
    for key, kind in (("check", str), ("schedule", str), ("tests", str), ("tasks", bool), ("alone", bool), ("problems", int)):
        if key in data and type(data[key]) is not kind:
            _fail(f"{where}: {key} has the wrong type")
    try:
        shlex.split(data.get("check", ""))
    except ValueError:
        _fail(f"{where}: check is not a command")
    if not CRON.fullmatch(data.get("schedule", Line.schedule)):
        _fail(f'{where}: schedule needs five parts, such as "13 22 * * *"')
    if data.get("tests") and not re.fullmatch(r"[\w.-]+\.ya?ml", data["tests"]) or not all(re.fullmatch(r"[\w.-]+\.ya?ml", x) for x in lists["after_merge"]):
        _fail(f"{where}: tests and after_merge name workflows, such as tests.yml")
    if not 1 <= data.get("problems", 1) <= 100:
        _fail(f"{where}: problems is a number from 1 to 100")
    services = data.get("tools") or {}
    if not isinstance(services, dict):
        _fail(f"{where}: tools is a list of services by name")
    return Line(name, **{**data, **{k: tuple(v) for k, v in lists.items()}, "tools": tuple(_service(k, v, where) for k, v in services.items()), "writer": _role(data["writer"], f"{where}: writer"), "reviewer": _role(data["reviewer"], f"{where}: reviewer")})


def parse(text: str) -> Company:
    try:
        data = yaml.safe_load(text)
    except (yaml.YAMLError, RecursionError, ValueError) as e:
        _fail(f"not readable as YAML: {e}")
    data = _known(data, Company, "the file")
    for key in ("name", "mission", "owner", "base"):
        if not isinstance(data.get(key, ""), str):
            _fail(f"{key} has to be text")
    if not data.get("name"):
        _fail("it needs a name")
    if data.get("owner") and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", data["owner"]):
        _fail("owner is the name of a GitHub account")
    if not re.fullmatch(r"[\w][\w./-]*", data.get("base", "main")) or ".." in data.get("base", "main"):
        _fail("base is the name of a branch")
    limits = data.get("limits") or {}
    if not isinstance(limits, dict) or not limits.keys() <= LIMITS.keys():
        _fail(f"limits knows {', '.join(LIMITS)}")
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 for v in limits.values()):
        _fail("limits are numbers")
    work = data.get("work")
    if not isinstance(work, dict) or not work:
        _fail("it needs at least one line of work")
    lines = {k: _line(k, v) for k, v in work.items()}
    for x in lines.values():
        for m in (y.model for y in lines.values() if y.model and y is not x):
            if x.alone and any(_meet(place, m) for place in x.may_change):
                _fail(f"work: {x.name}: a line that changes files in {m} without a person could change what the model is measured by")
    return Company(**{**data, "limits": {**LIMITS, **limits}, "work": lines})


def load(root: Path = Path(".")) -> Company:
    path = root / FILE
    if not path.is_file():
        raise InputError(f"There is no {FILE} here. `noosbridge company new` makes one.")
    return parse(path.read_text("utf-8"))
