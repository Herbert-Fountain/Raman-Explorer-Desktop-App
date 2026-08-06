"""setup_cellpose3_env.py — build the cellpose-3 sidecar environment for the "cyto3" segmentation model.

The desktop app runs cellpose 4 (cellpose-SAM). cyto3 — which segments spindly fibroblasts markedly
better on this project's brightfield — is a cellpose-3 model and CANNOT be loaded by cellpose 4 (the two
share the import name ``cellpose`` and cannot coexist in one interpreter). So cyto3 runs in a separate
process against a small cellpose-3 virtual environment, the *sidecar*, created here.

    python tools/setup_cellpose3_env.py

The sidecar is created with ``--system-site-packages`` so it REUSES the app interpreter's already-present
torch (the CUDA build that supports your GPU) — no multi-gigabyte torch re-download, and cyto3 gets the
GPU. Only cellpose 3 itself is installed into it (``--no-deps``). The venv's own ``cellpose`` (v3) shadows
the reused site-packages' ``cellpose`` (v4), so ``import cellpose`` there is v3. Idempotent: re-running
verifies an existing env and reinstalls cellpose 3 only if needed.

Run this with the SAME interpreter that runs the app (so the reused torch is the one the app uses):
that is why it defaults to ``sys.executable`` as the base interpreter.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

# Import path setup so this runs as a plain script (python tools/setup_cellpose3_env.py) too.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from raman.imaging import cellpose3_env as cp3  # noqa: E402

CELLPOSE3_SPEC = "cellpose==3.1.1.2"


def _run(cmd, **kw):
    print("  $", " ".join(cmd))
    return subprocess.run(cmd, **kw)


def build(env_dir: str, base_python: str, force: bool = False) -> str:
    """Create (or verify) the sidecar venv at ``env_dir`` using ``base_python`` as the base interpreter.
    Returns the path to the sidecar's python. Raises on any step that fails."""
    py = cp3._venv_python(env_dir)
    if force and os.path.isdir(env_dir):
        import shutil
        print(f"Removing existing {env_dir} (--force)...")
        shutil.rmtree(env_dir, ignore_errors=True)
    if not os.path.isfile(py):
        print(f"Creating sidecar venv at {env_dir} (reusing {base_python}'s packages)...")
        r = _run([base_python, "-m", "venv", "--system-site-packages", env_dir])
        if r.returncode != 0 or not os.path.isfile(py):
            raise RuntimeError("venv creation failed")
    else:
        print(f"Sidecar venv already exists at {env_dir}.")

    # Is cellpose 3 already importable there? (Re-runs shouldn't reinstall.)
    probe = cp3.probe(py)
    if not probe.get("ok"):
        print(f"Installing {CELLPOSE3_SPEC} into the sidecar (--no-deps, reusing the base torch/numpy)...")
        r = _run([py, "-m", "pip", "install", CELLPOSE3_SPEC, "--no-deps", "-q"])
        if r.returncode != 0:
            raise RuntimeError("pip install of cellpose 3 failed")
        probe = cp3.probe(py)
    return py


def main(argv=None):
    ap = argparse.ArgumentParser(description="Create the cellpose-3 sidecar env for the cyto3 model.")
    ap.add_argument("--base-python", default=sys.executable,
                    help="Interpreter whose torch/numpy the sidecar reuses (default: this python).")
    ap.add_argument("--env-dir", default=cp3.default_env_dir(),
                    help="Where to create the sidecar venv (default: <project>/.cellpose3-venv).")
    ap.add_argument("--force", action="store_true", help="Delete and recreate an existing sidecar.")
    args = ap.parse_args(argv)

    try:
        py = build(args.env_dir, args.base_python, force=args.force)
    except Exception as exc:
        print(f"\nSETUP FAILED: {exc}", file=sys.stderr)
        return 2

    result = cp3.probe(py)
    if not result.get("ok"):
        print(f"\nSidecar built but cellpose 3 does not load there: {result.get('error')}", file=sys.stderr)
        return 3
    gpu = "GPU" if result.get("gpu") else "CPU (no CUDA visible - cyto3 will be slow)"
    print(f"\nOK: cellpose-3 sidecar ready: cellpose {result.get('cellpose_version')} on {gpu}")
    print(f"  interpreter: {py}")
    print("  cyto3 is now selectable as a segmentation model in Targeting Setup.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
