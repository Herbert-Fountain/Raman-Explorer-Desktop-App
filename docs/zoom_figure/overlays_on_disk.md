# How the user's multichannel and overlay images are created and saved (overlays_on_disk)

Survey date 2026-11-03. Everything was read-only. All scripts, CSV/JSON results and 101 preview images are next to
this file. Confidence words: MEASURED = I ran it and give the output; READ = read in a file or code; INFERRED = my
conclusion, not proven.

`SCR` below means
`C:\Users\herbe\AppData\Local\Temp\claude\C--Users-herbe--claude-spares-spare-cTTkv2\e6a5a8d2-7028-4fde-abeb-47c142a1de8c\scratchpad\zoom_tab_research`.

## 0. The ten things a designer most needs

1. **A well is several separate files, not one multichannel file.** Current practice (Keyence BZ-X810, per the user's
   own committee slide 5): one file per channel, 2 channels before Raman and 3 after, about 500 MB each, uncompressed
   TIFF. MEASURED on disk: 40 files in E: are all single-channel exports.
2. **Sibling channels do NOT share a canvas in the current exports.** 18 of 18 stitched pairs differ in size (up to 308
   rows, 111 columns) and are shifted, typically by about 38 px in x and 24 px in y, up to (63, 150). At zero offset
   Hoechst lands beside the nucleus: see `SCR\preview\align_E11_B1_Actin_vs_Hoechst.png`.
3. **The file name "Actin" does not mean fluorescence.** `P5_10_27_26_B1_Actin_Positive_Control.tif` is a transmitted-
   light image of the well. No P21 or actin fluorescence TIFF exists in the surveyed folders.
4. **True multi-colour data exists**, contrary to the working assumption: the LaminB1 set in Downloads (3 fluorescent
   colours, 1 BF, 1 merge) and the user's 3-colour IF panels on Committee Meeting 2026 slide 4.
5. **"R==G, stain only in blue" is true for blue-only overlays, not for overlays in general.** It holds exactly on 9
   real files tested. `Downloads\20260914113038.tif` is an overlay with signal in all three planes.
6. **Keyence overlays are a SCREEN blend, not an add.** On 5 raw tiles Overlay B = 65535*(1-(1-BF/65535)*(1-FL/65535)),
   RMS 0.6 counts, 100% of pixels within 1 count. So the old note "B-R recovers the fluorescence exactly" is wrong: RMS
   2099 counts on a tile, against 2.7 for the inverse-screen formula.
7. **The user's own merged IF panels have no bright field in them and use max blending**, with colours Nuclei red,
   Cytoplasm azure blue, IF marker green. Colour does not identify stain: blue is NOT nuclei on that slide.
8. **Current Hoechst exports are thresholded at export**: 98.7-99.6% of pixels are exactly 0 and up to 64% of the
   non-zero pixels are saturated. Plain percentile auto-contrast collapses: on `P9_10_16_26_A2_Hoechst.tif` the 99th
   percentile is 0, and my own preview stretch came out `[0.0, 0.0]`.
9. **The current exports carry no pixel size at all** (72 dpi placeholder, no XML). The native `.ktf` does carry one,
   but no `.ktf` exists for the E: files.
10. **Saved experiments already hold full-resolution raw copies** of BF and FL, with the measured `offset`, but only
    ever in the blue slot. No saved experiment has a green or red channel.

## 1. Where things are (inventory)

Scanned only the named folders. `inventory.csv` has 12,488 image-like rows, stat only.

| Folder | tif | png | jpg/jpeg | pptx | other |
|---|---|---|---|---|---|
| `E:\11_2_26 Date` | 10 | 110 | 0 | 0 | 1 svg |
| `E:\Keyence Images` | 30 | 0 | 0 | 0 | |
| `C:\Users\herbe\OneDrive\Desktop` | 11,708 | 97 | 37 | 5 | 1 ktf, 1 gci, 27 svg |
| `C:\Users\herbe\OneDrive\Documents` | 0 | 3 | 5 | 3 | 23 afdesign, 1 bmp, 3 svg |
| `C:\Users\herbe\Downloads` | 14 | 55 | 57 | 16 | 1 afdesign, 6 svg |
| repo `data\` | 15 | 183 | 0 | 0 | 1 ktf |
| repo `Single Cell Area Scan 5_26_26` | 27 | 17 | 1 | 0 | |
| repo `out\` | 0 | 28 | 0 | 0 | 2 svg |
| repo `output\` | 0 | 0 | 0 | 0 | point lists only |
| repo `experiments\` | 0 | 0 | 0 | 0 | code only |

21 OneDrive files are cloud-only placeholders (none look microscopy-related by name). I did not open them, to avoid
hydrating them. `E:\` top level has only `11_2_26 Date` and `Keyence Images`. `D:\` top level has only Drivers and
ProgramData. `Z:\` (27.9 TB used) was not surveyed: it was not named and the memory note
`feedback_ask_dont_sweep_disk.md` says the user does not want broad drive sweeps.

## 2. File families

Layout read from tags with tifffile (`s07_scan_all.py`, `tiff_meta.json`); pixels from `s10`, `s16`, `s17`, `s19`.

| # | Family | Instrument, how verified | Location | Naming | Channels and split | Layout | Compression, segments | Pages | Sizes | Pixel size metadata |
|---|---|---|---|---|---|---|---|---|---|---|
| A | Keyence per-channel export, thresholded FL (current) | Software tag `KEYENCE Microscope`; slide 5 names BZ-X810 | `E:\Keyence Images\Passage {4,9} pHDFs\Well XX\`, `E:\11_2_26 Date\` | `P{passage}_{M_D_YY}_{well}_{DIC or Hoechst}.tif`, plus `..._lyophilized`, `..._Actin_Positive_Control`, `..._Actin_PC_Hoechst`, `..._P21_PC_DIC`, `..._P21_PC_Hoechst` | 2 files per well: gray + RGB-blue. Lyophilized wells: 1 gray file | gray uint16 / RGB uint16 with only B filled | none, BigTIFF, tile 512 | 1 | gray 8922x8048 to 11577x11130, 151-277 MB; RGB 453-761 MB | NONE. XRes=72 dpi, no ImageDescription, no EXIF |
| B | Keyence per-channel export, real background floor (Jul-Oct) | same tag | Desktop: `Bright Field.tif`, `Hoechst.tif`, `HDF7_2{B,C,D}_26_*`, `Well A1 *40x.tif`, `Full Scale Export*.tif`, `full scale export EdU 20x FL.tif`, `Stitched EdU 4x*`; Downloads `Well A5*`, `Well B5*`; repo `data\slide_wells_real\` | hand-typed names | gray + RGB-blue | same | none, BigTIFF, tile 512 | 1 | up to 24933x50000 gray 2.5 GB; RGB 1.2 GB | NONE (72 dpi) |
| C | Keyence merged overlay in the same container | same tag | `Desktop\Overlay.tif` | hand name | 1 merged file | RGB uint16, R==G | none, BigTIFF, tile 512 | 1 | 13799x13705, 1.15 GB | NONE |
| D | Keyence single field, true multi-colour | same tag | `Downloads\LaminB1_*`, `Downloads\20260914113038.tif` | stain_colour, and the default timestamp name for the merge | 3 FL files + BF + merge | Blue, Green RGB uint16 with one plane; **Red RGB uint8**; BF gray uint16; merge RGB uint16 R!=G!=B | none, BigTIFF, tile 512, but **Red is ONE 4096x4096 tile** on a 1485x1981 image (hence 50 MB) | 1 | 1485x1981, 6-50 MB | NONE |
| E | Keyence native export with MakerNote | `KmsFile` MakerNote, XML `Version=Bz4`, `Keyence.Micro.Bio.*` types | `Desktop\XY01\`, `Desktop\A2_A4_A6_*`, `Desktop\48bit_BF.tif` | `20x_XY01_{00001-01647}_{CH1,CH4,Overlay}.tif` | 3 files per tile; group file `20x_XY01.gci` | CH4 gray; CH1 RGB-blue; Overlay RGB R==G; `48bit_BF` RGB with R==G==B | **LZW**, strips (`rps` 1-9) | **2: page 1 is a 120x160 uint8 RGB thumbnail** | tile 640x480; stitched 6111x2049; 48bit 4430x2828 | YES, XML `Calibration` nm/px |
| F | Keyence native containers | KTL2 magic + XML tail | `Desktop\Well A1 Hoechst 40x.ktf`, `data\slide_wells_real\20260915183632.ktf`; `Desktop\XY01\20x_XY01.gci` | timestamp or hand name | `.gci` is a ZIP of property XML with slots CH1 Blue, CH2 Green, CH3 Red, CH4 White (BF), Overlay | KTL2, tile 512, u32 field 6 (levels, INFERRED); image data not decoded | proprietary | n/a | 1.1 and 2.5 GB | YES, XML tail `Calibration` |
| G | Python restitch of family E | `Software=tifffile.py`, ImageDescription states it | `Desktop\XY01_stitched\`, `per_coverslip\` | `20x_XY01_{BF,FL,Overlay}_fullres.tif`, `20x_XY01_A{2,4,6}_{BF,FL,Overlay}.tif` | 3 per region | gray / RGB-blue / RGB R==G uint16 | **Deflate**, strips, BigTIFF | 1 | 9216x27520 (1.2 GB on disk); per well 9216x~9000 | YES, description `pixel_size_um=1.132325` and XResolution 8831.38/cm |
| H | 8-bit Keyence export | tag `KEYENCE Microscope` | `Desktop\Training Stitched {BF,Dapi} Sample A.tif` | hand name | 2 files | RGB uint8: BF is R==G==B; Dapi has B with stray G up to 8, R up to 8 | none, **classic TIFF, one strip** | 1 | 8488x8629, 220 MB | NONE |
| I | BioTek Cytation (Gen5) | `<BTIImageMetaData>`, Gen5 3.10.06, Chameleon3 camera, Olympus lenses | `Desktop\Sample A 20X Tiles`, `260609_*`, `260611_*`, `BF Stitching Only`, `#2661168758_Stitched`; repo `...\260526_081658_IMM Session\*` | `A1_01_{1,2}_{tile}_{Bright Field,DAPI}_001.tif`; stitched `A1_-2_{1,2}_1_Stitched[Bright Field or DAPI 377,447]_001.tif`; folders `YYMMDD_HHMMSS_A1 20X PL FL (n)` | BF + DAPI, one file per channel per tile | gray uint16 | none, classic, 1 strip | 1 | tile 1992x1992; stitched 19039x19063 | YES: ImageWidthMicrons/PixelWidth, 0.349 tile, 0.698 stitched, also ExcitationWavelength, EmissionWavelength, stage offsets |
| J | Python stitch of family I | `Creator=tifffile.py` OME | `Desktop\Sample A 20X Tiles_stitched\` | `stitched_{Bright Field,DAPI}.ome.tif`, `overview_*.tif` | 1 file per channel | gray uint16; overview float32 | Deflate, tile 1024 | 1 | **62577x64308**, 5.6-7.7 GB; overview 5741x5874 | NONE (OME has no PhysicalSize; res 1/1) |
| K | Viewer PNG exports with burned-in scale bar | No tag. 771x771 matches Cytation 1992x1992 field: 695 um/771 px, 200 um bar measures 134 px at 460/771 scale (INFERRED Gen5) | repo `...\Manual Export With Some Scale Bars\...`; Committee slide 4 media | `BF 20x with scale.png`, `... without scale`, `... EI`, `Hoechst & BF 20x with scale bad align.png` | one PNG per view | RGBA/RGB uint8 | PNG | 1 | 771x771 | pHYs 3779/m = 96 dpi placeholder; scale only as burned-in text |
| L | WITec alpha300R | sidecar `.txt` System ID 100-1200-1488, user Witec | `E:\11_2_26 Date\` | `NN name.png` + `NN name.txt` | one RGB colour video image | RGB uint8 (pink tint, R!=G!=B) | PNG | 1 | 752x480; stitched 4019x4019 | YES in sidecar: 982.35 um / 4019 px = 0.2444 um/px |
| M | Aperio ScanScope (other project, blood smears) | `Aperio Image Library`, `Parmset = Blood Smear` | `Desktop\Claude Projects\Aim Scope...\`, `Downloads\288415.tif`, `Downloads\Test of tiff...` | scanner ID | n/a | RGB uint8 pyramids | tile 240; **7 or 19 pages, Z stack in one** | | | MPP=0.4990 in description |
| N | App copies inside saved experiments | manifest READ | `data\targeting\sessions\*.rexp\wells\*.zip`, `captures\cap_<16hex>\` | `bright_field.tif`, `fluorescence.tif` (schema 3), `fluorescence_blue.tif` (schema 4+), `bright_field-<hex>.tif`, `fluorescence_blue-<hex>.tif` | as loaded | the ORIGINAL file, unmodified: e.g. stored Hoechst is 11600x11535x3 while the manifest says shape [11544,11490] | 110 members stored, 13 deflated | | | manifest `image_um_per_px`, often None; `pixel_size_um` 0.363 is a placeholder |

Channel sets per well, from file names: DIC + Hoechst (P4, P9, B1, B2); BF only (6 lyophilized wells, A5 40x, B5 40x);
BF + Live/Dead (HDF7); BF + EdU; BF + SA-B-Gal (Plate A); BF + DAPI (BioTek); Blue + Green + Red + BF (LaminB1 only).

## 3. What each image really shows (I looked at the previews)

| File | What it shows | Preview |
|---|---|---|
| `E:\11_2_26 Date\P5_10_27_26_B1_Actin_Positive_Control.tif` | **Not fluorescence.** Transmitted-light whole 6 mm well: rim, bubble rings outside, cells with bright halos on a dark floor. Stats match the DIC family: p1=15206, p50=23040, 8.18 M pixels saturated outside the well, zeros only in the 0.6% stitch padding, min non-zero 7206. Actin signal absent. | `preview\P5_10_27_26_B1_Actin_Positive_Control.png`, `crop_actin.png` |
| `E:\11_2_26 Date\P5_10_27_26_B1_Actin_PC_Hoechst.tif` | Blue nuclei, near binary solid ovals. Large debris blob. | `..._rgb.png`, `crop_actin.png` |
| `E:\11_2_26 Date\P5_10_27_26_B2_P21_PC_DIC.tif` | Same kind of transmitted image of a well (18.7% of pixels saturated). **P21 exists only as this file name; no P21 fluorescence channel anywhere surveyed.** | `crop_p21.png` |
| `E:\11_2_26 Date\P5_10_27_26_B2_P21_PC_Hoechst.tif` | Blue nuclei | same |
| `E:\11_2_26 Date\*_lyophilized.tif` | Transmitted image of dried wells: dark cells on bright background, no saturation (max 56284) | `P5_10_27_26_A2_lyophilized.png` |
| `Downloads\LaminB1_{Blue,Green,Red}.tif` | One single field with circular vignette, not stitched. All three show cells and one bright fibre at right. Blue and Green broad, Red has brighter punctate spots and a visible blocky pattern. | `lamin_blue_green_red_gray.png`, `lamin_3colour_fl_only.png` |
| `Downloads\20260914113038.tif` | **Merge**: dark centre, bright edges (BF) with blue/purple cells and a cyan fibre. The notebook calls it "the bright field" (RESEARCH_NOTEBOOK.md:18566-18567) but it is a merge of BF and three colours; the real BF is `LaminB1_BF.tif`. | `20260914113038_rgb.png` |
| `Desktop\Overlay.tif` | Whole coverslip: gray BF with blue cells and bright blue edge artefacts | `Overlay_rgb.png` |
| `Desktop\A2_A4_A6_Overlay.tif` | Three square coverslips, gray with few blue spots | `A2_A4_A6_Overlay_rgb.png` |

The lens in `Well A1 Hoechst 40x.ktf` is `PlanFluor 40x 0.60 Ph2`, and these images have phase-like halos. The memory note
`project_b5_40x_capture_facts.md` records that the user states their bright field IS DIC, so I call it transmitted-light
and do not re-open that question.

## 4. Do sibling channels share a canvas? (MEASURED, `s12_offsets.py`, `offsets_all.json`)

Convention: (dx, dy) means FL pixel (x, y) lands on BF pixel (x+dx, y+dy), both anchored top-left, matching
`fl_slots.shift_plane_to_bf` and `fl_channels._canvas_to_bf` (fl_channels.py:221-224).

Columns: `tile NCC` is an isolated COPY of the app's `fl_autoalign.estimate_fl_offset` (7x7 grid of 1024 px tiles,
fl_autoalign.py:75). `pc f4` is my whitened phase correlation on gradient(BF) vs blurred FL, 4x downsampled, central 70%.
`cc f4` is the unwhitened cross-correlation on the same data. PSR is peak-to-sidelobe.

| Pair | BF h,w | FL h,w | dH,dW | **tile NCC offset** | in/rel | +/-px | pc f4 (PSR) | cc f4 | manifest | ok |
|---|---|---|---|---|---|---|---|---|---|---|
| **E: B1 Actin vs Hoechst** | 11214,11043 | 11167,11014 | -47,-29 | **(29, 23)** | 27/28 | 0.4 | (32,32) 62 | (32,24) | | yes |
| **E: B2 P21 DIC vs Hoechst** | 11290,11079 | 11168,11016 | -122,-63 | **(51, 49)** | 28/28 | 0.3 | (48,60) 59 | (56,48) | | yes |
| **P4 Well A1 DIC vs Hoechst** | 8953,10229 | 8913,10164 | -40,-65 | **(68, 31)** | 17/21 | 1.4 | (64,20) 32 | (68,28) | (68,31) | yes |
| P4 A2 | 8945,9344 | 8888,9288 | -57,-56 | (67,37) | 8/8 | 1.9 | (68,40) 47 | (76,52) | (67,37) | yes |
| P4 A3 | 9305,9773 | 9230,9711 | -75,-62 | (58,38) | 19/24 | 0.7 | (52,28) 42 | (60,40) | (58,38) | yes |
| P4 B3 | 9233,9732 | 9228,9703 | -5,-29 | (31,4) | 9/13 | 2.6 | (28,0) 41 | (4,8) | (31,4) | yes |
| P4 C2 | 9274,9318 | 9245,9304 | -29,-14 | (13,14) | 19/21 | 1.7 | (-8,32) 28 | (12,20) | (13,14) | yes |
| P4 C3 | 9231,8853 | 9239,8872 | +8,+19 | (-11,-1) | 11/16 | 2.0 | (-12,0) 42 | (-8,0) | (-11,-1) | yes |
| P4 D1 | 9216,10199 | 8908,10088 | **-308,-111** | (63,150) | 6/13 | 4.5 | (64,140) 45 | (72,136) | none | **refused** |
| P4 E3 | 9225,8864 | 9241,8882 | +16,+18 | (-20,-8) | 8/11 | 2.2 | (-12,-20) 28 | (-24,-16) | | yes |
| P4 F1 | 8922,8048 | 8912,8008 | -10,-40 | (41,-3) | 5/12 | 4.4 | (52,-16) 46 | (48,20) | | **refused, unresolved** |
| P9 A2 | 10631,10628 | 10553,10585 | -78,-43 | (41,48) | 12/20 | 2.3 | (44,48) 52 | (44,48) | (41,48) | yes |
| P9 B3 | 10867,10610 | 10845,10574 | -22,-36 | (36,5) | 17/20 | 1.7 | (28,-8) 27 | (32,4) | (36,5) | yes |
| P9 C3 | 10263,11055 | 10217,11020 | -46,-35 | (35,25) | 20/25 | 1.5 | (28,8) 26 | (36,28) | (35,25) | yes |
| P9 D3 | 10230,11043 | 10211,11045 | -19,+2 | (3,8) | 12/17 | 2.5 | (20,12) 32 | (4,16) | (3,8) | yes |
| P9 E1 | 10253,10213 | 10223,10188 | -30,-25 | (27,9) | 23/26 | 1.6 | (28,8) 32 | (24,8) | | yes |
| P9 F2 | 9956,10270 | 9900,10162 | -56,-108 | (41,41) | 19/21 | 1.2 | (40,40) 53 | (40,40) | | yes |
| Desktop A1 40x | 11544,11490 | 11600,11535 | +56,+45 | (-41,-40) | 28/36 | 1.3 | (-52,-32) 57 | (-28,-40) | (-41,-40) | yes |
| Desktop Bright Field/Hoechst | 13799,13705 | same | 0,0 | **(0,0)** | 33/41 | 0.6 | (0,8) 80 | (0,0) | | yes |
| Desktop HDF7_2B | 13799,13707 | same | 0,0 | **(0,1)** | 39/48 | 0.2 | (4,4) 155 | (0,0) | | yes |
| Desktop HDF7_2D Live/Dead | 13294,14375 | same | 0,0 | **(0,1)** | 38/45 | 0.4 | (4,-4) 127 | (0,0) | | yes |
| LaminB1 BF vs Blue, Green, Red | 1485,1981 | same | 0,0 | **(2,-2)** for all three | 32/32, 28/38, 33/37 | 0.4-0.5 | (0,0) | | | yes |

Readings:

- **Two regimes.** Same size means offset 0 to 2 px. Different size means a real shift of tens of pixels. All 18 stitched
  pairs from Oct-Nov differ in size. INFERRED cause: each channel stitched and exported separately in the current workflow
  while the July set was exported together; there is no metadata to prove it.
- **The offset cannot be computed from the size difference.** B3: size (-5,-29) gives (31,4). F2: size (-56,-108) gives
  (41,41). P9 D3: size (-19,+2) gives (3,8).
- **Magnitudes.** Median |dx| 38.5 px, |dy| 24 px; max (63,150) on the refused D1. At 0.566 um/px (INFERRED for these
  files) that is about 22 and 14 um, about one nucleus. Visual proof: `SCR\preview\align_E11_B1_Actin_vs_Hoechst.png`
  (left zero offset, right measured) and `align_E11_B2_P21DIC_vs_Hoechst.png`, `align_P4_A1.png`.
- **Agreement with the app.** 11 of 11 saved manifest offsets reproduced exactly. That is the same algorithm, so it shows
  reproducibility and not independence. The independent check is the phase correlation: within 13 px of the consensus on 15
  of 18 stitched pairs, worst (21,18) on P4 C2. So downsampled phase correlation alone is coarse (one step is 4 px, and
  cross-modality whitening is noisy). The tile method reaches 0.3 to 4.5 px.
- **Scale term.** Per-tile trend fits mostly within noise. Best-constrained (dx per 10k px of x): B1 -4.4 +/- 1.2, B2 -2.7 +/- 1.2,
  A1 40x -8.4 +/- 3.5. All slightly negative, so a real scale of 0.03-0.08% is possible: about 3 to 10 px end to end on an 11k
  frame, half that at the edges if centred. Noisier wells show larger, unreliable values (P9 D3 -35 +/- 10 on 12 tiles). Tile
  residual RMS is 1-5 px. Pure translation is adequate for a figure, with that caveat: at deep zoom the error could reach a
  few px near the frame edge.
- **Colours among themselves.** LaminB1 Blue/Green/Red are mutually registered: (0,0), (0,1), (0,1), PSR 92, 31, 31. Their
  shared (2,-2) against BF is a BF-to-FL shift, not per-colour.
- **FL at a different resolution.** Shapes only, offsets not measured: `full scale export EdU 20x FL.tif` 9231x9610 vs
  `Full Scale Export.tif` 27672x28833 is a factor 2.998-3.000. Repo `...Blue FL Channel.tif` 10180x16686 vs `...Better Focus
  Channel.tif` 15268x25020 is a factor **1.4995-1.4998** (2/3). The memory note mentions only 1/3.

## 5. R==G and where the stain is (MEASURED, full pixel comparison)

| File | R==G exactly | Red or green signal? | B-R range |
|---|---|---|---|
| `Desktop\XY01\20x_XY01_{00001,00400,00800,01200,01647}_Overlay.tif` | True (5 of 5), and R==CH4 exactly, max diff 0 | none | min 0 on 00800 |
| `Desktop\A2_A4_A6_Overlay.tif` | True, 0 of 12.5 M differ | none | -1204 to 64671 |
| `Desktop\Overlay.tif` | True, 0 differ. R==`Bright Field.tif` on 99.985% | none | -993 to 63519 |
| `Desktop\XY01_stitched\20x_XY01_Overlay_fullres.tif` | True, 0 differ | none | -48 to 61850 |
| `Desktop\XY01_stitched\per_coverslip\20x_XY01_A2_Overlay.tif` | True, 0 differ | none | -48 to 59761 |
| **`Downloads\20260914113038.tif`** | **False, 2,469,955 of 2,941,785 differ, |R-G| max 21964** | **YES, all three** | -3718 to 44885 |

**Keyence blend (MEASURED, `s17_screen.py`), 5 raw tile triples:**

| Tile | add RMS | max RMS | BF only RMS | **screen RMS** | fraction within 1 count of screen |
|---|---|---|---|---|---|
| 00001 | 907.8 | 419.2 | 419.2 | **0.6** | 1.0 |
| 00400 | 1697.3 | 506.9 | 506.9 | **0.6** | 1.0 |
| 00800 | 2098.3 | 631.6 | 631.6 | **0.6** | 1.0 |
| 01200 | 1107.6 | 701.6 | 787.8 | **0.6** | 1.0 |
| 01647 | 739.2 | 350.7 | 382.3 | **0.6** | 1.0 |

- So the slope of (B-R) on FL depends on brightness: measured 0.414 at BF 30-45k, 0.241 at 45-52k, 0.190 at 52-60k.
- Inverse: FL = 65535*(1-(1-B/65535)/(1-R/65535)). Tile 00800: RMS 2.7 against CH1, while B-R gives RMS 2098.8.
- Stitched overlays are only close, because each export was stitched separately: Desktop triple B vs screen RMS 223 (add
  7183); A2_A4_A6 inverse-screen vs FL file corr 0.991, RMS 1931, vs B-R corr 0.848, RMS 4046.
- LaminB1 merge vs screen(BF, colour plane): RMS 260 (R), 261 (G), 216 (B); add 1885, 3861, 3609; BF only 1779, 3191, 4498.
  Red is uint8, scaled by 257 for this test. So the multi-colour merge also follows screen, not exactly.
- The older note `reference_keyence_overlay_tif_structure.md` says "B-R recovers the fluorescence channel exactly". That is
  **wrong**. Its observation that B-R goes slightly negative is also only true of stitched overlays: raw tile 00800 has min 0.

**"Empty" planes are not always empty.** RGB-blue files sampled over 150 random tiles (`s17`):
all 15 E:\Keyence, B1, B2, `Hoechst.tif`, HDF7_2B, Live_Dead 2C and 2D, EdU FL, `Well A1 Hoechst 40x.tif` have R and G all 0
in the sample. **Exceptions:** `Desktop\HDF7_2C_26_Hoechst.tif` sampled R max 55837, G max 64859. Repo `10x Full PDMS Culture
Array Attempt 2 Better Focus Blue FL Channel.tif` full read: R!=G on 5,578 pixels, G saturated on 548, R on 5.
`LaminB1_Red.tif`: G max 8, B max 9. `Training Stitched Dapi`: R and G max 8. A max-collapse would pull these hot pixels in
(same point as RESEARCH_NOTEBOOK.md:18619-18644, where the app chose plane selection). Sampling cannot prove the zero-G claim
for the others: it is a sample, except where a full read is cited.

## 6. FL dynamic range: thresholded versus raw-floor (MEASURED, `s19`)

| File | exact 0 | sat at 65535 | sat as share of non-zero | min non-zero | p50 |
|---|---|---|---|---|---|
| E: B1 Hoechst | 98.87% | 0.67% | **59.4%** | 1 | 0 |
| E: B2 Hoechst | 98.93% | 0.69% | **63.9%** | 1 | 0 |
| P4 A1 Hoechst | 98.68% | 0.19% | 14.5% | 1 | 0 |
| P9 A2 Hoechst | **99.60%** | 0.08% | 18.9% | 1 | 0 (and p99 = 0) |
| LaminB1 Blue | 18.84% | 2.64% | 3.2% | 1 | 16868 |
| Desktop `Well A1 Hoechst 40x` | 1.05% | 0.06% | 0.1% | 5 | 1443 |
| Desktop `Hoechst.tif` | 0.08% | 0.02% | 0.0% | 3338 | 11536 |
| LaminB1 Green | 0.40% | 0.11% | 0.1% | 3244 | 13755 |

All 15 E:\Keyence Hoechst sampled non-zero fraction 0.09-1.4%; the Jul-Oct ones 93-99%. Reading: the current exports have a
black level burned in at export, and values start continuously from 1 (min non-zero 1, histogram gaps tiny), so it is a
subtraction, not a mask. INFERRED: the user or the software changed an export or display setting by October. The `.ktf` of
the Oct-1 well records LUT `OperationType=Off`, `BlackBalance=0`, and that export shows a normal floor; the E: files have no
`.ktf` to read. **Consequence: E: Hoechst intensities are not quantitative and nuclei look like solid ovals**
(`preview\crop_actin.png`, right).

The transmitted images have their own trap: 0.6-1.2% exact zeros (stitch padding, with a huge gap to the first real value,
e.g. 7206), and 6.6-21.5% saturated outside the well. Min/max and low percentile are dominated by those.

The memory note `project_fl_display_window_saturates_sparse_stains.md` records the same family of problem in the app's
2nd/98th percentile display window.

## 7. Pixel size: what is real

| Source | Value | Self-check | Status |
|---|---|---|---|
| `Well A1 Hoechst 40x.ktf` XML | Calibration 566.1627 nm/px, 40x 0.60 Ph2, 3x3 binning, 910 patches | stage 6530.686 um / 11535 px = 0.56616; 6567.488 / 11600 = 0.56616; also 3 x 0.18872 | MEASURED |
| `20260915183632.ktf` XML | 404.806 nm/px, 10x, no binning, **DigitalZoom 200**, 742 patches, ShutterOff | 7291.798/18014 and 20240.316/50000 = 0.4048. Same dimensions as `3 Wells 10x.tif` (INFERRED pairing). Does not match the 0.93 quoted in image_scale.py:51 for the wells slide; not reconciled | MEASURED, unresolved |
| XY01 tile XML | 1132.325 nm/px, 20x 0.45 Ph1, 3x3 | matches restitch description | MEASURED |
| `A2_A4_A6_*.tif` XML | 5110.936 nm/px; `OriginalImageSize` 27583x9248, `SavingImageSize` 6111x2049 | | MEASURED |
| `48bit_BF.tif` XML | 7709.866 nm/px, 4x, orig 18098x11553, saved 4430x2828, `Observation=Relief` | | MEASURED |
| BioTek XML | 13302/19063 = 0.698 stitched; 695/1992 = 0.349 tile | image_scale.py:37-42 reads it | MEASURED |
| WITec sidecar | 982.35 um / 4019 px = 0.2444 | | READ |
| Tiled BigTIFF "KEYENCE Microscope" | nothing; XRes = YRes = 72 per inch, no description, no EXIF. Tag list contains only structural tags | | MEASURED, all 40 E: files and others |
| Manual PNG, slide PNGs | only burned-in bar; pHYs 96 dpi placeholder | | MEASURED |

Contradictions with older notes: `reference_keyence_overlay_tif_structure.md` says `.ktf` has no readable metadata (only its
header was checked; the XML is in the tail, including Calibration). `image_scale.py:473` says real well slides carry "no .ktf
sidecar" and no scale.

Lead for the open memory note `keyence-pixel-size-unconfirmed.md`: the Oct-1 40x well at 3x3 binning is 0.566 um/px with
near-identical pixel dimensions and a 6 mm well, which agrees within 4% with the 0.586-0.59 from WITec registration, and not
with 0.346. **INFERRED only**: no `.ktf` exists for the E: lyophilized files, and only the user can confirm. The `.ktf`
sidecar is the thing to ask for.

## 8. Finished pictures the user made or exported

| Picture | What it shows | Colours and order | Labels |
|---|---|---|---|
| **Committee Meeting 2026 slide 4** (`Downloads\Committee Meeting 2026.pptx`, `.pdf`; rendered `preview\committee-04.png`, panels `preview\slide4_media.png`) | 2 rows (Lamin B1, Actin) x 4 columns. Single-channel panels, then merge. pHDFs. Merged contains no BF. | Columns **Nuclei (red), Cytoplasm (azure blue), IF Marker (green), Merged**. At bright pixels: red ~(245,0,0), blue ~(0,97,255), green ~(0,190,41). Merge is per-plane MAX: RMS 0.61 and 1.20 vs add 15.0 and 4.6, screen 8.9 and 3.0 (`s20_last.py`) | Column titles on top, row titles at left, white scale bar "300 um" bottom right of EVERY panel. 771x771 PNG |
| `figure_panel*.png` (12, Apr 2026, Downloads) | sfGFP experiment grid from the user's own `C:\Users\herbe\figure-panel-app` | Blue + green merged, 2 colours | Column headers (Positive Control, 2xKt-sfGFP...), rotated row labels (NIH 4T1, HuH7), white well-ID boxes top left (A2, A11) |
| `...\Co-area Region_1 20x\` and `40x\` PNGs (repo, May 2026) | BF, Hoechst, `Hoechst & BF ... bad align` | Gray; azure blue; gray + azure blue | White bar "200 um" bottom right, with and without bar variants, 771x771 |
| `Desktop\Sample A 20X Tiles_stitched\overview_overlay.png` | Whole coverslip | Gray + blue, R==G | none |
| `Desktop\Cell Well PDMS Count & Size Data\overlay_regions.png`, `overlay_whole_slide.png`, `fig_*.png` | App or analysis outputs. 3 rows of BF, fluorescence, overlay | Gray, gray, gray + blue | Region caption, cell-outlines in green on `fig_wells_*` |
| `Downloads\full_overlay.png` | App output: slide with detected wells numbered 1-18 | Gray + red circles + yellow numbers | |
| `E:\11_2_26 Date\Raman_Figures\Fig1_overview_zoom.png`, `Zoom_Figure_Tool\examples\P5_wells_A2_B2_C2_example.png` | The zoom figures from this session | Gray + coloured boxes | Scale bar on the deepest panel |

Contact sheets of embedded media I actually viewed: Biomarkers poster, Raman Flow Cytometer deck and ON-Switch deck hold no
fluorescence micrographs (photos, diagrams, bar plots). `Committee Meeting Slides April 13th 2026.pptx` image19 is another blue +
green sfGFP grid with a scale bar. `Raman section Thioflavin S staining.pptx` holds 9 gray single-stain mouse-brain section images,
2122-2130 x ~1460. Sheets for `Lee Lab Meeting #5`, `Raman_Analysis_LabMeeting` and `Herbert - Shaoyi Emails` were not viewed (the
first is Western blots by its slide text). PDF `Raman Prior to IF P4 and P9 Analysis REPORT.pdf` was text-searched only: Hoechst
is discussed; figures not viewed.

Slide 5 says, quoting the user: "Each channel is about 500 MB and is exported as an uncompressed TIFF file" and "Each well is
imaged across 2 channels before Raman and 3 channels after Raman", total "~2.5 GB/well". Slide 2: planned markers gamma-H2AX,
Lamin B1, p21. Slide 4 says "still in the process of getting p21 to work reliably". So P21 fluorescence absence is real and
expected. Actin IF was imaged, per slide 4, but its source TIFF is not in the surveyed folders.

**Is there any true multi-stain file with two or more fluorescent colours?** YES:
`C:\Users\herbe\Downloads\LaminB1_Blue.tif`, `LaminB1_Green.tif`, `LaminB1_Red.tif` (three files, one colour each),
`Downloads\20260914113038.tif` (one merged file with all three plus BF), and the 8-bit slide-4 PNGs inside the PPTX. There is
**no** source TIFF for the Actin row, and **no** other multi-colour TIFF. `(1)` copies of the LaminB1 files are byte-identical
(MEASURED). LaminB1 stain identities per colour are not recorded in the files; slide 4's column assignment (Nuclei red,
Cytoplasm blue, IF green) probably applies, INFERRED and not the same frame.

## 9. Saved experiments (`s02`-`s04`, `s21`, `bundle_manifests.json`, `bundle_paths.csv`, `rexp_paths.csv`)

42 entries in sessions: 15 `.rexp` folders, loose zips, gifs, `Old Save Sessions`. 107 zips read (central directory and
`manifest.json` only, opened read-only). None of the 123 TIFF members is green or red: only `bright_field.tif` (68),
`fluorescence.tif` (36), `fluorescence_blue.tif` (19). Stain names in manifests: blank 58, Live/Dead 12, Hoechst 12,
SA-B-Gal 3, "Live & Dead" 3, "Live&Dead" 1, plus "Hoechst " with a trailing space. **Mostly blank.**

Recorded absolute paths are rare: 149 image-like strings in `.rexp` JSON, 135 are relative QC sidecars. Manifests store only the
file name, sha256, `stored_as`, `shape`, `offset`, `rot`, `name`, `slot`, `mode`, `collapse`, and for cut wells `crop_origin`,
`slide_region_wells`, `slide_cut.capture`, `shared.path`.

**Paths that no longer exist** (4 strings, 2 files, in `Doxo Aquisition Test Attempt 2 9_22_26.rexp` and
`Doxo Experiment 9_22_26.rexp`): `E:/Experiments & Raw Data/Keyence Images/9_20_26 Date/First Pass Full PDMS Slide/10x Full PDMS
Culture Array Attempt 2 Better Focus Blue FL Channel.tif` and `...Attempt 3 Better Focus Channel.tif`. Copies survive at
`data\slide_wells_real\culture_array_9_20\` and in each `captures\`. `E:\Experiments & Raw Data` does not exist today, including
the path cited in an old note (`...\Dox Sens Induction Exp\Keyance Images\Well A1 7_24_26\A1_Overlay.tif`). Other recorded absolute
paths exist: `Downloads\Well B5 BF 40xNA0.60.tif`, `Downloads\Well A5 40x NA_0.60 BF.tif`, `Desktop\Well A1 *40x.tif`.

Of 85 distinct recorded file names, 46 are found in the surveyed folders and 39 are not. 24 of the 39 are `tmp*.tif` scratch
names. The rest, e.g. `Antimycin pHDFs 8_32_26.tif`, `2nd 20x edu BF Full Scale Export.tif`, `4x_EdU.tif`, `A1_BF.tif`, `Fully
Stitched BF 10x10 coverslip.tif`, may survive only inside the bundle (each bundle with a `stored_as` holds the bytes). No other
image folders were revealed by the experiments.

Stored TIFFs are the ORIGINAL exports (MEASURED by opening members in place, read-only): `Well A1 40x...\A1.zip` holds
`fluorescence_blue.tif` 11600x11535x3 uncompressed tiled, and `bright_field.tif` 11544x11490; manifest says FL shape
[11544,11490], `offset` [-41,-40], `readout_flatfield.size_fit` "canvas". So canvas placement plus offset is re-applied on load,
and a saved well is a full-resolution source that needs no original file on disk.

## 10. Older files and notes that are stale or wrong

- `reference_keyence_overlay_tif_structure.md`: B-R "exactly" is wrong (section 5); `.ktf` metadata claim is wrong (section 7);
  the file path no longer exists.
- `project_pixel_size_is_a_default.md`: "What Herb's data actually is: BioTek Cytation 7, NOT Keyence" is stale; all current data
  is Keyence. Corrected to some extent in `project_keyence_image_downsampled.md`.
- `RESEARCH_NOTEBOOK.md:18566`: `20260914113038.tif` called the bright field; it is a merge.
- `project_keyence_fl_export_mismatch.md`: says the Keyence full-scale FL is 1/3 with G scan-line artifact. Sampled G all zero and
  full read of `full scale export EdU 20x FL.tif` shows R and G max 0 on that file; the G-artifact claim must refer to other files.
  A 2/3 case also exists.
- My earlier stated observation "one stain stored as RGB with only blue filled" holds, but not universally (section 5).
- Prior art `C:\Users\herbe\figure-panel-app\src\App.jsx`: lines 215-219 `extractWell` regex `[A-P]\d{1,2}` returns **"P5", "P4",
  "P9", "P10"** on the current names, i.e. the passage, not the well (MEASURED, `s22_misc.py`). Lines 223-235 `detectChannel`
  maps hoechst to blue, dic to gray, and has no actin, p21 or lamin rule. Lines 251-268 merge is additive with per-channel gains
  and no offset. Useful as a UI reference, unsafe as a parser.

## 11. Test images for the future tab

Smallest real example of each layout. Paths are exact.

| Layout | Example | Size | Why it matters |
|---|---|---|---|
| Gray uint16, uncompressed, tiled BigTIFF | `C:\Users\herbe\Downloads\LaminB1_BF.tif` | 6.3 MB | The common BF layout, small |
| RGB uint16, only B | `C:\Users\herbe\Downloads\LaminB1_Blue.tif` | 18.9 MB | Plane selection |
| RGB uint16, only G | `C:\Users\herbe\Downloads\LaminB1_Green.tif` | 18.9 MB | Not blue |
| RGB **uint8**, mainly R with stray G and B, one 4096 tile | `C:\Users\herbe\Downloads\LaminB1_Red.tif` | 50.3 MB | Mixed bit depth in one set, dim (max 131), tile larger than image |
| Merged RGB uint16, R!=G!=B | `C:\Users\herbe\Downloads\20260914113038.tif` | 18.9 MB | Must not be treated as R==G |
| Tile trio, LZW + thumbnail page | `C:\Users\herbe\OneDrive\Desktop\XY01\20x_XY01_00800_CH4.tif`, `_CH1.tif`, `_Overlay.tif` | 0.8, 0.8, 2 MB | Page 1 trap; blend ground truth; real pixel size |
| Stitched LZW trio + MakerNote, saved downsampled | `C:\Users\herbe\OneDrive\Desktop\A2_A4_A6_BF.tif`, `_FL.tif`, `_Overlay.tif` | 27, 31, 75 MB | Original vs saving size |
| RGB with R==G==B gray | `C:\Users\herbe\OneDrive\Desktop\48bit_BF.tif` | 69 MB | RGB that is really gray |
| Merged R==G, Deflate strips | `C:\Users\herbe\OneDrive\Desktop\XY01_stitched\per_coverslip\20x_XY01_A2_Overlay.tif` | 390 MB | Compressed |
| Merged R==G, uncompressed tiled | `C:\Users\herbe\OneDrive\Desktop\Overlay.tif` | 1.15 GB | Same-canvas triple with `Bright Field.tif`, `Hoechst.tif` |
| RGB uint8 gray, one strip, classic TIFF | `C:\Users\herbe\OneDrive\Desktop\Training Stitched BF Sample A.tif` | 220 MB | One strip means reading it whole |
| Gray uint16, BioTek with XML pixel size | `C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\Single Cell Area Scan 5_26_26\Fluorescence Counter Images\260526_081658_IMM Session\260526_092802_A1 20X PL FL (2)\A1_-1_1_1_Bright Field_001.tif` | 7.9 MB | Scale read from file |
| Float32 gray | `C:\Users\herbe\OneDrive\Desktop\Sample A 20X Tiles_stitched\overview_DAPI.tif` | 135 MB | Non-integer dtype |
| Different-canvas pair, smallest | `E:\Keyence Images\Passage 4 pHDFs\Well F1\P4_10_16_26_F1_DIC.tif`, `..._F1_Hoechst.tif` | 151, 453 MB | Auto-align REFUSES this one: the failure path |
| Different-canvas pair, clean | `E:\11_2_26 Date\P5_10_27_26_B2_P21_PC_DIC.tif`, `..._P21_PC_Hoechst.tif` | 265, 761 MB | Largest clean shift (51,49), 28/28 |
| Name misleads | `E:\11_2_26 Date\P5_10_27_26_B1_Actin_Positive_Control.tif` | 254 MB | Named actin, is transmitted light |
| FL bigger than BF | `C:\Users\herbe\OneDrive\Desktop\Well A1 Bright Field 40x.tif`, `Well A1 Hoechst 40x.tif` | 277, 832 MB | Negative offset (-41,-40), `.ktf` calibration, raw floor |
| 3.3% canvas difference | `E:\Keyence Images\Passage 4 pHDFs\Well D1\` pair | 189, 566 MB | Past `CANVAS_TOL` 2% (fl_channels.py:90-95) |
| Sparse thresholded FL | `E:\Keyence Images\Passage 9 pHDFs\Well A2\P9_10_16_26_A2_Hoechst.tif` | 694 MB | p99 = 0, auto-contrast collapses |
| Hot pixels in "empty" plane | `C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\data\slide_wells_real\culture_array_9_20\10x Full PDMS Culture Array Attempt 2 Better Focus Blue FL Channel.tif` | 1.04 GB | G saturates at 548 px; also 2/3 scale of its BF |
| FL at 1/3 scale | `C:\Users\herbe\OneDrive\Desktop\full scale export EdU 20x FL.tif` with `Full Scale Export.tif` | 568 MB, 1.64 GB | Resolution factor |
| Size stress, gray | `C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\data\slide_wells_real\Full Slide All Wells 10x.tif` | 2.5 GB, 24933x50000 | Long axis |
| Size stress, compressed | `C:\Users\herbe\OneDrive\Desktop\Sample A 20X Tiles_stitched\stitched_DAPI.ome.tif` | 5.6 GB, 62577x64308 | OME, Deflate, tile 1024 |
| WITec colour PNG + sidecar | `E:\11_2_26 Date\01 P5_10_27_26_C2_5x_lyophilized.png` + `.txt` | 0.8 MB | 8-bit colour, scale in sidecar |
| Burned-in scale bar PNG | `C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\Single Cell Area Scan 5_26_26\Fluorescence Counter Images\Manual Export With Some Scale Bars\Fluorescence to Raman 5_26_26\Co-area Region_1 20x\BF 20x with scale.png` | small | Should not be treated as data |
| Saved experiment well | `...\data\targeting\sessions\Well A1 40x 10_16_26.rexp\wells\A1.zip` (READ ONLY) | 1.1 GB | Raw TIFFs + offset inside zip |
| Must-not-crash, other project | `C:\Users\herbe\Downloads\Test of tiff export from scanscope software.tif`; `C:\Users\herbe\OneDrive\Desktop\Claude Projects\Aim Scope Images Quality Project\288419.tif` | 3 MB; 232 MB | No tags; 19 pages, Z stack |

Real read timings in this venv (tifffile, full plane read plus my stats): 761 MB uncompressed from E: 3.5-8.6 s; 277 MB 0.5-3.4 s;
1.5 GB Deflate-decoded Overlay 8 s; 1.15 GB uncompressed 6.7 s. LZW and Deflate decode fine here.

## 12. What I could not or did not check

- Pixel size, objective, binning of the E: files: nothing in them, and no `.ktf` beside them. Inferred from one sibling well only.
- Instrument for E: files rests on the Software tag and slide 5.
- Slide-4 panel origin: 771x771 and scale bar arithmetic suggest BioTek Gen5 at 10x; the PNGs have no provenance. Whether the
  Actin source still exists anywhere is unknown. `Z:\` and `C:\Code\Raman Analysis Archive` not surveyed.
- Offsets not measured on 1/3 and 2/3-scale FL pairs, on `Stitched EdU 4x`, or on HDF7_2C.
- Only pairs were measured. A real 3 or 5 channel stitched well does not exist yet to test.
- KTL2 image data not decoded. Pixel stats were not run on every one of the 11,804 TIFFs: 154 had metadata read (tile folders
  sampled by pattern), about 40 had full pixel stats, and 24 more had 150-tile plane samples.
- Pre- and post-Raman pairs are not on disk, so any shift or rotation from re-mounting between them is unknown. Slide 5 means this
  will exist.
- Figures inside `Raman Prior to IF P4 and P9 Analysis REPORT.pdf` not viewed.
- The repo shows uncommitted changes (`.github/workflows/ci.yml`, `RESEARCH_NOTEBOOK.md`, `src/conftest.py`, `src/test_ci_fast_exit.py`).
  None are from this survey (`git --no-optional-locks status`). The user's app appears to be running (a python process since
  11/2 4:00 PM); nothing touched it.

## 13. Scripts and outputs in SCR

`s01_inventory.py`, `s02_rexp_paths.py`, `s03_bundle_paths.py`, `s04_manifests.py`, `s07_scan_all.py`, `s08_detail.py`, `s09_ktf.py`,
`s10_stats_previews.py`, `s11_crops.py`, `s12_offsets.py`, `s13_exports.py`, `s14_pptx.py`, `s15_slide4.py`, `s16_compose.py`,
`s17_screen.py`, `s19_final_checks.py`, `s20_last.py`, `s21_coverage.py`, `s22_misc.py`. Data: `inventory.csv`, `tiff_meta.json`,
`offsets_all.json`, `stats_*.json`, `bundle_manifests.json`, `bundle_paths.csv`, `bundle_members.csv`, `rexp_paths.csv`,
`pptx_scan.txt`, `exports.json`. Previews: `preview\`, downsampled arrays: `ds\`.
