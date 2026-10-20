"""File ▸ Open Recent's store: the last eight experiments, newest first, kept per user (Herb, 2026-10-19).

It lives outside every experiment (``~/.raman_cell_explorer/recent.json``; ``RAMAN_RECENT_FILE`` overrides),
because an experiment folder is copied to other PCs and shared with labmates and must not carry one
person's history. Tests and real-app flows point the override at a temp file (src/conftest.py,
gui_flows.boot) so a test run never writes into Herb's own list.
"""
import json
import os

import pytest

from raman.app import recent_experiments as rx


@pytest.fixture(autouse=True)
def _own_store(tmp_path, monkeypatch):
    path = tmp_path / "store" / "recent.json"
    monkeypatch.setenv(rx.ENV_VAR, str(path))
    return path


def _exp(tmp_path, *parts):
    p = tmp_path.joinpath(*parts)
    p.mkdir(parents=True, exist_ok=True)
    return str(p)


def test_record_puts_the_newest_first_and_caps_at_eight(tmp_path):
    paths = [_exp(tmp_path, f"E{i}.rexp") for i in range(10)]
    for p in paths:
        rx.record(p)
    got = rx.entries()
    assert len(got) == rx.MAX_RECENT == 8
    assert got[0] == os.path.abspath(paths[-1]) and got[-1] == os.path.abspath(paths[2])


def test_recording_again_moves_an_entry_to_the_top(tmp_path):
    a, b = _exp(tmp_path, "A.rexp"), _exp(tmp_path, "B.rexp")
    rx.record(a)
    rx.record(b)
    rx.record(a)
    assert rx.entries() == [os.path.abspath(a), os.path.abspath(b)]


def test_the_same_folder_spelled_two_ways_is_one_entry(tmp_path):
    a = _exp(tmp_path, "A.rexp")
    rx.record(a)
    rx.record(a + os.sep)
    rx.record(os.path.join(str(tmp_path), ".", "A.rexp"))
    assert len(rx.entries()) == 1
    assert rx.key(a) == rx.key(a + os.sep)


def test_remove_and_clear(tmp_path):
    a, b = _exp(tmp_path, "A.rexp"), _exp(tmp_path, "B.rexp")
    rx.record(a)
    rx.record(b)
    rx.remove(a + os.sep)
    assert rx.entries() == [os.path.abspath(b)]
    rx.clear()
    assert rx.entries() == []


def test_a_malformed_file_reads_as_empty(_own_store, tmp_path):
    _own_store.parent.mkdir(parents=True, exist_ok=True)
    _own_store.write_text("{ not json", encoding="utf-8")
    assert rx.entries() == [] and rx.last_folder() == ""
    rx.record(_exp(tmp_path, "A.rexp"))                 # and it recovers on the next write
    assert len(rx.entries()) == 1


def test_a_missing_file_reads_as_empty():
    assert rx.entries() == [] and rx.last_folder() == ""


def test_two_writers_taking_turns_keep_both_entries(_own_store, tmp_path):
    """Two app windows: each write reads what is on disk first, so neither erases the other's entry."""
    a, b, c = (_exp(tmp_path, n) for n in ("A.rexp", "B.rexp", "C.rexp"))
    rx.record(a)
    # the other window recorded B since this one last read the file
    data = json.loads(_own_store.read_text(encoding="utf-8"))
    data["experiments"].insert(0, {"path": os.path.abspath(b), "opened_at": "2026-10-19T20:00:00"})
    _own_store.write_text(json.dumps(data), encoding="utf-8")
    rx.record(c)
    assert rx.entries() == [os.path.abspath(p) for p in (c, b, a)]


def test_last_folder_round_trips(tmp_path):
    rx.set_last_folder(str(tmp_path))
    assert rx.last_folder() == os.path.abspath(str(tmp_path))
    rx.record(_exp(tmp_path, "A.rexp"))                  # recording keeps it
    assert rx.last_folder() == os.path.abspath(str(tmp_path))


def test_the_env_var_wins(_own_store):
    assert rx.store_path() == str(_own_store)


def test_nothing_is_written_inside_an_experiment(monkeypatch):
    monkeypatch.delenv(rx.ENV_VAR, raising=False)
    default = rx.store_path()
    assert ".raman_cell_explorer" in default and ".rexp" not in default
    assert default.endswith("recent.json")


def test_the_write_leaves_no_temp_file_behind(_own_store, tmp_path):
    rx.record(_exp(tmp_path, "A.rexp"))
    assert sorted(os.listdir(_own_store.parent)) == ["recent.json"]


def test_menu_labels_number_escape_and_disambiguate(tmp_path):
    paths = [os.path.join(str(tmp_path), "a & b.rexp"),
             os.path.join(str(tmp_path), "x", "Doxo.rexp"),
             os.path.join(str(tmp_path), "y", "Doxo.rexp")]
    assert rx.menu_labels(paths) == ["&1 a && b.rexp", "&2 Doxo.rexp — x", "&3 Doxo.rexp — y"]


def test_menu_labels_of_nothing_is_nothing():
    assert rx.menu_labels([]) == []
