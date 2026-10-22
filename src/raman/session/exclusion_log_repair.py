"""Separating the rows of other wells from a well's exclusions audit trail (2026-10-21).

WHY THIS EXISTS. Until 2026-10-21 the app kept ONE working exclusions log per process, reset only when a
session was loaded, so a never-saved well, an empty well, a new experiment, a Discard or a new bright field
kept the previous well's rows and the next save bundled them (the fix forward: the log is now the well's
state, ``targeting_common._exclusions_log_path``). Herb's bundles still hold the mixed logs: passage 4 A3, B3,
C2, C3 and D1, passage 9 B3, C3 and D3, Plate A A3, A5 and B1. The exclusions themselves are right in every
well — only the audit trail is mixed — and every foreign row is a byte-identical copy of a row still in its
owner's log.

WHAT IT DOES. Each line of a well's ``exclusions_log.csv`` is given to the well it describes:
  * a cell row by its (cell_id, x_px, y_px, area_px) against each well's saved ``mosaic_cells.csv``;
  * a region row by the polygon's point count and bounding box in its note against each well's
    ``include_polys.json`` / ``region_polys.json``;
  * a row that matches no well (no geometry, or a polygon since cleared) by its neighbours: the well of the
    nearest row on either side that geometry placed, when the two agree (or only one exists).
A row matching two wells, or one its neighbours cannot place, refuses the whole well: it is left as it is.
The well's own lines are kept VERBATIM and in order as its ``exclusions_log.csv``; the others move, verbatim
and in order, into a new member ``exclusions_log_foreign.csv`` (Herb's choice: the bytes stay in the bundle),
which the app carries forward on every later save. Before a well is written, replaying its own rows must give
exactly the cells its ``mosaic_cells.csv`` holds excluded by a per-cell decision.

The rewrite copies every other member by content, keeps the original bundle under ``originals_dir``, checks
every member's CRC-32, size and SHA-256 against the original before the original is moved, and puts the
bundle's modification time back. Nothing is written by :func:`plan_experiment`; ``tools/repair_exclusions_logs.py``
is the command line (a dry run unless ``--write``).
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import zipfile
from dataclasses import dataclass, field

from raman.core.exclusion_log import FOREIGN_MEMBER, MEMBER as LOG_MEMBER  # noqa: F401 — re-exported
#: The exclusion reasons a per-cell log row records — what replaying a well's own rows must reproduce. A region's
#: exclusions are recorded as the region's row, and Exclude No Nucleus writes no row at all, so a cell excluded
#: for "no_nucleus" can never replay (review of 2026-10-21: it used to refuse every well that used it).
LOGGED_PER_CELL_REASONS = ("manual", "debris", "outside_wells")
_REGION_NOTE = re.compile(r"\((\d+) pts, bbox ([\d,\-]+)\)")
_CHUNK = 8 * 1024 * 1024


@dataclass
class WellLog:
    """What one well's bundle says: its log's lines and what they can be checked against."""
    well: str
    path: str
    lines: list = field(default_factory=list)       # verbatim, with their line endings; [0] is the header
    cells: set = field(default_factory=set)         # (id, x, y, area) as the log writes them
    regions: set = field(default_factory=set)       # (point count, "x0,y0-x1,y1") of its polygons
    excluded: set = field(default_factory=set)      # cell ids excluded by a per-cell decision, as saved

    @property
    def rows(self):
        return self.lines[1:]


@dataclass
class WellPlan:
    """How one well's log divides. ``own`` and ``foreign`` index :attr:`WellLog.rows`."""
    well: str
    own: list = field(default_factory=list)
    foreign: list = field(default_factory=list)     # (row index, owning well)
    by_sequence: list = field(default_factory=list)  # row indices placed by their neighbours
    refused: str | None = None
    replayed: set = field(default_factory=set)

    @property
    def needs_repair(self):
        return bool(self.foreign) and self.refused is None


def _polygons(z, name, names):
    if name not in names:
        return set()
    out = set()
    for poly in json.loads(z.read(name)):
        xs = [float(p[0]) for p in poly]
        ys = [float(p[1]) for p in poly]
        out.add((len(poly), f"{min(xs):.0f},{min(ys):.0f}-{max(xs):.0f},{max(ys):.0f}"))
    return out


def read_well(well, path):
    """The log and the saved cells and polygons of the bundle at ``path`` (read-only)."""
    log = WellLog(well=well, path=path)
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        if LOG_MEMBER in names:
            raw = z.read(LOG_MEMBER).decode("utf-8")
            log.lines = raw.splitlines(keepends=True)
        if "mosaic_cells.csv" in names:
            for r in csv.DictReader(io.StringIO(z.read("mosaic_cells.csv").decode("utf-8"))):
                log.cells.add((r["id"], f"{float(r['x_px']):.1f}", f"{float(r['y_px']):.1f}", r["area_px"]))
                if (str(r.get("excluded", "")).lower() == "true"
                        and r.get("excl_reason") in LOGGED_PER_CELL_REASONS):
                    log.excluded.add(r["id"])
        log.regions = _polygons(z, "include_polys.json", names) | _polygons(z, "region_polys.json", names)
    return log


def read_experiment(folder):
    """``{well: WellLog}`` for every bundle in ``folder/wells`` (the originals folder is not read)."""
    wells_dir = os.path.join(folder, "wells")
    out = {}
    for name in sorted(os.listdir(wells_dir)):
        if name.lower().endswith(".zip") and os.path.isfile(os.path.join(wells_dir, name)):
            out[name[:-4]] = read_well(name[:-4], os.path.join(wells_dir, name))
    return out


def _record(header, line):
    rows = list(csv.reader([line]))
    if len(rows) != 1 or len(rows[0]) != len(header):
        return None
    return dict(zip(header, rows[0]))


def _owners(rec, wells):
    if rec.get("cell_id"):
        key = (rec["cell_id"], rec.get("x_px", ""), rec.get("y_px", ""), rec.get("area_px", ""))
        return [w for w, log in wells.items() if key in log.cells]
    m = _REGION_NOTE.search(rec.get("action", ""))
    if m:
        key = (int(m.group(1)), m.group(2))
        return [w for w, log in wells.items() if key in log.regions]
    return []


def plan_well(log, wells):
    """How ``log``'s rows divide between its well and the others in ``wells``. Writes nothing."""
    plan = WellPlan(well=log.well)
    if not log.lines:
        return plan
    header = next(csv.reader([log.lines[0]]))
    owner = {}
    pending = []
    for i, line in enumerate(log.rows):
        rec = _record(header, line)
        if rec is None:
            plan.refused = f"row {i + 2} does not parse as one {len(header)}-column row"
            return plan
        o = _owners(rec, wells)
        if len(o) == 1:
            owner[i] = o[0]
        elif len(o) > 1:
            plan.refused = f"row {i + 2} matches wells {', '.join(o)}"
            return plan
        else:
            pending.append(i)
    placed = sorted(owner)
    for i in pending:
        before = [owner[j] for j in placed if j < i][-1:]
        after = [owner[j] for j in placed if j > i][:1]
        sides = set(before + after)
        if len(sides) != 1:
            plan.refused = (f"row {i + 2} ({log.rows[i].strip()[:80]}) names no cell or polygon of any well, "
                            + ("and no row around it names one" if not sides
                               else f"and the rows around it name different wells ({', '.join(sorted(sides))})"))
            return plan
        owner[i] = sides.pop()
        plan.by_sequence.append(i)
    for i in range(len(log.rows)):
        if owner[i] == log.well:
            plan.own.append(i)
        else:
            plan.foreign.append((i, owner[i]))
    state = {}
    for i in plan.own:
        rec = _record(header, log.rows[i])
        if rec.get("cell_id"):
            state[rec["cell_id"]] = rec.get("action", "")
    plan.replayed = {c for c, a in state.items() if a.startswith("excluded")}
    if plan.replayed != log.excluded:
        plan.refused = (f"replaying its own rows leaves {len(plan.replayed)} cell(s) excluded, but its saved "
                        f"cells hold {len(log.excluded)} excluded by a per-cell decision")
    return plan


def plan_experiment(wells):
    """``{well: WellPlan}`` for every well in ``wells`` (from :func:`read_experiment`). Writes nothing."""
    return {w: plan_well(log, wells) for w, log in wells.items()}


def own_and_foreign_bytes(log, plan):
    """The two members a repair writes: the header with the well's own rows, and the header with the others."""
    header = log.lines[0]
    own = header + "".join(log.rows[i] for i in plan.own)
    foreign = header + "".join(log.rows[i] for i, _w in plan.foreign)
    return own.encode("utf-8"), foreign.encode("utf-8")


def foreign_rows_in_owner_logs(log, plan, wells):
    """How many of the foreign rows are byte-identical to a row still in their owner's own log."""
    n = 0
    for i, w in plan.foreign:
        if log.rows[i] in set(wells[w].rows):
            n += 1
    return n


def app_sessions_open():
    """The ids of other RUNNING processes that hold a session scratch directory (session_io): an app with a
    well open. A repair must not run then — the open well's next save would write its mixed log back over the
    repaired bundle (review of 2026-10-21; the app holds no lock on a bundle)."""
    from raman.session import session_io as _sio
    root = _sio._scratch_root()
    try:
        names = os.listdir(root)
    except OSError:
        return []
    pids = set()
    for name in names:
        owner = name[3:].split("_", 1)[0] if name.startswith("pid") else ""
        if owner.isdigit() and int(owner) != os.getpid() and _sio._pid_alive(int(owner)):
            pids.add(int(owner))
    return sorted(pids)


def _member_digest(z, info):
    h = hashlib.sha256()
    with z.open(info) as f:
        for chunk in iter(lambda: f.read(_CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def rewrite_bundle(log, plan, originals_dir):
    """Rewrite the bundle of ``log`` with the log divided as ``plan`` says; keep the original in
    ``originals_dir``. Returns a record of what was checked. Raises, writing nothing in place, when the bundle
    is not one this plan describes or any member does not come out identical."""
    if not plan.needs_repair:
        raise ValueError(f"well {log.well} has nothing to repair or was refused: {plan.refused}")
    own_b, foreign_b = own_and_foreign_bytes(log, plan)
    src = log.path
    keep = os.path.join(originals_dir, os.path.basename(src))
    if os.path.exists(keep):
        raise FileExistsError(f"{keep} exists: this well's original is already kept (repaired before?)")
    tmp = src + ".repair-tmp"
    stat = os.stat(src)
    try:
        checked = _write_and_check(log, src, tmp, own_b, foreign_b)
        now = os.stat(src)
        if (now.st_size, now.st_mtime_ns) != (stat.st_size, stat.st_mtime_ns):
            raise ValueError(f"{src} changed while it was being repaired (saved by the app?)")
        os.makedirs(originals_dir, exist_ok=True)
        os.replace(src, keep)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)                   # a partial or unused rewrite never stays beside the wells
        raise
    try:
        os.replace(tmp, src)
    except BaseException:
        os.replace(keep, src)                # the original goes back where it was: the well is never missing
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    os.utime(src, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    return {"well": log.well, "bundle": src, "original_kept_as": keep, "members_checked": len(checked),
            "own_rows": len(plan.own), "foreign_rows": len(plan.foreign),
            "own_sha256": hashlib.sha256(own_b).hexdigest(),
            "foreign_sha256": hashlib.sha256(foreign_b).hexdigest()}


def _write_and_check(log, src, tmp, own_b, foreign_b):
    """Write ``tmp``: the bundle at ``src`` with its log divided, every other member copied; then check it
    member by member against ``src``. Returns ``{member: sha256}`` of the members checked; raises on any
    difference, leaving ``tmp`` for the caller to remove."""
    with zipfile.ZipFile(src) as zin:
        if FOREIGN_MEMBER in zin.namelist():
            raise ValueError(f"{src} already holds {FOREIGN_MEMBER}")
        if zin.read(LOG_MEMBER).decode("utf-8") != "".join(log.lines):
            raise ValueError(f"{src}'s log changed since it was read")
        originals = {i.filename: (i.CRC, i.file_size, _member_digest(zin, i)) for i in zin.infolist()}
        with zipfile.ZipFile(tmp, "w", allowZip64=True) as zout:
            zout.comment = zin.comment
            for info in zin.infolist():
                out = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                out.compress_type = info.compress_type
                out.external_attr = info.external_attr
                out.comment = info.comment
                if info.filename == LOG_MEMBER:
                    zout.writestr(out, own_b)
                    extra = zipfile.ZipInfo(FOREIGN_MEMBER, date_time=info.date_time)
                    extra.compress_type = info.compress_type
                    extra.external_attr = info.external_attr
                    zout.writestr(extra, foreign_b)
                    continue
                out.file_size = info.file_size
                with zin.open(info) as s, zout.open(out, "w") as t:
                    shutil.copyfileobj(s, t, _CHUNK)
    checked = {}
    with zipfile.ZipFile(tmp) as z:
        if z.testzip() is not None:
            raise ValueError(f"{tmp} fails its own CRC check")
        got = {i.filename: i for i in z.infolist()}
        order = [i.filename for i in z.infolist()]
        expect = []
        for n in originals:
            expect.append(n)
            if n == LOG_MEMBER:
                expect.append(FOREIGN_MEMBER)
        if order != expect:
            raise ValueError(f"members came out as {order}, not {expect}")
        for n, (crc, size, sha) in originals.items():
            if n == LOG_MEMBER:
                continue
            i = got[n]
            if (i.CRC, i.file_size, _member_digest(z, i)) != (crc, size, sha):
                raise ValueError(f"member {n} differs from the original")
            checked[n] = sha
        if z.read(LOG_MEMBER) != own_b or z.read(FOREIGN_MEMBER) != foreign_b:
            raise ValueError("the rewritten log members are not the planned bytes")
    return checked
