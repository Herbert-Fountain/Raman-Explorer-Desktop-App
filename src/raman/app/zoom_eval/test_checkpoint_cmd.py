"""``tools/zoomfigure_html/run_checkpoint.cmd`` finds the Python it runs under from where it sits: a worktree under ``.claude\\worktrees`` borrows
the main checkout's ``.venv``, and a checkout with a ``.venv`` of its own uses that. Run here through ``cmd.exe`` on a tree made for the test, with the
launch replaced by an echo of the Python it chose, so nothing starts and nothing of the operator's is read."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

_CMD = Path(__file__).resolve().parents[4] / "tools" / "zoomfigure_html" / "run_checkpoint.cmd"
_PYTHON = Path(".venv") / "Scripts" / "python.exe"

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="a .cmd file runs under cmd.exe")


def _planted(tree, venv_in):
    """The script copied under ``tree``, launching nothing and pausing on nothing, beside an empty python.exe under ``venv_in``."""
    where = tree / "tools" / "zoomfigure_html"
    where.mkdir(parents=True)
    lines = []
    for line in _CMD.read_text(encoding="ascii").splitlines():
        if "raman.app.napari_explorer" in line:
            line = 'echo LAUNCH "%PY%"'
        if "pause" in line.split():
            continue
        lines.append(line)
    script = where / "run_checkpoint.cmd"
    script.write_text("\n".join(lines) + "\n", encoding="ascii")
    (venv_in / _PYTHON).parent.mkdir(parents=True)
    (venv_in / _PYTHON).write_bytes(b"")
    return script


def _run(script, tmp_path):
    """Exit code and what it printed. TEMP and LOCALAPPDATA point into the test's folder, so it reads and writes nothing of the operator's."""
    env = {**os.environ, "TEMP": str(tmp_path / "temp"), "TMP": str(tmp_path / "temp"), "LOCALAPPDATA": str(tmp_path / "local")}
    (tmp_path / "temp").mkdir(exist_ok=True)
    done = subprocess.run(["cmd.exe", "/d", "/c", str(script)], capture_output=True, text=True, stdin=subprocess.DEVNULL, env=env, timeout=60)
    return done.returncode, done.stdout


def test_a_worktree_borrows_the_main_checkouts_venv(tmp_path):
    main = tmp_path / "main"
    code, said = _run(_planted(main / ".claude" / "worktrees" / "wt", venv_in=main), tmp_path)
    assert code == 0 and f'LAUNCH "{main / _PYTHON}"' in said, said


def test_a_checkout_with_a_venv_of_its_own_uses_it(tmp_path):
    main = tmp_path / "main"
    code, said = _run(_planted(main, venv_in=main), tmp_path)
    assert code == 0 and f'LAUNCH "{main / _PYTHON}"' in said, said


def test_with_no_venv_it_names_both_places_it_looked(tmp_path):
    main = tmp_path / "main"
    code, said = _run(_planted(main, venv_in=tmp_path / "elsewhere"), tmp_path)
    assert code == 1 and "LAUNCH" not in said, said
    assert said.count(str(_PYTHON)) == 2 and str(main / _PYTHON) in said and "worktree" in said, said
