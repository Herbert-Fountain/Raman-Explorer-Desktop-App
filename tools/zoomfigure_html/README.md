# ZoomFigure

ZoomFigure makes nested zoom-series microscopy figures: a whole well, then a zoom of a boxed region, then a zoom of a box inside that, and so on. Box colours match the frames of the panels they open into, and you can add a scale bar.

## How to open it

Double-click `ZoomFigure.html`. It opens in Chrome or Edge. It needs no install, no server and no network, and your images never leave your computer. Keep it anywhere you like; it is one file.

## The 5-step workflow

1. **Open your images.** Click *Open image* for the first well. Use *Add row* for more wells; each image becomes one row of the figure. Adding a row keeps the selection on the row you were editing. You can also drop files on the window. Opening reads every tile once to build the preview and histogram. A progress bar shows how far along it is, and files you pick while one is opening wait their turn.
2. **Place the boxes on the figure.** Drag on empty space in a panel to draw the box for the next panel. Drag inside a box to move it (the zooms inside it follow), or drag a corner to resize it. Arrow keys nudge the selected box by 1 pixel, or 10 with Shift. The *Boxes* section lets you type exact numbers; if a number is limited, the field shows what was actually applied and the note under it says so. Ctrl+Z and Ctrl+Y undo and redo. *Copy ... box sizes to other rows* copies from the selected row, which the button names.
3. **Set contrast.** Drag the two handles on the histogram, type min and max, or click *Auto* or *Full range*. One setting applies to every panel in a row, so panels stay comparable. *Use same contrast for all rows* is on by default, so wells stay comparable too. *Full range* sets min and max to the lowest non-zero value and the image maximum. Bright-background images such as your brightfield wells start on Full range; dim and fluorescence images start on Auto.
4. **Enter the pixel size** in µm per pixel to get a scale bar (see below).
5. **Export.** Set the panel height (default 1200 px) and click *Export PNG* or *Export SVG*. Editing pauses while an export runs, and you can cancel it. *Save project* keeps your boxes, contrast and style so you can return later. A project does not contain the images, so you re-select them when you load it. If you close that dialog, *Select missing images* under *Images* brings it back, and *Add row* or *Open image* with a missing file fills its row.

## The pixel-size rule

**ZoomFigure never guesses the pixel size.** Your Keyence TIFFs contain no real calibration: their only resolution tag is a meaningless 72 dpi. If the field is blank, no scale bar is drawn and the sidebar says so.

Take the value from your microscope settings for that objective and stitching. The tool remembers the last value you typed and offers it as a button, but you have to click it. A newly opened figure starts blank again. If rows were imaged differently, untick *Same pixel size for all rows* and enter one per row.

**For these lyophilized wells, I measured about 0.59 µm/px.** I measured C2 two ways against the WITec's own calibration: 0.5895 µm/px by registering it to the WITec 5x image, and 0.586 to 0.588 by fitting it to stage positions. All six lyophilized wells have about the same diameter in pixels, so they appear to share a magnification. The 50 µm bar in your A2 figure is not a second measurement: on 2026-11-03 it was found to match Targeting Setup's bar drawn from the app's 0.363 placeholder. If about 0.59 holds, that bar really spans about 81 µm, and a correct 50 µm bar there would be about 60 px instead of 103. A2 itself was not calibrated directly, so please confirm the value in the Keyence software before relying on it. The evidence is in `../Raman_Figures/calibration_evidence/`.

The bar length is `length in µm / pixel size x (panel width in output px / crop width in native px)`. In the exported file it is correct to within 1 pixel.

## What the exported numbers mean

- All exports are computed from the raw file at final size. Shrinking uses true area averaging on the raw 16-bit values, and contrast is applied afterwards. The preview is never enlarged into an export.
- The table in *Export* lists native pixels per output pixel for each panel. Below 1 means the panel is enlarged beyond what the camera recorded. A warning names the panel and the factor, and *Set height so nothing is upsampled* picks a height that avoids it. Enlarged pixels use bilinear interpolation unless you choose nearest neighbour.
- SVG exports hold each panel as a PNG, with frames, boxes, labels and scale bars as real vector shapes you can edit in Illustrator or Inkscape.
- *Export PNG* writes the DPI you choose into the file. Single-panel exports contain only the image crop with contrast, with no frame, box or label.

## Choices you may want to check

- *Auto* contrast uses the 0.1 to 99.9 percentile range and ignores a large spike at exactly zero. Stitched images are padded with zeros at the edges, and counting those would wash out the image. You can change the percentiles.
- An image starts on *Full range* if it is grayscale, most of its pixels are non-zero, and its median is at least 60% of its maximum. Your six lyophilized wells qualify (0.82 to 0.86); the Actin and DIC images (0.35 to 0.39) and the Hoechst images do not. This gives a soft look close to your reference figure (A2: 5641 to 56284) and leaves room for the white label. *Auto* pushes those wells close to white, so if you use it, the tool shows a hint with a one-click colour change when a label or scale bar is hard to see.
- With shared contrast, *Values from* only drives Auto values. Auto values update when rows are added, removed or reordered. Values you set yourself stay until you press *Auto*, and the note under the histogram says which you have. Unticking and re-ticking keeps the shared values. Rows with a different bit depth, channel count or polarity keep a separate setting.
- A constant image has nothing to stretch, so it is shown on the full data range: a dim one stays dim.
- Gamma works like Photoshop levels: displayed value = t^(1/gamma), so values above 1 brighten the mid-tones.
- With several rows, panel 1 width follows each image's shape. By default the zoom panels line up in columns, so the left edge can differ by a few pixels. *Style > Rows align* changes this.
- Zoom panels use the nominal aspect. Whole-pixel crops cannot always match it, so if a crop differs by more than 0.25% (21 x 16 against 4:3 differs by 1.6%), that panel takes the crop's own shape rather than stretching it. Below that, the stretch is too small to matter.
- If you make a box smaller than the box inside it, the inner box drops to about 1/3 of its parent. A box that nearly fills its panel cannot be moved far, so dragging in it draws a new one; its corners still resize it.
- Box lines are drawn just inside the box edge, so the outer edge of the line marks the region shown in the next panel exactly. Frames are drawn inside the panel, over the image edge, and do not change the crop.
- Well labels are read from the file name. Tokens starting with P are never used, because P5 and P10 are passages and P21 is a marker. If no well ID is found the label stays blank for you to type.

## Limits

- TIFF: uncompressed only, first page only; 8-bit or 16-bit unsigned, or 32-bit float; grayscale or RGB (a fourth channel is ignored). Compressed, palette, planar-separate and signed files give a plain message saying so. Re-save them as uncompressed TIFF, for example in Fiji with File > Save As > Tiff.
- TIFF orientation tags are ignored: pixels are shown in stored order. Keyence files use the normal top-left order.
- PNG and JPEG work, but the browser decodes them to 8-bit and they are held fully in memory. Very large ones may fail with a message. For quantitative work, use the TIFF.
- A figure must fit a browser canvas: 65535 px per side and about 268 megapixels. The *Export* section warns as soon as the height is too large. The largest figures need over 1 GB of memory and may still fail on a machine with little free memory, with a message.
- Keep the image files where they are while working. The tool reads from them as you go.
- Tested in headless Chrome on Windows, with file dialogs driven by the test tool. Edge uses the same engine but was not run. Other browsers are untested. SVG files were checked in Chrome, not yet in Illustrator or Inkscape.

## For developers

`tests/test_zoomfigure.py` drives the tool in real Chrome over `file://`, using the real TIFFs in the parent folder. Run it with `python -m pytest tests/test_zoomfigure.py`. It needs numpy, scipy, Pillow, tifffile, psutil, pytest and playwright. Page hooks are on `window.ZoomFigure`. The panel height option for exports is `{panelHeight, dpi}`. Every export works from a deep copy of the state taken in the tick it is called.
