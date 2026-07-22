"""clustering_panel.py — the Results/Analysis "Clustering" tab (PCA/UMAP/t-SNE embeddings + K-means/HDBSCAN overlay + scree/loadings), extracted from napari_explorer.main() (roadmap E13 stage B), then class-wrapped into the _ClusteringPanel controller (panel class-wrap refactor). Each cluster-exclusive helper (_build_pca/umap/tsne, _embedding_widget, _add_clustering_overlay, _make_scree/loadings_widget, _analysis_plot_polish, _placeholder) is a method whose body is byte-for-byte the original closure, preceded by a capture-binding preamble that re-binds its free vars as same-named locals from self (_dep = self._dep) — so no body moved. The external deps (the two shared embedding-cache closures, the cluster palette, the CSS helper, the persisted tab-state dict, the embed precompute/refresh + fit/params helpers, the tick font, _color_for_cid/_silhouette_indicator_html/_apply_selection_to_scatter) are injected as keyword-only params with their original names and stored on self; the small tab-swap closures (_swap/_build_now/_maybe_build/_on_embed_done/_on_inner_changed) stay nested in _build. build_clustering_widget is now a thin factory (returns _ClusteringPanel(...).root) so main()'s _build_clustering_widget delegator and the AnalysisPanel injection are unchanged."""

from qtpy.QtCore import Qt, QSize, QTimer
from qtpy.QtWidgets import (QApplication, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSpinBox,
                            QTabWidget, QVBoxLayout, QWidget)
import pyqtgraph as pg
import numpy as np

from raman.core.app_logging import get_logger as _get_logger
from raman.analysis import substrate_confound as _sc
from raman.analysis.embedding_scatter import scatter_widget as _scatter_widget

_logger = _get_logger("clustering")

# SUBSTRATE-CONFOUND WIRING (2026-07-22). Three of the verbatim-body methods below
# (_build_pca / _build_umap / _build_tsne) and _add_clustering_overlay are no longer
# byte-identical to the original closures: each now measures `substrate_confound` on the data it
# is about to draw and paints the verdict into the tab. Nothing else about them moved.
#
# WHY IT LABELS RATHER THAN REFUSES. `imaging/nucleus_confound` blocks its comparison, and that is
# right for a hypothesis test — a confounded p-value has no residual use. An embedding does: it is
# still the correct tool for finding a dead outlier, a mis-focused cell or plate-position batch
# structure, and all three survive a contaminated axis intact. Refusing to draw it would remove a
# working diagnostic in order to prevent a misreading, so the misreading is what gets removed
# instead — the banner above the plot, the renamed axis, the contradicted silhouette line and the
# renamed export column together make the chemical reading unavailable while the plot stays.

# The t-SNE scatter uniquely shares its row with a fixed-width side colorbar (~258 px, shown once an
# animation is generated). PCA/UMAP scatters keep the default 420 px minimum, but for t-SNE that would
# push the whole tab's minimum width to ~736 px (scatter 420 + colorbar 258 + box/stack margins ~58)
# and force a horizontal scroll bar the moment the colorbar appears on any pane narrower than that —
# exactly what happens on a 150%-scaled HiDPI display where the Results pane is only ~615 logical px.
# The tab's minimum width is scatter_min + 316, so 240 keeps it at ~556 px, comfortably inside that
# pane (and shrinking to ~556 px panes) while the scatter still Expands to fill wide panels.
_TSNE_SCATTER_MIN_W = 240


def tsne_anim_accessors(ctx):
    """Return (get, set) closures that bridge the perplexity-animation panel's settings to the
    live targeting AppState under key ``"tsne_animation"`` — the SAME object the session
    save/restore chain reads (targeting_session <-> tsne_animation.json). ``ctx.app_state`` is
    the shared AppState (published by ResultsWindow). When it is absent (no BF loaded yet, or a
    bare test ctx), the closures fall back to a plain ctx attribute so the panel still works
    in-session. Without this bridge panel-changed settings would land on a transient ctx attribute
    and never reach the session (dead persistence in both directions)."""
    def _get():
        st = getattr(ctx, "app_state", None)
        if st is not None:
            return st.get("tsne_animation")
        return getattr(ctx, "tsne_animation", None)

    def _set(d):
        st = getattr(ctx, "app_state", None)
        if st is not None:
            st["tsne_animation"] = d
        else:
            setattr(ctx, "tsne_animation", d)

    return _get, _set


def tsne_gifs_accessors(ctx):
    """Return a `get_store()` that yields the live perplexity-GIF `ZipGifStore`, held on the shared
    AppState under key "tsne_gif_store" (the SAME object the session save/restore chain reads/writes
    via targeting_session). Creates + stashes an empty store the first time. When AppState is absent
    (no BF loaded / bare test ctx), it falls back to a ctx attribute so the gallery still works
    in-session (scratch-only)."""
    def _get_store():
        from raman.session.gif_store import ZipGifStore
        st = getattr(ctx, "app_state", None)
        if st is not None:
            store = st.get("tsne_gif_store")
            if store is None:
                store = ZipGifStore()
                st["tsne_gif_store"] = store
            return store
        store = getattr(ctx, "tsne_gif_store", None)
        if store is None:
            store = ZipGifStore()
            setattr(ctx, "tsne_gif_store", store)
        return store
    return _get_store


class _ClusteringPanel:
    def __init__(self, ctx=None, *, _cache_load_embedding, _cache_save_embedding, _cluster_palette, _embed_precompute, _embed_refresh, _embedding_fit, _embedding_params_str, _label_css, _results_tab_state, _tick_font, _color_for_cid, _silhouette_indicator_html, _apply_selection_to_scatter):
        self.ctx = ctx
        self._cache_load_embedding = _cache_load_embedding
        self._cache_save_embedding = _cache_save_embedding
        self._cluster_palette = _cluster_palette
        self._embed_precompute = _embed_precompute
        self._embed_refresh = _embed_refresh
        self._embedding_fit = _embedding_fit
        self._embedding_params_str = _embedding_params_str
        self._label_css = _label_css
        self._results_tab_state = _results_tab_state
        self._tick_font = _tick_font
        self._color_for_cid = _color_for_cid
        self._silhouette_indicator_html = _silhouette_indicator_html
        self._apply_selection_to_scatter = _apply_selection_to_scatter
        self.root = None
        # Measured ONCE per panel and shared by all three sub-tabs: the glass proxy is a property of
        # the dataset, not of how it is projected. `_gp_rows` pins the row count it was measured at,
        # so a ctx whose data changed shape can never be scored against a stale proxy.
        self._gp = None
        self._gp_rows = None
        self._build()

    def _add_clustering_overlay(self, entry, coords, container_layout, ctx=None):
        """Add a method dropdown + per-method param spin + silhouette label
        below an embedding scatter. Selecting K-means / HDBSCAN clusters
        ON THE 2-D EMBEDDING COORDS and re-colors the dots; selecting None
        restores the group/selection palette."""
        # capture-binding preamble: re-bind free vars as same-named locals (verbatim body below)
        _apply_selection_to_scatter = self._apply_selection_to_scatter
        _cluster_palette = self._cluster_palette
        _color_for_cid = self._color_for_cid
        _silhouette_indicator_html = self._silhouette_indicator_html
        from qtpy.QtWidgets import QComboBox

        sil_label = QLabel("")
        sil_label.setStyleSheet("color: gray; padding: 2px;")
        sil_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sil_label.setWordWrap(True)

        def _cluster_verdict(labels):
            """Measure whether THESE labels partition the cell-to-glass balance, park the verdict on the
            entry so the export can pick it up, and return the red line for the silhouette
            read-out. Runs on every re-cluster because K and method change the labels — a verdict
            measured for K=3 says nothing about K=7. Never raises: the overlay must keep working
            even if the diagnostic cannot."""
            entry["_cluster_confound"] = None
            if labels is None:
                return ""
            try:
                gp = self._glass_proxy(ctx, len(entry["ids"]))
                if not gp.valid:
                    entry["_cluster_confound"] = {"cluster_eta2": None,
                                                  "proxy_invalid_reasons": list(gp.reasons)}
                    return ""
                m = _sc.cluster_coupling(labels, gp.primary)
                entry["_cluster_confound"] = m
                return _sc.cluster_verdict_html(m)
            except Exception:
                _logger.warning("cluster substrate-confound check failed", exc_info=True)
                return ""

        method_combo = QComboBox()
        method_combo.addItems(["None", "K-means", "HDBSCAN"])
        method_combo.wheelEvent = lambda e: e.ignore()

        k_lbl  = QLabel("K:")
        k_spin = QSpinBox()
        k_spin.setRange(2, 8); k_spin.setValue(3)
        k_spin.setKeyboardTracking(False)
        k_spin.wheelEvent = lambda e: e.ignore()

        msize_lbl  = QLabel("Min size:")
        msize_spin = QSpinBox()
        msize_spin.setRange(2, 50); msize_spin.setValue(5)
        msize_spin.setKeyboardTracking(False)
        msize_spin.wheelEvent = lambda e: e.ignore()

        # Select-cluster mode toggle. When checked, clicking any dot in this
        # plot selects every cell sharing that dot's cluster label (instead of
        # toggling just the clicked cell). Disabled until a clustering method
        # has actually computed labels — there's no cluster to pick from when
        # the overlay is "None". Auto-resets on method/param change because
        # the cluster IDs change too — a stale "cluster 2" no longer means the
        # same thing after re-running.
        sel_btn = QPushButton("Select Cluster")
        sel_btn.setCheckable(True)
        sel_btn.setEnabled(False)
        sel_btn.setToolTip(
            "When ON, clicking a dot selects every cell in that dot's cluster "
            "(toggles the whole group on/off)."
        )
        entry["_select_cluster_btn"] = sel_btn

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Cluster overlay:"))
        controls.addWidget(method_combo)
        controls.addWidget(k_lbl)
        controls.addWidget(k_spin)
        controls.addWidget(msize_lbl)
        controls.addWidget(msize_spin)
        controls.addStretch(1)
        controls.addWidget(sel_btn)

        def _set_visibility(method):
            k_lbl.setVisible(method == "K-means")
            k_spin.setVisible(method == "K-means")
            msize_lbl.setVisible(method == "HDBSCAN")
            msize_spin.setVisible(method == "HDBSCAN")

        def _apply():
            method = method_combo.currentText()
            _set_visibility(method)
            # Reset select-cluster button on every re-cluster — labels are
            # about to change, so prior "cluster N selected" semantics no
            # longer apply. Defaults: unchecked + disabled + no labels. The
            # K-means / HDBSCAN branches re-enable on success.
            sel_btn.setChecked(False)
            sel_btn.setEnabled(False)
            entry["_cluster_labels"] = None
            entry["_cluster_confound"] = None   # a verdict for the OLD labels must not outlive them
            if method == "None":
                # Restore base group/selection colors (recompute fresh so
                # any new group memberships are reflected).
                for i, base in enumerate(entry["base_spots"]):
                    cid = int(entry["ids"][i])
                    base["brush"] = pg.mkBrush(_color_for_cid(cid, ctx))
                sil_label.setText("")
            elif method == "K-means":
                try:
                    from sklearn.cluster import KMeans
                    from sklearn.metrics import silhouette_score
                except ImportError:
                    sil_label.setText("scikit-learn not installed")
                    return
                K = k_spin.value()
                from raman.core.analysis_seed import ANALYSIS_SEED as _seed
                km = KMeans(n_clusters=K, random_state=_seed, n_init=10)
                labels = km.fit_predict(coords)
                try:
                    sil = silhouette_score(coords, labels)
                except Exception:
                    sil = float("nan")
                for i, base in enumerate(entry["base_spots"]):
                    base["brush"] = pg.mkBrush(
                        _cluster_palette[labels[i] % len(_cluster_palette)]
                    )
                sil_label.setText(
                    f"K-means K={K}  •  silhouette = {sil:.3f}  "
                    f"{_silhouette_indicator_html(sil)}"
                    f"{_cluster_verdict(labels)}"
                )
                entry["_cluster_labels"] = labels
                sel_btn.setEnabled(True)
            elif method == "HDBSCAN":
                try:
                    import hdbscan
                    from sklearn.metrics import silhouette_score
                except ImportError:
                    sil_label.setText("HDBSCAN not installed — pip install hdbscan")
                    return
                min_size = msize_spin.value()
                clusterer = hdbscan.HDBSCAN(min_cluster_size=min_size)
                labels = clusterer.fit_predict(coords)
                for i, base in enumerate(entry["base_spots"]):
                    lab = int(labels[i])
                    if lab == -1:
                        base["brush"] = pg.mkBrush((128, 128, 128, 120))  # noise
                    else:
                        base["brush"] = pg.mkBrush(
                            _cluster_palette[lab % len(_cluster_palette)]
                        )
                mask = labels != -1
                n_clust = int(len(set(labels)) - (1 if -1 in labels else 0))
                n_noise = int((labels == -1).sum())
                try:
                    sil = (silhouette_score(coords[mask], labels[mask])
                           if mask.sum() > 1 and n_clust > 1 else float("nan"))
                except Exception:
                    sil = float("nan")
                sil_label.setText(
                    f"HDBSCAN: {n_clust} clusters, {n_noise} noise (grey)"
                    f"  •  silhouette = {sil:.3f}  "
                    f"{_silhouette_indicator_html(sil)}"
                    f"{_cluster_verdict(labels)}"
                )
                entry["_cluster_labels"] = labels
                sel_btn.setEnabled(True)
            _apply_selection_to_scatter(entry, ctx)

        # Add the controls to the parented layout FIRST. This parents k_lbl /
        # k_spin / msize_lbl / msize_spin to the container widget *before*
        # _set_visibility runs. Otherwise setCurrentText below fires _apply →
        # _set_visibility → k_spin.setVisible(True) while the spinbox is still
        # parentless, and Qt shows a parentless widget made visible as a brief
        # floating top-level window (the stray flash on first Results/Analysis).
        # Wrap the overlay (controls + silhouette label) in one widget stored on `entry` so the
        # perplexity animation can hide it while it owns the scatter (its own coloring would fight
        # the cluster overlay), and show it again when the animation is collapsed.
        from qtpy.QtWidgets import QWidget as _QWidget, QVBoxLayout as _QVBox
        _overlay_w = _QWidget()
        _overlay_lay = _QVBox(_overlay_w); _overlay_lay.setContentsMargins(0, 0, 0, 0)
        _overlay_lay.addLayout(controls); _overlay_lay.addWidget(sil_label)
        entry["_overlay_widget"] = _overlay_w
        container_layout.addWidget(_overlay_w)

        method_combo.currentTextChanged.connect(_apply)
        k_spin.valueChanged.connect(_apply)
        msize_spin.valueChanged.connect(_apply)
        # Default to K-means so the user sees cluster coloring + a ready
        # Select-cluster button immediately on opening the tab — no extra
        # click needed to start exploring. setCurrentText fires _apply via
        # the currentTextChanged signal connected just above, which both
        # runs K-means AND updates spin-box visibility, so we don't need
        # the separate _set_visibility call any more.
        method_combo.setCurrentText("K-means")

    # ------------------------------------------------------------------
    # Substrate confound: measure, then paint the verdict into the tab
    # ------------------------------------------------------------------
    def _glass_proxy(self, ctx, n_rows):
        """The per-cell glass-fraction proxy for THIS dataset, measured on the RAW arm.

        Cached on the panel because all three sub-tabs embed the same matrix. ``n_rows`` is the
        row count of the matrix about to be embedded; a raw arm of a different length is refused
        rather than truncated, because a silent misalignment would score every cell against
        another cell's spectrum. Never raises: any failure yields an unvalidated proxy, which
        `assess` reports as "not evaluated" and never as a pass."""
        if self._gp is not None and self._gp_rows == n_rows:
            return self._gp
        gp = _sc.GlassProxy()
        try:
            get_raw = getattr(ctx, "get_raw", None)
            raw, wn_raw = get_raw() if callable(get_raw) else (None, None)
            if raw is not None and int(np.asarray(raw).shape[0]) != int(n_rows):
                gp.reasons.append(
                    f"the RAW arm has {np.asarray(raw).shape[0]} rows against {n_rows} being "
                    "embedded, so the two cannot be matched cell for cell")
            else:
                gp = _sc.glass_proxy(raw, wn_raw)
        except Exception:
            _logger.warning("substrate glass proxy could not be measured", exc_info=True)
            gp = _sc.GlassProxy()
            gp.reasons.append("the glass proxy raised while being measured (see the log)")
        self._gp, self._gp_rows = gp, n_rows
        return gp

    def _substrate_report(self, ctx, spec, coords, scores=None, components=None,
                          cluster_labels=None, variance_ratio=None):
        """Measure the substrate confound on the rows this tab is about to draw and assess it.

        ``scores``/``components`` are supplied by the PCA tab only; UMAP and t-SNE have neither, so
        their verdict rests on the neighbourhood statistic and the L2 share — which is exactly why
        those two metrics exist. Returns a report even on failure (verdict "caveat"), so a broken
        diagnostic can never present as a clean one."""
        try:
            gp = self._glass_proxy(ctx, int(np.asarray(spec).shape[0]))
            wn = getattr(ctx, "wavenumbers", None)
            m = _sc.embedding_confound_metrics(
                spectra=spec, wn=wn, coords=coords, components=components, scores=scores,
                cluster_labels=cluster_labels, proxy=gp,
                explained_variance_ratio=variance_ratio)
            return _sc.assess(m)
        except Exception:
            _logger.warning("substrate-confound diagnostic failed", exc_info=True)
            rep = _sc.SubstrateReport()
            rep.not_evaluated.append(
                "The substrate-confound diagnostic raised and could not be completed (see the "
                "log). Unmeasured is not the same as clean.")
            rep.verdict = "caveat"
            return rep

    def _confound_banner(self, report):
        """The verdict block that goes ABOVE the scatter, or None when the check passed.

        Above, not below: a caveat under a plot is read after the plot has already been believed.
        The full ``findings`` sentences ride along as the tooltip so the argument is one hover away
        without turning the banner into a wall of text."""
        html = _sc.banner_html(report)
        if not html:
            return None
        lbl = QLabel(html)
        lbl.setWordWrap(True)
        lbl.setTextFormat(Qt.TextFormat.RichText)
        lbl.setObjectName("substrateConfoundBanner")
        detail = report.findings or report.not_evaluated or report.warnings
        if detail:
            lbl.setToolTip("\n\n".join(detail))
        return lbl

    def _apply_axis_notes(self, scatter, report, axis_components=None, coords=None, proxy=None):
        """Rename any plotted axis that IS the contamination.

        This is the "refuse the interpretation, keep the plot" half of the decision: the banner can
        be scrolled past, but an axis still labelled 'PC1 (79.2%)' and nothing else invites the
        reader to name it after its variance instead of after what it measures. Guarded — a
        renaming failure must never cost the user the scatter."""
        try:
            notes = _sc.axis_notes(report, axis_components, coords=coords, proxy=proxy)
            for ax, side in ((0, "bottom"), (1, "left")):
                if ax in notes:
                    axis = scatter.getAxis(side)
                    cur = axis.labelText or ""
                    axis.setLabel(f"{cur}  {notes[ax]}", **self._label_css)
        except Exception:
            _logger.debug("substrate axis relabelling skipped", exc_info=True)

    def _analysis_plot_polish(self, plot):
        """Shared polish for every Analysis-tab plot: disable autoSIPrefix
        (the '(x0.001)' annotation that widens labels off the white area),
        apply the standard tick font, and defer a centering pass so labels
        sit centered on the ViewBox rather than the AxisItem extent."""
        # capture-binding preamble: re-bind free vars as same-named locals (verbatim body below)
        _tick_font = self._tick_font
        plot.getAxis("left").enableAutoSIPrefix(False)
        plot.getAxis("bottom").enableAutoSIPrefix(False)
        plot.getAxis("left").setStyle(tickFont=_tick_font)
        plot.getAxis("bottom").setStyle(tickFont=_tick_font)

        def _recenter():
            try:
                vb = plot.plotItem.vb
                vb_rect = vb.sceneBoundingRect()
                bot = plot.getAxis("bottom").label
                b_rect = bot.sceneBoundingRect()
                bot.setPos(
                    bot.pos().x() + (vb_rect.center().x() - b_rect.center().x()),
                    bot.pos().y(),
                )
                lft = plot.getAxis("left").label
                l_rect = lft.sceneBoundingRect()
                lft.setPos(
                    lft.pos().x(),
                    lft.pos().y() + (vb_rect.center().y() - l_rect.center().y()),
                )
            except Exception:
                _logger.debug("axis label recentering skipped", exc_info=True)
        QTimer.singleShot(0, _recenter)

    def _build_pca(self, ctx=None):
        """PCA scatter + cluster overlay dropdown (None / K-means / HDBSCAN)
        + scree + loadings. Clustering runs on the full n-component PCA
        representation, not just the 2D scatter coords — more info for the
        clustering algorithm than what's visible. The 2D scatter is for
        visualization only."""
        # capture-binding preamble: re-bind free vars as same-named locals (verbatim body below)
        _add_clustering_overlay = self._add_clustering_overlay
        _embedding_widget = self._embedding_widget
        _make_loadings_widget = self._make_loadings_widget
        _make_scree_widget = self._make_scree_widget
        _placeholder = self._placeholder
        get_data = ctx.get_data
        wavenumbers = ctx.wavenumbers
        reg = ctx.scatters
        try:
            from sklearn.decomposition import PCA
        except ImportError:
            return _placeholder("PCA needs scikit-learn — pip install scikit-learn")
        spec, ids = get_data()
        if spec is None or len(spec) < 2:
            return _placeholder("Need ≥ 2 in-Raman cells with valid spectra")
        # Compute up to 10 PCs (or fewer if dataset is small) for the
        # scree plot, loadings, and (when overlay is on) for the clustering
        # input. The scatter shows just PC1 + PC2.
        n_comp = int(min(10, spec.shape[0] - 1, spec.shape[1]))
        # Seeded for the same reason as `results_snapshot`: at these shapes sklearn's
        # `svd_solver='auto'` selects the randomized solver, which draws from the global RNG unless
        # given a `random_state`. The cluster overlay below feeds on `coords_all`.
        from raman.core.analysis_seed import ANALYSIS_SEED as _seed
        pca = PCA(n_components=n_comp, random_state=_seed)
        coords_all = pca.fit_transform(spec)
        var = pca.explained_variance_ratio_ * 100
        scatter = _embedding_widget(
            coords_all[:, :2], ids,
            f"PC1 ({var[0]:.1f}%)", f"PC2 ({var[1]:.1f}%)",
            ctx=ctx,
        )
        entry = reg[-1]
        # Measured on the FULL retained representation, not just the two components plotted: the
        # cluster overlay below runs on `coords_all`, and on another well the mixing axis need not
        # be the leading one.
        # `explained_variance_ratio_` is not decoration: it decides whether a contaminated
        # component is big enough to withdraw the whole plot or only its own axis.
        report = self._substrate_report(ctx, spec, coords_all[:, :2], scores=coords_all,
                                        components=pca.components_,
                                        variance_ratio=pca.explained_variance_ratio_)
        entry["_substrate_report"] = report
        self._apply_axis_notes(scatter, report, {0: 0, 1: 1})
        scree = _make_scree_widget(var)
        loadings = _make_loadings_widget(pca.components_, wavenumbers)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        banner = self._confound_banner(report)
        if banner is not None:
            layout.addWidget(banner)
        layout.addWidget(scatter, alignment=Qt.AlignmentFlag.AlignHCenter)
        _add_clustering_overlay(entry, coords_all, layout, ctx)
        layout.addWidget(scree)
        layout.addWidget(loadings)
        layout.addStretch(1)
        return container

    def _build_tsne(self, ctx=None):
        # capture-binding preamble: re-bind free vars as same-named locals (verbatim body below)
        _add_clustering_overlay = self._add_clustering_overlay
        _cache_load_embedding = self._cache_load_embedding
        _cache_save_embedding = self._cache_save_embedding
        _embedding_fit = self._embedding_fit
        _embedding_params_str = self._embedding_params_str
        _embedding_widget = self._embedding_widget
        _placeholder = self._placeholder
        get_data = ctx.get_data
        reg = ctx.scatters
        spec, ids = get_data()
        if spec is None or len(spec) < 4:
            return _placeholder("Need ≥ 4 in-Raman cells with valid spectra")
        # Perplexity must be < n_samples; cap at 30 for typical datasets.
        perplexity = int(min(30, max(2, len(spec) - 1)))
        params_str = _embedding_params_str("tsne", len(spec))
        coords = _cache_load_embedding("tsne", params_str, spec, ctx)
        if coords is None:
            try:
                coords = _embedding_fit("tsne", spec)
            except ImportError:
                return _placeholder("t-SNE needs scikit-learn")
            _cache_save_embedding("tsne", params_str, spec, coords, ctx)
        scatter = _embedding_widget(coords, ids, "t-SNE 1", "t-SNE 2", ctx=ctx)
        scatter.setMinimumWidth(_TSNE_SCATTER_MIN_W)   # shrink to fit the side colorbar on narrow panels
        entry = reg[-1]
        report = self._substrate_report(ctx, spec, coords)
        entry["_substrate_report"] = report
        self._apply_axis_notes(scatter, report, None, coords=coords,
                               proxy=self._glass_proxy(ctx, len(spec)).primary)
        info = QLabel(f"Perplexity: {perplexity}")
        info.setStyleSheet("color: gray;")
        info.setAlignment(Qt.AlignmentFlag.AlignCenter)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        banner = self._confound_banner(report)
        if banner is not None:
            layout.addWidget(banner)
        # One white figure box: an (animation) TITLE on top, the scatter + colour-scale host in the
        # middle row, and a small CAPTION at the bottom — so the live view matches the exported GIF
        # (same title/caption text). The title/caption + colorbar host are hidden until an animation
        # is generated (the animation panel fills them), so the static scatter stays clean + centred.
        cbar_host = QLabel(); cbar_host.setVisible(False); cbar_host.setFixedWidth(0)
        cbar_host.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        cbar_host.setStyleSheet("background: white;")
        title_host = QLabel(); title_host.setVisible(False)
        title_host.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_host.setStyleSheet("background: white; color: black; font-size: 13pt;")
        caption_host = QLabel(); caption_host.setVisible(False); caption_host.setWordWrap(True)
        caption_host.setAlignment(Qt.AlignmentFlag.AlignCenter)
        caption_host.setStyleSheet("background: white; color: gray; font-size: 8pt;")
        # The substrate verdict as a red SUB-CAPTION inside the figure box. The banner above is a
        # tab widget: it is not part of the figure, so it is lost the moment anyone crops the white
        # rectangle out of a screenshot — and it is absent entirely from the exported GIF, which is
        # the artifact most likely to reach a talk. This line is inside the box, and the same text
        # rides into every exported frame via figure_texts (see _substrate_note there).
        verdict_host = QLabel(); verdict_host.setWordWrap(True)
        verdict_host.setAlignment(Qt.AlignmentFlag.AlignCenter)
        verdict_host.setStyleSheet(
            "background: white; color: #b00020; font-size: 8pt; font-weight: bold;")
        _vtxt = ""
        try:
            _vtxt = _sc.caption_line(report)
        except Exception:
            _logger.debug("substrate caption line unavailable", exc_info=True)
        verdict_host.setText(_vtxt); verdict_host.setVisible(bool(_vtxt))
        white_box = QWidget(); white_box.setObjectName("tsnePlotBox")
        white_box.setStyleSheet("#tsnePlotBox { background: white; }")   # scoped so pyqtgraph is untouched
        wb = QVBoxLayout(white_box); wb.setContentsMargins(8, 6, 8, 6); wb.setSpacing(4)
        wb.addWidget(title_host)
        _mid = QHBoxLayout(); _mid.setContentsMargins(0, 0, 0, 0); _mid.setSpacing(0)
        _mid.addWidget(scatter); _mid.addWidget(cbar_host)
        wb.addLayout(_mid)
        wb.addWidget(verdict_host)          # red verdict directly under the scatter, ABOVE the caption
        wb.addWidget(caption_host)
        entry["_perp_title_host"] = title_host
        entry["_perp_caption_host"] = caption_host
        plot_row = QHBoxLayout(); plot_row.setContentsMargins(0, 0, 0, 0)
        plot_row.addStretch(1); plot_row.addWidget(white_box); plot_row.addStretch(1)
        layout.addLayout(plot_row)
        # "Perplexity: 30" is the STATIC embedding's perplexity; it is hidden while an animation is
        # active (the sweep shows a live per-frame perplexity label on the plot instead) (#4).
        entry["_perp_info_label"] = info
        layout.addWidget(info)
        _add_clustering_overlay(entry, coords, layout, ctx)
        self._add_perplexity_animation(entry, layout, ctx, cbar_host=cbar_host)
        layout.addStretch(1)
        return container

    def _add_perplexity_animation(self, entry, container_layout, ctx, cbar_host=None):
        """Embed the collapsible "Perplexity animation" panel beneath the t-SNE scatter.

        The panel sweeps t-SNE perplexity and animates THIS scatter's dots (entry["dots"])
        regrouping, then exports a looping GIF. Its settings persist into the live targeting
        AppState under key "tsne_animation" (ctx.app_state) — the SAME object the session
        save/restore chain reads (targeting_session <-> tsne_animation.json). When app_state is
        unavailable (e.g. no BF loaded, or a test ctx), it falls back to a ctx attribute so the
        panel still works in-session. Any failure to build the panel is non-fatal — the t-SNE
        tab still renders its scatter."""
        try:
            from qtpy.QtWidgets import QGroupBox, QVBoxLayout
            from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel
            from raman.core import qt_worker as _qt_worker
        except Exception:
            _logger.debug("perplexity animation panel imports unavailable", exc_info=True)
            return
        try:
            _get_anim_settings, _set_anim_settings = tsne_anim_accessors(ctx)
            _get_gif_store = tsne_gifs_accessors(ctx)
            _apply_selection_to_scatter = self._apply_selection_to_scatter

            def _on_anim_active(active):
                # #6: hide the cluster overlay while the animation owns the scatter (their colorings
                # conflict); restore it + redraw the static embedding when the animation stops.
                ov = entry.get("_overlay_widget")
                if ov is not None:
                    try:
                        ov.setVisible(not active)
                    except Exception:
                        _logger.debug("toggle cluster overlay for animation failed", exc_info=True)
                # Hide the static "Perplexity: N" caption while the sweep runs (the plot shows a live
                # per-frame perplexity label instead); restore it when the animation stops.
                _info = entry.get("_perp_info_label")
                if _info is not None:
                    try:
                        _info.setVisible(not active)
                    except Exception:
                        _logger.debug("toggle perplexity caption for animation failed", exc_info=True)
                if not active:
                    try:
                        _apply_selection_to_scatter(entry, ctx)
                    except Exception:
                        _logger.debug("restore static scatter after animation failed", exc_info=True)

            panel = PerplexityAnimationPanel(
                ctx=ctx, entry=entry,
                get_settings=_get_anim_settings, set_settings=_set_anim_settings,
                get_gif_store=_get_gif_store, cbar_host=cbar_host,
                cluster_palette=self._cluster_palette, run_task=_qt_worker.run_task,
                on_active=_on_anim_active)
            gb = QGroupBox("Perplexity Animation")
            gb.setCheckable(True)
            gb.setChecked(True)                        # shown by default; user toggles to HIDE it
            gb_lay = QVBoxLayout(gb)
            gb_lay.setContentsMargins(6, 6, 6, 6)
            gb_lay.addWidget(panel.root)
            panel.root.setVisible(True)                # (checked → controls visible; Generate stays manual)

            def _on_gb_toggled(checked):
                panel.root.setVisible(checked)
                if not checked:
                    panel.deactivate()                 # stop the animation, hand the scatter back
            gb.toggled.connect(_on_gb_toggled)
            entry["_perp_anim_panel"] = panel          # keep the controller alive with the scatter
            container_layout.addWidget(gb)
        except Exception:
            # A build failure must NOT silently vanish the toggle (that reads as "the feature
            # disappeared", with no clue why — exactly the report this guards against). Log LOUDLY
            # and drop a visible placeholder so it is diagnosable in-app.
            _logger.warning("Perplexity animation panel build FAILED — the toggle will be absent "
                            "from the t-SNE tab; traceback follows", exc_info=True)
            try:
                from qtpy.QtWidgets import QLabel as _QLabel
                _ph = _QLabel("⚠ Perplexity animation unavailable — see logs")
                _ph.setStyleSheet("color:#b04040;")
                container_layout.addWidget(_ph)
            except Exception:
                _logger.debug("could not add perplexity-animation failure placeholder", exc_info=True)

    def _build_umap(self, ctx=None):
        # capture-binding preamble: re-bind free vars as same-named locals (verbatim body below)
        _add_clustering_overlay = self._add_clustering_overlay
        _cache_load_embedding = self._cache_load_embedding
        _cache_save_embedding = self._cache_save_embedding
        _embedding_fit = self._embedding_fit
        _embedding_params_str = self._embedding_params_str
        _embedding_widget = self._embedding_widget
        _placeholder = self._placeholder
        get_data = ctx.get_data
        reg = ctx.scatters
        spec, ids = get_data()
        if spec is None or len(spec) < 4:
            return _placeholder("Need ≥ 4 in-Raman cells with valid spectra")
        # Try cache first (saves the ~5-30 sec UMAP fit on subsequent runs
        # with the same data + params, incl. the background precompute). Cache
        # invalidates automatically when spectra change (fingerprint differs).
        params_str = _embedding_params_str("umap", len(spec))
        coords = _cache_load_embedding("umap", params_str, spec, ctx)
        if coords is None:
            try:
                coords = _embedding_fit("umap", spec)
            except ImportError:
                return _placeholder(
                    "UMAP needs umap-learn — pip install umap-learn"
                )
            _cache_save_embedding("umap", params_str, spec, coords, ctx)
        scatter = _embedding_widget(coords, ids, "UMAP 1", "UMAP 2", ctx=ctx)
        entry = reg[-1]
        # No components and no loadings for a UMAP: the verdict rests on the neighbourhood
        # statistic (which asks the only question a UMAP reader asks — do points near each other
        # resemble each other?) and on the substrate share of the norm the distances came from.
        report = self._substrate_report(ctx, spec, coords)
        entry["_substrate_report"] = report
        self._apply_axis_notes(scatter, report, None, coords=coords,
                               proxy=self._glass_proxy(ctx, len(spec)).primary)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        banner = self._confound_banner(report)
        if banner is not None:
            layout.addWidget(banner)
        layout.addWidget(scatter, alignment=Qt.AlignmentFlag.AlignHCenter)
        _add_clustering_overlay(entry, coords, layout, ctx)
        layout.addStretch(1)
        return container

    def _embedding_widget(self, coords, ids, x_label, y_label, color_overrides=None,
                          ctx=None):
        """Generic 2-D embedding scatter — used by all four methods. Thin delegator: the body moved
        VERBATIM to `embedding_scatter.scatter_widget` so the Shape Clusters tab can build the same
        selection-aware scatter without subclassing this panel. The five deps that were re-bound
        here by the capture-binding preamble are now passed as same-named keyword args."""
        return _scatter_widget(
            coords, ids, x_label, y_label, color_overrides, ctx,
            _analysis_plot_polish=self._analysis_plot_polish,
            _apply_selection_to_scatter=self._apply_selection_to_scatter,
            _cluster_palette=self._cluster_palette,
            _color_for_cid=self._color_for_cid,
            _label_css=self._label_css)


    def _make_loadings_widget(self, components, wavenumbers):
        """Stacked PC1 + PC2 loadings vs wavenumber. Each PC is a linear
        combination of wavenumber intensities — the loading curve directly
        tells you which spectral regions drive that PC (interpretation).
        Legend is rendered as an external QLabel above the plot so it
        never occludes a data line."""
        # capture-binding preamble: re-bind free vars as same-named locals (verbatim body below)
        _analysis_plot_polish = self._analysis_plot_polish
        _label_css = self._label_css
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)

        legend = QLabel(
            "<span style='color: #1f77b4; font-weight: bold;'>● PC1</span>"
            "    "
            "<span style='color: #ff7f0e; font-weight: bold;'>● PC2</span>"
        )
        legend.setAlignment(Qt.AlignmentFlag.AlignRight)
        legend.setStyleSheet("padding-right: 12px;")
        layout.addWidget(legend)

        plot = pg.PlotWidget()
        plot.setMinimumHeight(140)
        plot.setMaximumHeight(170)
        plot.setLabel("bottom", "Wavenumber (cm⁻¹)", **_label_css)
        plot.setLabel("left",   "Loading", **_label_css)
        plot.getPlotItem().layout.setContentsMargins(10, 5, 15, 5)
        _analysis_plot_polish(plot)
        plot.showGrid(x=True, y=True, alpha=0.3)
        # Zero reference line — loadings above 0 contribute positively,
        # below 0 negatively. Crossings tell you "neutral" wavenumbers.
        zero = pg.InfiniteLine(
            pos=0, angle=0,
            pen=pg.mkPen((150, 150, 150, 150), style=Qt.PenStyle.DashLine),
        )
        plot.addItem(zero)
        # No pg.addLegend() — the colored QLabel above serves as the legend,
        # always outside the plot area and never covering data lines.
        plot.plot(wavenumbers, components[0],
                  pen=pg.mkPen((31, 119, 180), width=1.5))
        plot.plot(wavenumbers, components[1],
                  pen=pg.mkPen((255, 127, 14), width=1.5))
        layout.addWidget(plot)
        return container

    def _make_scree_widget(self, var_pct):
        """Compact bar plot of variance explained per PC. Goes below the
        scatter in PCA-based tabs as a quantitative diagnostic."""
        # capture-binding preamble: re-bind free vars as same-named locals (verbatim body below)
        _analysis_plot_polish = self._analysis_plot_polish
        _label_css = self._label_css
        plot = pg.PlotWidget()
        plot.setMinimumHeight(140)
        plot.setMaximumHeight(170)
        plot.setLabel("bottom", "PC #", **_label_css)
        plot.setLabel("left",   "Variance (%)", **_label_css)
        plot.getPlotItem().layout.setContentsMargins(10, 5, 15, 5)
        _analysis_plot_polish(plot)
        bars = pg.BarGraphItem(
            x=np.arange(1, len(var_pct) + 1, dtype=float),
            height=var_pct.astype(float),
            width=0.7,
            brush=pg.mkBrush(80, 80, 80, 180),
            pen=pg.mkPen(None),
        )
        plot.addItem(bars)
        return plot

    def _placeholder(self, msg):
        lbl = QLabel(msg)
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        return lbl

    def _build_spectrum_viewer(self):
        """Shared "Selected cell spectrum" viewer, placed ONCE below the PCA/UMAP/t-SNE sub-tabs so
        it is common to all three. Clicking a dot in any embedding scatter OR a cell in the Results
        BF overview fills its curve (both paths route through the ctx.print_diag hook that _build
        registers to _show_cell_spectrum). Styling mirrors the other Analysis-tab plots
        (_analysis_plot_polish + _label_css) and the Explore tab's spectrum panel."""
        _label_css = self._label_css
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(8, 0, 8, 4)
        layout.setSpacing(2)
        lbl = QLabel("Selected cell spectrum")
        lbl.setStyleSheet("color: #333; padding: 2px; font-weight: bold;")
        layout.addWidget(lbl)
        plot = pg.PlotWidget()
        plot.setMinimumHeight(140)
        plot.setMaximumHeight(180)
        plot.setLabel("bottom", "Raman shift (cm⁻¹)", **_label_css)
        plot.setLabel("left",   "Intensity (a.u.)", **_label_css)
        plot.getPlotItem().layout.setContentsMargins(10, 5, 15, 5)
        self._analysis_plot_polish(plot)
        plot.showGrid(x=True, y=True, alpha=0.3)
        # Static read-out: no pan/zoom, no right-click menu (matches the Explore spectrum panel).
        plot.getViewBox().setMouseEnabled(x=False, y=False)
        plot.getViewBox().setMenuEnabled(False)
        self._spec_plot = plot
        self._spec_curve = plot.plot([], [], pen=pg.mkPen((30, 30, 30), width=2))
        layout.addWidget(plot)
        return container

    def _show_cell_spectrum(self, cid):
        """Fill the shared spectrum viewer with the Raman spectrum of cell ``cid`` (None clears it).
        Row is resolved by matching ``int(ids[i]) == int(cid)`` against ctx.get_data()/ctx.ids —
        the same row↔id↔spectrum alignment the embedding scatters use. Fully guarded: a bare/None
        ctx, missing spectra/wavenumbers, or an unknown id all just clear the curve rather than
        crash (this is called from click handlers, so it must never raise)."""
        curve = getattr(self, "_spec_curve", None)
        if curve is None:
            return
        try:
            if cid is None:
                curve.setData([], [])
                return
            ctx = self.ctx
            if ctx is None:
                curve.setData([], [])
                return
            spectra, ids = ctx.get_data()
            wn = getattr(ctx, "wavenumbers", None)
            if spectra is None or ids is None or wn is None:
                curve.setData([], [])
                return
            target = int(cid)
            row = next((i for i, c in enumerate(ids) if int(c) == target), None)
            if row is None or row >= len(spectra):
                curve.setData([], [])
                return
            curve.setData(np.asarray(wn), np.asarray(spectra[row]))
        except Exception:
            _logger.debug("show cell spectrum failed", exc_info=True)
            try:
                curve.setData([], [])
            except Exception:
                pass

    def _build(self):
        _build_pca = self._build_pca
        _build_tsne = self._build_tsne
        _build_umap = self._build_umap
        _embed_precompute = self._embed_precompute
        _embed_refresh = self._embed_refresh
        _placeholder = self._placeholder
        _results_tab_state = self._results_tab_state
        ctx = self.ctx
        """Inner-tabbed widget with PCA / UMAP / t-SNE. Each tab is lazy-built on
        first activation. UMAP + t-SNE are ALSO precomputed in the background as soon
        as band data loads (see _precompute_embeddings): if the coords are cached the
        tab opens instantly; if the background fit is still running the tab shows
        'Computing…' and swaps in the scatter when it lands — it never kicks off a
        blocking main-thread fit."""
        inner_tabs = QTabWidget()
        methods = [
            ("PCA",   None,   lambda: _build_pca(ctx)),
            ("UMAP",  "umap", lambda: _build_umap(ctx)),
            ("t-SNE", "tsne", lambda: _build_tsne(ctx)),
        ]
        for name, key, build_fn in methods:
            ph = QWidget()
            ph_layout = QVBoxLayout(ph)
            ph_layout.addWidget(_placeholder(f"Click to load {name}…"))
            ph._build_fn = build_fn
            ph._built = False
            ph._method = key
            ph._layout = ph_layout
            inner_tabs.addTab(ph, name)

        def _swap(w, real):
            while w._layout.count():
                item = w._layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            w._layout.addWidget(real)

        def _build_now(w):
            w._built = True
            # processEvents lets a placeholder paint before a (possibly slow) compute
            # — but ONLY once on screen; pumping while unparented (the eager first
            # build) flashes the half-built widget as a stray top-level window.
            if inner_tabs.isVisible():
                QApplication.processEvents()
            _swap(w, w._build_fn())

        def _maybe_build(idx):
            w = inner_tabs.widget(idx)
            if getattr(w, "_built", True):
                return
            _method = getattr(w, "_method", None)
            _st = _embed_precompute.get("status", {}).get(_method)
            if _method and _embed_precompute.get("in_flight") and _st == "pending":
                # Background fit still running — show progress, don't block. It is
                # rebuilt by _on_embed_done when the coords land (or lazily on the
                # next open, by then a cache hit).
                _swap(w, _placeholder(
                    f"Computing {inner_tabs.tabText(idx)} in the background…"))
                return
            _build_now(w)

        def _on_embed_done(method):
            # A background embedding landed — but only rebuild when the CURRENT run
            # actually marked it ready (a stale/old-token worker also emits `done`;
            # rebuilding then could cache-miss and trigger a blocking main-thread
            # fit). status is token-scoped, so "ready" guarantees a cache hit → instant.
            if _embed_precompute.get("status", {}).get(method) != "ready":
                return
            for i in range(inner_tabs.count()):
                wtab = inner_tabs.widget(i)
                if (getattr(wtab, "_method", None) == method
                        and not getattr(wtab, "_built", True)
                        and inner_tabs.currentIndex() == i):
                    _build_now(wtab)
        _embed_refresh["cb"] = _on_embed_done   # only the newest widget stays active

        def _on_inner_changed(idx):
            _results_tab_state["clustering"] = int(idx)   # remember for next open
            _maybe_build(idx)
        inner_tabs.currentChanged.connect(_on_inner_changed)
        _want = _results_tab_state.get("clustering", 0)
        _want = _want if 0 <= _want < inner_tabs.count() else 0
        inner_tabs.setCurrentIndex(_want)  # fires _on_inner_changed when _want != 0
        _maybe_build(_want)                # ensure the shown tab is built (covers 0)

        # Assemble the panel root: the sub-tab QTabWidget on top, and ONE shared "Selected cell
        # spectrum" viewer beneath it (common to PCA/UMAP/t-SNE). Clicking a dot in any embedding
        # scatter OR a cell in the Results BF overview fills this viewer.
        inner = QWidget()
        inner_lay = QVBoxLayout(inner)
        inner_lay.setContentsMargins(0, 0, 0, 0)
        inner_lay.setSpacing(4)
        inner_lay.addWidget(inner_tabs, 1)
        inner_lay.addWidget(self._build_spectrum_viewer())
        # ONE outer scroll area for the whole Clustering tab, so EVERY sub-tab (PCA/UMAP/t-SNE) and
        # the shared spectrum viewer beneath them stays reachable when the content is taller than the
        # panel — fixes the cut-off, un-scrollable UI on PCA/UMAP (the t-SNE animation panel no longer
        # self-scrolls, so this is the single scroll owner — no nested wheel-trapping).
        root = QScrollArea()
        root.setWidgetResizable(True)
        root.setWidget(inner)
        self.root = root

        # Register the per-cell spectrum hook onto the shared ctx so BOTH click sources reach it:
        # the embedding dot-clicks read ctx.print_diag LIVE in _on_dot_clicked, and the Results BF
        # overview click (results_window._on_bf_click) calls ctx.print_diag on the SAME object.
        # ctx is a mutable SimpleNamespace supplied by Results; guarded for a bare/None ctx.
        if ctx is not None:
            try:
                ctx.print_diag = self._show_cell_spectrum
            except Exception:
                _logger.debug("could not register print_diag hook on ctx", exc_info=True)


def build_clustering_widget(ctx=None, *, _cache_load_embedding, _cache_save_embedding, _cluster_palette, _embed_precompute, _embed_refresh, _embedding_fit, _embedding_params_str, _label_css, _results_tab_state, _tick_font, _color_for_cid, _silhouette_indicator_html, _apply_selection_to_scatter):
    """Thin factory (roadmap: panel class-wrap). Builds the controller class and returns
    its assembled root widget, so the caller (the AnalysisPanel injection) is unchanged."""
    return _ClusteringPanel(ctx, _cache_load_embedding=_cache_load_embedding, _cache_save_embedding=_cache_save_embedding, _cluster_palette=_cluster_palette, _embed_precompute=_embed_precompute, _embed_refresh=_embed_refresh, _embedding_fit=_embedding_fit, _embedding_params_str=_embedding_params_str, _label_css=_label_css, _results_tab_state=_results_tab_state, _tick_font=_tick_font, _color_for_cid=_color_for_cid, _silhouette_indicator_html=_silhouette_indicator_html, _apply_selection_to_scatter=_apply_selection_to_scatter).root
