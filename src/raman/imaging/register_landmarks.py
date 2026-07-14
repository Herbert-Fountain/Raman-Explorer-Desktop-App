"""
register_landmarks.py — interactive landmark picker for Raman ↔ Fluorescence
registration. Mirrors the Mouse Ovary sibling project's approach: human picks
matched landmarks; closed-form complex-LSQ similarity fits the transform.

What it does
------------
* Left panel  : Raman band image (CH-stretch by default — strongest cellular band).
* Right panel : Fluorescence image (BF by default; DAPI optional via --target).
* You click pairs of corresponding features. Required order is LEFT then RIGHT
  for each pair; the picker shows numbered markers so you can verify alignment
  as you go.
* After ≥3 pairs, press 'f' to fit and warp. The script saves:
    data/interim/<map_id>/landmarks.json
    data/interim/<map_id>/registration.json
    data/interim/<map_id>/raman_band_in_fl_frame.npy
  and a quick-look overlay figure at
    reports/figures/<map_id>/overlay/raman_on_fl.png

Keys
----
  click (left)   place next landmark
  u              undo last placed landmark
  c              clear all landmarks
  x              toggle x-flip on source (Raman) — for handedness mismatch
  y              toggle y-flip on source
  f              fit similarity + warp + save outputs + render overlay
  q / close      quit

Replay (no clicking):
  python src/register_landmarks.py --config configs/config.yaml --landmarks <path>
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional

import numpy as np
if __package__ in (None, ""):   # run as a script (`python src/raman/imaging/register_landmarks.py`), not `python -m`
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # -> src/ (contains raman/)
from raman.core import app_config
from PIL import Image

import matplotlib
import matplotlib.pyplot as plt
from matplotlib.widgets import Button

from raman.session.raman_io import load_interim
from raman.session.bands import band_image
from raman.imaging.registration import (
    Similarity, fit_similarity, apply_similarity, residuals,
    warp_image_into_target_frame, make_alpha_overlay,
)


# ---------------------------------------------------------------------------- #
# Image loading + display helpers
# ---------------------------------------------------------------------------- #
def _percentile_clip(img: np.ndarray, lo: float = 1.0, hi: float = 99.5) -> np.ndarray:
    """Map an arbitrary-range 2D image into [0, 1] for display."""
    a = img.astype(np.float64)
    vmin = np.nanpercentile(a, lo); vmax = np.nanpercentile(a, hi)
    if vmax <= vmin:
        return np.zeros_like(a)
    return np.clip((a - vmin) / (vmax - vmin), 0.0, 1.0)


def load_image(path: Path) -> np.ndarray:
    """Load TIFF or PNG into a 2D float image. RGB → luminance, RGBA → drop alpha."""
    im = Image.open(path)
    a = np.asarray(im)
    if a.ndim == 3:
        if a.shape[2] >= 3:
            # ITU-R BT.601 luminance — preserves morphology better than naive mean
            a = 0.299 * a[..., 0] + 0.587 * a[..., 1] + 0.114 * a[..., 2]
        else:
            a = a[..., 0]
    return a.astype(np.float64)


# ---------------------------------------------------------------------------- #
# Picker state
# ---------------------------------------------------------------------------- #
class LandmarkPicker:
    """Two-axes matplotlib picker. Click pairs of points (left then right)."""

    def __init__(self, src_img: np.ndarray, dst_img: np.ndarray,
                 src_label: str = "Source (Raman)", dst_label: str = "Target (FL)",
                 src_cmap: str = "magma", dst_cmap: str = "gray"):
        self.src_img = src_img
        self.dst_img = dst_img
        self.src_pts: list[tuple[float, float]] = []
        self.dst_pts: list[tuple[float, float]] = []
        self.next_side: str = "src"     # which panel the NEXT click goes to
        self.flip_axis: Optional[str] = None
        self._fit_callback = None       # set by run()

        self.fig, (self.ax_src, self.ax_dst) = plt.subplots(1, 2, figsize=(13.5, 6.5))
        self.fig.subplots_adjust(left=0.04, right=0.99, top=0.92, bottom=0.10, wspace=0.08)

        self._im_src = self.ax_src.imshow(_percentile_clip(src_img), cmap=src_cmap,
                                          origin="upper", interpolation="nearest")
        self._im_dst = self.ax_dst.imshow(_percentile_clip(dst_img), cmap=dst_cmap,
                                          origin="upper", interpolation="bilinear")
        for ax, lbl in [(self.ax_src, src_label), (self.ax_dst, dst_label)]:
            ax.set_title(lbl, fontsize=10)
            ax.set_xticks([]); ax.set_yticks([])

        self._scat_src = self.ax_src.scatter([], [], s=60, facecolor="none",
                                             edgecolor="cyan", linewidths=1.5, zorder=5)
        self._scat_dst = self.ax_dst.scatter([], [], s=60, facecolor="none",
                                             edgecolor="cyan", linewidths=1.5, zorder=5)
        self._txt_src: list = []
        self._txt_dst: list = []

        self.status = self.fig.text(0.5, 0.02, "", ha="center", va="bottom",
                                    fontsize=10, color="0.15")
        self._refresh_status()

        self.fig.canvas.mpl_connect("button_press_event", self._on_click)
        self.fig.canvas.mpl_connect("key_press_event", self._on_key)

    def _refresh_status(self):
        n = min(len(self.src_pts), len(self.dst_pts))
        side = "LEFT (source)" if self.next_side == "src" else "RIGHT (target)"
        flip = self.flip_axis or "none"
        self.status.set_text(
            f"paired landmarks: {n}    next click → {side}    "
            f"source flip: {flip}    [u]ndo  [c]lear  [x]/[y] flip  [f]it+save  [q]uit"
        )
        self.fig.canvas.draw_idle()

    def _redraw_markers(self):
        if self.src_pts:
            arr = np.asarray(self.src_pts)
            self._scat_src.set_offsets(arr)
        else:
            self._scat_src.set_offsets(np.empty((0, 2)))
        if self.dst_pts:
            arr = np.asarray(self.dst_pts)
            self._scat_dst.set_offsets(arr)
        else:
            self._scat_dst.set_offsets(np.empty((0, 2)))
        for t in self._txt_src: t.remove()
        for t in self._txt_dst: t.remove()
        self._txt_src = []; self._txt_dst = []
        for i, (x, y) in enumerate(self.src_pts):
            self._txt_src.append(self.ax_src.text(x + 1, y - 1, str(i + 1),
                                                  color="cyan", fontsize=9, weight="bold"))
        for i, (x, y) in enumerate(self.dst_pts):
            self._txt_dst.append(self.ax_dst.text(x + 4, y - 4, str(i + 1),
                                                  color="cyan", fontsize=9, weight="bold"))
        self.fig.canvas.draw_idle()

    def _on_click(self, ev):
        if ev.inaxes is None or ev.xdata is None:
            return
        x, y = float(ev.xdata), float(ev.ydata)
        if ev.inaxes is self.ax_src:
            if self.next_side != "src":
                self.status.set_text("⚠ next click should be on the RIGHT panel — ignored")
                self.fig.canvas.draw_idle(); return
            self.src_pts.append((x, y)); self.next_side = "dst"
        elif ev.inaxes is self.ax_dst:
            if self.next_side != "dst":
                self.status.set_text("⚠ next click should be on the LEFT panel — ignored")
                self.fig.canvas.draw_idle(); return
            self.dst_pts.append((x, y)); self.next_side = "src"
        else:
            return
        self._redraw_markers(); self._refresh_status()

    def _on_key(self, ev):
        if ev.key == "u":
            if self.next_side == "src" and self.dst_pts:
                self.dst_pts.pop(); self.next_side = "dst"
            elif self.src_pts:
                self.src_pts.pop(); self.next_side = "src"
            self._redraw_markers(); self._refresh_status()
        elif ev.key == "c":
            self.src_pts.clear(); self.dst_pts.clear(); self.next_side = "src"
            self._redraw_markers(); self._refresh_status()
        elif ev.key == "x":
            self.flip_axis = None if self.flip_axis == "x" else "x"
            self._refresh_status()
        elif ev.key == "y":
            self.flip_axis = None if self.flip_axis == "y" else "y"
            self._refresh_status()
        elif ev.key == "f":
            n = min(len(self.src_pts), len(self.dst_pts))
            if n < 3:
                self.status.set_text(f"need ≥3 paired landmarks; have {n}")
                self.fig.canvas.draw_idle(); return
            if self._fit_callback is not None:
                self._fit_callback(np.asarray(self.src_pts[:n]),
                                   np.asarray(self.dst_pts[:n]),
                                   self.flip_axis)
        elif ev.key == "q":
            plt.close(self.fig)

    def run(self, fit_cb):
        self._fit_callback = fit_cb
        plt.show()


# ---------------------------------------------------------------------------- #
# Configuration helpers
# ---------------------------------------------------------------------------- #
def resolve_paths(cfg: dict, root: Path) -> dict:
    """Pull file paths from the registration: block in config.yaml, with
    sensible defaults if the block is absent."""
    rcfg = cfg.get("registration", {}) or {}
    raw_dir = root / cfg["paths"]["raw_dir"]
    interim_dir = root / cfg["paths"]["interim_dir"]
    reports_dir = root / cfg["paths"]["reports_dir"]
    map_id = cfg["maps"][0]["id"]

    fl_dir = raw_dir / rcfg.get("fl_dir",
        "Fluorescence Counter Images/260526_081658_IMM Session/260526_092800_A1 20X PL FL")
    fl_bf = fl_dir / rcfg.get("fl_bf_name", "A1_-1_1_1_Bright Field_001.tif")
    fl_dapi = fl_dir / rcfg.get("fl_dapi_name", "A1_-1_2_1_DAPI_001.tif")
    witec_bf = raw_dir / rcfg.get("witec_bf",
        "Bright Field of Mapped Huh7 Cells Image.png")

    return {
        "map_id": map_id,
        "fl_bf": fl_bf, "fl_dapi": fl_dapi, "witec_bf": witec_bf,
        "interim_map_dir": interim_dir / map_id,
        "fig_dir": reports_dir / "figures" / map_id / "overlay",
    }


# ---------------------------------------------------------------------------- #
# Fit / warp / save / render
# ---------------------------------------------------------------------------- #
def do_fit_and_save(src_pts: np.ndarray, dst_pts: np.ndarray,
                    flip_axis: Optional[str],
                    src_img: np.ndarray, dst_img: np.ndarray,
                    dapi_img: Optional[np.ndarray],
                    paths: dict, band_cfg: dict) -> None:
    H, W = src_img.shape
    # source_size follows the unified (H, W) = ndarray.shape convention (D3, 2026-07-14),
    # matching _apply_flip / apply_similarity / warp_image_into_target_frame.
    t = fit_similarity(src_pts, dst_pts, flip_axis=flip_axis, source_size=(H, W))
    resid = residuals(t, src_pts, dst_pts)

    out = paths["interim_map_dir"]; out.mkdir(parents=True, exist_ok=True)
    figd = paths["fig_dir"]; figd.mkdir(parents=True, exist_ok=True)

    with (out / "landmarks.json").open("w") as f:
        json.dump({"src_pts": src_pts.tolist(), "dst_pts": dst_pts.tolist(),
                   "flip_axis": flip_axis,
                   "src_image_size": [int(W), int(H)],
                   "dst_image_size": [int(dst_img.shape[1]), int(dst_img.shape[0])]},
                  f, indent=2)
    with (out / "registration.json").open("w") as f:
        json.dump({"similarity": t.to_dict(),
                   "n_landmarks": int(len(src_pts)),
                   "residual_px": [float(r) for r in resid],
                   "rms_residual_px": float(np.sqrt((resid ** 2).mean())),
                   "band": dict(band_cfg)}, f, indent=2)

    warped = warp_image_into_target_frame(src_img, t, dst_img.shape, order=1,
                                          mode="constant", cval=np.nan)
    np.save(out / "raman_band_in_fl_frame.npy", warped.astype(np.float32))

    # Quick-look overlays --------------------------------------------------------
    dst_disp_bf = _percentile_clip(dst_img)
    base_bf_rgb = np.stack([dst_disp_bf, dst_disp_bf, dst_disp_bf], axis=-1)
    overlay_bf = make_alpha_overlay(base_bf_rgb, warped, color=(1.0, 0.0, 1.0),
                                    alpha_scale=0.65)
    fig, ax = plt.subplots(1, 2, figsize=(14, 7))
    ax[0].imshow(base_bf_rgb, interpolation="bilinear")
    ax[0].scatter(dst_pts[:, 0], dst_pts[:, 1], facecolor="none", edgecolor="cyan",
                  s=60, linewidths=1.5)
    mapped = apply_similarity(t, src_pts)
    ax[0].scatter(mapped[:, 0], mapped[:, 1], marker="x", c="yellow", s=40, linewidths=1.5)
    ax[0].set_title(f"FL BF — clicked dst (cyan) vs mapped src (yellow x)\n"
                    f"RMS resid = {np.sqrt((resid**2).mean()):.2f} FL px", fontsize=10)
    ax[0].set_xticks([]); ax[0].set_yticks([])
    ax[1].imshow(overlay_bf, interpolation="bilinear")
    ax[1].set_title(f"Raman band ({band_cfg['name']}, {band_cfg['center']}±{band_cfg['hw']} cm⁻¹) "
                    f"on FL BF (magenta α)", fontsize=10)
    ax[1].set_xticks([]); ax[1].set_yticks([])
    fig.tight_layout()
    fig.savefig(figd / "raman_on_fl_bf.png", dpi=150); plt.close(fig)

    if dapi_img is not None:
        dapi_disp = _percentile_clip(dapi_img, 1.0, 99.5)
        base_dapi_rgb = np.stack([np.zeros_like(dapi_disp), np.zeros_like(dapi_disp),
                                  dapi_disp], axis=-1)
        overlay_dapi = make_alpha_overlay(base_dapi_rgb, warped, color=(1.0, 0.55, 0.0),
                                          alpha_scale=0.65)
        fig, ax = plt.subplots(figsize=(8, 8))
        ax.imshow(overlay_dapi, interpolation="bilinear")
        ax.set_title(f"DAPI (blue) + Raman {band_cfg['name']} (orange α) — FL frame",
                     fontsize=10)
        ax.set_xticks([]); ax.set_yticks([])
        fig.tight_layout()
        fig.savefig(figd / "raman_on_dapi.png", dpi=150); plt.close(fig)

    print(f"\n=== fit complete ===")
    print(f"  scale       = {t.scale:.4f} FL-px / Raman-px")
    print(f"  rotation    = {t.rotation_deg:+.3f} deg")
    print(f"  translation = ({t.b.real:+.1f}, {t.b.imag:+.1f}) FL px")
    print(f"  flip_axis   = {t.flip_axis}")
    print(f"  RMS residual= {np.sqrt((resid**2).mean()):.3f} FL px  "
          f"(per-landmark: {[f'{r:.2f}' for r in resid]})")
    print(f"  outputs:")
    print(f"    {out / 'landmarks.json'}")
    print(f"    {out / 'registration.json'}")
    print(f"    {out / 'raman_band_in_fl_frame.npy'}")
    print(f"    {figd / 'raman_on_fl_bf.png'}")
    if dapi_img is not None:
        print(f"    {figd / 'raman_on_dapi.png'}")


# ---------------------------------------------------------------------------- #
# Top-level driver
# ---------------------------------------------------------------------------- #
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/config.yaml")
    ap.add_argument("--target", choices=["bf", "dapi"], default="bf",
                    help="which FL image to register against (BF is the recommended "
                         "channel for landmarking since both modalities have BF)")
    ap.add_argument("--band-name", default="CH stretch",
                    help="which sanity_bands entry to use as the Raman source image")
    ap.add_argument("--landmarks", default=None,
                    help="replay mode: path to a landmarks.json — fits and warps without UI")
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    root = cfg_path.parent.parent
    cfg = app_config.load_config(cfg_path)   # D1b: UTF-8 read + fail-fast validation (was yaml.safe_load)
    paths = resolve_paths(cfg, root)

    rmap, _ = load_interim(root / cfg["paths"]["interim_dir"], paths["map_id"])
    band_cfg = next((b for b in cfg["sanity_bands"] if b["name"] == args.band_name),
                    cfg["sanity_bands"][-1])
    raman_img = band_image(rmap, float(band_cfg["center"]), float(band_cfg["hw"]),
                           subtract_bg=True)
    # Save the band image used as the registration source (handy for downstream scripts)
    np.save(paths["interim_map_dir"] / "raman_band_image.npy", raman_img.astype(np.float32))

    target_path = paths["fl_bf"] if args.target == "bf" else paths["fl_dapi"]
    print(f"loading FL target: {target_path}")
    dst_img = load_image(target_path)
    print(f"loaded {dst_img.shape}")
    dapi_img = load_image(paths["fl_dapi"]) if paths["fl_dapi"].exists() else None

    if args.landmarks:
        with open(args.landmarks) as f:
            lm = json.load(f)
        src_pts = np.asarray(lm["src_pts"]); dst_pts = np.asarray(lm["dst_pts"])
        flip = lm.get("flip_axis")
        do_fit_and_save(src_pts, dst_pts, flip, raman_img, dst_img, dapi_img,
                        paths, band_cfg)
        return

    picker = LandmarkPicker(
        raman_img, dst_img,
        src_label=f"Raman {band_cfg['name']} (CH integral, {band_cfg['center']}±{band_cfg['hw']} cm⁻¹)",
        dst_label=f"FL {args.target.upper()}  ({target_path.name})",
    )
    picker.run(lambda s, d, f: do_fit_and_save(s, d, f, raman_img, dst_img, dapi_img,
                                               paths, band_cfg))


if __name__ == "__main__":
    main()
