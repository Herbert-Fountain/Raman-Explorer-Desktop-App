# FL channel stable-identity — implementation plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **For agentic workers:** REQUIRED SUB-SKILL: `superpowers:executing-plans` (inline, launch-verify
> checkpoints at Phases 2-4). TDD every step. Steps use `- [ ]` checkboxes.

**Goal:** Move the FL source-of-truth key from the mutable channel-**name** to the stable **plane
index** (canonical id = decimal string `"0"`,`"1"`), keeping `art`/Explore display name-based, so
gates + per-cell readouts survive channel renames. Backward-compatible with existing name-keyed
sessions.

**Architecture:** Spec `docs/superpowers/specs/2026-07-08-fl-channel-stable-id-design.md` (read it —
it carries the 74-site map + 5 critic corrections). Id boundary sits at `art`. `fl_channels.py` is
already key-agnostic → the pure work is a migration helper; the wiring work is in `napari_explorer.py`.

**Tech Stack:** Python, pytest. No new deps.

**Canonical id:** `cid(index) -> str(int(index))`. Every `c["fl"]` / `gates` write+read normalizes
to it. Rationale: three JSON/​sanitize stringifiers already coerce keys → strings; a string canonical
avoids int-vs-str equality misses in `resolve_gates`.

---

## Phase 1 — Pure foundation: `migrate_fl_identity` + id-safety invariant  *(headless, zero GUI risk)*

**Files:** Modify `src/fl_channels.py`, `src/test_fl_channels.py`.

- [ ] **1.1 — Failing tests** (append to `src/test_fl_channels.py`):

```python
# ---- stable channel id: normalizer + key-agnostic invariant + migration ----

def test_cid_normalizes_to_decimal_string():
    assert fl.cid(0) == "0" and fl.cid(3) == "3"
    assert fl.cid("2") == "2"          # idempotent on an already-id string
    assert fl.cid(1.0) == "1"          # tolerate float index


def test_resolve_and_cap_are_key_agnostic_under_id_keys():
    # Same scenario as the name-keyed cap test, but gates + c["fl"] keyed by id "0".
    cells = [{"id": i, "fl": ({"0": v} if v is not None else {})}
             for i, v in [(1, 100), (2, 90), (3, 80), (4, 5), (5, 4)]]
    gates = {"0": {"thresholds": [50], "groups": [
        {"name": "negative", "exclude": False, "target": True, "limit": 0},
        {"name": "positive", "exclude": False, "target": True, "limit": 2}]}}
    _, targets = fl.resolve_gates(cells, gates)
    capped = fl.cap_gate_targets(cells, gates, targets)
    assert capped["0:positive"] == [1, 2]              # id label, top-2 highest
    assert fl.gate_rank_direction(gates, "0:positive") == "highest"
    assert fl.gate_rank_direction(gates, "0:negative") == "lowest"


def test_migrate_fl_identity_exact_name_match():
    # names in channel-index order; dict keyed by current names -> id-keyed
    out = fl.migrate_fl_identity({"DAPI": 1.0, "GFP": 2.0}, ["DAPI", "GFP"])
    assert out == {"0": 1.0, "1": 2.0}


def test_migrate_fl_identity_ch_fallback_and_already_id():
    assert fl.migrate_fl_identity({"ch0": 5.0}, [""]) == {"0": 5.0}   # blank name -> chN fallback
    assert fl.migrate_fl_identity({"1": 9.0}, ["a", "b"]) == {"1": 9.0}  # already id, idempotent


def test_migrate_fl_identity_single_channel_recovers_renamed(recwarn=None):
    # Herb's real case: readouts/gate keyed "Live/Dead", channel later renamed "Live&Dead".
    out = fl.migrate_fl_identity({"Live/Dead": 42.0}, ["Live&Dead"])
    assert out == {"0": 42.0}                          # single-channel fallback recovers it


def test_migrate_fl_identity_unmappable_multi_channel_reports():
    # 2 channels, a stale key that matches neither name nor chN -> reported, not silently kept
    out, unmapped = fl.migrate_fl_identity(
        {"StaleName": 7.0, "GFP": 8.0}, ["DAPI", "GFP"], report=True)
    assert out == {"1": 8.0}                            # GFP -> index 1
    assert unmapped == ["StaleName"]                    # surfaced to caller (for a GUI warning)


def test_migrate_fl_identity_gates_shape_roundtrips():
    gates = {"Live/Dead": {"thresholds": [22873.9],
                           "groups": [{"name": "negative", "exclude": False, "target": False}]}}
    out = fl.migrate_fl_identity(gates, ["Live&Dead"])
    assert list(out.keys()) == ["0"]
    assert out["0"]["thresholds"] == [22873.9]         # values untouched
```

- [ ] **1.2 — Run, verify RED.** `python -m pytest src/test_fl_channels.py -q` → fails
  (`AttributeError: module 'fl_channels' has no attribute 'cid'`).

- [ ] **1.3 — Implement in `src/fl_channels.py`** (add near the gate helpers):

```python
def cid(index) -> str:
    """Canonical FL channel id: the stack plane index as a decimal string ("0","1",...).

    The stable identity key for per-cell readouts (c["fl"]) and gates. A string because those
    dicts round-trip through JSON (mosaic_cells.csv / fl_gates.json), which stringifies keys;
    keeping the canonical type a string avoids int-vs-str equality misses in resolve_gates."""
    return str(int(index))


def migrate_fl_identity(name_keyed, channel_names, report=False):
    """Migrate an old NAME-keyed FL dict (per-cell readouts or gates) to id-keyed.

    ``channel_names`` is the ordered index->name list (manifest 'channel_names'). Each key is
    mapped by, in order: (a) already a decimal id in range -> kept; (b) exact name match in
    channel_names -> its index; (c) ``ch<N>`` fallback -> N; (d) SINGLE-channel fallback -> "0"
    (recovers a renamed single-stain session); else unmapped. Values are copied verbatim.

    Returns the id-keyed dict, or ``(dict, unmapped_keys)`` when ``report=True`` — never silently
    drops without surfacing the dropped keys to the caller."""
    n = len(channel_names or [])
    name_to_id = {}
    for i, nm in enumerate(channel_names or []):
        name_to_id.setdefault(nm, str(i))           # first index wins on duplicate names
    out, unmapped = {}, []
    for k, v in (name_keyed or {}).items():
        ks = str(k)
        if ks.isdigit() and int(ks) < n:            # (a) already an id
            cid_ = ks
        elif ks in name_to_id:                      # (b) exact current name
            cid_ = name_to_id[ks]
        elif ks.startswith("ch") and ks[2:].isdigit() and int(ks[2:]) < n:  # (c) chN fallback
            cid_ = str(int(ks[2:]))
        elif n == 1:                                # (d) single-channel: unambiguous
            cid_ = "0"
        else:
            unmapped.append(k)
            continue
        out[cid_] = v
    return (out, unmapped) if report else out
```

- [ ] **1.4 — Run, verify GREEN.** `python -m pytest src/test_fl_channels.py -q` → all pass
  (existing 40+ name-keyed tests still pass — the module is key-agnostic).
- [ ] **1.5 — Full suite** `python -m pytest src -q` (unchanged count + new tests). **Commit.**

```
feat(fl): stable channel id + migrate_fl_identity (name->index), key-agnostic (stable-id P1)
```

---

> **Execution note (2026-07-08):** Phases 2 + the Phase-3 restore-migration were implemented
> together and adversarially reviewed (`phase2-fl-id-review` workflow). The review confirmed one
> HIGH regression — an old (name-keyed) session recomputed under Phase-2 cid-writes produced a mixed
> `c["fl"]` that `resolve_gates` misread — so **Phase 3.3 (migrate on read) was pulled forward** into
> the Phase-2 commit (idempotent `migrate_fl_identity` on restored readouts + gates via
> `bundle["fl_channel_names"]`). Also fixed: `sanitize_gates` was dropping the group `limit` field
> (a slice-2 regression) → now preserved. Remaining Phase-3 polish (deferred): `schema_version`
> read-gate (migration is currently unconditional but idempotent), FLState `channel_names`
> persistence for the no-widgets/no-image case. Pre-existing, intent-dependent Finding 2 (pointlist
> mosaic export doesn't `cap_gate_targets`) surfaced to Herb — not changed.

## Phase 2 — Runtime source-of-truth id-keying + display translation  *(launch-verify)*

**File:** `src/napari_explorer.py`. Convert the RUNTIME source of truth to id keys; keep `art`/Explore
display name-based by resolving id→current name.

Helper to add once in the targeting builder scope: `_cid_to_name()` → build `{cid(i): name}` from the
live channel rows (`_state["fl"]["channels"]`), falling back to `_state["fl"]["channel_names"]`
(persisted map, Phase 3) so it works even before widgets exist.

- [ ] **2.1 — Readout write** (`~7907`): `c.setdefault("fl", {})[_flc.cid(idx)] = readouts.get(...)`
  (use the `idx` already in the `chans` tuple `~7874`, drop the name from the key).
- [ ] **2.2 — Gate button wiring** (`~7628`): pass `ch["index"]` into `_open_gate_dialog`, not the name.
- [ ] **2.3 — Gate dialog** (`_open_gate_dialog`, `~7920`): take `ch_index`; read readouts
  `c["fl"][cid]` (`~7929`), read `prev` `gates.get(cid)` (`~7936`), write `gates[cid]` (`~8001`);
  use the channel's current **name** only for the dialog title/axis label (resolve via `_cid_to_name`).
- [ ] **2.4 — Explore gate writer/reader** (`_write_fl_gate_config ~14345`, `_load_gate_into_ui
  ~14422`, `_saved_stain_threshold ~14311`, `~14636`): resolve the combo's current channel → `cid`
  and key gates by `cid`. Make `_sync_fl_combo` (`~14301`) add items with `cid` as `itemData` and
  `_current_fl_channel` return the `cid` (not the bare name) so selection is id-exact.
- [ ] **2.5 — Export consumers** (`~8199`, `~10031`, `~11896`): `resolve_gates`/`cap_gate_targets`
  now return `"{cid}:{group}"` labels; translate the `cid` prefix → channel name via `_cid_to_name`
  when building export filenames / WITec target-group names, so on-disk labels stay `"Live/Dead:…"`.
- [ ] **2.6 — art build** (`~14568`, `~15044`): build `art["fl"]` keyed by **name** by resolving
  each `cid` in `c["fl"]` → current name; `art` stays name-keyed (Explore/Ask/group_fl untouched).
  Include a **names hash** in the art cache tokens (`~14575`, `~15107`) so a rename invalidates.
- [ ] **2.7 — Gate-clear on genuinely-new FL** (`_apply_fl_loaded ~7708`, the `clear_readouts=True`
  branch only): also clear `_state["fl"]["gates"]` (readouts are already cleared there). Restore
  path (`clear_readouts=False`) keeps gates.
- [ ] **2.8 — Verify headless** (`py_compile`, full suite) **+ LAUNCH-VERIFY (Herb):** load FL, name
  a channel, compute readouts, set a gate, RENAME the channel → confirm the gate + readouts still
  apply (dot plot / export still gates the same cells), and the Explore axis label updates to the new
  name. Commit.

---

## Phase 3 — Persistence + migration + schema  *(launch-verify with Herb's real old session)*

**File:** `src/napari_explorer.py` (+ `app_state.py` FLState).

- [ ] **3.1 — Write id-keyed** (`mosaic_cells.csv` fl col `~10779` already dumps `c["fl"]` which is
  now id-keyed → JSON keys become `"0"`; `fl_gates.json` `~10823` via `_fl_typed["gates"]` now
  id-keyed). No code change if the runtime dicts are already id-keyed — verify.
- [ ] **3.2 — FLState carries `channel_names`** (`app_state.py`): add `channel_names: list` to
  `FLState`; save from the manifest list; on restore land it into `_state["fl"]["channel_names"]`
  **before/independently of** the FL-image block (`~11397`) so the id→name map always exists.
- [ ] **3.3 — Migrate on read.** In `_apply_session`: if `schema_version < 4`, run
  `_flc.migrate_fl_identity` on the restored `bundle["gates"]` (`~11317`) and on each cell's
  `c["fl"]` (`~11080`) using restored `channel_names`; `_log` an orange warning for any `unmapped`
  keys. Post-migration keys are ids.
- [ ] **3.4 — `sanitize_gates`** (`app_state.py:74`): normalize keys via `cid` when they are
  id-shaped; leave the name→id mapping to `migrate_fl_identity` (sanitize must not silently rename).
- [ ] **3.5 — Schema bump + READ.** `_SESSION_SCHEMA_VERSION = 4` (`~10378`); add a READ of
  `manifest["schema_version"]` in `_apply_session` to gate 3.3. (Closes the roadmap's "written but
  never read" item.)
- [ ] **3.6 — Tests:** round-trip an id-keyed session; load a synthesized OLD (v3, name-keyed)
  session incl. Herb's `Live/Dead`/`Live&Dead` case → gate + readouts migrate to id `"0"`.
- [ ] **3.7 — Verify headless + LAUNCH-VERIFY (Herb):** open the real
  `Save_Session_21_Date_7_7_26.zip` → gate restores + re-associates with the channel; re-open the
  gate dialog and confirm the threshold pre-fills. Commit.

---

## Phase 4 — Rename handler + FL-stack-replacement guard  *(launch-verify)*

- [ ] **4.1 — Rename handler:** on the channel name `editingFinished`, update the id→name map only
  (storage is id-keyed → nothing to migrate); refresh the art token / combo labels / Explore axis.
- [ ] **4.2 — FL-stack-replacement guard:** if a newly loaded FL has a different plane count (or the
  user confirms a different image), clear/`_log`-warn stale gates (partly covered by 2.7); document
  that plane-index identity is per-stack.
- [ ] **4.3 — (optional) Gate indicator** on the channel row when a gate exists for that id.
- [ ] **4.4 — Verify + LAUNCH-VERIFY.** Commit + notebook entry (quantitative-provenance-adjacent:
  gate/target identity) + roadmap progress-log.

---

## Self-review
- **Spec coverage:** all 5 critic corrections mapped — string id (canonical `cid`, P1/P2/P3), module
  id-internal (P1 invariant test + P2.5 translate-at-boundary), `channel_names` persisted
  independently (3.2), schema read (3.5), FL-stack guard (2.7/4.2); migration recovers Herb's case
  (1.x, 3.3).
- **Placeholder scan:** Phase 1 carries complete code; Phases 2-4 carry exact anchors + shapes,
  refined per-step at execution time (anchors drift as the file changes — match on content).
- **Type consistency:** `cid()` is the single normalizer used at every write/read; `migrate_fl_identity`
  is reused for gates + readouts; `_cid_to_name()` is the single id→name resolver.
- **Always-green:** P1 fully headless; P2-4 each end green + a specific GUI launch-verify.
