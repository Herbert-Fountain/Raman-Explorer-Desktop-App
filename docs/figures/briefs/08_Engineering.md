# Engineering — 10 figures

| ID | Status | Priority | Title |
|---|---|---|---|
| F82 | KEEP | core | Five static guards that turn silent runtime failures into CI failures |
| F83 | BACKUP | supporting | The CI matrix — and the one thing CI deliberately cannot run |
| F84 | REFERENCE-SLIDE | core | Booting the whole desktop app with no screen: the GUI golden harness |
| F85 | BACKUP | supporting | Do the numbers reproduce on another machine? Measured, not assumed |
| F86 | KEEP | core | Adversarial multi-agent review: bugs a green suite and a green golden both missed |
| F87 | MERGE→F39 | core | One choke point: excluding a cell removes it from every downstream number |
| F88 | MERGE→F78 | supporting | Is this plot current? The content-derived staleness fingerprint |
| F89 | BACKUP | deep | Structural health as a ratchet: 7,279 → 796 lines, and four honest back-edges |
| G14 | KEEP | core | Operator in the loop: which manual decisions leave an audit trail |
| G16 | KEEP | core | When an 11 h run dies: the interrupted-round sidecar |

---

> **COMPLEXITY FIX** — Reads as a list of five guards; the interesting fact - each guard exists because a specific failure shipped - is invisible.
>
> *Fix:* Rebuild as five paired rows: left = the incident with its Problems figure id (F90, F93, F96, F97, F98); right = the static guard that now fails CI on it. The figure becomes the bridge from Problems to Engineering instead of a bullet block.

### F82 — Five static guards that turn silent runtime failures into CI failures

**Section:** Engineering · **Priority:** core · **Type:** table-graphic: guard | what it scans | runtime failure prevented | the real bug that motivated it

**Why this figure exists**
The audience has just been told the platform has 2,092 passing tests, and the honest next question is "so what does green actually prove?" For this codebase the answer is: not as much as it looks, because a large refactor produced failure classes an ordinary test suite is structurally blind to — a name that only resolves when a rarely-taken branch runs, a widget attribute that only resolves when a user clicks, a diagnostic that was downgraded to `debug` and now emits nothing, a function quietly regrowing past 700 lines, a build input that never enters the staleness fingerprint. Each of these five guards was written *after* the corresponding bug shipped, so the figure can pair guard, converted failure mode, and a real dated incident one-to-one. Without it, the Engineering section reads as "we wrote a lot of tests"; with it, the section's thesis lands — passing tests are not the same as verified behaviour, and the cheapest layer of the verification stack is 888 lines of AST/symtable code.

**The one takeaway**
*Every failure in the middle column leaves a 2,092-test suite green; five small static guards are what make it red.*

**What it must show**
A 4-column × 5-row table plus a header row. All values below are verified against the repo on 2026-07-20 unless flagged.

Columns (left→right): **Guard** · **What it scans** · **Runtime failure it converts** · **The real bug that motivated it**

- **Row 1 — `test_no_dangling_globals.py`** (`symtable`, 66 lines · `src/test_no_dangling_globals.py`)
  - Scans: every name used inside a function that `is_global()` and is never assigned, across 124 modules / 45,130 lines under `src/raman/` (guard filter excludes `test_*`, `_smoke*`, `conftest`, `__init__.py`) — `src/test_no_dangling_globals.py:26–54`
  - Converts: `NameError`, guaranteed the moment that path runs — silent because the paths sit inside `try/except` (`:1–4`)
  - Bug: `_sample_points_for_cell`, the per-cell acquisition-point expander, left behind in `napari_explorer` by the E13 extraction while all four call sites — including the per-band WITec point-list export `_export_one_band` — moved to `targeting_window` (2026-07-09; `RESEARCH_NOTEBOOK.md:7772–7795`). Two sibling instances the same day: `_build_from_band_results`, and `ids`/`finite`/`pos` in the FL-threshold release branch.
- **Row 2 — `test_self_attrs_exist.py`** (`ast`, 272 lines · `src/test_self_attrs_exist.py`)
  - Scans: for every class in `src/raman/`, the `self._x` attributes READ cross-checked against those DEFINED (family-aware across local mixin bases)
  - Converts: `AttributeError` raised only when a user clicks that widget — "the suite stays green, and the app breaks in Herb's hands" (`:10–12`)
  - Bug: the Phase-B closure→method conversion has two halves; rewiring `_refresh_band_list(...)` → `self._refresh_band_list(...)` without promoting `self._band_list = band_list` at the widget's creation site (`:6–12`)
- **Row 3 — `test_no_bare_prints.py`** (`ast`, 213 lines · `src/test_no_bare_prints.py`)
  - Scans: bare `print()` in **16** GUI-path modules, allowance **0**, non-negotiable (`:44–63` — the source-note count of 17 is wrong, corrected here); a DUAL_USE ratchet totalling **67** library-path prints — `cells.py` 18, `register_landmarks.py` 14, `preprocess.py` 9, `stitch_montage.py` 9, `targeted_acquisition.py` 9, `segment_mosaic.py` 8 (`:70–77`), asserted equal, so converting a site forces lowering the ceiling in the same commit; plus **11** named data-losing diagnostics pinned at warning/error (`MUST_BE_LOUD`, `:168–180`)
  - Converts: a lost diagnostic — at the default root level `debug` emits nothing, so a data-losing failure goes silent again (`:202–205`)
  - Bug: `[session] display restore skipped` graded `debug`; it guards the sole restore of `subtract_background`, a Raman analysis flag, behind ~34 throwing widget calls (`:150–154`)
- **Row 4 — `test_codebase_metrics.py`** (`ast`, 280 lines · `src/test_codebase_metrics.py`)
  - Scans: two ratcheted ceilings — `MAX_FN_LINES = 796` (`:17`) measured as the AST span `end_lineno − lineno + 1`, and `MAX_SUBSCRIPTS = 424` (`:203`) counting `_state[` / `art[` across non-test modules. Current worst function: `napari_explorer.main()` at 796 lines; next `targeting_window.open()` at 742.
  - Converts: a decomposed god-function silently regrowing
  - Bug: the pre-AST regex/indent heuristic measured `ask_panel._build` at ~10 lines when its true span is **207** — a docstring line at the def column truncated it, so a huge method could slip under the ceiling (`:243–252`)
- **Row 5 — `test_build_recipe_purity.py`** (`symtable` + `inspect`, 57 lines · `src/raman/analysis/test_build_recipe_purity.py`)
  - Scans: `build_art_from_merged` — its signature must be exactly `["recipe"]`, and it may read no module-global outside `_ALLOWED_GLOBALS = {"np", "_STORE_DTYPE", "_fl_gate_applies"}`; the walk recurses into generator-expression and lambda child scopes (PEP 709 inlines comprehensions but not those) so a global read there is not a blind spot
  - Converts: a build input that never enters `recipe.signature()`, so the staleness fingerprint misses it and a future cache serves a stale scientific figure
  - Bug: the old `built_from` token omitted the excluded-cell set, the preprocessing config, per-cell FL/geometry, the labels mask and `um_per_px` — an art still containing an excluded cell could be reused after an exclude or re-segment (`RESEARCH_NOTEBOOK.md:215–265`)
- **Bottom metrics strip (one ANNOTATION line, verified):** `888 lines of guard code · 124 modules / 45,130 lines scanned · fast suite 2,092 passed (2026-07-20) — green through every failure above`
- **Footnote (one ANNOTATION line, verified):** external-review finding D4 — the dangling-globals guard still excludes `test_*` files (`src/test_no_dangling_globals.py:53`), i.e. the guards do not guard the guards; the sibling half of D4 (the LOUD guard raising `NameError` inside its own failure message) is fixed.

**Layout**
Single panel, no sub-panels. Full-width table occupying the BODY band (y = 1.30 in → 6.05 in, 12.23 in wide).

- **Header row**, y = 1.30–1.72 in. Four column headers in HEAD 20 pt / 600, `INK`. Column x-edges on the 12-column grid: **C1 Guard** = cols 1–3 (x 0.55–3.07 in), **C2 What it scans** = cols 4–5 (x 3.29–4.93 in), **C3 Runtime failure it converts** = cols 6–8 (x 5.15–7.61 in), **C4 The real bug that motivated it** = cols 9–12 (x 7.83–12.78 in). A single 1 px `RULE` hairline runs under the header, full width. No vertical rules — column separation is by gutter alone.
- **Five data rows**, y = 1.78 → 6.05 in, each 0.855 in tall, separated by 1 px `RULE` hairlines. Reading order strictly top-to-bottom, then left-to-right within a row.
- **Row accent:** a 3 px `FIX` vertical bar at x = 0.55 in spanning each data row's full height, 0.06 in to the left of the C1 text. Five identical bars; they read as "these are the guards".
- **C1 cell content:** module basename in LABEL 16 pt **JetBrains Mono**, `INK`; beneath it, one ANNOTATION 13 pt mono line in `INK-2` giving the analysis tool and size, e.g. `symtable · 66 lines`.
- **C2 / C4 cells:** LABEL 16 pt Inter, `INK` for C2 and `INK-2` for C4, wrapped to at most 3 lines. Literal identifiers inside a sentence set in mono at the same 16 pt.
- **C3 cells (the consequence ledger):** the exception or failure name first, LABEL 16 pt / 500 in `PROBLEM`, then the qualifying clause in ANNOTATION 13 pt `INK-2` on the next line.
- **Bottom metrics strip:** one ANNOTATION 13 pt line at y = 6.14 in, `INK-2`, left-aligned at the left margin; the number `2,092` set in LABEL 16 pt / 500 `INK` inline so it is the one number the eye lands on.
- **Footnote:** one ANNOTATION 13 pt line at y = 6.34 in, `INK-2`, left margin, prefixed by a `PROBLEM`-outlined open problem badge at 0.18 in (the `OPEN` variant: `PANEL` fill, 1.5 px `PROBLEM` outline, `!`).
- **LOCATOR INSET:** bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at y = 6.55 in. All 18 segments filled `SOFTWARE`, 1 px `INK` outline around the whole run; caption `S01–S18 · ALL STAGES` (the guards scan every module on every stage). Note this overlaps the footnote's row horizontally — keep the footnote text ending before x = 9.9 in.
- **TAKEAWAY strip:** y = 6.65 in, 3 px left rule in `FIX` teal, then the takeaway sentence in HEAD 20 pt / 600 `INK`.
- Canvas share: table ≈ 78 %, header ≈ 7 %, strips/footnote ≈ 6 %, locator ≈ 3 %, title + takeaway bands ≈ 6 %.

**Color & style application**
- `FIX` `#0F766E` — the five row accent bars and the takeaway strip's left rule. Encodes "guard / the thing that closes the failure". Used only as a bar here, never as an area fill, so it cannot be confused with `NUCLEUS` cyan (which does not appear in this figure at all).
- `PROBLEM` `#C0392B` — column 3 only, as text: `NameError`, `AttributeError`, `Lost diagnostic`, `God-function regrows`, `Stale figure served`. Column 3 is a consequence ledger, the licensed use of crimson. Also the 1.5 px outline of the single `OPEN` problem badge on the footnote.
- `INK` `#1F2937` — headers, module names, the `2,092` figure. `INK-2` `#5B6572` — tool/size sub-lines, column 4 body, metrics strip, footnote, section tag, figure ID.
- `RULE` `#C7CDD6` — the header underline and the four inter-row hairlines. `PANEL` `#F5F7FA` — the `OPEN` badge fill only; the table itself sits directly on `PAPER` with no fill and no zebra striping.
- `SOFTWARE` `#46618C` — locator-inset active segments only.
- `NEUTRAL-1` `#DDE1E7` — locator inactive segments (none here, since all 18 are active; keep the token available for the dark variant's rail background).
- Motifs reused: **fix badge** geometry (§6.9) reduced to the accent bar; **problem badge** `OPEN` variant (§6.9) on the footnote; **locator inset** (§5). No cell, laser, spectrum, or swimlane motif — this figure has no physical register.
- Redundant encoding: colour never alone — column position carries the guard/failure distinction, mono vs. Inter carries machine-string vs. prose, and the `PROBLEM` terms are also the only ones that name an exception class. Greyscale-safe: `FIX` bars (L* ≈ 43) sit against `PAPER`, and `PROBLEM` text (L* ≈ 46) against `INK` headers is separated by position and size, not fill.
- Dark variant: `FIX` → `#31A79D`, `PROBLEM` → `#E8695B`, base tokens swap per §2.1. Layout, hairline weights and mono/Inter split identical.

**Annotations & callouts**
- Title: `Five static guards that turn silent runtime failures into CI failures`
- Section tag (right, ANNOTATION caps): `ENGINEERING` · Figure ID (above it, ANNOTATION mono): `F82`
- Column headers: `Guard` · `What it scans` · `Runtime failure it converts` · `The real bug that motivated it`
- Row 1: `test_no_dangling_globals.py` / `symtable · 66 lines` | `Every function-scope name that is global and never assigned — 124 modules` | `NameError` / `guaranteed when the path runs; silent inside try/except` | `_sample_points_for_cell, the per-cell point expander, left behind by the E13 extraction — the WITec band export was one of its four call sites (2026-07-09)`
- Row 2: `test_self_attrs_exist.py` / `ast · 272 lines` | `Every self._x read, against every self._x assigned — family-aware across mixins` | `AttributeError` / `raised only when a user clicks that widget` | `A closure→method conversion rewired the call site but never promoted the widget: self._band_list = band_list was missing`
- Row 3: `test_no_bare_prints.py` / `ast · 213 lines` | `print() in 16 GUI-path modules (allowance 0); a 67-print ratchet on 6 dual-use modules; 11 diagnostics pinned above debug` | `Lost diagnostic` / `at the default level, debug emits nothing` | `"[session] display restore skipped" graded debug — it guards the sole restore of subtract_background, a Raman analysis flag`
- Row 4: `test_codebase_metrics.py` / `ast · 280 lines` | `Longest AST function span (ceiling 796 lines) and _state[ / art[ subscripts (ceiling 424)` | `God-function regrows` / `and the stringly-typed state spreads` | `The old regex heuristic measured ask_panel._build at ~10 lines; its true span is 207, so a huge method slipped under the ceiling`
- Row 5: `test_build_recipe_purity.py` / `symtable + inspect · 57 lines` | `build_art_from_merged: one parameter, no data global outside a 3-name allowlist, genexpr scopes included` | `Stale figure served` / `an input outside the staleness fingerprint` | `The old built_from token omitted excluded cells, preprocessing config, the labels mask and um_per_px`
- Metrics strip: `888 lines of guard code · 124 modules / 45,130 lines scanned · fast suite 2,092 passed (2026-07-20) — green through every failure above`
- Footnote (with `OPEN` badge): `External review D4: the dangling-globals guard still excludes test_* files — the guards do not guard the guards.`
- Locator caption: `S01–S18 · ALL STAGES`
- Takeaway: `Every failure in the middle column leaves a 2,092-test suite green; five small static guards are what make it red.`

**Deliberately omitted**
- Actual code from any guard — the rule matters, the implementation does not, and full listings are banned (§7).
- The two remaining `src/`-level guards (`test_ui_titlecase.py`, `test_numba_no_colorama.py`) — five rows is already at the attention ceiling.
- The full `MUST_BE_LOUD` list of 11 diagnostic strings — one representative is enough, the rest go to speaker notes.
- The ratchet-history comment blocks (`test_codebase_metrics.py` is mostly changelog) — provenance, not content.
- The GUI golden harness and the fan-out adversarial review — they are the other layers of the stack and get their own figures.

**Data / assets needed**
None beyond the repo; the figure is a verified table, not a plot. Source files for the fact-check trail: `src/test_no_dangling_globals.py`, `src/test_self_attrs_exist.py`, `src/test_no_bare_prints.py`, `src/test_codebase_metrics.py`, `src/raman/analysis/test_build_recipe_purity.py`, `docs/planning/EXTERNAL_REVIEW_2026-07-13.md` (finding D4), `RESEARCH_NOTEBOOK.md` (2026-07-09 `_sample_points_for_cell` entry, lines ~7772–7800; 2026-07-20 `BuildRecipe` entry, lines ~215–265). If the presenter wants the counts current at talk time, re-run `pytest src/test_codebase_metrics.py src/test_no_dangling_globals.py src/test_self_attrs_exist.py` and re-count `GUI_PATH`/`DUAL_USE_CEILING`; the numbers above are pinned to 2026-07-20 and should be re-verified rather than assumed. Test-count figure is `2,092 passed`; if a newer run is used, update both the metrics strip and the takeaway together.

**Prompt for a graphics AI**
Draw a flat, borderless 4-column reference table on a 13.333×7.5 in white canvas, Inter typeface, no shadows or gradients. Title top-left at 28 pt semibold: "Five static guards that turn silent runtime failures into CI failures"; small grey `#5B6572` tags top-right reading "F82" and "ENGINEERING". Column headers at 20 pt semibold `#1F2937`: "Guard", "What it scans", "Runtime failure it converts", "The real bug that motivated it", with a 1 px `#C7CDD6` rule beneath and no vertical rules. Five data rows separated by 1 px `#C7CDD6` hairlines, each with a 3 px teal `#0F766E` vertical accent bar at its left edge. Column 1 holds a filename in JetBrains Mono 16 pt (`test_no_dangling_globals.py`, `test_self_attrs_exist.py`, `test_no_bare_prints.py`, `test_codebase_metrics.py`, `test_build_recipe_purity.py`) over a 13 pt grey mono sub-line. Column 3 leads with a crimson `#C0392B` 16 pt term — NameError, AttributeError, Lost diagnostic, God-function regrows, Stale figure served — over a 13 pt grey clause. Columns 2 and 4 are 16 pt prose. Below, a 13 pt grey metrics line; at bottom a teal-ruled takeaway in 20 pt semibold.

---

> **REVISION: BACKUP** — CI matrix is engineering process with no scientific claim attached. 'The one thing CI cannot run' is one sentence on F84's reference slide.

### F83 — The CI matrix — and the one thing CI deliberately cannot run

**Section:** Engineering · **Priority:** supporting · **Type:** matrix grid with an explicit "not run here, and why" column

**Why this figure exists**

An audience of instrument-software people hears "we have CI" as a null statement — everyone has CI, and almost nobody's CI covers the part that actually breaks. This figure answers the two questions that follow: *what exactly runs on every push*, and *what does not run, and is that an oversight or a decision?* Both answers are unusually specific here. The matrix has three jobs across two operating systems and two Python versions because a review found that CI was running the wrong OS entirely — Ubuntu, for a Windows desktop app — and had never once exercised the declared support floor `requires-python = ">=3.12"` (`docs/planning/REVIEW_FINDINGS.md`, developer themes; `pyproject.toml:26`). And exactly one test file is excluded, with its reasons written into the workflow's own header comment rather than left to institutional memory (`.github/workflows/ci.yml:10-12`). Without this slide, the Engineering section reads as a list of clever guards with no statement of where the automated net stops — which is precisely the claim a skeptical reviewer will probe.

**The one takeaway**

*Every push runs the fast suite on three OS × Python jobs, and the single test file CI cannot run is excluded for four physical reasons that are written down rather than forgotten.*

**What it must show**

- **The matrix, as declared.** `strategy.matrix: os = [ubuntu-latest, windows-latest] × python-version = ['3.14']`, plus an `include:` entry adding `ubuntu-latest × '3.12'` — three jobs, `fail-fast: false` (`.github/workflows/ci.yml:43-51`). The fourth combination, **windows-latest × 3.12, is not in the matrix** and must be drawn as an honest empty cell.
- **What each Python version is.** `3.14` = the dev/CI version. `3.12` = the declared floor, `requires-python = ">=3.12"` (`pyproject.toml:26`; also `mypy` `python_version = "3.12"`, `pyproject.toml:132`). The comment in the workflow states the floor job's purpose literally: "exercise the requires-python floor" (`ci.yml:50`).
- **The trigger.** Every push to `main` and `witec-com-acquisition-driver`, and every pull request; `concurrency: group: ci-${{ github.ref }}, cancel-in-progress: true` cancels an older in-flight run on the same ref (`ci.yml:21-29`). Workflow name: `fast-suite` (`ci.yml:19`).
- **The one command every job runs.** `pytest src -q --ignore=src/test_gui_golden.py --timeout=120 --timeout-method=thread --cov=src --cov-report=term-missing`, with `QT_QPA_PLATFORM: offscreen` in the step env (`ci.yml:83-89`). Job budget `timeout-minutes: 40` (`ci.yml:52`).
- **Two advisory, non-blocking gates**, both `continue-on-error: true`: `ruff check src` and `mypy src/raman/core src/raman/analysis` (`ci.yml:75-81`).
- **The Linux-only prerequisite** — 10 apt packages the PySide6 offscreen plugin links, without which `QApplication([])` aborts: `libegl1 libgl1 libglib2.0-0 libdbus-1-3 libxkbcommon0 libfontconfig1 libfreetype6 libx11-6 libxext6 libxrender1` (`ci.yml:61-67`). Show as a count + a single mono example, not the full list.
- **No GPU needed.** `torch==2.11.0` is resolved from the PyTorch **CPU** index because the fast suite never loads torch/cellpose (lazy imports) (`ci.yml:12-15, 72`; `requirements.txt:44`).
- **The excluded file, named exactly once:** `src/test_gui_golden.py` — **1 of 136 test files** under `src/` (2,106 `def test_` functions total; the excluded file holds **24**; counted by grep, 2026-07-20). So CI runs 135 of 136 files.
- **The four written reasons for that exclusion**, in the deck's words but from the repo's: (1) it boots the real napari app and needs a **real GL context (xvfb + Mesa)** (`ci.yml:10-12`); (2) the harness requires the **native Qt platform**, because `offscreen` on Windows has no font rasterizer and no GL — text renders blank and the napari canvas errors (`docs/GUI_HARNESS.md:9-13`); (3) its **image and widget-tree goldens are pinned to Windows font rendering** (`ci.yml:11`; `docs/CLOUD_SETUP.md:39-41`); (4) it loads a **~1.6 GB session bundle that is not in git** — `data/targeting/sessions/Save_Session_21_Date_7_7_26.zip` (`src/test_gui_golden.py:30`; `docs/CLOUD_SETUP.md:77`). **Correction to the source brief:** the workflow's own comment gives only reasons (1) and (3); reason (2) comes from `docs/GUI_HARNESS.md` and reason (4) from `docs/CLOUD_SETUP.md` — do not attribute all four to `ci.yml`.
- **The cost that makes the exclusion structural, not lazy:** ~50 s per app boot (`src/test_gui_golden.py:16`), ~3.4 GB resident, two goldens cannot run at once on one machine, ~7-min total gate (`docs/CLOUD_SETUP.md:4-6, 162`).
- **Where the golden runs instead:** the Windows dev machine today — stated as a choice, "the appearance goldens stay on Windows … they check looks, not science" (`docs/CLOUD_SETUP.md:163-164`) — and a **planned, not-yet-activated** AWS golden box (Linux, 32 GB / 8 vCPU, **no GPU**, `xvfb-run` + Mesa llvmpipe, 5–6 goldens at once) (`docs/CLOUD_SETUP.md:57-60, 132-141`).
- **One honest number, correctly dated:** the **first** CI run was **972 passed in 43 s** (`docs/CLOUD_SETUP.md:52-53`) — that was 2026-07-11, **ubuntu-latest only, before the matrix was expanded**. The current per-job pass count and wall time are `[PLACEHOLDER — presenter to supply]` (read them off the latest `fast-suite` run).
- **Correction to the source brief:** the review recommended a per-test timeout of "e.g. 60 s, thread method" (`docs/planning/REVIEW_FINDINGS.md`, housekeeping finding); the implemented value is **120 s** (`ci.yml:88`). Quote 120 s.

**Layout**

Standard frame: TITLE band top-left, `F83` in ANNOTATION mono top-right above the right-aligned section tag `ENGINEERING`, TAKEAWAY strip from y = 6.65 in. Body y = 1.30 → 6.55 in. Two panels on a **7 + 5** column split: **A** x = 0.55 → 7.57 in, **B** x = 7.87 → 12.78 in. Reading order A → B, strictly left to right.

**Panel A — "What runs on every push"** (≈57 % of body width).
- y 1.34–1.60: panel head, then one PROBLEM-badge line directly beneath (y 1.62–1.86).
- y 1.92–4.00: the matrix itself — a 2 × 2 cell grid, cells 2.55 × 0.94 in, 0.22 in gaps. Column headers sit above the grid at y 1.90 (right-aligned to each column); row labels sit left of the grid, right-aligned, in mono.
  - Columns (left → right): `Python 3.12` / `Python 3.14`. Rows (top → bottom): `ubuntu-latest` / `windows-latest`.
  - Cell (ubuntu, 3.12) — **runs**, carries the `ADDED` fix badge.
  - Cell (ubuntu, 3.14) — **runs**, no badge (this was the original single job).
  - Cell (windows, 3.12) — **empty**: no fill, dashed outline, one ANNOTATION line. Nothing else may sit in it.
  - Cell (windows, 3.14) — **runs**, carries the `ADDED` fix badge.
  - A single 2 px causality arrow leaves the PROBLEM badge at its right end and drops into the grid's top-left corner; verb phrase beside it.
- y 4.18–5.30: the command strip — a full-panel-width `PANEL`-filled box, 1 px `RULE` border, holding the pytest line on **two** mono lines (wrap at `--timeout=120`), then one ANNOTATION line of env + budget.
- y 5.44–6.10: two advisory chips side by side (`ruff check src`, `mypy src/raman/core src/raman/analysis`), each with the word `ADVISORY` in ANNOTATION caps; beneath them one ANNOTATION line for the Linux prerequisite + CPU torch.
- y 6.18–6.42: the trigger line, full panel width.

**Panel B — "Not run in CI — and why"** (≈40 % of body width).
- y 1.34–1.60: panel head.
- y 1.66–2.24: the excluded card — a 4.55 × 0.58 in rectangle, 45° hatch fill, 1.5 px border, a `✕` at its right end, containing the file name in mono at LABEL size and a one-line count beneath in ANNOTATION.
- y 2.36–4.30: four reason rows, each 0.44 in tall, separated by 1 px hairlines, each prefixed by a 0.10 in solid square bullet. Text wraps to at most two ANNOTATION lines per row.
- y 4.42–4.86: the cost line, set as one ANNOTATION row with `·` separators, inside a hairline-bordered strip.
- y 4.98–5.95: two stacked layer-blocks under a single ANNOTATION header `Runs instead on:` — each a rectangle with a 4 px left accent bar and a 4 px BUILD-STATUS stripe along its bottom edge, status word at bottom-right in ANNOTATION caps.
  - Block 1: `Windows dev machine` — status `BUILT`, solid stripe.
  - Block 2: `AWS golden box` — status `SPECIFIED, NOT BUILT`, vertical-hatched stripe.

**Bottom-right locator inset**, 2.60 × 0.52 in, right edge on the right margin, bottom edge 0.10 in above the takeaway strip. It overlaps Panel B's footprint, so Panel B's content must stop at y = 5.95. Standard 18-segment rail; because CI guards the whole workflow, **all 18 segments are filled** `SOFTWARE` with a single 1 px `INK` outline around the whole run. Caption: `S01–S18 · ALL PHASES` — `[PLACEHOLDER — presenter to confirm against F19; F19 wins]`.

**Color & style application**

- **Running cells** use the **fix badge** motif (§6.9): `FIX` `#0F766E` filled rounded chip, white `✓`, word `RUNS` in ANNOTATION caps, on a `PANEL` `#F5F7FA` cell with a 1 px `RULE` `#C7CDD6` border. The two review-driven cells additionally carry a second, smaller `FIX` chip reading `ADDED`.
- **The empty cell** uses the `BLANK` encoding (§2.2): no fill, `INK-2` `#5B6572` dashed 1.5 px outline (`4,3`), text in `INK-2`. Emptiness is the encoding — no grey wash, no ✕ here.
- **The excluded golden card** uses the reserved `EXCLUDED` encoding (§2.2): `#98A1AC` at 30 % fill **plus 45° hatch** plus a `✕` overlay, 1.5 px `#98A1AC` border. This is the only hatched-and-crossed object on the slide, so it reads instantly as "dropped row".
- **The review finding** is the **problem badge** motif (§6.8): 0.26 in filled `PROBLEM` `#C0392B` rounded square with a white `!`, followed by its one-line name in `PROBLEM` at LABEL weight. Crimson appears only as this badge — never as a sibling shape of the teal chips (§3, green/crimson rule; note there is **no** `RAMAN-532` green anywhere in this figure).
- **Causality arrow**: 2 px solid `INK` `#1F2937`, filled triangular head, verb phrase beside it (§6.7). No dataflow arrows on this slide.
- **Command strip and advisory chips**: `PANEL` fill, `RULE` border, text `INK`; the literal command in JetBrains Mono. Advisory chips get a 1.5 px `NEUTRAL-3` `#98A1AC` border and no fill — visually weaker than the `FIX` chips, because they cannot fail the build.
- **Layer-blocks** (§6.11): `PANEL` fill, 1 px `RULE` border, 4 px left accent bar in `SOFTWARE` `#46618C`; bottom BUILD-STATUS stripe solid `SOFTWARE` for BUILT, vertical-hatched `NEUTRAL-3` `#98A1AC` for SPECIFIED, NOT BUILT.
- **Grid furniture**: headers and row labels `INK`; hairlines `RULE`. Non-semantic emphasis uses the `NEUTRAL` ladder only.
- **Takeaway strip**: 3 px left rule in `FIX` `#0F766E`, sentence in HEAD weight 600, `INK`.
- Type: Inter throughout; JetBrains Mono for `ubuntu-latest`, `windows-latest`, `3.12`, `3.14`, the pytest command, `src/test_gui_golden.py`, `requires-python = ">=3.12"`, and `QT_QPA_PLATFORM=offscreen`, all at the size of the surrounding step. Dark variant per §8: hues lightened to the dark column, hatch angles, dashes and layout identical.

**Annotations & callouts**

Panel A:
- Head: `A · What runs on every push`
- Problem badge: `! CI ran the wrong OS, and never the declared Python floor` · beside it in ANNOTATION: `external review, 2026-07-12`
- Causality arrow verb: `expanded the matrix`
- Column headers: `Python 3.12` / `declared floor` (second line, ANNOTATION, `INK-2`) — and `Python 3.14` / `dev + CI version`
- Row labels: `ubuntu-latest` · `windows-latest`
- Cell (ubuntu, 3.12): `✓ RUNS` · `✓ ADDED` · `include: — exercises requires-python = ">=3.12"`
- Cell (ubuntu, 3.14): `✓ RUNS` · `the original job`
- Cell (windows, 3.12): `not in the matrix`
- Cell (windows, 3.14): `✓ RUNS` · `✓ ADDED` · `the target OS for a Windows desktop app`
- Command strip head: `One command, all three jobs`
- Command (mono, 2 lines): `pytest src -q --ignore=src/test_gui_golden.py` / `--timeout=120 --timeout-method=thread --cov=src --cov-report=term-missing`
- Under it: `QT_QPA_PLATFORM=offscreen · job budget 40 min · per-test timeout 120 s (thread) · fail-fast: false`
- Advisory chips: `ruff check src` `ADVISORY` · `mypy src/raman/core src/raman/analysis` `ADVISORY` · beneath: `neither blocks the build (continue-on-error: true)`
- Linux note: `Linux jobs install 10 Qt/GL system libs (libegl1 …) or QApplication([]) aborts · torch 2.11.0 from the CPU index — no GPU`
- Trigger line: `Trigger: every push to main and witec-com-acquisition-driver, and every pull request · a newer push cancels the older run on the same ref`
- Result line (ANNOTATION, `INK-2`): `First run (2026-07-11, ubuntu only): 972 passed in 43 s · current per-job result [PLACEHOLDER — presenter to supply]`

Panel B:
- Head: `B · Not run in CI — and why`
- Card: `src/test_gui_golden.py` · beneath: `1 of 136 test files · 24 of 2,106 test functions`
- Reason 1: `Boots the real napari app — needs a real GL context (xvfb + Mesa)`
- Reason 2: `Needs the native Qt platform: offscreen has no font rasterizer and no GL — text renders blank`
- Reason 3: `Image and widget-tree goldens are pinned to Windows font rendering`
- Reason 4: `Loads a ~1.6 GB session bundle that is not in git`
- Cost line: `~50 s per app boot · ~3.4 GB resident · two cannot run at once · ~7-min gate`
- Blocks header: `Runs instead on:`
- Block 1: `Windows dev machine` / `appearance goldens check looks, not science — a stated choice` / `BUILT`
- Block 2: `AWS golden box` / `Linux, 32 GB / 8 vCPU, no GPU · xvfb + Mesa llvmpipe · 5–6 goldens at once` / `SPECIFIED, NOT BUILT`
- Footnote (ANNOTATION, `INK-2`): `9 of 11 fingerprint scenarios already match byte-for-byte cross-OS (measured 2026-07-11)`

Locator caption: `S01–S18 · ALL PHASES`

**Deliberately omitted**

- The full 10-package apt list — a count plus one example carries it; the list is speaker-notes material.
- The `actions/checkout@v4` / `setup-python@v5` steps — infrastructure boilerplate with no bearing on the takeaway.
- Coverage percentages — `--cov-report=term-missing` is collected but no threshold gates the build, so a number would imply a gate that does not exist.
- The other 30-odd golden scenarios and their fingerprint/appearance split — that is F84's figure; here the golden is one excluded object.
- Any GitHub Actions UI chrome, run badges, or vendor logos (§7).

**Data / assets needed**

- Verified from repo, read-only: `.github/workflows/ci.yml` (whole file, 90 lines), `pyproject.toml:26, 132`, `requirements.txt:44`, `src/test_gui_golden.py:1-45`, `docs/CLOUD_SETUP.md:1-60, 77, 132-164`, `docs/GUI_HARNESS.md:1-13`, `docs/planning/REVIEW_FINDINGS.md` (developer themes + the CI and housekeeping findings). File/function counts (136 files, 2,106 `def test_`, 24 in the golden) counted by grep on 2026-07-20.
- Presenter must supply: the **current** per-job pass count and wall time from the most recent `fast-suite` Actions run (three jobs) — `[PLACEHOLDER — presenter to supply]`. Nothing else. No screenshot is required; do not paste an Actions screenshot into the figure (§7).

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in light slide, Inter type, no shadows or 3D. Title top-left: "The CI matrix — and the one thing CI deliberately cannot run"; "F83" and "ENGINEERING" top-right in #5B6572. Left panel (x 0.55–7.57 in), head "A · What runs on every push": a crimson #C0392B rounded badge with a white "!" reading "CI ran the wrong OS, and never the declared Python floor", and a #1F2937 arrow labelled "expanded the matrix" pointing into a 2×2 grid. Columns "Python 3.12 / declared floor" and "Python 3.14 / dev + CI"; rows "ubuntu-latest" and "windows-latest" in mono. Three cells are #F5F7FA with a #C7CDD6 border and a teal #0F766E chip "✓ RUNS"; two add a second chip "✓ ADDED". The windows × 3.12 cell is empty: no fill, dashed #5B6572 outline, text "not in the matrix". Below, a bordered strip holds the mono command "pytest src -q --ignore=src/test_gui_golden.py --timeout=120 --cov=src", plus two outlined "ADVISORY" chips. Right panel (x 7.87–12.78), head "B · Not run in CI — and why": a grey #98A1AC 45°-hatched card with a ✕ reading "src/test_gui_golden.py", four reason rows, then two blocks with #46618C left accent bars. Bottom: a 3 px teal rule and the takeaway sentence.

---

> **REVISION: REFERENCE-SLIDE** — The offscreen GUI golden harness is now the method behind G13's real screenshots rather than a claim in its own right. Critic 1's process-heaviness charge is real and this is the cheapest place to pay it down.

### F84 — Booting the whole desktop app with no screen: the GUI golden harness

**Section:** Engineering · **Priority:** core · **Type:** pipeline diagram: real main() with napari.run patched out → session load → mode tour + scenario runners → three golden kinds branching at the end

**Why this figure exists**

The audience's default model of scientific GUI code is "a person clicked it and it looked fine." That model cannot support the claim this deck makes elsewhere — that acquisition targeting, exclusion bookkeeping, and FL readouts are reviewable artifacts rather than the output of an unaudited click. This figure shows the mechanism that replaces the human: the actual `napari_explorer.main()` is booted in a clean subprocess against a real 1.60 GB session, the blocking event loop and the path to the screen are the only two things severed, and the result is diffed against files committed to git. Without it, a listener hears "we regression-test the UI" and silently assumes screenshot-comparison of a toy window, which under-sells the part that matters: the JSON fingerprints pin *scientific* output — the focal-band plan, the exported WITec point list, the per-cell FL readouts — so a refactor that quietly changes which cells get measured fails a test even though every panel still renders.

**The one takeaway**

*The real napari/PySide6 application is booted invisibly on a real session, driven through every mode and fourteen named scenarios, and diffed against committed widget-tree, image, and numeric-fingerprint goldens.*

**What it must show**

- **Stage 1 — clean subprocess.** `python -m raman.app.gui_capture --session … --out …` launched by `subprocess.run(..., timeout=600)` with three environment variables *removed* from the inherited env: `QT_QPA_PLATFORM`, `QT_OPENGL`, `RAMAN_SYNC_COMPUTE` (`src/test_gui_golden.py:56-71`). Removing the first two yields the **native** Qt platform; removing the third makes background work run on real daemon threads as in production instead of conftest's inline mode.
- **The non-obvious choice, stated as a callout.** Native platform + `Qt.WA_DontShowOnScreen`, **not** `QT_QPA_PLATFORM=offscreen`, because offscreen on Windows has no font rasteriser and no GL — text renders blank and the napari canvas errors (`docs/GUI_HARNESS.md:9-13`). Consequence: the golden needs a real desktop session, so it is not pure-headless CI.
- **Stage 2 — the real application.** `napari_explorer.main()` builds every panel, dock and signal/slot exactly as in a user run. Two paths, and only two, are severed: (a) `napari.run` is rebound to a no-op so the blocking event loop is never entered (`gui_capture.py:1256`); (b) the main window is flagged `Qt.WA_DontShowOnScreen` before it is shown, so it paints at full fidelity and appears nowhere (`napari_explorer.py:1557-1561`). Transient popups do not inherit the flag and are flagged individually via `hide_in_capture()` (`napari_explorer.py:248-262`).
- **The seam.** `napari_explorer._CAPTURE_READY` — when set, `main()` hands the caller a dict of live objects (`viewer`, `mode_router`, `targeting_session_ops`, `targeting_window`, …) and returns instead of showing the window (`napari_explorer.py:245`, `:1557-1567`).
- **Stage 3 — real session.** Loaded non-interactively through `targeting_session_ops["load_path"]`. Fixture: `data/targeting/sessions/Save_Session_21_Date_7_7_26.zip`, **1.60 GB** (1,600,752,705 bytes, measured), deliberately **not in git**; override with `RAMAN_GUI_SESSION`. Scale of the fixture: **n = 5,277 cells**, **20 focal bands** (`src/gui_golden/band_compute_fingerprint.json`: `n_cells`, `n_bands`).
- **Stage 4 — drive.** (a) Static tour of five central modes through the **real** `ModeRouter`: `Experiment · Targeting Setup · Explore · Results · Help` (`gui_capture.py:22`). (b) **Fourteen** named interaction scenarios in `gui_capture._SCENARIOS` (`gui_capture.py:1233-1249`): `band_a_1700, band_assignments, sensor_placement, perplexity_live, compute_bands, export_gated, export_bands, save_session, zoom_lod, compute_readouts, exclude_cell, set_band_results, coverage, export_remaining`. **Correction to the source material: fourteen, not fifteen — counted from `_SCENARIOS`.**
- **One scenario spelled out.** `band_a_1700`: switch to Explore, find the spinbox whose value is `1440`, set it to `1700`, and pin that the two-band scatter x-axis relabels to `1700 ± 50 cm⁻¹` (`gui_capture.py:39-58`).
- **Stage 5 — three golden kinds, committed to `src/gui_golden/` (23 files, 2.5 MB).**
  - `<name>.tree.txt` — widget hierarchy + input values, the **primary structural signal**; keys on the widget class `__name__` (`gui_probe.py:107`), which is why `_ExperimentPanel` / `_PlateWidget` are documented as load-bearing names (`experiment_panel.py:17-18`). **6 committed** (e.g. `explore.tree.txt`, 102 lines; `targeting_setup.tree.txt`, 624 lines).
  - `<name>.png` — visual backstop, downscaled to **width 1000 px** (actual goldens are 1000 × 576). Fails on `TOL_MEAN > 1.0` mean absolute pixel difference (0–255) or `TOL_FRAC_GT25 > 0.001` fraction of pixels differing by more than 25 (`test_gui_golden.py:35-37`). Renders are byte-identical across runs on one machine, including the GL canvas. **6 committed.**
  - `<name>.json` — numeric fingerprint of scientific output. **11 committed**, covering the focal-band plan, gated + per-band + remaining WITec exports, save manifest, widget-binding probe, LOD crop, FL readouts, exclusion audit trail, band-result ingest, coverage.
- **Cost, as a footnote line.** ~50 s per app boot (`test_gui_golden.py:15`); ~3.4 GB resident, so two goldens cannot run at once on one machine (`docs/CLOUD_SETUP.md:4-6`); **12 subprocess boots** per full run (12 module-scoped fixtures); ~7-min gate (`docs/CLOUD_SETUP.md:158`). Skipped unless `RAMAN_GUI_GOLDEN=1`; regenerated with `RAMAN_GUI_BLESS=1`. On drift, the actual render plus an amplified diff heatmap are written to `%TEMP%/raman_gui_golden_diffs` and the path printed (`test_gui_golden.py:163-169`).
- **Honest gap worth one line.** The tour visits five modes; only **four** have committed image + tree goldens — `IMAGE_TARGETS`/`TEXT_TARGETS` are `targeting_setup, explore, results, help` (`test_gui_golden.py:33-34`). The Experiment tab is captured for review but not yet pinned.
- **Suite scale (recount, use this):** **136 test files, 2,106 test functions** under `src/` (counted 2026-07-21; the source material's 134 / 2,072 is a day stale). `src/test_gui_golden.py` itself holds 24 test functions → 30 test cases after parametrisation.
- *Do not draw:* `docs/CLOUD_SETUP.md:23`'s "31 golden scenarios" and its `run_pipeline` entry (that scenario no longer exists), and `docs/GUI_HARNESS.md:5,26`'s pre-package paths (`src/gui_capture.py`) and `napari_canvas.png` output — both are stale docs, verified against code.

**Layout**

Single panel, no sub-panels. Canvas 13.333 × 7.5 in; TITLE band y 0.45–1.20; BODY y 1.30–6.55; TAKEAWAY from y 6.65.

One left-to-right rail of four blocks plus a fanned golden column at the right. All rail blocks y 1.60–4.30 in.

1. **S1 "Clean subprocess"** — x 0.55–2.68 in. Heading, one mono command line, then three rows each a struck-through mono env-var name with a small `✕`: `QT_QPA_PLATFORM`, `QT_OPENGL`, `RAMAN_SYNC_COMPUTE`. A two-line callout in ANNOTATION sits inside the block's lower third.
2. **S2 "The real application"** — x 2.90–5.25 in, the widest emphasis block, drawn in the UI-LAYER treatment (Qt-bound). Contains `napari_explorer.main()` in mono, one ANNOTATION line, and a small chip on its right edge reading `_CAPTURE_READY`.
3. **Two severed wires** hang from S2's bottom edge into y 4.30–5.20 in, side by side at x ≈ 3.3 and x ≈ 4.7: each a 0.45 in dashed vertical stroke ending in a `✕`, with a two-line label beneath.
4. **S3 "Real session"** — x 5.47–7.35 in. Mono call, bundle basename, size, and the two fixture-scale numbers.
5. **S4 "Drive"** — x 7.57–9.92 in, split into two stacked lanes by a hairline: upper lane = the five modes as five small labelled tiles in a row; lower lane = "14 named scenarios" with three mono examples and "…and 11 more".
6. **Golden column** — x 10.14–12.78 in, y 1.60–5.35 in. A `GUARD` badge at its top, then three stacked chips of equal height (1.05 in each, 0.15 in apart), each with a distinct glyph at its left: `.tree.txt` = three stacked indent-lines; `.png` = a filled square tile; `.json` = a `{ }` mark. Three thin dataflow arrows fan from S4's right edge into the three chips.
7. **Cost footnote strip** — a single ANNOTATION line at y 5.50 in, x 0.55–9.92 in, no box.
8. **Locator inset** — bottom-right, x 10.18–12.78 in, y 5.93–6.45 in.

Reading order: S1 → S2 (glance down to the two cut wires) → S3 → S4 → the three goldens. Approximate canvas share: rail 55 %, golden column 22 %, cut wires + callouts 13 %, footnote + locator 10 %.

**Color & style application**

- `PANEL` `#F5F7FA` fill with 1 px `RULE` `#C7CDD6` border for S1, S3, S4 and the three golden chips; 4 px left accent bar in `SOFTWARE` `#46618C` on each (architecture layer-block motif, §6.11), since all four are pure harness/test-support code.
- **S2 uses the `UI-LAYER` treatment** — fill `#EDD9CE`, 1.5 px `HUMAN` `#A8623C` stroke — because the booted application is the Qt-bound layer. This is the figure's one hue contrast and it is semantic: everything blue is harness scaffolding; the one warm block is the real app being driven.
- **The two severed paths** use the struck-out-path motif (§6.7): 2 px `PROBLEM` `#C0392B` dashed stroke, `✕` at the terminus, reason in ANNOTATION `PROBLEM`. Labelled so they read as *deliberately never taken*, not as defects.
- Struck env-var names in S1: mono, `INK-2` `#5B6572` with a 1 px `PROBLEM` strike-through and a 0.10 in `✕`.
- **Dataflow arrows** between rail stages: 2 px solid `INK-2`, open 30° V-head, artifact name in ANNOTATION mono riding the arrow (`live objects`, `AppState`, `frames`).
- **Golden column:** one `FIX` `#0F766E` badge with a white `✓` and the word `GUARD` at the column head (fix-badge motif, §6.9). The three chips are non-semantic categories, so they take the NEUTRAL ladder by value plus shape plus a direct label: `.tree.txt` `NEUTRAL-1` `#DDE1E7`, `.png` `NEUTRAL-2` `#BFC6CF`, `.json` `NEUTRAL-3` `#98A1AC`.
- Type: TITLE 28/600, block headings HEAD 20/600, in-block labels LABEL 16/500, all machine strings in JetBrains Mono at the surrounding step, ANNOTATION 13/400 for callouts and the cost strip.
- Takeaway strip: 3 px left rule in `SOFTWARE` `#46618C`.
- Locator inset: 18 segments, inactive `NEUTRAL-1` `#DDE1E7`, active run filled `SOFTWARE` `#46618C` with a 1 px `INK` outline.
- No 3D, no shadow, no gradient anywhere; the whole figure is flat fills and hairlines. Dark variant swaps only the base tokens and the dark-column hues; layout, dashes and glyphs identical.

**Annotations & callouts**

- Title: `Booting the whole desktop app with no screen: the GUI golden harness`
- Top-right: `F84` (mono) above section tag `ENGINEERING`
- S1 heading: `1 · Clean subprocess`
- S1 mono: `python -m raman.app.gui_capture --session … --out …`
- S1 struck rows: `QT_QPA_PLATFORM  ✕` · `QT_OPENGL  ✕` · `RAMAN_SYNC_COMPUTE  ✕`
- S1 callout: `Native Qt platform, not QT_QPA_PLATFORM=offscreen — offscreen on Windows has no font rasteriser and no GL: text renders blank, the napari canvas errors.`
- S1 second callout: `Background work runs on real daemon threads, as in production.`
- S2 heading: `2 · The real application`
- S2 mono: `napari_explorer.main()`
- S2 body: `Every panel, dock and signal/slot built exactly as in a user run — real fonts, real GPU.`
- S2 seam chip: `_CAPTURE_READY — hands back the live objects, then returns`
- Cut wire A: `napari.run()` / `blocking event loop — never entered`
- Cut wire B: `window → screen` / `Qt.WA_DontShowOnScreen — paints fully, appears nowhere`
- S3 heading: `3 · Real session`
- S3 mono: `targeting_session_ops["load_path"]`
- S3 body: `Save_Session_21_Date_7_7_26.zip · 1.60 GB · not in git` / `n = 5,277 cells · 20 focal bands`
- S4 heading: `4 · Drive`
- S4 upper lane: `Mode tour — the real ModeRouter` then tiles `Experiment` `Targeting Setup` `Explore` `Results` `Help`
- S4 lower lane: `14 named interaction scenarios` / mono `band_a_1700  compute_bands  exclude_cell` / `…and 11 more`
- S4 footnote: `band_a_1700: Band A 1440 → 1700 cm⁻¹; the scatter x-axis must relabel to "1700 ± 50 cm⁻¹".`
- Golden column head: `GUARD ✓` then `5 · Committed goldens — src/gui_golden/ (23 files)`
- Chip 1: `<name>.tree.txt` / `Widget hierarchy + input values — the primary structural signal. 6 committed.`
- Chip 2: `<name>.png` / `Visual backstop, width 1000 px. Fails if mean |Δ| > 1.0 (0–255) or > 0.1 % of pixels differ by > 25. 6 committed.`
- Chip 3: `<name>.json` / `Numeric fingerprint of scientific output — band plan, WITec point list, FL readouts. 11 committed.`
- Cost strip: `~50 s per boot · ~3.4 GB resident · 12 boots per run · ~7-min gate · skipped unless RAMAN_GUI_GOLDEN=1 · re-bless with RAMAN_GUI_BLESS=1 · on drift, an amplified diff heatmap is written and its path printed`
- Locator caption: `S01–S18 · ALL PHASES` (the harness boots the whole app; if F19's rail assigns it a narrower run, match F19)
- Takeaway: `The real app is booted invisibly on a real 1.6 GB session, driven through every mode and 14 named scenarios, and diffed against committed widget-tree, image, and numeric-fingerprint goldens.`

**Deliberately omitted**

- A mock napari window with title bar, tabs and scrollbars — §7 bans UI chrome; the figure is about the mechanism, not the pixels.
- The full 14-name scenario list drawn as 14 tiles — three named examples plus "…and 11 more" carries it at 9 objects instead of 22.
- The `_CAPTURE_READY` object dict's eleven keys — only the seam's existence is load-bearing.
- The AWS/cloud split of goldens (Windows-pinned appearance vs cross-OS fingerprints) — that is a separate figure; showing it here forks the takeaway.
- Any code listing longer than the two mono call lines — §7 caps literal code at three lines.

**Data / assets needed**

Fully schematic; no new data. Two optional real inclusions, both already committed and safe to embed:
- A **two-line verbatim excerpt** for the tree-golden chip, from `src/gui_golden/explore.tree.txt:4-5`:
  `QLabel [802x20]  = {'text': 'Explore — targeted Raman'}`
  `QPushButton [802x26]  = {'text': 'Refresh From Current Scan'}`
- A **0.6 in crop** of `src/gui_golden/targeting_setup.png` (1000 × 576) for the image-golden chip, embedded as raster at ≥300 ppi with a 1 px `RULE` border.
Nothing here requires the 1.6 GB session bundle, which is not in git.

**Prompt for a graphics AI**

Draw a flat, 13.333 × 7.5 in slide figure, white `#FFFFFF` ground, Inter type, machine strings in JetBrains Mono. Title top-left in 28 pt dark grey `#1F2937`: "Booting the whole desktop app with no screen: the GUI golden harness"; `F84` and `ENGINEERING` top-right in 13 pt `#5B6572`. Body: a left-to-right rail of four rectangles, `#F5F7FA` fill, 1 px `#C7CDD6` border, each with a 4 px left bar in `#46618C`, headed "1 · Clean subprocess", "2 · The real application", "3 · Real session", "4 · Drive", joined by 2 px `#5B6572` open-head arrows. Block 2 is instead filled `#EDD9CE` with a 1.5 px `#A8623C` border and reads `napari_explorer.main()`. Block 1 lists three struck-through mono names with `✕` marks: `QT_QPA_PLATFORM`, `QT_OPENGL`, `RAMAN_SYNC_COMPUTE`. Two dashed 2 px crimson `#C0392B` wires hang from block 2, each ending in `✕`, labelled "napari.run() — blocking event loop, never entered" and "window → screen — Qt.WA_DontShowOnScreen". At the right, a teal `#0F766E` chip with a white `✓` reading "GUARD", then three stacked grey chips (`#DDE1E7`, `#BFC6CF`, `#98A1AC`) labelled `<name>.tree.txt`, `<name>.png`, `<name>.json`. Bottom strip: a 3 px `#46618C` rule then the one-sentence takeaway in 20 pt. No shadows, no gradients, no icons.

---

> **REVISION: BACKUP** — Cross-machine reproducibility is a narrow result; F78 and G15 carry the reproducibility argument and F97 carries the interesting failure.

### F85 — Do the numbers reproduce on another machine? Measured, not assumed

**Section:** Engineering · **Priority:** supporting · **Type:** two-column split table (portable fingerprints vs appearance goldens) with a numeric-provenance callout on the two exceptions

**Why this figure exists**
An instrument-software audience will ask one question about a desktop app that produces scientific numbers: *does it give the same answer on a different computer?* Most talks answer that with a shrug or an assertion. This project answered it by running the golden fingerprint scenarios on Linux on 2026-07-11 and recording exactly which ones drifted — nine of eleven matched byte-for-byte, and both exceptions were traced to a named mechanism rather than filed as flake. Without this slide the previous engineering figures (goldens, CI, static guards) read as self-referential process; with it they read as an empirically bounded reproducibility claim. It also gives the presenter the one place in the deck where a floating-point last-bit difference is shown to have reached an exported per-cell label.

**The one takeaway**
*Nine of eleven science-bearing fingerprints reproduce byte-for-byte across operating systems, and both exceptions have named causes — BLAS reduction order in a least-squares landmark fit, and widget height.*

**What it must show**

Panel A — portable column, "JSON numeric fingerprints — OS-independent by construction" (source: `docs/CLOUD_SETUP.md:23-38`; scenario list verified against `src/test_gui_golden.py` at commit `5980e45`, 2026-07-11):
- Measured 2026-07-11, first Linux run: **9 of 11 match byte-for-byte**.
- The 9 that matched, literal test-scenario names in mono: `compute_bands` · `export_gated` · `run_pipeline` · `export_bands` · `compute_readouts` · `exclude_cell` · `set_band_results` · `coverage` · `export_remaining`.
- The 2 that drifted, tagged ① and ②: `save_session` · `zoom_lod`.
- One-line column rationale: these hash numeric/array content with volatile paths and timestamps stripped; they are the ones that guard acquisition + analysis correctness.
- Footnote (honesty, verified): `run_pipeline` was retired 2026-07-14 with the single-export unification (`f549960`), so the file carries 10 fingerprint scenarios today; the 2026-07-11 measurement stands as run.

Panel B — pinned column, "Appearance goldens — Windows-pinned, by choice" (source: `docs/CLOUD_SETUP.md:39-41, 163-164`; `src/test_gui_golden.py:33-38`; directory listing of `src/gui_golden/`):
- 6 captured views × 2 kinds = 12 assertions: `targeting_setup` · `explore` · `results` · `help` · `explore_band_a_1700` · `targeting_bands_computed`, each as a PNG and a `.tree.txt` widget tree.
- PNG downscaled to width **1000 px**; tolerances `TOL_MEAN = 1.0` mean |Δ| (0–255 scale) and `TOL_FRAC_GT25 = 0.001` (fraction of pixels differing by > 25).
- Rationale line: pinned to Windows font rendering; they check looks, not science — a stated choice, not a gap.

Panel C — three provenance chains, each *cause → consequence → status*:
- ① `save_session` — pins per-cell `area` as a float64 array of shape **(2044,)** hashed by raw bytes (verified in `src/gui_golden/save_session_fingerprint.json`, key `results_snapshot_stable/area`). `area ∝ um_per_px²`, and `um_per_px = abs(cal.transform.a)` from a complex least-squares landmark fit (`np.linalg.lstsq`, `src/raman/imaging/registration.py:110`; consumed at `src/raman/targeting/targeting_acquisition.py:1506`). Cross-machine BLAS reduction order moves the last bit by **~1e-15** → the sha flips. **Status: FIXED 2026-07-11 (`542c7b7`)** — float arrays are now rounded to **6 decimal places** before hashing, mirroring the scalar path's `round(v, 12)` (`src/raman/app/gui_capture.py:297-306`). Cross-OS re-run still pending: `scripts/run_cloud_golden.sh` default `SELECT` is still `"fingerprint and not save_session and not zoom_lod"`.
- ② `zoom_lod` — pins `view_range`; blessed value `[[7000.625, 7374.375], [6446.4711, 6847.5289]]` px (`src/gui_golden/zoom_lod_fingerprint.json`). The rendered LOD image sha and the x-range match exactly cross-OS; the y-extent depends on widget **height**, which differs Windows vs Linux. **Status: BY DESIGN — layout, not science; stays Windows-pinned.**
- ③ The scientific stinger, same failure class, found in-repo: `PCA` was unseeded at both call sites and sklearn's `svd_solver='auto'` selects the randomized SVD at these shapes (2,051 cells × 1,024 wavenumbers, 10 components), so identical code on identical input moved PC1/PC2 by up to **6.2e-15** between runs — and `cluster_kmeans3`, a per-cell label exported to `results.csv`, is derived from those coordinates. **Status: FIXED 2026-07-10** — both sites seeded from `ANALYSIS_SEED = 42` (`src/raman/core/analysis_seed.py`; `src/raman/analysis/results_snapshot.py:74,81`). Residual ~1e-15 is BLAS reduction order only (`docs/CODEBASE_HEALTH.md:323-338`).

Nothing on this figure is unverified; no `[PLACEHOLDER — presenter to supply]` items are required except the locator stage index (below).

**Layout**
Canvas 13.333 × 7.5 in. TITLE band y 0–0.75, title left-aligned at x 0.55: *Do the numbers reproduce on another machine? Measured, not assumed*. `F85` in ANNOTATION mono top-right, `ENGINEERING` in ANNOTATION caps right-aligned on the title baseline. BODY y 1.30–5.95.

Row 1 (y 1.30–4.28, ≈ 40 % of canvas). Two panels side by side, 7 + 5 columns.
- **Panel A**, x 0.55–7.61, `PANEL` fill, 1 px `RULE` border, 4 px `SOFTWARE` left accent bar. HEAD line at top: `Portable — JSON numeric fingerprints`. Beneath it, a single FIX chip reading `✓ MATCH — 9 of 11, byte-for-byte`. Then the 9 matched names as a two-sub-column list (5 left, 4 right), each row 0.28 in tall, name in LABEL mono, a plain `✓` in `FIX` teal at the row's left. A 1 px `RULE` horizontal divider, then a sub-block with a single `PROBLEM` badge and the two drifted names, each prefixed by its circled index ① / ②, set in `PROBLEM`. Footnote line at the panel bottom in ANNOTATION `INK-2`.
- **Panel B**, x 7.83–12.78, same panel treatment, 4 px `NEUTRAL-3` left accent bar. HEAD: `Windows-pinned — appearance goldens`. Six view names in LABEL mono, each with two small `NEUTRAL-2` filled squares labelled `PNG` and `tree` at ANNOTATION size. Below, two ANNOTATION lines: the width/tolerance line and the "checks looks, not science — a stated choice" line.

Row 2 (y 4.54–5.95, ≈ 19 % of canvas). **Panel C**, full live width x 0.55–12.78, no panel fill, separated from Row 1 by a full-width 1 px `RULE`. HEAD label at top-left: `Where the two exceptions came from`. Three stacked chains, each 0.42 in tall, reading strictly left→right:
`[index glyph] [subject in mono] —▶ [what it pins] —▶ [named cause] —▶ [status chip]`.
Column x-anchors are shared across all three rows so the four stations line up vertically: subject at x 0.90, pins at x 2.75, cause at x 5.60, status chip right-aligned ending at x 9.90 (kept clear of the locator inset). Row ③'s index glyph is `③` and its subject is `PCA → cluster_kmeans3`.

Reading order: Panel A (left, the answer) → Panel B (right, the deliberate exclusion) → Panel C (bottom, the two causes plus the in-repo precedent) → takeaway.

**LOCATOR INSET**: bottom-right, 2.60 × 0.52 in, x 10.18–12.78, y 6.03–6.55. Standard 18-segment rail, six phase groups `BENCH · REGISTER · PLAN · ACQUIRE · RE-JOIN · MODEL`. The fingerprint scenarios span export, acquisition ingest, readouts and the Results snapshot, so **all 18 segments are filled** `SOFTWARE` with one 1 px `INK` outline around the whole run. Caption `S01–S18 · ALL PHASES` — `[PLACEHOLDER — presenter to confirm against F19; F19 wins]`.

TAKEAWAY strip from y 6.65, height 0.45, 3 px left rule in `FIX` `#0F766E`.

Element count: Panel A, Panel B, three Panel-C chains, locator, takeaway strip = 7.

**Color & style application**
- `FIX` `#0F766E` — everything that reproduces or that closed a gap: the `✓ MATCH — 9 of 11` chip (§6.9 fix-badge geometry), the nine plain row ticks, the two `FIXED` status chips in Panel C, and the takeaway strip's left rule.
- `PROBLEM` `#C0392B` — the single problem badge over the exception sub-block, the two drifted scenario names, and the consequence phrases `the sha flips` and `moved an exported label`. Crimson appears only as badge and struck consequence text, never as a same-shape sibling of a teal mark (§3).
- `SOFTWARE` `#46618C` — Panel A's 4 px left accent bar (this column is the portable software path) and the locator's active segments. Never a data mark.
- `NEUTRAL-3` `#98A1AC` — Panel B's accent bar; `NEUTRAL-2` `#BFC6CF` — the `PNG` / `tree` kind squares. Panel B is deliberately non-semantic: it is excluded by choice, not by defect, so it gets no hue.
- `INK` `#1F2937` — type, panel heads, and the Panel-C causality arrows (2 px, solid filled triangular head, §6.7). `INK-2` `#5B6572` — footnotes, units, the rationale lines. `PANEL` `#F5F7FA` fills, `RULE` `#C7CDD6` hairlines.
- Motifs reused: fix badge (§6.9), problem badge (§6.8), causality arrow (§6.7), locator inset (§5). No cell, nucleus, laser-spot or spectrum motif — this figure has no physical register, and `RAMAN-532`, `FL1`, `FL2`, `CELL-EDGE`, `NUCLEUS` and `SIG` must not appear.
- Type: all machine strings (`save_session`, `zoom_lod`, `um_per_px`, `cluster_kmeans3`, `gui_capture.py`, `ANALYSIS_SEED`) in JetBrains Mono at the surrounding step. Dark variant swaps base tokens per §8; hues only lighten.

**Annotations & callouts**
- Title: `Do the numbers reproduce on another machine? Measured, not assumed`
- Panel A head: `Portable — JSON numeric fingerprints` · sub-line (ANNOTATION): `Hash numeric/array content, paths + timestamps stripped. These guard acquisition + analysis correctness.`
- Panel A chip: `✓ MATCH — 9 of 11, byte-for-byte` · sub-line: `Measured 2026-07-11, first Linux run`
- Panel A exception header: `! DRIFTED — 2 of 11`
- Panel A footnote: `run_pipeline retired 2026-07-14 with the single-export unification; 10 fingerprint scenarios today.`
- Panel B head: `Windows-pinned — appearance goldens` · lines: `6 views × PNG + widget tree = 12 assertions` / `PNG at width 1000 px · tol mean |Δ| ≤ 1.0 (0–255) · ≤ 0.1 % of pixels differ by > 25` / `Pinned to Windows font rendering. They check looks, not science — a stated choice, not a gap.`
- Panel C head: `Where the two exceptions came from`
- Chain ①: `save_session` → `per-cell area (float64, 2044 cells), hashed by raw bytes` → `area ∝ um_per_px²; um_per_px from a least-squares landmark fit — cross-machine BLAS reduction order, ~1e-15` → chip `✓ FIXED — float arrays round-hashed at 6 dp (2026-07-11); cross-OS re-run pending`
- Chain ②: `zoom_lod` → `view_range (napari canvas geometry, px)` → `image sha + x-range match; y-extent tracks widget height, Windows ≠ Linux` → chip `BY DESIGN — layout, not science`
- Chain ③: `PCA → cluster_kmeans3` → `PC1/PC2 coordinates feeding an exported per-cell label in results.csv` → `unseeded randomized SVD moved PC1/PC2 by up to 6.2e-15 between identical runs` → chip `✓ FIXED — ANALYSIS_SEED = 42 at both sites (2026-07-10)`
- Locator caption: `S01–S18 · ALL PHASES`
- Takeaway: `Nine of eleven science-bearing fingerprints reproduce byte-for-byte across operating systems; both exceptions have named causes — BLAS reduction order in a least-squares landmark fit, and widget height.`

**Deliberately omitted**
- The AWS runner spec (32 GB / 8 vCPU, xvfb + Mesa llvmpipe) — that is F-series cloud infrastructure, not the reproducibility claim.
- The `~3.4 GB` / `~50 s per boot` cost figures — they belong to the harness figure, and cost is a different takeaway.
- The other seven fingerprint scenarios' contents — the point is the pass/fail split, not what each one pins.
- Code listings of `_fp` — the rounding rule is one sentence; three lines of Python would cost more than they buy.
- The dark/light PNG diff-heatmap drift artifact path — a debugging convenience, not evidence.

**Data / assets needed**
None to draw — every value on the figure is already in the repo and cited above. For fact-checking before export, the presenter should re-read: `docs/CLOUD_SETUP.md:23-41` and `:163-164`; `docs/CODEBASE_HEALTH.md:323-338`; `src/raman/app/gui_capture.py:297-306`; `src/gui_golden/zoom_lod_fingerprint.json` and `src/gui_golden/save_session_fingerprint.json`; `scripts/run_cloud_golden.sh`; `src/raman/core/analysis_seed.py`. Two live-status items to re-confirm on the morning of the talk: whether the Linux re-run of `save_session` has happened (if it has, chain ①'s chip becomes `✓ FIXED — confirmed cross-OS`), and the F19 locator stage index.

**Prompt for a graphics AI**
Draw a flat, vector, 13.333 × 7.5 in light-background slide, Inter type, machine strings in JetBrains Mono, no shadows or gradients. Title top-left at 28 pt: "Do the numbers reproduce on another machine? Measured, not assumed"; "F85" and "ENGINEERING" in 13 pt grey #5B6572 top-right. Upper half: two bordered panels filled #F5F7FA with 1 px #C7CDD6 borders. Left panel (wider, 7/12 width) has a 4 px #46618C left bar, heading "Portable — JSON numeric fingerprints", a teal #0F766E rounded chip "✓ MATCH — 9 of 11, byte-for-byte", then nine mono names in two sub-columns each with a small teal ✓: compute_bands, export_gated, run_pipeline, export_bands, compute_readouts, exclude_cell, set_band_results, coverage, export_remaining; below a hairline, a crimson #C0392B rounded badge with a white "!" labelled "DRIFTED — 2 of 11" and two crimson mono names "① save_session", "② zoom_lod". Right panel (5/12 width) has a grey #98A1AC left bar, heading "Windows-pinned — appearance goldens", six mono view names each with two small grey #BFC6CF squares "PNG" and "tree". Lower third: three left-to-right chains with 2 px dark #1F2937 solid triangle-headed arrows connecting four aligned stations, ending in status chips (teal for FIXED, grey for BY DESIGN). Bottom-right: an 18-segment progress rail, all segments #46618C, caption "S01–S18 · ALL PHASES". Bottom: a full-width takeaway line in 20 pt semibold with a 3 px teal #0F766E left rule.

---

### F86 — Adversarial multi-agent review: bugs a green suite and a green golden both missed

**Section:** Engineering · **Priority:** core · **Type:** two-column figure: workflow schematic on the left, caught-bug case study with green/red verdict badges on the right

**Why this figure exists**
The preceding Engineering figures sell two automated nets — a ~1,700-test fast suite and an offscreen GUI golden that boots the real napari app against a 1.6 GB session. The obvious question in the audience's head is then: *if both of those are green, are you done?* This figure answers no, with a dated, itemised counter-example: on 2026-07-19 the Optimal Sensor Placement Phase-2 feature shipped with the full fast suite at 1,749 passed and the `coverage` GUI-golden fingerprint unchanged, and a 10-agent two-persona adversarial review then found five real bugs — one of which exported an empty CSV that silently contradicted the table on screen (`RESEARCH_NOTEBOOK.md`, 2026-07-19 entry, lines 1562–1581). Without this slide the review layer looks like belt-and-braces process theatre; with it, the review is an instrument with a different failure mode from the tests, and the bugs it catches are data-integrity, not cosmetics.

**The one takeaway**
*An all-green 1,749-test suite plus an unchanged GUI-golden fingerprint still shipped a feature that exported an empty CSV contradicting its own on-screen table — so the adversarial review is a separate instrument, not a duplicate net.*

**What it must show**

Panel A — the workflow (verified shape, `RESEARCH_NOTEBOOK.md` 2026-07-19 lines 1562–1581; `docs/planning/REVIEW_FINDINGS.md:3`; `docs/planning/EXTERNAL_REVIEW_2026-07-13.md:1–8`):

- Input: **the actual diff**, not the spec — reviews are run on the committed change plus, where a UI is involved, the offscreen render.
- **Fan-out over N persona lenses.** Real lens sets on record, all verified: 3-lens (`wiring / provenance / UX-edge-cases`, 2026-07-14, notebook 4513); 5-lens (2026-07-20, notebook 269); **10-agent two-persona** (`developer` + `data scientist`, 2026-07-19, notebook 1562); 13-agent (`5 developer lenses + 5 big-data data-scientist lenses + synthesis + prioritization`, `REVIEW_FINDINGS.md:3`); 36-agent (`11 subsystem reviewers → adversarial verification → 3-lens roadmap → synthesis`, `EXTERNAL_REVIEW_2026-07-13.md:3–5`).
- **Refutation gate.** Every raw finding is adversarially refuted *before* it counts; only survivors become findings. Verified outcome on the external review's high/critical set: **15 CONFIRMED · 5 narrowed · 0 refuted** (`EXTERNAL_REVIEW_2026-07-13.md:6–7`). Verified yield on the 13-agent review: **21 ranked findings** after merging overlaps (`REVIEW_FINDINGS.md:3`).
- **Fix + mutation-proved regression test.** Repo discipline, stated in the notebook: each guard is proved to go **RED on the original bug** before it is trusted (2026-07-19 entry, notebook 1462–1463; 2026-07-20 entry, notebook 270).
- **Focused re-verification pass** after the fixes; on the case study it "returned all areas clean" (notebook 1577).

Panel B — the case study (2026-07-19, Optimal Sensor Placement Phase 2, `raman/analysis/field_reconstruction_panel.py`, `raman/analysis/sensor_power.py`):

- Two automated verdicts, both **PASS**, both carrying no signal: `Fast suite — 1,749 passed` and `GUI golden — coverage fingerprint unchanged` (notebook 1580–1581).
- **Bug 1 (HIGH · dev + data scientist).** The Results panel **hardcoded `"greedy"`** in the precision/strategy/CSV/save path, so choosing Maximin or Random as the primary ordering left the precision line blank, printed `Δ=nan across 0 cells`, and **exported an empty CSV that silently contradicted the on-screen table**. Fixed by keying everything off the actually-run `res.strategies[0]` / `[1]` (notebook 1564–1568).
- **Bug 2 (HIGH · dev).** `field_reconstruction_result` — plus the pre-existing `group_stats_result` and `ask_results` — **leaked across sessions**: the restore path set them only when present and never cleared, so opening a well with no saved result inherited the previous well's provenance-stamped result and silently re-saved it under the wrong sample. Fixed with `_restore_analysis_results`, which wipes each key to its default before the truthy restore (notebook 1569–1574).
- **Bug 3 (HIGH · data scientist).** The empirical precision could fire the "you could stop" verdict at **n = 2–4 cells**. Fixed by a `min_cells_for_stop` floor, default **10** (notebook 1575–1576; verified in code at `src/raman/analysis/sensor_power.py:31` and `precision_verdict`, `:81–92`).
- Honest count line: **5 real bugs confirmed and fixed; the 3 rated HIGH are shown.** (The notebook states five, itemises the three HIGH ones.)

Corrections to the supplied research material, made after reading the repo: the `id(labels)` memo review is dated **2026-07-20** in the notebook (entry "Canonical staleness signature (full-purity `BuildRecipe`)", notebook 269–279), not 2026-07-21; and the notebook's own line numbers in the brief material have drifted because the notebook is newest-first and has been appended to — cite entries by **date + heading**, not by line.

**Layout**

Two panels, 6 + 6 columns, both `PANEL` fill with a 1 px `RULE` border, inner padding 0.18 in.

- **TITLE band** y 0.45–1.20 in. Title at the left margin (x 0.55 in), one line, TITLE 28/600: `Adversarial multi-agent review: bugs a green suite and a green golden both missed`. Right margin: `F86` in ANNOTATION mono `INK-2` on the upper line, `ENGINEERING` in ANNOTATION caps `INK-2` on the title baseline.
- **Panel A** — x 0.55 → 6.516 in, y 1.30 → 5.95 in. Label `A` at (0.45, 1.28). Head: `The review workflow`. Read top→bottom as a single vertical spine, 5 stations, ~0.85 in apart:
  1. y≈1.75 — input chip, 2.4 × 0.34 in, `NEUTRAL-1` fill, 1 px `RULE`: `The diff under review` (LABEL) with `+ offscreen render` in ANNOTATION beneath.
  2. y≈2.45–3.20 — **fan-out**: one dataflow arrow splits into three horizontal lens bars, each 4.6 × 0.30 in, `SOFTWARE` at 12 % tint with a 3 px `SOFTWARE` left accent bar and the lens name in LABEL caps: `DEVELOPER`, `DATA SCIENTIST`, `UI / UX`. A vertical brace at the right of the stack, ANNOTATION `INK-2`: `N lenses — 3, 5, 10, 13 and 36-agent reviews on record`.
  3. y≈3.65 — **gate diamond**, 0.55 in across, `GATE` (INK outline, `PANEL` fill), ANNOTATION inside: `Refutable?`. Reject arm exits **left**, 2 px `PROBLEM` dashed with an `✕` at midpoint, label `REJECT → dropped, never counted`. Pass arm exits **down**, 2 px solid `INK` causality arrow, label `SURVIVES`.
  4. y≈4.35 — fix station, 4.6 × 0.42 in box: `FIX` badge (0.26 in, filled `#0F766E`, white `✓`, word `GUARD`) then LABEL text `Fix + regression test, mutation-proved RED on the bug`.
  5. y≈5.05 — re-verification chip, `NEUTRAL-1` fill: `Focused re-verification pass`.
  Bottom of panel A, y≈5.62, a single ANNOTATION provenance line in `INK-2`: `External review, high/critical set: 15 CONFIRMED · 5 narrowed · 0 refuted`.
- **Panel B** — x 6.816 → 12.783 in, y 1.30 → 5.95 in. Label `B` at (6.72, 1.28). Head: `2026-07-19 · Optimal Sensor Placement, Phase 2`, with ANNOTATION sub-line `10-agent two-persona review · 5 real bugs confirmed and fixed; 3 HIGH shown`.
  - y 1.85–2.35 — two **PASS chips** side by side, each 2.7 × 0.44 in, `PANEL` fill, 1 px `RULE`, an `INK` `✓` and the word `PASS` in ANNOTATION caps, then LABEL text: `Fast suite — 1,749 passed` · `GUI golden — coverage fingerprint unchanged`. Directly beneath, spanning both, ANNOTATION `INK-2`: `Both automated nets: no signal.`
  - y 2.55–5.55 — three **bug rows**, each ~0.95 in tall, separated by 1 px `RULE` hairlines. Each row: a `PROBLEM` badge (0.26 in, `#C0392B`, white `!`) at the row's top-left, then a LABEL-weight bug name in `PROBLEM`, then two ANNOTATION lines in `INK` (consequence) and a final ANNOTATION line in `FIX` teal prefixed `Fixed:`. Row 1 is visually dominant — its consequence line is the only text at LABEL 16/500 in the panel body.
  - y≈5.72 — footer, ANNOTATION `INK-2`: `All three are data-integrity, not cosmetic.`
- **LOCATOR INSET** — bottom-right, 2.60 × 0.52 in, right edge at 12.783 in, bottom edge at 6.55 in. All 18 segments filled `SOFTWARE` with a 1 px `INK` outline around the full run; caption `S01–S18 · ALL PHASES` (the review workflow applies to every stage, so no single stage is highlighted).
- **TAKEAWAY strip** — y 6.65–7.10 in, full width, 3 px left rule in `PROBLEM` `#C0392B`, then the takeaway sentence in HEAD 20/600, `INK`.

Canvas share: panel A ≈ 44 %, panel B ≈ 44 %, title + takeaway + locator ≈ 12 %.

**Color & style application**

- `PROBLEM` `#C0392B` — the three bug badges, the bug names, and the gate's reject arm; also the 3 px takeaway rule (the figure's dominant semantic).
- `FIX` `#0F766E` — the mutation-proved guard badge in panel A and the one-line `Fixed:` sentence in each bug row. Only ever a filled chip with a `✓` or a short teal line of text — never an area fill, per §2.5.
- `SOFTWARE` `#46618C` — the three lens lanes (12 % tint band + 3 px full-colour left accent bar, motif §6.6) and the locator inset's active segments.
- `GATE` — `INK` `#1F2937` outline diamond on `PANEL` `#F5F7FA` fill (motif §6.10), with the causality/struck-out arrow pair of §6.7.
- `NEUTRAL-1` `#DDE1E7` — the non-semantic input and re-verification chips; `RULE` `#C7CDD6` for panel borders and row hairlines; `INK-2` `#5B6572` for all annotation, provenance and unit-free caveat lines.
- **The two PASS chips are deliberately NOT green.** `RAMAN-532` `#17A81A` is hard-reserved for 532 nm excitation and Raman-derived quantities, and §3 forbids green and crimson encoding the two arms of one binary contrast. So "green suite" is carried verbally (`PASS`, `1,749 passed`, `fingerprint unchanged`) in a neutral `PANEL`/`RULE` chip with an `INK` tick. This is also the honest reading: a pass that missed the bug should not be styled as reassurance.
- Motifs reused: three-actor-style lane band (§6.6, re-used here for lenses), gate/reject diamond (§6.10), problem badge (§6.8), fix badge (§6.9), dataflow vs causality arrows (§6.7).
- Mono (JetBrains Mono) only for the literal machine strings: `"greedy"`, `Δ=nan across 0 cells`, `field_reconstruction_result`, `group_stats_result`, `ask_results`, `res.strategies[0]`, `_restore_analysis_results`, `min_cells_for_stop`, `field_reconstruction_panel.py`, `sensor_power.py`. Everything else in Inter.

**Annotations & callouts**

Panel A, top to bottom:
- Panel head: `The review workflow`
- `The diff under review` / `+ offscreen render`
- `DEVELOPER` · `DATA SCIENTIST` · `UI / UX`
- `N lenses — 3, 5, 10, 13 and 36-agent reviews on record`
- Gate: `Refutable?` · reject arm `REJECT → dropped, never counted` · pass arm `SURVIVES`
- `GUARD` badge + `Fix + regression test, mutation-proved RED on the bug`
- `Focused re-verification pass`
- `External review, high/critical set: 15 CONFIRMED · 5 narrowed · 0 refuted`

Panel B, top to bottom:
- Panel head: `2026-07-19 · Optimal Sensor Placement, Phase 2`
- Sub-line: `10-agent two-persona review · 5 real bugs confirmed and fixed; 3 HIGH shown`
- `✓ PASS  Fast suite — 1,749 passed`
- `✓ PASS  GUI golden — coverage fingerprint unchanged`
- `Both automated nets: no signal.`
- `! Hardcoded "greedy" strategy` — `field_reconstruction_panel.py` — `Maximin or Random → precision line blank, Δ=nan across 0 cells,` **`and an empty CSV that contradicted the on-screen table`** — `Fixed: key off the run's res.strategies[0]/[1].`
- `! Result leaked across sessions` — `field_reconstruction_result, group_stats_result, ask_results` — `A well with no saved result inherited the previous well's provenance-stamped result and re-saved it under the wrong sample.` — `Fixed: _restore_analysis_results wipes to default before restore.`
- `! "You could stop" at n = 2–4 cells` — `sensor_power.py` — `A fluke-narrow CI at tiny n told the operator to stop acquiring.` — `Fixed: min_cells_for_stop floor, default 10 cells.`
- Footer: `All three are data-integrity, not cosmetic.`

Takeaway strip: `An all-green 1,749-test suite and an unchanged GUI-golden fingerprint still shipped an empty CSV that contradicted its own on-screen table — the adversarial read is a separate instrument, not a duplicate net.`

**Deliberately omitted**

- The 36-agent external review's scoring formula `Priority = (impact + risk) × (6 − fix_effort)` — a second story; speaker notes only.
- The other two case studies (the `id(labels)` memo returning a stale fingerprint, 2026-07-20; `_export_one_band` writing an excluded cell into the WITec CSV, 2026-07-14) — one case study per figure; both are verified and belong in the notes.
- Any agent-orchestration detail (prompts, model, fan-out mechanics) — the audience cares about the yield, not the harness.
- Code listings beyond the single quoted string `"greedy"` and the literal `Δ=nan across 0 cells` — §7 caps this at 3 lines.
- Severity/effort scores, dates of individual fixes, commit hashes — chrome inside the graphic.

**Data / assets needed**

None — fully schematic, and every string above is already verified in-repo. Sources, for the presenter's notes: `RESEARCH_NOTEBOOK.md`, entry **2026-07-19 — Optimal Sensor Placement, Phase 2** (the review block is at lines 1562–1581 as of 2026-07-21; cite by heading, the file is newest-first and drifts); `docs/planning/REVIEW_FINDINGS.md:3` (13-agent composition, 21 ranked findings); `docs/planning/EXTERNAL_REVIEW_2026-07-13.md:1–8` (36-agent fan-out; 15 CONFIRMED / 5 narrowed / 0 refuted); `src/raman/analysis/sensor_power.py:31,81–92` (`min_cells_for_stop = 10`, `precision_verdict`); `src/raman/analysis/field_reconstruction_panel.py`. No screenshot, no export, no micrograph.

**Prompt for a graphics AI**

Draw a flat, 13.333 × 7.5 in 16:9 slide, white `#FFFFFF` background, Inter type, no shadows or 3D. Title top-left, 28 pt semibold, `#1F2937`: "Adversarial multi-agent review: bugs a green suite and a green golden both missed"; "F86" and "ENGINEERING" top-right in 13 pt `#5B6572`. Two equal panels filled `#F5F7FA` with 1 px `#C7CDD6` borders. Left panel "A — The review workflow": a vertical spine of a grey chip "The diff under review", fanning into three horizontal lane bars tinted `#46618C` at 12 % with 3 px `#46618C` left bars labelled DEVELOPER, DATA SCIENTIST, UI / UX; then an outlined diamond "Refutable?" whose left arm is a dashed `#C0392B` arrow with an ✕ reading "REJECT → dropped, never counted" and whose downward arm reads "SURVIVES"; then a `#0F766E` badge with a white ✓ and "Fix + regression test, mutation-proved RED on the bug"; then "Focused re-verification pass". Right panel "B — 2026-07-19 · Optimal Sensor Placement, Phase 2": two neutral chips with grey ticks, "PASS Fast suite — 1,749 passed" and "PASS GUI golden — coverage fingerprint unchanged" (never green), then three rows each led by a `#C0392B` badge with a white "!" describing a data-integrity bug, the first ending in bold "an empty CSV that contradicted the on-screen table". Bottom strip: 3 px `#C0392B` rule plus one 20 pt sentence.

---

> **REVISION: MERGE→F39** — Same function, same claim. F39 owns the four gates and the audit row; F87's id-invalidation branch becomes a callout.

### F87 — One choke point: excluding a cell removes it from every downstream number

**Section:** Engineering · **Priority:** core · **Type:** schematic funnel: many upstream exclusion sources → one gate function → many downstream consumers, with the id-invalidation set as a side branch

**Why this figure exists**
When a talk shows a per-wavenumber permutation test or a virtual-staining AUC, the first hostile question is "what happened to the cells you threw away?" Four different mechanisms in this app can remove a cell — an operator click, an exclude polygon, an include polygon the cell falls outside of, and the "no nucleus" sweep — and a viewer who has seen four mechanisms assumes four opportunities for one of them to leak. This figure answers that in one image: all four write the same `excluded` flag on the same `mosaic_cells` record, that flag is collected in exactly one place into the build recipe, and the recipe is consumed by exactly one function that drops the row from every output array before any panel, plot or model sees it. Without the figure, the audience has to take the guarantee on trust, and the re-segmentation hazard — the failure mode that would exclude the *wrong* cells, permanently and auditably — never gets named at all.

**The one takeaway**
*Exclusion is applied exactly once, at `analysis_ingest.build_art_from_merged`, so no viewer, statistic or model can re-admit a cell the operator removed — and renumbering the cells invalidates every id-keyed map at the same instant.*

**What it must show**

Verified against the repo (read-only) on 2026-07-21. Line numbers are current at that commit.

*Upstream — the four exclusion sources (all set the same flag):*
- `manual` — operator click-exclude; `targeting_gating.py:292`
- `region` — cell inside any EXCLUDE polygon; `targeting_gating.py:85`
- `outside_include` — cell outside every INCLUDE polygon; `targeting_gating.py:87`
- `no_nucleus` — the "Exclude cells with no nucleus" sweep; `targeting_gating.py:410`
- Precedence, verified at `targeting_gating.py:74–92`: a `manual` exclude is preserved unconditionally; a `no_nucleus` exclude stays sticky only while the cell still has no nucleus; every cell the recompute *frees* is audited as `restored_no_nucleus`.

*The single collector:*
- `build_recipe.recipe_from_explore_state`, `build_recipe.py:239–240` —
  `excluded = tuple(sorted(int(c["id"]) for c in mcells if c.get("excluded") and c.get("id") is not None))`
  — reason-blind by construction: every `mosaic_cells` entry with `excluded=True` enters the set, whatever set it.
- `BuildRecipe.signature()` embeds `"excluded": sorted(...)` (`build_recipe.py:119` band mode, `:139` cells mode), so toggling one exclusion changes the staleness fingerprint and invalidates the cached art by construction.

*The gate (the figure's centre of gravity):*
- `analysis_ingest.build_art_from_merged(recipe)`, `src/raman/analysis/analysis_ingest.py:41`
- The one line the figure may show verbatim (`analysis_ingest.py:99`): `keep = in_present & ~is_excluded`
- Every output array is sliced by `keep` before it leaves the function: `ids, spectra, spectra_raw, xs, ys, area, point_spectra, point_spectra_raw, gate_group, round_id, batch_id` (`analysis_ingest.py:114–219`).
- The drop is counted, never silent: `n_excluded = int((in_present & is_excluded).sum())` (`:101`), returned in the result dict (`:218`).
- Integrity is enforced at the same point: `RamanDataset.from_art(result).validate_or_raise("analysis_ingest")` (`:227–228`) — misaligned rows, FL length mismatch, or a point layer referencing a missing cell REFUSE to build.
- Frozen-labels invariant (`:108–112`): for a COMMITTED well, any measured cell with no matching segmentation label raises `DataModelError` rather than being silently dropped.

*Downstream consumers (the fan-out):* modules verified to read the built `art` — `explore_window.py`, `results_window.py`, `results_snapshot.py`, `ask_panel.py`, `raman_dataset.py`. Chips should read as the user-facing surfaces they drive: Explore dot plot (area × FL) · Group Stats permutation test · Ask tab group comparisons · Results PCA / t-SNE / KMeans · Spectral heatmap · ML dataset. The ML chip carries the SPECIFIED, NOT BUILT stripe (no ML tab exists in `src/raman/analysis/`).

*Side branch — the re-segmentation invalidation set* (`targeting_segmentation.py:49–90`, `_apply_segmentation_result`): because `segment_mosaic_iter` renumbers every cell `i + 1`, cell id 7 after a re-segmentation is a different physical cell from id 7 before it. The method clears `state["labels"] = None` (`:73`), clears `state["nucleus_cell_status"] = None` (`:85`), invalidates the sample-points cache (`:62`), re-derives the spatial gates (`:88`) and marks the readouts stale (`:90`). Guarded by `src/raman/targeting/test_resegment_invalidation.py`.

*The hazard that branch prevents* (`targeting_segmentation.py:74–85`, verbatim reasoning in the source): a stale `nucleus_cell_status` map would make "Exclude cells with no nucleus" remove the WRONG cells — permanently, plausibly, and with an audit row recording it as a legitimate no-nucleus exclusion.

*Two locks in front of re-segmentation:*
- HARD LOCK — a well with committed `acquisition_sessions` has its masks frozen: the button is disabled (`targeting_segmentation.py:203–207`) and the handler refuses outright (`:215–219`).
- DESTRUCTIVE CONFIRM — when `band_results` or `measured_ids` exist, a confirm dialog naming the measured-cell count (`:227–241`).

*Audit row written on every exclude/restore* (`targeting_gating.py:248–253`): `timestamp, cell id, x, y, area_px, action, excl_reason, was_measured, user` → `exclusions_log.csv`.

*Optional live count:* if the presenter wants a real number on the gate, it is `n_excluded = [PLACEHOLDER — presenter to supply]` from the well being shown. Do not draw a number otherwise.

**Layout**

One panel, no letters. Body region y = 1.30 → 6.55 in on the 13.333 × 7.5 in canvas; live width x = 0.55 → 12.78 in. A single 1 px `RULE` hairline at y = 4.42 in splits the body into an upper FUNNEL band and a lower INVALIDATION band. Reading order: left → centre → right across the top, then down-left into the side branch.

*Upper band — the funnel (y 1.45 → 4.30, ~62 % of body area).*

- **Left, x 0.55 → 3.20 in:** four stacked source chips, each 0.46 in tall with 0.14 in gaps, tops at y = 1.62 / 2.22 / 2.82 / 3.42. Each chip is a `PANEL`-filled rectangle, 1 px `RULE` border, 4 px `UI-LAYER` left accent bar, with a `HUMAN`-hued 0.16 in square at its left edge only on the `manual` chip (the one an operator drives directly). Chip text: the reason token in JetBrains Mono LABEL, the plain-English gloss beneath in ANNOTATION. A column head sits above at y = 1.45 in.
- **Converging arrows:** four 2 px solid `INK-2` dataflow arrows with open 30° V-heads, from each chip's right edge to a single point at x = 3.85 in, y = 2.85 in. One ANNOTATION mono payload label rides the middle of the bundle: `mosaic_cells[*]["excluded"] = True`.
- **Centre-left, x 3.85 → 6.05 in, y 2.55 → 3.15 in:** the collector block — an architecture layer-block, `PANEL` fill, 4 px `SOFTWARE` left accent, solid `SOFTWARE` BUILT stripe along its bottom edge. Title `build_recipe.py` in LABEL mono; role line `recipe_from_explore_state — collects the exclude set, reason-blind` in ANNOTATION.
- **Centre, x 6.45 → 8.75 in, y 2.05 → 3.65 in:** THE GATE. The visually heaviest object on the canvas: `PANEL` fill, 2 px `FIX` border (the only 2 px border in the figure), 4 px `SOFTWARE` left accent, solid BUILT stripe. Stacked inside, top to bottom: the module name `analysis_ingest.py` in LABEL mono; the function `build_art_from_merged(recipe)` in LABEL mono; a 1 px `RULE` divider; the single code line `keep = in_present & ~is_excluded` in LABEL mono `INK`; a second `RULE` divider; then two 0.22 in tall row glyphs side by side — the KEPT row (a `RAMAN-532` spectrum sparkline, aspect 4:1) and the DROPPED row (an `EXCLUDED` grey block, 45° hatch, `✕` overlay). Beneath them, ANNOTATION: `every array sliced by keep — ids · spectra · spectra_raw · xs/ys · area · point_spectra · gate_group · round_id · batch_id`.
- **Fix badge** at the gate's top-left, outside the box, offset 0.10 in left / 0.02 in up: 0.26 in `FIX` rounded square with a white `✓`, followed by `GUARD` in ANNOTATION caps.
- **Right, x 9.15 → 12.78 in:** the consumer fan — six chips in two columns × three rows, each 1.72 × 0.62 in, 0.19 in gutters, block tops at y = 2.05 / 2.86 / 3.67. Each is `PANEL` fill, 1 px `RULE`, 4 px `SOFTWARE` accent, solid BUILT stripe — except the ML chip, whose stripe is vertical-hatched `NEUTRAL-3` with `SPECIFIED, NOT BUILT` in ANNOTATION caps at its bottom-right. One 2 px `INK-2` dataflow arrow leaves the gate's right edge, splits into six at x = 9.00 in. The payload label on the shared trunk: `art` (ANNOTATION mono).
- **The struck-out path:** a 2 px `PROBLEM` dashed arrow (`4,3`) arcing from the source column's right edge, *under* the collector and gate, to the consumer trunk, with a 0.20 in `✕` at its midpoint (≈ x 6.5 in, y 4.05 in) and the reason in ANNOTATION `PROBLEM` beneath: `no second path — nothing reads mosaic_cells downstream of the gate`.

*Lower band — the invalidation side branch (y 4.55 → 5.80, ~30 % of body area, x 0.55 → 10.20 in so the locator inset is clear).*

- A left-to-right chain of three objects on one baseline. **(1)** at x 0.55 → 2.55 in, a `PANEL` block, 4 px `UI-LAYER` accent: `targeting_segmentation.py` / `segment_mosaic_iter renumbers every cell i + 1`. **(2)** a 2 px solid `INK` causality arrow with a filled triangular head, verb phrase above in LABEL: `renumbering makes every id-keyed map WRONG, not merely stale`. **(3)** at x 4.55 → 7.55 in, the invalidation block, 4 px `FIX` accent, listing four cleared/re-derived keys in ANNOTATION mono, one per line, each preceded by a small `FIX` `✓`: `labels = None`, `nucleus_cell_status = None`, `sample-points cache invalidated`, `spatial gates re-derived`.
- **Problem badge** above the invalidation block, at x 4.55 in, y 4.55 in: the 0.26 in `PROBLEM` square with a white `!` and, in `PROBLEM` LABEL, `stale nucleus status → excludes the wrong cells, auditably`.
- **Two lock chips**, x 7.95 → 10.20 in, stacked, each 1.05 in tall: `FIX`-filled rounded chips with white text — top `HARD LOCK` + ANNOTATION `committed rounds → "Segment cells" disabled and the handler refuses`; bottom `CONFIRM` + ANNOTATION `measured cells exist → destructive dialog names the count`. A 2 px `INK` causality arrow points left from the chips into object (1), meaning "these stand in front of it".

*Locator inset:* bottom-right, right edge on the right margin, bottom edge at y = 6.45 in, size 2.60 × 0.52 in. 18 segments, six phase groups, active segment filled `SOFTWARE` with a 1 px `INK` outline. Caption `S13 · RE-JOIN`. If F19's master numbering assigns the analysis-ingest join a different stage index, use F19's number — the phase (`RE-JOIN`) is the fixed part.

*Takeaway strip:* full width from y = 6.65 in, 3 px left rule in `FIX` `#0F766E`.

**Color & style application**

- `FIX` `#0F766E` — the gate's 2 px border, the `GUARD` badge, the invalidation-block accent, both lock chips, and the takeaway strip's left rule. It is the figure's dominant semantic colour because the figure is about a guard.
- `PROBLEM` `#C0392B` — only two objects: the struck-out bypass arrow (dashed, `✕`) and the stale-nucleus problem badge. Never a box fill.
- `EXCLUDED` `#98A1AC` + 45° hatch + `✕` — the dropped data row inside the gate, and nothing else. Redundant encoding: hatch + `✕` + position, so it survives greyscale.
- `RAMAN-532` `#17A81A` — one object only: the kept-row spectrum sparkline (motif 4), standing for "a spectrum survives". Its contrast partner is the hatched grey block, not another green mark, so the green/crimson deuteranopia rule is not violated.
- `SOFTWARE` `#46618C` — left accent bars and BUILD-STATUS stripes on the pure/Qt-free modules (`build_recipe.py`, `analysis_ingest.py`) and on the consumer chips; also the active locator segment.
- `UI-LAYER` `#EDD9CE` fill / `#A8623C` stroke — the Qt-bound targeting modules (the four source chips, `targeting_segmentation.py`).
- `HUMAN` `#A8623C` — a single 0.16 in square marking the `manual` chip as the operator-driven source.
- `NEUTRAL-3` `#98A1AC` vertical hatch — the ML chip's NOT BUILT stripe.
- `PANEL` `#F5F7FA` fill, `RULE` `#C7CDD6` hairlines, `INK` `#1F2937` type and causality arrows, `INK-2` `#5B6572` dataflow arrows, annotation and units.
- Motifs reused: architecture layer-block (§6.11) for every module box; spectrum sparkline (§6.4); problem badge (§6.8); fix badge (§6.9); dataflow-vs-causality arrow discipline (§6.7). No gate diamond — there is no branch decision here, the gate is a filter.
- Dark variant: identical geometry, hatch and dash; swap to the dark column values.

**Annotations & callouts**

- Title: `One choke point: excluding a cell removes it from every downstream number`
- Section tag (right, ANNOTATION caps): `ENGINEERING` · Figure ID: `F87`
- Left column head: `Four ways a cell leaves` (LABEL)
- Source chips (mono token + gloss): `manual` / `operator click-exclude` · `region` / `inside an exclude polygon` · `outside_include` / `outside every include polygon` · `no_nucleus` / `"Exclude cells with no nucleus"`
- Arrow-bundle payload: `mosaic_cells[*]["excluded"] = True`
- Collector block: `build_recipe.py` / `recipe_from_explore_state — collects the exclude set, reason-blind` · stripe caption `BUILT`
- Below the collector, ANNOTATION: `the exclude set is in BuildRecipe.signature() — toggling one exclusion invalidates the cached art`
- Gate block: `analysis_ingest.py` / `build_art_from_merged(recipe)` / `keep = in_present & ~is_excluded`
- Gate row glyphs: `kept` (sparkline) · `dropped, counted as n_excluded` (hatch + ✕)
- Gate footer: `every array sliced by keep — ids · spectra · spectra_raw · xs/ys · area · point_spectra · gate_group · round_id · batch_id`
- Gate second footer: `RamanDataset.validate_or_raise("analysis_ingest") — a misaligned dataset refuses to build`
- Badge: `✓ GUARD`
- Consumer trunk payload: `art`
- Consumer chips: `Explore dot plot (area × FL)` · `Group Stats permutation test` · `Ask tab group comparisons` · `Results PCA / t-SNE / KMeans` · `Spectral heatmap` · `ML dataset` (+ `SPECIFIED, NOT BUILT`)
- Struck-out path: `no second path — nothing reads mosaic_cells downstream of the gate`
- Side-branch head: `And when the cells are renumbered`
- Chain: `targeting_segmentation.py` / `segment_mosaic_iter renumbers every cell i + 1` → causality label `renumbering makes every id-keyed map WRONG, not merely stale` → `_apply_segmentation_result clears:` `✓ labels = None` `✓ nucleus_cell_status = None` `✓ sample-points cache invalidated` `✓ spatial gates re-derived`
- Problem badge: `! stale nucleus status → excludes the wrong cells, auditably`
- Lock chips: `HARD LOCK` / `committed rounds → "Segment cells" disabled and the handler refuses` · `CONFIRM` / `measured cells exist → destructive dialog names the count`
- Footnote, ANNOTATION `INK-2`, bottom-left of the side branch: `every exclude/restore writes one audit row to exclusions_log.csv (id, x, y, area, reason, was_measured, user)`
- Locator caption: `S13 · RE-JOIN`
- Takeaway strip: `Exclusion is applied once, at build_art_from_merged — no viewer, statistic or model can re-admit a removed cell.`

**Deliberately omitted**

- The `cells`-mode recipe branch (BF+FL dot plot, which excludes before the geometry digest at `build_recipe.py:266`) — a second, equivalent path that would double the funnel for no new claim.
- `plan_gated_targets`' pre-acquisition drop of excluded cells from the exported point list (`targeting_export.py:168`) — a different, upstream gate; showing it invites "so there are two after all".
- The FL-round scoping and `n_gate_out_of_round` counter — a separate correctness story (F-series statistics), not exclusion.
- Every other recipe field and output key not needed for the takeaway (`background_on`, `round_view`, `experiment_id`, `well_id`).
- Napari/Qt UI chrome for the exclude click — the figure is about where data leaves, not about the panel.

**Data / assets needed**

None — fully schematic; every label is a module name, function name, state key or literal source line already verified in the repo at the paths cited above. Optional only: a real `n_excluded` value from the well the presenter is discussing, otherwise the gate carries no number. No micrograph, no export, no screenshot required.

**Prompt for a graphics AI**

Draw a flat, 2D schematic on a 13.333 × 7.5 in white canvas, Inter type, machine strings in JetBrains Mono, no shadows or gradients. Top-left title "One choke point: excluding a cell removes it from every downstream number". Upper two-thirds: a left-to-right funnel. On the left, four stacked light-grey (#F5F7FA) boxes with a 4 px #A8623C-tinted left bar, labelled `manual`, `region`, `outside_include`, `no_nucleus`, under the head "Four ways a cell leaves". Four thin #5B6572 arrows converge into one box labelled `build_recipe.py / recipe_from_explore_state`, then into a larger central box with a 2 px teal #0F766E border containing `analysis_ingest.py`, `build_art_from_merged(recipe)`, the code line `keep = in_present & ~is_excluded`, and two small row glyphs: a green #17A81A zigzag sparkline labelled "kept" and a grey 45°-hatched block with a ✕ labelled "dropped, counted as n_excluded". From its right edge one arrow labelled `art` splits into six small boxes: Explore dot plot, Group Stats, Ask tab, Results PCA/t-SNE, Heatmap, ML dataset. A dashed crimson #C0392B arrow with a ✕ arcs beneath the gate, labelled "no second path". Below a hairline: `segment_mosaic_iter renumbers every cell i + 1` → a teal-accented box listing `labels = None`, `nucleus_cell_status = None`, cache invalidated, gates re-derived; plus two teal chips HARD LOCK and CONFIRM. Bottom strip, teal left rule: "Exclusion is applied once, at build_art_from_merged — no viewer, statistic or model can re-admit a removed cell."

---

> **REVISION: MERGE→F78** — Provenance stamped three ways. Critic 2 is right that 'complete by construction' overclaims: the merged figure must draw the absent software-environment stamp and lockfile as an explicit hole. G15 survives separately as the real archived instance.

### F88 — Is this plot current? The content-derived staleness fingerprint

**Section:** Engineering · **Priority:** supporting · **Type:** before/after comparison: old fingerprint string vs new canonical payload, with the five previously-omitted inputs called out

**Why this figure exists**
Every analysis GUI has to answer "is what I am looking at still made from what I think it is made from?", and this one used to answer it with a per-session generation counter: `f"{band_results_token}|bg={int(bg_on)}|rv={round_view}"`. That string is blind to five inputs that visibly change the plotted result — the excluded-cell set, the preprocessing config, the per-cell fluorescence values, the segmentation mask/geometry, and `um_per_px`. Nothing was wrong on screen *today* because unrelated event paths happened to force a rebuild, but the moment a result is persisted and reloaded (the plan behind the whole plate/well architecture), that key would hand back a stale scientific figure — one still containing a cell the operator excluded, or built under the previous crop window. Without this slide, the audience hears "we added a hash" and files it as plumbing; with it, they see a named failure mode, an enumerable list of exactly what was missing, and a test suite that proves each field is load-bearing.

**The one takeaway**
*Every input that can change the figure is now inside one content-derived hash — exclusions, preprocessing, FL values, geometry and calibration were all invisible to the old generation counter.*

> **Correction to the brief's supplied takeaway (verified):** `round_view` and the background-subtraction flag were **already** carried by the old token (`|bg=…|rv=…`, deleted code recovered from commit `3a418c9`). Round scope must not be listed among the omissions. The verified omission set is exactly five: excluded ids, preprocessing config, per-cell FL values, geometry + labels mask, `um_per_px` (`RESEARCH_NOTEBOOK.md:220-222`).

**What it must show**

*Verified literals — panel A (the old scheme)*
- Old band fingerprint, exactly as deleted: `f"{st.get('band_results_token')}|bg={int(_bg_on)}|rv={self._round_view_token(st)}"` — recovered from `git show 3a418c9 -- src/raman/app/explore_window.py`, and quoted in `docs/superpowers/specs/2026-07-20-canonical-staleness-signature-design.md:13-18`.
- What `band_results_token` actually is: `f"bandresults:live:{gen}:{res.spectra.shape[0]}"`, a **monotonic per-session generation counter** (`src/raman/targeting/targeting_acquisition.py:1981-1984`); the reload variant is `bandresults:external:{name}:{mtime}:{n_rows}` (`src/raman/targeting/targeting_session.py:556-557`). Not stable across a restart, therefore unusable as a persistent key.
- One illustrative instance, marked as shape-only, not a measurement: `bandresults:live:3:2044|bg=0|rv=all`. Label it `illustrative instance — shape only`.
- Second scheme, one line: cells-mode (BF+FL) used a *different* fingerprint entirely — `cells_content_token()` (`src/raman/imaging/fl_channels.py:185`). Two incompatible `built_from` schemes.

*Verified content — panel B (the five omissions), with the consequence of each*
| Missing input | New payload key | Consequence if a cache had served the stale art |
|---|---|---|
| Excluded-cell set | `excluded` | An operator-excluded cell stays in the plot and in every statistic |
| Preprocessing config (arPLS baseline, L2, despike, **crop enable + range**) | `preprocess` | Old baseline/normalisation, and a crop change moves both the axis and the matrix |
| Per-cell FL values | `fl` | `art["fl"]` is joined from `mosaic_cells`, not from `band_results`; "Compute per-cell readouts" changes the values with no token move |
| Geometry + segmentation mask | `labels`, `geometry` | An outline edit that *reshapes* a still-present cell leaves pre-edit centroids and areas on screen |
| `um_per_px` | `um_per_px` | `area = area_px · um_per_px²` and the area axis label flips; a landmark re-fit silently rescales every area |

(Sources for the table: `docs/superpowers/specs/2026-07-20-canonical-staleness-signature-design.md:58-74`; `RESEARCH_NOTEBOOK.md:220-222, 240-248`; `src/raman/analysis/build_recipe.py:115-140`.)

*Verified literals — panel C (the new scheme)*
- Signature form: `f"{mode}:{hashlib.sha256(blob).hexdigest()}"` with `blob = json.dumps(payload, sort_keys=True, separators=(",",":"))`, `mode ∈ {band, cells}` (`src/raman/analysis/build_recipe.py:109-144`).
- **Band payload = 15 keys**, printed verbatim: `mode` · `band_content` · `labels` · `excluded` · `preprocess` · `background_on` · `round_view` · `round_of_cell` · `committed` · `fl` · `um_per_px` · `fl_round` · `sessions` · `experiment_id` · `well_id` (`build_recipe.py:115-132`).
- **Cells payload = 5 keys**: `mode` · `geometry` · `fl` · `um_per_px` · `excluded` (`build_recipe.py:134-140`).
- `band_content` is itself a 64-char sha256 over spectra + wavenumbers + cell_ids + gate groups + every per-point sub-spectrum + planned per-point XY + round provenance (`src/raman/session/pointlist_results.py:338-366`).
- Canonicalisation rules worth one line each: `um_per_px` rounded to **6 decimals** (`build_recipe.py:127,138`); NaN FL written as the literal string `'nan'` so `NaN != NaN` cannot break determinism (`build_recipe.py:41`); FL keyed by the **stable channel cid, never the display name** (`build_recipe.py:31-34`).
- Rendered signature: write `band:<64-hex sha256>` — **do not fabricate a hash digest**.

*Verified guarantees — bottom strip (2 lines maximum)*
- Tests: **12** single-field band mutations each move the signature; **5** cells mutations each move it; an `fl_by_id` reorder and a display-only channel-name map do **not** (`src/raman/analysis/test_build_recipe.py:36-51, 54-59, 84-92, 190-195`). File total: 18 test functions / 33 parametrised cases.
- Purity guard: `build_art_from_merged(recipe)` takes **exactly one parameter** and may read no module-global data outside the allowlist `{np, _STORE_DTYPE, _fl_gate_applies}` — enforced statically by symtable, recursing into genexpr/lambda child scopes (`src/raman/analysis/test_build_recipe_purity.py:15,42-57`; `src/raman/analysis/analysis_ingest.py:41-47`). A new input therefore *cannot* bypass the fingerprint.
- Honest status line (one ANNOTATION line, required): `Fingerprint only — the persistent art cache it was built for is deferred` (`RESEARCH_NOTEBOOK.md:225`, "no caching is built yet"; deferral in `docs/superpowers/specs/2026-07-20-m4-swap-cost-measurement-and-rescope.md`).

*Unverified / must be supplied*
- Locator stage index `S17 · RE-JOIN` — **[PLACEHOLDER — presenter to confirm against F19's final S1–S18 rail]**.
- Any rendered 64-hex digest — **[PLACEHOLDER — presenter to supply]** from a real run, or leave the angle-bracket form.

**Layout**
Canvas 13.333 × 7.5 in. TITLE band top-left: "Is this plot current? The content-derived staleness fingerprint"; `F88` in ANNOTATION mono top-right above the right-aligned section tag `ENGINEERING`, both `INK-2`. Body occupies y = 1.30 → 6.55 in.

Three panels on a **4 + 4 + 4** column split, reading strictly left → right, each `PANEL` fill with a 1 px `RULE` border and 0.18 in inner padding, 0.30 in gutters.

- **Panel A** (x 0.55 → 4.16 in, y 1.30 → 5.55 in) — heading `BEFORE — a generation counter`. Top-left inside it, the PROBLEM badge (0.26 in crimson rounded square, white `!`) with the one-line indictment. Beneath: the deleted format string in JetBrains Mono at LABEL size, wrapped over two lines, inside a hairline-ruled code well; below it the illustrative instance in mono ANNOTATION, `INK-2`. Three short leader lines drop from the string's three terms to three ANNOTATION notes: `generation counter — not a content hash`, `carried`, `carried`. Bottom of the panel, one ANNOTATION line about the second, incompatible cells-mode scheme. ≈28 % of body width.
- **Panel B** (x 4.46 → 8.07 in, same y) — heading `THE FIVE INPUTS IT NEVER SAW` in LABEL caps. Five stacked rows, each 0.62 in tall, separated by 1 px `RULE` hairlines: a crimson `✕` glyph flush left (0.22 in column), the input name in mono LABEL, its one-clause consequence in ANNOTATION `INK-2` on the second line, and flush right a 0.62 × 0.24 in `FIX` chip containing `✓ HASHED`. Row order top→bottom: `excluded` · `preprocess` · `fl` · `labels + geometry` · `um_per_px`. ≈28 %.
- **Panel C** (x 8.37 → 12.78 in, same y) — heading `AFTER — one canonical payload`, with a 4 px `SOFTWARE` left accent bar on the heading to mark the module as pure/Qt-free. First the signature form in mono LABEL over two lines. Then the 15 band keys as a two-column mono list (8 left, 7 right), LABEL size, 0.24 in row pitch: the five formerly-missing keys set in `FIX` teal weight 500, the other ten in `INK-2` weight 400. Below a hairline, `cells payload (5)` and its five keys on one wrapped line. Bottom: the rendered result `band:<64-hex sha256>` in mono LABEL, `INK`. ≈34 %.

Two **causality arrows** (2 px `INK`, solid filled triangular heads) run from panel B's right edge into panel C's key list — one from the `✕`/chip column, one from the row block — so the middle panel visibly resolves rightward; a matching 2 px `PROBLEM` dashed arrow with a midpoint `✕` runs from panel B's left edge back toward panel A. No other connectors.

**Bottom strip** (full width, x 0.55 → 9.95 in, y 5.72 → 6.35 in): two ANNOTATION lines in `INK-2`, each preceded by a 0.18 in `FIX` tick — line 1 the test guarantee, line 2 the purity guard; then a third, dimmer ANNOTATION line at y ≈ 6.35 in with the honest status note. **Locator inset** bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge y = 6.45 in: standard 18-segment rail, active run in `SOFTWARE`, caption `S17 · RE-JOIN`. **Takeaway strip** from y = 6.65 in, height 0.45 in: 3 px left rule in `FIX` `#0F766E`, takeaway sentence in HEAD 20 pt/600 `INK`.

No plot axes in this figure — it is a specification/table graphic, so no ranges or ticks apply.

**Color & style application**
- `PAPER` `#FFFFFF` canvas, `PANEL` `#F5F7FA` panel fills, `RULE` `#C7CDD6` hairlines and row separators.
- `INK` `#1F2937` — title, panel headings, the literal code strings, the final signature line, causality arrows. `INK-2` `#5B6572` — annotations, units-free notes, the ten already-covered payload keys, the section tag, the illustrative instance.
- `PROBLEM` `#C0392B` — the single problem badge, the five `✕` glyphs, and the one dashed struck-out arrow. Confined to badge + struck-out path exactly as §2.5 requires; it never fills a same-shape sibling of a green object (no green appears in this figure at all, so the deuteranopia green/crimson pair is structurally avoided).
- `FIX` `#0F766E` — the five `✓ HASHED` chips, the two bottom-strip ticks, the five newly-covered key names, and the takeaway rule. Only ever a filled chip with a ✓ and a word, or a 3 px rule — no unlabelled teal area fill, so it cannot be confused with `NUCLEUS` cyan (which does not appear here).
- `SOFTWARE` `#46618C` — the 4 px accent bar on panel C's heading (pure, Qt-free module) and the active locator segments. `NEUTRAL-1` `#DDE1E7` — inactive locator segments.
- Redundant encoding throughout: crimson always carries a `✕`; teal always carries a `✓` and a word; the two states also occupy fixed left/right positions in every row. Greyscale-safe — crimson L*≈46 vs teal L*≈43 are separated by glyph and position, never by hue alone.
- Motifs reused: problem badge (§6.8), fix badge/chip (§6.9), causality vs struck-out arrows (§6.7), architecture accent bar (§6.11, heading only), locator inset (§5). No cell, laser-spot, spectrum or coverslip motifs — none of them are the subject.
- Type: Inter for prose, **JetBrains Mono** for every literal — the format strings, the payload keys, `band:<64-hex sha256>`, and all module basenames. Nothing below 13 pt.

**Annotations & callouts**
- Title: `Is this plot current? The content-derived staleness fingerprint`
- Panel A heading: `BEFORE — a generation counter`
- Problem badge: `! Blind to five inputs that change the figure`
- Code well (mono, two lines): `f"{band_results_token}|bg={int(bg_on)}|rv={round_view}"`
- Under it (mono ANNOTATION): `bandresults:live:3:2044|bg=0|rv=all` — then, plain ANNOTATION: `illustrative instance — shape only`
- Three leader notes: `per-session generation counter — not a content hash` · `carried` · `carried`
- Panel A footer: `Cells mode used a second, incompatible scheme — cells_content_token (fl_channels.py:185)`
- Panel B heading: `THE FIVE INPUTS IT NEVER SAW`
- Row 1: `excluded` / `an excluded cell stays in the plot and in every statistic`
- Row 2: `preprocess` / `old baseline, normalisation and crop window — crop moves the axis and the matrix`
- Row 3: `fl` / `FL values are joined from mosaic_cells; "Compute per-cell readouts" moved them silently`
- Row 4: `labels + geometry` / `an outline edit that reshapes a cell leaves pre-edit centroids and areas`
- Row 5: `um_per_px` / `area = area_px · um_per_px² — a landmark re-fit rescales every area`
- Every row's right chip: `✓ HASHED`
- Panel C heading: `AFTER — one canonical payload`
- Mono, two lines: `signature = f"{mode}:{sha256(blob)}"` and `blob = json.dumps(payload, sort_keys=True, separators=(",",":"))`
- Sub-label: `band payload — 15 keys` then the 15 mono keys; `cells payload — 5 keys` then the 5 mono keys
- Panel C footer: `um_per_px rounded to 6 dp · NaN FL → the literal 'nan' · FL keyed by channel cid, never display name`
- Result line: `band:<64-hex sha256>`
- Bottom strip line 1: `✓ Tests: 12 single-field band mutations move it, 5 cells mutations move it — an FL reorder and a display-name rename do not (test_build_recipe.py)`
- Bottom strip line 2: `✓ Purity guard: build_art_from_merged(recipe) takes one parameter and reads no data global — a new input cannot bypass the hash (test_build_recipe_purity.py)`
- Status line: `Fingerprint only — the persistent result cache it was built for is deferred`
- Locator caption: `S17 · RE-JOIN` — **[PLACEHOLDER — presenter to confirm against F19]**
- Takeaway: `Every input that can change the figure is now inside one content-derived hash — exclusions, preprocessing, FL values, geometry and calibration were all invisible to the old counter.`

**Deliberately omitted**
- The `id(labels)` obmalloc memo hazard and its strong-ref fix — a real finding, but it is the adversarial-review figure's story, not this one's.
- The memoisation mechanics (band hash keyed on the generation counter, labels hash on object identity) — a performance argument that would double the panel-C text.
- The 36.3 s measured well-swap cost and its 13.2 s / 23.1 s split — belongs to the swap-cost figure; quoting it here invites a caching claim this figure must not make.
- The full `BuildRecipe` dataclass field list (22 fields) — the payload keys are the point; the constructor is not.
- A rendered example digest — fabricating 64 hex characters would be an invented value for no gain.

**Data / assets needed**
None — fully schematic; every literal above was read out of the repo read-only and is reproduced verbatim. Verification sources: `src/raman/analysis/build_recipe.py:31-44, 109-144, 194-228, 231-271`; `src/raman/analysis/test_build_recipe.py:36-51, 54-59, 84-92, 190-219`; `src/raman/analysis/test_build_recipe_purity.py:15, 42-57`; `src/raman/analysis/analysis_ingest.py:41-47`; `src/raman/session/pointlist_results.py:338-366`; `src/raman/app/explore_window.py:1390-1391, 1522-1525, 1635, 1856-1858, 1870-1872`; `src/raman/targeting/targeting_acquisition.py:1981-1984`; `src/raman/targeting/targeting_session.py:556-557`; `src/raman/imaging/fl_channels.py:185`; `docs/superpowers/specs/2026-07-20-canonical-staleness-signature-design.md:6-74`; `RESEARCH_NOTEBOOK.md:215-248`. The pre-change string was recovered from `git show 3a418c9`. The presenter supplies only the confirmed locator index and, optionally, a real signature digest.

**Prompt for a graphics AI**
Draw a flat 16:9 specification plate, 13.333 × 7.5 in, white `#FFFFFF`, Inter type with JetBrains Mono for all code literals, nothing under 13 pt, no shadows or gradients. Title top-left: "Is this plot current? The content-derived staleness fingerprint"; "F88" and "ENGINEERING" top-right in grey `#5B6572`. Three equal panels filled `#F5F7FA` with 1 px `#C7CDD6` borders. Left, "BEFORE — a generation counter": a crimson `#C0392B` rounded badge with a white "!" reading "Blind to five inputs that change the figure", then the mono string `f"{band_results_token}|bg={int(bg_on)}|rv={round_view}"` with three grey leader notes — "per-session generation counter — not a content hash", "carried", "carried". Middle, "THE FIVE INPUTS IT NEVER SAW": five hairline-separated rows, each a crimson `✕`, a mono key — `excluded`, `preprocess`, `fl`, `labels + geometry`, `um_per_px` — a grey one-line consequence, and a teal `#0F766E` chip reading "✓ HASHED". Right, "AFTER — one canonical payload": mono `signature = f"{mode}:{sha256(blob)}"`, then fifteen payload keys in two columns (the five above in teal, the rest in `#5B6572`), ending `band:<64-hex sha256>`. Two solid `#1F2937` arrows point middle→right; one dashed crimson arrow with a midpoint `✕` points middle→left. Bottom: two teal-ticked annotation lines, an 18-segment grey/`#46618C` locator rail captioned "S17 · RE-JOIN", and a takeaway strip with a 3 px `#0F766E` left rule.

---

> **REVISION: BACKUP** — Critic 3 is right that F89 carries two unrelated metrics. Keep the measured layering claim on the surviving figure; 7,279 to 796 lines is engineering trivia to a thesis committee.

> **COMPLEXITY FIX** — Two unrelated metrics on one canvas: a function-length ratchet over 63 steps beside a package-layering audit.
>
> *Fix:* Keep only the layering panel (20 package edges, 15 downward, 5 lazy function-scope inversions), absorbing F72's measured 63 import edges. Ratchet chart to backup. One figure, one claim.

### F89 — Structural health as a ratchet: 7,279 → 796 lines, and four honest back-edges

> **CORRECTION — the on-slide title must read "five honest back-edges."** Re-measured read-only on the
> current working tree (2026-07-21) the import graph has **five** inverting package edges carrying **38**
> imports, not four/35. The brief's list missed `session → imaging` (2 imports) and under-counted
> `session → analysis` (2, not 1). Measurement script: `…/scratchpad/figures/_f89_measure2.py`
> (`mode="stmt", include_tests=False` reproduces the brief's 15 downward weights exactly).

**Section:** Engineering · **Priority:** deep · **Type:** descending staircase step plot of the function-length ceiling, beside a layered node-link import graph with downward edges neutral and the inverting edges highlighted

---

**Why this figure exists**

An instrument-software audience listening to a biology talk has one silent question about the codebase: *is this a real system or a pile of scripts that happened to produce a figure?* This slide answers it with two measurements neither of which the presenter controls at talk time — a CI test that fails the build if the longest function grows, and an AST-derived import graph of the actual package tree. It is the only place in the deck where the refactor's headline number (7,279 → 796 lines) is shown to be *enforced* rather than asserted, and where the layering claim is put on a scale instead of drawn as an idealised block diagram. Without it, the Engineering section is a set of claims about discipline with no artifact behind any of them, and the first sceptical question ("how do you know it stays decomposed?") has to be answered from memory. The honesty content is the persuasive content: four documented ceiling *increases*, one incident where the guard was accidentally left loose, and five admitted upward imports beat a clean story nobody believes.

**The one takeaway**

*The ceiling is a CI test, not a promise — it cut the longest function 9.1× over 63 recorded steps, and the layering it protects is measured, not aspirational: 15 of 20 package edges run downward, and all 5 inversions are lazy function-scope imports, 31 of 38 of them into a single module.*

**What it must show**

Panel A — the ratchet. All values from the `MAX_FN_LINES` comment block, `src/test_codebase_metrics.py:17–202` (verified 2026-07-21):

- The guard itself: `test_longest_function_does_not_grow` (`src/test_codebase_metrics.py:266–270`) asserts the AST span `end_lineno − lineno + 1` of every `def`/`async def` under `src/raman/**` is ≤ `MAX_FN_LINES`. **(Brief said lines 237–264; the guard is at 266–270 and `_longest_fn` at 243–263.)**
- Start **7,279 lines** — `targeting_window.open()` (`:107`). End **796 lines** — `napari_explorer.main()` (`:17`). Ratio **9.1×**.
- **63 recorded steps**, plotted as the length of *whichever function was longest* at each increment. Full sequence in "Data / assets needed" — plot exactly that, do not smooth or resample.
- **FOUR deliberate increases, not three.** The brief missed one. Verified, in chronological order:
  `7,191 → 7,197` **(+6)** capture-offscreen guards at 3 dialog sites (`:108–110`) · `5,330 → 5,335` **(+5)** session-scratch commit, a leak bugfix (`:138–140`) · `926 → 929` **(+3)** store-float32 correctness fix, `_precompute_embeddings` widened to float64 (`:45–47`) · `793 → 796` **(+3)** Experiment-tab wiring, 2026-07-20 (`:17`, justified in `RESEARCH_NOTEBOOK.md:315–323`).
- **The false-security incident** (`:101–106`): the ceiling value was left at **6,946** from increment B2.5 through B2.12 while the true length fell to 5,566 — green the whole time, but up to **1,380 lines** looser than those commits claimed.
- **One measurement-hardening step** (`:40–44`): `929 → 927` is not code moving, it is the measure changing from a regex/indent heuristic to an AST span, after the heuristic read `ask_panel._build`'s true 207-line span as ~10 because a docstring line sat at the `def` column.
- The ceiling **changes hands three times** between `targeting_window.open()` and `napari_explorer.main()`; it only falls when the current longest shrinks.
- Current state, measured today by AST over `src/raman/**`: `napari_explorer.py:main` **796** · `targeting_window.py:open` **742** · `explore_window.py:open` **575**.

Panel B — the measured import graph (`src/raman`, non-test modules, all import statements including function-scope; 2026-07-21):

- Written contract, so the inversions are measured against something: `app → targeting/analysis → imaging → session → core` (`docs/CODEBASE_HEALTH.md:20–23`).
- **15 non-inverting edges, 301 imports** — 14 downward plus one lateral inside the `targeting`/`analysis` tier:
  `targeting→core 79` · `targeting→imaging 63` · `analysis→core 42` · `app→analysis 24` · `targeting→session 18` · `app→session 11` · `analysis→imaging 10` · `app→core 10` · `app→imaging 9` · `analysis→session 8` · `targeting→analysis 8 (lateral; analysis→targeting is 0)` · `imaging→core 7` · `session→core 6` · `app→targeting 3` · `imaging→session 3`.
- **5 inverting edges, 38 imports:** `targeting→app 26` · `analysis→app 7` · `session→analysis 2` · `session→imaging 2` · `core→imaging 1`. That is **11% of 339 cross-package imports**.
- **31 of the 38 are one module — `app/dialogs.py`** (24 from `targeting`, 7 from `analysis`, every one of the latter in `perplexity_animation_panel.py`). Names the fix without claiming it: the shared popup module sits one layer too high.
- **All 38 inverting imports are function-scope (lazy); zero top-level upward imports** — measured, so there is no import cycle at module load. Confirms `docs/CODEBASE_HEALTH.md:20–28` ("no top-level import cycle and no top-level upward edge; the residual upward references … are all lazy, function-scope imports").
- Per-package size for the block sublabels (modules · Qt-bound modules · LOC): `app` 14 · 12 · 7,448 | `targeting` 19 · 8 · 12,698 | `analysis` 40 · 14 · 13,033 | `imaging` 24 · 0 · 6,509 | `session` 10 · 0 · 2,940 | `core` 17 · 3 · 2,501. Total 124 modules / 45,129 LOC.

**Layout**

Standard 13.333 × 7.5 in canvas. TITLE band 0.45–1.20 in with `F89` and `ENGINEERING` right-aligned. BODY 1.30–6.55 in. Two panels, 7+5 split: **Panel A** x = 0.55–7.50 in (≈57 % of live width), **Panel B** x = 7.80–12.78 in (≈41 %). Reading order A → B.

*Panel A (step plot).* Plot area inset 0.18 in inside the panel; ~5.9 in wide × 4.6 in tall.
- **x** — `Recorded ratchet step (chronological, n = 63)`. Category/ordinal axis, index 1…64, no tick labels except `1` and `64` (the steps are not evenly spaced in time; say so in the axis note). No gridlines on x.
- **y** — `Longest function in src/raman (lines)`, linear, 0 → 8,000. Ticks at `0 · 2,000 · 4,000 · 6,000 · 8,000` only. No top or right spine. Four horizontal gridlines maximum, `RULE` hairline.
- The staircase is drawn step-post (horizontal then vertical), 2 px.
- Three thin vertical hairlines mark the ceiling changing hands (after step 40, after step 43, after step 52 in the supplied sequence), each with a mono ANNOTATION label naming the owning function.
- A dashed `INK-2` horizontal reference at y = 796 labelled at the right.
- The `6,946` incident is a dashed `PROBLEM` horizontal segment above the staircase spanning steps 7–15, with a problem badge at its left end.
- The four increases are small open squares on the staircase with `+6 / +5 / +3 / +3` leader labels; because each is < 0.1 % of the axis range they are legible only as markers — state that in the axis note rather than exaggerating the step height.

*Panel B (layered node-link).* Five tier rows, top to bottom, each row 0.62 in tall with 0.30 in vertical gaps; the panel ends at y = 5.93 in so the locator inset clears it.
- Row 1 `app` (one block, full row width). Row 2 `targeting` | `analysis` (two blocks side by side, 0.22 in apart). Row 3 `imaging`. Row 4 `session`. Row 5 `core`.
- Downward and lateral edges are straight lines drawn on the **left two-thirds** of the panel, stroke width mapped linearly from the count (3 → 1 px, 79 → 6 px), arrowheads at the lower end.
- All five inverting edges are drawn as dashed curves in the **right third**, bowing outward, arrowheads pointing up, so they read as a separate bundle at a glance.
- Direct count labels on the five heaviest downward edges (79, 63, 42, 24, 18) and on **all five** back-edges (26, 7, 2, 2, 1). One ANNOTATION line covers the rest: `10 further downward edges, 3–11 imports each`.
- Contract line sits above row 1 in ANNOTATION; the two back-edge findings sit as a two-line ANNOTATION block bottom-right of the panel.

*LOCATOR INSET* bottom-right, 2.60 × 0.52 in, all 18 segments filled (this figure is about the code that spans every stage), caption `S01–S18 · ALL PHASES`. If the deck's S-map says otherwise, substitute `[PLACEHOLDER — presenter to supply]`.

*TAKEAWAY strip* from y = 6.65 in, 3 px `SOFTWARE` left rule.

**Color & style application**

- Staircase line, axis, endpoint numbers: `INK` `#1F2937` — the measured series (solid line, per the `MEASURED` convention).
- Increase markers: `INK` **open** squares (fill state carries "deliberate raise", not colour); leader labels `INK-2` `#5B6572`.
- Stuck-ceiling incident, its badge, and all five inverting edges: `PROBLEM` `#C0392B`, dashed `4,3`. This is the only saturated hue in the figure, and it appears only on things the project is admitting.
- Guard chip beside the panel-A subhead: `FIX` badge (§6.9) — filled `#0F766E` rounded chip, white `✓`, word `GUARD`.
- Downward + lateral edges: `NEUTRAL-3` `#98A1AC`, solid.
- Layer blocks: §6.11 architecture layer-block motif — `PANEL` `#F5F7FA` fill, 1 px `RULE` `#C7CDD6` border, 4 px left accent bar **split by the measured Qt-bound module fraction**: `UI-LAYER` `#EDD9CE` for the Qt-bound share on top, `SOFTWARE` `#46618C` for the Qt-free share below (so `imaging` and `session` are wholly blue and `app` is almost wholly warm). Solid `SOFTWARE` BUILD-STATUS stripe, `BUILT` in ANNOTATION caps at each block's bottom-right.
- Type: Inter throughout; JetBrains Mono for every module, package and function name (`napari_explorer.main`, `app/dialogs.py`, `test_codebase_metrics.py`).
- No `RAMAN-532`, `FL1`, `FL2`, `CELL-EDGE`, `NUCLEUS`, `SIG`, `EQUIV` anywhere — this figure carries no physical or statistical register.
- Dark variant: swap base tokens per §2.1 and `PROBLEM → #E8695B`, `SOFTWARE → #7C9BC9`, `UI-LAYER → #3A2A22`/`#D08A62` stroke, `NEUTRAL-3 → #6E7883`, `FIX → #31A79D`.

**Annotations & callouts**

- Title: `Structural health as a ratchet: 7,279 → 796 lines, and five honest back-edges`
- Panel head A: `A  CI-enforced ceiling on the longest function`
- Panel A subhead (mono, ANNOTATION): `test_longest_function_does_not_grow · src/test_codebase_metrics.py:266` + `✓ GUARD` chip
- Axis titles: `Longest function in src/raman (lines)` · `Recorded ratchet step (chronological, n = 63)`
- Axis note: `Steps are ordinal, not evenly spaced in time. AST span = end_lineno − lineno + 1.`
- Start callout: `7,279  targeting_window.open()`
- End callout: `796  napari_explorer.main()` / second line `9.1× smaller · MAX_FN_LINES = 796`
- Handoff labels: `open() owns the ceiling` · `main()` · `open()` · `main()`
- Raise labels: `+6 capture-offscreen dialog guards` · `+5 session-scratch leak fix` · `+3 float32 → float64 embedding fix` · `+3 Experiment-tab wiring`
- Raise summary: `4 deliberate increases — each justified in the guard's own comment`
- Problem badge: `!` + `Ceiling left at 6,946 for 8 increments — green, but up to 1,380 lines looser than the commits claimed`
- Measure note: `Measure hardened here: regex/indent → AST span (the heuristic read ask_panel._build's 207 lines as ~10)`
- Panel head B: `B  Measured package import graph — src/raman, 2026-07-21`
- Contract line: `Intended order: app → targeting/analysis → imaging → session → core  (docs/CODEBASE_HEALTH.md:20–23)`
- Block labels: `app`, `targeting`, `analysis`, `imaging`, `session`, `core`; sublabels e.g. `14 modules · 12 Qt-bound · 7,448 LOC`
- Unlabelled-edge note: `10 further downward edges, 3–11 imports each`
- Back-edge callouts: `5 inverting edges · 38 imports · 11 % of 339 cross-package imports` / `31 of 38 are one module: app/dialogs.py` / `All 38 are function-scope (lazy) — zero top-level upward imports, so no import cycle at load`
- Takeaway strip: `Enforced, not claimed: 7,279 → 796 lines over 63 recorded steps, and 15 of 20 package edges run downward.`

**Deliberately omitted**

- `MAX_SUBSCRIPTS = 424`, the second ceiling in the same file — a different metric, would split the takeaway.
- Test modules and `__init__.py` from the import graph — tests import upward freely and would triple the back-edge count without meaning.
- Per-module nodes inside each package — 124 nodes is a hairball; the claim is about package layering.
- Commit hashes, increment IDs (B2.7, E13-B, D5) and dates inside the plot area — deck-footer material, and §7 bans timestamps inside the graphic.
- A width legend for the edge weights — every edge that carries the argument is directly labelled with its integer count.

**Data / assets needed**

Nothing outside the repo; the figure is a plot of two read-only measurements. The presenter must:

1. **Panel A series** — plot exactly this, in order (`src/test_codebase_metrics.py:17–202`):
   `7279, 7220, 7191, 7197, 7140, 6968, 6946, 6940, 6828, 6584, 6388, 5991, 5915, 5639, 5566, 5563, 5472, 5330, 5335, 5283, 5019, 4901, 4842, 4781, 4704, 4632, 4518, 4447, 4338, 4313, 4295, 4263, 4241, 4169, 4027, 3990, 3929, 3727, 3693, 3598,` **[owner → `main()`]** `3294, 3256, 1852,` **[owner → `open()`]** `1631, 1563, 1480, 1365, 1282, 1254, 1229, 1198, 1154,` **[owner → `main()`]** `1143, 1125, 1122, 1106, 1091, 1007, 926, 929, 927, 827, 793, 796`.
   (64 points / 63 steps. Increments B2.37–B2.46 are not itemised in the comment — draw the 3,598 → 3,294 link as a dotted connector.)
2. **Panel B graph** — re-run `…/scratchpad/figures/_f89_measure2.py` (`mode="stmt"`, `include_tests=False`) against `src/raman` immediately before export. **The repo is under active edit; both panels' numbers drift.** Re-check `MAX_FN_LINES` at `src/test_codebase_metrics.py:17` on the same day and update the title, the 796 endpoint and the 9.1× ratio together.
3. Optional third-line credit: `docs/CODEBASE_HEALTH.md`, `README.md:94–97`.
4. Only unverifiable item on the slide: the locator-inset stage mapping — use `S01–S18 · ALL PHASES` or `[PLACEHOLDER — presenter to supply]`.

**Prompt for a graphics AI**

Flat two-panel 13.333 × 7.5 in slide, white `#FFFFFF`, Inter type, JetBrains Mono for code names, no shadows. Title top-left 28 pt: "Structural health as a ratchet: 7,279 → 796 lines, and five honest back-edges". Left panel (57 %), headed "A  CI-enforced ceiling on the longest function": a descending step-post staircase in `#1F2937`; y-axis "Longest function in src/raman (lines)" 0–8,000, ticks 0/2,000/4,000/6,000/8,000; x-axis "Recorded ratchet step (n = 63)". Label its first point "7,279 targeting_window.open()", its last "796 napari_explorer.main() · 9.1× smaller"; add four open squares reading "+6", "+5", "+3", "+3", and a dashed crimson `#C0392B` segment above the staircase with a crimson "!" badge: "Ceiling left at 6,946 for 8 increments". Right panel (41 %), headed "B  Measured package import graph": five stacked pale `#F5F7FA` rectangles, 1 px `#C7CDD6` borders — app / targeting + analysis / imaging / session / core — joined by grey `#98A1AC` downward lines whose widths encode 79, 63, 42, 24, 18, plus five dashed crimson upward curves labelled 26, 7, 2, 2, 1. Bottom strip: 3 px `#46618C` rule, then 20 pt semibold `#1F2937`: "Enforced, not claimed: 7,279 → 796 lines over 63 recorded steps, and 15 of 20 package edges run downward."

---

### G14 — Operator in the loop: which manual decisions leave an audit trail

**Section:** Engineering · **Priority:** core · **Type:** three-tier ledger over one real artifact (table-graphic + verbatim CSV strip)

**Why this figure exists**
Every cell outline, nucleus mask, landmark coordinate and exclusion in this platform passes through a human hand, and each of those hands changes a downstream scientific number — which spectra enter the ML dataset, which pixels count as nuclear, what the pixel→stage transform is. The catalog currently asserts data integrity (the `analysis_ingest` choke-point, the exclusion audit trail) without ever showing the artifact, so a reviewer has to take it on trust. This figure replaces that assertion with the actual file: the nine-column `exclusions_log.csv` that ships inside every saved session, printed verbatim. It also corrects an over-broad critic claim — the audit coverage is neither complete nor absent, it is three-tiered — and it doubles as the motivation slide for closing the two gaps that matter (deletions, and the exclude-direction of the no-nucleus gate).

**The one takeaway**
*Cell exclusion is fully audited with who and when; every other manual decision survives only as its final state, and the three delete/clear paths leave no trace at all.*

**What it must show**

Tier A — EVENT LOGGED (append-only, timestamped, operator-stamped):
- Manual exclude / restore click → one row in `exclusions_log.csv`. Columns, verbatim from `src/raman/core/exclusion_log.py:9`: `timestamp, cell_id, x_px, y_px, area_px, action, excl_reason, was_measured, user`. Written by `_append_exclusion_log` (`src/raman/targeting/targeting_gating.py:234`).
- The four `action` strings that actually exist: `excluded` · `restored` · `restored_but_gated` · `restored_no_nucleus` (`targeting_gating.py:291, 295, 301, 92`).
- Per-round pixel→stage calibration → `calibration_records.json`: operator, timestamp, landmark pixels, stage µm, per-landmark focus Z (µm), in-sample **and** leave-one-out residuals (µm), gate thresholds, `inherited_from` (`src/raman/analysis/calibration_record.py`). Caveat that must be printed: it is written **only** by `_record_outgoing_calibration` at "Append acquisition" (`src/raman/targeting/targeting_acquisition.py:1133`) — a well with a single round has no calibration record.
- Footnote: `band_audit` also logs band-tracking resets (when · reason · exported · collected · npts) — `targeting_acquisition.py:586`.

Tier B — FINAL STATE ONLY (saved in the session; no when, no who, no prior value):
- Cell "Draw New" / "Redraw Selected" → the cell dict carries `provenance: "manual"`; the previous outline is overwritten (`targeting_segmentation.py:_commit_cell_draw`, ~line 909).
- Nucleus "Draw New" / "Redraw Selected" → `nucleus_manual_mask` is saved (`app_state.py` `SAVABLE_KEYS`, line 27) so hand-drawn nuclei stay distinguishable as a mask, but no event row.
- Landmark pixel placement, stage XY entry, focus-Z entry → `landmarks[]` saved; `_mark_dirty()` only (`targeting_registration.py:381` for Z).

Tier C — NOTHING PERSISTS (the object is simply gone):
- Cell "Delete Selected" → `_cells.remove(_tgt)` (`targeting_segmentation.py:1090`).
- Nucleus "Delete Selected" → mask bits cleared (`targeting_segmentation.py:_on_delete_nucleus`).
- Landmarks "Clear All" → set wiped; a confirm dialog is the only gate (`targeting_registration.py:558`).

One honest asymmetry callout: the **restore** direction of the no-nucleus gate writes a `restored_no_nucleus` row, while the **exclude** direction — the "Exclude cells with no nucleus" button, `_on_exclude_no_nucleus` (`targeting_gating.py:400`) — writes none.

Verbatim evidence strip: the real header line plus [PLACEHOLDER — presenter to supply] real data rows pasted from the presenter's own `exclusions_log.csv`. Row count `n = [PLACEHOLDER — presenter to supply] (n rows)`.

**Layout**
Three equal columns on the 12-column grid (4+4+4), body from y = 1.30 in to y = 5.05 in. A single full-width `HUMAN`-tint band 0.34 in tall sits across the top of all three columns at y = 1.30 in, labelled `HUMAN DECISION` — every chip below it is an operator action, so one lane, not three.

Each column: a HEAD-size column title on its own line at y = 1.78 in, then three chips stacked with 0.20 in vertical gaps, each chip 3.55 in wide × 0.86 in tall. Chip interior: line 1 = the literal UI control name at LABEL weight; line 2 = what is written, at ANNOTATION, with the artifact name in JetBrains Mono.

Below the columns, full width from y = 5.20 in to y = 6.35 in: the EVIDENCE STRIP — a `PANEL`-filled rectangle with a 1 px `RULE` border containing four monospace lines at ANNOTATION size: one header line and three data rows, left-aligned, columns visually aligned. A 1.5 px `PROBLEM` leader line runs from the Tier-A "no-nucleus" chip down to the strip's `action` column with the asymmetry callout beside it.

Locator inset bottom-right, 2.60 × 0.52 in, per §5: active run = the REGISTER and PLAN stages as numbered in F19 (copy the numerals verbatim from F19; if F19 is not to hand print `[PLACEHOLDER — presenter to supply]` in the caption slot). Caption form `S…–S… · REGISTER–PLAN`.

Takeaway strip from y = 6.65 in with a 3 px `FIX` left rule.

**Color & style application**
- `HUMAN` `#A8623C` at 12 % tint (`#EDD9CE`) with a 3 px full-colour left accent bar — the top band, reusing the swimlane motif (§6.6) reduced to its Human lane only.
- Column A chips: solid `FIX` `#0F766E` fill, white text, each opening with the `✓` fix-badge glyph (§6.9). Column head rule 3 px `FIX`.
- Column B chips: `PANEL` `#F5F7FA` fill, 1 px `RULE` `#C7CDD6` border, `INK` text, no badge. Column head rule 3 px `NEUTRAL-3` `#98A1AC` — deliberately non-semantic: state-only is neither a fix nor a defect.
- Column C chips: `PANEL` fill with a 1.5 px `PROBLEM` `#C0392B` outline and a hollow `!` badge — the OPEN form from §6.9, not the solid PROBLEM fill, because these are unclosed gaps, not observed wrong numbers. Column head rule 3 px `PROBLEM`.
- Grayscale/deuteranopia note: `FIX` (L*≈43) and `PROBLEM` (L*≈46) are close, so they are never same-shape siblings here — A is a **solid fill**, C is an **outline on PANEL**, and the two sit in fixed, labelled columns. Fill state plus position plus the column word carries the distinction with colour removed. No `RAMAN-532` green appears in this figure, so the green↔crimson prohibition is not engaged.
- Asymmetry leader: 2 px `PROBLEM` dashed with a `✕` at its midpoint (§6.7 forbidden-path form).
- Evidence strip text: JetBrains Mono at ANNOTATION, `INK`; the `was_measured` and `user` column headers set in `FIX` to mark them as the two columns that make the trail scientifically load-bearing.
- All artifact names (`exclusions_log.csv`, `calibration_records.json`, `nucleus_manual_mask`, `band_audit`, `mosaic_cells`) in JetBrains Mono at the surrounding step.

**Annotations & callouts**
- Title: `Operator in the loop: which manual decisions leave an audit trail`
- Section tag: `ENGINEERING` · Figure ID: `G14`
- Top band: `HUMAN DECISION`
- Column A head: `EVENT LOGGED — who, when, append-only`
- A1: `Exclude / restore a cell (click)` / `exclusions_log.csv · timestamp, cell_id, x_px, y_px, area_px, action, excl_reason, was_measured, user`
- A2: `Re-include after a nucleus is drawn` / `row action = restored_no_nucleus, written at the single gate-recompute choke-point`
- A3: `Re-register a re-mounted slide` / `calibration_records.json · operator, landmarks, in-sample + leave-one-out residuals (µm), gate thresholds — written ONLY at "Append acquisition"`
- A footnote: `also logged: band_audit (band-tracking resets)`
- Column B head: `FINAL STATE ONLY — no when, no who, no prior value`
- B1: `Draw New / Redraw Selected (cell)` / `cell tagged provenance = "manual"; the previous outline is overwritten`
- B2: `Draw New / Redraw Selected (nucleus)` / `nucleus_manual_mask saved; hand-drawn stays distinguishable, the edit event does not`
- B3: `Place landmark pixel · type stage XY (µm) · type focus Z (µm)` / `landmarks[] saved; dirty flag only`
- Column C head: `NOTHING PERSISTS — the object is gone`
- C1: `Delete Selected (cell)` / `removed from mosaic_cells`
- C2: `Delete Selected (nucleus)` / `mask bits cleared`
- C3: `Clear All (landmarks)` / `set wiped; a confirm dialog is the only gate`
- Asymmetry callout (in `PROBLEM`): `Asymmetric: "Exclude cells with no nucleus" writes no row — only the restore direction does.`
- Evidence strip caption (ANNOTATION, `INK-2`): `Verbatim from exclusions_log.csv inside a saved session bundle. n = [PLACEHOLDER — presenter to supply] (n rows).`
- Evidence strip row values: `[PLACEHOLDER — presenter to supply]`
- Takeaway: `Cell exclusion is fully audited with who and when; every other manual decision survives only as its final state, and the three delete/clear paths leave no trace at all.`

**Deliberately omitted**
- Napari/Qt window chrome — the figure is about records, not pixels.
- The dirty-flag mechanism (`AppState.__setitem__` hook) — it signals *unsaved*, not *who changed what*.
- `analysis_ingest`'s excluded-id choke-point — that is a different figure's claim (enforcement, not recording).
- The `migrate_rows` schema-migration logic — correct and dull; it buys no takeaway.
- The FL gate-threshold dialog and region/include polygons — real state-only decisions, but three Tier-B chips already make the point and a fourth breaks the 9-object budget.

**Data / assets needed**
**This figure is fully producible from the repo and one saved session today — it is not a mock.** The only presenter-supplied content is the real CSV row values.

1. **The evidence strip (the real artifact).** In the app, `File → Save session` writes a `Session bundle (*.zip)`. Open that zip (it is a plain zip; no app needed) and extract `exclusions_log.csv` from the archive root — bundling is done at `src/raman/session/session_io.py:440-442`. Paste its header plus three real rows into the strip. During a live session the working copy is `%TEMP%\raman_explorer_exclusions_log_<pid>.csv` (path built in `src/raman/targeting/targeting_common.py:140`).
2. **Reproducible capture that generates a fresh, real row.** From the repo root with `src/` on `PYTHONPATH`:
   `python -m raman.app.gui_capture --session "<path to Save_Session_*.zip>" --out <outdir> --scenario exclude_cell`
   This drives the real `sigMouseClicked → _click_exclude → _toggle_cell_exclusion → _append_exclusion_log` chain and writes `<outdir>/exclude_cell_fingerprint.json` containing `header_kept`, `n_rows`, `last_row` and `rows_sha256`. Note for honesty: that JSON deliberately strips `timestamp` and `user` (they are per-run); use the zip's CSV, not the fingerprint, if the strip is to show all nine columns.
3. **Coverage audit — two greps that reproduce the whole Tier A/B/C split.** From the repo root:
   `grep -rn "_append_exclusion_log(" --include=*.py src/` → exactly three hits (one definition at `targeting_gating.py:234`, two call sites at `:92` and `:302`). That three-hit result *is* the audited surface.
   `grep -rni "audit" --include=*.py src/raman/imaging/` → zero hits. `src/raman/imaging/cell_edit.py` and `src/raman/imaging/nucleus_edit.py` are pure geometry with no logging of any kind; the only logger calls anywhere in `src/raman/imaging/` are diagnostic `logger.warning` lines in `cell_sampling.py`, `grid_sampling.py`, `segment_mosaic.py` and `shape_descriptors.py`.
4. **Source lines to cite in speaker notes:** columns `src/raman/core/exclusion_log.py:9`; writer `src/raman/targeting/targeting_gating.py:234`; restore-only asymmetry `targeting_gating.py:92` vs `:400`; cell edit/delete `src/raman/targeting/targeting_segmentation.py` `_commit_cell_draw` (~909) and `_on_delete_cell` (1082–1092); nucleus edit/delete `_commit_nuc_draw` (997–1041) and `_on_delete_nucleus`; landmark entry/delete/clear `src/raman/targeting/targeting_registration.py:292, 381, 571`; calibration record `src/raman/analysis/calibration_record.py` + `src/raman/targeting/targeting_acquisition.py:1133`; savable keys `src/raman/core/app_state.py:27`.
5. **Optional control-name thumbnail** (only if the presenter wants the literal buttons shown): launch `python src/raman/app/napari_explorer.py --config configs/config.yaml`, go to the **Targeting Setup** tab, and crop the display-controls block containing `Edit cells (click to select)` with `Draw New` / `Redraw Selected` / `Delete Selected`, and `Edit nuclei (click to select)` with the same three buttons. Place it at ≥300 ppi; do not redraw the buttons by hand — the labels in this brief are the exact widget strings.

**Prompt for a graphics AI**
Draw a flat 16:9 slide, 13.333 × 7.5 in, white `#FFFFFF`, Inter type, no shadows or 3D. Top-left title in 28 pt: "Operator in the loop: which manual decisions leave an audit trail"; right-aligned "ENGINEERING" and "G14" in 13 pt `#5B6572`. Across the body top, a full-width band filled `#EDD9CE` with a 3 px `#A8623C` left bar, labelled "HUMAN DECISION" in 16 pt caps. Below it three equal columns. Column 1 head "EVENT LOGGED — who, when, append-only" over a 3 px `#0F766E` rule, holding three solid `#0F766E` chips with white text and a ✓ glyph. Column 2 head "FINAL STATE ONLY — no when, no who, no prior value" over a 3 px `#98A1AC` rule, holding three `#F5F7FA` chips with 1 px `#C7CDD6` borders and `#1F2937` text. Column 3 head "NOTHING PERSISTS — the object is gone" over a 3 px `#C0392B` rule, holding three `#F5F7FA` chips outlined 1.5 px `#C0392B` with a hollow "!" badge. Beneath, a full-width `#F5F7FA` panel showing four JetBrains Mono lines: the header "timestamp, cell_id, x_px, y_px, area_px, action, excl_reason, was_measured, user" and three rows reading "[PLACEHOLDER — presenter to supply]". A dashed 2 px `#C0392B` leader with a ✕ links column 1 to the strip. Bottom takeaway bar with a 3 px `#0F766E` left rule.

---

### G16 — When an 11 h run dies: the interrupted-round sidecar

**Section:** Engineering · **Priority:** core · **Type:** Lifecycle diagram + literal file listing (one real artifact, two panels of consequence)

**Why this figure exists**
The deck has 113 figures and not one shows a file this system actually writes. This one does: `<session>.zip.interrupted-round.json`, produced by `raman.session.interrupted_round.write_record()` the instant the operator clicks **Export WITec Coordinates**, and read back on the next reopen. It matters because the acquisitions are long and the instrument sits across an air gap — the documented area scan for map `huh7_singlecell_5_26_26` is `5 accumulations x 1 s; 82x82 over 300x300 µm; ~11 h acquisition` (`configs/config.yaml:24`) — so "the app closed mid-round" is a routine event, not a hypothetical. The draft round lives only in memory; what cannot be reconstructed from anything else on disk is its round id and its **operator-confirmed** `acq_date`. This figure rescues the Engineering section's crash-safety story, which currently exists only as prose in the module docstring, and it is the one place in the deck where the platform's hardest data-integrity rule — `measured == has point spectra` — is drawn rather than asserted.

**The one takeaway**
*A crash costs the draft, never the round — and never burns a cell that holds no spectra.*

**What it must show**
- The write: `write_record(session_path, session_id=…, acq_date=…, targeted_ids=…)` called at `src/raman/targeting/targeting_acquisition.py:1592`, immediately after `self._write_plan(plan, out_path)` — i.e. the moment the laser *has* the coordinates.
- The sidecar's real name: session path + `SUFFIX = ".interrupted-round.json"` (`src/raman/session/interrupted_round.py:32`), i.e. `Save_Session_23_Date_7_20_26.zip.interrupted-round.json`.
- Its real five keys, verbatim from a captured file: `session_id`, `acq_date`, `exported`, `committed`, `targeted_ids` (sorted ints). Actual values → [PLACEHOLDER — presenter to supply from the captured file].
- The exits, with their real call sites: **Commit** = `clear_record()` inside `_fold_draft_round` (`src/raman/targeting/targeting_session.py:1011`); **Discard-on-reopen** = `clear_record()` in the `No` branch of `_reconcile_interrupted_round` (`src/raman/targeting/targeting_acquisition.py:1096`).
- **Reported accurately, against the brief's framing:** there is no in-session Discard button. `_discard_draft_round` has no definition anywhere in `src/raman/` today; discarding a round in session = not saving, and the leftover sidecar is then handled by the same reopen prompt as a crash. Commit is likewise not a button — *saving IS committing* (`_fold_draft_round` docstring, `targeting_session.py:935–951`).
- The reopen signal: `read_record()` at `targeting_acquisition.py:1079`, called from session restore at `targeting_session.py:931`, feeding `reconcile_action()` (`src/raman/targeting/targeting_export.py:248`) which returns `{"action": "reconcile", "measured": …, "targeted_not_measured": …}`.
- The invariant, verbatim from `interrupted_round.py:21–22`: `measured == has point spectra`. Plus its operational definition: `acquisition_session.measured_cell_ids(band_results)` reads cell ids out of `band_results.point_spectra`, never out of the session list.
- The consequence of breaking it, verbatim in substance from `interrupted_round.py:23–25`: `measured_cell_ids` is the auto-exclude pool, so a merely-targeted cell recorded as measured is frozen out of every future round while holding zero spectra.
- Counts in panel C: real counts from the captured sidecar; if the module's own fixture is used instead (3 targeted, 1 measured — `src/raman/session/test_interrupted_round.py:67–72`) the panel carries `SCHEMATIC — NOT MEASURED`.

**Layout**
Canvas 13.333 × 7.5 in. Title band, body 1.30–6.55 in, takeaway strip at 6.65 in.

Panel **A** — full width, 12 cols, y 1.30–3.85 in. A three-actor swimlane band (motif §6.6), lanes top→bottom **HUMAN · SOFTWARE · INSTRUMENT**, time running left→right with no axis. Objects, in order: (1) HUMAN box at x≈0.9 in, `Export WITec Coordinates`; (2) SOFTWARE box directly below/right, `write_record()`, with the file glyph beneath it — a plain rectangle, 1 px `RULE` border, no icon — carrying the full sidecar filename in mono; (3) INSTRUMENT bar spanning x≈4.0–7.6 in, `WITec point-list acquisition`; (4) a 2 px `PROBLEM` dashed vertical rule at x≈7.6 in through all three lanes, labelled `app dies here`; (5) the fork: an upper HUMAN branch leaving *before* the dashed rule to a box `Save Session` with a `FIX` chip; (6) a `GATE` diamond (motif §6.10, 0.55 in) at x≈9.8 in in the SOFTWARE lane, reached by a dataflow arrow from the file glyph labelled `read_record()`; PASS arm exits right, REJECT arm exits down.

Panel **B** — bottom-left, cols 1–7, y 4.11–5.96 in. Head `B  What actually survives`. A single `PANEL`-filled card with a 1 px `RULE` border, the filename in mono at LABEL size across the top, a hairline, then the pasted JSON body in JetBrains Mono at ANNOTATION size, ≤8 lines, `overflow` never — if the real `targeted_ids` list is long, elide the middle with `…` and note the true count in ANNOTATION.

Panel **C** — bottom-right, cols 8–12, y 4.11–5.96 in, right edge held 0.02 in inside the margin so the locator inset below it is clear. Head `C  Targeted is not measured`. One horizontal row of target-point glyphs (motif §6.3 fill states): one **filled** `RAMAN-532` disk, then two **open rings, solid** `RAMAN-532` stroke. Beneath, separated by a hairline, the same two glyphs redrawn as `EXCLUDED` hatch disks with `✕`, the whole sub-row crossed by a 2 px `PROBLEM` dashed strike-through.

Locator inset bottom-right, 2.60 × 0.52 in, active run = the export→commit stages of F19; caption `S[PLACEHOLDER]–S[PLACEHOLDER] · ACQUIRE–RE-JOIN`.

**Color & style application**
`HUMAN` `#A8623C` — the operator's two acts (Export, Save Session): 12 % lane tint, 3 px left accent, box strokes. `SOFTWARE` `#46618C` — `write_record()` / `read_record()` / the gate; also the file glyph's accent bar, because the sidecar is software's own bookkeeping. `INSTRUMENT` `#3A3F45` — the acquisition bar only. `PROBLEM` `#C0392B` — the crash rule, the gate's REJECT arm, and the struck-out "burned cell" sub-row in C; nowhere else, and never as a sibling shape to a green one (§3). `FIX` `#0F766E` — two chips only: `✓ clear_record()` on the Save branch and on the REJECT arm. `RAMAN-532` `#17A81A` — target points in C, in the reserved fill states: filled disk = acquired (spectrum exists), open solid ring = exported but not acquired. `EXCLUDED` `#98A1AC` + 45° hatch + `✕` — the wrong outcome. `PANEL` `#F5F7FA`, `RULE` `#C7CDD6`, `INK` `#1F2937`, `INK-2` `#5B6572` for structure, mono paths, and annotation. Type: Inter throughout; every file name, function name, key and JSON line in JetBrains Mono at the surrounding step. Dataflow arrows (2 px `INK-2`, open V-head) carry the artifact name; the one causality arrow (Save → cleared) is solid `INK` with a filled head. Flat only; no shadow, no rounded card.

**Annotations & callouts**
- Title: `When an 11 h run dies: the interrupted-round sidecar` · section tag `ENGINEERING` · id `G16`
- A head: `A  Lifecycle of one file`
- Lane labels: `HUMAN` `SOFTWARE` `INSTRUMENT`
- Boxes: `Export WITec Coordinates` / `write_record()` / `WITec point-list acquisition` / `Save Session`
- Under the export box, ANNOTATION: `the click that hands the laser its coordinates`
- Under `write_record()`, ANNOTATION mono: `targeting_acquisition.py:1592`
- File glyph, LABEL mono: `Save_Session_23_Date_7_20_26.zip.interrupted-round.json`
- Under the instrument bar, ANNOTATION: `~11 h documented for the area scan (configs/config.yaml, map huh7_singlecell_5_26_26)`; add `this round's own estimate: [PLACEHOLDER — presenter to supply]`
- Crash rule, LABEL `PROBLEM`: `app dies here` · ANNOTATION beneath: `the in-memory draft evaporates — round id and operator-confirmed date are on no other disk`
- Save branch, ANNOTATION: `saving IS committing (_fold_draft_round)` · FIX chip: `✓ clear_record()`
- Arrow into the gate, ANNOTATION mono riding it: `read_record()`
- Gate text: `Recover round [PLACEHOLDER — presenter to supply id + date]?`
- PASS arm: `YES → draft restored · record stays pending until commit`
- REJECT arm: `NO → clear_record() · session bytes unchanged`
- B head: `B  What actually survives` · card callout in `INK-2`: `No measured_* key exists in this file.`
- C head: `C  Targeted is not measured`
- C glyph labels: `measured — has point spectra` · `targeted, no spectra — still available for a future round`
- C struck sub-row, `PROBLEM`: `if targeted were persisted as measured: frozen out of every future round, holding zero spectra`
- C footnote, ANNOTATION: `measured is read from band_results.point_spectra — acquisition_session.measured_cell_ids()`
- Takeaway: `A crash costs the draft, never the round — and never burns a cell that holds no spectra.`

**Deliberately omitted**
- The full `AcquisitionSession` dataclass — only `session_id` and `acq_date` are unrecoverable, and they are the point.
- The concurrent-write revision guard (`refuse_if_revision_advanced`) — a different failure, therefore a different figure.
- Any napari/Qt window chrome — the figure is about a file, not a panel.
- The interleave/disjoint-region warning fired at the same export — unrelated hazard, would add a second takeaway.
- The `targeted_ids` list in full when it is long — elide; the count carries the meaning.

**Data / assets needed**
Producible from the app today. The sidecar path is live on `main` (commit `2eacfa3`, "durable interrupted-round record + reopen recovery (P2-1)") and **Append Acquisition** is wired at `src/raman/targeting/targeting_window.py:1186`. Note the `2026-07-16` notebook entry saying the draft→commit workflow "is not reachable from the app" is stale; do not cite it.

1. **Work on a copy.** `Copy-Item "data/targeting/sessions/Save_Session_23_Date_7_20_26.zip" "$env:TEMP/G16_well.zip"` — never export against the originals.
2. **Panel B, preferred (real end-to-end).** Launch `python src/raman/app/napari_explorer.py --config configs/config.yaml`, load the copy, go to **Targeting Setup** → group **Acquisition Rounds** → **Append Acquisition** (confirm the date), re-register the landmarks (export stays blocked until a fresh landmark fit — `reopen_export_block_reason`), then group **Export WITec Coordinates** → button **Export WITec Coordinates**. The sidecar appears as `$env:TEMP/G16_well.zip.interrupted-round.json`. Open it and paste the body verbatim.
3. **Panel B, fallback if you are off the instrument** (same production code, real cell ids, nothing invented). First `python tools/inspect_session.py "$env:TEMP/G16_well.zip"` to confirm `measured_ids` is present, then:
   `python -c "import sys,json,zipfile; sys.path.insert(0,'src'); from raman.session import interrupted_round as ir; man=json.loads(zipfile.ZipFile(r'C:/…/G16_well.zip').read('manifest.json')); ids=sorted(man['display']['measured_ids'])[:3]; p=ir.write_record(r'C:/…/G16_well.zip', session_id='r2', acq_date='<the date you actually ran it>', targeted_ids=ids); print(open(p).read())"`
   Use your real date; do not type a date you did not run.
4. **The reopen prompt (optional crop for A).** With the sidecar in place, open `G16_well.zip` in the app — `_reconcile_interrupted_round` fires at load (`targeting_session.py:931`). Screenshot the modal. If it cannot be captured, set the gate text verbatim from `src/raman/targeting/targeting_acquisition.py:1083–1089`.
5. **Invariant wording:** `src/raman/session/interrupted_round.py:21–25`; the guard test is `test_targeted_is_not_measured` (`src/raman/session/test_interrupted_round.py:18`), and `reconcile_action`'s `targeted_not_measured` behaviour is pinned at `test_interrupted_round.py:62–72`.
6. **The ~11 h figure:** `configs/config.yaml:24` — it documents the original **area scan**, not a point-list round. For this round's own duration read the app's estimate label (`Whole sample (gated, in-hull): N spots × t s → …`, an integration-time lower bound) and mark it [PLACEHOLDER — presenter to supply] until read.

**Prompt for a graphics AI**
Flat 16:9 vector figure, white `#FFFFFF`, Inter type, no shadows or 3D. Title top-left 28 pt: "When an 11 h run dies: the interrupted-round sidecar"; right-aligned tag "ENGINEERING" and id "G16" in `#5B6572`. Top half: a three-lane swimlane, bands tinted 12 % with 3 px left accents — HUMAN `#A8623C`, SOFTWARE `#46618C`, INSTRUMENT `#3A3F45`, time left→right. Human box "Export WITec Coordinates"; software box "write_record()" with a bordered file card beneath in JetBrains Mono reading "Save_Session_23_Date_7_20_26.zip.interrupted-round.json"; instrument bar "WITec point-list acquisition". A red `#C0392B` dashed vertical rule labelled "app dies here" cuts all three lanes. Above it a branch to "Save Session" with a teal `#0F766E` chip "✓ clear_record()". Right of it, a diamond gate "Recover round r2?" with PASS arm right ("YES → draft restored") and dashed red REJECT arm down ("NO → clear_record() · session bytes unchanged"). Bottom-left panel `#F5F7FA`: a five-key JSON listing in mono. Bottom-right panel: one filled green `#17A81A` disk plus two open green rings, and below a struck-out row of grey `#98A1AC` 45°-hatched ✕ disks. Bottom strip, 20 pt: "A crash costs the draft, never the round — and never burns a cell that holds no spectra."

---
