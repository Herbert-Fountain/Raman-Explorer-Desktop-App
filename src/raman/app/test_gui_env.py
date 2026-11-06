"""The harness's guard: a run keeps off the operator's real setup, and a tripwire says if it did not.

``isolate`` is the only thing between a harness run and Herb's own napari settings, so what it promises is
pinned here: it refuses when it is too late or when this is the wrong tree's code, it points every per-user
file at the run folder, and napari really reads the file it names (one real import, in a child process).
"""
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

import pytest

import raman
from raman.app import gui_capture, gui_env, gui_flows
from raman.core import crash_logging
from raman.targeting import targeting_common


@pytest.fixture(autouse=True)
def _keep_what_isolate_sets(monkeypatch):
    """``isolate`` assigns process-wide state on purpose. Registering each piece with monkeypatch puts it back
    afterwards, so no later test in the run inherits this module's run folders."""
    for key in ("NAPARI_CONFIG", "RAMAN_RECENT_FILE", gui_env.RECOVERY_ENV):
        monkeypatch.setenv(key, os.environ[key])
    monkeypatch.setattr(crash_logging, "_LOG_DIR_OVERRIDE", crash_logging._LOG_DIR_OVERRIDE)
    monkeypatch.setattr(targeting_common, "REVEAL_DISABLED", targeting_common.REVEAL_DISABLED)
    if hasattr(os, "startfile"):
        monkeypatch.setattr(os, "startfile", os.startfile)


# --- isolate: the refusals ---------------------------------------------------------------------

def test_isolate_refuses_after_napari_import(monkeypatch):
    monkeypatch.setitem(sys.modules, "napari", object())
    with pytest.raises(RuntimeError, match="before napari"):
        gui_env.isolate(check_tree=False)


def test_isolate_refuses_the_wrong_tree(monkeypatch, tmp_path):
    monkeypatch.delitem(sys.modules, "napari", raising=False)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(RuntimeError, match="not under"):
        gui_env.isolate(run_dir=str(tmp_path))


def test_a_refusal_changes_nothing(monkeypatch, tmp_path):
    """A refused run must not leave half a guard behind: the settings still named are the ones it started with."""
    monkeypatch.delitem(sys.modules, "napari", raising=False)
    monkeypatch.chdir(tmp_path)
    run = tmp_path / "run"
    before = os.environ["NAPARI_CONFIG"]
    with pytest.raises(RuntimeError):
        gui_env.isolate(run_dir=str(run))
    assert os.environ["NAPARI_CONFIG"] == before
    assert not run.exists()


def test_isolate_accepts_the_tree_it_was_imported_from(monkeypatch, tmp_path):
    monkeypatch.delitem(sys.modules, "napari", raising=False)
    monkeypatch.chdir(Path(raman.__file__).parents[2])
    facts = gui_env.isolate(run_dir=str(tmp_path))
    assert facts["raman_file"] == raman.__file__


def test_isolate_refuses_a_sibling_whose_name_starts_the_same(monkeypatch, tmp_path):
    """``tree2`` is not under ``tree``. A worktree beside the one in use is exactly this, and a plain string
    prefix would let a run exercise the sibling's code."""
    monkeypatch.delitem(sys.modules, "napari", raising=False)
    tree = tmp_path / "tree"
    tree.mkdir()
    monkeypatch.setattr(raman, "__file__", str(tmp_path / "tree2" / "src" / "raman" / "__init__.py"))
    monkeypatch.chdir(tree)
    with pytest.raises(RuntimeError, match="not under"):
        gui_env.isolate(run_dir=str(tmp_path))


def test_another_drive_is_simply_not_under():
    """``os.path.commonpath`` raises on two drives; the guard's answer has to stay a clean refusal."""
    assert gui_env._is_under(r"C:\tree\src\raman\__init__.py", "E:\\11_2_26 Date") is False


def test_isolate_refuses_a_worktree_run_from_the_checkout_that_holds_it(monkeypatch, tmp_path):
    """Every worktree sits inside the main checkout, so going by folders this run looks fine, yet it would read the
    checkout's files while running the worktree's code. Only git can say they are two trees."""
    monkeypatch.delitem(sys.modules, "napari", raising=False)
    outer = tmp_path / "checkout"
    inner = outer / ".claude" / "worktrees" / "feature"
    (inner / "src" / "raman").mkdir(parents=True)
    for tree in (outer, inner):
        subprocess.run(["git", "init", "-q"], cwd=tree, check=True)
    monkeypatch.setattr(raman, "__file__", str(inner / "src" / "raman" / "__init__.py"))
    monkeypatch.chdir(outer)
    with pytest.raises(RuntimeError, match="not under"):
        gui_env.isolate(run_dir=str(tmp_path / "run"))
    assert not (tmp_path / "run").exists()
    monkeypatch.chdir(inner)
    assert gui_env.isolate(run_dir=str(tmp_path / "run"))["raman_file"] == raman.__file__


@pytest.mark.parametrize("failure, answers_in", [(FileNotFoundError("git"), None),
                                                 (subprocess.CalledProcessError(128, "git"), None),
                                                 (subprocess.CalledProcessError(128, "git"), "tree"),
                                                 (subprocess.CalledProcessError(128, "git"), "raman")])
def test_isolate_goes_by_the_folder_alone_unless_git_answers_for_both(monkeypatch, tmp_path, failure, answers_in):
    """No git on the machine, a copy of the tree that is no repository, or a worktree whose entry has gone: git has
    not said these are two trees, so it is no reason to refuse a run."""
    monkeypatch.delitem(sys.modules, "napari", raising=False)
    (tmp_path / "tree" / "src" / "raman").mkdir(parents=True)
    monkeypatch.setattr(raman, "__file__", str(tmp_path / "tree" / "src" / "raman" / "__init__.py"))
    monkeypatch.chdir(tmp_path / "tree")

    def git(_args, *, cwd, **_kwargs):
        if os.path.basename(cwd) == answers_in:
            return b"C:/some/tree\n"
        raise failure
    monkeypatch.setattr(subprocess, "check_output", git)
    assert gui_env.isolate(run_dir=str(tmp_path / "run"))["raman_file"] == raman.__file__


# --- isolate: what it sets -----------------------------------------------------------------------

def test_isolate_sets_a_temp_napari_config(monkeypatch, tmp_path):
    monkeypatch.delitem(sys.modules, "napari", raising=False)
    facts = gui_env.isolate(run_dir=str(tmp_path), check_tree=False)
    assert os.environ["NAPARI_CONFIG"] == facts["napari_config"]
    assert facts["napari_config"].startswith(str(tmp_path))
    assert os.environ[gui_env.RECOVERY_ENV].startswith(str(tmp_path))


def test_isolate_points_every_per_user_file_at_the_run_folder(monkeypatch, tmp_path):
    from raman.app import recent_experiments
    monkeypatch.delitem(sys.modules, "napari", raising=False)
    monkeypatch.setattr(targeting_common, "REVEAL_DISABLED", False)
    monkeypatch.setattr(crash_logging, "_LOG_DIR_OVERRIDE", None)
    facts = gui_env.isolate(run_dir=str(tmp_path), check_tree=False)
    assert set(facts) == {"prefix", "raman_file", "head", "napari_config", "recent_file", "recovery_dir",
                          "log_dir"}
    assert facts["prefix"] == sys.prefix
    assert facts["raman_file"] == raman.__file__
    assert facts["recovery_dir"] == os.environ[gui_env.RECOVERY_ENV]
    assert recent_experiments.store_path() == facts["recent_file"]        # the app's own reader, not the variable
    assert crash_logging._LOG_DIR_OVERRIDE == facts["log_dir"]
    assert targeting_common.REVEAL_DISABLED is True
    for key in ("napari_config", "recent_file", "recovery_dir", "log_dir"):
        assert facts[key].startswith(str(tmp_path)), key


@pytest.mark.skipif(not hasattr(os, "startfile"), reason="POSIX has no startfile")
def test_isolate_silences_startfile(monkeypatch, tmp_path):
    monkeypatch.delitem(sys.modules, "napari", raising=False)
    before = os.startfile
    gui_env.isolate(run_dir=str(tmp_path), check_tree=False)
    assert os.startfile is not before
    assert os.startfile("no such folder") is None


def test_isolate_copies_the_real_settings_and_leaves_them_alone(monkeypatch, tmp_path):
    """The run starts from the settings this interpreter would have used, and only the copy can change."""
    monkeypatch.delitem(sys.modules, "napari", raising=False)
    real = tmp_path / "profile" / "settings.yaml"
    real.parent.mkdir()
    real.write_text("schema_version: 0.9.0\n")
    monkeypatch.setattr(gui_env, "_real_settings_path", lambda: str(real))
    run = tmp_path / "run"
    before = gui_env.snapshot([real])
    facts = gui_env.isolate(run_dir=str(run), check_tree=False)
    assert Path(facts["napari_config"]).read_text() == "schema_version: 0.9.0\n"
    Path(facts["napari_config"]).write_text("rewritten by the run\n")
    assert gui_env.changes(before, gui_env.snapshot([real])) == []


def test_isolate_with_no_real_settings_starts_with_none(monkeypatch, tmp_path):
    monkeypatch.delitem(sys.modules, "napari", raising=False)
    monkeypatch.setattr(gui_env, "_real_settings_path", lambda: str(tmp_path / "nowhere" / "settings.yaml"))
    facts = gui_env.isolate(run_dir=str(tmp_path / "run"), check_tree=False)
    assert not os.path.exists(facts["napari_config"])


def test_with_no_run_folder_it_makes_one_outside_the_repo(monkeypatch, tmp_path):
    monkeypatch.delitem(sys.modules, "napari", raising=False)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    facts = gui_env.isolate(check_tree=False)
    assert facts["napari_config"].startswith(str(tmp_path / "raman_zoom_eval"))


def test_isolate_prints_one_facts_line(monkeypatch, tmp_path, capsys):
    monkeypatch.delitem(sys.modules, "napari", raising=False)
    facts = gui_env.isolate(run_dir=str(tmp_path), check_tree=False)
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    for value in facts.values():
        assert value in lines[0]


def test_the_facts_line_survives_a_pipe_that_cannot_spell_the_path(monkeypatch, tmp_path):
    """Windows gives a piped child cp1252 by default, and that has no omega."""
    monkeypatch.delitem(sys.modules, "napari", raising=False)
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict"))
    gui_env.isolate(run_dir=str(tmp_path / "\N{GREEK CAPITAL LETTER OMEGA} run"), check_tree=False)


# --- the real napari, in its own process ------------------------------------------------------------

@pytest.mark.skipif(importlib.util.find_spec("napari") is None, reason="napari is not installed")
def test_a_real_napari_reads_the_file_isolate_named(tmp_path):
    """The whole guard rests on one napari line (``_napari_settings.py``: ``_CFG_PATH = os.getenv(...)``), and on
    this module spelling napari's default path without asking napari. A child process, because importing napari
    is exactly what isolate must come before. Importing the settings module constructs nothing and writes
    nothing, and it runs with the guard on anyway."""
    code = textwrap.dedent("""\
        import json, os, sys
        from raman.app import gui_env
        facts = gui_env.isolate(run_dir=sys.argv[1], check_tree=False)
        assert "napari" not in sys.modules, "isolate itself imported napari"
        from napari.settings import _napari_settings
        from napari.utils import _base
        print(json.dumps({"facts": facts, "read": _napari_settings._CFG_PATH,
                          "default": _base._DEFAULT_CONFIG_PATH, "ours": gui_env._real_settings_path()}))
    """)
    env = dict(os.environ, PYTHONPATH=os.path.dirname(os.path.dirname(raman.__file__)))
    done = subprocess.run([sys.executable, "-B", "-c", code, str(tmp_path / "run")], cwd=str(tmp_path), env=env,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    seen = json.loads(done.stdout.splitlines()[-1])
    assert seen["read"] == seen["facts"]["napari_config"]
    assert os.path.normcase(seen["ours"]) == os.path.normcase(seen["default"])


# --- who calls it ---------------------------------------------------------------------------------

def test_boot_refuses_once_napari_is_imported(monkeypatch):
    """Called first in boot: with the guard gone the stand-in below fails on ``napari.run = ...``, so a broken
    boot can never start the real app inside this test."""
    monkeypatch.setitem(sys.modules, "napari", object())
    monkeypatch.setenv("QT_QPA_PLATFORM", os.environ.get("QT_QPA_PLATFORM", "offscreen"))
    with pytest.raises(RuntimeError, match="before napari"):
        gui_flows.boot(lambda objs: None)


def test_run_capture_refuses_once_napari_is_imported(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "napari", object())
    monkeypatch.setenv("QT_QPA_PLATFORM", os.environ.get("QT_QPA_PLATFORM", "offscreen"))
    with pytest.raises(RuntimeError, match="before napari"):
        gui_capture.run_capture("no session", str(tmp_path / "out"))
    assert not (tmp_path / "out").exists()


def test_the_test_suite_keeps_napari_and_recovery_off_the_real_profile():
    """src/conftest.py names these at import, so a test that loads napari never reads or writes the real file."""
    temp = os.path.normcase(tempfile.gettempdir())
    for key in ("NAPARI_CONFIG", gui_env.RECOVERY_ENV):
        assert os.path.normcase(os.environ[key]).startswith(temp), key


# --- the tripwire ------------------------------------------------------------------------------------

def test_changes_names_only_what_differs(tmp_path):
    a = tmp_path / "a"; a.write_text("1")
    b = tmp_path / "b"; b.write_text("1")
    before = gui_env.snapshot([a, b])
    a.write_text("22")
    assert gui_env.changes(before, gui_env.snapshot([a, b])) == [str(a)]


def test_snapshot_is_size_time_and_hash_or_none(tmp_path):
    a = tmp_path / "a"
    a.write_bytes(b"abc")
    gone = tmp_path / "gone"
    snap = gui_env.snapshot([str(a), str(gone)])
    assert snap[str(gone)] is None
    size, mtime_ns, digest = snap[str(a)]
    assert size == 3 and mtime_ns == os.stat(a).st_mtime_ns
    assert digest == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"     # sha256 of "abc"


def test_changes_names_a_file_that_appeared_or_vanished(tmp_path):
    """A settings file napari creates during a run is not in the first snapshot's keys at all."""
    a = tmp_path / "a"
    a.write_text("1")
    new = tmp_path / "new"
    new.write_text("1")
    assert gui_env.changes(gui_env.snapshot([a]), gui_env.snapshot([a, new])) == [str(new)]
    assert gui_env.changes(gui_env.snapshot([a, new]), gui_env.snapshot([a])) == [str(new)]


def test_changes_sees_the_same_bytes_written_again(tmp_path):
    """napari rewrites its settings whole on a window close, often with no new values; a write is still a write."""
    a = tmp_path / "a"
    a.write_text("1")
    before = gui_env.snapshot([a])
    stat = os.stat(a)
    os.utime(a, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    assert gui_env.changes(before, gui_env.snapshot([a])) == [str(a)]


@pytest.fixture
def fake_home(monkeypatch, tmp_path):
    """A profile of this test's own. ``Path.home()`` reads USERPROFILE on Windows and HOME elsewhere."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return tmp_path / "home"


def test_profile_paths_sees_a_dot_folder_and_the_recent_list(fake_home, tmp_path):
    """The venv's own settings live in ``.venv_<hash>``, and glob's ``*`` skips a leading dot. Missing that folder
    would leave the tripwire blind to the file a venv run is most likely to rewrite."""
    local = tmp_path / "local"
    for name in (".venv_abc", "Python314_def"):
        (local / "napari" / name).mkdir(parents=True)
        (local / "napari" / name / "settings.yaml").write_text("x")
    (local / "napari" / "Cache").mkdir()
    assert sorted(gui_env.profile_paths()) == sorted(
        [str(local / "napari" / ".venv_abc" / "settings.yaml"),
         str(local / "napari" / "Python314_def" / "settings.yaml"),
         str(fake_home / ".raman_cell_explorer" / "recent.json")])


def test_profile_paths_with_no_napari_folder_still_watches_the_recent_list(fake_home):
    assert gui_env.profile_paths() == [str(fake_home / ".raman_cell_explorer" / "recent.json")]


def test_changes_names_a_file_appearing_in_a_new_subfolder_of_the_explorer_folder(fake_home):
    """That folder holds more than the recent list: the model cache now, the Zoom Figure recovery copies next (design
    section 9.1). Here it has no recent list yet, which is still watched, so a snapshot sees one appear."""
    ours = fake_home / ".raman_cell_explorer"
    (ours / "models").mkdir(parents=True)
    (ours / "models" / "nucleus.ckpt").write_text("weights")
    paths = gui_env.profile_paths()
    assert sorted(paths) == [str(ours / "models" / "nucleus.ckpt"), str(ours / "recent.json")]
    before = gui_env.snapshot(paths)
    copy = ours / "recovery" / "figure.json"
    copy.parent.mkdir()
    copy.write_text("{}")
    assert gui_env.changes(before, gui_env.snapshot(gui_env.profile_paths())) == [str(copy)]


def test_a_folder_given_to_snapshot_is_covered_file_by_file(tmp_path):
    """A ``.rexp`` is a folder, and the design has the tripwire check any one given (section 9.1)."""
    rexp = tmp_path / "experiment.rexp"
    (rexp / "wells").mkdir(parents=True)
    top, deep = rexp / "experiment.json", rexp / "wells" / "A1.npz"
    top.write_text("1")
    deep.write_text("1")
    before = gui_env.snapshot([rexp])
    assert sorted(before) == sorted([str(top), str(deep)])
    deep.write_text("22")
    assert gui_env.changes(before, gui_env.snapshot([rexp])) == [str(deep)]
    shutil.rmtree(rexp)
    assert gui_env.changes(before, gui_env.snapshot([rexp])) == sorted([str(top), str(deep)])


def test_a_folder_the_walk_cannot_read_stops_the_snapshot(monkeypatch, tmp_path):
    """``os.walk`` passes over a folder it cannot list without a word, and a blind spot would read as all clear."""
    (tmp_path / "locked").mkdir()
    real_scandir = os.scandir

    def refuse_one(path):
        if os.path.basename(path) == "locked":
            raise PermissionError(path)
        return real_scandir(path)
    monkeypatch.setattr(os, "scandir", refuse_one)
    with pytest.raises(PermissionError):
        gui_env.snapshot([tmp_path])


def test_end_now_gives_its_code_and_runs_nothing_on_the_way_out(tmp_path):
    """A hard exit's detaches read an access violation with a QApplication alive, and a harness's verdict is on disk by then. This one has none to run."""
    code = ("import atexit; from raman.app import gui_env; atexit.register(print, 'TEARDOWN'); print('SAID', flush=True); gui_env.end_now(7)")
    env = {**os.environ, "PYTHONPATH": os.path.dirname(os.path.dirname(raman.__file__))}
    done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, env=env, timeout=60)
    assert done.returncode == 7 and "SAID" in done.stdout and "TEARDOWN" not in done.stdout
