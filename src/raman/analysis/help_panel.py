"""help_panel.py — the app Help window content (opened from the Help menu), extracted verbatim from napari_explorer.main()'s _build_help_widget (roadmap E13 stage B). A pure function of a static HTML string — zero main()-local deps; Qt classes are module-level here. main() keeps a thin _build_help_widget delegator (the Help mode router registration is unchanged)."""

from qtpy.QtCore import Qt
from qtpy.QtWidgets import QLabel, QScrollArea

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("help")  # GUI-path module logger (this panel is print-free; logger kept for consistency)


def build_help_widget():
    """App help window content (opened from the Help menu). Covers the
        whole workflow — modes, Targeting Setup, Explore selection/gating/
        bands — plus a Results/Analysis reference. Keep extending the html
        string as features change."""
    html = """
        <h2>Raman Cell Explorer &mdash; Help</h2>

        <h3>What this app is</h3>
        <p><b>Raman Cell Explorer</b> is a desktop application, built on the napari viewer, for exploring single-cell Raman spectra alongside fluorescence and bright-field images of the same cells. It loads a bright-field image, segmented cells, and a WITEC Raman area scan, then lets you target which cells were measured, inspect their preprocessed spectra, and analyze the population with clustering and heatmaps.</p>

        <h3>The top-level modes</h3>
        <p>The app works as a set of <b>full-window modes</b>, reached from the menu bar (next to napari's <code>File</code> menu). Entering a mode swaps the main window's central area for that mode's panel; switching modes swaps it back. The active mode is marked in the menu bar with a leading <b>&#9679;</b> bullet.</p>
        <ul>
        <li><b>Targeting Setup</b> &mdash; the starting point. Load your bright-field image and configuration, identify cells, and mark the corners of the Raman scan area so the scan can be aligned to the image and the measured cells identified. This is where a session begins.</li>
        <li><b>Explore</b> &mdash; browse the targeted Raman data for the loaded session. Click a measured cell (or a point on the two-band scatter) to view its preprocessed spectrum in the docked Selected-Cell Spectra panel. Entering Explore auto-loads from the current session and scan, so no manual build step is needed; it rebuilds only when the scan has changed.</li>
        <li><b>Results</b> &mdash; population-level analysis of the targeted scan. The same clustering and heatmap panel as the older Analysis view, but fed by the Explore data: a cell image on the left and <i>Clustering</i> / <i>Heatmap</i> tabs on the right (PCA, UMAP, t-SNE, K-means/HDBSCAN). Selection is two-way &mdash; clicking an embedding dot or a cell outlines it (in red), and an active cluster overlay colors the cells by cluster.</li>
        <li><b>Zoom Figure</b> &mdash; zoomed multi-panel figures from any TIFF files. <b>Add Files</b> lines each stain up on its bright field or DIC, with Merged and single-channel rows and boxes to drag. It exports a TIFF, PNG or SVG that carries its Legend inside, and saves its own <code>.zoomfigure.json</code> project: on this tab the floppy and Ctrl+S save the figure and never the well. It is not bound to a well and works with no experiment open. <b>No number leaves it</b>: it makes pictures and writes nothing into a well.</li>
        </ul>

        <h3>Help</h3>
        <p>Click <b>Help</b> in the menu bar to open this window at any time. It documents the whole app: the modes above, the Explore controls (selection, gating, bands) below, and a reference for the Results / Analysis tools at the end.</p>

        <h3>Switching modes</h3>
        <p>Click <b>Targeting Setup</b>, <b>Explore</b>, or <b>Results</b> in the menu bar to switch. The app <i>lands on Targeting Setup</i> automatically at startup. The Targeting Setup and Explore panels are each built once and re-shown when you return, so the work in them is retained; the Results panel is rebuilt from the current Explore data each time you enter it.</p>
        <p><i>Note:</i> the menu bar also has a <b>Show Hidden Menus</b> item at the bottom of the <code>File</code> menu. The older <b>Setup</b> and <b>Analysis</b> modes (and napari's built-in <code>View</code>, <code>Layers</code>, <code>Plugins</code>, and <code>Window</code> menus) are hidden by default to reduce clutter; this toggle brings them back for the current session.</p>

        <h3>Typical end-to-end workflow</h3>
        <p>Work left-to-right through the modes in the order they appear in the menu bar:</p>
        <ul>
        <li><b>1. Targeting Setup</b> &mdash; load the bright-field image and config, segment/identify cells, mark the four Raman scan corners, and load the scan to determine which cells were measured.</li>
        <li><b>2. Explore</b> &mdash; review the targeted data cell by cell; click cells or scatter points to inspect individual spectra.</li>
        <li><b>3. Results</b> &mdash; cluster and visualize the whole measured population (PCA/UMAP/t-SNE embeddings, heatmaps), with selection synced back onto the cell image.</li>
        </ul>

        <h3>Targeting Setup</h3>
        <p><b>Targeting Setup</b> is the mode where you segment cells on the brightfield (BF) image and define the targets for a Raman scan. You load a BF mosaic, click the four outer grid corners, type the matching stage coordinates, set parameters, and run the pipeline to produce a list of cell and blank-spot targets overlaid on the BF.</p>
        <p>The <b>Segmentation Tuning</b> panel (left dock) lets you re-run the cell-detection pipeline interactively. Detection runs in two stages: DAPI nuclei provide watershed seeds, the BF image provides the whole-cell mask, and the two are combined to split touching cells into individual labels. Adjust a value and the <i>Cells</i> layer updates a moment later as a live preview; click <b>Re-Segment</b> to commit.</p>
        <p><b>DAPI Nuclei</b> (seed nuclei from the DAPI channel):</p>
        <ul>
        <li><b>Min Peak Distance (µm)</b> — splits touching nuclei that share one threshold blob. Two nucleus centers closer than this are merged into a single label, so smaller values split dense clusters more aggressively.</li>
        <li><b>Gaussian Sigma (px)</b> — blur applied before thresholding, to suppress hot pixels.</li>
        <li><b>Otsu Offset</b> — value added to the automatic Otsu threshold. Positive is more selective (fewer/smaller nuclei); negative is more permissive.</li>
        <li><b>Min Nucleus Area (µm²)</b> — nuclei smaller than this are dropped.</li>
        </ul>
        <p><b>Brightfield Mask</b> (whole-cell mask from the BF image; cells appear dark on a bright background):</p>
        <ul>
        <li><b>Gaussian Sigma (px)</b> — blur applied before thresholding.</li>
        <li><b>Otsu Offset</b> — added to the automatic BF threshold; positive is more selective, negative more permissive.</li>
        <li><b>Close Radius (px)</b> — morphological closing that seals small gaps inside a cell so it stays one solid blob.</li>
        <li><b>Open Radius (px)</b> — morphological opening that erodes thin features to break narrow bridges between adjacent cells. Set to <code>0</code> to skip.</li>
        <li><b>Fill Holes</b> — patches remaining interior holes in the mask.</li>
        </ul>
        <p><b>Cell Filtering:</b> <i>Min Cell Area (µm²)</i> is a debris cutoff — cells smaller than this are dropped.</p>
        <p><b>Engine:</b> by default segmentation uses the DAPI-seed + BF-mask + watershed pipeline above. You can instead switch to Cellpose:</p>
        <ul>
        <li><b>Use Cellpose (cyto3, BF + DAPI)</b> — runs the Cellpose deep-learning model on the stacked BF + DAPI image instead of the built-in pipeline. The model loads on first use (this can take several seconds). In Cellpose mode the live preview is disabled — you must click <b>Re-Segment</b> to run.</li>
        <li><b>Cell Diameter (px, 0=auto)</b> — expected cell diameter passed to Cellpose; leave at <code>0</code> to let Cellpose estimate it automatically. Only used in Cellpose mode.</li>
        </ul>
        <p><b>Re-Segment</b> commits the current parameters: it re-runs the full pipeline (nuclei → BF mask → watershed → per-cell properties → per-cell Raman spectra) and refreshes every dependent layer and panel. Cell IDs are renumbered, so your current selection, Group A, Group B, and any gate are cleared. <b>Save Segmentation to Disk</b> writes the current cell labels, per-cell table, and per-cell spectra into <code>data/processed/&lt;map_id&gt;/</code> so they persist and load automatically next launch. The grey status line below the buttons shows the current cell count and how many cells lie in the Raman scan area.</p>

        <h3>Selecting, Gating &amp; Grouping Cells</h3>
        <p>The app keeps a single <i>working selection</i> of cells. Selected cells are outlined in <b>cyan</b> on the image (the <code>Selected (cyan)</code> layer). The same selection drives the spectra panel and the scatter plot. You build it by clicking individual cells, by drawing a gate on the image, or by drawing a gate on the scatter.</p>
        <ul>
        <li><b>Select on the image:</b> click <code>Cells</code> in the layer list (left), then <b>left-click</b> a cell. Clicking a cell toggles it in or out of the selection; clicking empty background does nothing.</li>
        <li><b>Select on the scatter:</b> click a dot to toggle that cell in or out of the selection (disabled while you are drawing a scatter gate).</li>
        </ul>
        <p>Each click also prints the cell's metadata and spectrum statistics to the console, handy for inspecting outliers.</p>
        <p><b>Image gate</b> — click the <code>Gates (draw polygon ↓)</code> layer in the layer list; the polygon tool is already its active mode. Click to place vertices, then close the polygon (double-click closes; the startup usage banner notes Enter as well). Every cell whose centroid falls inside the polygon is <b>added</b> to the current selection. If the polygon encloses no centroids, the status bar warns you may have drawn on the wrong layer.</p>
        <p><b>Scatter gate</b> — in the two-band scatter panel, click <b>Polygon Gate</b>, click vertices on the scatter, then close by double-clicking (or by clicking the first, enlarged vertex). Unlike the other tools, the scatter gate <b>is</b> the selection: cells inside it light up live, and dragging any <i>edge</i> translates the whole gate while the selection follows (drag a vertex to reshape). <b>Clear Gate</b> removes the scatter gate and clears the selection it was driving.</p>
        <p><b>Clearing:</b> <code>c</code> (or <b>Clear Selection</b>) empties the working selection (drawn image gates stay on screen); <code>x</code> removes all polygons from the image <code>Gates</code> layer.</p>
        <p><b>Group A vs Group B</b> — freeze a selection as a named group to compare two populations. Group A draws a <b>red</b> outline, Group B a <b>green</b> outline, and the spectra panel adds a mean ± std band for each frozen group.</p>
        <ul>
        <li><code>a</code> / <b>Set Group A</b> — freeze the current selection as Group A, then clear the working selection so you can pick the next group.</li>
        <li><code>b</code> / <b>Set Group B</b> — freeze the current selection as Group B (same behavior).</li>
        <li><code>r</code> / <b>Reset Groups</b> — clear both groups. The working selection is left untouched.</li>
        </ul>
        <p>Each freeze replaces (not adds to) that group's previous contents and re-activates the <code>Cells</code> layer so your next clicks select cells. Pressing <code>a</code> or <code>b</code> with nothing selected just shows a reminder in the status bar.</p>

        <h3>Spectra, Bands &amp; Two-Band Scatter</h3>
        <p>Two right-docked panels let you read the Raman spectrum of any selected cell, define two spectral bands, and compare per-cell band intensities across the whole scan.</p>
        <p><b>Selected-Cell Spectra</b> draws one curve per currently selected cell. The x-axis is <b>Raman Shift (rel. cm⁻¹)</b> and the y-axis is <b>Intensity (L2-Norm a.u.)</b>. Each cell gets its own color; curves clear and redraw whenever the selection changes. Cells whose spectrum is entirely missing (all-NaN) are skipped.</p>
        <p><b>Band A and Band B</b> — two shaded windows sit on the spectrum: <b>Band A</b> (orange) and <b>Band B</b> (blue). Each is defined by a center wavenumber and a half-width ("filter"). Set them two ways:</p>
        <ul>
        <li><b>Drag</b> a shaded band left or right to move its center; the width is locked while dragging.</li>
        <li><b>Type exact values</b> in the row below the plot: each band has a <code>Wavenumber:</code> box (center, <code>cm⁻¹</code>) and a <code>Filter ±:</code> box (half-width, <code>cm⁻¹</code>). The <code>Filter ±</code> box is the only control for band width.</li>
        </ul>
        <p>Drag and numeric boxes stay in sync. Adjusting <b>Band A</b> repaints the <b>Band Intensity (cells)</b> image layer: each cell is colored (magma colormap) by its mean intensity within the Band A window, with contrast auto-scaled to the 2nd–98th percentile so colors stay readable as you move the band.</p>
        <p><b>Two-Band Scatter</b> — each in-scan cell is one dot. By default the axes are <b>Mean Intensity in Band A</b> (x) versus <b>Mean Intensity in Band B</b> (y), both reflecting the current band windows, so moving a band moves the dots. Dot colors mark state: gray = unselected, cyan = selected, red = Group A, green = Group B.</p>
        <ul>
        <li><b>Click a dot</b> to toggle that cell in/out of the selection.</li>
        <li><b>Polygon Gate</b> enters drawing mode (the gate <i>is</i> the selection, updating live as you drag it); <b>Clear Gate</b> removes it.</li>
        <li><b>Right-click an axis title</b> to change what that axis shows. Besides Band A and Band B, the menu offers <b>Cell Area</b> (µm²), <b>Fluorescence Intensity</b> (a.u.), and <b>Cell Count</b>. Choosing Cell Count on one axis turns the plot into a histogram of the other axis's metric (polygon gating is disabled in that mode).</li>
        </ul>

        <h3>Keyboard Shortcuts &amp; Navigation</h3>
        <p>The image canvas uses standard napari navigation, plus single-key shortcuts for selection and grouping. These keys act on the viewer, so make sure the image canvas (not a text box) has focus when you press them.</p>
        <ul>
        <li><b>Pan</b> &mdash; <i>drag</i> with the mouse. <b>Zoom</b> &mdash; <i>scroll</i> (trackpad <i>pinch</i> also works on some machines).</li>
        <li><code>=</code> &mdash; zoom in (1.25&times;); <code>-</code> &mdash; zoom out; <code>Ctrl</code>+<code>0</code> &mdash; reset the view to fit.</li>
        <li><code>c</code> &mdash; clear the current selection (drawn gates stay). <code>x</code> &mdash; clear all drawn image gates.</li>
        <li><code>a</code> / <code>b</code> &mdash; freeze the selection as Group A (red) / Group B (green). <code>r</code> &mdash; reset both groups (the live selection is left untouched).</li>
        </ul>

        <h2>Results &amp; Analysis Reference</h2>

        <h3>Silhouette Score</h3>
        <p>A clustering-quality metric in the range [-1, +1]. Higher = clearer
        cluster separation. We use the standard Kaufman &amp; Rousseeuw (1990)
        interpretation thresholds:</p>
        <ul>
            <li><b style='color: #2ca02c;'>● Strong Clustering</b> &nbsp;&mdash;&nbsp; score &gt; 0.7</li>
            <li><b style='color: #7fbf3f;'>● Reasonable Clustering</b> &nbsp;&mdash;&nbsp; score &gt; 0.5</li>
            <li><b style='color: #ff9f00;'>● Weak Clustering</b> &nbsp;&mdash;&nbsp; score &gt; 0.25 &nbsp;(may be artifact, interpret cautiously)</li>
            <li><b style='color: #d62728;'>● Poor Clustering</b> &nbsp;&mdash;&nbsp; score &le; 0.25 &nbsp;(no substantial structure)</li>
        </ul>

        <h3>Clustering Sub-Tabs</h3>
        <p>All three sub-tabs share the same <i>Cluster overlay</i> dropdown.
        The default is <b>K-means</b> so clusters and the <i>Select cluster</i>
        button are ready on tab open; switch to <b>HDBSCAN</b> for density-based
        clustering, or <b>None</b> for the raw embedding (colored by
        group/selection). Silhouette indicator reports cluster quality live.</p>
        <p><b>PCA</b> &mdash; Linear projection onto the top 2 principal components.
        Cluster overlay runs on the full 10-component PCA representation so it
        uses more information than just the visible 2-D scatter. The
        <i>loadings</i> plot at the bottom shows which wavenumbers contribute
        most to each PC (direct biochemical interpretation).</p>
        <p><b>UMAP / t-SNE</b> &mdash; Nonlinear embeddings preserving local
        spectral structure. Cluster overlay runs on the 2-D embedding
        coordinates (which IS the method's full output).</p>

        <h3>K-means vs HDBSCAN</h3>
        <p><b>K-means</b> requires you to set K explicitly and assumes roughly
        spherical clusters of similar size. Good for quick exploration.</p>
        <p><b>HDBSCAN</b> finds clusters of arbitrary shape by local density.
        It chooses the number of clusters automatically and labels low-density
        points as <i>noise</i> (shown grey). Tune <i>Min size</i> to control
        how dense a region must be to count as a cluster.</p>

        <h3>Select Cluster</h3>
        <p>Enables only after a clustering method is active. Toggle the
        <i>Select cluster</i> button ON, then click any dot &mdash; every cell
        in that dot's cluster gets added to the selection (or removed if any of
        them were already selected). Selection propagates to the image canvas
        and every other open embedding plot. Cell outlines on the image canvas
        are drawn in the same color as the cluster's dots, so it's easy to tell
        which cluster a cell belongs to at a glance; cells added by other
        means (manual click, gates) still get the default cyan outline.
        Changing the cluster method or K / Min size auto-resets the button
        (cluster IDs would otherwise become stale). For HDBSCAN, clicking a
        grey noise dot selects all noise cells.</p>

        <h3>What's in "in Raman scan area"?</h3>
        <p>Cells whose centroid lies inside the yellow Raman scan polygon
        (scan_class &isin; &#123;full, partial&#125;). Only these cells have
        Raman spectra, so analyses operate on this subset only.</p>

        <h3>Embedding Cache</h3>
        <p>UMAP and t-SNE coordinates are saved to
        <code>data/processed/&lt;map_id&gt;/embeddings_cache.npz</code>. Subsequent
        runs with the same data + parameters load instantly. Re-segmenting
        changes the spectra fingerprint and automatically invalidates the cache.</p>
        """
    text = QLabel(html)
    text.setWordWrap(True)
    text.setTextFormat(Qt.TextFormat.RichText)
    text.setAlignment(Qt.AlignmentFlag.AlignTop)
    text.setStyleSheet("padding: 14px; background: white;")
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(text)
    scroll.setFrameShape(QScrollArea.Shape.NoFrame)
    return scroll
