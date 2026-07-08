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

## Non-goals

- Not re-keying the `art`/Explore/analysis display layer (stays name-based by design).
- Not a general channel-reordering feature.
- Not fixing Herb's one already-saved mixed session in place (it loads via migration; he can rename
  the channel back or re-gate — no bespoke one-file migration).
