"""sharpness.py — once settled, does each panel show real pixels at this scale? (design section 9.2, Zoom sharpness)

:func:`check` looks at a panel that has gone idle, with three questions a quality word alone would not answer:

* **What it is drawn from.** ``panel_quality`` must not read waiting or none. ``overview`` is the tool's own rule for a panel with far more file
  pixels than screen pixels under it (contract: ``crop.w / outW >= 2f``, "typically panel 1", which stays on the overview on screen and never in an export). So it
  passes, is counted apart from ``exact``, and says how soft it reads.
* **Device pixels.** The grab, the frame and each panel's buffer are held to the scale, and the grab has to hold the buffer itself pixel for pixel
  wherever nothing is drawn over it. A buffer in CSS pixels, stretched at the blit, cannot pass this.
* **High-frequency energy against the reference.** A panel's mean squared Laplacian, on the pixels nothing overdraws, against a picture made by no
  code of the app's. An exact panel soft for any reason reads low, whatever its word says. An overview is softer by what it is, and is held only to a floor:
  on the real P5 B1 its three panels read 0.34 to 0.46 of the reference at scale 1 and 0.50 to 0.61 at 1.5, while every exact panel read 1.0. What a panel
  enlarges has no reference and is not compared.

Hidden windows present nothing, so this stops at the raster: it says what was put in the buffer, and how sharp it looks on a real screen is Herb's. No
Qt at import.
"""
from __future__ import annotations

import json
import os

import numpy as np
from PIL import Image, ImageDraw

_BAD_QUALITY = {"waiting": "Waiting For Its Pixels", "none": "Has No Pixels Yet"}
_ENERGY_WITHIN = 0.2           # Of the reference's, for an exact panel. Measured on the real P5 B1 at both scales and on noise: a clean one reads 1.0, and a soft one 0.01.
_OVERVIEW_FLOOR = 0.2          # The same, for an overview. A starting value under the 0.34 measured: below it, a panel is showing little of what is there.
_MOST_OVERDRAWN = 0.5          # Of a panel: boxes, labels and a selection are thin, so past this it is not the buffer on screen.
_CROP = 200                    # The side of a window on zoom_crops.png, in device pixels.
_CROPS_ACROSS = 6


def device_problems(*, canvas, dpr, grab, frame, figure) -> list:
    """What is wrong with these sizes, ``(w, h)``, in words: the grab against the canvas at this scale, and the frame against its layout."""
    problems = []
    wanted = tuple(int(np.ceil(side * dpr)) for side in canvas)
    if tuple(grab) != wanted:
        problems.append(f"The Grab Is {tuple(grab)}, And {tuple(canvas)} At Scale {dpr} Is {wanted} Device Pixels")
    if tuple(frame) != tuple(figure):
        problems.append(f"The Frame Is {tuple(frame)}, And The Layout's Figure Is {tuple(figure)}")
    return problems


def energy(rgb, mask) -> float:
    """The mean squared Laplacian of ``rgb``'s brightness over ``mask``, leaving out what touches its edge."""
    gray = rgb.astype(np.float64).mean(axis=2)
    laplacian = 4 * gray[1:-1, 1:-1] - gray[:-2, 1:-1] - gray[2:, 1:-1] - gray[1:-1, :-2] - gray[1:-1, 2:]
    kept = mask[1:-1, 1:-1] & mask[:-2, 1:-1] & mask[2:, 1:-1] & mask[1:-1, :-2] & mask[1:-1, 2:]
    return float(np.mean(laplacian[kept] ** 2)) if kept.any() else 0.0


def _grab(canvas) -> np.ndarray:
    image = canvas.grab().toImage()
    image = image.convertToFormat(image.Format.Format_RGB888)
    h, w = image.height(), image.width()
    pixels = np.frombuffer(image.constBits(), np.uint8, h * image.bytesPerLine()).reshape(h, image.bytesPerLine())
    return pixels[:, :w * 3].reshape(h, w, 3).copy()


def _write_crops(path, shown):
    """``(on screen, reference)``, a tile of each per panel, 1:1 from its middle."""
    across = _CROPS_ACROSS * 2
    rows = (len(shown) + _CROPS_ACROSS - 1) // _CROPS_ACROSS
    sheet = Image.new("RGB", (across * (_CROP + 4), rows * (_CROP + 20) + 4), "white")
    draw = ImageDraw.Draw(sheet)
    for i, (words, drawn, reference) in enumerate(shown):
        x, y = (i % _CROPS_ACROSS) * 2 * (_CROP + 4), (i // _CROPS_ACROSS) * (_CROP + 20)
        draw.text((x + 2, y + 2), words, fill="black")
        for k, picture in enumerate((drawn, reference)):
            if picture is not None:
                h, w = picture.shape[:2]
                top, left = max(0, (h - _CROP) // 2), max(0, (w - _CROP) // 2)
                sheet.paste(Image.fromarray(picture[top:top + _CROP, left:left + _CROP]), (x + k * (_CROP + 4), y + 18))
    sheet.save(path)


def check(panel, reference, out_dir=None) -> dict:
    """``{ok, dpr, grab, frame, exact, overview, compared, rows, problems}`` of a panel gone idle. ``reference(p)`` is the ``uint8`` RGB picture of a record of
    ``panel._layout.panels``, at its size, or ``None`` for one it has nothing to offer on. A row has ``well``, ``view``, ``level``, ``quality``, ``size``,
    ``buffer``, ``on_buffer``, the share of its pixels the grab shows as they are in its buffer, ``energy``, ``energy_reference`` and ``ratio``. With
    ``out_dir``, writes ``zoom_crops.png`` to read, each panel on screen beside its reference, and ``sharpness.json``."""
    from qtpy.QtWidgets import QApplication
    canvas = panel.canvas
    canvas.repaint()
    QApplication.processEvents()
    grabbed = _grab(canvas)
    dpr = canvas.devicePixelRatioF()
    layout = panel._layout
    frame = (canvas._frame.width(), canvas._frame.height())
    problems = device_problems(canvas=(canvas.width(), canvas.height()), dpr=dpr, grab=grabbed.shape[1::-1], frame=frame, figure=layout.figure)
    quality = {(row["well"], row["view"], row["level"]): row["quality"] for row in panel.panel_quality()}
    origin = canvas.figure_origin()
    rows, shown = [], []
    for p in layout.panels:
        if p["blank"]:
            continue
        slot = (p["well"], p["view"], p["level"])
        img = p["img"]
        name = f"{p['view']} Level {p['level']}"
        word = quality[slot]
        if word in _BAD_QUALITY:
            problems.append(f"{name} {_BAD_QUALITY[word]} After Idle")
        row = {"well": p["well"], "view": str(p["view"]), "level": p["level"], "quality": word, "size": (img["w"], img["h"]), "buffer": None, "on_buffer": None,
               "energy": None, "energy_reference": None, "ratio": None}
        rows.append(row)
        held = panel.pixels._held.get(slot)
        if held is None or held[1].shape != (img["h"], img["w"]):
            row["buffer"] = None if held is None else held[1].shape[::-1]
            problems.append(f"{name}'s Buffer Is {row['buffer']}, Not In Device Pixels: Its Panel Is {row['size']}")
            continue
        row["buffer"] = held[1].shape[::-1]
        x, y = img["x"] + origin[0], img["y"] + origin[1]
        drawn = grabbed[y:y + img["h"], x:x + img["w"]]
        same = (drawn == held[0][..., [2, 1, 0]]).all(axis=2)
        row["on_buffer"] = round(float(same.mean()), 4)
        if same.mean() < _MOST_OVERDRAWN:
            problems.append(f"{name}: Only {same.mean():.1%} Of The Grab Is Its Buffer, Not Blitted In Device Pixels")
        want = reference(p)
        shown.append((f"{name}, {word}", drawn, want))
        if want is None:
            continue
        row["energy"], row["energy_reference"] = energy(drawn, same), energy(want, same)
        row["ratio"] = round(row["energy"] / row["energy_reference"], 4) if row["energy_reference"] else None
        if row["ratio"] is not None and (row["ratio"] < _OVERVIEW_FLOOR if word == "overview" else abs(row["ratio"] - 1) > _ENERGY_WITHIN):
            problems.append(f"{name}, {word}: High-Frequency Energy Is {row['ratio']} Of The Reference's")
    words = [row["quality"] for row in rows]
    found = {"ok": not problems and bool(rows), "dpr": dpr, "grab": grabbed.shape[1::-1], "frame": frame, "exact": words.count("exact"),
             "overview": words.count("overview"), "compared": sum(row["ratio"] is not None for row in rows), "rows": rows, "problems": problems}
    if out_dir is not None:
        os.makedirs(out_dir, exist_ok=True)
        _write_crops(os.path.join(out_dir, "zoom_crops.png"), shown)
        with open(os.path.join(out_dir, "sharpness.json"), "w", encoding="ascii") as fh:
            json.dump(found, fh, indent=1)
    return found
