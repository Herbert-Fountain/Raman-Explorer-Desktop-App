"""The matrix itself, on harnesses and defects written here. What it must never do is read KILLED when the harness did not see the
defect: on a harness already red, on one that fell over, for another reason than the one it names, or with the defect never reached.
The real table runs under ``python -m raman.app.zoom_eval.mutate``, and takes minutes. Each child here takes a moment."""
import hashlib
import inspect
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from raman.app.zoom_eval import mutate

_HERE = "raman.app.zoom_eval.test_mutate"
_SAID = {"defect": False}
ROOT = Path(mutate.__file__).parent
SOURCE_HASH = hashlib.sha256(Path(mutate.__file__).read_bytes()).hexdigest()


def seed():
    mutate.reached()
    _SAID["defect"] = True


def seed_unreached():
    _SAID["defect"] = True


def seed_nothing():
    mutate.reached()


def seed_a_name_that_is_gone():
    mutate.swap(mutate, "no_such_name", lambda real: real)


def sees_the_defect(_out, *_args):
    return {"status": mutate.FAIL if _SAID["defect"] else mutate.PASS, "why": "the seed is what it saw"}


def red_for_something_else(_out):
    return {"status": mutate.FAIL if _SAID["defect"] else mutate.PASS, "why": "a file was late"}


def always_red(_out):
    return {"status": mutate.FAIL, "why": "red with nothing seeded"}


def falls_over_on_the_defect(_out):
    if _SAID["defect"]:
        raise RuntimeError("the harness itself fell over")
    return {"status": mutate.PASS, "why": ""}


def no_file(_out):
    return {"status": mutate.NOT_RUN, "why": "E: is not connected"}


def hangs_on_the_defect(_out):
    import time
    while _SAID["defect"]:
        time.sleep(0.05)
    return {"status": mutate.PASS, "why": ""}


def dies_once_then_sees(out, *_args):
    """A process that goes with no word at all, as the real app's boot did once in about 100, in a thread and nowhere near what was asked."""
    marker = Path(out).parent / "died_once"
    if not marker.exists():
        marker.write_text("once", encoding="ascii")
        os._exit(3)
    return sees_the_defect(out)


def always_dies(_out):
    os._exit(3)


def _defect(harness, patch, expect="the seed", args=()):
    return mutate.Defect("A Seeded Defect", f"{_HERE}:{harness}", f"{_HERE}:{patch}", expect, args)


_CASES = {"killed": _defect("sees_the_defect", "seed"), "survived": _defect("sees_the_defect", "seed_nothing"),
          "red when clean": _defect("always_red", "seed"), "wrong reason": _defect("red_for_something_else", "seed"),
          "never reached": _defect("sees_the_defect", "seed_unreached"), "fell over": _defect("falls_over_on_the_defect", "seed"),
          "target gone": _defect("sees_the_defect", "seed_a_name_that_is_gone"), "no file": _defect("no_file", "seed"),
          "died once": _defect("dies_once_then_sees", "seed"), "always dies": _defect("always_dies", "seed")}


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    return tmp_path_factory.mktemp("matrix")


@pytest.fixture(scope="module")
def found(folder):
    """Each case in a child of its own, at once, since each child costs most of a second and a module here has about 3 s."""
    with ThreadPoolExecutor(len(_CASES) + 1) as pool:
        rows = {name: pool.submit(mutate.run, [defect], folder / name) for name, defect in _CASES.items()}
        hung = pool.submit(mutate.run, [_defect("hangs_on_the_defect", "seed")], folder / "hung", timeout_s=2)
        return {**{name: row.result()[0] for name, row in rows.items()}, "hung": hung.result()[0]}


def test_a_defect_the_harness_sees_is_killed(found):
    row = found["killed"]
    assert row["result"] == mutate.KILLED and row["clean"] == mutate.PASS and row["reached"] and "the seed" in row["why"]


def test_a_defect_it_does_not_see_survives_and_says_it_was_reached(found):
    assert found["survived"]["result"] == mutate.SURVIVED and found["survived"]["reached"]


def test_a_harness_red_on_a_clean_case_kills_nothing(found):
    row = found["red when clean"]
    assert row["result"] == mutate.RED_WHEN_CLEAN and row["clean"] == mutate.FAIL and "red with nothing seeded" in row["why"]


def test_red_for_another_reason_kills_nothing(found):
    assert found["wrong reason"]["result"] == mutate.WRONG_REASON and "a file was late" in found["wrong reason"]["why"]


def test_red_with_the_defect_never_reached_kills_nothing(found):
    assert found["never reached"]["result"] == mutate.NEVER_REACHED


def test_a_harness_that_falls_over_kills_nothing_and_says_how(found):
    assert found["fell over"]["result"] == mutate.CRASHED and "the harness itself fell over" in found["fell over"]["why"]


def test_a_defect_whose_target_has_gone_kills_nothing(found):
    assert found["target gone"]["result"] == mutate.CRASHED and "no_such_name" in found["target gone"]["why"]


def test_a_missing_file_is_not_run_and_never_a_row_that_passed(found):
    assert found["no file"]["result"] == mutate.NOT_RUN and "E: is not connected" in found["no file"]["why"]


def test_a_child_that_hangs_is_stopped_and_kills_nothing(found):
    assert found["hung"]["result"] == mutate.CRASHED and "2 s" in found["hung"]["why"]


def test_a_process_that_dies_with_no_word_is_tried_once_more_and_says_so(found):
    row = found["died once"]
    assert row["result"] == mutate.KILLED and "Code 3" in row["died_first"], row


def test_one_that_dies_again_kills_nothing(found):
    row = found["always dies"]
    assert row["result"] == mutate.CRASHED and "Left No Verdict" in row["why"] and "Code 3" in row["died_first"], row


def test_a_row_that_died_nowhere_says_nothing_of_it(found):
    assert found["killed"]["died_first"] == ""


def test_one_clean_run_serves_each_harness_with_the_same_arguments(tmp_path):
    rows = mutate.run([_defect("sees_the_defect", "seed", args=("a",)), _defect("sees_the_defect", "seed", args=("a",))], tmp_path)
    assert [row["result"] for row in rows] == [mutate.KILLED] * 2
    assert [path.name for path in tmp_path.glob("clean_*")] == ["clean_00"]


def test_the_table_says_what_it_found_in_words_a_person_reads(found, tmp_path):
    page = Path(mutate.write_table([found["killed"]], tmp_path)).read_text(encoding="utf-8")
    assert "| A Seeded Defect |" in page and "KILLED" in page
    assert json.loads((tmp_path / "mutations.json").read_text(encoding="ascii"))[0]["result"] == mutate.KILLED


def test_a_defect_is_applied_in_the_child_and_no_source_file_changes(found):
    assert found["killed"]["result"] == mutate.KILLED and not _SAID["defect"]
    assert not any(ROOT.rglob("*.mutant*")) and SOURCE_HASH == hashlib.sha256(Path(mutate.__file__).read_bytes()).hexdigest()


@pytest.mark.parametrize("results, code", [([mutate.KILLED], 0), ([mutate.KILLED, mutate.NOT_RUN], 2), ([mutate.KILLED, mutate.SURVIVED], 1),
                                           ([mutate.NOT_RUN, mutate.CRASHED], 1), ([], 1)])
def test_the_exit_code_reads_only_killed_as_clean(results, code):
    assert mutate.exit_code([{"result": result} for result in results]) == code


def test_no_defect_writes_a_file():
    """Runtime only, in the design's words. Every seed goes through ``swap`` or a wrapped constructor, and none opens anything."""
    for defect in mutate.TABLE:
        source = inspect.getsource(mutate.resolve(defect.patch))
        assert not any(word in source for word in ("open(", "write_text", "write_bytes", "os.replace", "shutil")), defect.name


@pytest.mark.parametrize("defect", mutate.TABLE, ids=lambda defect: defect.name)
def test_each_row_names_a_harness_and_a_seed_that_are_there_and_says_what_red_must_say(defect):
    assert callable(mutate.resolve(defect.harness)) and callable(mutate.resolve(defect.patch)) and defect.expect


def test_the_table_holds_the_plans_rows_and_what_reviews_showed_a_harness_could_not_see():
    names = {defect.name for defect in mutate.TABLE}
    assert {"Drop The Offset", "Flip The Offset's Sign", "Use round()", "Export From The Overview", "Disconnect One Control", "Swap The Flip Order",
            "Hide A Group", "Raise In A Slot", "Write A Typed Scale To State", "Let Could Not Align Export",
            "Pool The Hidden Share", "Flip A Nudge's Sign In Check By Eye", "Draw A Scale Bar With No Source", "Draw A Scale Bar Twice Its Length",
            "Do Not Ask About A Stain Moved And Not Done", "Leave A Number Being Typed Out Of A Save", "Write No Recovery Copy",
            "Flip The Sheets' file_window"} == names
