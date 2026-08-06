"""cellpose3_env.py — locate the cellpose-3 *sidecar* interpreter.

The app ships with cellpose 4 (cellpose-SAM). cellpose 4 physically cannot run the older CNN zoo models
(``cyto3`` etc.): it ignores ``model_type`` and its ViT weights are incompatible with the CNN weights.
Measured on this project's data, ``cyto3`` (given its auto-estimated diameter) segments spindly
fibroblasts markedly better than cellpose-SAM — whole elongated cells instead of transverse fragments —
so the app offers it as an alternative model. Because the two cellpose versions share the import name
``cellpose`` and cannot coexist in one interpreter, ``cyto3`` runs in a SEPARATE process against a
cellpose-3 virtual environment: the *sidecar*. This module only finds and vets that interpreter; the
actual run lives in :mod:`raman.imaging.cellpose3_worker`.

Discovery order (first hit wins):
  1. ``$RAMAN_CELLPOSE3_PYTHON`` — an explicit interpreter path (advanced / CI override).
  2. ``<project_root>/.cellpose3-venv/`` — the location :mod:`tools.setup_cellpose3_env` creates.

Nothing here creates or downloads anything; a missing sidecar is a normal, reported state, not an error.
"""
from __future__ import annotations

import os
import subprocess
import sys

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("cellpose3_env")

#: Name of the sidecar venv directory under the project root.
ENV_DIRNAME = ".cellpose3-venv"

#: The one command that builds the sidecar. Shown to the operator whenever cyto3 is asked for but the
#: sidecar is absent, and repeated in the setup tool itself so the two never drift.
SETUP_COMMAND = "python tools/setup_cellpose3_env.py"

SETUP_HINT = (
    "cyto3 runs in a separate cellpose-3 environment (the app itself uses cellpose-SAM, which cannot "
    f"load cyto3). It is not set up yet — run:\n    {SETUP_COMMAND}\nthen try again."
)


def _venv_python(env_dir: str) -> str:
    """The interpreter path inside a venv at ``env_dir`` for this OS (Scripts on Windows, bin elsewhere)."""
    if os.name == "nt":
        return os.path.join(env_dir, "Scripts", "python.exe")
    return os.path.join(env_dir, "bin", "python")


def default_env_dir(root: "str | os.PathLike | None" = None) -> str:
    """The default sidecar venv directory: ``<root>/.cellpose3-venv``.

    ``root`` defaults to the project root inferred from this file's location (``src/raman/imaging`` →
    three levels up), so it resolves the same whether the app runs from a checkout or is launched from
    another working directory."""
    if root is None:
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    return os.path.join(str(root), ENV_DIRNAME)


def cellpose3_python(root: "str | os.PathLike | None" = None) -> "str | None":
    """Path to the cellpose-3 sidecar interpreter, or ``None`` if no candidate EXISTS on disk.

    Checks ``$RAMAN_CELLPOSE3_PYTHON`` first (used as-is when it points at a real file), then the default
    ``.cellpose3-venv`` location. Existence only — this does not confirm cellpose 3 is importable there;
    :func:`probe` does that. Kept cheap so it can gate a menu without launching a process."""
    override = os.environ.get("RAMAN_CELLPOSE3_PYTHON")
    if override:
        return override if os.path.isfile(override) else None
    cand = _venv_python(default_env_dir(root))
    return cand if os.path.isfile(cand) else None


def probe(python_path: str, timeout: float = 60.0) -> dict:
    """Run the candidate interpreter and report whether it can actually segment with cyto3.

    Returns ``{"ok": bool, "cellpose_version": str|None, "gpu": bool, "error": str|None}``. ``ok`` means
    cellpose 3.x imported AND exposes the v3 ``models.Cellpose`` class (the one that loads cyto3); a
    cellpose-4 interpreter fails this check, which is the point — it guards against pointing the sidecar
    at the app's own env by mistake. Never raises: a bad path/timeout/crash comes back as ``ok=False``
    with the reason in ``error``, because the caller is deciding whether to offer a menu item, not
    handling an exception."""
    check = (
        "import json,sys\n"
        "out={'ok':False,'cellpose_version':None,'gpu':False,'error':None}\n"
        "try:\n"
        "    import cellpose\n"
        "    out['cellpose_version']=getattr(cellpose,'version',getattr(cellpose,'__version__','?'))\n"
        "    from cellpose import models,core\n"
        "    out['gpu']=bool(core.use_gpu())\n"
        "    out['ok']=hasattr(models,'Cellpose')\n"
        "    if not out['ok']: out['error']='not a cellpose-3 interpreter (no models.Cellpose)'\n"
        "except Exception as e:\n"
        "    out['error']=f'{type(e).__name__}: {e}'\n"
        "print('@@PROBE '+json.dumps(out))\n"
    )
    try:
        proc = subprocess.run([python_path, "-c", check], capture_output=True, text=True, timeout=timeout)
    except Exception as exc:  # missing file, permission, timeout
        return {"ok": False, "cellpose_version": None, "gpu": False, "error": f"{type(exc).__name__}: {exc}"}
    import json
    for line in (proc.stdout or "").splitlines():
        if line.startswith("@@PROBE "):
            try:
                return json.loads(line[len("@@PROBE "):])
            except Exception:
                break
    return {"ok": False, "cellpose_version": None, "gpu": False,
            "error": (proc.stderr or proc.stdout or "no probe output").strip()[-400:]}


def available(root: "str | os.PathLike | None" = None) -> bool:
    """True iff a sidecar interpreter exists AND probes as a working cellpose-3 install."""
    py = cellpose3_python(root)
    return bool(py) and probe(py).get("ok", False)
