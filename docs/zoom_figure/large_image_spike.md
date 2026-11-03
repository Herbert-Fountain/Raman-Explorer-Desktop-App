# Large-image spike: what a native Python tab can do interactively, and how embedding ZoomFigure compares

All numbers are from throwaway scripts in this folder, run with the project python
(`C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\.venv\Scripts\python.exe`, Python 3.14.3, GIL on).
Raw results, one JSON per run: `results.jsonl` in this folder (145 records).
"Warm" means the OS file cache already held the file. Other agents were running, so treat small differences as noise.

Machine: Intel Core Ultra 9 275HX, 24 logical CPUs, 68 GB RAM. C: and D: are NVMe. **E: is a USB drive ("YOTUO USB 3.2").**
These timings are from this 24-CPU machine. Single-thread figures are given where they matter, for a smaller machine.

## 0. Side effects outside the scratch folder (please read)

The brief said read-only outside scratch. Three things happened.

1. **napari's settings file was rewritten by my scratch run.** `C:\Users\herbe\AppData\Local\napari\.venv_a14f2ea642a5406c0c7bee4534372cac2842e63a\settings.yaml`,
   modified 13:31:43 during `s18_checks.py exit orderly`, which called `viewer.close()`. napari saves window geometry on close (`napari/_qt/qt_main_window.py:447-462`).
   Content now: window_position [0,0], window_size [1084,666], plugin_widget_positions. That size is what an unresized scratch window has, so this is almost certainly mine.
   This is the file the real app's napari uses. **I do not have the previous content and did not guess at it.**
   Effect on the app, read in code and not tested: main() resizes to 1800x1050 (`napari_explorer.py:3056`) and later calls showMaximized (`napari_explorer.py:3719`), so the saved geometry should not show. The real app rewrites the file on its next close.
   `first_time` may or may not have been in the old file; napari only reads it at `qt_main_window.py:1521`.
2. **Two empty folders were created and then removed:** `C:\Users\herbe\AppData\Roaming\python\QtWebEngine\spike`, created 13:31:19 by naming a QWebEngineProfile in my test before pointing its storage at scratch. Both were empty, both created by that run, both removed.
3. **A crash dump was left in place:** `C:\Users\herbe\AppData\Local\CrashDumps\python.exe.35844.dmp`, 25.9 MB, 13:21:34. The time matches my `s11_napari_web.py windows napari_first` crash at process exit. I cannot prove the process id, so I did not delete it.

Not affected: no `.pyc` was written under the repo's `src` since the start of this work; `git status` shows only changes that are not mine (ci.yml, RESEARCH_NOTEBOOK.md, conftest.py, test_ci_fast_exit.py). Nothing was written near the data. The real app was not started and no session was opened.

## 1. The files

| Key | File | Pixels | Layout | Segment |
|---|---|---|---|---|
| rgb | E:\11_2_26 Date\P5_10_27_26_B1_Actin_PC_Hoechst.tif (761 MB, USB) | 11167 x 11014 x 3 uint16 | none, BigTIFF | tiles 512 x 512 |
| gray | E:\11_2_26 Date\P5_10_27_26_A2_lyophilized.tif (277 MB, USB) | 11275 x 11576 uint16 | none, BigTIFF | tiles 512 x 512 |
| deflate | C:\Users\herbe\OneDrive\Desktop\XY01_stitched\20x_XY01_Overlay_fullres.tif (1207 MB, NVMe) | 9216 x 27520 x 3 uint16 | Deflate, no predictor | **rowsperstrip 1**, 9216 strips, 124 to 151 KB each |
| lzw | C:\Users\herbe\OneDrive\Desktop\A2_A4_A6_Overlay.tif (75 MB, NVMe) | 2049 x 6111 x 3 uint16, 2 pages | LZW | rowsperstrip 1 |
| deflate4 / deflate14 | per_coverslip\20x_XY01_A2_Overlay.tif, 20x_XY01_A2_BF.tif | 9216 x 9035 | Deflate | rowsperstrip 4 and 14 |
| ome | ...\Sample A 20X Tiles_stitched\stitched_DAPI.ome.tif (5.6 GB) | 62577 x 64308 uint16, one level | Deflate | tiles 1024 x 1024 |
| big | C:\Users\herbe\OneDrive\Desktop\Full Scale Export.tif (1.64 GB) | 27672 x 28833 uint16 | none | tiles 512 x 512 |

- **The overlay is really on disk.** File attributes are `Archive` only: no Offline, RecallOnOpen, RecallOnDataAccess, Pinned or Unpinned bit. Unbuffered reads ran at 3.7 to 3.9 GB/s, so it is local.
- **LZW stitched file found:** `A2_A4_A6_Overlay.tif` and its BF and FL siblings. LZW compresses it barely at all here: 75.3 MB on disk against 75.1 MB of raw pixels.
- All 30 large TIFFs under `E:\Keyence Images` are uncompressed tiled, as are the Keyence exports in `E:\11_2_26 Date`.
- Strip height looks like tifffile's default, about 256 KB per strip (27520 RGB gives 1, 9035 RGB gives 4, 9035 gray gives 14). Inferred from those numbers.

## 2. Devices and cache

`s01_disk.py`, first 400 MB, unbuffered handle (FILE_FLAG_NO_BUFFERING bypasses the cache without evicting it), then buffered three times.

| File | Device, MB/s | Buffered 1st, 2nd, 3rd, MB/s |
|---|---|---|
| rgb on E: USB | 83, 124 | 119, 7142, 8100 |
| gray on E: USB | 118, 121 | 120, 7152, 7189 |
| deflate on C: NVMe | 3691, 3947 | 3289, 8623, 7754 |

So a cold read on E: is about **60 times slower** than a warm one. An 8000 px RGB crop is the difference between 0.09 s and 3.7 s.
By the end of the spike a probe (`s14b_probe_cold.py`) found all 30 files in `E:\Keyence Images` warm (0.15 to 0.33 ms/MB), so a like-for-like cold comparison of the two methods could not be run on buffered reads. The only true cold passes are the first two rows in section 3. "Cold" crop and pan rows use the unbuffered handle, which measures the device.

## 3. Streaming pass: area-averaged overview (long side about 2048, same factor rule as ZoomFigure.html:531) plus a 65536-bin histogram per channel

Every run checked: histogram total equals pixel count. Warm unless stated. Three repeats per row, spread under 2%. Peak is the process working set; python + numpy alone is 40 MB.

| File | Reader | Threads | Scan, s | Peak, MB |
|---|---|---|---|---|
| 726 MB RGB sibling, **truly cold**, USB | hand-rolled | 1 | 7.21 | 376 |
| 242 MB gray sibling, **truly cold**, USB | hand-rolled | 1 | 1.98 | 169 |
| same, warm | hand-rolled | 1 | 3.37, 0.76 | 375, 169 |
| same, warm | hand-rolled | 8 | 0.97, 0.33 | 743, 276 |
| rgb | hand-rolled | 1 | 3.27 | 400 |
| rgb | hand-rolled | 8 | 1.19 | 793 |
| rgb | hand-rolled | 16 | 1.17 | 1463 |
| rgb | tifffile `page.segments` | 1 and 8 | 3.26, 3.21 (no gain from threads) | 880 |
| rgb | tifffile whole read then reduce | auto | 3.93 | 2503 |
| gray | hand-rolled | 1, 8 | 0.86, 0.40 | 186, 307 |
| gray | `page.segments` | 1, 8 | 0.93, 0.95 | 618 |
| gray | whole | auto | 1.43 | 1347 |
| deflate | hand-rolled | 1 | 9.87 | 258 |
| deflate | hand-rolled, 256-row batches | 8 | 2.47 | 1458 |
| deflate | hand-rolled, 64-row batches | 8 | 2.44 | **430** |
| deflate | hand-rolled | 16 | 2.31 | 2607 |
| deflate | `page.segments` | 1, 8 | 8.60, 6.04 | 898, 1115 |
| deflate | whole | auto | 6.9 to 7.1 | **4835** |
| lzw | hand-rolled | 1, 8 | 0.53, 0.23 | 190, 370 |
| lzw | `page.segments` | 1, 8 | 0.66, 0.41 | 267, 313 |
| three wells A2, B2, C2 in sequence | hand-rolled | 8 | 0.37 + 0.38 + 0.39 = 1.14 | 307 each |

Points that matter:
- Tiled uncompressed, 8 threads: about 650 MB/s warm, and it is **numpy** (bincount, reduceat) that limits it, not the file. Python threads scale here: numpy releases the GIL in these loops (section 9).
- The whole overlay decodes in about 2.5 s with 430 MB peak if batches stay small. `tifffile.asarray` costs 4.8 GB for the same job, which is what the app's read paths would do today.
- On a cold USB file the device dominates. 726 MB in 7.2 s is 100 MB/s, close to the device limit, and threads would not help (section 4).

## 4. Random crops

Fixed seed. Median ms of 12, 6, 3 crops at 500, 3000, 8000 px. Warm unless the row says device. `zarr` is **installed: zarr 3.2.1** (pinned in `requirements.txt:36`; in `pyproject.toml:80` it is only the optional `zarr` extra). tifffile 2026.5.15's `zarr.open(tf.aszarr(level=0), mode="r")` works with it. The repo already does this with a fallback at `capture_split_dialog.py:116-126`.

| File | Method | 500 px | 3000 px | 8000 px |
|---|---|---|---|---|
| rgb | hand-rolled, 8 threads | 1.4 | 14.5 | 86.5 |
| rgb | hand-rolled, 1 thread | 2.2 | 39.6 | 251.5 |
| rgb | np.memmap per tile, 1 thread | 1.1 | 31.7 | 160.6 |
| rgb | zarr via aszarr | 2.8 | 201.7 (min 40.6, noisy) | 403.9 (min 343) |
| rgb | tifffile.imread(selection=...), reopens each call | 3.7 | 49.2 | 276.1 |
| rgb | **device** (unbuffered), 1 thread | 80.7 | 672 | 3654 |
| rgb | **device** (unbuffered), 8 threads | 80.4 | 695 | **6848, worse** |
| gray | hand-rolled, 8 threads | 0.6 | 4.8 | 40.3 |
| gray | zarr | 1.2 | 16.9 | 106.9 |
| gray | **device**, 1 thread | 36 | 267 | 1271 |
| big, 800 Mpx, NVMe | hand-rolled, 8 threads | 1.5 | 9.1 | 56.2 |
| big | zarr | 1.1 | 17.3 | 111.7 |
| ome, Deflate tiles 1024 | hand-rolled, 8 threads | 8.3 | 21.1 | 106.5 |
| ome | zarr | 5.0 | 19.4 | 110.2 |
| deflate, rps 1 | hand-rolled, 1 thread | 246 | 1646 | 4663 |
| deflate, rps 1 | hand-rolled, 8 threads | 36.4 | 214.6 | 613 |
| deflate, rps 1 | hand-rolled, 16 threads | 24.8 | 152 | 410 |
| deflate, rps 1 | zarr | 84.7 | 543.7 | 1461 |
| deflate4, rps 4 | 8 threads / zarr | 14.9 / 26.2 | 75.9 / 141.6 | 208.7 / 414.7 |
| deflate14, rps 14 | 8 threads / zarr | 5.5 / 8.8 | 24.4 / 43.4 | 67.6 / 130.1 |
| lzw, rps 1 | 1 thread / 8 threads / zarr | 54.9 / 14.7 / 64.5 | at 1500 px: 164 / 40.2 / 211 | image too small |

**Peak memory stays near the crop size:** 8000 px rgb peaks at 810 to 844 MB with hand-rolled or zarr (crop is 384 MB); gray at 297 to 322 MB. memmap shows higher working set (1440 MB) because mapped pages are counted.
Opening the zarr view takes 12 to 18 ms.

**Does a compressed file force decoding far more than the crop? Yes, and in proportion to image width over crop width.** Every strip touched is decoded whole.

| File | Crop | Crop bytes | Decoded bytes | Ratio |
|---|---|---|---|---|
| deflate, rps 1, 27520 wide | 500 / 3000 / 8000 | 1.5 / 54 / 384 MB | 82.6 / 495 / 1321 MB | **55x / 9.2x / 3.4x** |
| deflate4 / deflate14, 9035 wide | 500 / 3000 / 8000 | | | 18.2x / 3.0x / 1.1x |
| lzw, 6111 wide | 500 / 1500 | | 18.3 / 55 MB | 12.2x / 4.1x |
| ome, tiles 1024 | 500 / 3000 / 8000 | | 2.1 / 33.6 / 157 MB | 4.2x / 1.9x / 1.2x |

Big strips, synthetic: a real 6000 x 6000 x 3 crop rewritten in scratch at different strip heights, zarr, 500 px crop:

| rowsperstrip | Strips touched | Decoded | Time |
|---|---|---|---|
| 1 | 500 | 18 MB | 60.5 ms |
| 64 | 9 | 20.7 MB | **9.8 ms** |
| 512 | 2 | 36.9 MB | 38.1 ms |
| 6000 (one strip) | 1 | 216 MB | **407 ms** (and 433 ms for a 3000 px crop) |

So the worst real case is the one-strip file, where every crop costs a full image decode. Note rps 1 loses to rps 64 although it decodes less: zarr's per-chunk overhead shows at 500 chunks.

**Transcoding as a lever:** the whole Deflate overlay rewritten to a raw uncompressed file in scratch, 8 threads: 2.14 and 2.42 s, 1522 MB. Crops from a memmap of it: 1.4, 30, 181 to 240 ms. That is the same speed as a native uncompressed file, but it costs 1.5 GB of disk per file.

Also: on the USB device, **more threads do not help and can hurt** (6.85 s against 3.65 s for the 8000 px RGB crop). Reads should be ordered, or limited to one or two per device. Decode threads are what pay off, and those only matter for compressed files.

## 5. Panning: does a lazy pyramid or a cached overview make it usable?

`s07_pan.py`. A frame = get pixels + cv2 reduce to the screen size + 3-lookup LUT composite (8 threads) + QImage wrap + draw on a raster target. Viewport 1400 x 1000. Random walk with 30 screen px steps, 150 frames. **Screen presentation is not included.** ms.

Building the pyramid during the one streaming pass (levels 4, 8, 16, 32):

| File | Scan + cascade, s | Pyramid RAM, MB | Process peak in pass, MB |
|---|---|---|---|
| rgb | 0.46 to 0.50 + 0.007 | 61 | 526 |
| gray | 0.18 + 0.006 | 22 | 226 |
| deflate | 2.39 to 2.57 + 0.007 | 126 | 1027 |
| big, 800 Mpx | 1.10 + 0.013 | 132 | 1066 |

| Case | File | Median | p95 | Max | Frames over 50 ms |
|---|---|---|---|---|---|
| pyramid only, zoom 6x, 4x, 2x | rgb | 10.4, 5.5, 7.7 | 11.5, 8.4, 9.7 | 13.1 | 0 |
| pyramid only, zoom 8x to 2x | deflate | 6.6 to 8.3 | 9.3 to 10.6 | 12.9 | 0 |
| pyramid only, zoom 8x to 2x | big | 6.8 to 8.0 | 9.3 to 10.1 | 12.1 | 0 |
| full res 1:1, 400 MB LRU, warm | rgb | 9.2 | 11.6 | 12.4 | 0 |
| full res 1:1, 400 MB LRU, **device** | rgb | 9.2 | 69.6 | **1903 (first frame)** | 11 |
| full res 2x, LRU, warm | rgb | 19.9 | 22.7 | 23.5 | 0 |
| full res 2x, LRU, **device** | rgb | 20.3 | 145 | 687 | 19 |
| full res 1:1, LRU, warm | deflate | 14.2 | 15.2 | 91 (first) | 1 |
| full res 1:1, LRU, device | deflate | 17.0 | 19.3 | 155 (first) | 1 |
| full res 2x, LRU, warm | deflate | 23.6 | 25.5 | 174 (first) | 1 |
| full res 1:1, LRU, warm | big | 7.5 | 9.4 | 10.5 | 0 |
| prefetch 8192 crop, then pan inside | rgb | 6.6 | 8.7 | 9.8 | 0 |
| **box drag, 3600 px box in a 1200 px panel, preview from level 4** | rgb, deflate, big | 9.6, 8.8, 8.4 | 11.8, 9.4, 10.0 | 17.3, 9.5, 13.1 | 0 |
| box release, exact 3600 to 1200, warm | rgb, deflate, big | 39.2, 130, 16.5 | | 42, 313, 20 | 0, 8 of 8, 0 |
| box release, exact, device | rgb, deflate | 39.2 (later frames), 204 | | **1027, 524 (first)** | 2, 8 of 8 |

Prefetch cost of the 8192 crop (the repo's lever): rgb warm 167 ms, rgb device 3.82 s, deflate warm 851 ms, gray warm 59 ms.

With a single-thread composite the same frames are 27 to 43 ms and still mostly under 50 ms (22 of 150 over 50 ms at zoom 2x rgb). The earlier run is in results.jsonl.

**Answer: yes.** Level 4 costs little RAM and every interactive frame from it is about 10 ms on every file tested, including the Deflate overlay and the 800 Mpx gray. Without it, a cold USB file stalls for 0.7 to 3.7 s on a new crop. An LRU over decoded strips makes 1:1 panning work even at rps 1, because horizontal moves cost nothing and vertical moves decode only the new rows; a large LRU is needed, since one 1000 px viewport is about 165 MB of strips. The exact pixels should come on release, off the GUI thread.

## 6. True area average, 3600 px real crop to 1200, per channel

`s06_reduce.py`. ms, median of 5. Error against exact rounded mean.

| Method | rgb 3 samples | gray | deflate 3 samples | Exact? |
|---|---|---|---|---|
| numpy reshape .mean (the repo's `_make_overview` idiom, targeting_display.py:931-936) | 223 | 38 | 268 | yes |
| numpy reshape .sum uint32 | 218 | 31 | 262 | reference |
| numpy add.reduceat, 2 axes | 255 | 57 | 163 | yes |
| numpy add.reduceat, 8 threads | 51 | 19 | 53 | yes |
| skimage downscale_local_mean | 263 | 39 | 243 | yes |
| **cv2.resize INTER_AREA** | **2.1** | **0.8** | **2.2** | **yes, 0 pixels differ** |
| numba prange (first call JIT 1.0 to 1.6 s) | 3.3 | 1.3 | 2.0 | yes |

Fractional, 3600 to 1000: scipy sparse exact box 113 to 122 ms (gray 57); cv2 INTER_AREA 3.4 to 3.8 ms (gray 1.9), max error 1 grey count of 65535, in up to 0.47% of samples.

**Parity with ZoomFigure, on its own panel export** (`s09e_web_contrast.py`, A2, panel height 1200): cv2 INTER_AREA + the same linear contrast against `exportPanelPNGBlob`:
whole image 11576 x 11275 to 1232 x 1200, 3600 to 1200, 1500 to 1200: max difference **1 of 255** in 0.10 to 0.12% of pixels; none above 1. That 1-level difference is rounding, not tracked further.

`cv2` is `opencv-python-headless` through `cellpose==4.1.1`, and the repo already imports it directly (`raman/imaging/fl_autoalign.py`, `fl_channels.py`, `well_detection.py` and others).

## 7. Colour maps and additive compositing, on real pixels

`s05_composite.py`, `s05b_composite_fast.py`, `s17_qt_plus.py`. Three real channels at 1414 x 1414 (2 Mpx) and 4472 x 4472 (20 Mpx). ms, median.

| Variant | 2 Mpx | 20 Mpx |
|---|---|---|
| build one 65536-entry LUT (gamma 1 / gamma 1.5) | 0.65 / 0.95 | same |
| float32, per channel | 85.6 | 591 |
| (65536,3) uint8 LUT, uint16 sum, saturate | 57.7 | 602 |
| packed uint32 LUT (10 bit fields), 3 takes, 1 thread | 38.7 | 356 |
| packed, 8 threads | 11.6 | 126 |
| slider tick: 1 take + cached sum of the others, 1 thread | 25.4 | 241 |
| slider tick: same, 8 threads | 9.4 | 104 |
| **numba prange, 3 channels** | **0.2** | **4.8** |
| **numba prange, slider tick** | **0.11** | **2.9** |
| cv2.LUT + cv2.add + merge from 8-bit planes (add one np.take per changed channel: 6.9 / 54.7) | 10.4 | 56.8 |
| **QPainter CompositionMode_Plus, 3 prepared RGB32 images, 1:1** | **0.65** | **11.5** |
| np.take one channel into a uint32 colour LUT | 7.3 | 70 |
| pyqtgraph ImageItem.render, one uint16 plane with levels and LUT | 2.9 | 23.5 (67 Mpx: 82) |
| QImage wrap, no copy | 0.0 | 0.0 |
| drawImage scaled to fit, smooth | 1.2 | 2.0 |

**One full slider frame (LUT + composite + wrap + scaled draw):**

| | 2 Mpx | 20 Mpx |
|---|---|---|
| numpy, 8 threads, cached sum | **10.6** | 95 |
| numba | **0.97** | **5.1** |
| cv2 route, ending in RGB888 | 18.4 | 115 |

Checks: numba output equals the numpy reference on all 20 Mpx, with 1.8% of plane samples saturated, so clamping was exercised. QPainter Plus equals a per-plane saturating add at both sizes. Packed LUT against float: at most 1 grey level, in the one plane compared (red).

**Answer: dragging a contrast slider stays well under 50 ms at preview size with every method except float32 and the (65536,3) LUT. At 20 Mpx only numba does it.** Export size does not need to be interactive.
numba comes through `umap-learn==0.5.12`; no source file in the repo imports it directly. Threading layer here is `omp` with 24 threads; first call JIT 0.64 to 0.68 s with no disk cache. It was fine when called from one worker thread. Two threads calling at once was deliberately not tried.

**Not verified:** additive compositing through pyqtgraph with `ImageItem.setCompositionMode(Plus)`. The call succeeds and render ran, but my scene render into a QImage came out black, so that route's composite is unproven. Only its per-plane render time above is real.

## 8. QImage

`s08_qimage.py`, `s08b_qimage_limits.py`. Qt 6.11.0, offscreen. Tested in-process with real text.

**Format for an 8-bit composite: `Format_RGB32`** over a uint32 array 0xffRRGGBB. No copy to wrap, conversion to RGB32 is 0 ms (others cost 1.1 to 2.0 ms at 2 Mpx and 7 to 21 ms at 20 Mpx), and it is the target a smooth scaled draw prefers (0.29 ms against 1.23 ms for RGB888 at 2 Mpx). All are small; at 1:1 RGB888 is 0.22 ms. QPainter on an RGB888 **target** (what `figure_board_panel._figure_image` uses): 12 panel blits 2.36 ms against 3.8 ms for RGB32; decorations 2.9 ms against 0.63 ms. No reason to change it either way.

**Painting on a worker thread works.** Python `threading.Thread` and `QThread`, with drawImage, antialiased pen, text, path, then save. Pixel counts identical to the main thread. 8 threads, 30 builds each, in parallel: 0 errors, 0.3 s. `QFontDatabase.supportsThreadedFontRendering` is not exposed in PySide6 6.11; the test is the evidence.

**Largest figure:** far-corner blit, fill, antialiased pen and text were read back correct at every size tried.

| Size | Mpx | Format | QImage bytes | PNG | Note |
|---|---|---|---|---|---|
| 4880 x 3640 | 17.8 | RGB888 | 53 MB | 0.24 s white | |
| 16000 x 12000 | 192 | RGB888 | 576 MB | 2.6 s white, 300 dpi | |
| 32767 x 8192, 32768 x 8192 | 268 | RGB888 | 805 MB | 3.9 s white | no 32767 limit |
| 65535 x 4096, 65536 x 4096 | 268 | RGB888 | 805 MB | 3.9 s white | no 65535 limit |
| 100000 x 2600 | 260 | RGB888 | 780 MB | 3.75 s white | |
| 20000 x 20000 | 400 | RGB888 | 1200 MB | 5.9 s white | |
| 32767 x 32767 | 1074 | RGB888 | 3221 MB | not tried | |
| 40000 x 30000 | 1200 | RGB888 | 3600 MB | not tried | |
| 46341 x 46341 | 2148 | RGB888 | 6443 MB | not tried | largest tried, still fine |

White PNGs compress trivially. With real content see section 10: 235 Mpx took 30.6 s with Qt, 14.4 s with Pillow.
`QImageReader.allocationLimit()` is 256 MB, so **reading back** a large PNG through QImage needs that raised (value read, big read-back not tried). ZoomFigure's canvas limit is 65535 per side and about 268 Mpx (ZoomFigure.html:2738), measured refusing 24406 x 18204.

**PNG with DPI:** `setDotsPerMeterX/Y(int(round(dpi/0.0254)))` then save writes pHYs. Verified by parsing the file: 11811 px/m, unit 1, reads back as 299.999 dpi, pixels identical. On the real 4880 x 3640 figure:

| Writer | Time, s | MB | pHYs |
|---|---|---|---|
| QImage.save, RGB32 / RGB888, default | 2.38 / 2.80 (2.17 in the export run) | 12.8 | yes |
| **QImageWriter.setQuality(0)** | **23.49** | 11.28 | yes |
| **QImageWriter.setCompression(9)** | **0.32** | **53.38** (effectively stored) | yes |
| Pillow, compress_level 6, dpi=(300,300) | 1.01 to 1.36 | 11.45 to 11.49 | yes |
| imagecodecs.png_encode level 6 | 1.40 | 11.47 | no |
| cv2.imencode level 6 | 2.77 | 12.29 | no |
| Chromium's encoder, inside ZoomFigure (includes all pixel work) | 1.47 to 1.60 total | 14.22 | yes, added by ZoomFigure |

Trap: Qt's PNG `quality` 0 is the slowest and `compression 9` is the least compressed.

### What the repo already has, and whether it can be reused

The task named `targeting_display*.py`. There is one file, `src\raman\targeting\targeting_display.py`, 2483 lines. **It never builds a QImage or a QPainter on pixels itself; pyqtgraph ImageItem does the drawing.** The QImage export lever is elsewhere, in `src\raman\app\figure_board_panel.py`.

| Lever | Where | What it does | Reuse? |
|---|---|---|---|
| `_centered_prefetch_box` | targeting_display.py:155-171 | staticmethod, centred crop box clamped to the image | **Yes, as is** |
| `_make_overview` | :903-938, `max_side=5000`, `max_px=24_000_000` | area-average overview, skips arrays under 24 Mpx | Rule yes, code no: takes the whole array in RAM, and its idiom is 100x slower than cv2 on a 3600 crop |
| `_lod_update_single` | :173-230, `DETAIL_MAX=4000`, `CROP_MAX=8192` | overview + one large native crop, reused while the view stays inside | Pattern yes, code no: slices `self._state["bf_img"]`, the full array in memory |
| `_composite_fl_detail` | :123-153 | per-colour detail ImageItem with LUT, opacity, offset | Pattern only. It is source-over with alpha, **not additive** |
| `_lod_update` | :232-295 | composites a view from tiles of a stitched plan, per file, with flat-field | Not relevant to TIFF crops |
| `_bf_gray_f32` | :26-60 | fast channel collapse by accumulation, with reasons | Yes, if a collapse is needed |
| `FL_COLORS`, `fl_lut`, `fl_display_window`, `bf_display_window` | `raman/core/rgba_overlay.py:34-36, 39-60, 73, 104` | shared colours, 256 x 4 alpha-ramp LUT, percentile window 0.35/99.65 | Colours and windows yes. **`fl_lut` ramps alpha, so it does not give additive colour.** ZoomFigure's Auto is 0.1/99.9 |
| `_qimage` | figure_board_panel.py:~224-238 | 2-D array + levels + LUT to QImage, refuses non 2-D, `.copy()` | Yes, for single channel |
| `_decorate` | figure_board_panel.py:260-304 | labels, bar and overlay into the image; converts grayscale to RGB32 first because a coloured pen would otherwise go grey | **Yes, this trap applies** |
| `_figure_image` | figure_board_panel.py:371-385 | blank RGB888 figure with dots per metre | **Yes** |
| `_export_work` | figure_board_panel.py:418 on, saved at :470, run by `qt_worker.run_task` at :1438 | worker-thread export, QImage only, never QPixmap | **Yes, this is the pattern to copy** |
| `_read_strided` | capture_split_dialog.py:102-126 | aszarr strided read with fallback | Yes, as the zarr precedent |
| raster policy | napari_explorer.py:3126, `useOpenGL=False` | pyqtgraph stays raster | A native tab fits this; no GL concerns |

## 9. What holds the GIL (`s08c_gil.py`)

Worker thread runs the operation; the main thread ticks every 2 ms and logs its largest gap. That gap is how long a GUI would freeze.

| Operation | Duration, ms | Largest main-thread gap, ms | |
|---|---|---|---|
| QImage.save PNG 17.8 Mpx, to file or to QBuffer | 2123, 2786 | 3.1, 2.8 | released |
| Pillow PNG, imagecodecs PNG | 1366, 1401 | 4.4, 4.2 | released |
| np.take 20 Mpx x 4, numpy sum reduce x 3 | 239, 760 | 7.6, 3.1 | released |
| np.bincount 20 Mpx x 3 | 143 | 14.1 | mostly released |
| cv2.resize INTER_AREA x 200 | 420 | 3.8 | released |
| imagecodecs.zlib_decode, zlib.decompress | 35, 38 | 2.8, 7.1 | released |
| QImage.convertToFormat x 8 | 85 | 18.9 | held per call |
| **QImage.scaled smooth** | 46 | **45.7** | **held** |
| **QPainter.drawImage smooth x 8** | 129 | **124.5** | **held** |
| pure Python loop, control | 604 | 33.7 | |

So on a worker thread, resize with cv2 and paint at 1:1 (under a millisecond). A large smooth `scaled` or `drawImage` in a worker still freezes the GUI for its duration.

## 10. Embedding ZoomFigure in a QWebEngineView

`s09_web_basic.py`, `s09b..e`, `s11`, `s12`, `s13`, `s18`, `webkit.py`. Off-the-record profile. PySide6's Web Engine is already installed: `pyside6-addons` is a dependency of the pinned `PySide6==6.11.0`, with 208 MB of Web Engine files (Qt6WebEngineCore.dll is 204.8 MB). QtWebEngine 6.11.0 reports Chrome/140.

**It loads and works.** Offscreen, file URL: `typeof window.ZoomFigure` is `object`, engineMode is `worker` (the blob worker starts under file://), location is the file URL, visibilityState visible, rAF fires, localStorage answers. All hooks are present: openFile, addRow, getState, setState, exportPNGBlob, exportSVGString, exportPanelPNGBlob, exportPanelsZipBlob, cancelExports, effectiveContrast, isDirty, readNative, whenIdle, core, layout, stats, engineMode, selection, panelQuality, projectObject, noUpsampleHeight.

| Cost | Value |
|---|---|
| Import QtWebEngineWidgets after QApplication, with AA_ShareOpenGLContexts set | 0.016 to 0.099 s, +14 MB; no warning for the late import |
| First QWebEngineView + profile + page | 0.14 to 0.57 s |
| Load ZoomFigure.html | 0.06 to 0.41 s |
| Engine ready after load | 0.02 s |
| Python process, offscreen, no napari: before / after load | 50 / 225 to 259 MB RSS, USS 114 to 147 MB |
| QtWebEngineProcess children | 1 (renderer), 82 MB RSS, 16 MB USS. No separate GPU process listed, so GPU is presumably in-process (inferred) |

### The one that matters: it paints only with one extra line in main()

Native Windows platform, nothing shown (`WA_DontShowOnScreen`, as `gui_capture.py` does), a real `napari.Viewer`, and the view placed through the repo's own `CentralWidgetSwapper` into napari's QMainWindow, as a tab would be.

| Setup | Result |
|---|---|
| Offscreen platform, any order | **napari itself fails**, both orders: `QOpenGLWidget is not supported on this platform`, then `GLError 1282 glGetIntegerv(GL_MAX_TEXTURE_SIZE)`. Web view still loads; its grab is all white, with `SKIA: Failed to begin write access`. This says nothing about the real app; conftest.py:11-14 already documents napari GL as not running offscreen |
| Windows platform, web view as its own top level, napari alive | Both work. napari canvas screenshot fine |
| **Windows platform, in napari's window, default graphics API** | **Page runs (JS, rAF, hooks all fine) but the panel is solid black.** `The top-level window is not using the expected graphics API for composition, 'OpenGL' is not compatible with this QQuickWidget`, `QQuickWidget: Failed to get a QRhi from the top-level widget's window`. Screenshot: `napari_web_windows_napari_first_swap_default.png` |
| **Same, with `QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.OpenGL)` before the QApplication** | **Paints correctly.** Screenshots: `napari_web_windows_napari_first_swap_OpenGLRhi.png`, `web_in_napari_figure.png`, `web_in_napari_after_swap.png`. napari canvas still fine after swapping back and forth; page keeps its 3 rows |

The reason: the view's focus proxy is a `QQuickWidget` and napari's canvas is a `QOpenGLWidget` (`CanvasBackendDesktop`), and they share one top level. The app has no QQuickWindow or setGraphicsApi call anywhere in `src`, so main() would need that line next to the existing `AA_ShareOpenGLContexts` at `napari_explorer.py:3009`. Its effect on the rest of the real app is not known from this test. The app's own early splash and QApplication creation come first, so the line must precede `_SQApp([])` at `napari_explorer.py:3013`.

WebGL reported `ANGLE (Intel ... Direct3D11)` in that setup; `Compositor returned null texture` printed once and had no visible effect.

### Real interaction in that configuration (three wells, four panels, in napari's window, nothing shown)

| Measure | Value |
|---|---|
| Open 3 wells through the file input, warm | 2.97 s (and 2.89 s, 2.7 s in the two runs noted below) |
| Real pointer drag of a box, 90 moves at 16 ms, rAF frames | **median 16.7, p95 16.7, max 16.8, 0 over 50 ms** |
| Release to whenIdle | 0.235 s |
| Real drag on the histogram handle, contrast changed, rAF frames. *Windows platform and OpenGL API, but the view as its own top level, no napari in this one run* | **median 16.7, p95 16.8, max 33.4, 0 over 50 ms**; release to idle 0.081 s |
| setState on contrast (heavier than the slider path) | 109 ms |

The 2.89 s is the histogram run just described; the 2.7 s is an offscreen run. The first open of those three wells in this work took 8.8 s offscreen, when B2 and C2 had perhaps not been read yet. Cache state unknown, so it is only a hint of what a cold open costs.
| exportPNGBlob 4880 x 3640, 300 dpi | 3.52 s first, then 1.50, 1.58 s |
| Peak process working set | 1121 MB (napari alone 360 MB RSS) |

Memory in that configuration:

| Stage | Host process RSS / USS, MB | Renderer RSS / USS, MB |
|---|---|---|
| napari only | 360 / 266 | none |
| page loaded | 778 / 474 | 81 / 16 |
| 3 wells open | 945 / 636 | 277 / 199 |
| after 3 exports | 1033 / 714 | 513 / 432 |
| 10 s later | 982 / 663 | 513 / 432 |

So **+418 MB RSS (+208 MB private) in the app's own process just for having the page, plus an 81 MB renderer**, growing to +620 to +670 MB and a 513 MB renderer after real use. Those are the numbers to use. Offscreen memory is much worse (host 1.9 to 2.9 GB after the same export, peak 4.3 GB) and offscreen drags are rougher (p95 33 to 50 ms, max 67 ms). Both seem to be artefacts of software compositing, though I cannot prove that.

### Wiring, tested

- **File dialogs.** Subclass `QWebEnginePage` and override `chooseFiles(mode, oldFiles, acceptedMimeTypes)`; returning paths opens them. It received `FileSelectOpenMultiple` and `['image/*', '.tif', '.tiff', '.png', '.jpg', '.jpeg']`, and three paths opened three rows. A scripted `input.click()` does **not** reach it (`File chooser dialog can only be shown with a user activation.`); a real click does, so tests must send one (QTest on `view.focusProxy()`, a QQuickWidget, worked). Not overriding it should open Qt's own dialog; I did not open one.
- **Downloads.** `profile.downloadRequested`: read `suggestedFileName`, `setDownloadDirectory`, `setDownloadFileName`, `accept()`, watch `isFinishedChanged`. The page's own anchor + blob: URL path (ZoomFigure.html:2858-2862) fires it. 14.2 MB completed in 0.45 s; 4880 x 3640; pHYs 300 dpi. **Pixel-identical to the example the user already has from Chrome** (max difference 0 on all pixels in the offscreen run, though the file is 14.2 MB against 16.7 MB; the napari-window run gave the same byte count but was not compared pixel by pixel). A Save As dialog would go in that handler. The page has no other way to save.
- **Storage.** The default profile is off the record, so localStorage (remembered pixel size, ZoomFigure.html:1260) would not survive a restart. A named profile with `setPersistentStoragePath` kept a value across processes. Name it only after setting a path, or Qt creates a folder under AppData (see section 0).
- **Python driving the page.** `runJavaScript` works and the hooks return values. Note PySide6 returns `""` for a null result, not None.
- **Testing.** Offscreen, JS hooks work but `view.grab()` is white, so pixel checks need the windows platform. `qmw.grab()` with WA_DontShowOnScreen captured the page properly.
- **Teardown.** With `sys.exit` under the OpenGL API: 2 orderly and 2 with nothing torn down, all exit 0; the latter print `Release of profile requested but WebEnginePage still not deleted. Expect troubles !`. One earlier run (default API, separate top level) raised an access violation inside `os._exit`, and two offscreen runs that ended without teardown returned 139. The real app's exit path is untested.
- **Off the GUI thread in JS.** The page's worker reads tile by tile through `File.slice`, so it does not load whole files.

### Compressed and multichannel input, if the page stays

- The page refuses them today with clear messages: `20x_XY01_Overlay_fullres.tif uses Deflate (zip) compression, which ZoomFigure cannot read.` Same for LZW. Rows stay at 0.
- The page has one image per row; a row of three stains from three files is not something it does. Adding that is JS work whichever way pixels arrive.
- **In-browser Deflate is possible, and slow.** `DecompressionStream('deflate')` on the real strips, main thread: 500 strips (82.6 MB) 968 to 1006 ms, with concurrency 8 about 780 ms; 3000 strips 4.6 s. Native: 36 ms and 215 ms with 8 threads, 246 ms and 1646 ms with one. A worker was not tried. LZW has no browser codec, so it would need a JS decoder (inferred; not written or measured).
- **Python serving pixels to the page.** Custom scheme with `QWebEngineUrlSchemeHandler`, `QBuffer`, `fetch` then `arrayBuffer`: 8.6 MB (a 1200 px 3-sample crop) 25 to 45 ms; 77.8 MB about 200 ms; 384 MB about 900 ms, so about 400 MB/s. Excludes reading and computing the data. `QWebChannel` with base64: 8.6 MB 116 to 139 ms, 77.8 MB 936 to 1040 ms, about 5 times slower. Requirements: `QWebEngineUrlScheme.registerScheme` before the QApplication, and fetch from a file:// page failed (`TypeError: Failed to fetch`) even with CorsEnabled + FetchApiAllowed, so the page was served from the scheme itself (`raman:/page.html`, secure context, works). Whether ZoomFigure.html runs unchanged from that origin was not tried. Setting a CORS response header was not tried.
- **JS compositing is fine at preview size.** Same packed-LUT method on the main thread: 2 Mpx 10.6 to 13.6 ms + putImageData 2.6 ms; 20 Mpx 87 to 105 ms + 24 ms. That is faster than single-thread numpy (25 to 39 ms at 2 Mpx) and well behind numba (0.2 ms). Random pixels, not real ones.

## 11. Native prototype on real figures

`s10_native_export.py`, `s15_native_multichannel.py`. Read, cv2 area reduce, LUT, paint frames and labels, PNG with DPI. A prototype: layout is approximate and not a finished figure.

| Figure | Pixel work, s | PNG, s | Peak, MB |
|---|---|---|---|
| The three-well example, 1 channel, 4880 x 3640, 17.8 Mpx, 8 read threads | 0.52 (read .25, reduce .05, LUT .19, paint .03) | Qt 2.17, Pillow 1.01 | 419 |
| same, 1 read thread | 0.73 | 2.18 | 414 |
| **3 rows, 4 panels, 3 channels from 3 real files of different sizes, 17.6 Mpx** | **1.15** (read .71, reduce .10, composite .15, paint .02) | Pillow 1.15, 24 MB | **406** |
| Deflate overlay, 1 row, 4 panels, 2 channels, 8.9 Mpx | 2.4 (read 2.2) | Pillow 0.7 | 696 |
| Three-well at panel height 4400, 17765 x 13240, 235 Mpx | 3.1 (LUT 2.5, single thread) | Qt 30.6, Pillow 14.4, 105 to 115 MB | 4361 |

## 12. Native rebuild against embedding, measured numbers only

Warm cache. Native = numpy, cv2 and QImage in a plain process with no napari. Embedded = windows platform, in napari's window, OpenGL API, nothing shown, unless marked **(offscreen)**.

| Measure | Native | Embedded ZoomFigure |
|---|---|---|
| Open 277 MB gray | 0.40 s (8 threads), 0.86 s (1) | 0.80 s (offscreen) |
| Open 761 MB RGB | 1.19 s (8), 3.27 s (1) | 1.29 s (offscreen); once 10.96 s, cache state unknown |
| Open three wells | 1.14 s | 2.7 to 2.97 s |
| Open Deflate overlay | 2.44 s, peak 430 MB | refused |
| Open LZW | 0.23 s | refused |
| 500 Deflate strips | 36 ms (8 threads), 246 ms (1) | about 780 ms if added with DecompressionStream |
| Box drag frame | 8 to 10 ms of work, simulated, no display | rAF 16.7 ms p95 16.7, real events, one channel |
| Box release to exact | 16 to 39 ms warm uncompressed crop | 235 ms, three rows |
| Contrast drag | 10.6 ms (numpy 8 threads), 1 ms (numba); 3 channels, 2 Mpx, no display | rAF 16.7 ms p95 16.8, one channel, real events; JS 3-channel composite 13 to 16 ms if added |
| 3-channel, 3-row figure | 1.15 s + 1.15 s PNG, peak 406 MB | not available today |
| Three-well export, 17.8 Mpx | 0.52 s + 1.01 s (Pillow) or 2.17 s (Qt) | 1.5 s; 3.5 s first time |
| 235 Mpx export | 3.1 s + 14.4 s (Pillow) or 30.6 s (Qt); peak 4.4 GB | 18.7 s total; renderer 2.6 GB + host up to 3.4 GB **(offscreen)** |
| Above 268 Mpx | allocated and painted up to 2148 Mpx; PNG shown to 400 Mpx white | refused, 444 Mpx |
| Added memory when loaded, nothing open | 0 (numpy, cv2 already in the app) | +418 MB RSS (+208 MB private) in the app + 81 MB renderer |
| Memory after three-well export | process peak 419 MB (starts at 40) | +620 to +670 MB RSS in the app + 513 MB renderer |
| First-show latency | not measured | 0.2 to 1.0 s |
| Pixels against the user's approved figure | within 1 of 255, 0.1% of pixels | **identical** |
| New installs | none | none, already in the venv |
| Change needed in main() | none | setGraphicsApi(OpenGL) before QApplication, or the panel is black |
| Tests offscreen, as conftest.py sets | QImage and painter work; widget grabs not tried here | JS hooks work; grab is white; napari cannot start |

## 13. What remains unmeasured

- **Real screen presentation for both routes.** WA_DontShowOnScreen and offscreen never present to a display. Native frame times stop at the raster target; embedded rAF cadence is not proof of what reaches a monitor.
- **The real app with the Web Engine in it:** startup effect, the setGraphicsApi line's effect on the real windows, cellpose/torch GPU use alongside Chromium's, `wheel_guard` (an app-wide filter, `napari_explorer.py:3015`), `exit_guard`, keyboard shortcuts such as Ctrl+Z against the app's menus, dragging files in from Explorer (the page's own drop handler is at ZoomFigure.html:1952).
- **A real QFileDialog and Save As** from the embedded page; a missing downloadRequested handler.
- **Truly cold open in the embedded page.** Only one 10.96 s observation with unknown cache state. The device limit is the same for both.
- **Native UI build:** how long a full tab takes to write, a `QWidget` paint path, hit-testing, undo. No code was written for that. Nor native SVG export, which ZoomFigure has.
- Embedding with compressed or multichannel input end to end. Only the parts were timed.
- Numba called from two threads at once; numba's first-use JIT inside the real app with torch's OpenMP loaded.
- Additive composite through pyqtgraph Plus (section 7).
- tifffile aszarr from several threads sharing one handle.
- Any machine other than this one. On a 4 to 8 core lab machine the threaded and cv2 numbers will be higher; the single-thread rows are the safer guide.
- Whether a real file with very tall compressed strips exists. The one-strip case is synthetic. Real files seen have rps 1 to 14.
- PNG above 235 Mpx with real content.

## 14. Scripts

`rlib.py`, `webkit.py` (helpers); `s00_inventory.py`, `s00b_scan_tifs.py`, `s01_disk.py`, `s02_stream.py`, `s03_crops.py`, `s04_bigstrip.py`, `s05_composite.py`, `s05b_composite_fast.py`, `s06_reduce.py`, `s07_pan.py`, `s08_qimage.py`, `s08b_qimage_limits.py`, `s08c_gil.py`, `s09_web_basic.py`, `s09b_web_open.py`, `s09c_web_export.py`, `s09d_web_drag.py`, `s09e_web_contrast.py`, `s10_native_export.py`, `s11_napari_web.py`, `s12_bridge.py`, `s13_web_in_napari.py`, `s14_cold_open.py`, `s14b_probe_cold.py`, `s15_native_multichannel.py`, `s16_extras.py`, `s17_qt_plus.py`, `s18_checks.py`. Other agents share this folder, so other files here are not from this spike.
