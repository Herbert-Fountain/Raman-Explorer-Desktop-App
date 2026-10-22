"""Audit-log schema + migration for cell-exclusion / region-gate events. Pure — no Qt/IO.

The app keeps an append-only ``exclusions_log.csv`` (bundled in the session) recording every
exclude/restore and gate event so a scientist can audit who removed what and when. This module
owns the column schema and the in-place migration that upgrades a log written by an older
version (fewer columns) without losing rows, so the file never goes ragged.
"""

#: ``debris_arm`` is the last column and the newest (2026-09-28): WHICH arm of the debris rule removed
#: the object -- "small" (below the minimum area), "dark" or "bright". Empty for every other event, and
#: empty for a debris removal recorded before the column existed, which :func:`migrate_rows` pads. It is
#: here because "which objects went" was answerable (one row each, with id, position and area) while
#: "which arm removed them" was answerable nowhere: the result line gave a total and quoted the
#: thresholds, and the canvas draws a debris removal in the same grey bucket as a region or no-nucleus
#: exclusion. Herb asked specifically about the BRIGHT pattern and could not confirm from the app that it,
#: rather than the area floor, caught the specks in his screenshot. Each writer fills it from the cell's
#: own stored verdict (``debris_metrics["label"]``), so neither takes a new argument.
HEADER = ["timestamp", "cell_id", "x_px", "y_px", "area_px",
          "action", "excl_reason", "was_measured", "user", "debris_arm"]

#: The bundle members: the well's own audit trail, and the rows of OTHER wells a repair moved out of it
#: (2026-10-21, session.exclusion_log_repair) — kept verbatim in the bundle, never read as the well's own.
MEMBER = "exclusions_log.csv"
FOREIGN_MEMBER = "exclusions_log_foreign.csv"


def _looks_like_header(row):
    return bool(row) and str(row[0]).strip().lower() == "timestamp"


def migrate_rows(rows):
    """Rewrite all CSV ``rows`` (including any header) to the current :data:`HEADER`.

    Returns the current header followed by every data row right-padded (or truncated) to the
    header width. An older, narrower log is upgraded without losing data; an already-current
    or empty log round-trips cleanly. Reason-agnostic and idempotent.
    """
    rows = [list(r) for r in (rows or [])]
    w = len(HEADER)
    if rows and (rows[0] == HEADER or _looks_like_header(rows[0])):
        data = rows[1:]
    else:
        data = rows                       # no recognizable header -> treat all as data
    out = [list(HEADER)]
    for r in data:
        out.append((list(r) + [""] * w)[:w])
    return out


def needs_migration(rows):
    """True if ``rows`` is missing or does not already start with the current header."""
    rows = list(rows or [])
    return not (rows and list(rows[0]) == HEADER)
