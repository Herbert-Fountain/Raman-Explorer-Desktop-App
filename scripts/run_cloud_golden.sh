#!/usr/bin/env bash
# Run the CROSS-OS (JSON-fingerprint) golden scenarios on the AWS Linux box, in parallel,
# under a virtual display. See docs/CLOUD_SETUP.md for why only the fingerprint scenarios
# run here (the image/tree goldens are Windows-font-pinned and stay on the laptop).
#
# Usage:
#   ./scripts/run_cloud_golden.sh              # parallel (needs pytest-xdist)
#   PARALLEL=0 ./scripts/run_cloud_golden.sh   # serial — use this the FIRST time to confirm
#                                              # cross-OS parity before trusting concurrency
set -euo pipefail
cd "$(dirname "$0")/.."

# shellcheck disable=SC1091
[ -f .venv/bin/activate ] && source .venv/bin/activate

# -k expression: the OS-independent fingerprint scenarios, EXCLUDING two whose fingerprints carry
# cross-OS-sensitive fields (see CLOUD_SETUP.md "cross-OS caveats"): save_session pins per-cell cell-area
# (float64 hashed by raw bytes; ~1e-15 BLAS drift in the landmark-fit um_per_px flips the sha) and zoom_lod
# pins view_range (napari canvas geometry — the y-extent depends on the widget height, which differs
# Windows-vs-Linux). Those 2 stay WINDOWS-PINNED for now; the other 9 fingerprints match byte-for-byte
# cross-OS. TODO(cloud): round-hash float ARRAY fingerprints (like the scalar path already does) so
# save_session's area becomes cross-OS-robust and can rejoin the cloud set; view_range is genuine layout.
SELECT="${SELECT:-fingerprint and not save_session and not zoom_lod}"
PARALLEL="${PARALLEL:-1}"
XDIST=()
if [ "${PARALLEL}" != "0" ]; then
  XDIST=(-n "${N:-4}")                  # 4 concurrent boots; 32 GB comfortably holds 5-6
fi

# xvfb-run gives napari a real (virtual) GL context via Mesa llvmpipe — the app needs GL to
# construct napari.Viewer() regardless of scenario, and Linux 'offscreen' won't reliably provide it.
echo ">> RAMAN_GUI_GOLDEN=1  select='-k ${SELECT}'  parallel=${PARALLEL}"
RAMAN_GUI_GOLDEN=1 xvfb-run -a \
  python -m pytest src/test_gui_golden.py -k "${SELECT}" "${XDIST[@]}" -q

# PARITY NOTE: these fingerprints hash little-endian x86-64 array content, so they should match the
# Windows-blessed goldens exactly. If a scenario that touches PCA/BLAS floats drifts by ~1e-15, add a
# per-field tolerance for THAT scenario only — do not loosen the acquisition/export fingerprints.
