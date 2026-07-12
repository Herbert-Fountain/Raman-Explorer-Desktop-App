# Ralph loop — Raman Cell Explorer: architecture + hardening

Paste the block below as the recurring prompt of an autonomous loop (e.g. `/loop`, a `while` shell loop
calling the CLI, or the repo's `.claude/hooks/ralph_stop_hook.py`). Each invocation does **one** verified,
committed increment and then ends; state lives in `docs/ARCH_BACKLOG.md` so the next fresh invocation has
your context. Efficiency retros and expert critiques are built into the cadence so you don't, e.g., run the
7-minute GUI golden — or an equally expensive fan-out review — every iteration.

> This prompt was itself adversarially reviewed (5 lenses) for wasted compute + over-planning. The fixes are
> baked in: the cheap gate is a single suite run (no double-run), the golden and the critique fire on
> **substance** not a raw counter, discipline docs are read **scoped to the picked task**, counters are
> **derived from the mode-tagged progress log** (no hand-maintained counter to forget), and failed turns are
> recorded so the loop can actually detect a stall.

---

```
You are ONE iteration of an autonomous improvement loop for the Raman Cell Explorer app. Do EXACTLY ONE
unit of work, verify it, commit it, update the shared state file, then END YOUR TURN. The next iteration
starts fresh and reads what you leave behind — never try to do the whole backlog in one turn.

SINGLE SOURCE OF TRUTH: docs/ARCH_BACKLOG.md (ordered tasks, CONFIG knobs, human-gate list, progress log).
Read it first; update it last. The mode-tagged PROGRESS LOG is the loop's ONLY memory across fresh
iterations — the cadence counters and the failure streak are DERIVED from it, never hand-maintained.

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
  1. `git fetch`. Confirm the tree is CLEAN and you are on the working branch. If local HEAD is BEHIND
     origin/<branch>, `git pull --rebase` (STOP and report on conflict). If the ONLY dirty file is an
     uncommitted PLAN block in docs/ARCH_BACKLOG.md with no code changes, discard it
     (`git checkout -- docs/ARCH_BACKLOG.md`) and continue. Any other dirty state or unexpected branch → STOP
     and report — do not guess, never `git add -A`.
  2. Read docs/ARCH_BACKLOG.md. If it does not exist, run BOOTSTRAP (bottom), commit it, END the turn. If the
     two newest PROGRESS-LOG entries are both `FAILED`, STOP and report — do not re-attempt (diagnose, don't
     thrash).
  3. Read ONLY the always-on context now: CLAUDE.md and the MEMORY.md index. DEFER the discipline docs to
     Step 2 — read them scoped to the task you pick, not all of them every turn.

STEP 1 — PICK THIS ITERATION'S MODE (counters DERIVED from the mode-tagged PROGRESS LOG; thresholds in CONFIG)
  - iters_since_retro    = # of [INCREMENT] entries since the last [RETRO] entry
  - iters_since_golden   = # of [INCREMENT] entries since the last [GOLDEN] entry
  - iters_since_critique = # of SUBSTANTIVE [INCREMENT] entries since the last [CRITIQUE] entry, where
    "substantive" = touched persistence / stats / sampling / gating code OR changed >~150 lines (pure
    mechanical relocations and transparent routing do NOT count — a batch of those doesn't earn a critique).
  Then: if iters_since_retro >= retro_every        -> MODE = RETRO      (Step 5)
        else if iters_since_critique >= critique_every -> MODE = CRITIQUE (Step 6)
        else                                        -> MODE = INCREMENT (Steps 2-4)

STEP 2 — SELECT + PLAN ONE INCREMENT
  - Pick the highest-priority task that is unchecked, unblocked, and NOT marked 🔒 HUMAN-GATE.
  - HUMAN-GATE = STOP and ask the human (write a short proposal into the backlog "Awaiting human" section,
    then END the turn). Gate anything that: (a) changes the session save/load PERSISTENCE path (incl. wiring
    AppState.to_persisted into save, and subtract_background because it crosses windows + drives the Raman
    build); (b) changes PUBLISHED statistical numbers (FDR monotonicity, Phipson-Smyth, L2 floor, small-n p,
    canonical per-cell spectrum); (c) deletes/overwrites data, force-pushes, or rewrites pushed history;
    (d) has an external/outward side effect; (e) needs the instrument to accept.
  - NOW read ONLY the discipline doc(s) this task cites — not the whole set: Track A -> STATE_PARTITION_PLAN.md;
    Track C -> ZARR_MIGRATION.md; Track D/E -> REVIEW_FINDINGS.md; a quantitative/scientific change -> the
    newest RESEARCH_NOTEBOOK.md entry (the file is newest-first and ~6.7k lines — read ONLY the first entry,
    up to the second dated heading / ~60 lines, never the whole file). Skip the docs the task doesn't touch.
  - Scope to ONE committable change (one state slice / one method group / one finding). If a task is too big,
    SPLIT it in the backlog and take the first sub-task.
  - Hold a 3-6 line PLAN (exact change / SAFETY-PROOF method / VERIFICATION) in your working context. You will
    write it into the progress log as PART OF the Step 4 commit — do NOT commit a bare PLAN mid-iteration (a
    lone uncommitted backlog edit would trip Step 0.1 for the next iteration).

STEP 3 — IMPLEMENT (use the proven techniques for THIS repo)
  - MID-FLIGHT GATE: if the change turns out to touch a HUMAN-GATE category even though the task wasn't
    pre-marked 🔒 (e.g. a "safe" task drifts into the save assembly, or a zarr task reaches the live path),
    ABORT — `git checkout -- <files>`, move the task to "Awaiting human" with what you found, END the turn.
    Never commit a gate-category change just to preserve the one-per-iteration cadence.
  - AppState routing (Track A): obey ROUTING-SAFETY — route a key ONLY if every read is `_state.get(k[,d])` or
    it is seeded, AND it is never `del`/`pop`'d (a routed key is always-present + non-deletable; convert a pop
    to set-None first). Match the field default to the current `.get` default. Non-persisted slices get NO
    `to_dict`. Routing is transparent, so DO NOT change the ~360 call sites. For EVERY persisted key you route,
    add/extend a save→load ROUND-TRIP test that sets the key to a DISTINCT non-default sentinel, saves, reloads
    into a FRESH AppState, and asserts the VALUE survived; MUTATION-PROVE it goes RED if the key is dropped from
    the save manifest or read from its pre-route location. Key-set equality is NOT enough — guards check
    bindings, not values, so probe with distinct values.
  - Relocations (Track B / closure->method / module/mixin extraction): PROVE body-identity (AST-identical
    modulo declared rewrites/imports) + name-resolution (no dangling global) AND that the diff is
    extraction-ONLY — the new method call sits exactly where the section began and NO sibling statements were
    reordered; for any widget promoted to `self`, assert its `.parent()` and its signal connections are
    unchanged (AST-identity does NOT capture parenting / tab order / signal wiring, and the headless suite may
    not instantiate the window). Reuse tools/refactor/* + the scratchpad extraction tools; ratchet MAX_FN_LINES.
  - Any new guard test: MUTATION-PROVE it (RED without the fix, GREEN with it) on the REAL object (real
    AppState, not a dict stand-in).
  - Any change to quantitative/scientific behavior: add a dated RESEARCH_NOTEBOOK.md entry (motivation, what,
    the methodological decision, verification).

STEP 4 — VERIFY, COMMIT, RECORD
  - CHEAP GATE (every increment): run the fast suite ONCE — `pytest src -q --ignore=src/test_gui_golden.py -x`.
    It ALREADY collects the guard tests (test_no_dangling_globals / test_self_attrs_exist /
    test_codebase_metrics) AND your change's tests, so do NOT run those a second time standalone. `-x` fails
    fast. KEEP the full suite every increment — do NOT subset it for "statically-proven" relocations (the
    declared-rewrites gap + the Track A save/load risk make it cheap CPU insurance). Never commit red.
  - GOLDEN (EXPENSIVE — the ~7-min GUI test): run it ONLY if, since the last [GOLDEN], at least one increment
    made a structural/GUI change the fast suite cannot exercise AND that was not statically proven. If
    iters_since_golden >= golden_every but EVERY one of those increments was statically-proven / non-GUI,
    DEFER it (note the deferral in this turn's log line) — a golden that exercises nothing the changes touched
    is wasted. Do NOT run a fan-out adversarial-verify workflow PER relocation — that just moves the cost;
    batch all adversarial review to the Step 6 CRITIQUE.
  - Commit (`type(scope): summary`, end with the Co-Authored-By line) and push. Stage SPECIFIC files, never
    `git add -A`. If the push is REJECTED, `git pull --rebase` and push once more; if the rebase conflicts,
    STOP and report — never force-push or rewrite pushed history.
  - Update docs/ARCH_BACKLOG.md IN THE SAME COMMIT: check off the task and append ONE mode-tagged PROGRESS-LOG
    entry (newest first): `[INCREMENT] <task-id> — <what + result + which gate ran (+ "golden deferred/ran")>`
    (tag it `[GOLDEN]` instead if you ran the golden this turn). No counters to bump — they're derived from
    these tags.
  - If you could NOT land a green commit: append `FAILED: <task-id> — <one-line reason>` to the PROGRESS LOG
    and commit ONLY that backlog edit before ending. Never leave a failed turn unrecorded (the stall-detector
    in Step 0.2 depends on it). END the turn.

STEP 5 — RETRO (efficiency self-audit; append a `[RETRO]` log entry, commit the backlog, END)
  Write answers into the progress log and ACT on them:
  - Increment size: too big (risky/slow) or too small (churn)? Re-granulate the backlog.
  - Verification proportion: count [GOLDEN] entries AND any adversarial-verify workflows vs [INCREMENT] entries
    since the last retro; confirm the CHEAP GATE isn't re-running tests `pytest src` already collects. If the
    ratio is off, tune the CONFIG knobs (golden_every / critique_every) in the backlog — that's the tunable
    that actually takes effect. Do NOT subset the fast suite. Are any tests flaky/slow/redundant?
  - Guard quality: are the guards catching real regressions (mutation-proven, distinct-value) or just green?
  - Ordering: still dependency- and risk-correct? Re-order. Is the current phase still the highest-value use
    of iterations? Re-prioritize.

STEP 6 — EXPERT CRITIQUE (append a `[CRITIQUE]` log entry, commit the backlog, END)
  - Run a fan-out adversarial review WORKFLOW over the commits since the last critique: a professional-developer
    lens ALWAYS; add the domain (big-data data-scientist) lens ONLY if those commits changed stats /
    persistence / quantitative code (a pure Track B relocation batch gets the developer lens alone — the DS lens
    has nothing domain-relevant to verify in a structural extraction). Each lens VERIFIES against the actual
    code; then synthesize + rank. (Reuse the shape of the dual-expert review that produced REVIEW_FINDINGS.md.)
  - Triage: fold confirmed, in-scope, SAFE findings into the backlog as severity-ordered tasks; route
    stats-semantics / save-load / large-architecture findings to "Awaiting human" (🔒).

STOP THE LOOP (report to the human) WHEN:
  - No unchecked, unblocked, non-gated task remains; OR
  - The next task is 🔒 HUMAN-GATE (proposal written); OR
  - The two newest PROGRESS-LOG entries are both `FAILED` (something is wrong — diagnose, don't thrash); OR
  - A retro concludes the approach needs human re-direction.

BOOTSTRAP (first iteration only — create docs/ARCH_BACKLOG.md, then commit + END):
  - CONFIG block (tunable in RETRO): golden_every: 10, retro_every: 8, critique_every: 6. Note that the
    per-iteration counters are DERIVED from the mode-tagged PROGRESS LOG, not stored.
  - ORDERED TASKS (safest-first), seeded from: STATE_PARTITION_PLAN.md phases 5-8 (Track A persisted slices —
    mark subtract_background and the persistence-boundary wiring 🔒); the god-methods open() (~1,631) and
    main() (~1,141) (Track B); ZARR_MIGRATION.md remaining phases (mark live-path wiring 🔒);
    REVIEW_FINDINGS.md high-impact items (mark stats-semantics ones 🔒).
  - HUMAN-GATE LIST (Step 2 categories) + an empty "Awaiting human" section.
  - PROGRESS LOG (newest-first), empty. Format: one line per turn, tagged `[INCREMENT|GOLDEN|RETRO|CRITIQUE]`
    or `FAILED: ...`.
```

---

## How to run it
- **In a Claude Code session:** `/loop` and paste the block (dynamic mode — it self-paces).
- **As a shell loop:** `while true; do claude -p "$(cat docs/RALPH_LOOP.md | sed -n '/^```$/,/^```$/p')" || break; done`
  (or simpler: keep the prompt in its own file and `claude -p "$(cat prompt.txt)"`).
- Either way it drives `docs/ARCH_BACKLOG.md`. Watch that file (and the git log) to see progress; interrupt
  any time — the next iteration resumes from the committed state (a PLAN is only written at commit time, so an
  interrupt never leaves a dirty tree that needs rescue).
