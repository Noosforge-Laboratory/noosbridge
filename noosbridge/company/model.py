"""A workshop for small models: a text goes in, yes or no comes out.

People bring the data and a simple rule. This program trains, measures on texts that the model has never seen, and lets a model be
published only when it spares its readers more than the rule does, and more than the last version that was published. No AI.
"""
import argparse
import json
import os
import random
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

from .. import InputError, __version__
from . import cycle

FILE, RECIPE = "model.yaml", "recipe.yaml"  # an AI role may change how a model learns, and never what it is measured by
BETTER, WORSE = 0.005, 0.02  # a new version has to win this much on the first test, and may lose at most this much on another one
KEPT = ("config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json", "vocab.txt", "vocab.json", "merges.txt", "scores.json", "sources.txt", "README.md")


@dataclass(frozen=True)
class Recipe:
    base: str                    # a model on Hugging Face that knows the language already, with a file in the safe format `safetensors`
    revision: str = "main"       # better a fixed commit of it
    epochs: int = 3
    rate: float = 5e-5
    length: int = 96             # a longer text is cut, in tokens
    batch: int = 32
    rare: float = 6.0            # how much more a yes may count than a no, when there are few of them
    seed: int = 0


@dataclass(frozen=True)
class Plan:
    name: str
    about: str
    data: str                    # a command. It writes train.jsonl and one more file for each test into the folder $MODEL_DATA
    rule: str                    # the simple way, a regular expression. The model reads only what this finds
    goals: dict                  # name of a test -> the precision to reach, step by step
    recipe: Recipe
    keep: float = 0.97           # part of the right finds of the rule that the model may not lose
    hub: str = ""                # owner/name on Hugging Face. Empty: nothing is published
    license: str = "apache-2.0"
    language: str = "en"
    sources: list = field(default_factory=list)
    limits: list = field(default_factory=list)


def _fail(text: str, file: str = FILE):
    raise InputError(f"{file}: {text}")


def load(folder: Path) -> Plan:
    for name in (FILE, RECIPE):
        if not (folder / name).is_file():
            raise InputError(f"There is no {name} in {folder}.")
    try:
        given = yaml.safe_load((folder / RECIPE).read_text("utf-8"))
        # YAML takes 5e-05 for a word, and everybody else for a number.
        recipe = Recipe(**{k: float(v) if k in ("rate", "rare") and isinstance(v, str) else v for k, v in given.items()})
    except (yaml.YAMLError, TypeError, ValueError, AttributeError) as e:
        _fail(f"not understood: {e}", RECIPE)
    try:
        plan = Plan(**{**yaml.safe_load((folder / FILE).read_text("utf-8")), "recipe": recipe})
        re.compile(plan.rule)
        shlex.split(plan.data)
    except (yaml.YAMLError, TypeError, ValueError, AttributeError, re.error) as e:
        _fail(f"not understood: {e}")
    if not all(isinstance(getattr(plan, k), str) for k in ("name", "about", "data", "rule", "hub", "license", "language")) or not plan.data or not plan.rule:
        _fail("name, about, data and rule are texts")
    if not isinstance(plan.goals, dict) or not plan.goals or not all(re.fullmatch(r"[a-z][a-z0-9-]{0,30}", str(k)) and k != "train" and isinstance(v, list) and all(isinstance(x, (int, float)) and 0 < x <= 1 for x in v) for k, v in plan.goals.items()):
        _fail("goals names each test with a list of numbers up to 1, such as `later: [0.6, 0.7]`. An empty list only measures")
    if not 0.5 <= plan.keep <= 1 or plan.hub and not re.fullmatch(r"[\w.-]+/[\w.-]+", plan.hub):
        _fail("keep is a number from 0.5 to 1, and hub looks like owner/name")
    r = plan.recipe
    if not isinstance(r.base, str) or not re.fullmatch(r"[\w-][\w.-]*(?:/[\w-][\w.-]*)?", r.base) or not isinstance(r.revision, str) or not re.fullmatch(r"[\w.-]+", r.revision):
        _fail("base is the name of a model on Hugging Face, and revision one of its versions", RECIPE)
    for key, low, high, kind in (("epochs", 1, 20, int), ("rate", 1e-7, 0.1, float), ("length", 8, 512, int), ("batch", 1, 256, int), ("rare", 1, 100, float), ("seed", 0, 2 ** 31, int)):
        value = getattr(r, key)
        if isinstance(value, bool) or not isinstance(value, (int, float) if kind is float else int) or not low <= value <= high:
            _fail(f"{key} is a number from {low:g} to {high:g}", RECIPE)
    return plan


# --- Data ---

def gather(plan: Plan, root: Path, out: Path) -> dict[str, list[dict]]:
    """What the command of the project writes. It gets no secrets."""
    out.mkdir(parents=True, exist_ok=True)
    words = shlex.split(plan.data)
    if words[0] in ("python", "python3"):
        words[0] = sys.executable
    env = {k: v for k, v in os.environ.items() if not re.search(r"TOKEN|SECRET|KEY|PASSWORD|COMPANY_TOOLS", k)} | {"MODEL_DATA": str(out.resolve()), "PYTHONUTF8": "1"}
    env.pop("PYTHONPATH", None)
    try:
        done = subprocess.run(words, cwd=root, env=env, stdin=subprocess.DEVNULL, timeout=1500, stdout=2)  # what it prints is for people, and not one of the problems
    except (OSError, subprocess.TimeoutExpired) as e:
        raise InputError(f"the command for the data did not run: {e}") from None
    if done.returncode:
        raise InputError(f"the command for the data ended with {done.returncode}")
    return read(plan, out)


def read(plan: Plan, out: Path) -> dict[str, list[dict]]:
    found = {}
    for name in ("train", *plan.goals):
        path = out / f"{name}.jsonl"
        if not path.is_file():
            raise InputError(f"the command for the data wrote no {name}.jsonl")
        try:
            rows = [json.loads(x) for x in path.read_text("utf-8").split("\n") if x.strip()]  # splitlines() would also cut at signs that JSON allows inside of a text
        except ValueError as e:
            raise InputError(f"{name}.jsonl is not readable: {e}") from None
        if not all(isinstance(r, dict) and isinstance(r.get("text"), str) and r["text"].strip() and r.get("label") in (0, 1) for r in rows) or len({r["label"] for r in rows}) != 2:
            raise InputError(f'{name}.jsonl needs lines such as {{"text": "...", "label": 0}}, and both labels')
        found[name] = rows
    # A text that is in a test must not be learned by heart.
    hidden = {_bare(r["text"]) for name in plan.goals for r in found[name]}
    seen, clean = set(), []
    for r in found["train"]:
        if (b := _bare(r["text"])) not in hidden and b not in seen:
            seen.add(b)
            clean.append(r)
    print(f"{len(found['train']) - len(clean)} texts for training were double or in a test, and are left out", file=sys.stderr)
    return {**found, "train": clean}


def _bare(text: str) -> str:
    return re.sub(r"\W+", " ", text).strip().lower()


def focus(plan: Plan, text: str, around: int = 160) -> str:
    """The beginning, and the place where the rule finds something. A model reads only a short text."""
    rule = re.compile(plan.rule, re.I)
    if len(text) <= 2.5 * around or not (m := rule.search(text)):
        return text[:int(2.5 * around)]
    return text if m.end() < around else f"{text[:around]} | {text[max(around, m.start() - around):m.end() + around]}"


# --- Training and measuring ---

def _torch():
    try:
        import torch
        import transformers
    except ImportError:
        raise InputError('Training needs more parts: pip install "noosbridge[model]"') from None
    transformers.logging.set_verbosity_error()
    return torch, transformers


def train(plan: Plan, rows: list[dict], out: Path) -> None:
    torch, transformers = _torch()
    r, start = plan.recipe, time.time()
    random.seed(r.seed)
    torch.manual_seed(r.seed)
    tokens = transformers.AutoTokenizer.from_pretrained(r.base, revision=r.revision)
    net = transformers.AutoModelForSequenceClassification.from_pretrained(r.base, revision=r.revision, use_safetensors=True, num_labels=2, id2label={0: "no", 1: "yes"}, label2id={"no": 0, "yes": 1})
    texts, labels = [focus(plan, x["text"]) for x in rows], [x["label"] for x in rows]
    yes = sum(labels)
    steps = r.epochs * (len(rows) // r.batch + 1)
    learn = torch.optim.AdamW(net.parameters(), lr=r.rate, weight_decay=0.01)
    slow = torch.optim.lr_scheduler.LambdaLR(learn, lambda s: min((s + 1) / min(200, steps), max(0.0, 1 - s / steps)))
    loss = torch.nn.CrossEntropyLoss(weight=torch.tensor([1.0, max(1.0, min(r.rare, (len(rows) - yes) / yes))]))
    for epoch in range(r.epochs):
        order, total = random.sample(range(len(rows)), len(rows)), 0.0
        # Texts of about the same length go together: that saves half of the time.
        near = [i for b in range(0, len(order), 20 * r.batch) for i in sorted(order[b:b + 20 * r.batch], key=lambda i: len(texts[i]))]
        batches = [near[i:i + r.batch] for i in range(0, len(near), r.batch)]
        random.shuffle(batches)
        net.train()
        for b in batches:
            given = tokens([texts[i] for i in b], truncation=True, max_length=r.length, padding=True, return_tensors="pt")
            wrong = loss(net(**given).logits, torch.tensor([labels[i] for i in b]))
            wrong.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            learn.step()
            slow.step()
            learn.zero_grad()
            total += wrong.item()
        print(f"epoch {epoch + 1} of {r.epochs}: loss {total / len(batches):.3f}, {time.time() - start:.0f} s", file=sys.stderr, flush=True)
    net.save_pretrained(out)
    tokens.save_pretrained(out)


def answers(place: Path | str, texts: list[str], length: int = 96, revision: str = "main") -> list[float]:
    """How sure the model is of a yes, from 0 to 1."""
    torch, transformers = _torch()
    tokens, net = transformers.AutoTokenizer.from_pretrained(place, revision=revision), transformers.AutoModelForSequenceClassification.from_pretrained(place, revision=revision, use_safetensors=True)
    net.eval()
    order, out = sorted(range(len(texts)), key=lambda i: len(texts[i])), [0.0] * len(texts)
    with torch.no_grad():
        for start in range(0, len(order), 64):
            some = order[start:start + 64]
            sure = torch.softmax(net(**tokens([texts[i] for i in some], truncation=True, max_length=length, padding=True, return_tensors="pt")).logits, 1)[:, 1]
            for i, s in zip(some, sure.tolist()):
                out[i] = s
    return out


def measure(labels: list[int], scores: list[float], keep: float) -> dict:
    """How many texts have to be read, the surest first, until this part of the right ones is found."""
    order = sorted(range(len(labels)), key=lambda i: (-scores[i], labels[i]))  # among equals the wrong one comes first, so that nothing is won by a draw
    need, found = keep * sum(labels), 0
    for count, i in enumerate(order, 1):
        found += labels[i]
        if found >= need:
            return {"read": count, "precision": round(found / count, 4), "from": round(scores[i], 4)}
    raise InputError("there is nothing to find in this test")


def score(plan: Plan, tests: dict[str, list[dict]], judge) -> dict:
    """judge: texts -> numbers. The model gets only what the rule finds, because that is what somebody would have to read."""
    rule, out = re.compile(plan.rule, re.I), {}
    for name in plan.goals:
        rows = tests[name]
        hits = [r for r in rows if rule.search(r["text"])]
        right, all_right = sum(r["label"] for r in hits), sum(r["label"] for r in rows)
        if not right:
            raise InputError(f"the rule finds nothing right in the test {name}")
        labels = [r["label"] for r in hits]
        out[name] = {"texts": len(rows), "right": all_right, "rule": {"read": len(hits), "precision": round(right / len(hits), 4), "recall": round(right / all_right, 4)},
                     "model": measure(labels, judge([focus(plan, r["text"]) for r in hits]), plan.keep)}
    return out


def problems(plan: Plan, tests: dict) -> list[str]:
    """Every step that is not reached is one problem, so a model that gets better solves some of them."""
    return [f"{name}: precision is below {step:g} when {plan.keep:.0%} of the right ones are kept" for name, steps in plan.goals.items() for step in sorted(steps) if tests[name]["model"]["precision"] < step]


def published(plan: Plan) -> tuple[str, int]:
    """The version on Hugging Face that everybody gets now, and the length it was made for. Nothing when there is none that everybody can read."""
    if not plan.hub:
        return "", 0
    from huggingface_hub import HfApi, errors
    api = HfApi(token=False)
    try:
        info = api.model_info(plan.hub)
        if not any(x.rfilename == "scores.json" for x in info.siblings or []):
            return "", 0
        old = json.loads(Path(api.hf_hub_download(plan.hub, "scores.json", revision=info.sha)).read_text("utf-8"))
        return info.sha, old["recipe"]["length"]
    except errors.RepositoryNotFoundError:
        return "", 0


def make(folder: Path, root: Path, out: Path, data: Path) -> tuple[Plan, dict]:
    plan = load(folder)
    rows = gather(plan, root, data)
    out.mkdir(parents=True, exist_ok=True)
    train(plan, rows["train"], out)
    tests = score(plan, rows, lambda texts: answers(out, texts, plan.recipe.length))
    sha, length = published(plan)
    # The version that is out there reads the same texts again. Its old numbers may come from other texts.
    before = {"revision": sha, "tests": score(plan, rows, lambda texts: answers(plan.hub, texts, length, sha))} if sha else None
    scores = {"made_from": cycle.digest(folder)[:16], "noosbridge": __version__, "keep": plan.keep, "trained_on": {"no": sum(r["label"] == 0 for r in rows["train"]), "yes": sum(r["label"] for r in rows["train"])},
              "recipe": asdict(plan.recipe), "tests": tests, "before": before}
    (out / "scores.json").write_text(json.dumps(scores, indent=2) + "\n", "utf-8")
    (out / "README.md").write_text(card(plan, scores), "utf-8")
    if (data / "sources.txt").is_file():
        shutil.copy(data / "sources.txt", out)
    return plan, scores


# --- Publishing ---

def table(scores: dict) -> str:
    out = ["| Test | Texts | The rule hands over | of these right | With the model | of these right |", "|---|---|---|---|---|---|"]
    for name, t in scores["tests"].items():
        out.append(f"| {name} | {t['texts']} | {t['rule']['read']} | {t['rule']['precision']:.0%} | {t['model']['read']} | {t['model']['precision']:.0%} |")
    return "\n".join(out)


def card(plan: Plan, scores: dict) -> str:
    head = {"license": plan.license, "language": plan.language, "base_model": plan.recipe.base, "pipeline_tag": "text-classification", "library_name": "transformers", "tags": ["noosbridge"]}
    first = next(iter(plan.goals))
    sure = scores["tests"][first]["model"]["from"]
    use = (f"""```python
from transformers import pipeline

ask = pipeline("text-classification", model="{plan.hub or "company-work/model"}")
found = ask("Your text", truncation=True, max_length={plan.recipe.length}, top_k=None)
sure = next(x["score"] for x in found if x["label"] == "yes")
```

In the test `{first}`, {plan.keep:.0%} of the right finds had a score of {sure:.3g} or more. The model reads about 400 characters. From a longer text, give it the beginning and the place where the rule finds something, with ` | ` between them.""")
    lists = "".join(f"\n## {title}\n\n" + "\n".join(f"- {x}" for x in some) + "\n" for title, some in (("Data", plan.sources), ("Limits", plan.limits)) if some)
    return (f"---\n{yaml.safe_dump(head, sort_keys=False)}---\n# {plan.name}\n\n{plan.about}\n\n## Use\n\n{use}\n\n## Scores\n\nThe texts of the tests were not used for training. A simple rule finds candidates, and the model puts the surest first. "
            f"The table says how many texts somebody reads until {plan.keep:.0%} of the right finds of the rule are seen.\n\n{table(scores)}\n\n`scores.json` has all numbers. The rule, as a regular expression:\n\n```text\n{plan.rule}\n```\n{lists}\n"
            f"## Made with\n\n[NoosBridge](https://github.com/Noosforge-Laboratory/noosbridge) {__version__}, from {plan.recipe.base}, in {plan.recipe.epochs} rounds. A new version replaces this one only when it scores better.\n")


def why_not(plan: Plan, scores: dict) -> list[str]:
    """Reasons against publishing."""
    now = {n: t["model"]["precision"] for n, t in scores["tests"].items()}
    out = [f"{n}: the model is no better than the rule alone" for n in plan.goals if now[n] < scores["tests"][n]["rule"]["precision"] + BETTER]
    if scores["before"]:
        was, first = {n: t["model"]["precision"] for n, t in scores["before"]["tests"].items()}, next(iter(plan.goals))
        out += [f"{first}: {now[first]:.3f} is not better than {was[first]:.3f}, the published version"] if now[first] < was[first] + BETTER else []
        out += [f"{n}: {now[n]:.3f} is worse than {was[n]:.3f}, the published version" for n in plan.goals if n != first and now[n] < was[n] - WORSE]
    return out


def publish(plan: Plan, made: Path, api=None, token: str = "") -> str:
    """Put a model on Hugging Face when nothing speaks against it. Gives the address of the new version, or nothing."""
    if not plan.hub:
        print(f"{FILE} has no name for the model on Hugging Face (hub), so nothing is published")
        return ""
    scores = json.loads((made / "scores.json").read_text("utf-8"))
    against = why_not(plan, scores)
    if not against:
        if api is None:
            if not token:
                raise InputError("The secret HF_TOKEN is missing. Make one at https://huggingface.co/settings/tokens that may write to this one model.")
            from huggingface_hub import HfApi
            api = HfApi(token=token)
        there = api.repo_exists(plan.hub) and api.file_exists(plan.hub, "scores.json")
        before = (scores["before"] or {}).get("revision")
        if there and api.model_info(plan.hub).sha != before:
            against = ["the published version is another one than the one this model was compared with, or not everybody can read it"]
    if against:
        print("Not published:", *against, sep="\n- ")
        return ""
    api.create_repo(plan.hub, exist_ok=True)
    first = next(iter(plan.goals))
    # With the parent, Hugging Face itself refuses when somebody published in the last second.
    done = str(api.upload_folder(repo_id=plan.hub, folder_path=str(made), allow_patterns=list(KEPT), parent_commit=before if there else None, commit_message=f"Precision {scores['tests'][first]['model']['precision']:.3f} on the test {first}"))
    print(f"published: {done}")
    return done


# --- Commands ---

def run(args) -> int:
    folder, out = Path(args.folder), Path(args.out or "company-work/model")
    if args.do == "publish":
        publish(load(folder), out, token=os.environ.get("HF_TOKEN", ""))
        return 0
    material = os.environ.get("COMPANY_MATERIAL")
    if not material:
        plan, scores = make(folder, Path.cwd(), out, out.parent / "model-data")
        print(f"The model is in {out}.", file=sys.stderr)
    else:
        # In a company the next to read is an AI role. It gets the numbers, and none of the texts that the model is measured by.
        with tempfile.TemporaryDirectory() as t:
            plan, scores = make(folder, Path.cwd(), Path(t) / "model", Path(t) / "data")
        (Path(material) / "scores.json").write_text(json.dumps(scores, indent=2) + "\n", "utf-8")
    print(table(scores), file=sys.stderr)
    found = problems(plan, scores["tests"])
    print(*found, sep="\n")
    return 1 if found else 0


def register(add) -> None:
    c = add("model", "train a small model, measure it on texts it has not seen, and publish it only when it is better", run)
    c.add_argument("do", choices=("check", "publish"), help="check: train and measure. publish: put a trained model on Hugging Face when it is better")
    c.add_argument("folder", nargs="?", default="model", help="the folder with model.yaml (default: model)")
    c.add_argument("--out", default="", help="where the trained model is")
    c.formatter_class = argparse.ArgumentDefaultsHelpFormatter
