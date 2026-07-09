"""Durable GUI golden-image regression (roadmap: GUI harness).

Boots the real app with a real session (via gui_capture), then checks each rendered panel + the napari
canvas against committed goldens. Two golden kinds per panel:
  * TEXT goldens (`gui_golden/<name>.tree.txt`) — the widget hierarchy + input values. Tiny, diff cleanly
    in git, and catch the regressions UI-code changes actually cause (a widget moved/renamed/disappeared,
    a default value changed). The PRIMARY signal.
  * IMAGE goldens (`gui_golden/<name>.png`, downscaled to width 1000) — a visual backstop incl. the GL
    canvas. Renders are pixel-deterministic on a given machine (verified), so a tight tolerance holds.

This suite REQUIRES a real desktop (native Qt platform + GL) and a real session bundle, and is slow
(~30s app boot), so it is SKIPPED unless ``RAMAN_GUI_GOLDEN=1`` — the fast `pytest src` unit suite stays
headless-safe and green everywhere. Regenerate goldens intentionally with ``RAMAN_GUI_BLESS=1``.
On drift it writes the actual render + an amplified diff heatmap to a temp dir and prints the path.
"""
import os
import shutil
import tempfile

import numpy as np
import pytest

HERE = os.path.dirname(__file__)
REPO = os.path.dirname(HERE)
GOLDEN_DIR = os.path.join(HERE, "gui_golden")
DEFAULT_SESSION = os.path.join(REPO, "data", "targeting", "sessions", "Save_Session_21_Date_7_7_26.zip")
SESSION = os.environ.get("RAMAN_GUI_SESSION", DEFAULT_SESSION)

IMAGE_TARGETS = ["targeting_setup", "explore", "results", "help", "napari_canvas"]
TEXT_TARGETS = ["targeting_setup", "explore", "results", "help"]   # canvas has no widget tree
GOLDEN_WIDTH = 1000
# Tolerances — renders are byte-identical across runs; downscaling adds only tiny resample noise.
TOL_MEAN = 1.0        # mean abs pixel diff (0-255)
TOL_FRAC_GT25 = 0.001  # fraction of pixels differing by > 25

_BLESS = os.environ.get("RAMAN_GUI_BLESS") == "1"

pytestmark = pytest.mark.skipif(
    os.environ.get("RAMAN_GUI_GOLDEN") != "1",
    reason="GUI golden suite needs a real desktop (native platform + GL) and is slow; set "
           "RAMAN_GUI_GOLDEN=1 to run (RAMAN_GUI_BLESS=1 to (re)generate goldens).",
)


def _downscaled(path, width=GOLDEN_WIDTH):
    from PIL import Image
    im = Image.open(path).convert("RGB")
    h = max(1, int(im.height * (width / im.width)))
    return np.asarray(im.resize((width, h), Image.LANCZOS))


@pytest.fixture(scope="module")
def _rendered(tmp_path_factory):
    if not os.path.exists(SESSION):
        pytest.skip(f"session bundle not found: {SESSION} (set RAMAN_GUI_SESSION)")
    import subprocess
    import sys
    out = str(tmp_path_factory.mktemp("gui_render"))
    # Run the capture in a CLEAN subprocess with QT_QPA_PLATFORM removed, so the child gets the NATIVE
    # platform (real fonts + GL) regardless of conftest's offscreen default in this pytest process.
    env = dict(os.environ)
    env.pop("QT_QPA_PLATFORM", None)
    env.pop("QT_OPENGL", None)
    r = subprocess.run(
        [sys.executable, os.path.join(HERE, "gui_capture.py"), "--session", SESSION, "--out", out],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        pytest.fail(f"gui_capture failed (rc={r.returncode}):\n{r.stdout[-2000:]}\n{r.stderr[-1500:]}")
    missing = [n for n in IMAGE_TARGETS if not os.path.exists(os.path.join(out, f"{n}.png"))]
    if missing:
        pytest.fail(f"capture missing outputs {missing}:\n{r.stdout[-1500:]}")
    return out


@pytest.mark.parametrize("name", IMAGE_TARGETS)
def test_image_golden(_rendered, name):
    actual = os.path.join(_rendered, f"{name}.png")
    assert os.path.exists(actual), f"{name}.png not rendered"
    os.makedirs(GOLDEN_DIR, exist_ok=True)
    golden = os.path.join(GOLDEN_DIR, f"{name}.png")
    a = _downscaled(actual)
    if _BLESS or not os.path.exists(golden):
        from PIL import Image
        Image.fromarray(a).save(golden, "PNG", optimize=True)
        pytest.skip(f"blessed image golden {name}")
    g = _downscaled(golden)
    if a.shape != g.shape:
        pytest.fail(f"{name}: shape {a.shape} vs golden {g.shape}")
    d = np.abs(a.astype(np.int16) - g.astype(np.int16))
    mean, frac = float(d.mean()), float((d > 25).mean())
    if mean > TOL_MEAN or frac > TOL_FRAC_GT25:
        dd = os.path.join(tempfile.gettempdir(), "raman_gui_golden_diffs")
        os.makedirs(dd, exist_ok=True)
        from PIL import Image
        Image.fromarray(a).save(os.path.join(dd, f"{name}.actual.png"))
        heat = np.clip(d.sum(axis=2) * 3, 0, 255).astype(np.uint8)
        Image.fromarray(heat).save(os.path.join(dd, f"{name}.diff.png"))
        pytest.fail(f"{name} image drift: mean={mean:.3f} frac>25={frac*100:.4f}% — see {dd}")


@pytest.mark.parametrize("name", TEXT_TARGETS)
def test_text_golden(_rendered, name):
    actual = os.path.join(_rendered, f"{name}.tree.txt")
    assert os.path.exists(actual), f"{name}.tree.txt not rendered"
    os.makedirs(GOLDEN_DIR, exist_ok=True)
    golden = os.path.join(GOLDEN_DIR, f"{name}.tree.txt")
    with open(actual, encoding="utf-8") as f:
        got = f.read().rstrip()
    if _BLESS or not os.path.exists(golden):
        with open(golden, "w", encoding="utf-8") as f:
            f.write(got + "\n")
        pytest.skip(f"blessed text golden {name}")
    with open(golden, encoding="utf-8") as f:
        want = f.read().rstrip()
    if got != want:
        import difflib
        diff = "\n".join(list(difflib.unified_diff(
            want.splitlines(), got.splitlines(), "golden", "actual", lineterm=""))[:60])
        pytest.fail(f"{name} widget-tree drift:\n{diff}")
