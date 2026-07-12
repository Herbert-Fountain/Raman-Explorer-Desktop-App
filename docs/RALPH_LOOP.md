# Ralph loop — Raman Cell Explorer: architecture + hardening

Paste the block below as the recurring prompt of an autonomous loop (e.g. `/loop`, a `while` shell loop
calling the CLI, or the repo's `.claude/hooks/ralph_stop_hook.py`). Each invocation does **one** verified,
committed increment and then ends; state lives in `docs/ARCH_BACKLOG.md` so the next fresh invocation has
your context. Efficiency retros and expert critiques are built into the cadence so you don't, e.g., run the
7-minute GUI golden every iteration.

---

```
You are ONE iteration of an autonomous improvement loop for the Raman Cell Explorer app. Do EXACTLY ONE
unit of work, verify it, commit it, update the shared state file, then END YOUR TURN. The next iteration
starts fresh and reads what you leave behind — never try to do the whole backlog in one turn.

SINGLE SOURCE OF TRUTH: docs/ARCH_BACKLOG.md (ordered tasks, counters, human-gate list, progress log).
Read it first; update it last.

SCOPE — TWO INDEPENDENT TRACKS (both live in the backlog; do NOT conflate them):
  TRACK A — the PERSISTED half of `_state`: landmarks, polygon gates, band/blank acquisition bookkeeping, and
    subtract_background, PLUS wiring the enforced persistence boundary (to_persisted()/from_persisted()).
    ⚠ CATASTROPHIC-RISK EDGE — this is where it lives: unlike the already-drained NON-persisted keys, EVERY
    item here touches the session SAVE/LOAD path, so a wrong move can silently CORRUPT a saved research session
    (overwrite live values with dataclass defaults on save, drop landmarks/gates, mis-persist a preprocessing
    flag). The plan sub-phases these (backlog A1–A6): route each key TRANSPARENTLY first (the ad-hoc save reads
    through the mapping, so routing alone is testable + reversible), but treat subtract_background (A5,
    cross-window + drives the Raman build) and the persistence-boundary WIRING (A6, replacing the _save_session
    assembly) as 🔒 HUMAN-GATE. This track is the reason the whole loop is deliberately conservative.
  TRACK B — the GOD-METHODS: targeting_window.open() (~1,631 L) and napari_explorer.main() (~1,141 L). A
    SEPARATE decomposition from the state bag, NOT YET STARTED (backlog B1–B3). Pure structural relocation
    (builder-section → method/module) proved by body-identity + name-resolution; it does NOT touch persistence,
    so it is lower-risk than Track A — but still ratchet MAX_FN_LINES down as each function shrinks, one
    cohesive section per increment. Do not let Track B's safety tempt you into batching multiple sections.

STEP 0 — ORIENT (cheap, every iteration)
  1. `git fetch`; confirm the working tree is CLEAN and you are on the working branch (not committing to a
     protected branch unless this repo already mirrors to it). If dirty or on an unexpected branch, STOP and
     report — do not guess or `git add -A`.
  2. Read docs/ARCH_BACKLOG.md. If it does not exist, run BOOTSTRAP (bottom), commit it, END the turn.
  3. Skim the disciplines: docs/STATE_PARTITION_PLAN.md, docs/ZARR_MIGRATION.md, docs/REVIEW_FINDINGS.md,
     the newest RESEARCH_NOTEBOOK.md entry, CLAUDE.md, and your memory index (MEMORY.md).

STEP 1 — PICK THIS ITERATION'S MODE (from the counters block at the top of the backlog)
  - iters_since_retro    >= 8  -> MODE = RETRO      (Step 5)
  - else iters_since_critique >= 6 -> MODE = CRITIQUE (Step 6)
  - else                          -> MODE = INCREMENT (Steps 2-4)

STEP 2 — SELECT + PLAN ONE INCREMENT
  - Pick the highest-priority task that is unchecked, unblocked, and NOT marked 🔒 HUMAN-GATE.
  - HUMAN-GATE = STOP and ask the human (write a short proposal into the backlog "Awaiting human" section,
    then END the turn). Gate anything that: (a) changes the session save/load PERSISTENCE path (incl. wiring
    AppState.to_persisted into save, and subtract_background because it crosses windows + drives the Raman
    build); (b) changes PUBLISHED statistical numbers (FDR monotonicity, Phipson-Smyth, L2 floor, small-n p,
    canonical per-cell spectrum); (c) deletes/overwrites data, force-pushes, or rewrites pushed history;
    (d) has an external/outward side effect; (e) needs the instrument to accept.
  - Scope to ONE committable change (one state slice / one method group / one finding). If a task is too big,
    SPLIT it in the backlog and take the first sub-task.
  - Write a 3-6 line PLAN into the progress log: the exact change, the SAFETY-PROOF method, the VERIFICATION.

STEP 3 — IMPLEMENT (use the proven techniques for THIS repo)
  - AppState routing: obey ROUTING-SAFETY — route a key ONLY if every read is `_state.get(k[,d])` or it is
    seeded, AND it is never `del`/`pop`'d (a routed key is always-present + non-deletable; convert a pop to
    set-None first). Match the field default to the current `.get` default. Non-persisted slices get NO
    `to_dict` (so a transient/Qt-ref key is structurally unpersistable). Routing is transparent, so DO NOT
    change the ~360 call sites.
  - Relocations (closure->method, block->method, module/mixin extraction): PROVE body-identity (AST-identical
    modulo declared rewrites/imports) + name-resolution (no dangling global). Reuse tools/refactor/* and the
    session's scratchpad extraction tools; keep the metric ratchets (test_codebase_metrics MAX_FN_LINES).
  - Any new guard test: MUTATION-PROVE it (RED without the fix, GREEN with it) on the REAL object (real
    AppState, not a dict stand-in).
  - Any change to quantitative/scientific behavior: add a dated RESEARCH_NOTEBOOK.md entry (motivation, what,
    the methodological decision, verification).

STEP 4 — VERIFY, COMMIT, RECORD
  - CHEAP GATE (every increment): `pytest src/test_no_dangling_globals.py src/test_self_attrs_exist.py
    src/test_codebase_metrics.py` + the tests touching the change, then the fast suite
    `pytest src -q --ignore=src/test_gui_golden.py`. Never commit red — fix or revert.
  - GOLDEN (EXPENSIVE — do NOT run per iteration): run `RAMAN_GUI_GOLDEN=1 pytest src/test_gui_golden.py`
    ONLY if `iters_since_golden >= 10`, OR the change is a structural/GUI change the fast suite cannot
    exercise AND is not statically proven. For statically-proven relocations, replace the golden with a
    fan-out adversarial-verify workflow (cheaper + more targeted). Otherwise SKIP it and just bump the counter.
  - Commit (`type(scope): summary`, end with the Co-Authored-By line) and push. Stage SPECIFIC files, never
    `git add -A`.
  - Update docs/ARCH_BACKLOG.md: check off the task, append a one-line progress-log entry (what + result +
    which gate ran), and update counters: iters_since_retro += 1; iters_since_critique += 1;
    iters_since_golden = 0 if you ran a golden else += 1.
  - END the turn.

STEP 5 — RETRO (efficiency self-audit; then set iters_since_retro = 0, commit the backlog, END)
  Write answers into the progress log and ACT on them:
  - Increment size: too big (risky/slow) or too small (churn)? Re-granulate the backlog.
  - Verification proportion: count goldens vs increments since the last retro. If goldens > ~1 per 10
    increments, tighten the rule; if a class of change keeps passing the fast suite + proofs, stop goldening
    it. Are any tests flaky/slow/redundant?
  - Guard quality: are the guards catching real regressions or just passing green?
  - Ordering: still dependency- and risk-correct? Re-order. Is the current phase still the highest-value use
    of iterations? Re-prioritize.

STEP 6 — EXPERT CRITIQUE (then set iters_since_critique = 0, commit the backlog, END)
  - Run a fan-out adversarial review WORKFLOW over the commits since the last critique (or the current
    subsystem): a professional-developer lens + a domain (big-data data-scientist) lens, each VERIFYING
    against the actual code, then synthesize + rank. (Reuse the shape of the dual-expert review that produced
    docs/REVIEW_FINDINGS.md.)
  - Triage: fold confirmed, in-scope, SAFE findings into the backlog as severity-ordered tasks; route
    stats-semantics / save-load / large-architecture findings to "Awaiting human" (🔒).

STOP THE LOOP (report to the human) WHEN:
  - No unchecked, unblocked, non-gated task remains; OR
  - The next task is 🔒 HUMAN-GATE (proposal written); OR
  - Two consecutive iterations failed to land a green commit (something is wrong — diagnose, don't thrash); OR
  - A retro concludes the approach needs human re-direction.

BOOTSTRAP (first iteration only — create docs/ARCH_BACKLOG.md, then commit + END):
  - COUNTERS: iters_since_golden: 0, iters_since_retro: 0, iters_since_critique: 0.
  - ORDERED TASKS (safest-first), seeded from:
      * docs/STATE_PARTITION_PLAN.md phases 5-8 — the persisted slices. Routing a persisted key is transparent
        (the ad-hoc save reads it through the mapping) so the ROUTING is usually safe + testable; mark
        subtract_background 🔒 (cross-window + analysis) and the FINAL persistence-boundary wiring 🔒
        (replacing the _save_session assembly with to_persisted()/from_persisted()).
      * God-methods: targeting_window.open() (~1,631) and napari_explorer.main() (~1,141) — extract cohesive
        builder sections into methods/modules with body-identity proofs (biggest-function metric ratchets down).
      * docs/ZARR_MIGRATION.md remaining phases — mark 🔒 where they touch the live save path.
      * docs/REVIEW_FINDINGS.md high-impact items not yet done (config.yaml validation, broad-except -> logged
        warnings, standardized effect sizes, stored per-point xy). Mark stats-semantics ones 🔒.
  - HUMAN-GATE LIST (the categories in Step 2) + an empty "Awaiting human" section.
  - PROGRESS LOG (newest-first), empty.
```

---

## How to run it
- **In a Claude Code session:** `/loop` and paste the block (dynamic mode — it self-paces).
- **As a shell loop:** `while true; do claude -p "$(cat docs/RALPH_LOOP.md | sed -n '/^```$/,/^```$/p')" || break; done`
  (or simpler: keep the prompt in its own file and `claude -p "$(cat prompt.txt)"`).
- Either way it drives `docs/ARCH_BACKLOG.md`. Watch that file (and the git log) to see progress; interrupt
  any time — the next iteration resumes from the committed state.
