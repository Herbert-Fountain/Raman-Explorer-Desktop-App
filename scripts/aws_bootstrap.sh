#!/usr/bin/env bash
# One-time bootstrap for the AWS Linux golden box (see docs/CLOUD_SETUP.md).
# Installs the headless GL stack + Python 3.14 + the repo + CPU deps, and pulls the
# session bundle the golden loads (which is NOT in git). Safe to paste into the EC2
# "User data" field, or run by hand after SSHing in. Idempotent-ish; re-runnable.
set -euo pipefail

REPO_URL="https://github.com/Herbert-Fountain/Raman-Explorer-Desktop-App.git"
REPO_DIR="${HOME}/raman"
SESSION_S3="${SESSION_S3:-s3://raman-explorer-sessions/Save_Session_21_Date_7_7_26.zip}"
SESSION_DST="data/targeting/sessions/Save_Session_21_Date_7_7_26.zip"

echo ">> apt: headless GL (Mesa llvmpipe) + Xvfb + Qt/PySide6 runtime libs + Python 3.14"
sudo apt-get update
sudo apt-get install -y --no-install-recommends \
  xvfb libgl1-mesa-dri libglx-mesa0 libegl1 libgl1 libglib2.0-0 libdbus-1-3 \
  libxkbcommon0 libfontconfig1 libfreetype6 libx11-6 libxext6 libxrender1 \
  libxcb-cursor0 libxcb-xinerama0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 \
  libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-xkb1 libxkbcommon-x11-0 \
  git awscli python3.14 python3.14-venv python3-pip
# NOTE: the golden runs the app on the NATIVE (xcb/X11) platform under Xvfb, NOT the offscreen
# platform the fast suite/CI use — so it needs the full Qt6-xcb runtime set above. Qt 6.5+ in
# particular requires libxcb-cursor0 or the xcb platform plugin aborts (SIGABRT) at startup.

echo ">> clone / update the repo"
if [ -d "${REPO_DIR}/.git" ]; then
  git -C "${REPO_DIR}" pull --ff-only
else
  git clone "${REPO_URL}" "${REPO_DIR}"
fi
cd "${REPO_DIR}"

echo ">> python venv + deps (CPU torch via the PyTorch CPU index)"
python3.14 -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
pip install --upgrade pip
pip install --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.txt
# pytest-xdist enables concurrent scenarios in run_cloud_golden.sh (not in requirements.txt yet).
pip install pytest-xdist

echo ">> fetch the session bundle the golden loads (IAM role must grant S3 read)"
mkdir -p "$(dirname "${SESSION_DST}")"
if [ ! -f "${SESSION_DST}" ]; then
  aws s3 cp "${SESSION_S3}" "${SESSION_DST}"
fi

echo ">> done. Next: ./scripts/run_cloud_golden.sh"
