"""Writes the data of the model into the folder $MODEL_DATA. It is yours to change.

examples.csv has the columns text and label (1: yes, 0: no). Labels have to come from people or from fixed rules. The terms of many AI
services, those of Claude among them, forbid training another model on what the AI wrote or decided.
"""
import csv
import hashlib
import json
import os
from pathlib import Path


def main() -> None:
    with (Path(__file__).parent / "examples.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = [{"text": r["text"], "label": int(r["label"])} for r in csv.DictReader(f)]
    # One text in four is only for the test. The text decides, so the parts stay the same when you add more.
    parts = {"train": [], "held-out": []}
    for r in rows:
        parts["held-out" if hashlib.sha256(r["text"].encode()).digest()[0] % 4 == 0 else "train"].append(r)
    for name, some in parts.items():
        (Path(os.environ["MODEL_DATA"]) / f"{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in some), "utf-8")


if __name__ == "__main__":
    main()
