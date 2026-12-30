"""The workshop for small models: what it learns from, how it is measured, and when it is published. No model is trained here; tests.yml does that once."""
import importlib.util
import json
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from noosbridge import InputError
from noosbridge.cli import main
from noosbridge.company import config, model, workflow

from test_platform import zero  # noqa: F401

PLAN = {"name": "Stops", "about": "Says whether something stops.", "data": "python model/data.py", "rule": "stop|remov", "keep": 0.9, "goals": {"first": [0.5, 0.8], "second": []}, "hub": "zero/stops"}
RECIPE = {"base": "some/base", "epochs": 1}
ROLES = {"writer": {"model": "sonnet"}, "reviewer": {"model": "opus"}}
LINE = {"model": "model/", **ROLES}


@pytest.fixture
def folder(tmp_path):
    def write(plan=None, recipe=None, data=""):
        (tmp_path / "model").mkdir(exist_ok=True)
        (tmp_path / "model/model.yaml").write_text(yaml.safe_dump({**PLAN, **(plan or {})}), "utf-8")
        (tmp_path / "model/recipe.yaml").write_text(yaml.safe_dump({**RECIPE, **(recipe or {})}), "utf-8")
        (tmp_path / "model/data.py").write_text(data, "utf-8")
        return tmp_path / "model"
    return write


@pytest.mark.parametrize("plan, recipe, reason", [
    ({"goals": {}}, {}, "goals names each test"), ({"goals": {"train": []}}, {}, "goals names"), ({"goals": {"first": [60]}}, {}, "goals names"), ({"goals": {"../x": []}}, {}, "goals names"),
    ({"rule": "("}, {}, "not understood"), ({"rule": ""}, {}, "are texts"), ({"keep": 0.1}, {}, "keep is a number"), ({"hub": "https://x"}, {}, "owner/name"), ({"what": 1}, {}, "not understood"),
    ({}, {"base": "../../x"}, "recipe.yaml: base"), ({}, {"epochs": 1000}, "epochs is a number from 1 to 20"), ({}, {"epochs": True}, "epochs"), ({}, {"length": 9.5}, "length"), ({}, {"trust": True}, "recipe.yaml: not understood"),
])
def test_a_wrong_description_says_what_is_wrong(folder, plan, recipe, reason):
    with pytest.raises(InputError, match=reason):
        model.load(folder(plan, recipe))


def test_a_small_number_may_be_written_as_people_write_it(folder):
    place = folder()
    (place / "recipe.yaml").write_text("base: some/base\nrate: 5e-05\n", "utf-8")
    assert model.load(place).recipe.rate == 0.00005
    (place / "recipe.yaml").write_text("base: some/base\nrate: fast\n", "utf-8")
    with pytest.raises(InputError, match="recipe.yaml: not understood"):
        model.load(place)


def test_nothing_from_a_test_is_learned_by_heart(folder, tmp_path, monkeypatch, capsys):
    program = """
import json, os
from pathlib import Path
assert not [k for k in os.environ if "TOKEN" in k or "SECRET" in k], "secrets"
out = Path(os.environ["MODEL_DATA"])
rows = {"train": [("It stops.", 1), ("It  stops!", 1), ("The old one is REMOVED", 1), ("new thing", 0)], "first": [("the old one is removed.", 1), ("it stops the bug", 0)], "second": [("remove x", 1), ("a", 0)]}
for name, some in rows.items():
    (out / f"{name}.jsonl").write_text("".join(json.dumps({"text": t, "label": y}) + "\\n" for t, y in some), "utf-8")
"""
    monkeypatch.setenv("HF_TOKEN", "x")
    monkeypatch.setenv("SOME_SECRET", "x")
    rows = model.gather(model.load(folder(data=program)), tmp_path, tmp_path / "out")
    assert [r["text"] for r in rows["train"]] == ["It stops.", "new thing"] and len(rows["first"]) == 2
    assert "2 texts for training were double or in a test" in capsys.readouterr().err


@pytest.mark.parametrize("name, text, reason", [("second", None, "wrote no second.jsonl"), ("first", "{", "first.jsonl is not readable"), ("first", "1\n2\n", "needs lines such as"), ("first", '{"text": "a", "label": 1}\n', "both labels"), ("train", '{"text": "", "label": 1}\n{"text": "b", "label": 0}\n', "needs lines such as"),
                                                 ("train", '{"text": "a", "label": 0.7}\n{"text": "b", "label": 0}\n', "needs lines such as")])
def test_data_that_is_no_data(folder, tmp_path, name, text, reason):
    for x in ("train", "first", "second"):
        (tmp_path / f"{x}.jsonl").write_text('{"text": "a", "label": 1}\n{"text": "b", "label": 0}\n', "utf-8")
    (tmp_path / f"{name}.jsonl").write_text(text, "utf-8") if text else (tmp_path / f"{name}.jsonl").unlink()
    with pytest.raises(InputError, match=reason):
        model.read(model.load(folder()), tmp_path)


def test_a_text_may_hold_every_sign(folder, tmp_path):
    for x in ("train", "first", "second"):
        (tmp_path / f"{x}.jsonl").write_text(json.dumps({"text": f"{x} a\u2028b\x85c", "label": 1}, ensure_ascii=False) + f'\r\n{{"text": "{x}", "label": 0}}\n', "utf-8", newline="")
    assert model.read(model.load(folder()), tmp_path)["train"][0]["text"] == "train a\u2028b\x85c"


def test_a_program_that_is_not_there(folder, tmp_path):
    with pytest.raises(InputError, match="did not run"):
        model.gather(model.load(folder({"data": "no-such-program-here"})), tmp_path, tmp_path / "out")


def test_a_broken_program_for_the_data_is_loud(folder, tmp_path):
    with pytest.raises(InputError, match="ended with 3"):
        model.gather(model.load(folder(data="raise SystemExit(3)")), tmp_path, tmp_path / "out")


def test_the_model_sees_the_beginning_and_the_place(folder):
    plan = model.load(folder())
    assert model.focus(plan, "short, it stops") == "short, it stops"
    long = "Title. " + "word " * 200 + "the old way STOPS on Monday " + "word " * 200
    seen = model.focus(plan, long)
    assert seen.startswith("Title.") and "STOPS on Monday" in seen and len(seen) < 520
    assert len(model.focus(plan, "nothing " * 200)) == 400


def test_measuring():
    labels, sure = [1, 0, 1, 0, 0], [0.9, 0.8, 0.7, 0.2, 0.1]
    assert model.measure(labels, sure, 1.0) == {"read": 3, "precision": 0.6667, "from": 0.7}
    assert model.measure(labels, sure, 0.5) == {"read": 1, "precision": 1.0, "from": 0.9}
    # A model that says the same about everything wins nothing.
    assert model.measure(labels, [0.5] * 5, 1.0) == {"read": 5, "precision": 0.4, "from": 0.5}
    assert model.measure([1, 1, 0], [0.9, 0.1, 0.5], 1.0)["read"] == 3


def test_the_model_reads_only_what_the_rule_finds(folder):
    plan, asked = model.load(folder()), []
    some = [{"text": "it stops", "label": 1}, {"text": "stop the bug", "label": 0}, {"text": "it goes away", "label": 1}, {"text": "new", "label": 0}]

    def judge(texts):
        asked.append(texts)
        return [float("it" in t) for t in texts]
    found = model.score(plan, {"first": some, "second": some}, judge)
    assert asked[0] == ["it stops", "stop the bug"]
    assert found["first"] == {"texts": 4, "right": 2, "rule": {"read": 2, "precision": 0.5, "recall": 0.5}, "model": {"read": 1, "precision": 1.0, "from": 1.0}}
    assert model.problems(plan, found) == []
    found["first"]["model"]["precision"] = 0.7
    assert model.problems(plan, found) == ["first: precision is below 0.8 when 90% of the right ones are kept"]
    with pytest.raises(InputError, match="nothing right in the test first"):
        model.score(plan, {"first": some[2:], "second": some}, judge)


def scores(first, second=0.6, before=None, rule=0.5):
    def tests(a, b):
        return {n: {"texts": 9, "right": 5, "rule": {"read": 8, "precision": rule, "recall": 1.0}, "model": {"read": 6, "precision": p, "from": 0.5}} for n, p in (("first", a), ("second", b))}
    return {"keep": 0.9, "recipe": {"length": 96}, "tests": tests(first, second), "before": before and {"revision": "aaa", "tests": tests(*before)}}


@pytest.mark.parametrize("numbers, reason", [
    (scores(0.7), ""), (scores(0.7, before=(0.6, 0.6)), ""), (scores(0.7, 0.59, before=(0.6, 0.6)), ""), (scores(0.5), "first: the model is no better than the rule"), (scores(0.7, 0.4), "second: the model is no better"),
    (scores(0.7, before=(0.7, 0.6)), "0.700 is not better than 0.700"), (scores(0.7, 0.6, before=(0.6, 0.65)), "second: 0.600 is worse than 0.650"),
])
def test_only_a_better_model_is_published(folder, tmp_path, capsys, numbers, reason):
    class Hub:
        sent = None
        there = sha = "aaa" if numbers["before"] else ""

        def repo_exists(self, name):
            return bool(self.there)

        def file_exists(self, name, file):
            return bool(self.there)

        def model_info(self, name):
            return self

        def create_repo(self, name, exist_ok):
            pass

        def upload_folder(self, **given):
            self.sent = given
            return "https://hub.example/zero/stops"
    plan, hub = model.load(folder()), Hub()
    (tmp_path / "scores.json").write_text(json.dumps(numbers), "utf-8")
    done = model.publish(plan, tmp_path, hub)
    said = capsys.readouterr().out
    if reason:
        assert done == "" and hub.sent is None and reason in said
    else:
        assert done and hub.sent["parent_commit"] == (hub.there or None) and hub.sent["repo_id"] == "zero/stops" and "*" not in "".join(hub.sent["allow_patterns"])
        hub.sent, hub.there, hub.sha = None, "x", "bbb"  # meanwhile somebody else published
        assert model.publish(plan, tmp_path, hub) == "" and hub.sent is None and "another one than" in capsys.readouterr().out


def test_without_a_name_or_a_token_nothing_leaves(folder, tmp_path, capsys):
    (tmp_path / "scores.json").write_text(json.dumps(scores(0.9)), "utf-8")
    plan = model.load(folder())
    assert model.publish(replace(plan, hub=""), tmp_path) == "" and "nothing is published" in capsys.readouterr().out
    with pytest.raises(InputError, match="HF_TOKEN is missing"):
        model.publish(plan, tmp_path)


def test_the_card_says_what_was_measured(folder):
    plan = model.load(folder({"sources": ["Lines by people."], "limits": ["English only."]}))
    text = model.card(plan, scores(0.75))
    head = yaml.safe_load(text.split("---")[1])
    assert head["base_model"] == "some/base" and head["license"] == "apache-2.0"
    assert 'model="zero/stops"' in text and "had a score of 0.5 or more" in text
    assert "| first | 9 | 8 | 50% | 6 | 75% |" in text and "Lines by people." in text and "English only." in text and "stop|remov" in text


def test_without_the_parts_it_says_what_to_install(monkeypatch):
    import builtins
    real = builtins.__import__
    monkeypatch.setattr(builtins, "__import__", lambda name, *a, **k: (_ for _ in ()).throw(ImportError(name)) if name == "torch" else real(name, *a, **k))
    with pytest.raises(InputError, match=r"noosbridge\[model\]"):
        model._torch()


def test_an_ai_role_gets_the_numbers_and_none_of_the_texts(folder, tmp_path, monkeypatch, capsys):
    folder()
    (tmp_path / "seen").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("COMPANY_MATERIAL", str(tmp_path / "seen"))
    monkeypatch.setattr(model, "make", lambda folder, root, out, data: (model.load(folder), scores(0.7)))
    assert main(["company", "model", "check", "model"]) == 1
    assert capsys.readouterr().out == "first: precision is below 0.8 when 90% of the right ones are kept\n"
    assert [x.name for x in (tmp_path / "seen").iterdir()] == ["scores.json"]


# --- In a company ---

def company(**more):
    return config.parse(yaml.safe_dump({"name": "Z", "work": {"model": {**LINE, **more}}}))


def test_a_line_for_a_model():
    line = company().work["model"]
    assert line.check == "noosbridge company model check model/" and line.may_change == ("model/recipe.yaml",) and line.schedule.endswith("6")


@pytest.mark.parametrize("more, reason", [({"model": "../x/"}, "model is a folder"), ({"model": "model"}, "model is a folder"), ({"model": "company/x/"}, "model is a folder"), ({"may_change": ["model/"]}, "only change recipe.yaml"),
                                         ({"may_change": ["model/model.yaml"]}, "only change recipe.yaml"), ({"may_change": ["model/recipe.yaml", "model/data.py"]}, "only change recipe.yaml"), ({"model": "a/b/", "may_change": ["a"]}, "only change recipe.yaml")])
def test_no_role_changes_what_a_model_is_measured_by(more, reason):
    with pytest.raises(InputError, match=reason):
        company(**more)


def test_no_other_line_does_it_alone():
    other = {"check": "true", "may_change": ["model/"], **ROLES}
    text = {"name": "Z", "work": {"model": LINE, "other": other}}
    assert config.parse(yaml.safe_dump(text)).work["other"]
    with pytest.raises(InputError, match="measured by"):
        config.parse(yaml.safe_dump({"name": "Z", "work": {"model": LINE, "other": {**other, "alone": True}}}))


def test_the_job_that_trains_has_no_token_and_the_one_with_a_token_trains_nothing(tmp_path):
    files = workflow.files(company(), tmp_path, "o/r/step@v1")
    jobs = yaml.safe_load(files[workflow.MODELS])["jobs"]
    train, publish = jobs["train-model"], jobs["publish-model"]
    assert "secrets." not in json.dumps(train) and train["permissions"] == {"contents": "read"} and "environment" not in train
    assert "secrets.HF_TOKEN" in json.dumps(publish) and publish["environment"]["name"] == "company-tools" and publish["steps"][-1]["with"]["needs"] == "publish"
    assert publish["steps"][-1]["with"]["made"] == "${{ needs.train-model.outputs.made }}"
    day = yaml.safe_load(files[".github/workflows/company-model.yml"])["jobs"]
    assert {n for n, j in day.items() if "needs: model" in json.dumps(j).replace('"', "")} == {"look", "prove"}
    assert "HF_TOKEN" not in files[".github/workflows/company-model.yml"]
    assert workflow.MODELS not in workflow.files(config.parse(yaml.safe_dump({"name": "Z", "work": {"docs": {"check": "true", "may_change": ["docs/"], **ROLES}}})), tmp_path, "o/r/step@v1")


def test_a_model_from_nothing(zero, capsys):  # noqa: F811
    assert main(["company", "new", "model", str(zero), "--engine", "o/r/step@v1"]) == 0
    said = capsys.readouterr().out
    assert "labels by people and not by an AI" in said
    assert model.load(zero / "model").goals == {"held-out": [0.6, 0.7, 0.8, 0.9]}
    (zero / "model/examples.csv").write_text("text,label\n" + "".join(f'"text, number {i}",{i % 2}\n' for i in range(60)), "utf-8")
    rows = model.gather(model.load(zero / "model"), zero, zero / "company-work/data")
    assert len(rows["train"]) + len(rows["held-out"]) == 60 and len(rows["held-out"]) > 5
    (zero / "model/recipe.yaml").write_text("base: mine\n", "utf-8")
    text = (zero / config.FILE).read_text("utf-8")
    assert "model:" in text and config.load(zero).work["model"].may_change == ("model/recipe.yaml",)


def test_the_texts_of_the_first_model_say_an_end_in_more_than_one_way():
    spec = importlib.util.spec_from_file_location("model_data", Path(__file__).parent.parent / "model/data.py")
    data = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(data)
    text = "Removed the flag `--old`, which was deprecated in 2.0"
    new = data.other(text)
    assert new == data.other(text) != text and new[0].isupper() and " the flag `--old`, which was " in new and new.endswith(" in 2.0")
    assert data.other("Added a removable cover and undeprecated foo") == "Added a removable cover and undeprecated foo"
    assert all(word not in data.SAME for some in data.SAME.values() for word in some if word not in ("retired", "retire", "retirement"))
