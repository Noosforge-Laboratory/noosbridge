"""Lệnh noosbridge. Mỗi lệnh con là một module có hàm register(subparsers)."""
import argparse
import os
import sys

from . import InputError, __version__, check, mcp_server, openapi, scan, server, watch

COMMANDS = (check, watch, openapi, scan, server, mcp_server)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # cửa sổ lệnh Windows mặc định không in được tiếng Việt
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="noosbridge", description="Chỉ ra khách hàng nào bị ảnh hưởng khi đối tác đổi API.")
    parser.add_argument("--version", action="version", version=f"noosbridge {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    for module in COMMANDS:
        module.register(commands)
    args = parser.parse_args(argv)
    try:
        code = args.func(args) or 0
        sys.stdout.flush()
        return code
    except InputError as e:
        print("Lỗi: " + "\n".join(map(openapi.clean, str(e).split("\n"))), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:  # ví dụ `noosbridge scan ... | head`
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 141
