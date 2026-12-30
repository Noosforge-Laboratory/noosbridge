"""The workflow of a line of work, made from company.yaml. It belongs to the project that uses it, so that its owner can read what runs."""
import re
import subprocess
from pathlib import Path

from .. import __version__
from .config import Company, Line
from .tools import CALLS

HOME = "Noosforge-Laboratory/noosbridge"
SETUP = ".github/actions/company-setup"
CHECKOUT = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1  # v7.0.1"
STEP = re.compile(r"^(\s*(?:- )?uses: )(\S+/step@\S+)( +# \S+)?$", re.M)


AFTER = ".github/workflows/company-calls.yml"


MODELS = ".github/workflows/company-models.yml"


def path(line: Line) -> str:
    return f".github/workflows/company-{line.name}.yml"


def engine() -> str:
    """The step of this version, fixed to its commit when GitHub can be asked."""
    tag = f"v{__version__}"
    try:
        done = subprocess.run(["git", "ls-remote", f"https://github.com/{HOME}", f"refs/tags/{tag}", f"refs/tags/{tag}^{{}}"], capture_output=True, text=True, timeout=20)
        found = [x.split()[0] for x in done.stdout.splitlines() if re.match(r"[0-9a-f]{40}\s", x)]
    except (OSError, subprocess.TimeoutExpired):
        found = []
    return f"{HOME}/step@{found[-1]}  # {tag}" if found else f"{HOME}/step@{tag}"


def same(a: str, b: str) -> bool:
    """Apart from the version of the engine."""
    return STEP.sub(r"\1step", a.replace("\r", "")) == STEP.sub(r"\1step", b.replace("\r", ""))


def used(text: str) -> str:
    """The version of the engine that a workflow runs."""
    found = STEP.search(text)
    return "" if not found else (found[3] or "").strip(" #") or found[2].rpartition("@")[2]


def files(company: Company, root: Path, step: str) -> dict[str, str]:
    """Every workflow of a company: one for each line of work, one for models, and one for calls to other services that wait for a merge."""
    out = {path(line): render(company, line, root, step) for line in company.work.values()}
    if any(x.model for x in company.work.values()):
        out[MODELS] = render_models(company, step)
    return out | ({AFTER: render_calls(company, step)} if any(s.propose for x in company.work.values() for s in x.tools) else {})


def _tokens(services) -> str:
    names = sorted({s.token for s in services if s.token})
    return "'{" + ", ".join(f'"{n}": ${{{{ toJSON({"github.token" if n == "GITHUB_TOKEN" else f"secrets.{n}"}) }}}}' for n in names) + "}'"


def render_calls(company: Company, step: str) -> str:
    services = [s for x in company.work.values() for s in x.tools if s.propose]
    rights = "contents: read" + (", issues: write" if any(s.token == "GITHUB_TOKEN" for s in services) else "")
    return ("# Made by `noosbridge company sync` from company/company.yaml. Change that file and run it again.\n"
            f"# Makes the calls to other services that a person has merged. No AI, and no code of the project.\nname: company-calls\non:\n  push: {{branches: [{company.base}], paths: [\"{CALLS}*.json\"]}}\n"
            f"permissions: {{}}\njobs:\n  call:\n    runs-on: ubuntu-24.04\n    timeout-minutes: 20\n    permissions: {{{rights}}}\n    environment: {{name: company-tools, deployment: false}}\n"
            f"    steps:\n      - uses: {CHECKOUT}\n        with: {{persist-credentials: false, fetch-depth: 0}}\n      - uses: {step}\n"
            f"        with: {{do: call, line: calls, switch: \"${{{{ vars.COMPANY }}}}\", before: \"${{{{ github.event.before }}}}\", tools: {_tokens(services)}}}\n")


def render_models(company: Company, step: str) -> str:
    lines = [x for x in company.work.values() if x.model]
    paths = ", ".join(f'"{x.model}**"' for x in lines)
    out = ("# Made by `noosbridge company sync` from company/company.yaml. Change that file and run it again.\n"
           "# Trains a model after a merge, and publishes it when it is better than the rule and than the published one. No AI role takes part.\n"
           f"name: company-models\non:\n  push: {{branches: [{company.base}], paths: [{paths}]}}\n  workflow_dispatch:\npermissions: {{}}\nconcurrency: {{group: company-models}}\njobs:\n")
    for x in lines:
        out += (f"  # Runs the commands of the project and knows no secrets.\n  train-{x.name}:\n    if: github.ref == 'refs/heads/{company.base}' && (vars.COMPANY == 'on' || github.event_name == 'workflow_dispatch')\n"
                f"    runs-on: ubuntu-24.04\n    timeout-minutes: 120\n    permissions: {{contents: read}}\n    outputs: {{made: \"${{{{ steps.step.outputs.made }}}}\"}}\n"
                f"    steps:\n      - uses: {CHECKOUT}\n        with: {{persist-credentials: false}}\n      - id: step\n        uses: {step}\n        with: {{do: train, line: {x.name}, needs: model}}\n"
                f"  publish-{x.name}:\n    needs: train-{x.name}\n    runs-on: ubuntu-24.04\n    timeout-minutes: 20\n    permissions: {{contents: read}}\n    environment: {{name: company-tools, deployment: false}}\n"
                f"    steps:\n      - uses: {CHECKOUT}\n        with: {{persist-credentials: false}}\n      - uses: {step}\n"
                f"        with: {{do: put, line: {x.name}, needs: publish, made: \"${{{{ needs.train-{x.name}.outputs.made }}}}\", tools: '{{\"HF_TOKEN\": ${{{{ toJSON(secrets.HF_TOKEN) }}}}}}'}}\n")
    return out


def render(company: Company, line: Line, root: Path, step: str) -> str:
    setup = f"      - uses: ./{SETUP}\n" if (root / SETUP).is_dir() else ""
    token = "${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}"

    def job(name: str, needs: str, when: str, rights: str, does: str, extra: str = "", outputs: str = "", own: str = "", checkout: str = "persist-credentials: false", minutes: int = 40, secret: bool = False) -> str:
        return (f"  {name}:\n" + (f"    needs: {needs}\n" if needs else "") + f"    if: {when}\n    runs-on: ubuntu-24.04\n    timeout-minutes: {minutes}\n    permissions: {{{rights}}}\n"
                + ("    environment: {name: company, deployment: false}\n" if secret else "") + (f"    outputs: {{{outputs}}}\n" if outputs else "")
                + f"    steps:\n      - uses: {CHECKOUT}\n        with: {{{checkout}}}\n{own}"
                + f"      - id: step\n        uses: {step}\n        with: {{do: {does}, line: {line.name}{extra}}}\n")

    def out(*names: str) -> str:
        return ", ".join(f'{n}: "${{{{ steps.step.outputs.{n} }}}}"' for n in names)
    tools = f", tools: {_tokens(line.tools)}" if line.tools else ""
    rights = "contents: read" + (", issues: read, pull-requests: read" if any(s.token == "GITHUB_TOKEN" for s in line.tools) else "")
    asks = f" It may ask {', '.join(s.name for s in line.tools)}, through a program that knows what is allowed." if line.tools else ""
    heavy, long = (", needs: model", 120) if line.model else ("", 40)
    given = ', state: "${{ needs.look.outputs.state }}"'
    patch = ', patch: "${{ needs.write.outputs.patch }}"'
    return (f"# Made by `noosbridge company sync` from company/company.yaml. Change that file and run it again.\n"
            f"name: company-{line.name}\non:\n  schedule: [{{cron: \"{line.schedule}\"}}]\n  workflow_dispatch:\npermissions: {{}}\nconcurrency: {{group: company-{line.name}}}\njobs:\n"
            "  # What is wrong today? Runs the check of the project and knows no secrets.\n"
            + job("look", "", f"github.ref == 'refs/heads/{company.base}'", "contents: read, issues: read, pull-requests: read", "look", ', switch: "${{ vars.COMPANY }}", until: "${{ vars.COMPANY_UNTIL }}"' + heavy, out("go", "state"), setup, minutes=long)
            + f"  # An AI role that reads and edits files. No shell, no web, no rights on GitHub.{asks}\n"
            + job("write", "look", "needs.look.outputs.go == 'true'", rights, "write", f'{given}, token: "{token}"{tools}', out("ran", "spent", "patch"), secret=True)
            + "  # The check again, with the change in the project. Knows no secrets.\n"
            + job("prove", "[look, write]", "needs.write.outputs.ran == 'true'", "contents: read", "prove", given + patch + heavy, out("good", "solved"), setup, minutes=long)
            + "  # A second AI role that did not see the reasons of the first one.\n"
            + job("review", "[look, write, prove]", "needs.prove.outputs.good == 'true'", rights, "review", f'{given}{patch}, token: "{token}"{tools}', out("passed"), secret=True)
            + "  # Fixed rules decide what may go live and what waits for a person. No AI, and no code of the project.\n"
            + job("publish", "[look, write, prove, review]", "${{ !cancelled() && (needs.write.outputs.spent == 'true' || needs.prove.result == 'success') }}", "contents: write, pull-requests: write, issues: write, actions: write",
                  "publish", given + patch + ', good: "${{ needs.prove.outputs.good }}", solved: "${{ needs.prove.outputs.solved }}", passed: "${{ needs.review.outputs.passed }}"', checkout="fetch-depth: 0", minutes=60))
