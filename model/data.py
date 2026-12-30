"""The data for the model "is something going to stop?". Every label was given by the people who wrote the text, none by an AI.
A text about an end is learned a second time with another word for the end, from the short list below. The label stays the one of its author.

train.jsonl      lines of change logs. Their authors put each line under a heading such as Removed, Deprecated, Added or Fixed.
                 And release notes of Google Cloud until 2025, with the kind that Google gave them
microsoft.jsonl  updates of Azure: does Microsoft's own list call it a retirement? Not used for training
google.jsonl     release notes of Google Cloud of 2026. Not used for training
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
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE, UNTIL = Path(__file__).parent, "2026-12-30"  # newer notices are not used, so that two models are measured on the same texts
YES = {"deprecated", "deprecations", "deprecation", "deprecated features", "removed", "removals", "removal"}
NO = {"added", "fixed", "fixes", "bug fixes", "bugfixes", "features", "new features", "feature", "changed", "security", "improved", "improvements", "enhancements", "performance improvements", "documentation"}
MONTHS = {m: i for i, m in enumerate("January February March April May June July August September October November December".split(), 1)}
HEADING = re.compile(r"#{2,5}\s*(?:[^\w#]*)?([\w ]+?)\W*$")
GOOGLE = """agent-builder alloydb apigee artifact-registry backup-disaster-recovery batch bigquery bigtable binary-authorization build certificate-manager chronicle composer compute contact-center/insights/docs
container-optimized-os data-fusion dataflow dataform dataplex dataproc datastream deep-learning-vm deploy dialogflow document-ai endpoints eventarc filestore firestore functions generative-ai-app-builder healthcare-api iam
identity-platform kms kubernetes-engine load-balancing logging looker memorystore/docs/redis migrate/virtual-machines/docs monitoring network-connectivity network-intelligence-center pubsub recaptcha run scheduler secret-manager
security-command-center service-mesh spanner speech-to-text sql storage tasks text-to-speech tpu translate vertex-ai video-intelligence vision vmware-engine vpc workflows workstations""".split()
LAST_YEAR = "2026-01-01"  # notes of Google before this day are learned, later ones are only for the test: a model has to know tomorrow's notices from yesterday's
KINDS = {"deprecated": 1, "feature": 0, "fixed": 0, "security": 0, "issue": 0, "libraries": 0}  # changed, breaking and announcement can be both, so they are left out
ENDS = re.compile(r"deprecat|sunset|end[ -]of[ -](?:life|support)|retir|discontinu|\bremov|shut ?down|shut down|turned down|no longer|\bstop", re.I)
# Change logs say "removed" and "deprecated" all the time, and almost never "sunset" or "retired". Providers do.
SAME = {
    "deprecated": ("sunset", "retired", "discontinued", "decommissioned", "phased out"), "removed": ("sunset", "retired", "shut down", "discontinued", "turned off"), "retired": ("sunset", "decommissioned", "shut down"),
    "deprecation": ("sunset", "retirement", "end of support", "discontinuation"), "removal": ("sunset", "retirement", "shutdown"), "retirement": ("sunset", "end of life", "discontinuation"),
    "deprecate": ("sunset", "retire", "discontinue"), "remove": ("sunset", "retire", "discontinue", "shut down"),
}
WORD = re.compile(rf"\b({'|'.join(SAME)})\b", re.I)


def fetch(url: str, most: int = 4_000_000) -> str:
    for wait in (2, 8, 0):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; noosbridge)"}), timeout=20) as r:
                return r.read(most).decode("utf-8", "replace")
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


def other(text: str) -> str:
    """The same text with other words for an end. For the same text always the same words, so that everybody gets the same data."""
    pick = random.Random(hashlib.sha256(text.encode()).hexdigest())

    def say(m: re.Match) -> str:
        new = pick.choice(SAME[m[1].lower()])
        return new.capitalize() if m[1][0].isupper() else new
    return WORD.sub(say, text)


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


def google() -> tuple[list[dict], list[dict]]:
    """(to learn, for the test) from the release notes of Google Cloud, under CC BY 4.0. Google gave each note its kind."""
    def page(name: str) -> str:
        return fetch(f"https://docs.cloud.google.com/{name if '/docs' in name else name + '/docs'}/release-notes", 12_000_000)
    old, new, alike = {}, {}, Counter()
    with ThreadPoolExecutor(6) as pool:
        pages = list(pool.map(page, GOOGLE))
    for name, text in zip(GOOGLE, pages):
        day = ""
        for m in re.finditer(r'<h2 id="(\w+?)_(\d{1,2})_(\d{4})"|devsite-label-release-([a-z]+)">[^<]*</span>(.*?)</div>', text, re.S):
            if m[1]:
                day = f"{m[3]}-{MONTHS.get(m[1], 0):02}-{int(m[2]):02}"
            elif m[4] in KINDS and "2000" < day <= UNTIL and len((t := bare(m[5])).split()) >= 4:
                part = old if day < LAST_YEAR else new
                alike[id(part), shape := re.sub(r"\d+", "0", t)[:60]] += 1
                if alike[id(part), shape] <= 4:  # some notes come every month with another number
                    part.setdefault(t[:150], {"text": t[:1500], "label": KINDS[m[4]], "from": f"{name} {day}"})
    print(f"google: {sum(bool(x) for x in pages)} of {len(GOOGLE)} pages", file=sys.stderr)
    # The pages of a provider are read line by line, so the model also learns from single sentences that speak of an end.
    parts = [{**r, "text": s} for r in old.values() for s in re.split(r"(?<=[.!?:]) +(?=[A-Z])", r["text"]) if s != r["text"] and ENDS.search(s) and len(s.split()) >= 4]
    return [*old.values(), *parts], list(new.values())


def main() -> None:
    projects = [x.split() for x in (HERE / "projects.txt").read_text("utf-8").splitlines()]
    with ThreadPoolExecutor(16) as pool:
        texts = pool.map(lambda p: fetch(f"https://raw.githubusercontent.com/{p[0]}/{p[1]}/CHANGELOG.md"), projects)
        rows = {p[0]: changes(p[0], t) for p, t in zip(projects, texts)}
    held = {name for name in rows if int(hashlib.sha256(name.lower().encode()).hexdigest(), 16) % 5 == 0}  # one project in five is only for the test
    learn, later = google()
    train = [r for n, some in rows.items() if n not in held for r in some] + learn
    train += [{**r, "text": t} for r in train if r["label"] and (t := other(r["text"])) != r["text"]]
    files = {"train": train, "projects": [r for n in sorted(held) for r in rows[n]], "microsoft": microsoft(), "google": later}
    out = Path(os.environ["MODEL_DATA"])
    for name, some in files.items():
        (out / f"{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in some), "utf-8")
        print(f"{name}: {len(some)} texts, {sum(r['label'] for r in some)} with yes", file=sys.stderr)
    used = [f"{name} {commit} {license}" for name, commit, license in projects if rows[name] and name not in held]
    (out / "sources.txt").write_text("Release notes of Google Cloud until 2025, https://docs.cloud.google.com/release-notes, by Google, CC BY 4.0. Marks and links were removed, and long notes were cut. In copies of the texts about an end, words such as removed were replaced by others such as sunset.\n\nChange logs that the model was trained on: project, commit, license\n\n" + "\n".join(used) + "\n", "utf-8")


if __name__ == "__main__":
    main()
