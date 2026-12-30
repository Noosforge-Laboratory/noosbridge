"""One turn of an AI role. It reads and edits files in one folder, and nothing else: no shell, no web, no GitHub."""
import datetime as dt
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from .hub import plain

TOKEN = "CLAUDE_CODE_OAUTH_TOKEN"
_TEXT = {"type": "string"}
REVIEW = {"type": "object", "required": ["verdict", "problems"], "additionalProperties": False, "properties": {
    "verdict": {"enum": ["pass", "fix"]},
    "problems": {"type": "array", "items": {"type": "object", "required": ["file", "input", "goes_wrong"], "additionalProperties": False,
                                            "properties": {"file": _TEXT, "input": _TEXT, "goes_wrong": _TEXT}}}}}


def claude(folder: str | Path, prompt: str, *flags: str, seconds: int = 1500) -> dict:
    """The events that matter of one run: the result, and how much of the plan is used."""
    program = shutil.which("claude")
    if not program:
        raise SystemExit("Claude Code is not installed here. See https://code.claude.com/docs/en/setup")
    done = subprocess.run([program, "-p", prompt, *flags, "--restricted", "--strict-mcp-config", "--no-session-persistence", "--output-format", "stream-json", "--verbose"],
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


def turn(name: str, role: dict, text: str, prompt: str, folder: str | Path, out: Path, limits: dict, schema: dict | None = None, local: bool = False, tools=None) -> dict:
    """role: model, turns, usd and write. tools: gives the flags for tools of other services, and is asked only when the role really starts. Leaves answer.md, answer.json (with a schema) and usage.json in `out`.
    Gives ran (it worked and finished), rested (it did not start), spent (it used up its turns or its money before the end) and passed (a reviewer found nothing)."""
    out.mkdir(parents=True, exist_ok=True)
    rest = {"ran": False, "rested": True, "spent": False, "passed": False}
    if not os.environ.get(TOKEN) and not local:
        print(f"::notice::The secret {TOKEN} is missing, so the AI roles cannot work.")
        return rest
    used = claude(folder, "Say ok.", "--tools", "", "--model", "haiku", "--max-turns", "1", seconds=120).get("used") or {}
    if (used.get("seven_day") or 0) >= limits["leave_week"] or (used.get("five_hour") or 0) >= limits["leave_now"]:
        print(f"::notice::The company rests: {used} of the plan is used, and the rest belongs to its owner.")
        return rest
    write = role.get("write", False)
    flags = ["--tools", "Read,Glob,Grep" + (",Edit,Write" if write else ""), "--permission-mode", "acceptEdits" if write else "dontAsk",
             "--settings", json.dumps({"permissions": {"deny": ["Read(//proc/**)", "Read(//sys/**)"], "blockReadsOutsideWorkingDirectories": True}}),
             "--append-system-prompt", text, "--model", role["model"], "--effort", "high", "--max-turns", str(role["turns"]), "--max-budget-usd", str(role["usd"])]
    if schema:
        flags += ["--json-schema", json.dumps(schema)]
    if tools:
        flags += tools()
    started = time.time()
    found = claude(folder, prompt, *flags)
    result = found["result"]
    good = result.get("subtype") == "success" and not result.get("is_error")
    (out / "answer.md").write_text(str(result.get("result") or ""), "utf-8")
    if schema:
        (out / "answer.json").write_text(json.dumps(result.get("structured_output")), "utf-8")
    usage = {"role": name, "day": dt.date.today().isoformat(), "minutes": round((time.time() - started) / 60, 1), "turns": result.get("num_turns"),
             "list_price_usd": round(result.get("total_cost_usd") or 0, 2), "used_after": found.get("used"), "ended": result.get("subtype")}
    (out / "usage.json").write_text(json.dumps(usage), "utf-8")
    print(json.dumps(usage))
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as f:
            f.write(f"### {name}\n\n{plain((out / 'answer.md').read_text('utf-8'))}\n\n{plain(json.dumps(usage))}\n")
    return {"ran": good, "rested": False, "spent": str(result.get("subtype")).startswith("error_max"), "passed": bool(good and schema) and (result.get("structured_output") or {}).get("verdict") == "pass"}
