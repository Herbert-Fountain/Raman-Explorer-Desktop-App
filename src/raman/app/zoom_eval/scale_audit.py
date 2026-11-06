"""scale_audit.py — can a bar appear with no basis, and can a typed number reach a well? (design section 9.2, Scale and leak audit)

A row per source of a pixel size: what state it gets, whether a bar is drawn, how long, how long its number says it should be, and
whether the legend and the record name where it came from. Whether a bar was drawn is read from what an export wrote, by comparing
it with the same figure with the bar switched off on every panel (:func:`without_a_bar`), and never from what the model believes. That
baseline holds no bar on any row, so a row with no source is not compared with itself. A mark drawn past that switch would be on both
sides and is not seen here. Each figure here is one gray well, so a bar has no outline around it and its longest run of changed pixels
is its length, which is held to :func:`_expected_px`, worked out from the number alone: the record's length comes from the drawing
list that drew the pixels, so the two cannot disagree, and a bar at the wrong length for its number needs a third reading.

What is not built yet says NOT RUN: **Measured** and **From File** come from saved wells, which arrive with Delivery 3. Until then
every well starts at None and only a typed value fills it, so this table is mostly the rows that must draw nothing.

:func:`leak_report` types a sentinel into a figure and looks for it in what a well's save, an experiment's index and the app's
state are made of, as its caller hands them in: the flow's step (``gui_flows._zoom_typed_scale_reaches_no_well``) has the app's own
state, a bundle's manifest and the experiment's index to give, and with nothing handed in the report has nothing to search and cannot
fail. Files here are small and written by this module, and the app itself is the flow's (``gui_flows.flow_zoom_figure``).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
from pathlib import Path

import numpy as np
import tifffile
from PIL import Image

from raman.app import zoom_export
from raman.imaging import zoom_sources
from raman.session import zoom_caption as zcap
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm
from raman.session import zoom_project as zp

NOT_RUN = "NOT RUN"
PASS = "PASS"
FAIL = "FAIL"
SENTINEL = 0.123456        # A value nothing else in the app would hold, typed so that it can be looked for.
_TYPED = 0.5
_H, _W = 320, 480
_PANEL_H = 160             # A small export, because a row is two of them and only the bar is being read.
_EXAMPLE_V1 = Path(zp.__file__).parent / "testdata" / "zoom_v1_example.json"


def _picture(seed) -> np.ndarray:
    return np.random.default_rng(seed).integers(1000, 30000, (_H, _W), dtype=np.uint16)


def _write(folder, name, seed, **tiff_options) -> Path:
    path = Path(folder) / name
    tifffile.imwrite(path, _picture(seed), photometric="minisblack", **tiff_options)
    return path


def _placed(path) -> zm.PlacedFile:
    with open(path, "rb") as fh:
        digest = hashlib.file_digest(fh, "sha256").hexdigest()
    return zm.PlacedFile.from_scan(zoom_sources.scan(os.fspath(path)), sha256=digest)


def _figure(paths) -> dict:
    """Each file a well of its own, as a gray file with nothing to align. Each a bar's room: a quarter of the crop at 0.5 um/px."""
    S = zm.new_figure()
    for path in paths:
        S = zm.place_group(S, zm.PlacedGroup((_placed(path),), {}))
    S["export"]["panelH"] = _PANEL_H
    return S


def without_a_bar(S) -> dict:
    """The same figure with its bar switched off on every panel, which ``zoom_geometry._scale_bar_visible_on`` honours."""
    S = zm._copy(S)
    S["style"]["scale"]["panels"] = []
    return S


def _exported(S, path) -> np.ndarray:
    zoom_export.export_figure(zoom_export.snapshot(S), path, "png")
    with Image.open(path) as picture:
        return np.array(picture.convert("RGB"))


def longest_run(without, with_it) -> int:
    """The longest straight row of pixels that differ between two pictures of one size: a bar's length, or 0 for no difference."""
    differ = np.any(np.asarray(without) != np.asarray(with_it), axis=2)
    best = 0
    for line in differ[np.flatnonzero(differ.any(axis=1))]:
        edges = np.flatnonzero(np.diff(np.concatenate(([0], line.astype(np.int8), [0]))))
        best = max(best, int((edges[1::2] - edges[::2]).max()))
    return best


def _bar_rows(S) -> list:
    layout = zm.figure_layout(S)
    return sorted({op["row"] for op in zg.figure_ops(zm.figure_state(S), layout) if op.get("role") == "scalebar"})


def _named_in_legend(legend, state) -> bool:
    return bool(state) and state != zm.SCALE_NONE and state in legend


def _expected_px(S) -> int:
    """How long the first well's bar should be, from its pixel size, the tool's nice length and the reduction of the row's last panel, where
    the style puts the bar, and nothing from the drawing list. The record's length comes from the same op that drew the pixels, so a bar at
    the wrong length for its number agrees with its own record, and only this can tell. 0 with no positive pixel size."""
    well = S["wells"][0]
    um_per_px = well["scale"]["um_per_px"]
    if not isinstance(um_per_px, (int, float)) or um_per_px <= 0:
        return 0
    p = [p for p in zm.panels(S) if p["well"] == well["id"]][-1]
    sc = S["style"]["scale"]
    typed = sc["mode"] == "manual" and isinstance(sc.get("lengthUm"), (int, float)) and sc["lengthUm"] > 0
    length_um = sc["lengthUm"] if typed else zg.nice_bar_length(0.25 * p["box"]["w"] * um_per_px)
    return max(1, math.floor(length_um / um_per_px * p["img"]["w"] / p["box"]["w"] + 0.5))


def _row(source, S, out, *, reason="") -> dict:
    """One row, read from the file that ``S`` exports, against the same figure with no bar on any panel."""
    scale = S["wells"][0]["scale"]
    png = Path(out) / f"scale_{source}.png"
    drawn = _exported(S, png)
    without = _exported(without_a_bar(S), Path(out) / f"scale_{source}_no_bar.png")
    bar_px = longest_run(without, drawn)
    legend = zcap.legend(S)
    bars = zcap.record(S)["bars"]
    record_px = int(bars[0]["bar"].split(" px")[0]) if bars else 0
    hows = sorted({well["scale"].get("how", "") for well in S["wells"]} - {""})
    return {"source": source, "state": scale["state"], "um_per_px": scale["um_per_px"], "how": ", ".join(hows),
            "bar_drawn": bar_px > 0, "bar_px": bar_px, "record_px": record_px, "expected_px": _expected_px(S), "bar_rows": _bar_rows(S),
            "source_in_legend": _named_in_legend(legend, scale["state"]), "source_in_metadata": bool(bars),
            "read_from": "exported pixels", "status": PASS, "reason": reason or scale.get("reason", "")}


def _old_project_row() -> dict:
    """The tool's own example, whose files are not here, so the bar is read from the drawing list, and the row says so."""
    S, _notes = zp.load_project(_EXAMPLE_V1)
    scale = S["wells"][0]["scale"]
    legend = zcap.legend(S)
    return {"source": "old_project", "state": scale["state"], "um_per_px": scale["um_per_px"], "how": scale.get("how", ""),
            "bar_drawn": bool(_bar_rows(S)), "bar_px": 0, "record_px": 0, "expected_px": 0, "bar_rows": _bar_rows(S),
            "source_in_legend": _named_in_legend(legend, scale["state"]), "source_in_metadata": bool(zcap.record(S)["bars"]),
            "read_from": "drawing list", "status": PASS, "reason": ""}


def _not_built(source) -> dict:
    return {"source": source, "state": "", "um_per_px": None, "how": "", "bar_drawn": False, "bar_px": 0, "record_px": 0, "expected_px": 0,
            "bar_rows": [], "source_in_legend": False, "source_in_metadata": False, "read_from": "", "status": NOT_RUN,
            "reason": "Saved Wells Arrive With Delivery 3"}


def _judge(row) -> None:
    """A row drawn from the pixels fails on a bar with no named source, or on one of another length than its number says. Its ``reason``
    then says which, in the words the matrix of seeded defects looks for."""
    if row["read_from"] != "exported pixels" or not row["bar_drawn"]:
        return
    if not row["source_in_legend"]:
        row["status"], row["reason"] = FAIL, f"A Bar With No Source, {row['bar_px']} px In The Pixels, State {row['state']}"
    elif row["bar_px"] != row["expected_px"]:
        row["status"], row["reason"] = FAIL, f"A Bar Of {row['bar_px']} px Where Its Number Says {row['expected_px']} px"


def matrix(out_dir) -> list:
    """A row per source: ``source``, ``state``, ``um_per_px``, ``how``, ``bar_drawn``, ``bar_px``, ``record_px``, ``expected_px``, ``bar_rows``,
    ``source_in_legend``, ``source_in_metadata``, ``read_from``, ``status`` and ``reason``. Writes ``scale_matrix.md``."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    plain = _write(out, "plain_well.tif", 1)
    second = _write(out, "second_well.tif", 2)
    objective = _write(out, "A1 20X PL FL Bright Field.tif", 3, description="Objective: 20x, Plan Fluor, NA 0.45", resolution=(8831.38, 8831.38))
    tagged = _write(out, "tagged.tif", 4, description="pixel_size_um=1.132325", resolution=(8831.38, 8831.38))
    one, two = _figure([plain]), _figure([plain, second])
    rows = [_row("none", one, out),
            _row("objective", _figure([objective]), out),
            _row("pixel_size_tag", _figure([tagged]), out),
            _row("typed", zm.set_typed_scale(one, "w1", _TYPED), out),
            _row("typed_blank", zm.set_typed_scale(zm.set_typed_scale(one, "w1", _TYPED), "w1", None), out),
            _row("typed_impossible", zm.set_typed_scale(one, "w1", -1), out),
            _row("typed_one_of_two", zm.set_typed_scale(two, "w1", _TYPED), out),
            _row("use_for_all_wells", zm.use_for_all_wells(zm.set_typed_scale(two, "w1", _TYPED), "w1"), out),
            _old_project_row(), _not_built("measured"), _not_built("from_file")]
    for row in rows:
        _judge(row)
    with open(out / "scale_matrix.md", "w", encoding="ascii") as fh:
        fh.write("| Source | State | um/px | How | Bar | Px Drawn | Px In Record | Px Its Number Says | Rows | In Legend | In Record | Read From | Status | Reason |\n")
        fh.write("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|\n")
        for row in rows:
            fh.write("| " + " | ".join(str(row[key]) for key in ("source", "state", "um_per_px", "how", "bar_drawn", "bar_px", "record_px", "expected_px",
                                                                  "bar_rows", "source_in_legend", "source_in_metadata", "read_from", "status", "reason")) + " |\n")
    return rows


def find_sentinel(value, sentinel=SENTINEL, where="") -> list:
    """Every place in a tree of dicts, lists and values that holds ``sentinel`` as a number or in a string, by its path."""
    if isinstance(value, dict):
        return [hit for key, item in value.items() for hit in find_sentinel(item, sentinel, f"{where}.{key}" if where else str(key))]
    if isinstance(value, (list, tuple)):
        return [hit for i, item in enumerate(value) for hit in find_sentinel(item, sentinel, f"{where}[{i}]")]
    if isinstance(value, float):
        return [where] if value == sentinel else []
    return [where] if isinstance(value, str) and f"{sentinel:g}" in value else []


def leak_report(out_dir, **elsewhere) -> dict:
    """A figure with :data:`SENTINEL` typed on it, and where it is found: in the figure, as it must be, and in ``elsewhere``, by
    name, which is what the app's state, a manifest or an index hands in. Writes ``leak_report.json``."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    S = zm.set_typed_scale(_figure([_write(out, "leak.tif", 5)]), "w1", SENTINEL)
    report = {"sentinel": SENTINEL, "sentinel_in_state": find_sentinel(S), "searched": sorted(elsewhere),
              "found_outside_the_figure": {name: found for name, value in elsewhere.items() if (found := find_sentinel(value))}}
    (out / "leak_report.json").write_text(json.dumps(report), encoding="ascii")
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    from raman.app.zoom_eval import rig
    rig.start_app(platform="offscreen", scale=1.0, run_dir=os.path.join(os.path.abspath(args.out), "run"))
    rows = matrix(args.out)
    for row in rows:
        print(f"{row['source']}: {row['state']} {row['um_per_px']} bar {row['bar_px']} px of {row['record_px']} on rows {row['bar_rows']} "
              f"legend {row['source_in_legend']} record {row['source_in_metadata']} {row['status']}", flush=True)
    return 1 if any(row["status"] == FAIL for row in rows) else 2 if any(row["status"] == NOT_RUN for row in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
