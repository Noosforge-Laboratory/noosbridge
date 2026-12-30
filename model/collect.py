"""Makes projects.txt: public projects with a change log, their license, and the commit at which the change log is read.

A person runs this now and then with the GitHub program `gh`: python model/collect.py. The training itself never does.
"""
import json
import subprocess
import time
from pathlib import Path

LICENSES = {"mit": "MIT", "apache-2.0": "Apache-2.0", "bsd-3-clause": "BSD-3-Clause"}
STARS = ("9001..500000", "5500..9000", "4000..5499", "3000..3999", "2200..2999")


def ask(*words: str) -> dict:
    for wait in (5, 30, 0):
        done = subprocess.run(["gh", "api", *words], capture_output=True, text=True, encoding="utf-8")
        try:
            return json.loads(done.stdout)
        except ValueError:
            time.sleep(wait)
    return {}


def main() -> None:
    names = {}
    for license in LICENSES:
        for stars in STARS:
            for page in range(1, 11):
                found = ask("--method", "GET", "search/repositories", "-f", f"q=license:{license} stars:{stars} archived:false", "-f", "sort=stars", "-f", "per_page=100", "-f", f"page={page}").get("items") or []
                names |= {x["full_name"]: license for x in found}
                time.sleep(2.1)  # GitHub allows 30 searches a minute
                if len(found) < 100:
                    break
    lines, todo = [], sorted(names)
    for start in range(0, len(todo), 60):
        some = todo[start:start + 60]
        query = "query{" + " ".join('r%d: repository(owner:"%s",name:"%s"){nameWithOwner licenseInfo{spdxId} defaultBranchRef{target{oid}} object(expression:"HEAD:CHANGELOG.md"){... on Blob{byteSize}}}' % (i, *x.split("/")) for i, x in enumerate(some)) + "}"
        for r in (ask("graphql", "-f", f"query={query}").get("data") or {}).values():
            if r and (r["object"] or {}).get("byteSize", 0) > 2000 and (r["licenseInfo"] or {}).get("spdxId") in LICENSES.values():
                lines.append(f"{r['nameWithOwner']} {r['defaultBranchRef']['target']['oid']} {r['licenseInfo']['spdxId']}")
    Path(__file__).with_name("projects.txt").write_text("\n".join(sorted(set(lines), key=str.lower)) + "\n", "utf-8")
    print(f"{len(todo)} projects, {len(lines)} with a change log")


if __name__ == "__main__":
    main()
