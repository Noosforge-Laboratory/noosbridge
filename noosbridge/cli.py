"""The noosbridge command. Each subcommand is a module with register(subparsers).

`noosbridge`, `noosbridge DIR` and `noosbridge --json` all mean `noosbridge sunsets ...`.
"""
import argparse
import difflib
import os
import sys

from . import InputError, __version__, check, mcp_server, openapi, scan, server, sunsets, watch
from .company import cli as company

COMMANDS = (check, watch, openapi, scan, server, mcp_server, company)
HELP = {
    "sunsets": "what `noosbridge` does without a command",
    "check": "compare a notice from a provider with a list of customers",
    "watch": "read the pages where providers announce changes",
    "openapi": "compare two OpenAPI files, list what breaks the callers",
    "scan": "find the calls to API providers in source code",
    "serve": "open the web interface, on this machine only",
    "mcp": "let an AI app on this machine use NoosBridge",
    "company": "a company of AI roles that keeps a project right",
}
EXAMPLES = """
examples:
  noosbridge                     the current folder
  noosbridge ../shop --json      another folder, as JSON
  noosbridge --fail-within 30    for CI: exit 1 when something stops within 30 days
  noosbridge --list              every stop date in the record
"""


def _help() -> str:
    parser = argparse.ArgumentParser(prog="noosbridge", **sunsets.parser_settings("en"))
    sunsets.add_arguments(parser, "en")
    parser.add_argument("--version", action="store_true", help="show the version")
    commands = "\n".join(f"  {name:<9} {text}" for name, text in HELP.items())
    return (f"{parser.format_help()}{EXAMPLES}\ncommands (noosbridge COMMAND --help):\n{commands}\n\n"
            "All commands except sunsets and company speak Vietnamese for now.\n")


def _route(argv: list[str]) -> list[str]:
    """Add the command when it is left out."""
    if not argv or (argv[0].startswith("-") and argv[0] != "--version"):
        return ["sunsets", *argv]
    word = argv[0]
    if word in HELP or word == "--version":
        return argv
    if os.path.isdir(word):
        return ["sunsets", *argv]
    near = difflib.get_close_matches(word, HELP, 1)
    raise InputError(f'"{word}" is neither a command nor a folder.' + (f" Did you mean {near[0]}?" if near else "")
                     + f"\nCommands: {', '.join(HELP)}.\nTo look at a project, give its folder: noosbridge path/to/project")


def _run(argv: list[str]) -> int:
    if argv and argv[0] in ("-h", "--help"):
        print(_help(), end="")
        return 0
    english = True  # until a command that speaks Vietnamese is chosen
    try:
        argv = _route(argv)
        parser = argparse.ArgumentParser(prog="noosbridge")
        parser.add_argument("--version", action="version", version=f"noosbridge {__version__}")
        commands = parser.add_subparsers(dest="command", required=True)
        sunsets.register(commands, sunsets.language(argv))
        for module in COMMANDS:
            module.register(commands)
        args = parser.parse_args(argv)
        english = getattr(args, "lang", "vi") == "en"
        return args.func(args) or 0
    except InputError as e:
        print(("Error: " if english else "Lỗi: ") + "\n".join(map(openapi.clean, str(e).split("\n"))), file=sys.stderr)
        return 2


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # a Windows console cannot print Vietnamese by default
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        code = _run(sys.argv[1:] if argv is None else argv)
        sys.stdout.flush()
        return code
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:  # for example `noosbridge --list | head`
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 141
