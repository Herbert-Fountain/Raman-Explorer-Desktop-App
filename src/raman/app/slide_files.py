"""A slide's whole session kept in its experiment (``slides/<capture id>.zip``), and opened from it.

Herb, 2026-09-22: "when the user hits the floppy disk save icon, the entire project/experiment should be
saved without question." Saving a slide's wells (Save Slide Wells) stores each well; it never stored the
SLIDE: its named circles, its whole-slide segmentation (cells, exclusions, debris verdicts, the label
mask), the cells between wells, the Targeting gates, the blanks, the band plan and its exported/collected
record, the point list, Raman results loaded with no well open, region polygons, nucleus masks, display
settings and the two slide-wells ticks. After a restart only single wells could be opened again.

**What a slide file is.** The ordinary session save, written by the one session writer
(``targeting_session._save_session`` with ``into=``:class:`SlideSave`), into
``<experiment>/slides/<capture id>.zip``. The capture id is the bright field's SHA-256 (the same id its
wells' capture has), so the file is named from the IMAGE CONTENT — never from ``session_path``, which
survives a new bright field being loaded. The images are not embedded: they are kept ONCE in
``captures/<capture id>/`` (:func:`raman.session.shared_capture.keep_capture`, the same copy Save Slide
Wells makes, verified; a second press copies nothing) and the slide file REFERENCES them, exactly as a
well bundle does. Opening it goes through the ordinary session loader, which verifies every referenced
file's size and SHA-256 before anything is loaded and refuses the open out loud otherwise.

**What it never does.** It never writes a well bundle (the wells are Save Slide Wells' job, with their
protections). It never replaces a slide file holding work that is not on screen: the file is replaced
only when the session on screen was opened from it (Open Slide) or last saved to it, and a fresh load of
the same image — which starts from nothing — is refused with the reason (:func:`overwrite_allowed`).
"""
from __future__ import annotations

import datetime as _dt
import os

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("raman.app")

#: After the floppy on a slide whose wells are named, once the wells, the index and the slide landed.
SLIDE_SAVED = "Saved the slide and its {n} wells."
#: After the floppy on a slide whose wells are named but which holds NO Raman yet: the slide and the
#: index landed and no well was cut, so the stage calibration stays one fit on the single image
#: (:func:`raman.session.experiment_store.slide_has_raman`). It says what happens later, and it does
#: NOT promise that the wells will then hold the spectra — a cut carries a well's cells, crop and the
#: slide's calibration, never its band results, which stay in the slide's own session.
SLIDE_SAVED_NOT_CUT = (
    "Saved the slide ({n} wells found). They are filed as separate wells once you have collected Raman "
    "data, so the stage calibration stays one fit on this single image until then — press Save Slide "
    "Wells if you want them filed now.")
#: The same press when the experiment ALREADY holds a bundle for one or more of the wells named on
#: screen (the operator took the escape hatch earlier, or filed them in a previous run). Cutting nothing
#: leaves those bundles untouched, so they carry neither the landmarks nor the cells on screen — and
#: saying "they are filed once you have collected Raman data" in front of an Experiment page that lists
#: them as filed would be false. It states what was left alone, and that a later cut is what carries
#: this slide's calibration into them.
SLIDE_SAVED_SOME_ALREADY_FILED = (
    "Saved the slide ({n} wells found). Its {k} already filed well(s) were left exactly as they are, so "
    "they do NOT carry the landmarks or the cells on screen; they are filed again from this slide once "
    "you have collected Raman data on it, or now with Save Slide Wells.")
#: After the floppy on an image filed under no well, once the index and the slide landed.
UNFILED_SAVED = ("Saved this image as a slide of the experiment; it is not filed under a well yet — find "
                 "its wells (Find Wells) and save again to file them.")
#: An image that is ONE WELL'S WINDOW of a larger slide, whose save is not aimed at that well.
WINDOW_NOT_A_SLIDE = ("This image is one well's window of a larger slide, and its save is not aimed at "
                      "that well, so it is not filed under a well yet and was not saved as a slide. Open "
                      "the well from the Experiment page to save into it, or use Save As to keep it as a "
                      "session file.")


class SlideRefused(RuntimeError):
    """The slide session was not written; the message says why and what to do."""


def _same(a, b) -> bool:
    if not a or not b:
        return False
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def overwrite_allowed(target: str, current) -> bool:
    """May the slide session on screen be written to ``target``? Yes when nothing is there yet, or when
    the session on screen IS the one in that file (``current``: the slide file it was opened from with
    Open Slide or last saved to, cleared by every bright-field load)."""
    return not os.path.exists(str(target)) or _same(target, current)


def refusal_message(target: str, *, wells: bool = False) -> str:
    nothing = ("Nothing was written for the slide, and its wells were not cut again either, so each "
               "keeps what it holds." if wells else "Nothing was written for the slide.")
    return (f"The experiment already holds a saved session of this slide ({os.path.basename(target)} in "
            f"its slides folder), and the image on screen was loaded fresh from its file, so saving "
            f"would replace that session's segmentation, gates and results with what is on screen now. "
            f"{nothing} To continue the saved work, open it with Open Slide on the Experiment page; to "
            f"keep what is on screen as well, use Save As and choose a file outside the slides folder.")


def refusal_before_cut(exp, state):
    """The refusal :class:`SlideSave` would give this press, decided BEFORE its wells are cut, or None.

    The wells are cut first, on the UI thread, and the slide is written after, on the worker. A fresh
    load of a slide that is already saved (Find Wells run again, no cells yet) is refused for the slide;
    cutting its wells first would still replace every well's cells with that empty cut. So the same
    rule is asked here. It needs the image's hash only when the experiment holds a slide file and the
    session on screen is not one opened from or saved to it (``_slide_session_path``, cleared on every
    bright-field load: when it is set, the image on screen IS that slide's, so the save is allowed)."""
    if state.get("_slide_session_path") or not is_whole_image(state):
        return None
    from raman.session import experiment_store as _store
    from raman.session import shared_capture as _shc
    where = os.path.join(str(exp.folder), _store.SLIDES_DIR)
    if not (os.path.isdir(where) and any(n.lower().endswith(".zip") for n in os.listdir(where))):
        return None
    target = _store.slide_path_for(exp, _shc.capture_id_for(_shc.file_sha256(state.get("bf_path"))))
    return None if overwrite_allowed(target, None) else refusal_message(target, wells=True)


def already_filed_wells(exp, state):
    """The wells named on the slide on screen that the experiment ALREADY holds a saved bundle for.

    Read from DISK rather than from the index's cached facts (a bundle can be written after the index
    was last flushed), and only for the names this slide would file — a well filed under a name this
    slide does not use is not this slide's business. A well filed from a DIFFERENT slide counts, because
    a press that cuts nothing leaves it exactly as it is for the same reason.
    """
    from raman.session import experiment_store as _store
    if exp is None or getattr(exp, "folder", None) is None:
        return []
    return [w for w in sorted((state or {}).get("slide_regions") or {})
            if os.path.isfile(_store.bundle_path_for(exp, w))]


def not_cut_line(exp, state) -> str:
    """The ONE line the floppy says when it saved the slide and cut no well, for the state it is in.

    Two constants, picked on the one condition that changes what is true for the operator: whether the
    experiment already holds bundles for the wells on screen (:func:`already_filed_wells`). The well
    count is ``len(state["slide_regions"])`` — the honest number, and the one ``_record_slide`` files as
    the slide's ``wells``.
    """
    n = len((state or {}).get("slide_regions") or {})
    filed = already_filed_wells(exp, state)
    if filed:
        return SLIDE_SAVED_SOME_ALREADY_FILED.format(n=n, k=len(filed))
    return SLIDE_SAVED_NOT_CUT.format(n=n)


def is_whole_image(state) -> bool:
    """Is the image on screen its file, whole — not one well's window of a larger capture?"""
    if (state or {}).get("crop_origin"):
        return False
    from raman.imaging.image_probe import image_shape
    try:
        file_hw = tuple(int(n) for n in image_shape(state.get("bf_path"))[:2])
    except Exception:                      # unreadable header: keep_capture will report the file
        return True
    return file_hw == tuple(int(n) for n in state["bf_img"].shape[:2])


def adopt_kept_refs(data: dict, kept: dict) -> dict:
    """Turn a gathered session ``data`` dict (bright field and colours embedded) into one that
    REFERENCES the experiment's kept copies (``kept`` from ``keep_capture``): the bright field and each
    kept colour lose their member and gain a ``shared`` block with the kept file's hash, and the
    manifest is stamped with the reference schema. Pure; returns ``data``."""
    from raman.session.shared_capture import REFERENCE_SCHEMA_VERSION
    from raman.session.slide_bundle import _shared_block
    man = data["manifest"]
    cap = kept["capture"]
    bf = man["bright_field"]
    bf.update(stored_as=None, sha256=kept["bf"]["sha256"], shared=_shared_block(kept["bf"], cap))
    data["bf_path"] = None
    refs = {str(c): r for c, r in (kept.get("fl") or {}).items()}
    for entry in man.get("fluorescence_channels") or []:
        ref = refs.get(str(entry.get("cid")))
        if ref is None:
            continue
        data["fl_members"] = [m for m in data.get("fl_members") or []
                              if str(m.get("cid")) != str(entry.get("cid"))]
        entry.update(stored_as=None, sha256=ref["sha256"], shared=_shared_block(ref, cap))
    man["schema_version"] = REFERENCE_SCHEMA_VERSION
    return data


class SlideSave:
    """The ``into=`` of ``_save_session`` for a slide: see the module docstring."""

    busy_label = "Saving the slide …"

    def __init__(self, *, exp, bf_path, current, on_done):
        self._exp, self._bf_path, self._current, self._on_done = exp, bf_path, current, on_done
        self.result = None
        # Stamped by ``_save_session`` when it finishes gathering the data: the edit count the file it
        # is about to write corresponds to. ``_on_done`` clears the unsaved-changes flag only if the
        # state is still at that count, so work done during the write is not called saved.
        self.gathered_revision = None

    def prepare(self, data):
        """ON THE WORKER, before the write: name the file from the image, refuse a replacement that
        would lose work, keep the images once (verified), and make them references."""
        from raman.session import experiment_store as _store
        from raman.session import shared_capture as _shc
        sha = _shc.file_sha256(self._bf_path)
        cap = _shc.capture_id_for(sha)
        target = _store.slide_path_for(self._exp, cap)
        if not overwrite_allowed(target, self._current):
            raise SlideRefused(refusal_message(target))
        fl_files = {str(m["cid"]): m["path"] for m in data.get("fl_members") or []}
        kept = _shc.keep_capture(self._exp.folder, self._bf_path, fl_files, bf_sha256=sha)
        adopt_kept_refs(data, kept)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        data["zip_path"] = target
        self.result = {"capture": cap, "target": target, "kept": kept, "fl_files": fl_files}

    def done(self, res):
        self._on_done(res if isinstance(res, Exception) else self.result)


def _inside_captures(exp, path) -> bool:
    if not path:
        return False
    captures = os.path.normcase(os.path.abspath(os.path.join(str(exp.folder), "captures")))
    return os.path.normcase(os.path.abspath(str(path))).startswith(captures + os.sep)


def keep_acquired_paths(exp, capture_id, prior: dict) -> None:
    """After Save Slide Wells re-registers a capture, keep where its files were ACQUIRED.

    A slide opened from its saved session shows the experiment's own kept copies (``captures/...``),
    so registering the capture from the files on screen would overwrite the record's original paths
    (the provenance, e.g. the E: drive export) with the kept copies' — losing where the data came from.
    Any path that now points inside ``captures/`` is put back to the one recorded before, when there was
    one.

    A capture first recorded HERE (the slide was saved unfiled, so no Save Slide Wells had recorded it,
    then reopened and cut) has no record before; its slide entry kept where the images were acquired
    (``bf_source``, ``fl_sources``), and those are put back instead."""
    rec = (exp.captures or {}).get(capture_id)
    if not rec:
        return
    slide = (getattr(exp, "slides", None) or {}).get(capture_id) or {}
    prior = dict(prior or {})
    before = dict(slide.get("fl_sources") or {}, **(prior.get("fl_channels") or {}))
    if not prior.get("bf"):
        prior["bf"] = slide.get("bf_source")
    chans = rec.get("fl_channels") if isinstance(rec.get("fl_channels"), dict) else {}
    if not prior.get("fl"):                   # the colour the record names first: its own source
        prior["fl"] = next((before.get(c) for c, p in chans.items() if _same(p, rec.get("fl"))), None)
    for key in ("bf", "fl"):
        if _inside_captures(exp, rec.get(key)) and prior.get(key):
            rec[key] = prior[key]
    for cid, path in list(chans.items()):
        if _inside_captures(exp, path) and before.get(cid):
            chans[cid] = before[cid]


def _record_slide(exp, state, result, bf_orig_name):
    """Enter the slide in the experiment's index (in memory; the caller writes the index)."""
    cap, target = result["capture"], result["target"]
    prior = (exp.slides or {}).get(cap) or {}
    bf_path = state.get("bf_path")
    inside = _inside_captures(exp, bf_path)
    # Where the image came from, kept as provenance: after Open Slide the image on screen is the
    # experiment's own kept copy, which is not where it was acquired.
    source = (prior.get("bf_source") or (exp.captures.get(cap) or {}).get("bf")) if inside else bf_path
    # Each colour's likewise: the file it was loaded from, or (for a kept copy) the source recorded
    # before, this entry's or the capture's, so a capture first recorded after a reopen keeps them.
    recorded = dict(((exp.captures.get(cap) or {}).get("fl_channels") or {}),
                    **(prior.get("fl_sources") or {}))
    fl_sources = {str(c): (recorded.get(str(c)) if _inside_captures(exp, p) else p)
                  for c, p in (result.get("fl_files") or {}).items()}
    exp.slides = dict(exp.slides or {})
    exp.slides[cap] = {"file": target,
                       "saved": _dt.datetime.now().isoformat(timespec="seconds"),
                       "bf_name": bf_orig_name or os.path.basename(str(bf_path)),
                       "bf_source": source,
                       "fl_sources": {c: p for c, p in fl_sources.items() if p},
                       "wells": sorted(state.get("slide_regions") or {})}


def say_unsaved(window, log, msg, colour):
    """A save that did not (all) land: a coloured line, a warning, and the title left at Unsaved."""
    from raman.app import dialogs
    log(msg, colour)
    dialogs.warn(window, msg)
    _mark = getattr(window, "_mark_dirty", None)
    if callable(_mark):
        _mark()


def save_slide(*, controller, window, state, log, landed, done_line):
    """Write the slide session on screen into its experiment (off the UI thread). The title reads
    Saved only when this write, and everything the caller reports as ``landed`` (the wells and the
    index), have all landed; anything else is loud and leaves it at Unsaved changes."""
    exp = controller.get_experiment()

    def _unsaved(msg, colour):
        say_unsaved(window, log, msg, colour)

    if not is_whole_image(state):
        log(WINDOW_NOT_A_SLIDE, "orange")
        return None

    def _on_done(res):
        if isinstance(res, SlideRefused):
            return _unsaved(str(res), "orange")
        if isinstance(res, Exception):         # _save_session already logged it in red
            return _unsaved(f"The slide itself was not saved: {res}", "red")
        _record_slide(exp, state, res, state.get("bf_orig_name"))
        state["_slide_session_path"] = res["target"]
        status = controller.save_experiment() or {}
        if status.get("saved") is False:
            log(f"ERROR: {status.get('note') or 'the experiment could not be saved.'}", "red")
            return None
        if not landed:
            log("The slide is saved, but not everything else was (see above), so the title stays at "
                "Unsaved changes.", "orange")
            return None
        log(done_line)
        if not window._mark_clean_if_unedited(getattr(job, "gathered_revision", None)):
            # The write held what was on screen when ``_save_session`` gathered it. Anything the
            # operator did while it ran is in no file, so the session stays UNSAVED and says so: the
            # alternative is the title reading Saved over work the next well swap will discard without
            # asking (measured 2026-09-28, a blank placed during the write).
            log("The slide is saved as it was when the save started, but what you changed while it "
                "was being written is not in it — save again to put it in the file.", "orange")
        return None

    job = SlideSave(exp=exp, bf_path=state.get("bf_path"),
                    current=state.get("_slide_session_path"), on_done=_on_done)
    window._save_session(into=job)
    return job


def open_slide(*, exp, capture_id, get_driver, window, prepare, segmentation_running):
    """Open Slide on the Experiment page: load the slide's whole session, verified, with no well active.
    Returns True once it is open; a refusal is a red line and a warning, never nothing."""
    from raman.app import dialogs
    from raman.session import experiment as _exp_mod
    from raman.session import experiment_store as _store
    entry = (exp.slides or {}).get(capture_id) or {}
    path = entry.get("file") or _store.slide_path_for(exp, capture_id)
    name = entry.get("bf_name") or capture_id

    def _refuse(why):
        msg = f"The slide {name} was not opened. {why}"
        _log = getattr(window, "_log", None)
        if callable(_log):
            _log(msg, color="red")
        dialogs.warn(window, msg)
        return False

    if segmentation_running():
        return _refuse("A segmentation is still running; wait for it to finish, or cancel it, first.")
    if not os.path.isfile(str(path)):
        return _refuse(f"Its file {path} is not there.")
    prepare()
    try:
        opened = _exp_mod.open_slide(exp, path, get_driver())
    except Exception as exc:                  # SharedCaptureError: refused BEFORE anything was loaded
        _logger.warning("slide %s not opened: %s", capture_id, exc)
        return _refuse(str(exc))
    if opened is None:
        return False                          # the operator kept the unsaved work on screen
    window._state.update(_slide_session_path=path)
    return True
