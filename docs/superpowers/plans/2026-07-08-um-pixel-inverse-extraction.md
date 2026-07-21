# µm↔pixel inverse extraction + dedup (roadmap P1) — implementation plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **For agentic workers:** characterize-before-refactor. TDD the pure function first (golden =
> exact inverse), THEN replace the two duplicated call sites. Steps use `- [ ]` checkboxes.

**Goal:** Replace the point-transform inverse (stage µm → BF pixel) that is **reimplemented
identically at two closure sites** (`napari_explorer.py` `_um_to_xy` at ~:10253 and ~:10386) with a
single pure `registration.apply_inverse_similarity(t, pts)`, pinned by a golden test as the exact
inverse of `registration.apply_similarity` across all flip/rotation cases.

**Why (roadmap §Phase 0 · P1):** this is the exported-overlay positioning math (scientifically
load-bearing). Two hand-maintained copies of an algebraic inverse will drift; a single tested
primitive removes that hazard and gives the overlay math a regression net. Independent of the E11
shim work (touches `registration.py` + two `napari_explorer.py` closures only).

**Verified facts (2026-07-08):**
- The forward `apply_similarity` (registration.py:114) applies `_apply_flip` (source-side mirror,
  **(H, W)** convention, :84) BEFORE the complex map `w = a·z + b`. Mirror is an involution.
- Both closures invert it as `z = (w − b)/a` then re-apply the same flip inline with `H, W =
  source_size` — **behaviour-consistent with `_apply_flip`**. They are byte-identical in logic
  (only comments differ).
- `test_registration.py::test_apply_then_analytic_inverse_is_identity` (:86) already checks the
  no-flip inverse **inline** — there is no shared inverse function yet.
- **Out of scope / do NOT touch:** `warp_image_into_target_frame` (:150) unpacks `W, H =
  t.source_size` (opposite convention) — the separately-flagged image-warp transposition. It is a
  different function with possibly-legacy callers; leave it for its own task. (Note it in the
  notebook entry so the inconsistency stays visible.)

**Home decision:** `registration.apply_inverse_similarity` (NOT the roadmap's suggested
`landmark_fit.stage_um_to_pixel`) — it is the algebraic inverse of `apply_similarity`, operates on a
`registration.Similarity`, and needs the registration-private `_apply_flip`; it belongs beside its
forward twin so there is exactly one flip convention. The closures import and call it.

**Tech stack:** pure numpy, pytest. No new deps.
**Commit trailer:** `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`.

---

## Task A — `registration.apply_inverse_similarity` + golden tests  *(pure, additive, no launch)*

**Files:** `src/registration.py`, `src/test_registration.py`.

- [ ] **A1 — Failing golden tests** (append to `src/test_registration.py`). Pin the exact-inverse
  property in BOTH directions for every flip case + rotation/scale/translation:

```python
def test_apply_inverse_similarity_is_exact_inverse_all_flips():
    import numpy as np
    from registration import Similarity, apply_similarity, apply_inverse_similarity
    pts = np.array([[0.0, 0.0], [10.0, 3.0], [4.5, 9.0], [7.0, 7.0]])
    size = (12, 20)   # (H, W)
    for flip in (None, "x", "y"):
        for a in (1.0 + 0j, 0.5 * np.exp(1j * 0.7), 2.0 * np.exp(1j * np.pi)):
            t = Similarity(a=a, b=complex(3.0, -4.0), flip_axis=flip,
                           source_size=(size if flip else None))
            fwd = apply_similarity(t, pts)
            back = apply_inverse_similarity(t, fwd)
            np.testing.assert_allclose(back, pts, atol=1e-9)
            # and the other direction (target -> source -> target)
            np.testing.assert_allclose(apply_similarity(t, apply_inverse_similarity(t, fwd)),
                                       fwd, atol=1e-9)


def test_apply_inverse_similarity_matches_the_old_closure_formula():
    # Behaviour-lock: the extracted function reproduces the exact per-point result the two
    # _um_to_xy closures produced (z=(w-b)/a then unflip with H,W = source_size).
    import numpy as np
    from registration import Similarity, apply_inverse_similarity
    t = Similarity(a=0.8 * np.exp(1j * 0.3), b=complex(5.0, 2.0),
                   flip_axis="y", source_size=(15, 25))
    x_um, y_um = 11.0, -6.0
    z = (complex(x_um, y_um) - t.b) / t.a
    H, W = t.source_size
    exp = np.array([z.real, (H - 1) - z.imag])   # closure's inline 'y' flip
    got = apply_inverse_similarity(t, np.array([[x_um, y_um]]))[0]
    np.testing.assert_allclose(got, exp, atol=1e-9)


def test_apply_inverse_similarity_requires_size_for_flip_and_shape():
    import numpy as np
    from registration import Similarity, apply_inverse_similarity
    t = Similarity(a=1 + 0j, b=0 + 0j, flip_axis="x", source_size=None)
    try:
        apply_inverse_similarity(t, np.array([[1.0, 2.0]]))
    except ValueError:
        pass
    else:
        raise AssertionError("flip without source_size must raise (mirrors _apply_flip)")
    # no-flip: shape preserved, returns (N,2)
    t2 = Similarity(a=1 + 0j, b=0 + 0j)
    out = apply_inverse_similarity(t2, np.array([[1.0, 2.0], [3.0, 4.0]]))
    assert out.shape == (2, 2)
```

- [ ] **A2 — Run, verify RED** (`ImportError: cannot import name 'apply_inverse_similarity'`).
  `python -m pytest src/test_registration.py -q`

- [ ] **A3 — Implement in `src/registration.py`** (add right after `apply_similarity`):

```python
def apply_inverse_similarity(t: Similarity, pts: np.ndarray) -> np.ndarray:
    """Map (N,2) TARGET points -> (N,2) SOURCE points — the exact inverse of
    :func:`apply_similarity`.

    Forward is ``target = a·mirror(source) + b`` (mirror = _apply_flip, applied source-side
    BEFORE the complex map). So the inverse is ``mirror(source) = (target − b)/a`` then unmirror;
    because a mirror is its own inverse, unmirror == the same ``_apply_flip``. Reusing _apply_flip
    keeps ONE flip convention shared with the forward path (source_size = (H, W))."""
    pts = np.asarray(pts, float)
    w = pts[:, 0] + 1j * pts[:, 1]
    z = (w - t.b) / t.a
    src_f = np.column_stack([z.real, z.imag])
    return _apply_flip(src_f, t.flip_axis, t.source_size)
```

- [ ] **A4 — Run, verify GREEN** (new tests + existing registration tests pass).
- [ ] **A5 — Full suite. Commit.**

```
feat(registration): apply_inverse_similarity (exact inverse of apply_similarity) + golden (P1a)
```

---

## Task B — Replace the two `_um_to_xy` closures  *(behaviour-preserving; low-risk launch note)*

**File:** `src/napari_explorer.py`. Both closures compute a single point; the shared function is
vectorized, so call it with a 1-row array and take row 0.

- [ ] **B1 — Site 1 (~:10253, pointlist export "Run" path).** Replace the `def _um_to_xy(...)` body
  with a call to `registration.apply_inverse_similarity(_fwd, [[x_um, y_um]])[0]`, keeping the
  `(float(x), float(y))` tuple return and the surrounding comment about computing the inverse
  algebraically. Add `from registration import apply_inverse_similarity as _apinv` in that scope
  (or reuse the existing `from registration import ...` local import already present at ~:10251).
- [ ] **B2 — Site 2 (~:10386, pointlist load/preview path).** Same replacement.
- [ ] **B3 — Verify headless:** `python -m py_compile`; `ast.parse`; `python -m pytest src -q`
  (unchanged count + the 3 new registration tests). The overlay-dot math is now golden-covered; the
  GUI path (pointlist export/load) is exercised only in the skipped dock tests.
- [ ] **B4 — Commit.**

```
refactor(overlay): dedup the two _um_to_xy inverse closures via apply_inverse_similarity (P1b)
```

- [ ] **B5 — Notebook + roadmap.** Add a brief `RESEARCH_NOTEBOOK.md` entry (registration/overlay
  math: single tested inverse primitive, exact-inverse guarantee, behaviour-preserving; note the
  still-open `warp_image_into_target_frame` (H,W) transposition as separate). Tick roadmap P1;
  Progress-log entry. **Optional light launch-verify (very low risk, math is golden-identical):** run
  a pointlist export, confirm the overlay dots land on the same cells as before.

---

## Self-review
- **Spec coverage:** the exact-inverse golden (A1, all flips + both directions), the
  behaviour-lock vs the old closure formula (A1), the flip-requires-size guard (A1); dedup of both
  sites (B1/B2). Warp transposition explicitly out of scope (noted, not touched).
- **Risk gradient:** A pure/additive/no-launch → B behaviour-preserving dedup (golden-covered;
  optional visual check). Never changes the math — reuses `_apply_flip` (the forward path's own
  convention), so the round-trip is consistent by construction.
- **Placeholder scan:** none — A carries complete code; B carries exact anchors.
