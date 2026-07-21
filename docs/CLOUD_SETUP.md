# Cloud & CI setup — parallelizing the test bottleneck

This is the follow-along runbook for moving the slow, memory-bound part of development off the
Windows laptop. It exists because the one real throughput ceiling is the **GUI golden**: it boots the
real napari app and holds ~3.4 GB, and two goldens can't run at once on one machine without crashing.
More machines is the only way past that ceiling.

**Division of labor.** Everything in this repo (the CI workflow, the bootstrap script, the runner) is
written for you. The steps that touch your AWS account — launching the box, the access role, uploading
the session file — are marked **[YOU]** with exact commands. Nothing here needs long-lived AWS keys
pasted into a chat session.

---

## The plan at a glance

| Phase | What | Cost | Status |
|---|---|---|---|
| **1. CI** | GitHub Actions runs the fast unit suite on every push | ~free | ✅ **done** (`.github/workflows/ci.yml`) |
| **2. AWS golden box** | A Linux box runs the cross-OS golden scenarios *in parallel* | ~$20–40/mo part-time | this doc |
| 3. (optional, later) | Re-bless the appearance goldens for Linux to move *everything* to cloud | more | not recommended yet |

**Why not everything to the cloud.** The golden tests — whatever `src/test_gui_golden.py` collects
(**30 test items as of 2026-07-21**; it was 31 before `run_pipeline` was retired) — are two kinds:

- **JSON-fingerprint scenarios** (`test_scenario_*_fingerprint`: compute_bands, export_gated,
  export_bands, save_session, zoom_lod, compute_readouts, …). They hash **numeric/array
  content** with volatile paths+timestamps stripped, so they are **OS-independent** — and they're the
  ones that guard acquisition + analysis correctness. **These go to the cloud.**

  **Cross-OS caveat (measured 2026-07-11, first Linux run): 9 of the 11 fingerprint scenarios then
  present match byte-for-byte;** two carry a field that is *not* OS-stable and are **excluded from the
  cloud `-k` (they stay Windows-pinned for now):**
  - `save_session` — pins per-cell **cell-area** as a float64 array hashed by *raw bytes*; area ∝ `um_per_px²`
    and `um_per_px` comes from a least-squares landmark fit, so ~1e-15 cross-machine BLAS drift flips the sha.
    *Fix later:* round-hash float **array** fingerprints (the scalar path already rounds to 12 dp) → then it's
    cross-OS-robust and rejoins the cloud set. This is real science worth reclaiming.
  - `zoom_lod` — pins `view_range` (napari canvas geometry): the rendered LOD image sha and the x-range match
    exactly cross-OS, but the y-extent depends on the widget *height*, which differs Windows-vs-Linux. This is
    genuine layout, not science — it belongs with the appearance goldens, so it stays Windows-only.

  *Changed since that measurement:* the `run_pipeline` scenario was **retired 2026-07-14** with the
  single-export unification (`f549960`, "Run pipeline" → one "Export WITec coordinates" button), so the
  file carries **10** fingerprint scenarios today — 8 of them in the cloud set. The 2026-07-11 numbers
  above stand as run.
- **Appearance goldens** (`test_image_golden`, `test_text_golden`): PNG pixels + widget-geometry trees,
  compared at tight tolerance. They're pinned to **Windows font rendering** and would fail on Linux
  fonts. **These stay on the Windows machine** (they check UI looks, not science).

So Phase 2 runs the fingerprint scenarios on the AWS box (parallel, fast) and leaves the appearance
goldens where they are.

---

## Phase 1 — CI (already done, for reference)

`.github/workflows/ci.yml` runs `pytest src --ignore=src/test_gui_golden.py` on ubuntu-latest for pushes
to `main` / the active branch and on PRs. The suite is already headless-clean (conftest defaults Qt to
`offscreen`); the workflow just installs the Qt system libs + CPU torch. First run: **972 passed in
43 s**. No further action needed — it runs automatically.

---

## Phase 2 — the AWS golden box

Target: a **Linux EC2 instance, 32 GB RAM / 8 vCPU, NO GPU, ~50 GB disk** (e.g. `m6i.2xlarge`). It runs
5–6 goldens at once vs. the laptop's one. Run it only during work sessions with auto-stop → ~$25/mo.

### Step 0 — one-time AWS account prep **[YOU]**

In the AWS console (or CLI), in a region close to you (e.g. `us-east-1`):
1. **Create an EC2 key pair** (Console → EC2 → Key Pairs → Create → type `ed25519`, name it
   `raman-dev`). Download `raman-dev.pem` and keep it safe — this is your SSH login.
2. **Create a security group** `raman-dev-sg` allowing inbound **SSH (port 22) from *your* IP only**
   (Console offers "My IP"). Nothing else inbound.
3. **Create an S3 bucket** for the session file, e.g. `s3://raman-explorer-sessions/` (default settings;
   keep it private).

> Cost guardrail: set a **Billing budget alert** (Console → Billing → Budgets → e.g. $100/mo) so you're
> emailed if spend climbs unexpectedly.

### Step 1 — upload the 1.6 GB session file to S3 **[YOU]**

The golden loads `data/targeting/sessions/Save_Session_21_Date_7_7_26.zip`, which is **not** in git.
From the laptop (needs the AWS CLI installed + `aws configure` once with an IAM user that can write the
bucket):
```bash
aws s3 cp "data/targeting/sessions/Save_Session_21_Date_7_7_26.zip" \
  s3://raman-explorer-sessions/Save_Session_21_Date_7_7_26.zip
```

### Step 2 — launch the instance **[YOU]**

Console → EC2 → Launch Instance:
- **AMI:** Ubuntu Server 24.04 LTS (x86-64).
- **Instance type:** `m6i.2xlarge` (8 vCPU / 32 GB).
- **Key pair:** `raman-dev`. **Security group:** `raman-dev-sg`.
- **Storage:** 50 GB gp3.
- **IAM role:** attach a role with **read** access to the S3 bucket (Console → create an IAM role for
  EC2 with the `AmazonS3ReadOnlyAccess` policy, or a bucket-scoped inline policy) so the box can pull
  the session file without keys on disk.
- **Advanced → User data:** paste the contents of `scripts/aws_bootstrap.sh` (see Step 3) — it runs on
  first boot and sets everything up. (Or SSH in and run it by hand.)

Launch, then SSH in:
```bash
ssh -i raman-dev.pem ubuntu@<instance-public-dns>
```

### Step 3 — the bootstrap script (I provide `scripts/aws_bootstrap.sh`)

It installs the headless GL stack + Python + the repo + deps. Outline (the committed script is the
source of truth):
```bash
#!/usr/bin/env bash
set -euo pipefail
sudo apt-get update
# Headless GL (Mesa llvmpipe) + Xvfb + the Qt/PySide6 runtime libs the golden needs.
# The golden runs the app on the NATIVE (xcb/X11) platform under Xvfb — not the offscreen
# platform CI uses — so it needs the full Qt6-xcb set (esp. libxcb-cursor0, or Qt 6.5+ aborts
# with "could not load the Qt platform plugin xcb"):
sudo apt-get install -y --no-install-recommends \
  xvfb libgl1-mesa-dri libglx-mesa0 libegl1 libgl1 libglib2.0-0 libdbus-1-3 \
  libxkbcommon0 libfontconfig1 libfreetype6 libx11-6 libxext6 libxrender1 \
  libxcb-cursor0 libxcb-xinerama0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 \
  libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-xkb1 libxkbcommon-x11-0 \
  git python3.14 python3.14-venv python3-pip
git clone https://github.com/Herbert-Fountain/Raman-Explorer-Desktop-App.git ~/raman
cd ~/raman
python3.14 -m venv .venv && source .venv/bin/activate
pip install --upgrade pip
pip install --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.txt
# Pull the session bundle the golden loads (IAM role grants read access):
mkdir -p data/targeting/sessions
aws s3 cp s3://raman-explorer-sessions/Save_Session_21_Date_7_7_26.zip \
  data/targeting/sessions/Save_Session_21_Date_7_7_26.zip
```

### Step 4 — run the portable golden scenarios, in parallel

The fingerprint scenarios are OS-independent and each boots the app in its own process, so they
parallelize cleanly under a virtual display. I provide `scripts/run_cloud_golden.sh`:
```bash
cd ~/raman && source .venv/bin/activate
# xvfb-run gives napari a real (virtual) GL context via Mesa llvmpipe.
# -k "fingerprint" selects only the cross-OS scenarios; pytest-xdist runs them concurrently.
RAMAN_GUI_GOLDEN=1 xvfb-run -a \
  python -m pytest src/test_gui_golden.py -k "fingerprint" -n 4 -q
```
> First run, we **verify parity**: the fingerprints should match the Windows-blessed goldens byte-for-
> byte (they hash little-endian x86-64 array content). If a scenario that touches PCA floats drifts by
> ~1e-15, we give that one a tolerance — expected for at most a couple, not the acquisition/export ones.
> (`pytest-xdist` for `-n` isn't in requirements yet — add `pip install pytest-xdist` on the box, or run
> without `-n` first to confirm correctness before adding concurrency.)

### Step 5 — control cost **[YOU + me]**

- **Stop, don't terminate,** when done for the day (Console → Instance state → Stop). Stopped instances
  cost only the ~$4/mo for the 50 GB disk; you pay compute only while running.
- Optional: I can add an **auto-stop** (a cron on the box that stops it after N minutes idle) so a
  forgotten session doesn't run overnight.

---

## What this buys, honestly

- The **science/acquisition golden scenarios run in parallel** off your machine — the memory ceiling is
  gone for the tests that matter most, and your laptop stays free during the ~7-min gate.
- **CI already gives** continuous fast-suite validation on every push.
- The **appearance goldens stay on Windows** — a deliberate choice, not a gap (they check looks, and
  porting them is large, low-value work).

## Open items / decisions for later

- Whether to make the AWS box a **persistent dev box** (SSH/VS Code Remote into it) vs. a **transient
  test runner** launched per batch. Persistent is simpler day-to-day; transient is cheaper. Start
  transient.
- Whether to also run the fingerprint golden **in GitHub Actions** (Linux runner + xvfb) so it's part of
  CI — feasible once parity is confirmed; a natural Phase 2.5.
