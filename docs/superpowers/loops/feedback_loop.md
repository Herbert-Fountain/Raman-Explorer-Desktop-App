# Ralph-loop: work the cell-explorer feedback punchlist autonomously

> # ⛔ SUPERSEDED — DO NOT RUN (2026-07-21)
>
> **This loop targets an application that no longer exists.** It drives
> `docs/planning/feedback_punchlist.md`, a checklist of fixes to the old parallel **matplotlib** UI in
> `src/cell_explorer.py` — deleted outright on **2026-07-09** (commit `e2b4973`) together with the legacy
> Setup/Analysis modes. The verifier prompt in step 6 launches `python src/cell_explorer.py --config
> configs/config.yaml`, which is **unrunnable**, not merely mis-pathed. Nothing in the repo drives this
> loop: `docs/loop_status.jsonl` does not exist, the punchlist has never had a box ticked (0 of 54), and
> the only reference to this file is the sibling `README.md`.
>
> **What replaced it.** Autonomous execution now runs on the Stop-hook Ralph loop
> (`.claude/hooks/ralph_stop_hook.py`, machine-local/gitignored; armed via a state file — see
> `RALPH-LAUNCH.md` at the repo root) under the rules in `docs/superpowers/ralph-execution-protocol.md`,
> working a plan from `docs/superpowers/plans/`. The app entry point is
> `python -m raman.app.napari_explorer`, and GUI verification is the offscreen harness
> (`python -m raman.app.gui_capture`, see `docs/GUI_HARNESS.md`) rather than computer-use screenshots of
> a live window.
>
> Kept as a record of the loop pattern — **retire/delete is the operator's call**, not an agent's.

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`. `src/cell_explorer.py` was deleted outright (2026-07-09) and has no current equivalent.*

This is a self-pacing prompt for `/loop`. Each invocation does ONE iteration:
picks the next `[ ]` item from the punchlist, implements the fix, verifies
with a fresh subagent, updates state, and reschedules itself — unless the
loop is done or stuck.

## Files this prompt reads/writes

- `docs/planning/feedback_punchlist.md` — the source-of-truth checklist. You read it, find the next `[ ]` item, and flip the box when verified.
- `docs/loop_status.jsonl` — append-only log; one JSON line per iteration. Used for stuck-detection. Create the file if missing.
- `src/**` — implementation code you edit to fix items.

## Iteration steps (do these in order each turn)

### 1. Read state

- Read `docs/planning/feedback_punchlist.md`.
- Read the LAST 20 lines of `docs/loop_status.jsonl` (or fewer if shorter).
- Parse: how many iterations have run total (`iter_n`)? Which item IDs have how many `fail` outcomes recently?

### 2. Termination guards (check BEFORE doing work)

In order:

a. **All done.** If every actionable item in the punchlist is `[x]` (verified done) or `[!]` (blocked, manual review): send a `PushNotification` with message `cell-explorer feedback loop: COMPLETE (N done, M blocked)`. DO NOT call ScheduleWakeup. END.

b. **Iteration cap.** If `iter_n >= 30`: send `PushNotification` "cell-explorer loop: hit 30-iteration cap, N items still [ ]". DO NOT reschedule. END.

c. **Stuck on one item.** If a single item ID has appeared with status `fail` in **≥ 3 of the last 5 iterations**: flip that item to `[!]` in the punchlist with a one-line "blocked: <last error summary>" annotation. Send `PushNotification` "cell-explorer loop: stuck on IDxx (X), marked blocked, continuing". DO NOT end — continue to the next item.

d. **No progress.** If the LAST 3 iterations all had outcome `no_changes` (no file edits made): send `PushNotification` "cell-explorer loop: stuck — 3 consecutive iterations made no file changes. Investigate manually." DO NOT reschedule. END.

If any (a, b, d) fired, stop here. If (c) fired, continue to step 3 with the next item.

### 3. Pick the next unchecked item

Find the first `[ ]` line in the punchlist (in file order). Extract the ID and the `**verify**:` line. If no `[ ]` items remain, jump back to 2a.

### 4. Implement the fix

- Read the relevant source files (e.g. `src/cell_explorer.py`) for context.
- Make the minimum code change that satisfies the item description.
- DO NOT touch unrelated code.
- If the fix is genuinely uncertain (e.g. matplotlib version-specific behavior), look up the docs or experiment in a throwaway script before editing the main file.

### 5. Smoke check (yourself, fast)

Run the relevant existing smoke script(s) and `pytest`:

```
cd "C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project"
python -m pytest src/ -q
python src/_smoke_polish_ui.py     # if UI-related
```

If pytest fails, fix it before continuing. If the smoke script fails with an error in YOUR changes, fix it. (Pre-existing failures unrelated to your fix should be flagged in your status log entry but don't block.)

### 6. Spawn a fresh-context verification subagent

Use the `Agent` tool with `subagent_type: "general-purpose"`. The subagent gets NO prior context — give it everything it needs in the prompt:

```
You are verifying a single fix to the cell_explorer.py UI. You have no
context beyond this prompt.

## Item being verified
ID: <IDxx>
Description: <one-line item description>
Verify procedure: <exact text from the punchlist's **verify** line>

## What you must do
1. Try the verification procedure exactly as written.
2. If the procedure requires LIVE UI interaction:
   - Call mcp__computer-use__request_access for "Python 3.14 (64-bit)" if not already granted.
   - Launch the UI in a background process:
       cd "C:/Code/Single Cell Area Scan Raman & Fluorescence Overlay Project" && python src/cell_explorer.py --config configs/config.yaml
   - Wait 6 seconds, take a screenshot, perform the click/drag described, screenshot again.
   - Press 'q' to close the UI when done.
3. If the procedure can be checked programmatically (file exists, test passes, smoke render shows the right thing), do that instead — it's faster and more reliable.

## Return format (strict)
Reply with exactly one of:
  VERIFIED: <one-sentence evidence>
  FAILED: <one-sentence reason + observation>
  NEEDS_HUMAN: <one-sentence why you cannot decide>

Nothing else. No preamble.
```

### 7. Update state

Based on the subagent's reply:

- **VERIFIED** → edit `docs/planning/feedback_punchlist.md`, change the item's `[ ]` to `[x]`. Append a JSONL line to `docs/loop_status.jsonl`:
  ```json
  {"ts": "<ISO timestamp>", "iter": <iter_n+1>, "id": "<IDxx>", "outcome": "pass", "note": "<subagent evidence>"}
  ```
- **FAILED** → leave the box `[ ]`. Append:
  ```json
  {"ts": "<ts>", "iter": <iter_n+1>, "id": "<IDxx>", "outcome": "fail", "note": "<reason>"}
  ```
  This item will be retried next iteration (and stuck-detector will catch persistent failures).
- **NEEDS_HUMAN** → flip the item to `[!]`. Append:
  ```json
  {"ts": "<ts>", "iter": <iter_n+1>, "id": "<IDxx>", "outcome": "needs_human", "note": "<reason>"}
  ```
  Send a `PushNotification`: "cell-explorer loop: IDxx needs human — <reason>". The loop continues to the next item.

Also append `"files_changed": [<list>]` to that JSONL line, so the no-progress detector in step 2d can read it.

### 8. Reschedule

If you reached this step (i.e. termination guards did not trigger): call:

```
ScheduleWakeup(
  delaySeconds: 60,
  reason: "iteration <iter_n+1> finished; next item from punchlist",
  prompt: <THIS ENTIRE LOOP PROMPT, verbatim>
)
```

The prompt MUST be identical to the one you're reading right now so the next wake-up starts another iteration of this same loop.

### 9. End your turn

After ScheduleWakeup, do NOT do anything else. Your job for this iteration is done. The next iteration fires on schedule.

## Important guardrails

- **Never** call ScheduleWakeup at the same time as sending a "COMPLETE" or "stuck" notification — those are terminal states.
- **Never** edit `docs/loop_status.jsonl` by hand-rewriting — only APPEND new lines.
- **Never** touch tests outside the failing assertion that motivated the fix (no quietly-relaxing tolerances).
- **Never** modify the punchlist text beyond the checkbox character (and the optional one-line "blocked:" annotation when marking `[!]`).
- If matplotlib is misbehaving for a UI fix, prefer experimentation in a throwaway script (e.g. `src/_loop_scratch_<IDxx>.py`) before editing the main file. Delete the scratch when done.
- If you find yourself going down a rabbit hole (>30 min of one iteration), STOP the implementation, mark the item `[!]` with a "deferred: hit complexity wall — <one-sentence summary>" note, and continue.
