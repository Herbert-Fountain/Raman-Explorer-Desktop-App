# FL channel stable identity — design

> Approved by Herb 2026-07-08 (review gate waived — "just implement"). Origin: E11 slice-2
> launch-verify surfaced a pre-existing gate gap — FL gates are keyed by the mutable channel-name
> string, so renaming a channel (his real case: `Live/Dead` → `Live&Dead`) orphans the gate.
> Investigation showed the name is the identity across the whole FL→analysis pipeline, not just
> gates, so index-keying gates alone only half-fixes it.

## Problem

The FL channel **name string** is the lookup key at ~9 sites across three layers:

- **Runtime:** per-cell readouts `c["fl"][name]`; gates `_state["fl"]["gates"][name]`; the gate dialog
  (`prev`, histogram `vals`) looks up by the channel's *current* name.
- **Analysis payload:** `art["fl"][name]`; Explore/Ask/Group-Stats/group_fl consume it by name;
  export target labels are `f"{name}:{group}"` (name is *semantically meaningful* in output).
- **Persistence:** `mosaic_cells.csv` `fl` column (per-cell name-keyed JSON); `fl_gates.json`
  (name-keyed); manifest `channel_names` (ordered list = index→name map).

Because the name is mutable and used as identity, a rename desyncs gate-key / readout-key / current
name → the gate orphans (invisible in the dialog; can break `resolve_gates` at export).

## Design: stable identity = FL stack plane index

Each channel already carries a stable handle — its **plane index** in the FL stack (`ch["index"]`,
0…n−1), and the manifest `channel_names` list is exactly the persisted `index → name` map. The name
becomes a mutable **display label** resolved from the id. (Identity is stable for a given FL stack;
loading a *different* FL reshuffles planes, at which point channels are re-named anyway.)

### Id→name boundary sits at `art` (chosen)

The id is the **source of truth** for stored things; the name is derived only for display:

| Layer | Today (name-keyed) | Proposed |
|---|---|---|
| Per-cell readouts `c["fl"]` | `{"Live/Dead": v}` | `{0: v}` (id-keyed) |
| Gates `_state["fl"]["gates"]` | `{"Live/Dead": …}` | `{0: …}` (id-keyed) |
| `resolve_gates` / `cap_gate_targets` (`fl_channels.py`) | iterate by name; label `f"{chan}:{grp}"` | iterate by id; take an `{id:name}` map so export labels stay `"Live/Dead:positive"` |
| `mosaic_cells.csv` `fl` col + `fl_gates.json` | name-keyed | id-keyed (JSON string keys `"0"`, coerced to int on read) |
| `art["fl"]` + Explore/Ask/Group-Stats/group_fl + axis labels | name-keyed | **unchanged** — `art["fl"][name]` rebuilt each Explore entry by resolving id→current name |

The id-keying stops at the `art` boundary, so all display/analysis code stays name-based. This fully
fixes rename-orphaning (rename only updates the id→name map; readouts/gates never move) with a
contained blast radius.

### Backward compatibility (existing sessions must open)

Old `fl_gates.json` / `mosaic_cells.csv` `fl` values are name-keyed. On load, a pure
`migrate_fl_identity(name_keyed_dict, channel_names) -> id_keyed_dict` maps names→ids via
`channel_names` (index→name). Detection: if a key isn't an int-coercible id (or doesn't match a
known id), treat as a name and map. `_SESSION_SCHEMA_VERSION` is bumped and finally **read** (today
it is written-but-never-read; the roadmap already flags this). Herb's real mixed session
(gate key `Live/Dead`, channel `Live&Dead`) is a migration test fixture.

## Phasing (each phase always-green + launch-verified)

1. **Runtime id-keying.** `c["fl"]` + `_state["fl"]["gates"]` keyed by id; `resolve_gates` /
   `cap_gate_targets` take id + `{id:name}`; gate dialog/readout-compute use id internally, resolve
   name for display. A name↔id bridge built from the live channel rows.
2. **Persistence + migration.** `mosaic_cells.csv` `fl` col + `fl_gates.json` id-keyed on write;
   `migrate_fl_identity` on read; schema bump + read. Round-trip + old-session-load tests.
3. **Rename handler (+ optional gate indicator).** A channel-name edit updates the id→name map only
   (nothing to migrate, since storage is id-keyed) and refreshes dependent UI.

## Testing

`resolve_gates` / `cap_gate_targets` are already pure + tested (`test_fl_channels.py` if present) →
TDD the new id + `{id:name}` signature. `migrate_fl_identity` gets its own unit tests incl. the real
`Live/Dead`→`Live&Dead` mixed case, duplicate names, the `f"ch{index}"` fallback, and already-id
input (idempotent). Always-green per step; GUI launch-verify per phase (behaviour-touching).

## Relationship to E17 (RamanDataset)

This is **groundwork** for E17: RamanDataset models FL readouts as stable-id `.obs` columns with a
separate display-name mapping — exactly this identity model. Not throwaway; a down payment.

## Critic corrections (folded in — from the 74-site adversarial sweep, 2026-07-08)

A parallel discovery workflow mapped **74** name-as-key sites (not 9) and adversarially critiqued the
design. Five corrections are now part of the design — each prevents a *silent* wrong-data outcome:

1. **Canonical id type = decimal STRING `"0"`, `"1"` — everywhere.** Three independent stringifiers
   (`mosaic_cells.csv` JSON `:10779/:11080`, `fl_gates.json` JSON `:10823/:11096`, and
   `sanitize_gates`' `out[str(ch)]` `app_state.py:74`) coerce keys through JSON to strings. If runtime
   used int `0` but a loaded value is `"0"`, `resolve_gates`' `fl.get(chan)` equality
   (`fl_channels.py:190`) silently misses → gate matches nothing. So the id is `str(int(index))` and
   every `c["fl"]`/gate write+read normalizes to it.
2. **`fl_channels.py` stays fully id-INTERNAL; translate to name only at the final display string.**
   `resolve_gates` is already key-agnostic (it emits `"{key}:{group}"` and re-reads `c["fl"][key]`),
   and `cap_gate_targets`/`gate_rank_direction` re-parse the key back out of the label. So gates keys,
   readout keys, and emitted labels must ALL be ids — the module needs no signature change. The
   **caller** maps `"{id}:{group}"` → `"{name}:{group}"` for human-facing export filenames/target
   names as the last step. (Emitting name-labels while keeping gates id-keyed would silently disable
   the per-group top-N cap and mis-report rank direction.)
3. **`channel_names` (id→name) persisted into `_state["fl"]` independently of the FL-image restore.**
   The image-restore block (`:11397`) is skipped when the FL file is missing, but gates + readouts
   (id-keyed) still restore — leaving no id→name map. FLState carries the names list; restore lands
   it regardless of whether the image loads, so `art["fl"]` + the Explore combo can always resolve.
4. **`schema_version` is bumped AND finally read.** It is currently written (`:10726`,
   `_SESSION_SCHEMA_VERSION` `:10378`) but never read. Migration branches on the version — no
   key-shape sniffing (which is ambiguous when a channel is literally named `"0"`).
5. **Guard the plane-index identity against FL-stack replacement (the single biggest risk).**
   `_apply_fl_loaded` clears readouts (`:7708`) but not gates; loading a *different/reordered* FL
   would silently apply old id-keyed gates to a different stain. So on a genuinely-new interactive FL
   load (`clear_readouts=True`) we **clear gates too**; session-restore (`clear_readouts=False`)
   keeps them. Plane-count/order change ⇒ clear (or hard-warn).

**Migration robustness** (`migrate_fl_identity`, pure + tested): map each name-key via (a) exact
`channel_names` name→index, (b) `f"ch{N}"` fallback → parse `N`, (c) already-a-decimal-id →
idempotent, (d) **single-channel fallback** → the one unmatched key maps to `"0"` (recovers Herb's
real `Live/Dead`/`Live&Dead` session and the single-stain workflow), (e) otherwise **loud orange
`_log` warning** listing unmapped keys — never a silent drop.

**Other folded-in details:** the Explore FL combo (`_sync_fl_combo :14301`) carries the id as
`itemData` so selection is id-exact (fixes duplicate/blank-name misgating); art cache tokens
(`:14575`, `:15107`) include a current-names hash so a rename still invalidates the cache
(ids alone wouldn't change).

## Revised phasing (4 always-green phases)

1. **Pure foundation (headless, zero GUI risk):** `migrate_fl_identity` + `str(int)` id-normalizer in
   `fl_channels.py`; add key-agnostic tests to `test_fl_channels.py` proving `resolve_gates`/`cap`/
   `rank` behave identically under id keys; migration tests incl. Herb's real case. Commit.
2. **Runtime source-of-truth id-keying + display translation:** readout write, both gate writers
   (dialog + Explore), all gate reads, the 3 export consumers (translate id→name labels), combo
   `itemData`, art build resolves id→name, token names-hash, gate-clear on new FL. Launch-verify.
3. **Persistence + migration + schema:** id-keyed `mosaic_cells.csv`/`fl_gates.json` on write;
   `migrate_fl_identity` on read; `channel_names` in FLState restored independently; schema bump +
   read. Launch-verify against Herb's real old session. Commit.
4. **Rename handler + FL-stack-replacement guard (+ optional gate indicator).** Launch-verify.

## Non-goals

- Not re-keying the `art`/Explore/analysis display layer (stays name-based by design).
- Not a general channel-reordering feature.
- Not fixing Herb's one already-saved mixed session in place (it loads via migration; he can rename
  the channel back or re-gate — no bespoke one-file migration).
