"""The data for the model "is something going to stop?". Every label was given by the people who wrote the text, none by an AI.

train.jsonl      lines of change logs. Their authors put each line under a heading such as Removed, Deprecated, Added or Fixed
microsoft.jsonl  updates of Azure: does Microsoft's own list call it a retirement? Not used for training
google.jsonl     release notes of Google Cloud with the kind that Google gave them. Not used for training
projects.jsonl   change logs of other projects than those in train.jsonl

The texts are read when they are needed and are not kept in this repository.
"""
import hashlib
import html
import json
import os
import random
import re
import sys
import time
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE, UNTIL = Path(__file__).parent, "2026-12-30"  # newer notices are not used, so that two models are measured on the same texts
YES = {"deprecated", "deprecations", "deprecation", "deprecated features", "removed", "removals", "removal"}
NO = {"added", "fixed", "fixes", "bug fixes", "bugfixes", "features", "new features", "feature", "changed", "security", "improved", "improvements", "enhancements", "performance improvements", "documentation"}
HEADING = re.compile(r"#{2,5}\s*(?:[^\w#]*)?([\w ]+?)\W*$")
GOOGLE = ("gcp", "service-mesh", "apigee", "kubernetes-engine", "config-connector", "pubsub", "dataflow", "dataproc", "spanner", "run", "storage", "looker", "vertex-ai", "appengine", "composer", "bigtable", "monitoring", "logging", "chronicle")
KINDS = {"Deprecated": 1, "Feature": 0, "Fixed": 0, "Security": 0, "Issue": 0, "Libraries": 0}


def fetch(url: str) -> str:
    for wait in (2, 8, 0):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; noosbridge)"}), timeout=20) as r:
                return r.read(4_000_000).decode("utf-8", "replace")
        except OSError as e:
            if getattr(e, "code", 0) in (403, 404, 410):
                return ""
            time.sleep(wait)
    return ""


def words(text: str) -> str:
    """Without links, numbers of issues, names of people and marks."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://\S+|\(?#\d+\)?|\b[0-9a-f]{7,40}\b|@[\w-]+", " ", text)
    return re.sub(r"\s+", " ", re.sub(r"[*`_]{1,3}", "", text)).strip(" -*+.()")


def bare(page: str) -> str:
    return words(re.sub(r"<[^>]+>", " ", html.unescape(page)))


def changes(name: str, text: str) -> list[dict]:
    """At most 60 lines of each kind from one project, so that no project speaks for all."""
    kind, found = None, defaultdict(dict)
    for line in text.splitlines():
        if line.startswith("#"):
            m = HEADING.match(line)
            title = m[1].lower().strip() if m else ""
            kind = 1 if title in YES else 0 if title in NO else None
        elif kind is not None and (m := re.match(r"\s{0,3}[-*+] (.+)", line)) and len((t := words(m[1])).split()) >= 4:
            found[kind][t[:400]] = None
    out = []
    for label, some in found.items():
        some = random.Random(name).sample(list(some), len(some))
        out += [{"text": t, "label": label, "from": name} for t in some[:60 if label else 30]]
    return out


def microsoft() -> list[dict]:
    """10,000 updates. The list of an update names it a retirement, or does not."""
    base = "https://www.microsoft.com/releasecommunications/api/v2/azure?%24top=100&%24orderby=id&%24skip="
    with ThreadPoolExecutor(5) as pool:
        pages = [json.loads(x)["value"] for x in pool.map(lambda i: fetch(f"{base}{i * 100}"), range(110)) if x]
    found = {x["id"]: x for page in pages for x in page if x["created"] < UNTIL}
    return [{"text": f"{bare(x['title'])}. {bare(x['description'] or '')}", "label": int("Retirements" in (x.get("tags") or [])), "from": x["id"]} for _, x in sorted(found.items())]


def google() -> list[dict]:
    out = {}
    with ThreadPoolExecutor(5) as pool:
        feeds = pool.map(lambda n: fetch(f"https://cloud.google.com/feeds/{n}-release-notes.xml"), GOOGLE)
    for entry in (e for feed in feeds for e in re.findall(r"<entry>.*?</entry>", feed, re.S)):
        day, body = re.search(r"<updated>([\d-]{10})", entry), re.search(r"<content[^>]*>(.*?)</content>", entry, re.S)
        if not day or not body or day[1] > UNTIL:
            continue
        for kind, part in re.findall(r"<h3>([^<]*)</h3>(.*?)(?=<h3>|$|\]\]>)", html.unescape(body[1]), re.S):
            if kind in KINDS and len((t := bare(part)).split()) >= 4:
                out.setdefault(t[:150], {"text": t[:1500], "label": KINDS[kind], "from": day[1]})
    return list(out.values())


def main() -> None:
    projects = [x.split() for x in (HERE / "projects.txt").read_text("utf-8").splitlines()]
    with ThreadPoolExecutor(16) as pool:
        texts = pool.map(lambda p: fetch(f"https://raw.githubusercontent.com/{p[0]}/{p[1]}/CHANGELOG.md"), projects)
        rows = {p[0]: changes(p[0], t) for p, t in zip(projects, texts)}
    held = {name for name in rows if int(hashlib.sha256(name.lower().encode()).hexdigest(), 16) % 5 == 0}  # one project in five is only for the test
    files = {"train": [r for n, some in rows.items() if n not in held for r in some], "projects": [r for n in sorted(held) for r in rows[n]], "microsoft": microsoft(), "google": google()}
    out = Path(os.environ["MODEL_DATA"])
    for name, some in files.items():
        (out / f"{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in some), "utf-8")
        print(f"{name}: {len(some)} texts, {sum(r['label'] for r in some)} with yes", file=sys.stderr)
    used = [f"{name} {commit} {license}" for name, commit, license in projects if rows[name] and name not in held]
    (out / "sources.txt").write_text("Change logs that the model was trained on: project, commit, license\n\n" + "\n".join(used) + "\n", "utf-8")


if __name__ == "__main__":
    main()
