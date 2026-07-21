# Multichannel FL — Phase 1 (intensity gating) Implementation Plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Gate the per-cell intensity readouts (from Phase 0) with an interactive histogram threshold into two named groups per channel, mark each group as exclude/target, and export the targeted group(s) to WITec point list(s) — separate or combined.

**Architecture:** Pure gating logic (threshold → group; resolve gates → excluded/targeted) lives in `src/fl_channels.py` (unit-tested). The Targeting Setup panel gets a per-channel "Gate…" dialog (pyqtgraph histogram + a draggable `InfiniteLine`) writing a gate config into `_state["fl"]["gates"]`, and the Run-pipeline mosaic export applies those gates.

**Tech Stack:** numpy, pyqtgraph (`InfiniteLine`, histogram), matplotlib.path (already used), qtpy, pytest.

**Spec:** `docs/superpowers/specs/2026-06-19-multichannel-fl-assignment-design.md` §5b/§5c/§6. Binary (2-group) gates for v1; N-group later (the data model is group-list-per-channel, so no rework).

**Data model:** `_state["fl"]["gates"][channel_name] = {"threshold": float, "groups": [g0, g1]}` where `g0` (readout ≤ threshold) and `g1` (readout > threshold) are each `{"name": str, "exclude": bool, "target": bool}`. Per-cell readouts are already at `cell["fl"][channel_name]` (Phase 0).

---

## File structure

- **Modify `src/fl_channels.py`** — add `assign_binary_groups`, `resolve_gates` (pure, tested).
- **Modify `src/test_fl_channels.py`** — tests for the two functions.
- **Modify `src/napari_explorer.py`** — per-channel "Gate…" dialog + Run-pipeline gate application (launch-verified).

---

### Task 1: `assign_binary_groups` — threshold → group index

**Files:** Modify `src/fl_channels.py`; Test `src/test_fl_channels.py`

- [ ] **Step 1: Write the failing test**

```python
def test_assign_binary_groups():
    readouts = {1: 10.0, 2: 30.0, 3: 20.0, 4: None, 5: float("nan")}
    out = fl.assign_binary_groups(readouts, threshold=20.0)
    assert out[1] == 0          # 10 <= 20 -> low
    assert out[2] == 1          # 30 > 20  -> high
    assert out[3] == 0          # 20 <= 20 -> low (boundary goes low)
    assert out[4] is None       # missing readout
    assert out[5] is None       # NaN readout
```

- [ ] **Step 2: Run, expect fail**

Run: `python -m pytest src/test_fl_channels.py -k assign_binary_groups -v`
Expected: FAIL — `AttributeError: ... 'assign_binary_groups'`.

- [ ] **Step 3: Implement (append to `src/fl_channels.py`)**

```python
def assign_binary_groups(readouts, threshold):
    """Map {cell_id: readout} -> {cell_id: 0|1|None}: 0 if readout <= threshold
    (low), 1 if readout > threshold (high), None if the readout is missing/NaN."""
    out = {}
    for cid, v in readouts.items():
        if v is None or v != v:          # None or NaN
            out[cid] = None
        else:
            out[cid] = 1 if float(v) > float(threshold) else 0
    return out
```

- [ ] **Step 4: Run, expect pass**

Run: `python -m pytest src/test_fl_channels.py -k assign_binary_groups -v` → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/fl_channels.py src/test_fl_channels.py
git commit -m "feat(fl): assign_binary_groups splits cells by an intensity threshold"
```

---

### Task 2: `resolve_gates` — excluded + targeted cells from gate configs

**Files:** Modify `src/fl_channels.py`; Test `src/test_fl_channels.py`

- [ ] **Step 1: Write the failing test**

```python
def test_resolve_gates_exclude_and_target():
    cells = [
        {"id": 1, "fl": {"viab": 10.0}},   # low  -> 'dead'
        {"id": 2, "fl": {"viab": 30.0}},   # high -> 'alive'
        {"id": 3, "fl": {"viab": 5.0}},    # low  -> 'dead'
        {"id": 4, "fl": {}},               # no readout -> not grouped
    ]
    gates = {"viab": {"threshold": 20.0, "groups": [
        {"name": "dead", "exclude": True, "target": False},
        {"name": "alive", "exclude": False, "target": True},
    ]}}
    excluded, targets = fl.resolve_gates(cells, gates)
    assert excluded == {1, 3}                  # dead cells excluded
    assert targets == {"viab:alive": [2]}      # alive cells targeted


def test_resolve_gates_target_both_groups():
    cells = [{"id": 1, "fl": {"v": 1.0}}, {"id": 2, "fl": {"v": 9.0}}]
    gates = {"v": {"threshold": 5.0, "groups": [
        {"name": "lo", "exclude": False, "target": True},
        {"name": "hi", "exclude": False, "target": True},
    ]}}
    excluded, targets = fl.resolve_gates(cells, gates)
    assert excluded == set()
    assert targets == {"v:lo": [1], "v:hi": [2]}
```

- [ ] **Step 2: Run, expect fail**

Run: `python -m pytest src/test_fl_channels.py -k resolve_gates -v`
Expected: FAIL — `AttributeError: ... 'resolve_gates'`.

- [ ] **Step 3: Implement (append to `src/fl_channels.py`)**

```python
def resolve_gates(cells, gates):
    """Apply binary gate configs to cells. `gates` maps channel name ->
    {"threshold": float, "groups": [g0, g1]} where each g is
    {"name", "exclude", "target"} (g0 = readout <= threshold, g1 = > threshold).
    Returns (excluded_ids: set, targets: {f'{chan}:{group_name}': [cell_ids]}).
    Excluded cells are removed from every target list."""
    excluded = set()
    targets = {}
    for c in cells:
        cid = c.get("id")
        fl = c.get("fl") or {}
        for chan, g in gates.items():
            v = fl.get(chan)
            if v is None or v != v:
                continue
            gi = 1 if float(v) > float(g["threshold"]) else 0
            grp = g["groups"][gi]
            if grp.get("exclude"):
                excluded.add(cid)
            if grp.get("target"):
                targets.setdefault(f"{chan}:{grp['name']}", []).append(cid)
    for label in list(targets):
        targets[label] = [i for i in targets[label] if i not in excluded]
    return excluded, targets
```

- [ ] **Step 4: Run, expect pass + full suite**

Run: `python -m pytest src/test_fl_channels.py -v` → all PASS.

- [ ] **Step 5: Commit**

```bash
git add src/fl_channels.py src/test_fl_channels.py
git commit -m "feat(fl): resolve_gates computes excluded + per-group targeted cells"
```

---

### Task 3: per-channel "Gate…" dialog (UI, launch-verified)

**Files:** Modify `src/napari_explorer.py` — in `_rebuild_fl_rows`, add a "Gate…" button per row; add an `_open_gate_dialog(channel_index)` handler near the other FL handlers.

Detail (the dialog): a modal `QDialog` containing a `pyqtgraph.PlotWidget` showing a histogram (`pg.BarGraphItem`) of the channel's per-cell readouts, a draggable vertical `pg.InfiniteLine` (movable, initial = median readout), and two group rows below — each with an editable name `QLineEdit` (defaults "low"/"high"), an "exclude" `QCheckBox`, and a "target" `QCheckBox`. On the line's `sigPositionChanged`, update a live "N low / N high" label. On **OK**, write `_state["fl"]["gates"][channel_name] = {"threshold": line.value(), "groups": [{...}, {...}]}` and log a summary. Readouts come from `[c["fl"].get(channel_name) for c in mosaic_cells if c.get("fl")]`; require that readouts were computed first (else show a message to compute readouts).

- [ ] **Step 1:** Implement the "Gate…" button + `_open_gate_dialog`. (Concrete code to be finalized at execution against the live `_rebuild_fl_rows` / FL-handler context; mirrors the Phase 0 panel patterns: `pg` is the pyqtgraph module already imported in the targeting window as `_pg_setup`.)
- [ ] **Step 2:** Verify parse: `python -c "import ast,io; ast.parse(io.open('src/napari_explorer.py',encoding='utf-8').read()); print('OK')"`.
- [ ] **Step 3 (manual launch):** Load BF → Segment → load FL → name an intensity channel → Compute readouts → **Gate…** → histogram + draggable line appear; drag updates the low/high counts; name the groups, tick exclude/target; **OK** logs the gate summary.
- [ ] **Step 4: Commit** `feat(fl): per-channel intensity gating dialog (histogram + threshold)`

---

### Task 4: apply gates in Run pipeline — per-group WITec export (UI, launch-verified)

**Files:** Modify `src/napari_explorer.py` — the mosaic-cells branch of the Run-pipeline handler (where `_cells`/`_n_excl`/`write_point_list_csv` are).

Detail: after the existing manual-exclusion filter, call `excluded, targets = fl_channels.resolve_gates(valid_cells, _state["fl"].get("gates", {}))`; drop `excluded` cells; if `targets` is non-empty, write one WITec point list per target label (filename suffixed with the sanitized group label, e.g. `point_list_viab_alive.csv`) — or a single combined list when a "combined" checkbox is set; encode the group in `TargetPoint.name`. If no gates are configured, behavior is unchanged (all valid cells, as today). Log how many cells each group exported and how many gate-excluded cells were dropped.

- [ ] **Step 1:** Implement the gate application + per-group export in the Run-pipeline mosaic branch.
- [ ] **Step 2:** Verify parse (as above).
- [ ] **Step 3 (manual launch):** With a gate set (e.g. target=alive), pick 4 corners + stage coords → Run pipeline → a `point_list_<group>.csv` is written containing only the targeted, non-excluded cells; the log reports per-group counts.
- [ ] **Step 4: Commit** `feat(fl): Run pipeline exports per-group WITec lists, dropping gate-excluded cells`

---

## Self-review (against spec, Phase 1 scope)

- **§5b interactive gate → named groups:** Task 1 (`assign_binary_groups`) + Task 3 (histogram + draggable threshold + group names). ✓
- **§5c per-channel exclusion (intensity excluded groups):** Task 2 (`resolve_gates` excluded set) + Task 3 (exclude checkbox) + Task 4 (drop excluded). ✓
- **§6 per-group WITec output (separate/combined):** Task 2 (targets map) + Task 4 (per-group files / combined). ✓
- **Out of Phase 1 (correct):** object channels + assignment (Phase 2); unified dataset.csv/objects.csv (Phase 3); N-group gates (later). ✓
- **Placeholder note:** Tasks 3–4 give concrete *behavior + integration points* but defer final Qt code to execution against the live context (the dialog/Run-handler are tightly coupled to in-scope locals). Tasks 1–2 (the logic) are fully concrete + TDD'd. ✓
- **Type consistency:** gate config shape `{"threshold", "groups":[{"name","exclude","target"}×2]}` is identical across Task 2 (`resolve_gates`), Task 3 (writes it), Task 4 (reads it). Per-cell readouts at `cell["fl"][name]` (Phase 0). ✓
