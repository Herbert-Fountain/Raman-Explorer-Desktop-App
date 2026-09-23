"""bundle_scale_report.py — the pixel-size report for a saved well bundle, with the path set up.

A shim over :mod:`raman.session.scale_report`, which holds the logic and the tests. Read-only: it states
every scale a bundle can offer and what its cell areas and debris cutoffs would be under each, and it
writes nothing at all. Run it as::

    python tools/bundle_scale_report.py <bundle.zip> [...] [--json]

Equivalent to ``PYTHONPATH=src python -m raman.session.scale_report <bundle.zip>``.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "src"))

from raman.session.scale_report import main   # noqa: E402  (deliberately after sys.path is set up)

if __name__ == "__main__":
    raise SystemExit(main())
