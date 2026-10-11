"""Guard: the TargetingWindow mixins' shared self-surface stays DECLARED (D6).

The six subsystem mixins (Segmentation/Acquisition/Registration/Gating/Display/
Session) read ~123 `self._X` attributes + call ~53 sibling methods that are
actually defined on OTHER mixins / the window core. `targeting_surface._TargetingSurface`
is the declared Protocol each mixin inherits under TYPE_CHECKING, so mypy can
check those accesses (previously the ~120-attribute contract was fully implicit).

This meta-test runs mypy `--check-untyped-defs` on the targeting package and
fails if ANY mixin-self `has no attribute` error remains — i.e. someone added a
`self._new_attr` without declaring it on the Protocol (a silent contract drift).
It does NOT require the package to be mypy-CLEAN (there is unrelated type debt on
non-self objects); it only pins the declared self-surface. Skipped when mypy is
not installed (it ships in the `dev` extra + runs in CI).
"""
import os
import subprocess
import sys

import pytest

pytest.importorskip("mypy")

_HERE = os.path.dirname(os.path.abspath(__file__))          # .../src
_REPO = os.path.dirname(_HERE)


def _mypy_targeting():
    env = dict(os.environ, MYPYPATH=_HERE)
    return subprocess.run(
        [sys.executable, "-m", "mypy", "--ignore-missing-imports",
         "--check-untyped-defs", "--no-error-summary",
         os.path.join("src", "raman", "targeting")],
        cwd=_REPO, env=env, capture_output=True, text=True, timeout=400).stdout


#: These two tests run mypy over a whole package in a SUBPROCESS, and they are DEVELOPER-MACHINE tests.
#: Here the ``.mypy_cache`` is warm and each takes about two seconds. On a CI runner the cache starts
#: empty and the two of them took nearly eight minutes and enough memory that the job was killed outright
#: (exit 143 at 99% of the suite, twice, on 2026-10-11) — after first being killed by the suite's own
#: ``--timeout=120``. The workflow already runs mypy itself as an advisory step, so re-running it inside
#: the suite buys CI nothing it does not already have. They are skipped there and run here, where the
#: whole suite runs before anything is merged, which is the machine this guard was written for.
_IN_CI = os.environ.get("CI", "").lower() == "true"
#: Generous even for a cold cache, for any environment that still runs them (the subprocess keeps its own
#: 400 s ceiling, so a real hang is caught either way). Registered in pyproject.toml.
_COLD_MYPY_BUDGET_S = 600


@pytest.mark.timeout(_COLD_MYPY_BUDGET_S)
@pytest.mark.skipif(_IN_CI, reason="runs mypy over a package from a cold cache: minutes and GBs on a "
                                   "runner, and the workflow type-checks separately")
def test_targeting_mixin_self_surface_is_fully_declared():
    out = _mypy_targeting()
    # a self-surface gap looks like:  ..."AcquisitionMixin" has no attribute "_x"  [attr-defined]
    gaps = [ln for ln in out.splitlines()
            if "has no attribute" in ln
            and ('Mixin"' in ln or 'TargetingWindow"' in ln)]
    assert not gaps, (
        "Undeclared self attribute(s) on the TargetingWindow mixins — add them to "
        "_TargetingSurface in src/raman/targeting/targeting_surface.py so the "
        "declared contract stays complete:\n  " + "\n  ".join(sorted(set(gaps))[:25]))


def _mypy_explore():
    env = dict(os.environ, MYPYPATH=_HERE)
    return subprocess.run(
        [sys.executable, "-m", "mypy", "--ignore-missing-imports",
         "--check-untyped-defs", "--no-error-summary",
         os.path.join("src", "raman", "app", "explore_window.py")],
        cwd=_REPO, env=env, capture_output=True, text=True, timeout=400).stdout


@pytest.mark.timeout(_COLD_MYPY_BUDGET_S)
@pytest.mark.skipif(_IN_CI, reason="runs mypy over a package from a cold cache: minutes and GBs on a "
                                   "runner, and the workflow type-checks separately")
def test_explore_window_self_surface_is_fully_declared():
    """ExploreWindow is a single class, so mypy already resolves its self-surface;
    this pins that it STAYS resolvable (0 'ExploreWindow has no attribute') as the
    declared attribute block is maintained — the Explore half of the D6 contract."""
    out = _mypy_explore()
    gaps = [ln for ln in out.splitlines()
            if "has no attribute" in ln and 'ExploreWindow"' in ln]
    assert not gaps, (
        "Undeclared self attribute(s) on ExploreWindow — declare them in the D6 "
        "attribute block at the top of explore_window.py:\n  "
        + "\n  ".join(sorted(set(gaps))[:25]))
