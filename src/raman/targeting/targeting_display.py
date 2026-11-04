"""targeting_display.py — TargetingWindow.DisplayMixin: Pure view controls: BF/FL display, brightness/contrast, opacity/color, layer toggles, LOD/zoom, rotate/flip, scale-bar style.

Extracted from the TargetingWindow god-class (E14). Methods moved VERBATIM; mixed into
TargetingWindow via the class bases, so `self` and cross-subsystem calls resolve via the MRO.
Shared module globals (helpers, constants, _tgeo, _logger) come from targeting_common."""
from __future__ import annotations

from raman.targeting.targeting_common import (
    _logger,
    _DOT_TARGET_SCREEN_PX,
    _DOT_CELL_FRACTION_CAP,
    _EXCL_PURPLE,
    _REGION_GREY,
    _FL_COLORS,
    default_opacity,
)


from typing import TYPE_CHECKING as _TC   # D6: declared mixin surface (targeting_surface)
if _TC:  # runtime base stays object -> MRO/behaviour unchanged; mypy sees the full self-surface
    from raman.targeting.targeting_surface import _TargetingSurface as _Base
else:
    _Base = object


def _bf_gray_f32(img):
    """Collapse a brightfield read to ONE float32 (H, W) grayscale: the mean over
    the last axis for a channels-last (H, W, C) image, a plain cast for anything
    else. Bit-identical to the `img.mean(axis=-1, dtype=np.float32)` it replaced.

    Chained accumulation, NOT `.mean(axis=-1)`: on a channels-last image the
    channel axis is the FASTEST-VARYING one (stride == itemsize), and numpy's
    reduction over it degrades into a C-element strided inner loop with no
    vectorisation — 5.6 s on Herb's real 828 Mpx RGB mosaic vs 2.1 s here (2.6x;
    3.4x at 144 Mpx). Same hazard, same fix, as fl_channels.collapse_single_stain.
    NOTE the win is a property of the LAYOUT, not of the code: it disappears if
    the brightfield ever arrives channel-FIRST.

    Bit-identity is not luck. For C < 8, numpy's pairwise summation is a plain
    left-to-right loop from 0.0, so its float32 sum IS ((a0+a1)+a2) — exactly the
    chain below — and the final divide is the same float32 op. At C >= 8 numpy
    switches to 8-way blocked partial sums, a DIFFERENT summation order, so those
    (and the degenerate C == 0) keep the original reduction rather than risk a
    last-bit change on the path that feeds every downstream figure.

    Exactly one (H, W) float32 buffer is allocated: `+=` casts each uint8/uint16
    channel through the ufunc's small internal buffer, never a full (H, W, C)
    float32 intermediate — which on the 828 Mpx mosaic would be ~10 GB."""
    import numpy as _np
    arr = _np.asarray(img)
    if arr.ndim != 3:
        return arr.astype(_np.float32)
    n = arr.shape[-1]
    if n == 0 or n >= 8:
        return arr.mean(axis=-1, dtype=_np.float32)
    out = arr[..., 0].astype(_np.float32)      # the one buffer …
    for i in range(1, n):
        out += arr[..., i]                     # … accumulated into in place
    out /= n
    return out


def _wells_of_a_plate(plate):
    """The well ids ``plate`` is drawn on, row-major; the grid a new experiment starts on when there is no
    plate at all (a window with no controller), since that is the experiment the answer would be filed in."""
    from raman.session.experiment import plate_well_ids
    from raman.session.plate_layout import NEW_EXPERIMENT_LAYOUT
    return plate_well_ids(plate) if plate is not None else NEW_EXPERIMENT_LAYOUT.well_ids()


class DisplayMixin(_Base):
    def _update_dot_sizes(self, *_args):
        vb = self._plot.getViewBox()
        try:
            px_per_screen = float(vb.viewPixelSize()[0])  # data units / screen px
        except Exception:
            return
        if px_per_screen <= 0:
            return
        avg_diam = self._state.get("avg_cell_diam_px") or self._default_cell_diam_px()
        cap_data = _DOT_CELL_FRACTION_CAP * avg_diam
        size_data = min(cap_data, _DOT_TARGET_SCREEN_PX * px_per_screen)
        self._cells_item.setSize(size_data)
        self._blanks_item.setSize(size_data)

    def _fl_overview_visible(self, cid) -> bool:
        """Whether color ``cid``'s FL OVERVIEW should show right now: that color's toggle is on, its
        image is drawn, and the full-res detail is NOT covering the viewport (when it is, the overview
        is hidden so that color's two semi-transparent layers do not stack into a darker patch)."""
        item = self._fl_items.get(cid)
        tgl = self._tgl_fl_channels.get(cid)
        return (item is not None and tgl is not None and tgl.isChecked()
                and getattr(item, "image", None) is not None
                and self._lod_detail_region["box"] is None)

    def _clear_lod_detail(self) -> None:
        """Drop the full-res detail overlays (bright field AND every fluorescence color) and fall back
        to the overviews — each color's overview returns to view because its detail no longer covers it."""
        self._bf_detail.clear()
        for _det in self._fl_details.values():
            _det.clear()
        self._lod_detail_region["box"] = None
        for _cid, _item in self._fl_items.items():
            _item.setVisible(self._fl_overview_visible(_cid))

    def _fl_offset(self, cid):
        """Color ``cid``'s FL-to-BF alignment nudge as (dx, dy) ints, in full-res pixels. That color's
        overlay (overview AND zoom-in detail) is drawn shifted by this, and its readout sampling is
        shifted to match (the 2026-08-06 sign convention, now per color). (0, 0) is identity, and is
        what a color with no record reports."""
        from raman.imaging import fl_slots as _fls
        ch = _fls.channel(self._state.get("fl") or {}, cid)
        off = (ch or {}).get("offset") or (0, 0)
        try:
            return int(off[0]), int(off[1])
        except (TypeError, ValueError, IndexError):
            return 0, 0

    def _fl_item_pair(self, cid):
        """(overview ImageItem, zoom-detail ImageItem) of color ``cid``."""
        return self._fl_items[cid], self._fl_details[cid]

    def _composite_fl_detail(self, cx0, cy0, cx1, cy1, rect, cids=None) -> None:
        """Crop each loaded color's full-res plane for the same region as the bright-field detail onto
        that color's detail item, so fluorescence sharpens on zoom exactly like the bright field — with
        that color's LUT, that color's own opacity, that color's levels and that color's offset — and hide
        that color's overview while its detail covers the viewport. ``cids`` limits the work to some
        colors (the one just drawn); None means every color. A color with no plane gets its detail
        cleared and its overview hidden: it has nothing to show."""
        import numpy as _np
        from raman.imaging import fl_slots as _fls
        fl = self._state.get("fl") or {}
        for _slot in _fls.SLOTS:
            if cids is not None and _slot.cid not in cids:
                continue
            item, detail = self._fl_item_pair(_slot.cid)
            plane = _fls.plane(fl, _slot.cid)
            if plane is None:
                detail.clear()
                item.setVisible(False)
                continue
            fcrop = _np.asarray(plane)[cy0:cy1, cx0:cx1]
            lv = getattr(item, "levels", None)
            if lv is not None:
                detail.setImage(fcrop, levels=(float(lv[0]), float(lv[1])), autoLevels=False)
            else:
                detail.setImage(fcrop, autoLevels=False)
            _dx, _dy = self._fl_offset(_slot.cid)
            detail.setRect(rect.translated(_dx, _dy) if (_dx or _dy) else rect)
            detail.setLookupTable(self._fl_lut(_slot.key))
            detail.setOpacity(self._opacity_of("fl" + _slot.cid))
            detail.setVisible(self._tgl_fl_channels[_slot.cid].isChecked())
            item.setVisible(False)      # this color's detail covers the viewport → don't double-draw it

    @staticmethod
    def _centered_prefetch_box(x0, y0, x1, y1, W, H, crop_max):
        """A large full-res crop, side ``crop_max`` (or the whole image if smaller), CENTERED on the
        viewport ``[x0,x1]×[y0,y1]`` and clamped inside the ``W×H`` image.

        Prefetching this instead of a viewport-hugging crop is what makes click-drag panning smooth:
        the loaded region extends far beyond the view, so an ordinary drag stays INSIDE the already-
        loaded full-res pixels rather than sliding onto the coarse overview and triggering a reload. The
        box always covers the viewport (``crop_max`` is larger than the zoom threshold that enables
        detail at all), so the returned crop can never be smaller than what is on screen."""
        cw = min(int(crop_max), int(W))
        ch = min(int(crop_max), int(H))
        ccx = (int(x0) + int(x1)) // 2
        ccy = (int(y0) + int(y1)) // 2
        cx0 = min(max(0, ccx - cw // 2), max(0, int(W) - cw))
        cy0 = min(max(0, ccy - ch // 2), max(0, int(H) - ch))
        return int(cx0), int(cy0), int(cx0 + cw), int(cy0 + ch)

    def _lod_update_single(self):
        """Detail layer for a single in-memory pre-stitched TIFF: when zoomed
        in past a threshold, crop the visible region from the full-res arrays
        (the bright field AND every loaded fluorescence color) onto _bf_detail
        and each color's detail item so native pixels show through the
        downsampled overviews; clear them when zoomed out. No-op until a big BF
        (overview downsample factor > 1) is loaded.

        To keep panning sharp, the crop covers the viewport PLUS a margin, and
        a re-crop is skipped entirely while the viewport stays inside the
        already-loaded crop — so short drags never flash the blurry overview."""
        import numpy as _np
        from qtpy.QtCore import QRectF as _QRectF_lod
        full = self._state.get("bf_img")
        ds = self._state.get("bf_overview_ds", 1)
        if full is None or ds <= 1:
            self._clear_lod_detail()
            return
        try:
            H, W = int(full.shape[0]), int(full.shape[1])
            (vx0, vx1), (vy0, vy1) = self._plot.getViewBox().viewRange()
            x0 = max(0, int(vx0)); y0 = max(0, int(vy0))
            x1 = min(W, int(_np.ceil(vx1))); y1 = min(H, int(_np.ceil(vy1)))
            vw = x1 - x0; vh = y1 - y0
            DETAIL_MAX = 4000     # only crop once the view is small/cheap enough
            if vw <= 1 or vh <= 1 or max(vw, vh) > DETAIL_MAX:
                self._clear_lod_detail()
                return
            # Already-loaded native pixels cover the viewport → nothing to do.
            # A crop stays valid for any sub-view of the region it covers, so
            # small pans (and zoom-ins) reuse it instead of flashing the
            # overview — this is what removes the blur on a short drag.
            box = self._lod_detail_region["box"]
            if (box is not None and self._bf_detail.isVisible()
                    and box[0] <= x0 and box[1] <= y0
                    and box[2] >= x1 and box[3] >= y1):
                return
            # Prefetch a LARGE region CENTERED on the viewport, not a viewport-hugging crop: an
            # ordinary click-drag then stays inside the already-loaded full-res pixels instead of
            # sliding onto the coarse overview and re-loading when it stops. CROP_MAX bounds the one-time
            # upload and the GPU texture (8192 is within every modern GPU's max texture size).
            CROP_MAX = 8192
            cx0, cy0, cx1, cy1 = self._centered_prefetch_box(x0, y0, x1, y1, W, H, CROP_MAX)
            crop = full[cy0:cy1, cx0:cx1]
            lv = getattr(self._bf_item, "levels", None)
            _rect = _QRectF_lod(float(cx0), float(cy0), float(cx1 - cx0), float(cy1 - cy0))
            if lv is not None:
                self._bf_detail.setImage(crop, levels=(float(lv[0]), float(lv[1])),
                                    autoLevels=False)
            else:
                self._bf_detail.setImage(crop, autoLevels=False)
            self._bf_detail.setRect(_rect)
            self._bf_detail.setVisible(self._tgl_bf.isChecked())
            self._lod_detail_region["box"] = (cx0, cy0, cx1, cy1)
            self._composite_fl_detail(cx0, cy0, cx1, cy1, _rect)   # sharpen the FL for the same region
        except Exception as _exc:
            _logger.debug(f"[LOD-single] detail skipped: {_exc}")
            self._clear_lod_detail()

    def _lod_update(self):
        """When a stitched mosaic is loaded and the user zooms in past a
        threshold, composite full-resolution pixels for the visible region
        from the original tiles and show them over the overview. Cleared
        (overview only) when zoomed out or no mosaic is loaded."""
        import numpy as _np
        from qtpy.QtCore import QRectF as _QRectF_lod
        st = self._state.get("stitch")
        if not st or not st.get("plan"):
            self._lod_update_single()      # single pre-stitched TIFF detail path
            return
        try:
            import tifffile as _tff3
            plan = st["plan"]; fac = st["overview_factor"]; bfk = st["bf_channel"]
            tw, th = plan["tw"], plan["th"]; W, H = plan["W"], plan["H"]
            (vx0, vx1), (vy0, vy1) = self._plot.getViewBox().viewRange()
            fx0 = max(0.0, vx0 * fac); fy0 = max(0.0, vy0 * fac)
            fx1 = min(float(W), vx1 * fac); fy1 = min(float(H), vy1 * fac)
            vw = fx1 - fx0; vh = fy1 - fy0
            DETAIL_MAX = 5000  # full-res px; only load detail when zoomed in
            if vw <= 1 or vh <= 1 or max(vw, vh) > DETAIL_MAX:
                self._bf_detail.clear()
                return
            fx0i = int(fx0); fy0i = int(fy0)
            fx1i = int(_np.ceil(fx1)); fy1i = int(_np.ceil(fy1))
            cw = fx1i - fx0i; ch = fy1i - fy0i
            crop = _np.zeros((ch, cw), _np.uint16)
            paths = plan["tiles"][bfk]; pos = plan["pos"]
            # Flat-field (lazy-computed once + cached) flattens per-tile
            # vignette; placing only each tile's non-overlapping CORE trims
            # the vignette-darkened borders so tiles abut without a seam.
            ff = st.get("flatfield")
            if ff is None and not st.get("_ff_tried"):
                st["_ff_tried"] = True
                try:
                    from raman.imaging import stitch_montage as _sm3
                    ff = _sm3.estimate_flatfield(plan, bfk, sample=80)
                    st["flatfield"] = ff
                except Exception as _ffe:
                    _logger.debug(f"[LOD] flat-field skipped: {_ffe}")
            for idx, (tx, ty) in pos.items():
                if idx not in paths:
                    continue
                if tx + tw <= fx0i or tx >= fx1i or ty + th <= fy0i or ty >= fy1i:
                    continue
                img = _tff3.imread(paths[idx])
                if ff is not None:
                    img = _np.clip(img.astype(_np.float32)
                                   / _np.maximum(ff, 1e-3), 0, 65535).astype(_np.uint16)
                dx0 = max(tx, fx0i); dy0 = max(ty, fy0i)
                dx1 = min(tx + tw, fx1i); dy1 = min(ty + th, fy1i)
                crop[dy0 - fy0i:dy1 - fy0i, dx0 - fx0i:dx1 - fx0i] = \
                    img[dy0 - ty:dy1 - ty, dx0 - tx:dx1 - tx]
            lv = getattr(self._bf_item, "levels", None)
            if lv is not None:
                self._bf_detail.setImage(crop, levels=(float(lv[0]), float(lv[1])))
            else:
                self._bf_detail.setImage(crop)
            self._bf_detail.setRect(_QRectF_lod(fx0i / fac, fy0i / fac,
                                           cw / fac, ch / fac))
            self._bf_detail.setVisible(self._tgl_bf.isChecked())   # respect BF toggle
        except Exception as _exc:
            _logger.debug(f"[LOD] detail load skipped: {_exc}")
            self._bf_detail.clear()

    def _refresh_nucleus_points(self, disp=None):
        """Draw the acquired Raman points on the BF. If the Ask 'Nuclear vs
        cytoplasm' analysis has run, points are colored by region; otherwise the
        acquired points are shown in the nuclear color (unlabeled). Colors, dot
        size, and visibility come from the Display-layers (raman_points) settings;
        coords are ÷overview_factor to match the sample-point preview / centroids."""
        import pyqtgraph as _pg_setup
        from raman.core import layer_display as _lds
        if disp is not None:
            self._state["nucleus_point_disp"] = list(disp)
        d = self._state.get("nucleus_point_disp")
        if not d:                                  # no labels yet -> show acquired
            d = self._acquired_points_disp()
        d = d or []
        fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
        rp = (self._state.get("layer_display") or _lds.default_settings())["raman_points"]
        _bn = _pg_setup.mkBrush(*rp["color_nuclear"], 220)     # nuclear/unlabeled
        _bc = _pg_setup.mkBrush(*rp["color_cytoplasm"], 220)   # cytoplasm
        _xs, _ys, _brs = [], [], []
        for _x, _y, _lab in d:
            _xs.append(float(_x) / fac); _ys.append(float(_y) / fac)
            _brs.append(_bc if _lab == "cytoplasm" else _bn)
        self._nucleus_points_item.setData(_xs, _ys, brush=_brs,
                                     size=int(rp["size"]))
        self._nucleus_points_item.setVisible(bool(rp["visible"]) and bool(d))

    def _apply_layer_display(self):
        """Push _state['layer_display'] onto every controlled item. Single source
        of truth for visibility/opacity/color/thickness/size of the five layers."""
        import pyqtgraph as _pg_setup
        from raman.core import layer_display as _lds
        ld = self._state.get("layer_display") or _lds.default_settings()
        cf = ld["cell_fills"]
        self._coverage_item.setVisible(False)   # legacy raster overlay never shown
        # Vector status fills: opacity/visibility from the Cell-fills layer; the
        # manual-excluded (purple, status 4) fill is ALSO gated by the separate
        # 'Excluded cells' toggle so you can hide just those.
        _cf_exc_vis = bool((ld.get("excluded_cells") or {}).get("visible", True))
        for _sfill, _itfill in self._cell_fill_items.items():
            _itfill.setOpacity(float(cf["opacity"]))
            _vis = bool(cf["visible"])
            if _sfill == 4:
                _vis = _vis and _cf_exc_vis
            _itfill.setVisible(_vis)
        co = ld["cell_outlines"]; _wid = float(co["thickness"])

        def _cos_pen(_col, _w):
            # Cosmetic pen: width in SCREEN px, so a wide outline over 6000+
            # polygons doesn't force slow data-space stroking on every frame.
            _p = _pg_setup.mkPen(_col, width=_w)
            try:
                _p.setCosmetic(True)
            except Exception:
                _logger.debug("cosmetic pen flag on cell outline pen failed", exc_info=True)
            return _p
        self._mosaic_outlines_item.setPen(_cos_pen(tuple(co["color"]), _wid))
        self._mosaic_excl_outlines_item.setPen(_cos_pen(_EXCL_PURPLE, _wid))
        self._mosaic_region_outlines_item.setPen(_cos_pen(_REGION_GREY, _wid))
        self._mosaic_manual_outlines_item.setPen(_cos_pen((0, 220, 220), _wid))
        self._mosaic_flagged_outlines_item.setPen(_cos_pen((255, 140, 0), _wid))
        for _it in (self._mosaic_outlines_item, self._mosaic_manual_outlines_item,
                    self._mosaic_flagged_outlines_item, self._mosaic_region_outlines_item):
            _it.setOpacity(float(co["opacity"])); _it.setVisible(bool(co["visible"]))
        # Manually-excluded (purple) outlines + dots are ALSO gated by the
        # separate 'Excluded cells' toggle, so you can keep the good outlines.
        _exc_vis = bool((ld.get("excluded_cells") or {}).get("visible", True))
        self._mosaic_excl_outlines_item.setOpacity(float(co["opacity"]))
        self._mosaic_excl_outlines_item.setVisible(bool(co["visible"]) and _exc_vis)
        self._mosaic_excl_dots_item.setVisible(_exc_vis)
        cc = ld["cell_centroids"]
        self._mosaic_cells_item.setBrush(_pg_setup.mkBrush(*cc["color"], 180))
        self._mosaic_cells_item.setSize(int(cc["size"]))
        self._mosaic_cells_item.setOpacity(float(cc["opacity"]))
        self._mosaic_cells_item.setVisible(bool(cc["visible"]))
        no = ld["nucleus_overlay"]
        _have = self._state.get("nucleus_mask") is not None
        self._nucleus_overlay_item.setVisible(False)      # replaced by the vector path
        from qtpy.QtGui import (QColor as _QC_n, QPen as _QPen_n,
                                QBrush as _QBr_n)
        _nc = tuple(int(v) for v in no["color"])
        _pen = _QPen_n(_QC_n(_nc[0], _nc[1], _nc[2]))
        _pen.setWidthF(float(no["thickness"])); _pen.setCosmetic(True)
        self._nucleus_outline_item.setPen(_pen)
        self._nucleus_outline_item.setBrush(_QBr_n(_QC_n(_nc[0], _nc[1], _nc[2], 120)))
        self._nucleus_outline_item.setOpacity(float(no["opacity"]))
        self._nucleus_outline_item.setVisible(bool(no["visible"]) and _have)
        # Hand-drawn nuclei: cyan outline (fixed color = provenance), following
        # the nucleus layer's thickness/opacity/visibility. No fill (reads as an
        # edge over the magenta path). Same cyan as manual cell outlines.
        _mpen = _QPen_n(_QC_n(0, 220, 220))
        _mpen.setWidthF(float(no["thickness"])); _mpen.setCosmetic(True)
        self._nucleus_manual_item.setPen(_mpen)
        self._nucleus_manual_item.setOpacity(float(no["opacity"]))
        _have_manual = self._state.get("nucleus_manual_mask") is not None
        self._nucleus_manual_item.setVisible(bool(no["visible"]) and _have and _have_manual)
        # Selected-nucleus highlight: bright white, thicker; visibility is driven
        # by the edit handlers (only shown while a nucleus is selected).
        _spen = _QPen_n(_QC_n(255, 255, 255))
        _spen.setWidthF(max(2.0, float(no["thickness"]) + 1.0)); _spen.setCosmetic(True)
        self._nuc_sel_item.setPen(_spen)
        self._refresh_nucleus_points()   # colors/size/visibility from raman_points

    def _bc_target(self):
        return self._bc_target_combo.currentData() or "bf"

    def _levels_for(self, which):
        """Display window (lo, hi) for image ``which`` — "bf" or "fl<cid>" — from THAT image's own
        percentile base levels and THAT image's own brightness/contrast values (never another image's:
        the 2026-06-23 rule, per color)."""
        if which == "bf":
            base = self._state.get("bf_base_levels")
        else:
            from raman.imaging import fl_slots as _fls
            _cid = str(which)[2:]
            _ch = _fls.channel(self._state.get("fl") or {}, _cid) if _cid in _fls.SLOT_BY_CID else None
            base = (_ch or {}).get("base_levels")
        if not base:
            return None
        lo0, hi0 = base
        mid = 0.5 * (lo0 + hi0); width = max(1e-6, hi0 - lo0)
        _bc = self._bc_vals.setdefault(which, [0, 0])
        b = _bc[0] / 100.0
        c = _bc[1] / 100.0
        w = width * (1.0 - 0.85 * c) if c >= 0 else width * (1.0 - 2.0 * c)
        m = mid - b * 0.5 * width          # +brightness lifts the window
        lo = m - 0.5 * w; hi = m + 0.5 * w
        if hi <= lo:
            hi = lo + 1.0
        return (lo, hi)

    def _apply_levels(self, which):
        lv = self._levels_for(which)
        if lv is None:
            return
        try:
            if which == "bf":
                self._bf_item.setLevels(lv)
                if getattr(self._bf_detail, "image", None) is not None:
                    self._bf_detail.setLevels(lv)
                return
            item, detail = self._fl_item_pair(str(which)[2:])
            if getattr(item, "image", None) is not None:
                item.setLevels(lv)
                if getattr(detail, "image", None) is not None:
                    detail.setLevels(lv)
        except Exception:
            _logger.debug("brightness/contrast display level update skipped", exc_info=True)

    def _apply_bc(self):
        """Re-apply every image's stored B/C (after a load / session restore): the bright field and each
        fluorescence color, each from its own values."""
        from raman.imaging import fl_slots as _fls
        self._apply_levels("bf")
        for _slot in _fls.SLOTS:
            self._apply_levels("fl" + _slot.cid)

    def _on_bc_target_changed(self, _=None):
        """A different Display channel was chosen: the Opacity, Brightness and Contrast sliders show THAT
        image's stored values, written with signals blocked so choosing a channel changes no image."""
        which = self._bc_target()
        _vals = self._bc_vals.setdefault(which, [0, 0])
        _sliders = [(self._sld_bright, _vals[0]), (self._sld_contrast, _vals[1])]
        _sld_op = getattr(self, "_sld_opacity", None)
        if _sld_op is not None:
            _sliders.append((_sld_op, self._opacity_pct(which)))
        for _s, _v in _sliders:
            _s.blockSignals(True); _s.setValue(int(_v)); _s.blockSignals(False)

    def _opacity_pct(self, which):
        """Image ``which``'s ("bf" or "fl<cid>") Display opacity in percent: its stored value, else the
        default (bright field 100, each color 70)."""
        vals = getattr(self, "_opacity_vals", None)
        if vals is None:
            return default_opacity(which)
        return int(vals.setdefault(which, default_opacity(which)))

    def _opacity_of(self, which):
        """Image ``which``'s Display opacity as the 0–1 value pyqtgraph draws with."""
        return self._opacity_pct(which) / 100.0

    def _apply_opacity(self, which):
        """Draw image ``which`` at its own opacity: its overview AND its zoom detail, and nothing else
        (the bright field is _bf_item + _bf_detail; a color its own two items). Display only."""
        op = self._opacity_of(which)
        if which == "bf":
            items = (self._bf_item, self._bf_detail)
        else:
            items = self._fl_item_pair(str(which)[2:])
        for _it in items:
            _it.setOpacity(op)

    def _reset_opacity(self, which):
        """Put image ``which``'s opacity back to its default, drawn and — when it is the selected
        channel — shown on the slider (signals blocked)."""
        vals = getattr(self, "_opacity_vals", None)
        if vals is None:
            return
        vals[which] = default_opacity(which)
        self._apply_opacity(which)
        _sld = getattr(self, "_sld_opacity", None)
        if _sld is not None and self._bc_target() == which:
            _sld.blockSignals(True); _sld.setValue(vals[which]); _sld.blockSignals(False)

    def _on_opacity_slider(self, _=None):
        """The Opacity slider moved: store it for the selected channel only and draw that image with it."""
        which = self._bc_target()
        self._opacity_vals[which] = int(self._sld_opacity.value())
        self._apply_opacity(which)

    def _on_layer_show_checkbox(self, which, checked):
        """The operator ticked or unticked a "Show" checkbox beside an image's file (``which`` is ``"bf"`` or
        a color's cid). It is the SAME switch as that image's Display toggle, not a second visibility state:
        it sets the toggle, whose toggled signal repaints the layers and brings every checkbox back in step.
        A toggle that cannot change (disabled, or already in that state) just re-syncs the checkbox."""
        tgl = (getattr(self, "_tgl_bf", None) if which == "bf"
               else (getattr(self, "_tgl_fl_channels", None) or {}).get(which))
        if tgl is None or not tgl.isEnabled() or tgl.isChecked() == bool(checked):
            self._sync_layer_show_checkboxes()
            return
        tgl.setChecked(bool(checked))

    def _sync_layer_show_checkboxes(self):
        """Put each "Show" checkbox in step with its Display toggle: the same ticked and enabled state, and
        visible only while there is an image to show (a loaded bright field; a color holding a plane). Called
        from every place a toggle can change, including the ones that write it with signals blocked (a load,
        a Remove, a session restore), so a checkbox never disagrees with what is drawn. Its writes block
        signals, so a sync never acts as an operator click."""
        from raman.imaging import fl_slots as _fls
        pairs = []
        chk_bf, tgl_bf = getattr(self, "_chk_show_bf", None), getattr(self, "_tgl_bf", None)
        if chk_bf is not None and tgl_bf is not None:
            pairs.append((chk_bf, tgl_bf, self._state.get("bf_img") is not None))
        fl = self._state.get("fl") or {}
        toggles = getattr(self, "_tgl_fl_channels", None) or {}
        for cid, widgets in (getattr(self, "_fl_row_widgets", None) or {}).items():
            chk, tgl = widgets.get("show"), toggles.get(cid)
            if chk is not None and tgl is not None:
                pairs.append((chk, tgl, _fls.plane(fl, cid) is not None))
        for chk, tgl, has_image in pairs:
            if chk.isChecked() != tgl.isChecked():
                chk.blockSignals(True)
                chk.setChecked(tgl.isChecked())
                chk.blockSignals(False)
            chk.setEnabled(tgl.isEnabled())
            chk.setVisible(has_image)

    def _on_toggle_layers(self, _=None):
        self._bf_item.setVisible(self._tgl_bf.isChecked())
        self._bf_detail.setVisible(self._tgl_bf.isChecked())
        # Per color: when zoomed in, that color's full-res detail is what shows and its overview is
        # hidden; when zoomed out, its overview shows. _fl_overview_visible(cid) encodes exactly that,
        # and the detail follows the color's toggle only while it is actually covering the viewport.
        _box_on = self._lod_detail_region["box"] is not None
        for _cid, _item in self._fl_items.items():
            _detail = self._fl_details[_cid]
            _on = (self._tgl_fl_channels[_cid].isChecked()
                   and getattr(_item, "image", None) is not None)
            _detail.setVisible(_on and _box_on and getattr(_detail, "image", None) is not None)
            _item.setVisible(self._fl_overview_visible(_cid))
        self._sync_layer_show_checkboxes()

    def _apply_view_flip(self):
        try:
            vb = self._plot.getViewBox()
            vb.invertX(bool(self._state.get("view_flip_h")))
            vb.invertY(not bool(self._state.get("view_flip_v")))
        except Exception:
            _logger.debug("applying view flip to viewbox failed", exc_info=True)

    def _apply_view_rot(self):
        try:
            self._plot.resetTransform()
            _r = int(self._state.get("view_rot", 0)) % 360
            if _r:
                self._plot.rotate(_r)
        except Exception:
            _logger.debug("applying view rotation failed", exc_info=True)

    def _apply_view_orient(self):
        """Re-apply the WHOLE display-only view orientation together — mirror/flip
        (ViewBox invertX/invertY) + 90° viewport rotation — and re-counter the scale
        bar. pyqtgraph re-fits the scene to the widget on every resize, which wipes the
        viewport rotation back to identity (the "rotates back to a previous state" the
        operator sees); this method restores flips+rotation as ONE unit and is what the
        debounced resize handler and the return-from-Explore reapply hook both call, so
        the three never drift. Display-only: mapSceneToView still resolves clicks to the
        true image pixel, so recorded landmarks / exported stage coordinates are
        unchanged."""
        self._apply_view_flip()
        self._apply_view_rot()
        try:
            self._refresh_scale_bar()
        except Exception:
            _logger.debug("scale bar re-counter during orientation apply failed",
                          exc_info=True)
        # Release the paint-hold the switch handler takes before showing (hold_targeting_paint), so the
        # FIRST painted frame is already oriented — no un-rotated flash. Idempotent on the resize path.
        try:
            self._plot.setUpdatesEnabled(True)
        except Exception:
            _logger.debug("re-enabling brightfield paint after orient failed", exc_info=True)

    def _resync_layer_panel(self):
        """Set every panel control from _state['layer_display'] (after a restore)."""
        for _f in self._ld_resyncers:
            try:
                _f()
            except Exception:
                _logger.debug("layer panel control resync failed", exc_info=True)

    def _mk_row(self, parent_layout, layer, label, chk, controls):
        from qtpy.QtWidgets import (QWidget as _QW, QHBoxLayout as _QHB,
                                    QLabel as _QL, QCheckBox as _QChk)
        # Line 1: checkbox + layer name.
        top = _QW(); th = _QHB(top)
        th.setContentsMargins(0, 0, 0, 0); th.setSpacing(4)
        if chk is None:
            chk = _QChk()
            chk.setChecked(bool(self._state["layer_display"][layer]["visible"]))
        chk.setText(""); chk.setToolTip(label)   # reparented boxes keep old text
        th.addWidget(chk); th.addWidget(_QL(label)); th.addStretch(1)
        parent_layout.addWidget(top)
        # Line 2: the controls, indented under the name (so they always fit).
        if controls:
            bot = _QW(); bh = _QHB(bot)
            bh.setContentsMargins(24, 0, 0, 6); bh.setSpacing(4)
            for c in controls:
                bh.addWidget(c)
            bh.addStretch(1)
            parent_layout.addWidget(bot)

        def _on_vis(on):
            self._state["layer_display"][layer]["visible"] = bool(on)
            self._apply_layer_display()
        chk.toggled.connect(_on_vis)

        def _resync_chk(_c=chk, _lyr=layer):
            _c.blockSignals(True)
            _c.setChecked(bool(self._state["layer_display"][_lyr]["visible"]))
            _c.blockSignals(False)
        self._ld_resyncers.append(_resync_chk)
        return chk

    def _clear_well_display(self):
        """Blank the images and filenames this view shows for a well, back to the launch state.

        Clearing ``AppState`` does not clear the CANVAS: a pyqtgraph ``ImageItem`` keeps the pixels it
        was last given, and a QLabel keeps its text, so a well opened after another showed the previous
        well's bright field and its filename with an empty state behind them. The data was right and
        only the picture was wrong — which is the failure mode nothing downstream can catch.

        The status labels are NOT set here: ``_refresh_fl_status`` and ``_refresh_readouts_indicator``
        already derive theirs from state, so calling them after a reset IS the clear. Only the image
        items and the bright-field filename have no state-derived refresher of their own.
        """
        # _bf_detail and every color's detail item are the zoom-in layers holding full-res pixels cropped
        # from bf_img / that color's plane — they survive independently of the overview items and would
        # keep showing the previous well at high zoom (and keep its full-res plane alive).
        _items = [("_bf_item", getattr(self, "_bf_item", None)),
                  ("_bf_detail", getattr(self, "_bf_detail", None))]
        for _cid, _it in (getattr(self, "_fl_items", None) or {}).items():
            _items.append((f"fluorescence overview {_cid}", _it))
        for _cid, _it in (getattr(self, "_fl_details", None) or {}).items():
            _items.append((f"fluorescence detail {_cid}", _it))
        for name, item in _items:
            if item is None:
                continue
            try:
                item.clear()
            except Exception:
                _logger.debug("clearing image item %s failed", name, exc_info=True)
        lbl = getattr(self, "_lbl_bf_filename", None)
        if lbl is not None:
            lbl.setText("(no file loaded)")          # exactly what a fresh launch shows
            lbl.setStyleSheet("color: gray;")

    def _refresh_fl_status(self):
        """Repaint every color row and every fluorescence control from the channel records. It derives
        everything from state, so calling it after any reset IS the clear — the well swap relies on that
        (it is one of its overlay refreshers): a swap into an empty well must not leave the previous
        well's filenames, Remove or Gate buttons live."""
        self._rebuild_fl_rows()
        self._reset_fl_controls()

    def _refresh_fl_row(self, cid):
        """Repaint one color row from its record: "Add Tiff File" vs "Replace Tiff File" (disabled while
        any fluorescence file is loading), the filename (gray "(no file loaded)"; orange "File not
        found — add it again" for a metadata-only record), Remove only when there is a record, and the
        stain name / readout mode / Gate details only for a record. Programmatic writes block signals,
        so a refresh never marks the session dirty or rewrites the record."""
        import os as _os
        from raman.imaging import fl_slots as _fls
        w = (getattr(self, "_fl_row_widgets", None) or {}).get(cid)
        if w is None:
            return
        ch = _fls.channel(self._state.get("fl") or {}, cid)
        loaded = ch is not None and ch.get("plane") is not None
        w["add"].setText("Replace Tiff File" if loaded else "Add Tiff File")
        w["add"].setEnabled(not self._state.get("_fl_loading"))
        if loaded:
            _txt = str(ch.get("orig_name") or _os.path.basename(str(ch.get("path") or "")) or "(loaded)")
            _style = "color: black;"
        elif ch is not None and ch.get("file_missing"):
            # A colour whose embedded original did not decode keeps that original as its path (a save
            # re-embeds it), so "not found" would send the operator looking for a file that is in the
            # session.
            _kept = ch.get("path")
            _txt = ("Image could not be decoded — kept in the session file"
                    if _kept and _os.path.exists(str(_kept)) else "File not found — add it again")
            _style = "color: orange;"
        else:
            _txt, _style = "(no file loaded)", "color: gray;"
        w["file"].setText(_txt)
        w["file"].setStyleSheet(_style)
        w["remove"].setVisible(ch is not None)
        w["details"].setVisible(ch is not None)
        w["gate"].setEnabled(ch is not None)
        if ch is None:
            return
        _nm = str(ch.get("name") or "")
        if w["name"].text() != _nm:
            w["name"].blockSignals(True); w["name"].setText(_nm); w["name"].blockSignals(False)
        _mi = w["mode"].findData(ch.get("mode") or "intensity")
        if _mi >= 0 and _mi != w["mode"].currentIndex():
            w["mode"].blockSignals(True); w["mode"].setCurrentIndex(_mi); w["mode"].blockSignals(False)

    def _reset_fl_controls(self):
        """Put every fluorescence control in the state the channel records call for: a color's Display
        toggle is enabled only while its image is loaded (and unchecked when it is not), the Display
        Channel list offers only the bright field and loaded colors (falling back to Bright Field), Compute is
        available once any color is loaded, and the alignment block follows the Aligning channel. With
        nothing loaded this IS the no-fluorescence state."""
        from raman.imaging import fl_slots as _fls
        loaded = _fls.loaded_cids(self._state.get("fl") or {})
        for _cid, _t in (getattr(self, "_tgl_fl_channels", None) or {}).items():
            if _cid not in loaded:
                _t.blockSignals(True); _t.setChecked(False); _t.blockSignals(False)
            _t.setEnabled(_cid in loaded)
        _combo = getattr(self, "_bc_target_combo", None)
        if _combo is not None:
            _model = _combo.model()
            for _i in range(_combo.count()):
                _key = str(_combo.itemData(_i) or "")
                _row = _model.item(_i) if hasattr(_model, "item") else None
                if _row is not None:
                    _row.setEnabled(_key == "bf" or _key[2:] in loaded)
            _cur = str(_combo.currentData() or "bf")
            if _cur != "bf" and _cur[2:] not in loaded:
                _combo.setCurrentIndex(max(0, _combo.findData("bf")))   # the sliders follow via the signal
        _btn = getattr(self, "_btn_compute_readouts", None)
        if _btn is not None:
            _btn.setEnabled(bool(loaded))
        self._sync_fl_offset_controls()
        self._sync_layer_show_checkboxes()

    def _fl_discard_confirmed(self, cid, verb):
        """True when replacing or removing color ``cid`` may go ahead: nothing derived from that color
        exists (no per-cell readout or raw readout, no flat-field record, no gate), or the operator
        confirmed discarding it. ``verb`` is "Replacing" or "Removing"."""
        from raman.app import dialogs
        from raman.imaging import fl_slots as _fls
        fl = self._state.get("fl") or {}
        derived = (cid in (fl.get("gates") or {}) or cid in (fl.get("readout_flatfield") or {})
                   or any(cid in (c.get("fl") or {}) or cid in (c.get("fl_raw") or {})
                          for c in (self._state.get("mosaic_cells") or [])))
        if not derived:
            return True
        label = _fls.SLOT_BY_CID[cid].label
        return bool(dialogs.confirm(self, f"{verb} {label} discards its per-cell readouts and gate."))

    def _remove_fl_channel(self, cid, *, confirm=True):
        """Unload color ``cid``: its image, its two overlay items and its brightness/contrast, and —
        exactly and completely — everything derived from it: each cell's readout and raw readout, its
        flat-field record and its gate (targeting falls back to no fluorescence gate if it was this
        color's, said in orange). The other colors, the bright field and the cells are untouched. Asks
        first when there is something to discard. A load of this row still in flight is invalidated so
        it cannot land afterwards. No-op when the color has no record."""
        from raman.imaging import fl_slots as _fls
        fl = self._state.get("fl")
        if not isinstance(fl, dict) or _fls.channel(fl, cid) is None:
            return
        if confirm and not self._fl_discard_confirmed(cid, "Removing"):
            return
        label = _fls.SLOT_BY_CID[cid].label
        _was_targeting = fl.get("gate_channel") == cid
        self._fl_load_gen[cid] = self._fl_load_gen.get(cid, 0) + 1
        _fls.clear_channel(fl, self._state.get("mosaic_cells"), cid)
        self._mark_dirty()                        # a saved change, before any display refresh can raise
        self._bc_vals["fl" + cid] = [0, 0]
        self._reset_opacity("fl" + cid)
        self._clear_fl_channel_items(cid)
        self._on_toggle_layers()
        self._rebuild_fl_rows()
        self._reset_fl_controls()
        self._refresh_readouts_indicator()
        try:                                      # its Gate line may still name this color's gate
            self._refresh_export_preview()
        except Exception as _pe:                  # display-only: never undo or hide the Remove
            self._log(f"Could not refresh the export preview: {_pe}", color="orange")
        self._log(f"Removed the {label} fluorescence image with its per-cell readouts and gate.")
        if _was_targeting:
            self._log(f"The {label} gate was the gate used for targeting — targeting now uses no "
                      f"fluorescence gate.", color="orange")

    def _repaint_well_overlays(self):
        """Repaint every per-well overlay/widget from the current state (a cleared state clears the
        canvas + the landmark table + the rounds list). Reuses the swap driver's canonical refresher
        list — deferred import to avoid the app↔targeting import cycle — so it can never drift from
        what a well-swap repaints."""
        from raman.app.well_swap import WellSwapDriver as _WSD
        for _name in _WSD.OVERLAY_REFRESHERS:
            fn = getattr(self, _name, None)
            if callable(fn):
                try:
                    fn()
                except Exception:
                    _logger.debug("repaint via %s failed", _name, exc_info=True)

    def _remove_bf(self):
        """Unload the bright field and everything derived from it — cells, labels, nuclei, fluorescence,
        landmarks and acquisition rounds — returning the well to its pristine 'no image' state so a
        different tiff can be loaded. A wrong bright field invalidates all of it, so a clean slate is the
        safe reset (the in-place counterpart of the empty-well swap). No-op if none is loaded."""
        if self._state.get("bf_img") is None:
            return
        from raman.core import app_state as _as
        _as.reset_well_state(self._state)
        self._state.setdefault("fl", _as.FLState.new_state_dict())
        self._repaint_well_overlays()    # canvas overlays + landmark table + rounds list
        self._rebuild_fl_rows()          # the per-channel FL rows (not a canvas overlay)
        self._reset_fl_controls()
        _lbl_sc = getattr(self, "_lbl_bf_scale", None)
        if _lbl_sc is not None:
            _lbl_sc.setVisible(False)    # the µm/px readout belonged to the removed image
        self._invalidate_sample_pts_cache()
        self._mark_dirty()
        self._log("Removed the bright field — load a tiff to start this well.")

    def _sync_imaging_scale_rows(self):
        """Hidden unless in use: the "Camera binning:" and "Zoom:" rows (label AND field) are hidden
        while both sit at their defaults (1 and 1.00) and both are shown the moment either holds another
        value — they multiply into µm/px, so a non-default one must be visible. No session stores them
        today; this keeps a future metadata reader from creating a hidden non-default."""
        form = getattr(self, "_imaging_scale_form", None)
        _bin = getattr(self, "_imaging_bin_spin", None)
        _zoom = getattr(self, "_imaging_zoom_spin", None)
        if form is None or _bin is None or _zoom is None:
            return
        in_use = int(_bin.value()) != 1 or abs(float(_zoom.value()) - 1.0) > 1e-9
        for _field in (_bin, _zoom):
            _lbl = form.labelForField(_field)
            if _lbl is not None:
                _lbl.setVisible(in_use)
            _field.setVisible(in_use)

    def _on_imaging_scale_changed(self, *_a):
        """Objective (+ binning + zoom) → µm/px via the Keyence S₁₁ table, pushed into the pixel-size
        widget and state['image_um_per_px'] (cell area in µm², µm gating, the scale bar, which
        _show_image_scale re-decides). The operator picks the objective they imaged with — no landmarks or
        embedded file scale needed. A file that carries its own scale still overrides this on load.

        It writes the MEASUREMENT scale, never ``state['um_per_px']``. Knowing which objective was on
        the turret says how big a pixel is; it says nothing about where the slide sits on the stage.
        This used to write ``um_per_px`` directly, which meant picking an objective from a dropdown
        silently satisfied ``reopen_export_block_reason`` on a re-mounted committed well and unblocked
        the coordinate export — a registration claimed from a combo box. It also had the mirror
        symptom: because ``_refresh_fit_accuracy`` nulls ``um_per_px`` below three landmarks, an
        operator who picked their objective and THEN began placing landmarks watched their scale
        vanish. Both were the one field answering two questions; ``image_um_per_px`` is untouched by
        the fit refresh and invisible to the interlocks."""
        from raman.imaging import image_scale as _iscale
        combo = getattr(self, "_imaging_obj_combo", None)
        mag = combo.currentData() if combo is not None else None
        if not mag:
            return
        _bin = getattr(self, "_imaging_bin_spin", None)
        _zoom = getattr(self, "_imaging_zoom_spin", None)
        binning = float(_bin.value()) if _bin is not None else 1.0
        zoom = float(_zoom.value()) if _zoom is not None else 1.0
        try:
            umpp = _iscale.keyence_um_per_px(mag, binning=binning, zoom=zoom)
        except ValueError:
            return
        self._state["image_um_per_px"] = umpp
        self._state["image_um_per_px_source"] = _iscale.SCALE_SOURCE_OBJECTIVE
        # Through the ONE funnel (_show_image_scale), which pushes the hidden pixel-size widget, paints
        # the green label — with the "superseded by the landmark fit" clause when one stands — and
        # re-states the scale in force. Writing the label here instead is how picking an objective after
        # calibrating left a +81% disagreement unsaid (review finding, 2026-09-23).
        self._show_image_scale(umpp, f"{combo.currentText()}, Keyence objective")
        self._mark_dirty()
        # The Slide Wells summary states the scale IN FORCE, so it is re-stated now and not at the panel's
        # next refresh: after a re-pick it went on reading "Pixel size in force: 0.9244 µm/px, from the
        # well diameter you entered" while this 0.7549 was in force. The same refresh pays a well-slide
        # cell diameter owed to this image for want of a scale (_apply_well_slide_seg_defaults).
        _refresh = getattr(self, "_refresh_slide_regions_summary", None)
        if callable(_refresh):                   # a panel not built yet has no summary to re-state
            _refresh()

    def _fl_lut(self, color_name):
        """The channel's 256 x 4 LUT — delegated, so this canvas and the exported cell figure cannot
        draw the same stain through two different mappings. Body at
        :func:`raman.core.rgba_overlay.fl_lut`."""
        from raman.core.rgba_overlay import fl_lut
        return fl_lut(color_name)

    def _make_overview(self, arr, max_side=5000, max_px=24_000_000):
        """A strided, display-only downsample of a big mosaic so the viewer
        blits a small fixed image instead of re-downsampling hundreds of Mpx
        on every zoom/pan frame. Returns (overview, downsample_factor, H, W).
        The full-resolution array is untouched and still drives analysis.

        The decision is by TOTAL pixel count (``max_px`` — the per-frame blit cost), not the longest
        edge. A WIDE image (e.g. 6111x2049 = 12.5 Mpx) is therefore shown at FULL resolution, the same
        as a squarer image of the same pixel count — the old longest-edge rule downsampled a wide image
        that was no more expensive to blit, so a 6111 px slide looked pixelated while a 3468 px single
        coverslip of the same pixel count did not. Only genuinely large mosaics (over ``max_px``) are
        strided down, and ``max_side`` then bounds the overview's longest edge as before."""
        import numpy as _np
        H, W = int(arr.shape[0]), int(arr.shape[1])
        if H * W <= int(max_px):
            return arr, 1, H, W                    # cheap enough to blit whole → full resolution
        ds = max(1, int(_np.ceil(max(H, W) / float(max_side))))
        if ds <= 1:
            return arr, 1, H, W
        # AREA-AVERAGE each ds×ds block, do NOT stride. Striding (``arr[::ds]``) keeps only 1/ds² of the
        # pixels and ALIASES: a one-pixel structure that lands between the sampled rows disappears when
        # zoomed out and only pops back when the detail layer swaps in — the "loses structure zoomed out"
        # glitch. Averaging costs the same one-time pass and blits the same small overview. The <ds-px
        # remainder at the far edge is dropped; setRect stretches the result across the full-res box, a
        # <0.02% scale that is invisible. A colour axis (H,W,C) is handled too.
        Hc, Wc = (H // ds) * ds, (W // ds) * ds
        a = _np.ascontiguousarray(arr[:Hc, :Wc])
        if a.ndim == 2:
            blocks = a.reshape(Hc // ds, ds, Wc // ds, ds)
            ov = blocks.mean(axis=(1, 3))
        else:
            C = a.shape[2]
            blocks = a.reshape(Hc // ds, ds, Wc // ds, ds, C)
            ov = blocks.mean(axis=(1, 3))
        ov = _np.ascontiguousarray(_np.rint(ov).astype(arr.dtype))
        return ov, ds, H, W

    def _show_fl_channel(self, cid):
        """(Re)draw color ``cid``: build its overview, recompute its base levels into its record
        (``rgba_overlay.fl_display_window``), map the overview onto the full-res box at its offset, give
        both of its items its LUT and the own opacity, apply its own brightness/contrast, and — when a zoom-in detail box is already
        loaded — composite its full-res detail for that box right away. Leaving the detail to
        _lod_update_single drew NOTHING while zoomed in, because that method returns early while the
        view stays inside the loaded box. Other colors' items and levels are not touched."""
        import numpy as _np
        from qtpy.QtCore import QRectF as _QRectF
        from raman.imaging import fl_slots as _fls
        ch = _fls.channel(self._state.get("fl") or {}, cid)
        plane = None if ch is None else ch.get("plane")
        if plane is None:
            self._clear_fl_channel_items(cid)
            return
        item, detail = self._fl_item_pair(cid)
        ov, ds, H_full, W_full = self._make_overview(_np.asarray(plane))
        from raman.core.rgba_overlay import fl_display_window
        ch["base_levels"] = fl_display_window(ov)    # 0.35/99.65 % of informative pixels (2026-10-01)
        item.setOpts(autoDownsample=False)
        item.setImage(ov, autoLevels=False)
        # Always set the rect (even at ds == 1) so the offset applies and a stale rect from a previous,
        # larger image of this color is reset.
        dx, dy = self._fl_offset(cid)
        item.setRect(_QRectF(float(dx), float(dy), float(W_full), float(H_full)))
        _lut = self._fl_lut(_fls.SLOT_BY_CID[cid].key)
        _op = self._opacity_of("fl" + cid)
        for _it in (item, detail):
            _it.setLookupTable(_lut)
            _it.setOpacity(_op)
        self._apply_levels("fl" + cid)
        box = self._lod_detail_region["box"]
        if box is not None:
            _bx0, _by0, _bx1, _by1 = box
            self._composite_fl_detail(
                _bx0, _by0, _bx1, _by1,
                _QRectF(float(_bx0), float(_by0), float(_bx1 - _bx0), float(_by1 - _by0)), cids=(cid,))
        else:
            detail.clear()
        item.setVisible(self._fl_overview_visible(cid))
        self._lod_update_single()          # re-crops everything only if the view has left the box

    def _place_fl_channel_items(self, cid):
        """Move color ``cid``'s two items to its current offset — setRect only. A nudge changes nothing
        but the translation, so rebuilding the overview and its percentiles (measured 0.27–0.75 s per
        120 Mpx on the GUI thread, per spin-box click) is not needed. The detail keeps its crop of the
        loaded box and is re-translated with it."""
        from qtpy.QtCore import QRectF as _QRectF
        from raman.imaging import fl_slots as _fls
        plane = _fls.plane(self._state.get("fl") or {}, cid)
        if plane is None:
            return
        item, detail = self._fl_item_pair(cid)
        dx, dy = self._fl_offset(cid)
        item.setRect(_QRectF(float(dx), float(dy), float(plane.shape[1]), float(plane.shape[0])))
        box = self._lod_detail_region["box"]
        if box is not None and getattr(detail, "image", None) is not None:
            detail.setRect(_QRectF(float(box[0] + dx), float(box[1] + dy),
                                   float(box[2] - box[0]), float(box[3] - box[1])))

    def _clear_fl_channel_items(self, cid):
        """Take color ``cid`` off the canvas: clear BOTH its overview and its zoom detail (an ImageItem
        keeps its last pixels — and a reference to the full-res plane — until cleared) and hide them."""
        for _it in self._fl_item_pair(cid):
            _it.clear()
            _it.setVisible(False)

    def _apply_fl_channel_loaded(self, res, cid, *, restoring=False, orig_name=None):
        """Main-thread half of loading one color (GUI thread only). An interactive load or replace
        (``restoring=False``) first clears color ``cid`` exactly — fl_slots.clear_channel drops each
        cell's readout and raw readout, the flat-field record, the gate and the record — keeping only
        the row's stain name, readout mode and alignment offset (its rotation was decided when the load
        started and arrives in ``res``). A session restore keeps what the restore already put back. It then stores the plane and its provenance (path, original filename, how the file became
        one plane, the rotation it was read at, the capture-scoped illumination model), draws the
        color, turns its toggle on and refreshes the rows and controls. Other colors — their readouts,
        gates, names, brightness/contrast and alignment — are never touched."""
        import os as _os
        from raman.core import app_state as _as
        from raman.imaging import fl_slots as _fls
        fl = self._state.setdefault("fl", _as.FLState.new_state_dict())
        slot = _fls.SLOT_BY_CID[cid]
        prev = _fls.channel(fl, cid)
        _keep = {k: prev.get(k) for k in ("name", "mode")} if prev is not None else {}
        if prev is not None:
            # The offset is the operator's registration of this ROW, not a property of the file, so a
            # Replace (or re-adding a file-missing color) keeps it exactly as it keeps the rotation.
            # Recreated at (0, 0) it was silently undone, and the next compute sampled off-alignment.
            _keep["offset"] = list(self._fl_offset(cid))
        if not restoring:
            if fl.get("gate_channel") == cid:
                self._log(f"The {slot.label} gate was the gate used for targeting — targeting now uses no "
                          f"fluorescence gate.", color="orange")
            _fls.clear_channel(fl, self._state.get("mosaic_cells"), cid)
        ch = _fls.ensure_channel(fl, cid)
        if not restoring:
            ch.update({k: v for k, v in _keep.items() if v is not None})
            self._apply_auto_alignment(ch, res, slot)    # before the draw: the overlay reads the offset
        plane = res["plane"]
        ch["plane"] = plane
        ch["path"] = res.get("path")
        ch["orig_name"] = orig_name
        ch["collapse"] = res.get("collapse") or "plane"
        ch["rot"] = int(res.get("rot", ch.get("rot") or 0)) % 4
        ch["capture_field"] = res.get("capture_field")
        # How the file was brought to the bright field's size ("exact" / "canvas" / "resampled"). Runtime
        # only — re-derived from the shapes on every read — and copied into the readout provenance at
        # compute time, so readouts measured on an older geometry report out of date (fl_slots).
        ch["size_fit"] = res.get("size_fit")
        # The file's own pixels when it was placed on a wider canvas: the readouts never read the padding
        # (fl_channels.canvas_valid_box; review of 2026-10-21). None for a file that covers the bright field.
        ch["valid_box"] = res.get("valid_box")
        # A canvas wider than the automatic 2% that the operator confirmed (2026-10-21): saved, so a reopen
        # places it again without asking.
        ch["canvas_confirmed"] = bool(res.get("canvas_confirmed"))
        # The experiment's kept copy this colour was read from, when a session restore says so
        # (_restore_fl_channel); None for any file the operator adds, which then embeds as before.
        ch["shared"] = res.get("shared")
        ch["file_missing"] = False
        self._bc_vals["fl" + cid] = [0, 0]
        if self._bc_target() == "fl" + cid:
            for _s in (self._sld_bright, self._sld_contrast):
                _s.blockSignals(True); _s.setValue(0); _s.blockSignals(False)
        self._show_fl_channel(cid)
        _t = self._tgl_fl_channels[cid]
        _t.setEnabled(True)
        _t.blockSignals(True); _t.setChecked(True); _t.blockSignals(False)
        self._on_toggle_layers()
        if not restoring:                      # align what was just added
            _ac = getattr(self, "_fl_align_combo", None)
            if _ac is not None:
                _ac.blockSignals(True); _ac.setCurrentIndex(_ac.findData(cid)); _ac.blockSignals(False)
        self._rebuild_fl_rows()
        self._reset_fl_controls()
        self._refresh_readouts_indicator()
        try:                                      # a replaced color's gate may be the one it names
            self._refresh_export_preview()
        except Exception as _pe:                  # display-only: a restore must not call this color missing
            self._log(f"Could not refresh the export preview: {_pe}", color="orange")
        if not restoring:
            if res.get("size_fit") == "canvas" and res.get("source_hw"):
                _sh = res["source_hw"]
                self._log(f"{slot.label} fluorescence is {_sh[0]}×{_sh[1]} px and the bright field "
                          f"{plane.shape[0]}×{plane.shape[1]}: the same pixel size on a slightly different "
                          f"canvas, so it was placed pixel-for-pixel (cropped or padded at the bottom/right), "
                          f"not stretched.", color="gray")
            _rs = res.get("resampled_from")
            if _rs is not None:
                self._log(f"{slot.label} fluorescence was a lower-resolution copy ({_rs[0]}×{_rs[1]}) of this "
                          f"bright field — auto-resampled to {plane.shape[0]}×{plane.shape[1]} to match. VERIFY "
                          f"this is the correct {slot.label} file for this bright field: a matching "
                          f"field-of-view SHAPE is not proof it is the same field.", color="orange")
            if res.get("warning"):
                self._log(f"{slot.label}: {res.get('warning')}", color="orange")
            if res.get("plane_sums"):
                self._log(f"{slot.label} file color-plane signal sums (red, green, blue): "
                          f"{list(res.get('plane_sums'))}; used the {slot.key} plane.", color="gray")
            _peaks = res.get("plane_peaks")
            if res.get("collapse") == "max" and _peaks:
                # The legacy rule MERGES planes, so without this line a two-stain composite merged into
                # one readout would leave no record (the pre-per-colour load logged the same peaks).
                self._log(f"{slot.label} file had {len(_peaks)} color planes (peak per plane, in file "
                          f"order: {list(_peaks)}); they were merged into one plane by the per-pixel "
                          f"maximum, the legacy rule for this file. If more than one peak is high, the "
                          f"file may hold more than one stain and every {slot.label} readout mixes them.",
                          color="gray")
            _shown = orig_name or _os.path.basename(str(res.get("path") or ""))
            self._log(f"Loaded {slot.label} fluorescence: {_shown} ({plane.shape[0]}×{plane.shape[1]}).")
        return True

    def _on_rotate_fl(self):
        """Rotate the ALIGNING color's image 90° on a worker thread (only that color). On success that
        color's rotation is incremented and the session marked dirty. Its readouts are NOT deleted —
        fl_slots.readouts_out_of_date now reports them out of date, as for a nudge (the readouts line and
        the export gate warning are refreshed the same way). Refused while a load or rotation is in
        flight, and for a well cut from a shared capture (its per-well region and illumination model are
        in the capture's own frame). A rotation that finishes after the bright field or that color's
        image changed is dropped with a log line."""
        from raman.imaging import fl_channels as _flc
        from raman.imaging import fl_slots as _fls
        cid = self._aligning_cid()
        ch = _fls.channel(self._state.get("fl") or {}, cid) if cid is not None else None
        plane = None if ch is None else ch.get("plane")
        if plane is None:
            return
        if self._state.get("_fl_rotating") or self._state.get("_fl_loading"):
            self._log("Still loading or rotating a fluorescence image — please wait.", color="orange")
            return
        label = _fls.SLOT_BY_CID[cid].label
        if ch.get("capture_field") is not None:
            self._log(f"{label} belongs to a well cut from a shared capture and cannot be rotated: its "
                      f"region and illumination model are in the capture's own frame.", color="red")
            return
        bf_img = self._state.get("bf_img")
        if bf_img is None:
            return
        bf_hw = bf_img.shape[:2]
        # rot90 of a ~800 Mpx plane is a multi-GB transpose; run it on a worker thread behind the busy
        # dialog so the window stays responsive.
        self._state["_fl_rotating"] = True
        self._show_loading(f"Rotating {label} fluorescence 90° …")

        def _on_done(res):
            self._state["_fl_rotating"] = False
            self._hide_loading()
            _now = _fls.channel(self._state.get("fl") or {}, cid)
            if self._state.get("bf_img") is not bf_img or _now is None or _now.get("plane") is not plane:
                self._log(f"Dropped a {label} rotation that finished after its image changed.", color="gray")
                return
            if isinstance(res, Exception):
                self._log(f"Rotate rejected: {res}", color="red")
                return
            _now["plane"] = res
            _now["rot"] = (int(_now.get("rot") or 0) + 1) % 4
            self._mark_dirty()                        # the color's orientation is a saved change
            self._show_fl_channel(cid)
            self._rebuild_fl_rows()
            self._sync_fl_advanced_options()          # a rotation in use keeps the block shown
            self._refresh_readouts_indicator()        # its readouts are now out of date
            try:                                      # ...which the warning beside Export must say at once
                self._refresh_export_gate_warning()
            except Exception as _pe:                  # display-only: never hide the rotation that happened
                self._log(f"Could not refresh the export gate warning: {_pe}", color="orange")
            self._log(f"Rotated {label} fluorescence 90°.")

        def _rotate_fl():
            rotated = _flc.rotate_stack(plane[None, ...], 1)
            _flc.validate_fl_dims(rotated, bf_hw)
            return rotated[0]

        from raman.core import qt_worker as _qw
        self._state["_fl_rot_sig"] = _qw.run_in_thread(_rotate_fl, _on_done, name="fl-rotate")

    def _sync_fl_offset_controls(self):
        """Point the alignment block at the Aligning channel: its list offers only loaded colors (moving
        to the first loaded color when its choice is not loaded), the X/Y spin boxes show THAT color's
        stored offset without firing a nudge, and Rotate / the spin boxes / Reset are enabled only while
        that color is loaded."""
        from raman.imaging import fl_slots as _fls
        loaded = _fls.loaded_cids(self._state.get("fl") or {})
        _combo = getattr(self, "_fl_align_combo", None)
        if _combo is not None:
            _combo.blockSignals(True)
            _model = _combo.model()
            for _i in range(_combo.count()):
                _row = _model.item(_i) if hasattr(_model, "item") else None
                if _row is not None:
                    _row.setEnabled(_combo.itemData(_i) in loaded)
            if loaded and _combo.currentData() not in loaded:
                _combo.setCurrentIndex(_combo.findData(loaded[0]))
            _combo.setEnabled(bool(loaded))
            _combo.blockSignals(False)
        cid = self._aligning_cid()
        off = self._fl_offset(cid) if cid is not None else (0, 0)
        for _sn, _v in (("_spn_fl_dx", off[0]), ("_spn_fl_dy", off[1])):
            _s = getattr(self, _sn, None)
            if _s is not None:
                _s.blockSignals(True); _s.setValue(int(_v)); _s.blockSignals(False)
                _s.setEnabled(cid is not None)
        for _bn in ("_btn_rotate_fl", "_btn_reset_fl_align", "_btn_auto_fl_align"):
            _b = getattr(self, _bn, None)
            if _b is not None:
                _b.setEnabled(cid is not None)
        self._sync_fl_advanced_options()

    def _fl_advanced_in_use(self):
        """What the hidden-by-default advanced fluorescence options currently hold away from their
        defaults, in plain words: each color's non-zero rotation or alignment offset (read from the
        channel records in state, not from the spin boxes, which show only the aligning color) and
        flat-field correction switched on — or switched off while a color's readouts on hand were computed
        with it. Empty when everything is at its default."""
        from raman.imaging import fl_slots as _fls
        fl = self._state.get("fl") or {}
        used = _fls.alignment_in_use(fl)
        _ff = getattr(self, "_chk_flatfield", None)
        if _ff is not None and _ff.isChecked():
            used.append("flat-field correction is on")
        elif _ff is not None:
            # Off, yet readouts on hand were computed WITH it (a restored slide-cut well): Compute would
            # silently swap them for uncorrected values, so the control is in use until they agree.
            for cid in _fls.flatfield_corrected_cids(fl):
                used.append(f"{_fls.channel_label(fl, cid)}'s readouts are flat-field corrected but "
                            f"flat-field correction is off (switch it on, or compute again to replace "
                            f"them with uncorrected readouts)")
        return used

    def _sync_fl_advanced_options(self):
        """Hidden unless in use. The alignment and flat-field block shows only while "Show Advanced
        Options" is ticked — and a block holding a NON-DEFAULT value (a color rotated or offset, or
        flat-field on) is always shown, with the checkbox ticked and locked and its tooltip naming what
        is in use: a hidden control must never keep changing the readouts unseen. Resetting what is in
        use unlocks the checkbox (it stays ticked until the operator unticks it). Re-run on every path
        that can change those values: load / replace / remove, session restore, well swap (through
        _reset_fl_controls and _sync_fl_offset_controls), nudge, rotate, reset and the flat-field toggle."""
        chk = getattr(self, "_chk_fl_advanced", None)
        box = getattr(self, "_fl_advanced_box", None)
        if chk is None or box is None:
            return
        used = self._fl_advanced_in_use()
        chk.blockSignals(True)
        if used:
            chk.setChecked(True)
        chk.setEnabled(not used)
        chk.blockSignals(False)
        if used:
            chk.setToolTip("Shown because " + "; ".join(used) + ". These settings change the per-cell "
                           "readouts, so they stay visible while in use. Set them back to their defaults "
                           "(Reset Fluorescence Alignment, rotate back to 0°, flat-field off) and these "
                           "options can be hidden again.")
        else:
            chk.setToolTip("Show the fluorescence alignment (rotation and offset per color) and "
                           "flat-field correction options. They are hidden while at their defaults.")
        box.setVisible(chk.isChecked())

    def _aligning_cid(self):
        """The color the rotate / offset / reset controls act on: the Aligning channel's choice, or None
        when that color is not loaded (the controls are then disabled)."""
        from raman.imaging import fl_slots as _fls
        _combo = getattr(self, "_fl_align_combo", None)
        cid = _combo.currentData() if _combo is not None else None
        return cid if cid in _fls.loaded_cids(self._state.get("fl") or {}) else None

    def _on_aligning_channel_changed(self, *_):
        """A different Aligning channel was chosen: show that color's stored offset (signals blocked, so
        choosing a color never nudges it)."""
        self._sync_fl_offset_controls()

    def _nudge_fl(self):
        """Apply the X/Y spin boxes (full-res pixels) as the ALIGNING color's FL-to-BF offset, live. Only
        that color's two items move (setRect). Readouts are NOT recomputed here (2026-08-06 rule); the
        color's readouts now report out of date until Compute Per-Cell Readouts runs again — in the
        readouts line and, when it is the targeting gate's color, in the warning beside Export. Only that
        warning is rewritten: an offset changes no stored readout, so no gated cell, and re-planning the
        export on every spin-box click is not needed."""
        from raman.imaging import fl_slots as _fls
        cid = self._aligning_cid()
        ch = _fls.channel(self._state.get("fl") or {}, cid) if cid is not None else None
        if ch is None or ch.get("plane") is None:
            return
        dx = int(self._spn_fl_dx.value())
        dy = int(self._spn_fl_dy.value())
        if list(ch.get("offset") or [0, 0]) == [dx, dy]:
            return                                    # no change → don't churn the render or the dirty flag
        ch["offset"] = [dx, dy]
        self._mark_dirty()                            # the color's alignment is a saved change
        self._place_fl_channel_items(cid)
        self._sync_fl_advanced_options()              # an offset in use keeps the block shown
        self._refresh_readouts_indicator()
        try:
            self._refresh_export_gate_warning()
        except Exception as _pe:                      # display-only: the nudge is already applied and saved
            self._log(f"Could not refresh the export gate warning: {_pe}", color="orange")

    def _reset_fl_alignment(self):
        """Zero the ALIGNING color's offset, via the same path as an ordinary nudge."""
        for _s in (self._spn_fl_dx, self._spn_fl_dy):
            _s.blockSignals(True); _s.setValue(0); _s.blockSignals(False)
        self._nudge_fl()

    def _read_fl_arrays(self, path, bf_hw, rot, roi=None, parent_hw=None):
        """Qt-free half of an FL load: read the tiff, collapse the single
        stain (per-pixel max over planes), rotate, and validate dimensions.
        Returns a dict; raises on a bad/mismatched FL. Safe on a worker
        thread (no Qt, no _state mutation).

        ``roi``/``parent_hw`` read a WELL out of a shared multi-well capture.
        Two things then differ, and both matter quantitatively:

        * the channel layout is resolved against the PARENT's dimensions
          (``parent_hw``) before cropping, since the crop's own shape cannot
          identify which axis is the channel axis; and
        * the illumination model is fitted ONCE over the whole capture and
          returned as ``capture_field``, with this well's parent-frame origin.
          Fitting it per crop instead would normalise each well to its own
          illumination level and leave the between-well difference exactly as
          uncorrected — see ``fl_channels.compute_readouts_dual``.

        A non-zero ``rot`` with a ``roi`` is REFUSED: the recorded regions are in
        the capture's own frame, so rotating first would crop the wrong pixels.
        """
        from raman.imaging import fl_channels as _flc
        import numpy as _np
        if roi is not None and int(rot) % 4:
            raise ValueError(
                "a multi-well capture cannot be rotated: its per-well regions are recorded in the "
                "capture's own frame, so rotating first would crop the wrong pixels")
        raw = _flc.load_fl_stack(path)
        # A same-field FL exported at a DIFFERENT resolution (a Keyence "Full Scale" FL is 1/3 the BF)
        # would otherwise be rejected as a size mismatch. If its aspect ratio matches the BF's (same
        # field of view), upscale it to the BF's exact size here — before channel resolution, which
        # cannot even identify the channel axis while the dims disagree. A genuinely different-shaped or
        # rotated FL fails same_field_scale and is left to be rejected below. Same SHAPE is not proof of
        # same FIELD (see same_field_scale), so this is reported and the caller warns the operator.
        _resampled_from = None
        _source_hw = _flc._fl_spatial_dims(raw.shape)
        _size_fit = _flc.fl_size_fit(parent_hw or bf_hw, raw.shape)
        _matched = _flc.resample_fl_to_bf(raw, parent_hw or bf_hw)
        if _matched is not None:
            if _size_fit == "resampled":
                _resampled_from = _source_hw
            raw = _matched
        stack = _flc.as_channel_stack(raw, parent_hw or bf_hw)
        # Single-stain workflow: a tiff with multiple color planes (e.g. an
        # RGB export of one Hoechst stain) is collapsed to a single intensity
        # channel by per-pixel max. Capture per-plane peaks first so a
        # genuinely multi-stain image is easy to spot (more than one plane
        # carrying high signal).
        n_in = int(stack.shape[0])
        plane_peaks = ([int(_np.asarray(stack[i]).max())
                        for i in range(n_in)] if n_in > 1 else None)
        stack = _flc.collapse_single_stain(stack)
        capture_field = None
        if roi is not None:
            # Fit the illumination model over the WHOLE capture, before cropping — one model spanning
            # every well is what makes their fluorescence comparable. Then crop this well out of it.
            model = _flc.estimate_flatfield(stack[0])
            capture_field = {"model": model, "shape": tuple(stack.shape[1:3]),
                             "origin": (int(roi[0]), int(roi[1]))}
            from raman.session.well_source import apply_roi as _apply_roi
            stack = _apply_roi(stack[0], roi)[None, ...]
        stack = _flc.rotate_stack(stack, rot)
        _flc.validate_fl_dims(stack, bf_hw)
        return {"path": path, "stack": stack, "n_in": n_in, "plane_peaks": plane_peaks,
                "capture_field": capture_field, "resampled_from": _resampled_from,
                "size_fit": _size_fit, "source_hw": _source_hw}

    def _read_fl_channel(self, path, bf_hw, rot, slot_key, roi=None, parent_hw=None, canvas_confirmed=False):
        """Qt-free, worker-safe read of ONE color's tiff (no Qt, no state mutation). In order:

        1. read the file and whether it is photometric RGB;
        2. select the ONE plane for this color row FIRST (fl_slots.select_slot_plane: an RGB file uses
           the row's own color plane, grayscale is used as is, anything else is refused with
           operator-facing text) — before any resample, so a lower-resolution RGB export never
           allocates three bright-field-size planes. A plane cut out of a multi-plane file is copied,
           so the rest of the file is freed rather than kept alive behind a view;
        3. resample that single plane if it is a same-field, different-resolution copy;
        4. for a well of a shared multi-well capture (``roi``), fit the illumination model on THIS
           color's whole parent plane, then crop (a copy, so the capture's plane is freed) — one model
           per color;
        5. rotate by this color's ``rot`` and validate against the bright field.

        Raises on a refused or mismatched file. Rotation together with a ``roi`` is refused: the
        per-well regions are recorded in the capture's own frame."""
        from raman.imaging import fl_channels as _flc
        from raman.imaging import fl_slots as _fls
        import numpy as _np
        if roi is not None and int(rot) % 4:
            raise ValueError(
                "a multi-well capture cannot be rotated: its per-well regions are recorded in the "
                "capture's own frame, so rotating first would crop the wrong pixels")
        arr, photometric_rgb = _fls.read_fl_file(path)
        sel = _fls.select_slot_plane(arr, photometric_rgb, slot_key)
        plane = sel.plane if sel.plane is arr else _np.array(sel.plane, order="C", copy=True)
        del arr
        _resampled_from = None
        _source_hw = (int(plane.shape[0]), int(plane.shape[1]))
        # "canvas" = the bright field's pixel size on a slightly different canvas (cropped/padded, never
        # stretched); "resampled" = a different-resolution copy (interpolated). See fl_channels.fl_size_fit.
        _size_fit = _flc.fl_size_fit(parent_hw or bf_hw, plane.shape, canvas_confirmed=canvas_confirmed)
        if _size_fit is None and int(rot) % 2 == 0:
            # Said with the real sizes, never "the same field of view" (Herb, D1, 2026-10-21). A stitch-margin
            # difference up to CONFIRMED_CANVAS_TOL is asked about by the caller; anything else is refused.
            # (A quarter-turned file keeps today's path: its size is checked once rotated, below.)
            if _flc.canvas_needs_confirmation(parent_hw or bf_hw, plane.shape):
                raise _flc.CanvasNeedsConfirmation(parent_hw or bf_hw, plane.shape)
            raise _flc.SizeRefused(parent_hw or bf_hw, plane.shape)
        _confirmed = bool(canvas_confirmed) and _flc.canvas_needs_confirmation(parent_hw or bf_hw, plane.shape)
        _matched = _flc.resample_fl_to_bf(plane, parent_hw or bf_hw,
                                          **({"canvas_confirmed": True} if canvas_confirmed else {}))
        if _matched is not None:
            if _size_fit == "resampled":
                _resampled_from = _source_hw
            plane = _matched
        capture_field = None
        if roi is not None:
            # Fit over the WHOLE capture before cropping — one model spanning every well is what makes
            # their fluorescence comparable (2026-07-26); per crop it equals no correction between wells.
            model = _flc.estimate_flatfield(plane)
            capture_field = {"model": model, "shape": (int(plane.shape[0]), int(plane.shape[1])),
                             "origin": (int(roi[0]), int(roi[1]))}
            from raman.session.well_source import apply_roi as _apply_roi
            # A copy, not a view: a view would keep the whole capture's plane resident for this well.
            plane = _np.array(_apply_roi(plane, roi), order="C", copy=True)
        rotated = _flc.rotate_stack(_np.asarray(plane)[None, ...], rot)
        _flc.validate_fl_dims(rotated, bf_hw)
        # Where the file's own pixels are in the placed plane, so no readout takes the padding for signal.
        # Not for a well cropped from a slide capture (roi): there the crop moves the box (left open).
        _valid_box = (_flc.canvas_valid_box(bf_hw, _source_hw, rot)
                      if _size_fit == "canvas" and roi is None else None)
        return {"path": path, "plane": rotated[0], "collapse": "plane",
                "plane_sums": tuple(sel.plane_sums), "warning": sel.warning,
                "capture_field": capture_field, "resampled_from": _resampled_from, "rot": int(rot) % 4,
                "size_fit": _size_fit, "source_hw": _source_hw, "canvas_confirmed": _confirmed,
                "valid_box": _valid_box}

    def _read_fl_channel_legacy(self, path, bf_hw, rot, roi=None, parent_hw=None):
        """The LEGACY read — per-pixel max over the file's planes (collapse "max") via the unchanged
        _read_fl_arrays, which view_repair mirrors. Kept ONLY for legacy inputs, so their numbers
        reproduce: a color migrated from a schema-3 session, and a never-saved experiment well whose
        source names one pre-per-colour ``fl`` file (well_swap.WellSwapDriver._read_fl_colours, which
        places it in the Blue row). Same keys as _read_fl_channel, plus ``plane_peaks``: the peak of each
        plane that was merged (None for a one-plane file), so the apply can leave an audit line of what
        each merged plane carried — the only sign that a composite's stains were merged into one."""
        from raman.imaging import fl_channels as _flc
        res = self._read_fl_arrays(path, bf_hw, rot, roi=roi, parent_hw=parent_hw)
        return {"path": res["path"], "plane": res["stack"][0], "collapse": "max", "plane_sums": (),
                "plane_peaks": res["plane_peaks"],
                "warning": None, "capture_field": res["capture_field"],
                "resampled_from": res["resampled_from"], "rot": int(rot) % 4,
                "size_fit": res.get("size_fit"), "source_hw": res.get("source_hw"),
                "valid_box": (_flc.canvas_valid_box(bf_hw, res["source_hw"], rot)
                              if res.get("size_fit") == "canvas" and res.get("source_hw") and roi is None
                              else None)}

    def _load_fl_channel_async(self, path, cid, canvas_confirmed=False):
        """Interactive load of one color: read, select its plane, resample and rotate on a worker thread
        behind the busy dialog, then apply on the GUI thread.

        Single-flight: one fluorescence decode at a time bounds peak memory, and every Add/Replace
        button is disabled meanwhile (no silently refused click). The rotation is decided HERE, at the
        start, because the worker applies it: a replaced (or metadata-only) color keeps its own; a new
        color takes the rotation shared by the loaded colors, or 0 when they disagree (said in orange).
        The alignment offset needs no decision here: the apply keeps a replaced color's own, and a new
        color starts at (0, 0). The result is applied only if the bright field and this row's load generation are still the
        ones the load started from — one that finishes after a bright-field swap, a well swap or a
        Remove is dropped with a log line."""
        import os as _os
        from raman.core import app_state as _as
        from raman.imaging import fl_slots as _fls
        bf_img = self._state.get("bf_img")
        if bf_img is None:
            self._log("Load a brightfield image first.", color="red")
            return
        if self._state.get("_fl_loading") or self._state.get("_fl_rotating"):
            self._log("Still loading or rotating a fluorescence image — please wait.", color="orange")
            return
        fl = self._state.setdefault("fl", _as.FLState.new_state_dict())
        slot = _fls.SLOT_BY_CID[cid]
        prev = _fls.channel(fl, cid)
        if prev is not None:
            rot = int(prev.get("rot") or 0) % 4
        else:
            rot = _fls.initial_rot(fl)
            _rots = {int((_fls.channel(fl, c) or {}).get("rot") or 0) % 4 for c in _fls.loaded_cids(fl)}
            if len(_rots) > 1:
                self._log(f"The loaded colors have different rotations, so {slot.label} starts unrotated — "
                          f"rotate it if it does not line up.", color="orange")
        bf_hw = bf_img.shape[:2]
        gen = self._fl_load_gen.get(cid, 0) + 1
        self._fl_load_gen[cid] = gen
        name = _os.path.basename(str(path))
        self._state["_fl_loading"] = True
        self._rebuild_fl_rows()                       # every Add/Replace is disabled while this decodes
        self._show_loading(f"Loading {name} …")

        def _on_done(res):
            from raman.app import dialogs
            from raman.imaging import fl_channels as _flc
            again = False
            self._state["_fl_loading"] = False
            self._hide_loading()
            try:
                if self._state.get("bf_img") is not bf_img or self._fl_load_gen.get(cid) != gen:
                    self._log(f"Dropped the {slot.label} fluorescence load of {name}: the bright field or "
                              f"that row changed while it was loading.", color="gray")
                    return
                if isinstance(res, _flc.CanvasNeedsConfirmation):
                    # Herb, D1 (2026-10-21): the same well exported with a different stitch margin. Ask; a Yes
                    # loads it again placed pixel-for-pixel, and the colour remembers it for every reopen.
                    again = dialogs.question(
                        self, f"The {slot.label} fluorescence file {name} is {res.text}.\n\nFiles up to "
                              f"{_flc.CANVAS_TOL:.0%} different are placed pixel-for-pixel automatically. If this is "
                              f"the same well exported with a different stitch margin, it can be placed "
                              f"pixel-for-pixel too and then aligned (check the overlay; Auto-Align or the offset "
                              f"boxes under Show Advanced Options).\n\nPlace it pixel-for-pixel and align it?",
                        default_no=True)
                    if not again:
                        self._log(f"{slot.label} fluorescence {name} was not loaded: it is {res.text}.",
                                  color="gray")
                    return
                if isinstance(res, Exception):
                    self._log(f"{slot.label} fluorescence rejected: {res}", color="red")
                    if isinstance(res, _flc.SizeRefused):     # said where it is seen, not only in the log
                        dialogs.warn(self, _flc.size_refusal_text(f"{slot.label} fluorescence", res.bf_hw,
                                                                  res.fl_shape))
                    return
                self._apply_fl_channel_loaded(res, cid, orig_name=name)
                self._mark_dirty()                    # a loaded colour is a saved change — a refused one is not
            except Exception as exc:
                self._log(f"ERROR displaying {slot.label} fluorescence: {exc}", color="red")
            finally:
                self._rebuild_fl_rows()               # re-enable every Add/Replace
                if again:
                    self._load_fl_channel_async(path, cid, canvas_confirmed=True)

        from raman.core import qt_worker as _qw

        def _read_and_measure():
            res = self._read_fl_channel(str(path), bf_hw, rot, slot.key,
                                        **({"canvas_confirmed": True} if canvas_confirmed else {}))
            res["auto_align"] = self._measure_fl_offset(bf_img, res["plane"])
            return res
        self._state["_fl_load_sig"] = _qw.run_in_thread(     # off-thread decode, applied on the main thread
            _read_and_measure, _on_done, name="fl-load")

    @staticmethod
    def _measure_fl_offset(bf_img, plane):
        """Qt-free: fl_autoalign.estimate_fl_offset of ``plane`` against the bright field, or a not-ok
        result carrying the error — a failed measurement must never fail the load itself."""
        from raman.imaging.fl_autoalign import estimate_fl_offset
        try:
            return estimate_fl_offset(bf_img, plane)
        except Exception as exc:
            return {"ok": False, "offset": None, "reason": f"{type(exc).__name__}: {exc}"}

    def _apply_auto_alignment(self, ch, res, slot):
        """Set a just-loaded color's offset from the automatic measurement in ``res["auto_align"]`` and
        say what happened. A confident measurement REPLACES the row's offset (a kept manual offset belonged
        to the previous file; the log names it). A failed one leaves the offset as it was and says why,
        pointing at the manual controls. No measurement (``auto_align`` absent) -> nothing."""
        aa = res.get("auto_align")
        if not isinstance(aa, dict):
            if res.get("size_fit") in ("canvas", "resampled"):
                # A refitted file arriving with no measurement is the case that needs one most.
                self._log(f"{slot.label} fluorescence was not aligned automatically on this load — check "
                          f"the overlay, and press Auto-Align Fluorescence under Show Advanced Options.",
                          color="orange")
            return
        prev = [int(v) for v in (ch.get("offset") or [0, 0])]
        if aa.get("ok") and aa.get("offset") is not None:
            new = [int(aa["offset"][0]), int(aa["offset"][1])]
            ch["offset"] = new
            _was = f" (replacing the previous offset {tuple(prev)})" if prev not in ([0, 0], new) else ""
            _pm = f" ± {aa['precision_px']}" if aa.get("precision_px") is not None else ""
            self._log(f"{slot.label} fluorescence aligned automatically: shifted by {tuple(new)}{_pm} px "
                      f"(x, y){_was} — {aa.get('inliers')} of {aa.get('tiles')} image regions agree. "
                      f"Check the overlay; adjust under Show Advanced Options if needed.")
        else:
            self._log(f"{slot.label} fluorescence could not be aligned automatically: {aa.get('reason')}. "
                      f"Its offset stays at {tuple(prev)} px — check the overlay and align it by hand "
                      f"under Show Advanced Options.", color="orange")

    def _auto_align_fl(self):
        """Auto-Align button: measure the ALIGNING color's offset again (fl_autoalign) on a worker
        thread, and on success apply it through the ordinary nudge path (spin boxes -> _nudge_fl), so it is
        saved, redrawn and marks the readouts out of date exactly as a manual nudge does."""
        from raman.imaging import fl_slots as _fls
        from raman.core import qt_worker as _qw
        cid = self._aligning_cid()
        ch = _fls.channel(self._state.get("fl") or {}, cid) if cid is not None else None
        bf_img = self._state.get("bf_img")
        if ch is None or ch.get("plane") is None or bf_img is None:
            self._log("Load a bright field and the fluorescence color to align first.", color="orange")
            return
        if self._state.get("_fl_loading") or self._state.get("_fl_rotating") or self._state.get("_fl_aligning"):
            self._log("Still loading, rotating or aligning a fluorescence image — please wait.", color="orange")
            return
        slot = _fls.SLOT_BY_CID[cid]
        plane = ch["plane"]
        self._state.flags._fl_aligning = True
        self._show_loading(f"Aligning {slot.label} fluorescence …")

        def _on_done(aa):
            self._state.flags._fl_aligning = False
            self._hide_loading()
            if (self._state.get("bf_img") is not bf_img or self._aligning_cid() != cid
                    or (_fls.channel(self._state.get("fl") or {}, cid) or {}).get("plane") is not plane):
                self._log(f"Dropped the {slot.label} alignment: the image or the aligning color changed "
                          f"while it was measured.", color="gray")
                return
            if isinstance(aa, Exception):
                aa = {"ok": False, "reason": f"{type(aa).__name__}: {aa}"}
            if not aa.get("ok"):
                self._log(f"{slot.label} could not be aligned automatically: {aa.get('reason')}. "
                          f"The offset was left unchanged.", color="orange")
                return
            dx, dy = int(aa["offset"][0]), int(aa["offset"][1])
            for _s, _v in ((self._spn_fl_dx, dx), (self._spn_fl_dy, dy)):
                _s.blockSignals(True); _s.setValue(_v); _s.blockSignals(False)
            self._nudge_fl()
            _pm = f" ± {aa['precision_px']}" if aa.get("precision_px") is not None else ""
            self._log(f"{slot.label} fluorescence aligned automatically: shifted by ({dx}, {dy}){_pm} px "
                      f"(x, y) — {aa.get('inliers')} of {aa.get('tiles')} image regions agree.")
            if ch.get("size_fit") == "resampled":
                self._log(f"{slot.label} was interpolated from a different-resolution file, so a single "
                          f"shift may not fit the whole image equally well — check the overlay at the "
                          f"edges.", color="gray")

        self._state.flags._fl_align_sig = _qw.run_in_thread(
            lambda: self._measure_fl_offset(bf_img, plane), _on_done, name="fl-align")

    def _mk_slider(self, layer, field, lo, hi, scale):
        from qtpy.QtWidgets import QSlider as _QSl
        from qtpy.QtCore import Qt as _QtS
        sld = _QSl(_QtS.Orientation.Horizontal)
        sld.setRange(lo, hi); sld.setFixedWidth(84)

        def _resync():
            cur = self._state["layer_display"][layer][field]
            sld.blockSignals(True)
            sld.setValue(int(round(cur / scale)))
            sld.blockSignals(False)
        _resync(); self._ld_resyncers.append(_resync)

        def _changed(v):
            self._state["layer_display"][layer][field] = (
                v * scale if scale != 1 else int(v))
            self._apply_layer_display()
        sld.valueChanged.connect(_changed)
        return sld

    def _read_bf_arrays(self, path, roi=None):
        """Heavy, Qt-free half of a BF load: read the file, make a float32
        grayscale, build the display overview, and compute percentile
        contrast. Returns a dict. Safe to run on a worker thread.

        ``roi`` ``(x, y, w, h)`` reads a WELL out of a shared multi-well capture:
        the file is decoded whole (tiffs are not randomly addressable here) and
        then cropped, so the overview and the contrast percentiles are computed
        over the well rather than over the whole plate — otherwise a bright
        neighbouring well would set the contrast for this one."""
        import numpy as _np
        from skimage.io import imread as _imread
        path = str(path)
        img = _imread(path)
        # Accumulate the channel mean directly in float32 (not numpy's default
        # float64) — on an ~800 Mpx RGB mosaic that halves a multi-GB transient
        # with no meaningful precision loss. See _bf_gray_f32 for why the
        # accumulation is chained rather than a `.mean(axis=-1)` reduction.
        img = _bf_gray_f32(img)
        if roi is not None:
            from raman.session.well_source import apply_roi as _apply_roi
            img = _apply_roi(img, roi)
        ov, ds, H_full, W_full = self._make_overview(img)
        # Off the overview: fast + representative. The 2/98 window slid so the well floor sits a little
        # below mid-grey (rgba_overlay.bf_display_window, 2026-10-02).
        from raman.core.rgba_overlay import bf_display_window
        lo, hi = bf_display_window(ov)
        from raman.imaging import image_scale as _iscale
        return {"path": path, "img": img, "ov": ov, "ds": ds,
                "lo": lo, "hi": hi, "H": H_full, "W": W_full,
                # The REAL µm/px read from the file's own metadata (BioTek/Cytation), self-consistent
                # and downsample-proof; None when the file carries no embedded scale.
                "scale": _iscale.scale_from_tiff(path)}

    def _mk_color_btn(self, layer, field):
        from qtpy.QtWidgets import QPushButton as _QPB, QColorDialog as _QCD
        from qtpy.QtGui import QColor as _QColor
        btn = _QPB(); btn.setFixedWidth(28)

        def _paint():
            c = self._state["layer_display"][layer][field]
            btn.setStyleSheet(
                f"background-color: rgb({c[0]},{c[1]},{c[2]}); border:1px solid #555;")
        _paint(); self._ld_resyncers.append(_paint)

        def _pick():
            c = self._state["layer_display"][layer][field]
            col = _QCD.getColor(_QColor(c[0], c[1], c[2]), self._central, "Layer color")
            if col.isValid():
                self._state["layer_display"][layer][field] = [col.red(), col.green(),
                                                         col.blue()]
                _paint(); self._apply_layer_display()
        btn.clicked.connect(_pick)
        return btn

    def _apply_bf_loaded(self, res):
        """Main-thread half of a BF load: push the arrays into the viewer and
        reset all dependent UI/state. MUST run on the GUI thread."""
        from qtpy.QtCore import QRectF as _QRectF
        from raman.core import blank_ids as _blank_ids
        from raman.session import image_layout as _img_layout
        path = res["path"]; img = res["img"]
        # Another image is another set of cells, so its exclusions audit trail starts empty (2026-10-21); the
        # same image added again to the well its file holds keeps the well's trail. A session open installs the
        # bundle's own log behind this apply (_restore_well_working_files).
        if path != self._state.get("_session_bf_path"):
            from raman.core.app_state import new_results_cache_key as _new_cache_key
            # ...and the rows a repair moved aside belong to the bundle they came from, and the Results embedding
            # cache to the cells of the image it was fitted on (review of 2026-10-21).
            self._state.update(exclusions_log_path=None, exclusions_log_foreign=None,
                               results_cache_key=_new_cache_key())
        self._state["bf_img"] = img
        self._state["bf_path"] = path
        # Set with bf_path, on every load: the experiment's kept copy this image was read from (a well
        # opened from a bundle that references it — session_io._verified_kept_files), or None for any
        # other load, so an Add Tiff File can never leave a stale reference beside a new image.
        # ...and no slide session holds what is on screen now (``_slide_session_path``): a fresh load,
        # even of the same file, is not the session saved in slides/<capture>.zip, and saving it there
        # would replace that work. Open Slide and a slide save set it once they land (slide_files).
        self._state.update(bf_shared=res.get("shared"), _slide_session_path=None)
        # Show a small overview mapped onto the full-res coordinate box (via
        # setRect) instead of the whole ~800 Mpx array, so pan/zoom blits a
        # fixed small QImage rather than re-downsampling the mosaic every
        # frame. Full-res detail is composited on zoom-in (_lod_update_single).
        ov = res["ov"]; ds = res["ds"]; lo = res["lo"]; hi = res["hi"]
        W_full = res["W"]; H_full = res["H"]
        self._state["bf_overview_ds"] = ds
        self._bf_item.setOpts(autoDownsample=False)
        self._bf_item.setImage(ov, levels=(lo, hi), autoLevels=False)
        # Map the overview onto the full-res coordinate box on EVERY load — including ds==1. `_bf_item`
        # persists across well swaps and `setRect` is its ONLY coordinate transform (`setImage` never
        # resets it). Skipping this for ds==1 let a previously-opened LARGER well's scale transform stay
        # on the item, so a smaller well's BF rendered stretched and its raw-coordinate cell/region/target
        # overlays shrank into the top-left. For ds==1 the overview is native-size, so setRect(0,0,W,H) is
        # the identity mapping — correct, and it clears any stale transform.
        self._bf_item.setRect(_QRectF(0.0, 0.0, float(W_full), float(H_full)))
        # Remember the percentile base levels + reset B/C sliders to neutral.
        self._state["bf_base_levels"] = (lo, hi)
        self._bc_vals["bf"] = [0, 0]
        self._reset_opacity("bf")               # a new image starts at the default opacity, like its B/C
        if self._bc_target() == "bf":
            for _s in (self._sld_bright, self._sld_contrast):
                _s.blockSignals(True); _s.setValue(0); _s.blockSignals(False)
        # Fit the whole BF into the view so it fills the panel (aspect-locked).
        _h, _w = int(img.shape[0]), int(img.shape[1])
        self._plot.getViewBox().setRange(xRange=(0, _w), yRange=(0, _h), padding=0.02)
        self._log(f"  BF shape: {img.shape}")

        # New BF → any prior coverage overlay is stale; restore the plain dots.
        self._coverage_item.clear()
        try:
            from qtpy.QtGui import QPainterPath as _QPP_clr
            for _cfi_clr in self._cell_fill_items.values():
                _cfi_clr.setPath(_QPP_clr())   # drop stale vector status fills
        except Exception:
            _logger.debug("clearing stale vector status fills on cells failed", exc_info=True)
        self._state["_cov_args"] = None
        self._state["measured_ids"] = None
        self._state["scan_path"] = None
        # ...and, with the measured cells, the record of the files exported for them and of which were measured
        # at one focus (2026-10-20): a new image's results must not be matched to the previous image's files.
        self._state.update(exported_cell_files=[], cells_measured_at_one_focus=set())
        # A new well starts with EVERY acquisition round shown. round_view is a runtime-only view
        # filter (a frozenset of included round ids, or None=all); it is not persisted, and a session
        # restore begins with this apply — so clearing it here stops a prior well's selection from
        # carrying over and filtering the new well's data down to zero cells (its round ids won't match).
        self._state["round_view"] = None
        # A new BF is a new well, so the previous one's NUCLEI are stale in exactly the way the
        # session-load path already guards (B7). This is the bare-BF-load path: a session open runs
        # _restore_labels / _restore_gates_and_overlays behind this apply and overwrites all three,
        # but "Load Bright Field image" on its own has nothing running after it, so without this the
        # previous well's nuclei stay resident. The {cell_id: status} map is the dangerous one —
        # "Exclude cells with no nucleus" drops cells by it, and an exclusion removes that cell's
        # Raman from every downstream statistic at the ingest choke-point. `None` (not `{}`) is the
        # established empty value for all three: the field default, and what a re-segmentation
        # clears them to. The overlay comes down through the SAME helper the session path uses, so
        # the two can never disagree about what "no nuclei" looks like on the canvas.
        self._state["nucleus_mask"] = None
        self._state["nucleus_manual_mask"] = None
        self._state["nucleus_cell_status"] = None
        try:
            self._clear_nucleus_overlay()
        except Exception:
            _logger.debug("clearing the stale nucleus overlay on a BF load failed", exc_info=True)
        try:
            # A cleared map knows of no no-nucleus cell, so the button must go back off rather than
            # stay armed against the previous well's ids (mirrors _restore_gates_and_overlays, which
            # guards it separately for the same reason: neither follow-through may skip the other).
            self._btn_excl_nonuc.setEnabled(False)
        except Exception:
            _logger.debug("toggling the exclude-cells-without-nucleus button failed", exc_info=True)
        self._cells_item.setVisible(True)
        self._blanks_item.setVisible(True)
        # A plain BF load clears any stitched-mosaic level-of-detail state;
        # the stitch handler re-sets _state["stitch"] AFTER the BF load.
        self._state["stitch"] = None
        # A new bright field is a new frame: the previous well's crop origin would tell
        # targeting_export.landmark_frame_block_reason that out-of-image landmarks are expected here.
        self._state["crop_origin"] = None
        # A new BF invalidates any drawn gate polygons (they're image-specific).
        # Clear them + their curves so a later restore/recompute can never gate
        # the new cells against a previous image's polygons. A session restore
        # (which starts with this apply) then re-populates only what it saved.
        self._state["region_polys"] = []
        self._state["include_polys"] = []
        self._redraw_region_polys()
        self._redraw_include_polys()
        # Coverslip boxes are image-specific too: they are stored in PARENT PIXELS of the bright
        # field they were drawn on, so carrying them onto a different slide would crop the wrong
        # areas and hand cells to the wrong wells. Cleared unconditionally on every BF load; a
        # session restore re-adds only what it saved (_restore_slide_regions runs after this).
        self._state["slide_regions"] = {}
        # ...and WHAT THE OPERATOR SAID THIS IMAGE IS, for the same reason and in the same breath: the
        # answer is a fact about ONE image, so a new bright field is a new question and a stale answer
        # from the previous image is exactly the class of bug this block of clears exists for — carried
        # over, it would file the next tiff as the previous one's well, or as a slide. The interactive
        # load asks again immediately after this apply returns (_ask_image_layout); a session restore
        # puts the saved answer back three steps later (_restore_image_layout), like every other
        # manifest field. Through the accessor, never as a raw state subscript: the codebase-metrics
        # ceiling on those is at its limit with no headroom.
        _img_layout.forget_for_new_image(self._state)
        # ...AND THE CONTROL IS BLANKED WITH IT. The permanent "This Image Is" row was only ever synced
        # from _apply_image_layout_answer, so a load that asks nothing (no experiment open) left the
        # PREVIOUS image's tick standing over a recorded answer of None — the recovery surface reporting
        # an answer the app did not hold (measured 2026-09-28). Every place the recorded answer changes
        # now re-states the control; this is one of the three, the others being the apply itself and
        # targeting_session._restore_image_layout.
        self._sync_image_layout_row()
        # ...and THE BLANKS, for the same reason and in the same breath, and this one is quantitative:
        # a blank is where a background spectrum is acquired, so a spot left over from the previous
        # image measures the background at a coordinate that means nothing on this one. The monotonic
        # blank-id counter deliberately survives — see blank_ids.clear_for_new_image for why keeping it
        # is the safer half of the fix. Through the accessor, never as a raw state subscript.
        _blank_ids.clear_for_new_image(self._state)
        try:
            # ...and take the orange markers OFF the canvas, for the reason the session restore gives
            # beside its own unconditional call: clearing the positions does not erase what is drawn.
            # Guarded like the nucleus-overlay clear a few lines above, and for the same reason — a
            # window built without the blanks item must not lose the whole load over a missing overlay.
            self._refresh_blank_overlay()
        except Exception:
            _logger.debug("clearing the stale blank markers on a BF load failed", exc_info=True)
        # ...and their SHAPES, for the same reason and in the same breath: a circle is fitted in this
        # slide's parent pixels, so a circle left over from another slide would judge these cells
        # against wells that are not on this image.
        self._state["slide_region_wells"] = {}
        self._clear_region_boxes()
        # ...and "Apply to" names none of them any more: a new image starts at All wells, quietly (the next
        # re-list of the wells would otherwise report the old slide's well as one that went away).
        self._reset_seg_scope_quietly()
        self._bf_detail.clear()
        self._lod_detail_region["box"] = None   # stale crop must not be reused
        # A new/different BF is a different field of view, so EVERY color is stale: its plane, overlay
        # items, rotation, offset, levels, capture model, per-cell readouts, flat-field record and gate.
        # Each color goes through the same exact per-color clear Replace and Remove use, so no path can
        # leave behind something another path clears. (The cells themselves are cleared just below.)
        from raman.imaging import fl_slots as _fls
        _fl = self._state.get("fl")
        for _slot in _fls.SLOTS:
            if _fl is not None:
                _fls.clear_channel(_fl, None, _slot.cid)
            self._clear_fl_channel_items(_slot.cid)
            self._bc_vals["fl" + _slot.cid] = [0, 0]
            self._reset_opacity("fl" + _slot.cid)
        if _fl is not None:
            _fl["readout_flatfield"] = {}          # provenance describes the now-stale readouts
        # A new BF is a NEW IMAGE, so the previous well's SEGMENTATION is stale in exactly the way its
        # nuclei are (cleared above): the cells, their id-keyed label MASK and the settings that made
        # them all belong to the old image. The bare-BF-load path ("Add Tiff File") has nothing running
        # after it — a session open runs _restore_cells / _restore_labels / _restore_seg_params BEHIND
        # this apply and overwrites them, so clearing here is safe for that path too. Without this the
        # previous well's cells stay resident, and because the new image is a DIFFERENT SIZE they render
        # at their old, smaller coordinate range — compressed into the top-left corner. (The former
        # behaviour only stripped each cell's FL readout and KEPT the cells, which is what produced the
        # mis-scaled stale overlay.) Cleared to the SegmentationState defaults: mosaic_cells a real
        # (mutable) empty list — the manual-draw path appends to it — and labels / seg_params None.
        # _well_slide_defaults_offered goes with them: the well-slide defaults are offered once per
        # IMAGE, so a new slide in the same run gets them again (_apply_well_slide_seg_defaults) — and
        # so does a diameter default still OWED to the old image for want of a scale. The diameter the
        # APP set for the old image goes back to auto BEFORE the pixel-size widget moves below: it was
        # converted at that image's scale, and the placeholder push would otherwise re-derive it — 83.8
        # µm became 231 px through 0.363 µm/px on a slide with no scale at all.
        self._state["mosaic_cells"] = []
        # ...and the Remove Debris group's own line, which is part of this same stale-per-image set. Every
        # sentence it can print is a statement about the image in hand -- "this image has no pixel size",
        # "load the bright field and segment the cells first" -- so a NEW bright field falsifies all of
        # them at once. Measured in the real offscreen window on 2026-09-28: after loading a second bright
        # field the panel still read "load the bright field and segment the cells first.", telling the
        # operator to load the image they had just loaded. Called directly, like every other sibling-mixin
        # method here (`_show_mosaic_cells` below): the surface itself no-ops when the panel has no label,
        # which is the state the gui_flows harness and the unit tests run in.
        self._set_debris_reason(None)
        self._reset_well_lock()                         # a new image's outlines start unlocked
        _to_auto = getattr(self, "_return_well_slide_diameter_to_auto", None)
        if callable(_to_auto):
            _to_auto()
        for _stale_seg in ("labels", "seg_params", "_well_slide_defaults_offered",
                           "_well_slide_diameter_owed"):
            self._state[_stale_seg] = None
        # ...and the focal-band plan computed over THOSE cells, with its signature, its selected band and
        # its cached pictures: the same five keys a session open clears (_restore_display). Left here, a
        # band selected on the old image stayed selected over the new one, and after a re-segmentation
        # one Export press wrote the old image's band cells under ids that now name other cells
        # (measured 2026-09-21: A3's 21 cells into slide_after_band_00_z+104.7.csv). The list, the status
        # line, the focus-surface readout and the drawn bands are the same plan's words and picture. The
        # state is cleared outside the try, so a repaint that raises cannot keep the plan.
        for _stale_band in ("band_plan", "_band_plan_sig", "selected_band", "band_field", "band_fill_rgba"):
            self._state[_stale_band] = None
        self._reset_export_cells()            # a new image starts at "All cells in the well" (2026-10-20)
        try:
            self._lbl_fb_status.setText("Bands: click “Compute Bands”.")
            self._refresh_focus_accuracy(None)
            self._refresh_band_list()
            self._refresh_band_overlay()
        except Exception:
            _logger.debug("repainting the cleared focal bands after a bright-field load failed",
                          exc_info=True)
        self._invalidate_sample_pts_cache()   # id-reused preview points against the old cells are stale
        self._show_mosaic_cells()             # WIPE the overlay items (dots + outlines), not just the store
        self._refresh_fl_status()
        self._refresh_readouts_indicator()

        # Clear corners
        self._do_reset_corners()

        import os as _os
        short = _os.path.basename(path)
        self._state["bf_orig_name"] = short
        self._lbl_bf_filename.setText(short)
        self._lbl_bf_filename.setStyleSheet("color: black;")
        # µm/pixel from the image's OWN metadata. WHERE it goes is the whole point of the
        # scale/registration split (see raman.imaging.image_scale):
        #
        #   _pxsz_spin                     -> the Cellpose cell diameter's fallback, and never the scale bar
        #   state["image_um_per_px"]       -> the MEASUREMENT scale: cell area in µm², µm gating, the
        #                                     laser-spot overlay, the scale bar. Read back via
        #                                     measurement_scale().
        #   state["um_per_px"]             -> NOT this. That field is the REGISTRATION scale.
        #
        # The metadata scale is deliberately kept OUT of um_per_px. A scale read from a file says how
        # big a pixel is; it says nothing about where the slide sits on the stage, and four export
        # interlocks read `um_per_px is None` as "this mount is not registered, block the export".
        # MEASURED 2026-09-07: a reopened committed well runs apply_reopen_safe_state (um_per_px ->
        # None, export blocked) and _refresh_fit_accuracy one line later (targeting_session, in
        # _restore_acquisition_sessions). Had the metadata scale reached um_per_px by either route,
        # reopen_export_block_reason would have returned None and the operator could have exported
        # stage coordinates built on the PREVIOUS mount's fit, with no warning. Pinned by
        # test_targeting_window + test_targeting_export.
        #
        # All four are assigned UNCONDITIONALLY, with "no metadata scale" falling back to NO SCALE and
        # never to the last image's. This is the NEW-IMAGE path and `_state` is one AppState reused
        # for the whole run, so a version that merely skipped the assignment did not leave the value
        # "untouched" — it kept the PREVIOUS IMAGE's µm/px silently, and every cell area in the new
        # image was then reported in µm² computed at the other image's scale (7769bbf). image_um_per_px
        # is routed into ImageState for the same reason, so well_scoped_keys covers it on a well swap.
        # The widget has no None, so it returns to the neutral shipped default.
        #
        # `um_per_px = None` is STATED here rather than left to the `_update_corner_ui()` below, which
        # re-runs _refresh_fit_accuracy and would also clear it (a fresh load has no landmarks —
        # `_do_reset_corners` just ran). Leaning on that made the invariant an accident of call ORDER
        # instead of a decision expressed in code, which is how 50635f5 came to claim in its message
        # the opposite of what the code did. A new image carries no registration; say so outright.
        #
        # The SESSION path needs no exception: it runs this apply at step 1 and re-establishes
        # everything behind it — _restore_landmarks (step 2) writes um_per_px on both branches of the
        # fit, and _restore_params (step 4) puts manifest["pixel_size_um"] back into the widget.
        # Pinned by test_session_carryover.
        from raman.imaging import image_scale as _iscale
        _sc = res.get("scale") or {}
        _umpp = float(_sc["um_per_px"]) if _sc.get("um_per_px") else None
        self._state["um_per_px"] = None                 # registration: a new image has none, ever
        # ...and the fitted SCALE with it. This is the ONE writer that clears `fit_um_per_px`: the fit
        # refresh deliberately leaves it (a cleared landmark table does not change the optics), so a new
        # image is the only event that really invalidates it. Unconditional for the same reason as the
        # three lines around it — `_state` is one AppState reused for the whole run, so a skipped
        # assignment keeps the PREVIOUS image's µm/px and reports every cell area in the new image at it.
        self._state["fit_um_per_px"] = None             # a different image has no fit of its own
        # ...and the fit measured in another well of the same CAPTURE with it, through its one writer, so
        # the scale and the provenance of the well it was measured in cannot come apart. The
        # same argument one scope wider, and the more dangerous case of it: the file just loaded may be no
        # part of that capture at all, and an inherited scale arrives with a sentence naming a well, a
        # landmark count and a residual that are all about ANOTHER image. It also SUPPRESSED the "this
        # image carries no pixel scale of its own" line below, because a scale was still in force
        # (review finding, 2026-09-23). The ImageState routing clears it on a well SWAP; a bright-field
        # load inside the open well is not one.
        _iscale.remember_capture_fit(self._state, None)
        self._state["image_um_per_px"] = _umpp          # measurement scale (None when the file has none)
        self._state["image_um_per_px_source"] = _iscale.SCALE_SOURCE_METADATA if _umpp else None
        # The widget is set HERE and not by the funnel below, because this is the one path that pushes
        # the shipped PLACEHOLDER: an image with no scale of its own must fall back to the neutral
        # default and never to the last image's number.
        self._pxsz_spin.setValue(_umpp if _umpp else _iscale.PIXEL_SIZE_DEFAULT_UM)
        _obj = _sc.get("objective")
        _said = f"{_obj}, from image metadata" if _obj else "from image metadata"
        if _umpp:
            self._log(f"  Scale: {_umpp:.4f} µm/px  ({_said})")
        # One funnel for the green label (_show_image_scale), so a scale that is later superseded by a
        # landmark fit is marked as such wherever it was stated. push_widget is False: the line above
        # already set it, including the placeholder case this funnel deliberately will not push.
        self._show_image_scale(_umpp, _said, push_widget=False)
        self._update_corner_ui()
        self._lbl_next_corner.setText(f"Next: {self._CORNER_LABELS[0]}")
        self._lbl_next_corner.setStyleSheet("font-weight: bold; color: #aa4400;")
        self._log(f"Loaded BF: {short}")

    def _load_bf_async(self, path):
        """Interactive BF load: read the (possibly multi-GB) file on a worker
        thread behind a busy dialog so the window stays responsive, then apply
        it on the main thread when ready."""
        path = str(path)
        if self._state.get("_bf_loading"):
            self._log("Still loading the previous image — please wait.",
                 color="orange")
            return
        import os as _os
        from raman.imaging import image_scale as _iscale_warn   # closed over by _on_done below
        self._state["_bf_loading"] = True
        self._mark_dirty()                            # loading a brightfield image is a saved change
        self._show_loading(f"Loading {_os.path.basename(path)} …")
        def _on_done(res):
            self._state["_bf_loading"] = False
            self._hide_loading()
            if isinstance(res, Exception):
                self._log(f"ERROR loading BF: {res}", color="red")
                return
            try:
                self._apply_bf_loaded(res)
            except Exception as exc:
                self._log(f"ERROR displaying BF: {exc}", color="red")
                return
            # The MEASUREMENT scale, not the registration field. `um_per_px` is now None after every
            # bright-field load by construction (a new image has no landmarks), so testing it here
            # would fire this warning on every load — including the loads that DID recover a real
            # scale from the file, which is precisely the opposite of what it is for.
            if _iscale_warn.measurement_scale(self._state)[0] is None:
                # Say it on the INTERACTIVE path only. The apply clears µm/px for an image that
                # carries none rather than inheriting the last image's, which is right but silent —
                # and the operator who had just set the scale from the objective picker would
                # otherwise see their cell areas quietly revert to px² with no explanation. The
                # session path runs the same apply and restores its own saved scale three steps
                # later, so saying it there would be noise about a value that is about to come back.
                self._log("  This image carries no pixel scale of its own — µm/px is unset, so cell "
                          "areas stay in px². Pick the imaging objective, or fit landmarks, to set it.",
                          color="orange")
            # ASK WHAT THIS IMAGE IS — one already-cropped well, or a slide holding several coverslips
            # (raman.session.image_layout; the 2026-09-28 report). Here, and nowhere else, for the same
            # reason the scale warning above is here: this is the INTERACTIVE path by construction. A
            # well swap (well_swap._materialize_fresh_well) and a session restore
            # (targeting_session._restore_bf) call _apply_bf_loaded DIRECTLY and never reach this
            # function, so no question is asked on either — a well opened from the plate IS one well,
            # and a restored session reads its own recorded answer back. The image is also already ON
            # SCREEN by now, so the operator answers while looking at the thing.
            self._ask_image_layout()

        # Read the (possibly multi-GB) file off the GUI thread; deliver the result / exception to
        # _on_done on the main thread. Keep the ref so the signals object isn't GC'd mid-load.
        from raman.core import qt_worker as _qw
        self._state["_bf_load_sig"] = _qw.run_in_thread(
            lambda: self._read_bf_arrays(path), _on_done, name="bf-load")

    # ---- what this image IS: one already-cropped well, or a slide (raman.session.image_layout) -----

    def _experiment_on_the_bus(self):
        """The open experiment, or None. Reached through the shared bus the controller registers
        (``targeting_shared["get_experiment"]``, beside ``commit_slide_regions`` / ``save_slide_wells``),
        so this window keeps knowing nothing about the Experiment page. None with no experiment open,
        and None in a test double that has no bus."""
        get = (getattr(self, "_targeting_shared", None) or {}).get("get_experiment")
        try:
            exp = get() if callable(get) else None
        except Exception:
            _logger.debug("the experiment could not be read off the shared bus", exc_info=True)
            return None
        return exp if getattr(exp, "folder", None) else None

    def _ask_image_layout(self):
        """Ask — or apply what this experiment already said — what the bright field just added IS.

        ONCE PER EXPERIMENT, which is Herb's own scoping ("when the user is in a new experiment upon
        adding a tiff"): it is a property of the acquisition run, not of a file. An operator who crops
        one well per image crops every well that way, and an 18-well PDMS experiment is a slide
        experiment throughout. Asking per image would put a modal in front of the operator on every
        tiff, which is the same complaint the 2026-09-22 floppy report made about the save button,
        relocated to the load button.

        A remembered answer is APPLIED, never silently: the status box says which way this image is
        being filed and where to change it. A remembered answer applied without a word would be the
        silent guess this whole build is against; applied with a word it is a stated assumption the
        operator can see and undo in one press.

        With no experiment open there is nothing to file under and nothing to ask: a standalone session
        keeps working exactly as it always has."""
        from raman.session import image_layout as _il
        exp = self._experiment_on_the_bus()
        if exp is None:
            if not _il.SLIDE_IS_OFFERED:
                # One already-cropped well, recorded at once (2026-10-16): there is no choice left to make,
                # and the "This Image Is" row an operator used to press for it is gone. Through the one
                # place an answer lands, so the line it logs is the no-experiment one — it says nothing is
                # filed yet, and that Save offers to create an experiment and asks which well.
                self._apply_image_layout_answer(_il.ONE_WELL, None, remember=False)
            return
        remembered = _il.default_for(exp)
        if not _il.SLIDE_IS_OFFERED:
            # Every image is one already-cropped well (Herb, 2026-10-16), so an experiment's remembered
            # answer — a slide, in an experiment that once held one — is not applied to a NEW tiff. What is
            # left to settle is only WHICH well, and the question below asks it when, and only when, no
            # well is open: with one open it returns at once and asks nothing.
            remembered = _il.ONE_WELL
        elif remembered and not self._remembered_must_be_asked_again(remembered, exp):
            self._apply_image_layout_answer(remembered, None, remember=False)
            return
        from raman.app import image_layout_dialog as _ild
        try:
            # The picker is withheld only when the save is already AIMED at a well, which is the very
            # predicate the floppy applies to honour "one already-cropped well"
            # (floppy_save.classify -> image_layout.aimed_at_a_well). Gating it on active_well_id
            # instead — a WEAKER fact — let the two disagree: with a well selected but the session not
            # aimed at its bundle, the dialog withheld the picker because "a well is open" and Save
            # then refused because "no well is open", leaving the operator no way to name the well from
            # either surface. Two places deciding one thing from different facts is the exact shape of
            # bug this build exists to remove, so they ask the same question. Nothing is pre-picked in
            # it (Herb, 2026-10-02: always ask, no preset) — not even the plate's selected well.
            answer, well_id = _ild.ask_layout(self, exp=exp,
                                              active_well=_il.aimed_at_a_well(self._state, exp),
                                              preset=remembered)
        except Exception as exc:
            # A dialog that could not be built or shown must leave the app REFUSING to file, never
            # filing on a default (verify_the_diagnostic_itself: the refusal is the safe outcome).
            _logger.exception("the image-layout question could not be put")
            self._log(f"  The question about this image could not be shown ({exc}).", color="red")
            answer, well_id = _il.UNANSWERED, None
        self._apply_image_layout_answer(answer, well_id, remember=True)

    def _remembered_must_be_asked_again(self, remembered, exp):
        """Must this experiment's remembered answer be PUT as a question anyway? Two cases, both
        measured on the real windows (2026-09-28, the second operator report on this build).

        **"One already-cropped well" with no well open.** The answer is a preference; WHICH well is a
        fact, and it is missing. Applied anyway it read as progress — "Filing this image as one
        already-cropped well.", naming no well — and the operator only discovered the app could not
        file it after segmenting, placing blanks and pressing Save. The dialog's well picker exists for
        exactly this missing fact, so the question is put: preset to the remembered answer, asking only
        what is not known. That keeps "asked once per experiment" for the ANSWER while never applying
        one the app cannot act on.

        **"A slide holding several coverslips" over the well the operator just opened.** In a slide
        experiment, opening an EMPTY well of the plate and loading one already-cropped well image into
        it made the remembered answer contradict the gesture: the save released the well the operator
        was working in and wrote the image as another slide of the experiment — word for word Herb's
        own reported symptom, reproduced for a slide operator. The remembered answer is a standing
        default, not a statement about THIS image, so where it provably disagrees with what the
        operator just did, the question is put instead. This is the one place the old deduction still
        earns its keep: not to decide anything, but to notice the disagreement."""
        from raman.session import image_layout as _il
        if remembered == _il.ONE_WELL:
            return _il.aimed_at_a_well(self._state, exp) is None
        if remembered == _il.SLIDE:
            from raman.app import floppy_save as _fs
            try:
                return _fs.looks_like_the_open_well(self._state, exp,
                                                   self._state.get("bf_img")) is True
            except Exception:
                _logger.debug("could not tell whether the image is the open well's", exc_info=True)
        return False

    def _file_under_the_well(self, exp, well_id, aimed):
        """Settle WHICH well "one already-cropped well" is filed under, ask the two questions that
        filing under it needs, and return the well the save is aimed at afterwards (or None).

        The route that matters here is the one with NO ``well_id``: the answer arrived from the
        experiment's memory, the save is already aimed at the open well, and the image on screen is not
        the image that well's bundle holds. Measured 2026-09-28 — a second tiff loaded into a B5 that
        already held a session rewrote ``wells/B5.zip`` (its image, its twenty cells and its ten
        blanks) with no confirmation, no warning and nothing to go back to, and the status box said
        only "Saved session -> B5.zip". ``image_layout.replacing_image_question`` had been written for
        exactly that and was unreachable, because its only caller required a ``well_id`` the remembered
        answer never carries. Both questions are now asked off the SAME predicate the floppy classifies
        with, so the load and the save cannot disagree about what "this image IS that well" means.

        An operator re-saving the well they opened, with that well's own image on screen, is asked
        nothing: that has always been allowed and is the common case."""
        from raman.app import dialogs as _dlg
        from raman.app import floppy_save as _fs
        from raman.session import image_layout as _il
        target = str(well_id) if well_id else aimed
        if not target:
            return aimed
        if not well_id and _fs.looks_like_the_open_well(self._state, exp, self._state.get("bf_img")):
            return aimed
        refused = _il.measured_well_refusal(exp, target)
        if refused:
            self._log(f"  {refused}", color="orange")
            _dlg.warn(self, refused)
            return _il.stop_aiming_at_the_well(self._state, exp)
        question = _il.replacing_image_question(exp, target)
        if question and not _dlg.confirm(self, question, destructive=True):
            self._log(f"  Well {target}'s saved session was left exactly as it was, so this image is "
                      f"not filed under a well. Choose the well in Load Bright Field Image ▸ This "
                      f"Image Is, or open another well from the Experiment page.", color="orange")
            return _il.stop_aiming_at_the_well(self._state, exp)
        # Filing under a well renames the image's circle, and a circle whose points were already exported
        # is renamed only when the operator confirms it by name (review 2026-10-02).
        renaming = self._renaming_exported_circle_question(target)
        if renaming and not _dlg.confirm(self, renaming, destructive=True):
            self._log(f"  This image was not filed under {target}: its circle keeps its name, so the point "
                      f"lists already exported from it still load back into it. To file it under the well "
                      f"its circle is named, press Find Well Outline in the Well panel and choose that "
                      f"well.", color="orange")
            return _il.stop_aiming_at_the_well(self._state, exp)
        _il.aim_at_well(self._state, exp, target)
        return _il.aimed_at_a_well(self._state, exp)

    def _apply_image_layout_answer(self, answer, well_id=None, *, remember=True):
        """Record ``answer`` for the image on screen, act on it, say so, and show it in the control.

        The ONE place an answer lands, whichever way it arrived — the dialog on a load, the experiment's
        remembered answer, or the operator changing the radio buttons afterwards. ``remember`` is False
        for an answer that CAME from the experiment's record, so re-applying it cannot rewrite it.

        "One already-cropped well" with a well named aims the save at that well's bundle, which is
        exactly what opening a well from the plate does. Nothing else about the session is touched: the
        cells, the blanks, the landmarks and the scale in force stay where they are and the ordinary
        session writer carries them, so changing the answer costs one press rather than an hour."""
        from raman.session import image_layout as _il
        exp = self._experiment_on_the_bus()
        _il.record_answer(self._state, answer)
        if answer in _il.ANSWERS and remember and exp is not None:
            _il.remember_default(exp, answer)
        aimed = _il.aimed_at_a_well(self._state, exp) if exp is not None else None
        if answer == _il.ONE_WELL and exp is not None:
            # Both routes into "file it under a well" — a well named in the dialog, and a well already
            # aimed at because the experiment's remembered answer was applied — go through ONE helper.
            # The confirmation that protects the well's existing session was reachable from only one of
            # them, and the unreachable one is the route an operator actually takes.
            aimed = self._file_under_the_well(exp, well_id, aimed)
            if aimed:
                self._well_was_filed(aimed)
        # A well NAMED and not filed was refused or not confirmed, and said so in orange just above; "Filing
        # this image as one already-cropped well" under that would be untrue (review 2026-10-02).
        refused = answer == _il.ONE_WELL and exp is not None and bool(well_id) and not aimed
        if answer in _il.ANSWERS and exp is None:
            # NOTHING can be filed with no experiment open, and "Filing this image as…" said otherwise
            # (Herb, 2026-10-02): the answer is recorded and the line says what will file it.
            self._log(_il.no_experiment_line(answer, well_id), color="orange")
        elif answer is not None and not refused:
            self._log(_il.applied_line(answer, aimed if answer == _il.ONE_WELL else None),
                      color=None if answer in _il.ANSWERS else "orange")
        self._sync_image_layout_row()

    def _well_was_filed(self, well_id):
        """The image on screen is now filed under ``well_id`` (``image_layout.aim_at_well``): tell the plate,
        and name the image's one well after it.

        ``aim_at_well`` sets the experiment's active well and aims the save, and nothing else did the rest:
        the controller's plate selection still named whatever well was clicked last, the title had no well
        in it and ``state["active_well_id"]`` (which the read-back of returned spectra keys on) stayed
        None — measured 2026-10-02, a well filed through the dialog read "… — Unsaved changes" with no well
        named. The controller publishes all three through ``well_filed`` on the shared bus, the route it
        already uses for ``get_experiment``.

        And the circle: Herb's decision is that a one-well image's well IS the well it is filed under, so
        a circle Find Well named before the filing (by an earlier answer, or by the positional A1 an older
        build gave it) takes the filed well's name now — its exported points are tagged with it, and a
        result read back into the well keeps only the points tagged for it."""
        tell = (self._targeting_shared or {}).get("well_filed")
        if callable(tell):
            try:
                tell(well_id)
            except Exception:
                _logger.exception("the controller could not be told the image was filed under %s", well_id)
        self._follow_the_filed_well(well_id)

    def _ask_which_well_this_image_is(self):
        """Ask which well a one-well image is, for its circle's name. ``(answer, well_id)``.

        Put by Find Well and by Segment Cells' automatic placement when the one circle of an image that is
        not a slide has no well to be named after — no experiment open, or no well of it aimed at. It was
        named by its POSITION (``grid_well_ids``: one circle is row A, column 1, so always A1), and that name
        is the tag on every exported point, so an image filed under B3 exported ``A1__…`` and its results
        loaded nothing into B3. The question is the image-layout one, with the well picker shown whether or
        not an experiment is open and NOTHING pre-picked (Herb, 2026-10-02: always ask, no preset).

        The answer lands where every answer lands (:meth:`_apply_image_layout_answer`): in an experiment
        "one already-cropped well of B3" FILES it under B3, with that path's refusal and confirmation, and
        the circle takes the well it is filed under; with none open it is recorded and names the circle.
        A SLIDE answer is returned so the caller names the circles as a slide's. A well ANSWERED whose filing
        was refused (it holds Raman) or not confirmed comes back as ``FILING_REFUSED``, so the circle's
        reason says that and not "it was not answered" (review 2026-10-02)."""
        from raman.app import image_layout_dialog as _ild
        from raman.session import image_layout as _il
        exp = self._experiment_on_the_bus()
        current = _il.answer_in(self._state)
        try:
            # The wells of the plate ON SCREEN, folder or not: with none, that is the plate Save As turns
            # into a new experiment, so a well picked here is one that experiment will have (2026-10-22).
            get = (getattr(self, "_targeting_shared", None) or {}).get("get_experiment")
            plate = exp if exp is not None else (get() if callable(get) else None)
            answer, well_id = _ild.ask_layout(self, exp=exp, preset=current if current in _il.ANSWERS else None,
                                              wells=_wells_of_a_plate(plate), prompt=_ild.WHICH_WELL_PROMPT,
                                              hint=None if exp is not None else _ild.NO_EXPERIMENT_HINT)
        except Exception as exc:
            _logger.exception("the which-well question could not be put")
            self._log(f"  The question about which well this image is could not be shown ({exc}).",
                      color="red")
            return _il.UNANSWERED, None
        if answer not in _il.ANSWERS or (answer == _il.ONE_WELL and not well_id):
            return _il.UNANSWERED, None
        self._apply_image_layout_answer(answer, well_id, remember=True)
        if answer == _il.ONE_WELL and exp is not None:
            filed = _il.aimed_at_a_well(self._state, exp)
            if not filed:
                from raman.targeting.targeting_slide_regions import FILING_REFUSED
                return FILING_REFUSED, None
            return answer, filed
        return answer, well_id

    def _sync_image_layout_row(self):
        """Show the answer in force in the permanent "This Image Is" control, without firing its own
        handler (this is reporting what was recorded, not the operator choosing it again)."""
        from raman.session import image_layout as _il
        answer = _il.answer_in(self._state)
        for key, rb in (getattr(self, "_image_layout_buttons", None) or {}).items():
            rb.blockSignals(True)
            try:
                rb.setChecked(key == answer)
            finally:
                rb.blockSignals(False)
        # The Slide Wells panel follows the answer: in full for a slide, compact for one well.
        _sync_wells = getattr(self, "_sync_slide_wells_mode", None)
        if callable(_sync_wells):
            _sync_wells()

    def _on_image_layout_chosen(self, answer):
        """The permanent control: the operator changing their mind, with no dialog and no rework.

        It re-records the image's answer AND the experiment's remembered answer, so the next tiff of
        this experiment follows the corrected one. A wrong answer cost Herb an hour of rework once; it
        must never cost that again, and because the work lives in the session on screen rather than in
        the classification, the next Save simply files the same work the other way."""
        from raman.session import image_layout as _il
        exp = self._experiment_on_the_bus()
        # "One already-cropped well" with no well aimed is an answer the app cannot ACT on, and the
        # thing that is missing is missing whether or not the answer CHANGED. So "you already said
        # that" is not on its own a reason to do nothing — it is what turned the refusal's own
        # instruction into a dead end (measured 2026-09-28: the refusal said "Choose in Load Bright
        # Field Image ▸ This Image Is", that control already showed the option wanted, and pressing it
        # did nothing at all; the only escape was to tick the WRONG option first, which rewrote the
        # experiment's remembered answer on the way past).
        needs_the_well = (answer == _il.ONE_WELL and exp is not None
                          and _il.aimed_at_a_well(self._state, exp) is None)
        if _il.answer_in(self._state) == answer and not needs_the_well:
            # Nothing to change, but a press Qt read as an UN-tick must not leave the control blank:
            # this control's job is to report what the save will do, so it is re-stated.
            self._sync_image_layout_row()
            return
        well_id = None
        if needs_the_well:
            from raman.app import image_layout_dialog as _ild
            _, well_id = _ild.ask_layout(self, exp=exp, active_well=None, preset=_il.ONE_WELL)
        self._apply_image_layout_answer(answer, well_id, remember=True)
        self._mark_dirty()

    def _on_scalebar_moved(self):
        from raman.core import scale_bar as _sb
        fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
        _p = self._scalebar_roi.pos()
        _sbst = self._state.setdefault("scale_bar", _sb.default_settings())
        _sbst_pos = [float(_p.x()) * fac, float(_p.y()) * fac]
        _sbst["pos"] = _sbst_pos
        try:
            # persist SCREEN-relative (strip the view_rot compensation _refresh added)
            _sbst["angle"] = _sb.roi_to_screen_angle(
                self._scalebar_roi.angle(), self._state.get("view_rot", 0))
        except Exception:
            _logger.debug("scale bar angle capture on move failed", exc_info=True)
        try:
            self._place_scalebar_text(float(self._scalebar_roi.size()[0]))
        except Exception:
            _logger.debug("scale bar label reposition on move failed", exc_info=True)

    def _on_load_fl_channel(self, cid):
        """A color row's Add / Replace Tiff File: pick that color's tiff (the dialog title names the
        color), confirm when replacing would discard that color's readouts or gate, then load it off the
        GUI thread."""
        from raman.app import dialogs
        from raman.imaging import fl_slots as _fls
        if self._state.get("bf_img") is None:
            self._log("Load a brightfield image first.", color="red")
            return
        if self._state.get("_fl_loading") or self._state.get("_fl_rotating"):
            self._log("Still loading or rotating a fluorescence image — please wait.", color="orange")
            return
        label = _fls.SLOT_BY_CID[cid].label
        path = dialogs.get_open_file(self, f"Select the {label} fluorescence tiff",
                                     filt="Images (*.tif *.tiff)")
        if not path:
            return
        if not self._fl_discard_confirmed(cid, "Replacing"):
            return
        # Marked unsaved once the image is ON the row (_load_fl_channel_async), never for a refused file.
        self._load_fl_channel_async(path, cid)

    def _on_excl_vis(self, on):
        self._state["layer_display"]["excluded_cells"]["visible"] = bool(on)
        # The purple (manual-excluded) fill path is always built; _apply_layer_display
        # toggles its visibility, so no coverage rebuild is needed here.
        self._apply_layer_display()

    def _resync_excl(self):
        self._chk_excl.blockSignals(True)
        self._chk_excl.setChecked(
            bool(self._state["layer_display"]["excluded_cells"]["visible"]))
        self._chk_excl.blockSignals(False)

    def _on_sb_vis(self, on):
        self._state["scale_bar"]["visible"] = bool(on)
        self._refresh_scale_bar()

    def _on_sb_thick(self, v):
        self._state["scale_bar"]["thickness"] = int(v)
        self._refresh_scale_bar()

    def _on_sb_font(self, v):
        self._state["scale_bar"]["font_size"] = int(v)
        self._refresh_scale_bar()

    def _on_open_bf(self):
        from raman.app import dialogs
        path = dialogs.get_open_file(
            self, "Select BF mosaic", filt="Images (*.tif *.tiff *.png *.bmp)")
        if path:
            self._load_bf_async(path)

    def _on_rotate(self):
        self._state["view_rot"] = (int(self._state.get("view_rot", 0)) + 90) % 360
        self._apply_view_rot()
        # Re-counter the new viewport rotation so the scale bar stays horizontal on
        # screen (its stored angle is screen-relative, not data-space).
        try:
            self._refresh_scale_bar()
        except Exception:
            _logger.debug("scale bar refresh after view rotation failed", exc_info=True)

    def _on_flip_h(self, on):
        self._state["view_flip_h"] = bool(on); self._apply_view_flip()

    def _on_flip_v(self, on):
        self._state["view_flip_v"] = bool(on); self._apply_view_flip()

    def _reset_bc(self):
        """Reset: the SELECTED channel's brightness, contrast and opacity back to their defaults. The
        other channels keep theirs."""
        which = self._bc_target()
        self._bc_vals[which] = [0, 0]
        for _s in (self._sld_bright, self._sld_contrast):
            _s.blockSignals(True); _s.setValue(0); _s.blockSignals(False)
        self._apply_levels(which)
        self._reset_opacity(which)

    def _on_bc_slider(self, _=None):
        which = self._bc_target()
        self._bc_vals[which] = [self._sld_bright.value(), self._sld_contrast.value()]
        self._apply_levels(which)

    def _toggle_nuclei(self, on):
        self._nucleus_overlay_item.setVisible(
            bool(on) and self._state.get("nucleus_mask") is not None)

    def _toggle_outlines(self, on):
        self._mosaic_outlines_item.setVisible(on)
        self._mosaic_flagged_outlines_item.setVisible(on)
        self._mosaic_manual_outlines_item.setVisible(on)
        self._mosaic_excl_outlines_item.setVisible(on)
        self._mosaic_region_outlines_item.setVisible(on)
