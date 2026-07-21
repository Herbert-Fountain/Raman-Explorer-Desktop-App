# Ralph-loop setup — how to run, monitor, and stop the cell-explorer feedback loop

> # ⛔ SUPERSEDED — DO NOT RUN (2026-07-21)
>
> The loop this document operates (`feedback_loop.md`) targets the old matplotlib UI in
> `src/cell_explorer.py`, **deleted 2026-07-09** (commit `e2b4973`); its verifier step launches a file
> that no longer exists. `docs/loop_status.jsonl` was never created and no box in
> `docs/planning/feedback_punchlist.md` was ever ticked, so this loop appears never to have completed an
> iteration. See the banner at the top of `feedback_loop.md` for what replaced it
> (`.claude/hooks/ralph_stop_hook.py` + `RALPH-LAUNCH.md`, `docs/superpowers/ralph-execution-protocol.md`,
> and the offscreen GUI harness in `docs/GUI_HARNESS.md`).
>
> Kept for reference — **retire/delete is the operator's call.**

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`. `src/cell_explorer.py` was deleted outright (2026-07-09) and has no current equivalent.*

## What this is

An autonomous loop that grinds through the cell-explorer UI feedback punchlist
without you in the chair. Each iteration:

1. Picks the next `[ ]` item from `docs/planning/feedback_punchlist.md`
2. Implements the fix
3. Spawns a **fresh-context subagent** to verify (no rationalization possible — the verifier has no memory of what was attempted)
4. Flips the checkbox, logs the outcome, schedules the next iteration

The loop terminates when:

- **All items done or blocked** → desktop notification: "feedback loop: COMPLETE (N done, M blocked)"
- **Stuck** → desktop notification: "stuck on IDxx" — item is marked `[!]` and the loop either continues with the next item OR exits if no progress was made for 3 iterations
- **Iteration cap** → after 30 iterations the loop sends a notification and stops, regardless

## Files

| Path | What it is |
|---|---|
| `docs/planning/feedback_punchlist.md` | The state file — checkbox list of every item. Edit this by hand if you want to add/remove items. |
| `docs/superpowers/loops/feedback_loop.md` | The loop prompt itself. Don't edit unless tuning behavior. |
| `docs/loop_status.jsonl` | Append-only log, one line per iteration. Loop reads this for stuck-detection. |

## Starting the loop

In Claude Code, in this project's directory:

```
/loop docs/superpowers/loops/feedback_loop.md
```

That fires the prompt once. The prompt schedules itself for the next iteration
(60 seconds out) at the end of its turn. The loop then runs **without further
input from you**.

Important: `/loop` with no interval argument means **dynamic pacing** — Claude
controls the schedule itself via `ScheduleWakeup`. The 60-second gap is set in
the prompt; tweak there if you want it faster or slower.

## Monitoring while it runs

Three ways:

1. **The Claude Code session window.** Each iteration prints its work in the
   normal Claude Code transcript. You can pop in anytime to see what's happening.

2. **Tail the status log:**
   ```powershell
   Get-Content "docs/loop_status.jsonl" -Wait -Tail 10
   ```
   That streams every new iteration entry as it gets appended. One line per iteration looks like:
   ```json
   {"ts":"2026-05-26T17:42:08","iter":7,"id":"ID03","outcome":"pass","note":"scree gap now 12px","files_changed":["src/cell_explorer.py"]}
   ```

3. **The punchlist itself.** Re-open `docs/planning/feedback_punchlist.md` periodically;
   checkboxes flip from `[ ]` → `[x]` (verified) or `[!]` (blocked) as work
   progresses. You can edit the file by hand mid-run if you want to add a new
   item or change priorities — the loop reads it fresh each iteration.

## Notifications

The loop sends a desktop `PushNotification` at every terminal event:

- ✅ `cell-explorer feedback loop: COMPLETE (N done, M blocked)`
- 🛑 `cell-explorer loop: hit 30-iteration cap, N items still [ ]`
- ⚠️ `cell-explorer loop: stuck on IDxx (description), marked blocked, continuing`
- ⛔ `cell-explorer loop: stuck — 3 consecutive iterations made no file changes`
- 🤔 `cell-explorer loop: IDxx needs human — <reason>` (per-item, when verifier returns `NEEDS_HUMAN`)

These pop on your desktop and on your phone if you have Claude Remote Control
connected. Notifications are intentionally rare — the loop doesn't ping you
for routine progress, only for things that need your attention.

## Stopping it early

Three ways:

1. **Wait for the natural terminal** (done, stuck, or cap). The loop won't run forever — the 30-iteration cap is the hard ceiling.

2. **Cancel from Claude Code** — press Esc to interrupt the current iteration, then the scheduled next-wakeup never fires.

3. **Edit the punchlist** — if you mark every remaining `[ ]` to `[x]` or `[!]` by hand, the loop's next iteration sees "all done" and exits with a notification.

## How rigorous the verification is

Each fix is verified by a **fresh-context subagent** dispatched via the `Agent`
tool with `subagent_type: "general-purpose"`. That subagent:

- Receives ONLY the punchlist item description + the explicit `verify:` procedure
- Has NO memory of the conversation, no awareness of what code was changed, no scope for rationalization
- Either runs the verification programmatically (preferred — pytest, smoke render, file check), OR launches the live UI via `computer-use` and exercises the actual feature, OR replies `NEEDS_HUMAN` if it can't decide
- Returns one of three exact strings: `VERIFIED: <evidence>`, `FAILED: <reason>`, `NEEDS_HUMAN: <why>`

This is the strongest verification we can get without a real test framework
because the verifier and implementer don't share context. If the implementer
"thinks" the fix works but it doesn't, the verifier catches it.

## Stuck-detection details

A single item that fails verification 3 times in the last 5 iterations gets
flipped to `[!]` and a notification fires. The loop continues with the next
unchecked item.

If 3 consecutive iterations made zero file changes (e.g. the model is just
spinning), the loop ends with a "no progress" notification — that almost
always means something structural is wrong and needs you to intervene.

## Adding items mid-run

Open `docs/planning/feedback_punchlist.md`, append a new line in the appropriate section:

```markdown
- [ ] **ID999** — <description>.
  - **verify**: <exact procedure>.
```

The loop will pick it up on its next iteration (items are processed in file order).

## Trust calibration

The loop's strength = the punchlist's quality. If a `verify:` line is vague
("looks good"), the verifier won't be able to give a useful PASS/FAIL — it'll
return `NEEDS_HUMAN` and you'll get pinged. Specific, testable `verify:` lines
("screenshot in PCA mode shows X" or "pytest src/test_foo.py passes") get the
loop unstuck on its own.

If you find yourself rejecting many `[x]` items as actually-not-done, the
fix is to tighten the punchlist's verify lines, not to fight the loop.
