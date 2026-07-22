# Bench checklist — acquiring blanks (background / substrate spectra)

**Read this at the microscope.** It is the whole procedure. Nothing here needs the codebase.

## Why you are doing this

The tallest peak in every spectrum you have ever collected (~1097 cm⁻¹) is **coverslip glass**,
not the cell. Correcting for it needs blanks — spectra of bare substrate next to your cells.
Blanks have been placed and measured once before, in June, and the software dropped all ten
without saying a word. That is fixed, and the software is now loud either way. This checklist is
how you confirm it worked *before* you unmount the sample.

---

## Before you start acquiring

**1. Register landmarks first.** Do this *before* placing blanks.

The 30 µm minimum distance between a blank and the nearest cell can only be enforced once the
app knows the µm-per-pixel scale, and that comes from the landmark fit. If you place blanks
first, the app will now tell you in orange that **"the ≥ 30 µm minimum clearance … was NOT
enforced"**. If you see that line, register landmarks and press **Auto-Pick Blanks** again.

**2. Place 15–20 blanks, not 10.**

- Set **Blanks:** to `15`–`20`, then press **Auto-Pick Blanks**.
- Why not 10: the substrate is not uniform — its brightness varies ~8% across the field — so the
  correction is fitted as a tilted plane, which needs **at least 10 well-placed blanks** to be
  worth anything. And expect losses: **5 of the 10 blanks in the June run landed on cells or
  debris** and were useless. Placing 15–20 is how you end up with 10 good ones.
- If the app says **"Only N of 15 blanks could be placed ≥ 30 µm from a cell"**, your field is
  crowded. Widen the ROI, or place the rest by hand in an obviously empty area.

**3. Check them by eye.** Blanks are the orange squares. Every one should sit on visibly empty
substrate — no cell, no debris, no edge of anything. Click any bad one to move it.

---

## When you export

**If you are acquiring in focal bands** (the normal case), read the line the app prints for each
band:

> `band 7 (set-Z +12.5 µm): wrote 210 pts / 40 cells + 2 blanks (of 18 placed) → …`

The `(of 18 placed)` is the important half. Blanks get split across bands by focus depth, so
**one band's file does not contain all your blanks.** If you only run one or two bands, you only
get the blanks those bands contain.

Act on these warnings:

| What it says | What to do |
|---|---|
| `NO background points` (red) | This band has none at all. Do not rely on this band alone. |
| `carries 1 of your 15 placed blanks` (red) | Too few to fit the substrate plane. Run more bands, or add blanks in this band's focus range. |
| `carries 4 of your 15 …` (orange) | Usable but thin. Run the other bands too. |
| `… fall outside every cell-bearing band` (orange) | Those blanks will never be measured by any band. Move them nearer your cells' focus depth. |

**Aim to end up with ≥ 10 measured blanks across all the bands you actually run.**

---

## Loading the data back — the step that matters

**There is one import button: `Load Band Result`.** Press it once per focal band, as each band
finishes — the same one-at-a-time rhythm as the export. It brings in that band's cells *and* its
blanks.

The two other loaders ("Load Raman Scan File", "Load Band Results" plural) have been **removed**.
They were extra routes to the same merge, and the whole-population one is what failed in June: it
read only the cell names and silently discarded every blank. One button per band means there is no
wrong button to press.

---

## How you know it worked

Three independent confirmations. **Check all three before unmounting the sample.**

**1. The load message names a blank count — always, even zero.** You will see one of:

> `Scan spectra added to the analysis: 459 cells, 10 blank (background) point(s) in this file — 10 blank spectra in the analysis so far.`

or, for a band:

> `loaded 40 cells + 2 blanks → band 7 COMPLETE (40 cells) @ 2026-07-22T14:03:11 — 12 blank spectra in the analysis so far`

The running total (`… blank spectra in the analysis so far`) is the number that counts. **Get it
to 10 or more.**

**2. A count of zero is printed, not omitted.** `+ 0 blanks` and `0 blank (background)
point(s)` are what you will see if none arrived — the old behaviour was to print nothing at all,
which read exactly like success. On the whole-scan path it also turns orange and adds
*"Background subtraction will NOT be available."* If you see no blank count anywhere, you are
looking at the wrong message, not at a silent success.

**3. The Explore tab counter.** Switch to **Explore** and read the line above the plot:

> `Cells imaged: 459 · Cell spectra: 1247 · Blank spectra: 10`

**If "Blank spectra" reads 0, your blanks did not arrive — stop and sort it out while the sample
is still on the stage.**

---

## Red flags — stop and fix

- **`… look like BACKGROUND points but their names do not parse`** (red). A blank column got
  renamed somewhere. Blanks must be named exactly `blank_006` — not `blk_006`, not `b_006`.
  Re-export rather than renaming by hand.
- **`this scan's header lists 10 background point(s) but only 7 reached the analysis`** (red).
  Do not treat the run as having a background reference; something dropped them.
- **`Blank spectra: 0` in Explore after loading everything.** The blanks are not in the session.

## One thing this does *not* do

Loading blanks does **not** switch background subtraction on. That stays off by default and is a
separate decision made later, at analysis time. This checklist is only about getting the
measurement safely into the file — which is the part that cannot be redone once the sample comes
off the stage.

---

*Numbers here come from `docs/evidence/substrate-2026-07-21/MEASURED-BLANK.md` (§5–6): substrate
S₀ has CV 8.0% and 22% peak-to-peak across a 300×300 µm field, and held-out prediction of S₀
saturates at ~5% error with 10–20 blanks fitted as a plane.*
