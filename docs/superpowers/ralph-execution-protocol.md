# Ralph execution protocol (autonomous plan execution)

How a Ralph-looped session executes the plate/ML/zarr plans autonomously — grinding the
checkbox tasks, and, at judgment gates, standing in for a human via **two expert personas with a
Herb-persona tiebreaker** (Herb's directive, 2026-07-15). Applies to every `…/plans/*.md` and
`…/specs/*.md` in this set. Pair with the repo's existing Ralph tooling
(`/ralph-loop`, `/cancel-ralph`) and `ARCH_BACKLOG.md`'s `🔒` convention.

---

## 1. The per-task loop

Each iteration:
1. Pick the **top unchecked `- [ ]`** in the active plan, in order.
2. **TDD:** write the failing test → run (expect RED) → implement the minimal code → run (expect
   GREEN) → run the **fast suite + structural guards** (`test_no_dangling_globals`,
   `test_self_attrs_exist`, `test_codebase_metrics`, `test_no_bare_prints`).
3. **Commit** (Ralph's memory is git — committed progress is what the next iteration sees).
4. Check the box `- [x]` and move to the next task.
5. Emit the phase **completion promise** (`<promise>ZARR-Z1-COMPLETE</promise>`) only when every
   task in the phase is `- [x]` and green. Run under a **`--max-iterations` cap**.

One task per iteration. Never skip the RED step (a test that was never red proves nothing).

**Golden discipline — never per iteration.** The per-iteration gate is the fast suite + structural
guards + **headless offscreen unit/smoke tests** — *not* the slow GUI golden. Lesson already
learned: a full golden is minutes per run and has caught **zero** bugs the fast suite + static
guards didn't, for statically-provable changes. Run goldens **only at a checkpoint where visual
output actually changed** (a UI-touching phase boundary, or a change a persona flags as visually
risky), and then as a **batch** — the vision-capable persona (§2) blesses the batch, escalating only
genuinely ambiguous renders to Herb.

---

## 2. Judgment gates — the two-persona human-substitute

A task marked **`🔒`** needs judgment, not just a green test. **Do not stop for a human by
default.** Instead run an internal review with two personas, and log their reasoning in the commit
message + `RESEARCH_NOTEBOOK.md` so it is auditable:

- **Persona A — Professional software developer.** Judges: engineering soundness, correctness,
  blast radius, maintainability, testability, migration/rollback safety.
- **Persona B — Research ML / big-data-pipeline data scientist** (experienced with cutting-edge
  tools and methods for research ML pipelines). Judges: scientific validity, leakage,
  reproducibility, statistical honesty, whether the approach is defensible and generalizes.

Each persona states an opinion, and **may pose and answer its own clarifying questions**. The
personas are **vision-capable**: when a task changes visual output, the loop renders the GUI surface
offscreen (the existing headless harness → a PNG) and the persona **reads the image** to judge it —
so a golden bless is a persona capability, not human-only.

- **Consensus → proceed** per their agreed recommendation.
- **Disagreement → the Herb-persona tiebreaker.** Decide as Herb would: **bias toward rigor and
  delayed gratification — the longer-term, higher-impact, scientifically-defensible solution over
  the quick one.** Record the disagreement and how it was resolved.

This is deliberately the same dual-lens (dev + data-scientist) adversarial review that caught the
real P0s during planning — now applied continuously at execution.

### 2a. Review-materials handshake — **no blind reviews** (safety)

A persona must never judge a material it cannot actually see or hold. Before every review:

1. **Declare (loop → personas).** State exactly (a) *what* is under review and (b) the specific
   materials the personas need to receive to judge it — e.g. "the new render `plate_A.png`, the
   blessed reference `plate_ref.png`, the pixel-diff, the tree/JSON goldens, the failing-test output."
2. **Confirm receipt (personas → loop).** Each persona must **explicitly confirm receipt of each
   listed material with a *specific* acknowledgement** ("received `plate_A.png` — it shows a 4×6
   grid with…"), not a generic "ok." A vague or missing confirmation counts as **not received.**
3. **Missing / uncapturable → self-heal, don't skip.** If any required material doesn't exist or
   can't be captured — the harness produced no such artifact (no golden scenario renders this
   surface, the offscreen capture failed, the log wasn't emitted) — the review **halts** and the
   loop's **next task becomes building/adjusting the golden or harness to actually capture it** (add
   the scenario, wire the render/screenshot, emit the artifact). The review resumes only after the
   personas **re-confirm receipt.**
4. **No verdict without confirmed materials.** A judgment issued on unconfirmed materials is
   **invalid** — it cannot satisfy a `🔒` gate or emit a completion promise.

*Why this is a safety, not ceremony:* an LLM persona asked to review an image it was never given
tends to confabulate a plausible pass. The handshake converts a harness capability-gap from an
**invisible rubber-stamp** into an explicit, self-healing "build the missing capture" task.

---

## 3. Gates that still require the real human

The personas stand in for *judgment* — **including visual judgment** (they view offscreen renders,
§2) — but two things genuinely can't be delegated. For these, **proceed with everything else, leave
a `TODO(herb)` in the notebook, and withhold the phase promise until resolved** — never fabricate:

1. **Real-world domain values / empirical facts** — e.g. the 24-well plate growth area (cells/cm²
   denominator), or confirming whether the 532 nm / Fixable-Blue Raman artifact empirically exists.
   Herb supplies them (or runs the empirical check and reads it).
2. **Irreversible / destructive actions on real data** — never auto-approved by personas; forbidden
   outright by §5.

A genuinely *ambiguous* visual change may also escalate to Herb — but a clear-cut golden bless the
vision-capable persona handles itself (§2), and goldens are run **batched, not per iteration** (§1).

---

## 4. The equivalence gate (Decision 3) — loop-runnable on real data

Because the loop runs on Herb's machine with the real sessions, the crown-jewel gate is
machine-checkable, not a human stop:

- The loop runs **`scripts/verify_zarr_equivalence.py`**: reads the real session path from
  `RAMAN_ZARR_VERIFY_SESSION` (default `Save_Session_21…zip`; may loop over both saved sessions);
  loads the `.zip` → writes an `.rmz` **to a temp/scratch dir only** → reloads both → **builds the
  art from both restored states and asserts art-and-stat bit-identity** (`X`, `ids`,
  `point_spectra`, `gate_group`, `fl`, `area`, a Group-Stats permutation result, `validate_or_raise`)
  → records peak RSS + timing → **exit 0 = PASS**.
- **Z2.2 and the post-Z4 / post-Z5 re-runs** become loop tasks: run the script → PASS → check off +
  commit + continue; FAIL → the failing coverage/wiring task is *not* done → iterate.
- **First PASS:** the two personas review the *harness logic* ("does this assertion test the right
  thing?") as the judgment substitute — but the notebook entry is flagged `TODO(herb): spot-check`,
  because a green test on a wrong assertion is the real hazard. The loop proceeds; Herb spot-checks
  asynchronously.
- The `.rmz`-default **flip (Z6.1)** is a `🔒` judgment gate: the personas may approve it **only when
  the objective criteria are provably met** (all tests green, art-and-stat parity on the real
  session recorded post-Z4 and post-Z5, `.bak` retention in place) — otherwise it waits.

---

## 5. Data-safety hard rules (override the loop; non-negotiable)

1. `data/targeting/sessions/*.zip` and all real research data are **READ-ONLY.** Every generated
   `.rmz`/`.zip` goes to a temp/scratch dir.
2. On the first real `.zip → .rmz` upgrade, keep the original as `.bak` — **never overwrite in
   place.**
3. The loop must **never delete or overwrite a real session**, and must assert the original's
   `sha256` is unchanged after any equivalence run.
4. A store whose schema is newer than the app **hard-refuses to load** (not a warning).
5. Run where the `.venv` + data live (Herb's machine / the primary checkout with `.[zarr]`
   installed) — **not** the planning worktree, which has neither.

---

## 6. Environment & scope

- **Execution branch:** `docs/planning-consolidated`, **rebased onto current `main`** first (so
  cited line numbers agree — see `planning-gaps-and-decisions.md` gap #1).
- **Active plan order:** the zarr transition plan first (it's the foundation), then the plate/ML
  program plan's Phase 0, then later phases (each gets its own detailed plan when reached).
- **Retire the overlapping `ARCH_BACKLOG` Ralph tracks** (`C2` zarr wiring, `A6` persistence
  boundary) — the reviewed zarr/plate plans now own those files — and reconcile the backlog's stale
  state (`main()`=827, not 1091) before pointing the loop at it.

---

## 7. Multi-agent orchestration & model tier

The loop is **not** a single-threaded worker — each iteration may (and for substantial work
**should**) fan out.

- **Model tier = Opus 4.8 throughout.** The loop's session and **every** spawned agent / workflow
  agent run at **Opus 4.8**. In `Workflow` scripts, omit the per-agent `model` so agents inherit the
  Opus-4.8 main-loop model (or set it explicitly); **never downgrade the review / verify / persona
  agents to a cheaper tier** — their judgment is load-bearing for an autonomous migration on
  irreplaceable data.
- **Ultracode discipline.** Operate at ultracode thoroughness: use the `Workflow` tool for
  substantial per-iteration work (the two-persona review §2, recon, adversarial verification, the
  equivalence gate), apply the completeness / adversarial patterns, and treat **correctness — not
  token cost — as the constraint.** The two-persona review is literally a 2-agent parallel workflow;
  the planning that produced these docs used exactly this shape.
- **Concurrency** is capped per workflow (≈ `min(16, cores−2)` parallel agents) — ample. Keep each
  iteration's fan-out scoped to the current task.

## 8. The loop journal — compaction-proof memory

Over a long run the context window **compacts** (summarizes); a loop that trusts context alone loses
decisions, dead-ends, and its place. The journal is the loop's **on-disk operational memory**,
re-hydratable after any compaction.

- **File:** `docs/superpowers/ralph-journal.md` on the execution branch — **committed with each
  iteration** so it's durable and auditable. Distinct from the **checklist** (what's *done* —
  checkboxes), **git history** (code deltas + commit messages), and **`RESEARCH_NOTEBOOK.md`** (the
  scientific record). The journal holds the part a checkbox can't: *why, what failed, and what's
  next.*
- **Shape:** a rewritten **`## Current state`** header (active task · open blockers · next intended
  step · invariants in force) + an **append-only log** of per-iteration entries below.
- **Each iteration:**
  - **First — re-orient from disk, not memory:** read the journal header + tail, the active plan's
    checklist, and `git log --oneline -N`. This reconstructs state even if the context was just
    compacted.
  - **Last — record:** append an entry — task · outcome (green / red / blocked) · **decisions**
    (the two-persona verdicts + any Herb-tiebreaker + materials-handshake results) · **dead-ends
    tried** (so a post-compaction iteration doesn't re-attempt them) · gotchas/learnings · blockers /
    `TODO(herb)` · the **next intended task** — then rewrite the `## Current state` header.
- **Anti-bloat:** the header stays a concise living summary; the append-log is full history, but only
  its tail + the header need re-reading to re-orient.
- **Why it survives compaction:** the file is on disk and committed, so a summarized context is
  always recoverable by reading it. Checklist = *what's done*; journal = *why / what failed / what's
  next*; git = *the code*. Together they are the loop's durable memory.
