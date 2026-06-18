"""Throwaway: print dimensions/dtype of candidate registration images."""
from pathlib import Path
from PIL import Image
import numpy as np

ROOT = Path(r"C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\Single Cell Area Scan 5_26_26")

candidates = [
    "Bright Field of Mapped Huh7 Cells Image.png",
    "Fluorescence Counter Images/Manual Export With Some Scale Bars/Fluorescence to Raman 5_26_26/Co-area Region_1 20x/BF 20x without scale.png",
    "Fluorescence Counter Images/Manual Export With Some Scale Bars/Fluorescence to Raman 5_26_26/Co-area Region_1 20x/Hoechst 20x without scale EI.png",
    "Fluorescence Counter Images/Manual Export With Some Scale Bars/Fluorescence to Raman 5_26_26/Co-area Region_1 20x/Hoechst 20x with scale.png",
    "Fluorescence Counter Images/Manual Export With Some Scale Bars/Fluorescence to Raman 5_26_26/Co-area Region_1 40x/BF 40x without scale.png",
    "Fluorescence Counter Images/Manual Export With Some Scale Bars/Fluorescence to Raman 5_26_26/Co-area Region_1 40x/Hoechst 40x without scale.png",
    "Fluorescence Counter Images/260526_081658_IMM Session/260526_092800_A1 20X PL FL/A1_-1_1_1_Bright Field_001.tif",
    "Fluorescence Counter Images/260526_081658_IMM Session/260526_092800_A1 20X PL FL/A1_-1_2_1_DAPI_001.tif",
    "Fluorescence Counter Images/260526_081658_IMM Session/260526_092800_A1 40X PL FL/A1_-1_1_1_Bright Field_001.tif",
    "Fluorescence Counter Images/260526_081658_IMM Session/260526_092801_A1 40X PL FL (2)/A1_-1_1_1_DAPI_001.tif",
]

for rel in candidates:
    p = ROOT / rel
    if not p.exists():
        print(f"MISSING  {rel}")
        continue
    try:
        im = Image.open(p)
        a = np.asarray(im)
        print(f"{im.size[0]:>5} x {im.size[1]:<5} {im.mode:<6} "
              f"dtype={a.dtype}  min={a.min()}  max={a.max()}  "
              f"file={p.relative_to(ROOT)}")
    except Exception as e:
        print(f"ERR {rel}: {e}")
