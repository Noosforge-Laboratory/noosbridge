"""noosbridge company: make, try, check and watch a company of AI roles."""
import argparse
from pathlib import Path

from . import config, cycle, docs, hub, local, model, panel, record, tools


def register(commands) -> None:
    p = commands.add_parser("company", help="a company of AI roles that keeps a project right", description="A company of AI roles for a Git repository. A check says what is wrong, one role makes it better, "
                            "another one doubts it, and fixed rules decide what waits for you. It runs on GitHub Actions with your own Claude plan.")
    sub = p.add_subparsers(dest="company", required=True, metavar="COMMAND")

    def own(func):
        """The control panel lists the companies that were worked with on this machine."""
        def call(args) -> int:
            code = func(args)
            root = Path(getattr(args, "folder", ".")).resolve()
            if (root / config.FILE).is_file():
                panel.remember(root)
            return code
        return call

    def add(name: str, text: str, func, folder: bool = False):
        c = sub.add_parser(name, help=text, description=text[0].upper() + text[1:] + ".")
        c.set_defaults(func=func, lang="en")
        if folder:
            c.add_argument("folder", nargs="?", default=".", help="the repository (default: here)")
        return c
    c = add("new", "make a company, or add a line of work to it", own(local.new))
    c.add_argument("template", choices=local.TEMPLATES, help="; ".join(f"{k}: {v}" for k, v in local.TEMPLATES.items()))
    c.add_argument("folder", nargs="?", default=".", help="the repository (default: here)")
    c.add_argument("--name", help="name of the company (default: name of the folder)")
    c.add_argument("--mission", help="what it is for, in one sentence")
    c.add_argument("--owner", help="your account on GitHub")
    c.add_argument("--engine", metavar="OWNER/REPO/step@REF", help="another version of the engine")
    add("sync", "write the workflows again after a change of company.yaml", local.sync, True).add_argument("--engine", metavar="OWNER/REPO/step@REF", help="another version of the engine")
    c = add("try", "one day of work in a copy on this machine, with your own Claude plan; nothing is published", own(local.attempt))
    c.add_argument("line", nargs="?", help="a line of work from company.yaml")
    c.add_argument("--look", action="store_true", help="only run the check, without any AI")
    c.add_argument("--task", metavar="TEXT", help="what to do, for a line that works on tasks")
    add("check", "say what is missing before the company can work, with the commands; changes nothing", own(local.check), True)
    add("status", "what the company does now", own(local.show), True).add_argument("--json", action="store_true")
    c = add("task", "show a task from a file and, after your yes, give it to the company as an issue", local.give)
    c.add_argument("file", help="the first line is the title")
    c.add_argument("--line", help="a line of work with tasks: true")
    c.add_argument("--yes", action="store_true", help="do not ask")
    c = add("docs", "a check for documents: links, files, options and translations", docs.run)
    c.add_argument("places", nargs="*", help="files and folders (default: all documents here)")
    c.add_argument("--root", default=".", help=argparse.SUPPRESS)
    c.add_argument("--commands", nargs="*", metavar="NAME", help="programs of this project, whose options have to be in the code")
    c.add_argument("--offline", action="store_true", help="do not open links to the web")
    c = add("record", "a check for a record of facts: every quote is on its page, and no line of the pages is forgotten", record.run)
    c.add_argument("folder", help="a folder with .yaml files")
    c.add_argument("--offline", action="store_true", help="only look at the form of the files")
    model.register(add)
    c = add("step", "used by the workflows", step)
    c.add_argument("do", choices=("look", "take", "ask", "tools", "prove", "publish", "call", "train", "put"))
    c.add_argument("line")
    for name in ("role", "root", "folder", "out", "patch", "in", "patch-sha", "state-sha", "good", "solved", "passed", "before", "made"):
        c.add_argument(f"--{name}", default="", dest=name.replace("-", "_") if name != "in" else "inside")


def step(args) -> int:
    root = Path(args.root or ".")
    company = config.load(root)
    if args.do == "call":
        tools.carry_out(company, args.before)
        return 0
    line = local._line(company, args.line)
    if args.do == "look":
        cycle.look(company, line)
    elif args.do == "take":
        cycle.take(Path(args.patch), args.patch_sha)
    elif args.do == "ask":
        hub.output(**cycle.ask(line, {"write": "writer", "review": "reviewer"}[args.role], root, Path(args.folder), Path(args.out), company.limits))
    elif args.do == "train":
        out = Path(args.out)
        plan, scores = model.make(root / line.model, root, out, Path(args.folder))
        print(model.table(scores))
        hub.output(made=cycle.digest(out))
    elif args.do == "put":
        if cycle.digest(Path(args.inside)) != args.made:
            raise SystemExit("refused: this is not the model that was trained and measured")
        model.publish(model.load(root / line.model), Path(args.inside), token=tools.given("HF_TOKEN"))
    elif args.do == "tools":
        tools.serve(line, Path(args.out))
    elif args.do == "prove":
        cycle.prove(company, line, Path(args.patch), args.patch_sha, args.state_sha)
    else:
        cycle.publish(company, line, Path(args.inside), args.patch_sha, args.state_sha, args.good == "true", args.solved.split(), args.passed == "true")
    return 0
