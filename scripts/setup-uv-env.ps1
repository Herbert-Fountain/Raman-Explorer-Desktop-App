<#
.SYNOPSIS
  Create/refresh this project's uv virtual environment the RIGHT way, including the
  CUDA build of PyTorch. Run once per worktree; uv's global cache makes every run
  after the first near-instant (packages hardlink from cache, no re-download).

.DESCRIPTION
  Why this script exists: `uv pip install -r requirements.txt` alone installs the
  WRONG torch. requirements.txt pins `torch==2.11.0`, but the working environment is
  the CUDA build `2.11.0+cu128`, which is NOT on the default PyPI index — it lives on
  the PyTorch index. A plain install pulls the CPU wheel, which on this project's GPU
  (RTX 5090 Laptop = Blackwell / sm_120) does not just run slow, it fails to run on the
  GPU at all. So torch MUST be installed from the cu128 index FIRST; then the rest of
  requirements.txt resolves from PyPI (torch is already satisfied and is not touched).

  Prerequisites: uv (https://astral.sh/uv) and Python 3.14.x available to uv.

.NOTES
  Keep TORCH_SPEC / TORCH_INDEX in sync with requirements.txt (the torch pin) and your
  GPU's required CUDA version. cu128 = CUDA 12.8, required by Blackwell GPUs.
#>
[CmdletBinding()]
param(
    [string]$Python     = "3.14.3",
    [string]$TorchSpec  = "torch==2.11.0",
    [string]$TorchIndex = "https://download.pytorch.org/whl/cu128"
)
$ErrorActionPreference = "Stop"

# Run from the repo root regardless of where the script is invoked.
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo
Write-Host "Setting up uv environment in: $repo" -ForegroundColor Cyan

# 1. venv (pinned Python). uv recreates .venv if it already exists.
uv venv --python $Python

$py = Join-Path $repo ".venv\Scripts\python.exe"

# 2. torch FIRST, from the CUDA index (see .DESCRIPTION).
Write-Host "Installing $TorchSpec from $TorchIndex (one-time ~3 GB; cached after)…" -ForegroundColor Cyan
uv pip install --python $py --index-url $TorchIndex $TorchSpec

# 3. everything else from PyPI; torch is already satisfied and left as the cu128 build.
Write-Host "Installing the rest of requirements.txt from PyPI…" -ForegroundColor Cyan
uv pip install --python $py -r requirements.txt

# 4. verify the GPU build actually took.
Write-Host "Verifying torch + CUDA…" -ForegroundColor Cyan
& $py -c "import torch; assert torch.cuda.is_available(), 'CUDA NOT available - wrong torch wheel'; print('OK: torch', torch.__version__, '| CUDA', torch.version.cuda, '|', torch.cuda.get_device_name(0))"

Write-Host "`nDone. Activate with:  .venv\Scripts\activate" -ForegroundColor Green
Write-Host "Or run tools directly, e.g.:  uv run --python .venv\Scripts\python.exe pytest src" -ForegroundColor Green
