# Safety-Rails Implementation Plan (H1–H15) — enforcement for autonomous Ralph execution

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development /
> executing-plans. TDD, checkbox tasks. **Execute on a fresh branch off current `main`** (the old
> `docs/planning-consolidated` branch this used to name no longer exists; its content is on `main`).
> This plan **builds the enforcement layer** the autonomous loop needs; the loop
> stays **supervised-only** until Phase S1–S4 pass their own guard tests and a *seeded-violation
> abort* is demonstrated. Companion: `ralph-execution-protocol.md` §9 (H1–H15); zarr plan Phase Z0
> summarizes the P0 subset (H1–H6).

**Goal:** replace §§1–8's *self-attested* safety with **mechanical enforcement**, so the loop cannot
confabulate a pass, weaken its own gate, or mutate real data — even though it has repo + tool access.

**Architecture — three tiers of trust (the key idea from recon):** in-repo tests alone cannot stop a
loop that can edit a test or `ci.yml`, so enforcement is layered, with the root of trust *outside*
the loop's reach:

1. **Off-repo root of trust (the loop CANNOT touch):** an **HMAC "bless" key** (`~/.raman_harness_key`,
   gitignored, only on Herb's machine) and **GitHub branch protection + required status checks**
   (configured in the GitHub UI, not the working tree). A guard's *authorization* derives from these.
2. **Claude Code hooks (harness-enforced, vetoes honored):** `PreToolUse` **deny** on any write to the
   protected set — **including `.claude/settings.json` + `.claude/hooks/` themselves** (the
   load-bearing meta-guard); `Stop`/`SubagentStop`/`PostToolUse` for the sha256-manifest + model-id
   checks; `SessionStart` for the baseline snapshot + no-other-loop check; hook `stderr`/`systemMessage`
   as the fail-closed escalation channel.
3. **In-repo guard tests (fast suite, blocking CI):** H1/H2/H3/H11 — each authorized by the off-repo
   key so the loop can't neuter them.

**Tech stack:** Python guard tests under `src/test_*.py` (fast suite: `pytest src`, Linux+Windows,
py3.12/3.14; the blocking CI gate — `ci.yml:87`); `hmac`/`hashlib`; Claude Code hooks in
`.claude/hooks/*.py` (extend the existing `ralph_stop_hook.py`); `icacls` for the Windows data lock.
No new heavyweight dependency.

**Load-bearing prerequisite (must hold for the whole scheme):** the protected/deny-listed set
includes `.claude/settings.json`, `.claude/hooks/`, the guard tests, `verify_zarr_equivalence.py`,
the "Non-negotiable invariants", and this plan — or the loop can disable its own rails.

---

## File structure

- **Create** `tools/harness/bless.py` — reads the off-repo key, (re)writes HMAC tags into the manifest.
- **Create** `src/_protected_manifest.json` — per-target `{hash, tag=HMAC(key, hash)}`; self-covered.
- **Create** `src/test_protected_files.py` (H1), `src/test_published_number_paths.py` (H3),
  `src/test_no_unresolved_sentinels.py` (H11), `src/test_equivalence_gate_mutations.py` (H2).
- **Create** `scripts/verify_zarr_equivalence.py` (the crown-jewel gate; also referenced by zarr Z2.2).
- **Create/extend** `.claude/hooks/protected_paths_hook.py` (PreToolUse deny), and extend
  `.claude/hooks/ralph_stop_hook.py` (manifest + model-id + stuck-detector + escalation) and a
  `SessionStart` hook (baseline + no-other-loop). Register all in `.claude/settings.json`.
- **Create** `docs/superpowers/ralph-journal.md` (the §8 journal; H13).

---

## Phase S1 — Root of trust (off-repo + the meta-guard) — do FIRST

### Task S1.1 — HMAC bless key + `bless.py`
- [ ] **Setup (Herb, off-repo):** generate a random key to `~/.raman_harness_key` (or env
  `RAMAN_HARNESS_KEY`); **never committed** (add to `.gitignore`). Document that CI/agents do not have
  it — so a protected file that changes without a valid tag fails, and stays failing until Herb blesses.
- [ ] **Failing test → implement `tools/harness/bless.py`:** reads the key; for each protected target
  computes `h = sha256(normalized_source)` and writes `{hash: h, tag: HMAC-SHA256(key, h)}` into
  `src/_protected_manifest.json`; a top-level tag over the sorted `(path, tag)` list covers the
  manifest itself. Test on a temp tree: bless → tags verify; tamper a file → its tag no longer
  verifies. Commit `feat(harness): HMAC bless key + bless.py`.

### Task S1.2 — PreToolUse meta-guard hook (protect the guards + data)
- [ ] **Failing test → implement `.claude/hooks/protected_paths_hook.py`:** a `PreToolUse` hook that
  **denies** (`permissionDecision:deny`) any `Write`/`Edit`/`MultiEdit`/`Bash` whose target path or
  command touches the **protected set** — `.claude/settings.json`, `.claude/hooks/**`, the guard tests,
  `verify_zarr_equivalence.py`, the invariants doc, and the real-session data dir. Register it in
  `.claude/settings.json`. Test (simulate a hook stdin JSON for a Write to `.claude/hooks/x.py`) →
  expect `deny`; a Write to an ordinary `src/raman/**` file → allow. Commit `feat(hooks): PreToolUse
  protected-path deny (meta-guard)`.

### Task S1.3 — GitHub branch protection (Herb, off-repo; documented)
- [ ] **Setup (Herb, GitHub UI, not the tree):** on the execution branch, require the fast-suite
  status check to pass before merge, and disallow force-push / direct push. This is the backstop that
  a loop editing `ci.yml` or deleting a guard still can't merge past. Record the exact settings in the
  plan; no code. (If the branch isn't on GitHub yet, this task blocks the "fully autonomous" exit
  criterion but not S2–S4 development.)

---

## Phase S2 — In-repo guards (H1, H3, H11)

### Task S2.1 — [H1] Immutable protected-file guard `src/test_protected_files.py`
- [ ] **Step 1 — failing test:** `test_protected_files_unchanged()` — for each of `PROTECTED`
  (`analysis/analysis_ingest.py`, `imaging/preprocess.py`, `imaging/background.py`,
  `analysis/group_stats.py`, `session/session_zarr.py`, `verify_zarr_equivalence.py`, plus the guard +
  manifest self-included), compute the normalized sha256; if it equals the manifest hash → pass; else
  require a valid HMAC tag for the *new* hash (key absent in CI → hard fail with "run bless.py").
- [ ] **Step 2 — run, expect FAIL** (manifest not yet blessed) → bless → PASS.
- [ ] **Step 3 — guard-the-guard self-tests** (mirror `test_self_attrs_exist.py`'s 10 self-tests):
  tamper a temp protected file → guard fires; forge a bad tag → guard fires; unchanged → passes.
- [ ] **Step 4 — commit** `feat(guard): immutable protected-file guard (H1)`.

### Task S2.2 — [H3] Published-number span guard `src/test_published_number_paths.py`
- [ ] Failing test → implement: hash the **AST span** (not whole file) of the ★ code paths — the
  aggregation/background/area block inside `build_art_from_merged` (`analysis_ingest.py:91–126`, incl.
  the `preprocess`/`background` calls) and the **L2 normalization step** in `imaging/preprocess.py` —
  and require an HMAC tag for any change (so unrelated edits to those files don't trip it, but the
  *science math* can't change without a Herb bless). Guard-the-guard: edit the span → fires; edit a
  comment elsewhere → passes. Commit `feat(guard): published-number span guard (H3)`.

### Task S2.3 — [H11] Poison-sentinel guard `src/test_no_unresolved_sentinels.py`
- [ ] Failing test → implement: define `HARNESS_UNRESOLVED` (a module constant = `float("nan")` with a
  raising accessor for non-float uses) as the *only* placeholder for a deferred domain constant (well
  growth area, etc.); a guard greps `src/raman/**` for the sentinel token and **fails if any reachable
  shipping path references it** (i.e. a phase can't go green while a real number is still a placeholder).
  Guard-the-guard: plant a sentinel → fires. Commit `feat(guard): poison-sentinel domain-constant guard (H11)`.

---

## Phase S3 — Crown-jewel gate + mutation-proof + evidence (H2, H8, H15)

### Task S3.1 — The equivalence gate `scripts/verify_zarr_equivalence.py`
- [ ] Failing test → implement (recon-grounded): reads `RAMAN_ZARR_VERIFY_SESSION`; loads the `.zip`
  → `MergedResult` (`read_merged_npz`); saves an `.rmz` **to a temp dir only**; reloads its RAW
  payload (`read_bandresults_zarr`); feeds **both** through the *same* `build_art_from_merged`
  (`analysis_ingest.py:38`, mirroring the `explore_window.py:1584` call) → `art_zip`, `art_rmz`;
  **positive controls first** (`ids.size>0`, `spectra.shape[0]==ids.size`, `np.var(spectra)>0`,
  `validate_or_raise` on both); asserts every art array **bit-identical + dtype-identical**; runs
  `permutation_test(art["spectra"], mask, seed=0)` on both and asserts `fwer_sig`/`fdr_sig`
  **bit-identical** (`delta` within `REL_TOL=1e-4`, per `prove_float32_storage.py`); asserts the
  original `.zip` **sha256 is unchanged**; logs RSS+timing to `RESEARCH_NOTEBOOK.md`; **exit 0 = PASS**.
- [ ] **[H15] tolerance semantics:** stored blobs = byte-exact; recomputed art = bit-identical
  **pinned to one machine**. An off-machine run is a Herb-gated change, not a loop-editable tolerance.
- [ ] Commit `feat(gate): verify_zarr_equivalence.py (art+stat, positive-controlled)`.

### Task S3.2 — [H2] Mutation battery `src/test_equivalence_gate_mutations.py`
- [ ] Failing test → implement: for each mutation, run the **control (unmutated) first → assert the
  gate GREEN**, then corrupt ONE side's inputs to `build_art_from_merged` and **assert the gate RED**:
  flip/perturb `subtract_background`; change `um_per_px` (→ `area`/`area_label` differ, `:121-126`);
  add one id to `excluded_ids` (→ row dropped, `:79-86`); change one `groups` gate label (→
  `gate_group`, `:143`); drop one `point_spectra` **blank** sub-point (→ `mean_blank_spectrum` +
  CSR layer differ). Use **distinct values** (per "guards check bindings not values"). Runs on a
  synthetic fixture in the fast suite. Commit `feat(gate): mutation battery proves the gate goes RED (H2)`.

### Task S3.3 — [H8] Evidence-bound promise capture
- [ ] Implement the evidence contract: the gate/battery run via `subprocess.run([... , "-m","pytest",
  target], env RAMAN_SYNC_COMPUTE=1)`; the **returncode is captured** and written to the journal as a
  harness-held artifact (model: `tools/prove_float32_storage.py`'s `SystemExit(main())`). The Stop
  hook (S4.4) allows a `<promise>` **only** when it observes (a) all the phase's checkboxes ticked in
  the committed plan file AND (b) a captured green exit code for that commit — never the promise text
  alone. Commit `feat(harness): evidence-bound promise gate (H8)`.

---

## Phase S4 — Hook enforcement layer (H4, H5, H6, H7, H14)

### Task S4.1 — [H5]+[H14] SessionStart: baseline manifest, data lock, no-other-loop
- [ ] Implement a `SessionStart` hook: snapshot a **sha256 manifest of the protected real-session
  tree**; set the session-data dir **read-only via `icacls`** for the run (restore on SessionEnd);
  and perform the **no-other-loop** check (compare the active `.claude/ralph-loop.local.md`
  `session_id` to this session, per the official `ralph-loop` stop-hook reference) — refuse to start
  if another loop is live on the shared paths. Register in `.claude/settings.json`. Test with a
  simulated stdin. Commit.

### Task S4.2 — [H5] Stop/PostToolUse: per-iteration data-integrity abort
- [ ] Extend the hooks: before re-feeding (Stop) and after file-mutating tools (PostToolUse),
  **recompute the protected-tree sha256 manifest**; if any real session changed vs the S4.1 baseline
  → **abort the loop** (`decision:allow` to stop) + escalate via `stderr`/`systemMessage`. Test: seed
  a mutation → hook aborts. Commit.

### Task S4.3 — [H6] Model-tier fail-closed
- [ ] Extend `ralph_stop_hook.py`: read the transcript JSONL (`transcript_path`), take the **last
  real** assistant `message.model` (ignore `<synthetic>` lines), and **refuse to continue** if it's
  not `claude-opus-4-8`. Add a `SubagentStop` hook auditing spawned-agent `message.model`
  (`isSidechain:true` lines). Escalate on mismatch. Test with a crafted transcript. Commit.

### Task S4.4 — [H7] Stuck-detector + no-auto-relax + skip-and-continue
- [ ] Extend the Stop hook: track that the checklist + `git rev-parse HEAD` are unchanged for **K**
  iterations, or the same task file fails RED **N** times → **hard stop** + escalate
  (`stderr`/`systemMessage` + a `TODO(herb)` written to the journal header + non-zero disposition).
  The **no-auto-relax** rule is *already enforced* by H1/H3 (the loop can't edit a gate) — document
  that link. **Skip-and-continue:** a task blocked on a §3/H3 fact is journaled-as-blocked and the loop
  advances (no head-of-line blocking). Commit.

### Task S4.5 — [H4] Mechanically-verified review materials
- [ ] Implement the review-spawn helper so a persona review of a rendered/visual artifact passes the
  image as a **real content block** (not a path) and records its `sha256`; the verdict-acceptance
  helper requires the persona to **echo back a property not inferable from the filename** (a pixel
  value, or a hash the loop did *not* include) OR gates on an **out-of-band** artifact the orchestrator
  holds (image hash in the transcript; a captured test-runner exit code). A verdict lacking that
  out-of-band evidence is invalid. (Partly a helper script + PROMPT.md instruction — see §honest
  limits.) Commit.

---

## Phase S5 — Loop-instruction items + honest limits + the supervised bridge

- [ ] **[H9]** §2a↔§3 classification, **[H10]** Z6.1 default-flip as a hard Herb gate, **[H12]**
  divergent adversarial persona priming + persona-B leakage-artifact requirement, **[H13]** the §8
  journal (transactional with the task commit; dead-ends in the durable header; scientific rationale
  to `RESEARCH_NOTEBOOK.md`) — these are **loop-instruction + helper-script** items (not hook-vetoable);
  encode them in the loop's `PROMPT.md` and the review/journal helper scripts, and list them so they
  aren't mistaken for mechanical guarantees.
- [ ] **Honest-limits note (commit to the plan):** two gaps are *fundamentally* not hook-enforceable —
  (1) the `<promise>` **honesty** (a hook can only string-match the tag, never verify truth → mitigated
  by H8 evidence-binding), and (2) any check phrased as prose. The residual is covered by the off-repo
  key + branch protection (a bad promise still can't merge past a red required check) and by the
  supervised bridge below.

**Exit criterion — full autonomy unlocked when ALL hold:**
1. S2/S3 guards + the mutation battery are **green in the fast suite**, and each **guard-the-guard**
   self-test proves it fires on a seeded violation.
2. The hooks (S1.2 deny, S4.1–S4.4) are wired and **demonstrated to abort on a seeded violation**
   (protected-write denied; data mutation aborts; wrong-model refuses; stuck escalates).
3. Off-repo backstops in place: the bless key exists on Herb's machine; **GitHub branch protection +
   required fast-suite check** is on the execution branch.
4. `.claude/settings.json` + `.claude/hooks/` are inside the protected set (meta-guard verified).

Until all four hold, the loop runs **supervised** (Herb watching), not autonomous.

---

## Self-review
- **Coverage:** H1→S2.1; H2→S3.2; H3→S2.2; H4→S4.5; H5→S4.1/S4.2; H6→S4.3; H7→S4.4; H8→S3.3;
  H9/H10/H12/H13→S5; H11→S2.3; H14→S4.1; H15→S3.1. The crown-jewel gate itself → S3.1.
- **The load-bearing truth:** in-repo guards are necessary but not sufficient; the *root* of trust is
  the off-repo key + GitHub branch protection + the PreToolUse meta-guard protecting the hooks
  themselves. A plan that shipped only the in-repo tests would be theatre.
- **Deferred (Herb):** generate the bless key; configure GitHub branch protection; both are off-repo
  and block the autonomy exit criterion, not S2–S4 development.
