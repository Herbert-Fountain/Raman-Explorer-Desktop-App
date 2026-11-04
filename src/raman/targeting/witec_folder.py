"""The For WITec folder: only the coordinate files the operator hands to WITec, the superseded ones moved aside.

HERB, 2026-10-20, looking at ``<experiment>.rexp\\wells\\`` after an export — six look-alike entries for one well:
"I don't want the user to see the companion files, it will confuse them. We just want to give them the
coordinate file to give to the WITec." His decisions:

* a byte-identical COPY of every coordinate file goes into ``<experiment>.rexp\\For WITec\\`` — one folder for the
  experiment, the files named by well as they already are. ``wells\\`` keeps everything exactly as it was (the
  point list, its manifest, the A–G sidecars, the QC folder), so nothing that reads exports back can break;
* when a well is exported again, the coordinate files in For WITec that the new export SUPERSEDES move into
  ``For WITec\\Older`` — nothing is deleted, anywhere;
* a remaining-targets list supersedes the lists it was made from, so the full list cannot be handed to WITec
  again by mistake.

This module holds the rules and the copy; the export code (``targeting_acquisition._hand_to_witec``) calls it right
after each writer. The Windows hidden attribute was rejected: the app cannot rewrite a hidden file, its own Save As
un-hides everything, and on a PC showing hidden items it hides nothing.

It never names the point-list writer: the crop-frame tripwire counts any function whose source mentions it as a
new coordinate writer. Copies are ``shutil.copyfile``.
"""
from __future__ import annotations

import os
import re
import shutil
from typing import NamedTuple

from raman.core.safe_replace import replace_retrying as _replace_within_budget

FOLDER_NAME = "For WITec"
OLDER_NAME = "Older"
REMAINING_SUFFIX = "_remaining"
_HANDOFF_REPLACE_BUDGET_S = 0.2

_BAND = re.compile(r"_band_(\d{2,})_z([+-]\d+\.\d)")
_SENSOR = re.compile(r"_sensor_grid_z[+-]\d+\.\d{2}")
_PLAIN = re.compile(r"(?:_[A-Za-z0-9]+)*")


class HandoffCopyError(OSError):
    """A copy failed part-way (a full disk): ``moved`` and ``stuck`` are the hand-off's moves into Older so far,
    ``copied`` the new copies that did land; no partial file carries a coordinate file's name. Never a locked old
    copy — that raises before anything moves for good."""

    def __init__(self, exc, copied, moved=(), stuck=()):
        super().__init__(*(exc.args or (str(exc),)))
        self.copied, self.moved, self.stuck = list(copied), list(moved), list(stuck)


class Handoff(NamedTuple):
    """What one hand-off did: the copies made, the ``(src, dst)`` moves into Older, and the superseded files that
    could not be moved (open in another program) and so are still in For WITec."""
    copied: list
    moved: list
    stuck: list


def witec_folder_for(session_path, bf_path=None, *, experiment_of=None):
    """``<experiment>\\For WITec`` for the file the default export path sits beside, or None.

    The anchor is the session file, else the bright field (the same precedence as the default point-list path).
    Inside an experiment — a well's ``wells\\A1.zip``, a slide's ``slides\\cap_….zip``, or a bright field kept
    inside the ``.rexp`` — it is the experiment's folder; outside one, a For WITec beside the anchor. Always
    derived at call time, never stored: a stored absolute path is what sent a copy's exports into the original
    (2026-10-19)."""
    anchor = session_path or bf_path
    if not anchor:
        return None
    if experiment_of is None:
        from raman.app.open_target import enclosing_experiment as experiment_of
    exp = experiment_of(anchor)
    return os.path.join(exp or os.path.dirname(os.path.abspath(str(anchor))), FOLDER_NAME)


def is_slide_session(state) -> bool:
    """A multi-coverslip SLIDE session — never merely "has a circle": Herb's one-well images carry their own
    circle in ``slide_regions`` (review 2026-10-20). Said to be a slide, more than one well outlined, or a slide
    bundle under ``slides\\``."""
    from raman.session import image_layout as _il
    st = state or {}
    if _il.is_slide(st) or len(st.get("slide_regions") or {}) > 1:
        return True
    sess = st.get("session_path")
    return bool(sess) and os.path.basename(os.path.dirname(os.path.abspath(str(sess)))).lower() == "slides"


def _fold(name):
    """A file name as the For WITec rules compare it: case folded on EVERY operating system. The folder is read by
    Windows, where "a1_point_list.CSV" and "A1_point_list.csv" are one file; ``os.path.normcase`` folds case on
    Windows only, so on a case-sensitive system the rules stopped matching (the Linux CI runners, 2026-10-22)."""
    return str(name).casefold()


def classify(name, base):
    """``(kind, band)`` for a coordinate file of ``base`` — ``("all", None)``, ``("band", NN)``, ``("sensor",
    None)`` (a grid, or a grid's remaining list) or ``("remaining", NN or None)`` — or None for anything else
    (another well's file, a sidecar, a copy
    Explorer made). Case-insensitive, as Windows is."""
    n, b = _fold(str(name)), _fold(str(base))
    if not (n.endswith(".csv") and n.startswith(b)):
        return None
    rest = str(name)[len(str(base)):-4]
    if rest.lower().endswith(REMAINING_SUFFIX):
        inner = rest[:-len(REMAINING_SUFFIX)]
        m = _BAND.fullmatch(inner)
        if m:
            return "remaining", int(m.group(1))
        if _SENSOR.fullmatch(inner):          # a sensor grid's remaining list is a grid (final review M3)
            return "sensor", None
        return ("remaining", None) if _PLAIN.fullmatch(inner) else None
    m = _BAND.fullmatch(rest)
    if m:
        return "band", int(m.group(1))
    if _SENSOR.fullmatch(rest):
        return "sensor", None
    if _PLAIN.fullmatch(rest):
        return "all", None
    return None


def band_z_text(name, base):
    """The set-Z text (``"+1.2"``) in a band file's name — or in a band's remaining list — or None."""
    rest = str(name)[len(str(base)):-4]
    if rest.lower().endswith(REMAINING_SUFFIX):
        rest = rest[:-len(REMAINING_SUFFIX)]
    m = _BAND.fullmatch(rest)
    return m.group(2) if m else None


def superseded(existing, new_names, *, kind, base, band_idx=None, slide=False, live_band_z=None):
    """The names in ``existing`` that the export writing ``new_names`` supersedes (design §4.2):

    1. a file with the same name, always;
    2. on a slide, nothing else (one well's export never moves another well's file);
    3. ``kind="all"``: every cell list of the well — all-cells, band and remaining lists;
    4. ``kind="band"``: the all-cells lists, the band's own files, and every band file the LIVE plan no longer has
       (its number gone, or its set-Z text different: ``live_band_z = {NN: "+1.2"}``) — the one test of a
       renumbered plan, so a reopened round with the same plan keeps every band still to be measured;
    5. ``kind="remaining"``: what it was made from — band NN's files and the all-cells lists; with no band, every
       cell list of the well;
    6. ``kind="sensor"``: other grids only; grids and cell lists never supersede each other.
    Other wells' files and names this module does not recognise are never superseded."""
    new = {_fold(str(n)) for n in new_names}
    out = []
    for name in existing:
        if _fold(str(name)) in new:
            out.append(name)
            continue
        if slide:
            continue
        cls = classify(name, base)
        if cls is None:
            continue
        k, nn = cls
        if kind == "sensor":
            hit = k == "sensor"
        elif k == "sensor":
            hit = False
        elif kind == "all":
            hit = True
        elif kind == "band":
            if k == "all" or (k == "remaining" and nn is None):
                hit = True
            elif nn == band_idx:
                hit = True
            elif live_band_z is not None:
                hit = nn not in live_band_z or band_z_text(name, base) != live_band_z[nn]
            else:
                hit = False
        elif kind == "remaining":
            if band_idx is None:
                hit = True
            else:
                hit = k == "all" or (k == "remaining" and nn is None) or nn == band_idx
        else:
            hit = False
        if hit:
            out.append(name)
    return out


def older_name(name, taken, when):
    """The name ``name`` gets in Older: itself when free there; otherwise with the date and time — never a colon,
    which Windows refuses in a file name — and then " (2)", " (3)" … until it is free."""
    used = {_fold(str(t)) for t in taken}
    if _fold(str(name)) not in used:
        return name
    stem, ext = os.path.splitext(str(name))
    cand = f"{stem} {when:%Y-%m-%d %H%M%S}{ext}"
    k = 2
    while _fold(cand) in used:
        cand = f"{stem} {when:%Y-%m-%d %H%M%S} ({k}){ext}"
        k += 1
    return cand


def _plain_csvs(folder):
    if not os.path.isdir(folder):
        return []
    return [n for n in os.listdir(folder)
            if n.lower().endswith(".csv") and os.path.isfile(os.path.join(folder, n))]


def _move_to_older(folder, name, now):
    older = os.path.join(folder, OLDER_NAME)
    os.makedirs(older, exist_ok=True)
    dst = os.path.join(older, older_name(name, os.listdir(older), now))
    if os.path.exists(dst):               # never overwrite, whatever the platform's rename would do
        raise FileExistsError(dst)
    src = os.path.join(folder, name)
    os.rename(src, dst)
    return src, dst


def _retire(folder, new_names, *, kind, base, band_idx, slide, live_band_z, now):
    """Move what the new files supersede into Older. A same-named file that cannot be moved raises (the new copy
    would overwrite it, and wells\\ already has the new version only) — after putting back any same-named file it
    had already moved, so the raise leaves For WITec as it was; any other one is reported as stuck."""
    names = superseded(_plain_csvs(folder), new_names, kind=kind, base=base, band_idx=band_idx, slide=slide,
                       live_band_z=live_band_z)
    new = {_fold(str(n)) for n in new_names}
    same = [n for n in names if _fold(n) in new]
    other = [n for n in names if _fold(n) not in new]
    moved, stuck = [], []
    try:
        for n in same:
            moved.append(_move_to_older(folder, n, now))
    except OSError:
        # All or nothing: put back what already moved, so For WITec still holds every previous copy the caller
        # names as stale — none silently in Older (a multi-file export with its second file open in WITec).
        put_back(moved)
        raise
    for n in other:
        try:
            moved.append(_move_to_older(folder, n, now))
        except OSError:
            stuck.append(n)
    return moved, stuck


def put_back(moved):
    """Undo moves into Older (``(src, dst)`` pairs), latest first — a hand-off that could not finish leaves For
    WITec as it found it. A file that cannot be moved back stays in Older (nothing is ever deleted)."""
    for src, dst in reversed(list(moved)):
        try:
            os.rename(dst, src)
        except OSError:
            pass


def replace_retrying(src, dst):
    """``os.replace`` that waits out a brief refusal: on Windows an antivirus scan or the indexer can hold a file
    that was closed a moment ago. Raises the last refusal, within a moment, since a list open in another program
    will not let go and the operator is told to close it."""
    _replace_within_budget(src, dst, budget_s=_HANDOFF_REPLACE_BUDGET_S)


def copy_for_witec(paths, folder, *, kind, base, band_idx=None, slide=False, live_band_z=None, now):
    """Copy the coordinate files ``paths`` into ``folder`` (For WITec), moving what they supersede into Older
    FIRST, from one listing taken before anything moves. Raises OSError, having copied nothing, when a same-named
    old copy cannot be moved; otherwise returns a :class:`Handoff`."""
    os.makedirs(folder, exist_ok=True)
    names = [os.path.basename(str(p)) for p in paths]
    moved, stuck = _retire(folder, names, kind=kind, base=base, band_idx=band_idx, slide=slide,
                           live_band_z=live_band_z, now=now)
    copied = []
    for p, n in zip(paths, names):
        dst = os.path.join(folder, n)
        part = dst + ".copying"           # written beside its name, renamed onto it only once complete
        try:
            shutil.copyfile(str(p), part)
            replace_retrying(part, dst)
        except OSError as exc:
            try:
                if os.path.isfile(part):
                    os.remove(part)       # this hand-off's own unfinished copy, never a file of the operator's
            except OSError:
                pass
            raise HandoffCopyError(exc, copied, moved, stuck) from exc
        copied.append(dst)
    return Handoff(copied, moved, stuck)


def status_line(copies):
    """What the status says after an export that handed ``copies`` to For WITec — the one file WITec is given,
    named by its For WITec path, and how many more came with it (a per-well split)."""
    copies = list(copies or ())
    if not copies:
        return ""
    more = f" (+{len(copies) - 1} more in {FOLDER_NAME})" if len(copies) > 1 else ""
    return f"Coordinate file for WITec: {copies[0]}{more}"


def superseded_in(folder, new_names, *, kind, base, band_idx=None, slide=False, live_band_z=None):
    """The coordinate files now in ``folder`` that an export writing ``new_names`` supersedes (:func:`superseded`)
    — what a refused hand-off names as the previous export."""
    return superseded(_plain_csvs(folder), new_names, kind=kind, base=base, band_idx=band_idx, slide=slide,
                      live_band_z=live_band_z)


def retire_for(folder, new_name, *, kind, base, band_idx=None, slide=False, live_band_z=None, now):
    """Move into Older what a file the CALLER is about to write into ``folder`` supersedes (Export Remaining
    Targets writes its own list). Raises OSError when a same-named file cannot be moved."""
    os.makedirs(folder, exist_ok=True)
    moved, stuck = _retire(folder, [new_name], kind=kind, base=base, band_idx=band_idx, slide=slide,
                           live_band_z=live_band_z, now=now)
    return Handoff([], moved, stuck)
