"""Does a change of the scan find more or less in real projects? Compares two runs over the projects in bench.yaml.

  python company/bench.py run --out after.json
  python company/bench.py compare before.json after.json

The projects are read, never built or run. Each is fixed to one commit, so a difference comes from our code alone.
"""
import argparse
import json
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CACHE = Path(tempfile.gettempdir()) / "noosbridge-bench"


def fetch(repo: str, commit: str) -> Path:
    folder = CACHE / f"{repo.replace('/', '_')}-{commit[:9]}"
    if not (folder / ".git").is_dir():
        for step in (["init", "-q", str(folder)], ["-C", str(folder), "fetch", "-q", "--depth", "1", f"https://github.com/{repo}", commit], ["-C", str(folder), "checkout", "-q", "FETCH_HEAD"]):
            subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "filter.lfs.smudge=", "-c", "filter.lfs.required=false", *step], check=True, capture_output=True, timeout=300)
    return folder


def scan(item: dict) -> tuple[str, dict]:
    folder, start = fetch(**item), time.time()
    done = subprocess.run([sys.executable, "-m", "noosbridge", str(folder), "--json", "--lang", "en"], capture_output=True, text=True, encoding="utf-8", cwd=ROOT, timeout=300)
    if done.returncode not in (0, 1):
        raise SystemExit(f"{item['repo']}: {done.stderr[-500:]}")
    data = json.loads(done.stdout)
    places = []
    for f in data["findings"]:
        for p in f["places"]:
            path = Path(p["file"]) if Path(p["file"]).is_absolute() else ROOT / p["file"]
            line = path.read_text("utf-8", "replace").splitlines()[p["line"] - 1].strip()[:200]
            places.append([f"{f['provider']}/{f['id']}", path.resolve().relative_to(folder.resolve()).as_posix(), p["line"], p["in"], line])
    return item["repo"], {"files": data["files"], "seconds": round(time.time() - start, 1), "places": sorted(places)}


def run(args) -> None:
    items = yaml.safe_load((ROOT / "company/bench.yaml").read_text("utf-8"))
    CACHE.mkdir(exist_ok=True)
    with ThreadPoolExecutor(3) as pool:
        found = dict(pool.map(scan, items))
    Path(args.out).write_text(json.dumps(found, ensure_ascii=False, indent=1), "utf-8")
    for repo, r in found.items():
        print(f"{repo}: {r['files']} files, {r['seconds']} s, {len(r['places'])} places, {sum(p[3] == 'code' for p in r['places'])} in code")


def compare(args) -> None:
    before, after = (json.loads(Path(p).read_text("utf-8")) for p in (args.before, args.after))
    same = True
    for repo in after:
        old, new = ({tuple(p) for p in side.get(repo, {}).get("places", [])} for side in (before, after))
        for sign, rows in (("now found", new - old), ("no longer found", old - new)):
            for id, path, line, where, text in sorted(rows)[:40]:
                same = False
                print(f"{repo}: {sign}: {id} in {path}:{line} ({where}): {text}")
        if after[repo]["seconds"] > 2 * before.get(repo, after[repo])["seconds"] + 5:
            same = False
            print(f"{repo}: slower, {before[repo]['seconds']} s before and {after[repo]['seconds']} s now")
    if same:
        print("The scan gives the same result on all projects.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True)
    p = commands.add_parser("run")
    p.add_argument("--out", required=True)
    p.set_defaults(func=run)
    p = commands.add_parser("compare")
    p.add_argument("before")
    p.add_argument("after")
    p.set_defaults(func=compare)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
