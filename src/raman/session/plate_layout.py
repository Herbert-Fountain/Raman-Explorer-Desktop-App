"""plate_layout.py — the well grid an experiment is drawn and named on. Pure data: no Qt, no I/O.

Herb, 2026-10-21: each experiment has its own grid, for example "3 columns (number label) by 6 rows (letter
label)". Rows are always letters and columns always numbers, so a well id is one letter and one number
(``A1``, ``F3``, ``H12``), and the largest grid is 8 x 12, a 96-well plate (A1 to H12).

**A well id is never renamed.** It is written into the point lists sent to the WITec (``A3__c62_p0``), and the
returned spectra are routed back to their well by that tag (:mod:`raman.session.pointlist_results`). So a
grid only says which ids exist and where they are drawn. Changing it keeps every id as it was, and a change
that would leave out a well holding anything is refused (:func:`raman.session.experiment.change_layout`).

**4 x 6 is what absence means.** Every experiment written before grids existed was a 24-well plate, and its
``experiment.json`` has no ``plate`` key. So :func:`layout_from_dict` reads a missing key as 4 x 6, and
:func:`layout_to_dict` writes nothing for 4 x 6, which keeps those indexes byte for byte as they were. A NEW
experiment starts on :data:`NEW_EXPERIMENT_LAYOUT` instead (Herb, 2026-10-22), and that one is written.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

#: The largest grid. 8 rows keeps every row one letter (A to H), and 12 columns is a 96-well plate.
MAX_ROWS = 8
MAX_COLS = 12
ROW_LETTERS = "ABCDEFGH"

#: Any well id on the largest grid, whatever grid an experiment has: a letter A-H, then 1-12 with no
#: leading zero. Shared with the readers of returned spectra and of the Open picker, which meet a well id
#: with no experiment's grid to hand and must recognise every id an experiment could hold.
WELL_ID_PATTERN = r"[A-H](?:1[0-2]|[1-9])"
_WELL_ID_RE = re.compile(rf"^({WELL_ID_PATTERN})$")


@dataclass(frozen=True)
class PlateLayout:
    """``rows`` x ``cols`` wells, named row by row: A1, A2 … A<cols>, B1 …"""
    rows: int = 4
    cols: int = 6

    def __post_init__(self):
        for name, value, top in (("rows", self.rows, MAX_ROWS), ("cols", self.cols, MAX_COLS)):
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= top:
                raise ValueError(f"A plate has 1 to {MAX_ROWS} rows and 1 to {MAX_COLS} columns; "
                                 f"{name}={value!r} is not one of them.")

    @property
    def row_letters(self) -> str:
        return ROW_LETTERS[:self.rows]

    def well_ids(self) -> list[str]:
        """Every well id, row-major: the order a person reads the plate in."""
        return [f"{r}{c}" for r in self.row_letters for c in range(1, self.cols + 1)]

    def position(self, well_id) -> "tuple[int, int] | None":
        """``(row, col)``, both from 0, or None when ``well_id`` is not on this grid."""
        rc = parse_well_id(well_id)
        if rc is None or rc[0] >= self.rows or rc[1] >= self.cols:
            return None
        return rc

    def contains(self, well_id) -> bool:
        return self.position(well_id) is not None

    def last_well(self) -> str:
        return f"{self.row_letters[-1]}{self.cols}"

    def describe(self) -> str:
        """``6 rows (A–F) × 3 columns (1–3), 18 wells``."""
        letters = self.row_letters
        rows = f"{self.rows} row{'s' if self.rows != 1 else ''} ({letters[0]}"
        rows += f"–{letters[-1]})" if self.rows > 1 else ")"
        cols = f"{self.cols} column{'s' if self.cols != 1 else ''} (1"
        cols += f"–{self.cols})" if self.cols > 1 else ")"
        n = self.rows * self.cols
        return f"{rows} × {cols}, {n} well{'s' if n != 1 else ''}"


#: The 24-well plate (A1 to D6): what an experiment, an index or a session payload with no grid is.
DEFAULT_LAYOUT = PlateLayout(4, 6)
#: What File ▸ New Experiment starts on (Herb, 2026-10-22): A1, A2, A3, B1 … F3.
NEW_EXPERIMENT_LAYOUT = PlateLayout(6, 3)


def parse_well_id(well_id) -> "tuple[int, int] | None":
    """``(row, col)`` from 0 for any id on the largest grid, else None. Format only: whether an experiment
    HAS that well is its own layout's question (:meth:`PlateLayout.contains`)."""
    m = _WELL_ID_RE.match(well_id) if isinstance(well_id, str) else None
    if m is None:
        return None
    return ROW_LETTERS.index(well_id[0]), int(well_id[1:]) - 1


def well_sort_key(well_id):
    """Reading order: A1, A2 … A10 before B1. Text order put A10 before A2, which only stayed harmless while
    every id was one letter and one digit. An id that is not a well sorts after every well, by its text."""
    rc = parse_well_id(well_id)
    return (0, rc[0], rc[1], "") if rc is not None else (1, 0, 0, str(well_id))


def sorted_well_ids(ids) -> list:
    return sorted(ids, key=well_sort_key)


def layout_to_dict(layout: PlateLayout) -> "dict | None":
    """The index's ``plate`` value, or None for 4 x 6, which is written as no key at all."""
    if layout == DEFAULT_LAYOUT:
        return None
    return {"rows": int(layout.rows), "cols": int(layout.cols)}


def layout_from_dict(raw) -> PlateLayout:
    """The grid a stored ``plate`` value names; None is 4 x 6. Anything unreadable is REFUSED rather than
    read as 4 x 6: drawing the plate on a grid its wells were never named on would put them in the wrong
    places, and the caller says which file holds it."""
    if raw is None:
        return DEFAULT_LAYOUT
    if not isinstance(raw, dict) or "rows" not in raw or "cols" not in raw:
        raise ValueError(f"the stored well grid {raw!r} does not say how many rows and columns it has")
    return PlateLayout(rows=raw["rows"], cols=raw["cols"])
