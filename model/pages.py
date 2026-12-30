"""How does the model do on pages nobody has sorted? Reads the pages of the providers in the record, and measures with the announcements that the record quotes.

This only measures. AI roles chose the entries of the record, so they are never used for training, and no AI role that changes the recipe sees these numbers.

  python model/pages.py [FOLDER WITH THE MODEL]      needs noosbridge[model]
"""
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from noosbridge import registry  # noqa: E402
from noosbridge.company import model  # noqa: E402
from noosbridge.company.pages import fetch  # noqa: E402


def main() -> None:
    place, plan = Path(sys.argv[1] if len(sys.argv) > 1 else "company-work/model"), model.load(ROOT / "model")
    rule, providers = re.compile(plan.rule, re.I), registry.load_all()
    pages = fetch(sorted({u for p in providers for u in p.pages}))
    lines = list(dict.fromkeys(x for page in pages.values() if not isinstance(page, str) for x in page.text.split("\n") if len(x.split()) >= 4 and rule.search(x)))
    quotes = [s.quote for p in providers for s in p.sunsets if rule.search(s.quote)]

    def ask(texts):
        return model.answers(place, [model.focus(plan, x) for x in texts], plan.recipe.length)
    sure, scored = ask(lines), sorted(zip(ask(quotes), quotes))
    known = [s for s, _ in reversed(scored)]
    print(f"{len(lines)} lines with a word of the rule, {len(quotes)} quotes")
    for keep in (0.9, 0.95, 0.98, 1.0):
        cut = known[math.ceil(len(known) * keep) - 1]
        print(f"to keep {keep:.0%} of the quotes ({sum(k >= cut for k in known)}): read {sum(s >= cut for s in sure)} lines, {1 - sum(s >= cut for s in sure) / len(lines):.0%} less, from {cut:.3f}")
    cut = json.loads((place / "scores.json").read_text("utf-8"))["tests"][next(iter(plan.goals))]["model"]["from"]
    print(f"with the limit of the first test, {cut:.3f}: {sum(k >= cut for k in known)} of {len(quotes)} quotes, {sum(s >= cut for s in sure)} lines")
    for s, q in scored[:12]:
        print(f"  low {s:.3f} {q[:150]}")


if __name__ == "__main__":
    main()
