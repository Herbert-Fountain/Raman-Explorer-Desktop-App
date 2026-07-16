# RALPH-LAUNCH — overnight autonomous build of the cross-session re-acquisition feature

A pre-built, self-continuing Ralph loop that works through the **entire** re-acquisition
implementation plan (all 4 phases, ~23 TDD tasks) overnight, on an **isolated branch**, without
stopping to ask questions. It journals anything it truly can't decide so you handle it in the morning.

## Honest note on "auto-start"
A markdown file cannot execute anything on its own. The loop is driven by the project **Stop hook**
(`.claude/hooks/ralph_stop_hook.py`), which re-feeds a mission prompt every turn **as long as the
state file `.claude/ralph-loop.local.md` exists**. So launching is: **arm the state file (one
command) + send one kickoff message.** After that first turn it runs fully hands-off until it emits
its completion promise, hits its iteration cap (400), or you cancel.

## Already prepared for you
- **Isolated worktree:** `C:/Code/raman-reacq-build` on branch `feat/reacq-build` (off latest `main`).
- **The armed loop prompt**, staged at `.claude/reacq-ralph.ready.md` (local; gitignored). This holds
  the full mission prompt + the checklist of all 4 phases.

## Launch (tonight)
1. Open a **fresh** Claude Code session in this repo, on **Opus**, in an **auto-accept /
   skip-permissions** mode (so it does not stall on per-command approvals while you sleep — the
   isolation below is what makes that safe).
2. **Arm the loop.** Git Bash:
   `cp .claude/reacq-ralph.ready.md .claude/ralph-loop.local.md`
   PowerShell: `Copy-Item .claude/reacq-ralph.ready.md .claude/ralph-loop.local.md`
3. **Kick it off** — send one message: `Begin.`
   The assistant does a chunk of work and ends its turn; the Stop hook re-feeds the mission prompt;
   the loop continues itself from there.

## Stop / monitor / review
- Stop early anytime: `/cancel-ralph`, or delete `.claude/ralph-loop.local.md`.
- It ends on its own when it emits
  `<promise>re-acquisition build complete or all remaining tasks blocked</promise>` or reaches 400 iterations.
- **In the morning:**
  - `git -C "C:/Code/raman-reacq-build" log --oneline feat/reacq-build`
  - read `C:/Code/raman-reacq-build/docs/superpowers/reacq-loop-journal.md` for what got done, what it
    flagged `BLOCKED-FOR-HERB`, and any `GOLDEN CHANGED (needs Herb's eyes)` items.
  - review, then merge `feat/reacq-build`.

## Why it is safe to run unattended
- **All work is on the isolated worktree/branch; it never pushes and never touches `main`.** Worst
  case is a branch you delete.
- It never reads or modifies real session data (synthetic fixtures only), and it may not weaken any
  guard/test/CI/hook.
- **Caveat:** the full mechanical safety-rails we designed (H1–H15) are **not built yet**, so tonight
  the safety is enforced-by-isolation + trusted-prose, not a hard sandbox. Review the branch before
  merging.

The full mission prompt lives in `.claude/reacq-ralph.ready.md`. To re-scope a future run (e.g. Phase 1
only, or a fresh feature), edit that file's checklist/scope and re-arm.
