"""Guard against CROSS-SESSION STATE CARRYOVER — a restore step that assigns ``self._state[k]``
only when the incoming payload happens to carry ``k``.

``_state`` is ONE :class:`~raman.core.app_state.AppState` for the whole run, mutated IN PLACE on
every session open. ``session_io`` leaves a bundle member ``None`` BOTH when it is absent and when
its decode raised and was swallowed. So::

    if bundle.get("x") is not None:
        self._state["x"] = bundle["x"]

does not mean "restore x" — it means "keep whatever the PREVIOUSLY-OPEN session left in x", silently
and with no error. Four instances of exactly this shape were found and fixed on 2026-07-20/21, three
of them scientific: the segmentation ``labels`` mask (the analysis build derives cell membership,
centroids and areas from it), the ``mosaic_cells`` list, the ``nucleus_mask`` (what the Ask tab's
Nuclear-vs-Cytoplasm paired test labels every measured point against) and ``nucleus_cell_status``
(what "Exclude cells with no nucleus" drops cells by — an exclusion removes that cell's Raman from
every downstream statistic). See ``raman/targeting/test_session_carryover.py`` for the behavioural
counterparts; this file exists so the NEXT instance cannot be added silently.

Running it the first time found SIX more, all live and all fixed the same day: the FL gates (which
decide cell inclusion), the FL rotation (which the interactive FL load re-applies to the next tiff,
putting every per-cell readout on the wrong pixels), the blank spots and their ids (the mean-blank
acquisition targets, i.e. the co-primary RAW arm's subtrahend), the exported point-list path (which
names measured spectra by the *other* session's cells) and both acquired-point display caches. The
save side is what makes them reachable: ``session_io`` writes each JSON member only
``if data.get(key):``, so an EMPTY gate/blank/polygon list is never written and comes back
indistinguishable from a missing one.

How the restore paths are found — structurally, never a hand-maintained list:

* every ``_restore_*`` method in the ``raman/targeting`` module family (the naming convention
  ``_apply_session`` dispatches through), so a new restorer is covered the moment it is written;
* plus ``_apply_session`` itself, the orchestrator;
* plus the transitive closure of the ``self._apply_*(...)`` helpers those delegate to. This is how
  ``_apply_bf_loaded`` — which IS the whole body of ``_restore_bf``, and which the 4th instance hid
  in — enters the set without being named here.

What counts as a payload guard: an ``if`` whose test mentions a REQUIRED positional parameter of the
function (``bundle`` / ``manifest`` / ``disp`` / ``res`` / ``names`` / ``path``) or any local
transitively assigned from one. Parameters that carry a DEFAULT are caller options, not payload
(``_apply_fl_loaded(..., clear_readouts=True)`` is a deliberate switch, not an absent member), so
they are excluded. Both the ``is not None`` and the bare-truthiness forms are caught, as is the
guard-clause form (``if not bundle.get(x): return`` followed by the assignment).

A write is flagged only if the same key is not also assigned somewhere OUTSIDE that guarded region
in the same function — so the ``clear-first, then restore if present`` idiom the fixed restorers use
(``band_results``, ``tsne_gif_store``, ``sensor_placement``) passes, and so does an if/else that
assigns on both branches (``_restore_landmarks``).

Known limits, stated so nobody reads a green run as more than it is:
  * a MISSING reset is a sibling bug class with no syntactic shape (``background_spectrum``, the 5th
    instance, was one) — this guard cannot see it;
  * a write through an alias (``_fl = self._state.get("fl"); _fl["stack"] = None``) is not a
    ``self._state[...]`` target and is not seen;
  * "assigned elsewhere in the function" is textual, not ordered; a reset placed AFTER the
    conditional would still exempt it. Cross-METHOD resets are not inferred at all — they go in
    ``_ALLOWED`` with the resetting method named.
"""
import ast
import glob
import os

# Restore-path seeds that are not named ``_restore_*``. ``_apply_session`` is the orchestrator every
# ``_restore_*`` hangs off; the ``_apply_*`` helpers it reaches are discovered from it, not listed.
_SEED = "_apply_session"


# --------------------------------------------------------------------------------------------------
# Structural discovery of the restore call graph
# --------------------------------------------------------------------------------------------------

def _targeting_modules():
    """Every non-test module of the targeting family, located via the package (not this file's path)."""
    import raman
    root = os.path.join(os.path.dirname(raman.__file__), "targeting")
    return [p for p in sorted(glob.glob(os.path.join(root, "*.py")))
            if not os.path.basename(p).startswith(("test_", "conftest"))]


def _functions():
    """``{name: [(path, source, FunctionDef), ...]}`` over the targeting family."""
    out = {}
    for path in _targeting_modules():
        src = open(path, encoding="utf-8").read()
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out.setdefault(node.name, []).append((path, src, node))
    return out


def _self_calls(fn):
    """The ``self.<name>(...)`` methods called anywhere inside ``fn``."""
    return {n.func.attr for n in ast.walk(fn)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and isinstance(n.func.value, ast.Name) and n.func.value.id == "self"}


def _restore_path_names(funcs):
    """The restore call graph: every ``_restore_*`` + ``_apply_session`` + the ``_apply_*`` helpers
    they transitively delegate to."""
    names = {n for n in funcs if n.startswith("_restore_")}
    if _SEED in funcs:
        names.add(_SEED)
    frontier = set(names)
    while frontier:
        for _p, _s, fn in funcs.get(frontier.pop(), []):
            for callee in _self_calls(fn):
                if callee.startswith("_apply_") and callee in funcs and callee not in names:
                    names.add(callee)
                    frontier.add(callee)
    return names


# --------------------------------------------------------------------------------------------------
# The hazard shape
# --------------------------------------------------------------------------------------------------

def _bound_names(target):
    """The names an assignment target REBINDS. A subscript/attribute target mutates an existing
    object instead — ``self._state["fl"]["stack"] = stack`` must not make ``self`` payload-derived,
    which would then treat every ``if`` mentioning ``self`` as a payload guard."""
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, (ast.Tuple, ast.List)):
        return set().union(*(_bound_names(e) for e in target.elts)) if target.elts else set()
    if isinstance(target, ast.Starred):
        return _bound_names(target.value)
    return set()


def _payload_names(fn):
    """Names carrying the incoming payload: the REQUIRED positional parameters (a parameter with a
    default is a caller option, not an absent bundle member) plus everything transitively assigned
    from one."""
    args = fn.args
    positional = args.posonlyargs + args.args
    required = positional[:len(positional) - len(args.defaults)] if args.defaults else positional
    names = {a.arg for a in required if a.arg != "self"}
    grew = True
    while grew:
        grew = False
        for node in ast.walk(fn):
            if isinstance(node, ast.Assign) and any(
                    isinstance(x, ast.Name) and x.id in names for x in ast.walk(node.value)):
                for target in node.targets:
                    for bound in _bound_names(target) - names:
                        names.add(bound)
                        grew = True
    return names


def _state_writes(node):
    """``[(dotted_key, stmt)]`` for every assignment whose target is ``self._state[...]``, including
    nested writes such as ``self._state["fl"]["gates"]`` (reported as ``fl.gates``, so a nested key
    can be allowed on its own rather than blanket-allowing its parent)."""
    out = []
    for stmt in ast.walk(node):
        if isinstance(stmt, ast.Assign):
            targets = stmt.targets
        elif isinstance(stmt, (ast.AugAssign, ast.AnnAssign)):
            targets = [stmt.target]
        else:
            continue
        for target in targets:
            parts, cur = [], target
            while isinstance(cur, ast.Subscript):
                parts.append(cur.slice.value if isinstance(cur.slice, ast.Constant) else "*")
                cur = cur.value
            if (parts and isinstance(cur, ast.Attribute) and cur.attr == "_state"
                    and isinstance(cur.value, ast.Name) and cur.value.id == "self"):
                out.append((".".join(str(p) for p in reversed(parts)), stmt))
    return out


def _stmt_lists(fn):
    """Every statement LIST in the function body (so guard clauses can be spotted per block)."""
    lists = [fn.body]
    for node in ast.walk(fn):
        for attr in ("body", "orelse", "finalbody"):
            block = getattr(node, attr, None)
            if isinstance(block, list) and block and isinstance(block[0], ast.stmt) and block is not fn.body:
                lists.append(block)
    return lists


def _guarded_regions(fn, payload):
    """``[(test_source_node, {id(node) in the region})]`` for each payload-guarded region: the body
    of an ``if <payload…>:``, and — when such an ``if`` is a guard clause that always leaves the
    block — the statements that FOLLOW it."""
    regions = []

    def _ids(stmts):
        out = set()
        for st in stmts:
            for x in ast.walk(st):
                out.add(id(x))
        return out

    def _is_payload_test(test):
        return any(isinstance(x, ast.Name) and x.id in payload for x in ast.walk(test))

    for node in ast.walk(fn):
        if isinstance(node, ast.If) and _is_payload_test(node.test):
            regions.append((node.test, _ids(node.body)))
    for block in _stmt_lists(fn):
        for i, stmt in enumerate(block):
            if (isinstance(stmt, ast.If) and not stmt.orelse and stmt.body
                    and isinstance(stmt.body[-1], (ast.Return, ast.Raise, ast.Continue))
                    and _is_payload_test(stmt.test)):
                regions.append((stmt.test, _ids(block[i + 1:])))
    return regions


def _findings():
    """``[(module, function, lineno, key, guard_source)]`` — every conditional restore assignment."""
    funcs = _functions()
    out = []
    for name in sorted(_restore_path_names(funcs)):
        for path, src, fn in funcs[name]:
            payload = _payload_names(fn)
            writes = _state_writes(fn)
            for test, region in _guarded_regions(fn, payload):
                for key, stmt in writes:
                    if id(stmt) not in region:
                        continue
                    if any(k == key and id(s) not in region for k, s in writes):
                        continue                      # also assigned outside the guard -> safe idiom
                    out.append((os.path.basename(path), name, stmt.lineno, key,
                                ast.get_source_segment(src, test)))
    return sorted(set(out))


# --------------------------------------------------------------------------------------------------
# The allow-list. Every entry is a (function, state key) pair with a WRITTEN reason; an entry that no
# longer corresponds to a real conditional assignment fails the staleness check below, so this cannot
# quietly rot. An entry here is a claim that the previous session's value surviving is HARMLESS or
# INTENDED — not a parking space for a known bug.
# --------------------------------------------------------------------------------------------------

_ALLOWED = {
    # -- reset unconditionally by _apply_bf_loaded, which runs FIRST on every session open --------
    # _apply_session's first step is _restore_bf, whose whole body is _apply_bf_loaded, and the BF
    # member is MANDATORY (session_io re-raises a BF decode error rather than yielding None). So the
    # previous session's value is already gone by the time these run.
    ("_restore_display", "measured_ids"):
        "_apply_bf_loaded sets measured_ids=None (step 1); the union here therefore starts empty, and "
        "the `if _mids:` guard only skips a no-op union.",
    ("_restore_gates_and_overlays", "region_polys"):
        "_apply_bf_loaded resets region_polys=[] ('a new BF invalidates any drawn gate polygons') "
        "before this runs, so a bundle without polygons lands on an empty list, not the prior well's.",
    ("_restore_gates_and_overlays", "include_polys"):
        "same as region_polys — _apply_bf_loaded resets include_polys=[] at step 1 for the same "
        "reason (drawn polygons belong to the image they were drawn on), so a session that saved no "
        "include polygons lands on an empty list rather than the previous well's.",
    ("_restore_stitch", "stitch"):
        "_apply_bf_loaded sets stitch=None at step 1 and says so in place ('the stitch handler re-sets "
        "_state[\"stitch\"] AFTER the BF load'), so an unstitched session cannot inherit a montage.",
    ("_restore_image_scale", "image_um_per_px"):
        "_apply_bf_loaded assigns image_um_per_px UNCONDITIONALLY at step 1 (the decoded bright field's "
        "own scale, or None — never the last image's; pinned by test_session_carryover), so a session "
        "that saved no restorable scale lands on that, not the previous session's. The guard only asks "
        "whether a scale with a recorded origin was saved.",
    ("_restore_image_scale", "image_um_per_px_source"):
        "written with image_um_per_px, under the same guard, and reset with it by _apply_bf_loaded at "
        "step 1.",

    # -- deliberate, with the intent pinned by a test elsewhere ------------------------------------
    ("_restore_display_settings", "subtract_background"):
        "DELIBERATE: a display block that will not parse must leave the flag ALONE and log loudly "
        "rather than silently substitute the default — silently defaulting a flag that decides the "
        "co-primary RAW arm's background subtraction is the original defect wearing a different hat. "
        "Pinned by src/test_display_restore.py::test_an_unparseable_display_block_leaves_the_flag_"
        "alone_and_says_so.",
    # (blank_seq needs no entry: it is written on the unconditional path too, so the detector's
    # "assigned outside the guard" rule already exempts it. It is deliberately NOT reset — it is the
    # monotonic blank-id high-water mark; see the comment at the restore site.)

    # -- stale value fails SAFE ---------------------------------------------------------------------
    ("_restore_display", "_band_plan_sig"):
        "A runtime memo of the band-plan layout signature. The None written here deliberately "
        "SUPPRESSES _compute_band_plan's layout-change clear so the restored lifecycle state survives; "
        "a signature inherited from another session cannot match this session's layout, so the only "
        "outcome is the clear running — the safe direction. Nothing scientific reads it.",

    # -- display-only, no analysis consumer ---------------------------------------------------------
    ("_restore_gates_and_overlays", "layer_display"):
        "Which overlay layers are visible and in what colour/size. sanitize() yields a complete dict "
        "from any partial input and no analysis reads it; the worst case of inheriting the operator's "
        "current view settings is a cosmetic difference.",
    ("_restore_gates_and_overlays", "scale_bar"):
        "Scale-bar visibility, length, font size and thickness — an annotation drawn on the canvas "
        "and read by nothing else. It is re-rendered from the restored um_per_px, so an inherited "
        "block can only change how the bar looks, never what it measures.",
    ("_restore_gates_and_overlays", "tsne_animation"):
        "The perplexity-sweep animation SETTINGS (range, colour-by, thresholds), not a result. The "
        "artifacts they produce — tsne_gif_store — ARE cleared unconditionally two statements above, "
        "so no GIF of another session can survive; only the sweep's UI defaults carry over.",
    ("_restore_params", "avg_cell_diam_px"):
        "A READOUT, not an input: its only consumers are _update_dot_sizes (on-canvas marker size) and "
        "the '≈ N% of a cell' suffix on the registration RMS label. It is not a segmentation "
        "parameter, so an inherited value cannot change any mask, area or spectrum.",
    # (fl.rot needs no entry, and got none: it looked display-only, but the interactive FL load READS
    # it to decode the newly-picked tiff, so a stale rotation would land the next overlay 90/180/270°
    # off the brightfield and sample every per-cell FL readout at the wrong pixels. It is now assigned
    # unconditionally — the one flagged FL field that was a real bug rather than an exception.)
}


# --------------------------------------------------------------------------------------------------
# Tests
# --------------------------------------------------------------------------------------------------

def test_the_scan_finds_the_methods_the_known_bugs_lived_in():
    """Sanity: a broken discoverer would make every assertion below vacuously true. Pin that the
    structural walk really reaches the methods the known instances lived in — including
    _apply_bf_loaded, which is reached only through _restore_bf's delegation and is named nowhere in
    the discovery."""
    names = _restore_path_names(_functions())
    for expected in ("_restore_labels", "_restore_cells", "_restore_gates_and_overlays",
                     "_restore_display", "_apply_session", "_apply_bf_loaded"):
        assert expected in names, f"restore-path discovery lost {expected}: {sorted(names)}"


def test_the_scan_recognises_the_hazard_shape():
    """Sanity for the detector itself: re-introducing the original ``labels`` bug into a stand-in
    module must be FLAGGED, and the unconditional form must NOT be. Without this, a detector that
    matched nothing would pass the guard below in silence."""
    buggy = ast.parse(
        "class W:\n"
        "    def _restore_labels(self, bundle, manifest, names, path):\n"
        "        if bundle.get('labels') is not None:\n"
        "            self._state['labels'] = bundle['labels']\n")
    fn = next(n for n in ast.walk(buggy) if isinstance(n, ast.FunctionDef))
    regions = _guarded_regions(fn, _payload_names(fn))
    flagged = [k for _t, region in regions for k, s in _state_writes(fn) if id(s) in region]
    assert flagged == ["labels"], f"the detector no longer recognises the fixed bug shape: {flagged}"

    fixed = ast.parse(
        "class W:\n"
        "    def _restore_labels(self, bundle, manifest, names, path):\n"
        "        self._state['labels'] = bundle.get('labels')\n")
    fn2 = next(n for n in ast.walk(fixed) if isinstance(n, ast.FunctionDef))
    assert not _guarded_regions(fn2, _payload_names(fn2)), "the unconditional form must not be flagged"

    # ...and the CONTROL that keeps the detector from flagging everything: a guard on live state
    # rather than on the payload is not this bug class. `self` must never become payload-derived —
    # a subscript target MUTATES, it does not rebind, so `self._state[k] = <payload>` must not taint
    # it (that made every `if self…:` in the family read as a payload guard).
    live = ast.parse(
        "class W:\n"
        "    def _restore_labels(self, bundle, manifest, names, path):\n"
        "        self._state['labels'] = bundle.get('labels')\n"
        "        if self._state.get('labels') is not None:\n"
        "            self._state['nucleus_mask'] = None\n")
    fn3 = next(n for n in ast.walk(live) if isinstance(n, ast.FunctionDef))
    assert "self" not in _payload_names(fn3), "a subscript target must not make `self` payload-derived"
    assert not _guarded_regions(fn3, _payload_names(fn3)), "a guard on live state is not a payload guard"


def test_no_conditional_assignment_to_state_on_a_restore_path():
    bad = [f for f in _findings() if (f[1], f[3]) not in _ALLOWED]
    lines = "\n".join(f"  {m}:{fn}:{ln}  self._state[{k!r}]  guarded by `{g}`"
                      for m, fn, ln, k, g in bad)
    assert not bad, (
        "Conditional restore assignment(s) to self._state — the cross-session carryover bug class:\n"
        f"{lines}\n\n"
        "`_state` is ONE AppState reused for the whole run and mutated in place on every session "
        "open, and session_io leaves a bundle member None BOTH when it is absent AND when its decode "
        "raised and was swallowed. So `if <payload>: self._state[k] = ...` does not mean 'restore k' "
        "— it means 'keep whatever the PREVIOUSLY-OPEN session left in k', silently and with no "
        "error. Four such leaks corrupted real results (segmentation mask, cell list, nucleus mask, "
        "nucleus_cell_status).\n"
        "FIX: assign UNCONDITIONALLY, falling back to the key's established empty value — "
        "`self._state[k] = bundle.get(k)` or `... or []` — and add the clearing counterpart for "
        "anything the value is drawn onto (see _restore_labels + _clear_nucleus_overlay). If the "
        "conditional really is correct, add (function, key) to _ALLOWED in this file with a written "
        "reason for why the previous session's value surviving is harmless or intended.")


def test_the_allow_list_has_no_stale_entries():
    """An allow-list that outlives the code it excuses is how a guard rots into decoration."""
    live = {(fn, key) for _m, fn, _ln, key, _g in _findings()}
    stale = sorted(set(_ALLOWED) - live)
    assert not stale, (
        f"_ALLOWED entries with no matching conditional assignment any more: {stale} — the code was "
        "fixed or moved; delete the entry so the exemption does not silently cover a future one.")


def test_every_allow_list_entry_carries_a_reason():
    thin = sorted(k for k, v in _ALLOWED.items() if len((v or "").split()) < 12)
    assert not thin, (
        f"_ALLOWED entries without a real written reason: {thin} — an exemption is a claim that the "
        "PREVIOUS session's value surviving is harmless or intended; state why.")
