"""A File ▸ Save As copy is a NEW experiment record that names its source (Herb, 2026-10-19).

``experiment_id`` is the dataset-level identity the plate design pools cells on —
``(experiment_id, well_id, cell_id)``, with a Project linking experiments by that id
(docs/superpowers/specs/2026-07-14-experiment-plate-architecture-design.md:67, 209). Until now Save As
copied the folder byte for byte and kept the id, so a fork and its original would share every
composite key the day pooling reads them: a simple keyed pool silently kept only one of the two once
the fork diverged. Nothing reads the id yet (``build_recipe.recipe_from_explore_state`` passes None),
which is why this lands now, before anything does.

A brand-new id with no link would be the opposite mistake — two copies of one plate counted as
independent replicates — so the fork records its source in ``derived_from``. A copy made in Windows
Explorer is NOT a fork: it is the same experiment moved or handed to a labmate, and keeps its id.
"""
import json
import os
import shutil

from raman.session.experiment_store import (create_experiment, fork_experiment, index_path,
                                            load_experiment, write_index)


def _index(folder):
    with open(index_path(folder), encoding="utf-8") as fh:
        return json.load(fh)


def _copy(src, dest):
    shutil.copytree(src, dest)          # what Save As's staged copy leaves at dest before the fork
    return dest


def test_a_fork_gets_a_new_id_and_names_its_source(tmp_path):
    src = str(tmp_path / "Dox #3.rexp")
    original = create_experiment(src, name="Dox #3")
    dest = _copy(src, str(tmp_path / "Dox #3 rerun.rexp"))

    fork = fork_experiment(dest, name="Dox #3 rerun")

    assert fork.experiment_id and fork.experiment_id != original.experiment_id
    assert fork.derived_from == original.experiment_id
    assert fork.name == "Dox #3 rerun"
    on_disk = _index(dest)
    assert on_disk["experiment_id"] == fork.experiment_id
    assert on_disk["derived_from"] == original.experiment_id
    assert on_disk["name"] == "Dox #3 rerun"


def test_the_source_is_not_touched_by_the_fork(tmp_path):
    src = str(tmp_path / "a.rexp")
    original = create_experiment(src, name="a")
    before = _index(src)
    fork_experiment(_copy(src, str(tmp_path / "b.rexp")), name="b")
    assert _index(src) == before
    assert load_experiment(src).experiment_id == original.experiment_id


def test_a_fork_of_a_fork_points_at_its_direct_parent(tmp_path):
    a = str(tmp_path / "a.rexp")
    create_experiment(a, name="a")
    b = fork_experiment(_copy(a, str(tmp_path / "b.rexp")), name="b")
    c = fork_experiment(_copy(str(tmp_path / "b.rexp"), str(tmp_path / "c.rexp")), name="c")
    assert c.derived_from == b.experiment_id
    assert len({load_experiment(a).experiment_id, b.experiment_id, c.experiment_id}) == 3


def test_derived_from_survives_a_reopen_and_rewrite(tmp_path):
    """Opening an experiment rewrites its index on every switch into Experiment mode. The store
    writes only the fields it knows, so an unknown key would be dropped on the first open."""
    a = str(tmp_path / "a.rexp")
    original = create_experiment(a, name="a")
    b = str(tmp_path / "b.rexp")
    fork_experiment(_copy(a, b), name="b")
    write_index(load_experiment(b))
    assert _index(b)["derived_from"] == original.experiment_id
    assert load_experiment(b).derived_from == original.experiment_id


def test_an_experiment_that_was_never_forked_writes_no_derived_from(tmp_path):
    """The control, and the existing experiments' guarantee: their experiment.json keeps exactly the
    shape it has. Absence means "not a fork", the state every experiment starts in."""
    a = str(tmp_path / "a.rexp")
    create_experiment(a, name="a")
    write_index(load_experiment(a))
    assert "derived_from" not in _index(a)
    assert load_experiment(a).derived_from is None


def test_a_hand_copy_keeps_its_id_because_it_is_the_same_experiment(tmp_path):
    """A folder copied in Windows Explorer — moved, or handed to a labmate — is opened, not forked."""
    a = str(tmp_path / "a.rexp")
    original = create_experiment(a, name="a")
    moved = _copy(a, str(tmp_path / "elsewhere" / "a.rexp"))
    assert load_experiment(moved).experiment_id == original.experiment_id


def test_an_index_with_no_id_is_given_one_when_loaded(tmp_path):
    """An index with no id loaded as "" and was written back as "", so every such experiment would
    share the empty id. It gets a fresh one, kept by the next index write. All 12 real experiments
    have ids, so none of them is affected."""
    a = str(tmp_path / "a.rexp")
    create_experiment(a, name="a")
    raw = _index(a)
    raw["experiment_id"] = ""
    with open(index_path(a), "w", encoding="utf-8") as fh:
        json.dump(raw, fh)
    loaded = load_experiment(a)
    assert loaded.experiment_id
    write_index(loaded)
    assert _index(a)["experiment_id"] == loaded.experiment_id


def test_fork_refuses_a_folder_that_is_not_an_experiment(tmp_path):
    import pytest
    os.makedirs(tmp_path / "empty.rexp")
    with pytest.raises(FileNotFoundError):
        fork_experiment(str(tmp_path / "empty.rexp"), name="x")
