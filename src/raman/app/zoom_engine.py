"""zoom_engine.py — the Zoom Figure tab's one job engine: what runs off the GUI thread, in what order, and what becomes
of its answer. No widgets and no napari. See docs/superpowers/specs/2026-11-03-zoom-figure-tab-design.md section 8.3.

One ``run_task`` worker drains a priority list: the visible refine, then the pass and the aligner, then the off-screen
refine. It is one because more device reads at once made a cold USB read worse (measured), and it ends when the list is
empty. Under ``RAMAN_SYNC_COMPUTE`` it runs inline. An export is a job of its own: it writes a file, so it holds the
window open (``exit_guard.JOB_NAMES``), and a read does not (``exit_guard.LEAVES_NOTHING``).

**A key is what someone still wants.** Each request has one, and asking again for a key still wanted keeps the one job.
A result is checked on the main thread, where the wanting changes, so nothing lands after New, a moved box or a choice
made by hand has dropped its key.

**Stopping is honest about what cannot stop.** A pass is told to stop and does at its next batch. A hash and a measure
have no hook, so one already running finishes and is dropped, and :meth:`ZoomEngine.idle` stays False until its thread
has ended, because that is the truth. Nothing here waits for it: closing the app goes through
``qt_worker.await_live_tasks``, which is bounded, and a read writes nothing, so a process ending part way through one
leaves nothing behind.

**Any exception from a read means Not Available,** not only OSError: a file cut short raises tifffile's TiffFileError, a
codec's own error, ValueError or struct.error. It is caught at the job's edge, whatever was on screen stays, and
:attr:`ZoomEngine.notes` says so until that file reads again. One bad file never ends the worker. The job's edge cannot
tell that from a bug in what the job does after a good read, so the log carries the traceback. A job that fails before
it names a file has read nothing, so that is a bug and goes only to the log: no sentence blames a file it never touched.
What is there and plainly no TIFF, a folder or the WITec PNGs beside the TIFFs, says so instead, since Not Available reads
as trouble with the drive, and when it was picked for Add Files its sentence goes with its group, to be said once: such a
file never reads again to take a note back, so a filed one held a line of the footer until New. A file that begins as a
TIFF and fails later stays Not Available.

**Nothing is placed until its pass and its alignment have both ended** (spec section 7.3), so
:meth:`ZoomEngine.add_files` delivers a group whole, and a Merged panel is never half right. A stain's partner depends
on every gray file of its group, so a group with a file that could not be read holds its stains back, and says so,
rather than offer a number from a pair that is not a pair. A second press brings them in.
"""
from __future__ import annotations

import inspect
import os
import threading
import time
from dataclasses import dataclass, field

import tifffile
from qtpy.QtCore import QTimer

from raman.core import qt_worker
from raman.core.app_logging import get_logger as _get_logger
from raman.imaging import zoom_align, zoom_sources
from raman.session.zoom_model import PlacedFile, PlacedGroup, group_files, plan_wells

_logger = _get_logger("raman.app.zoom_engine")

_ZOOM_READ = "zoom-figure-read"
_ZOOM_EXPORT = "zoom-figure-export"

KIND_REFINE = "refine"
KIND_REFINE_OFF = "refine_off"
KIND_PASS = "pass"
KIND_ALIGN = "align"
KIND_CHECK = "check"            # Check By Eye's reads, which go when the view does and not when a refine is asked for.
#: What :meth:`ZoomEngine.want_only` speaks for. A drag replaces these, and must not lose a file being added.
_REFINES = frozenset({KIND_REFINE, KIND_REFINE_OFF})

PRIORITY_VISIBLE = 0
PRIORITY_READ = 1
PRIORITY_OFF_SCREEN = 2

#: How many times a pass starts over because a save landed during it, before its file counts as not available.
_PASS_TRIES = 3

_THE_IMAGE_STAYS = "So The Last Image Stays"
_NOT_ADDED = "So It Was Not Added"
_NOT_ALIGNED = "So It Was Not Aligned"
#: A second press of the whole group would add its gray files again, each as a new well, so the sentence says which to add.
_ADD_ONLY_WHAT_IS_MISSING = "Add Only The Files Still Missing."

# What the worker sends, as ``task.report((job, what, value))``.
_RESULT = "result"
_NOTE = "note"
_READING = "reading"
_ENDED = "ended"

_NO_MORE_STEPS = object()
_NO_TIFF = object()


class DiskReader:
    """The real files, which is what the engine reads through in the app. A test hands in anything with these four."""

    def identity(self, path, with_hash=False):
        return zoom_sources.identity(path, with_hash=with_hash)

    def scan(self, path, **options):
        return zoom_sources.scan(path, **options)

    def read_window(self, identity, *window, **options):
        return zoom_sources.read_window(identity, *window, **options)

    def measure(self, dic, stain, plane, **options):
        return zoom_align.measure(dic, stain, plane, **options)


def channel_identity(channel) -> zoom_sources.FileIdentity:
    """The identity a stored channel names, for a job asked for on it."""
    file = channel["file"]
    return zoom_sources.FileIdentity(file["path"], file["size"], file["mtime_ns"], file["sha256"])


@dataclass(frozen=True)
class FilesRead:
    """One group of an Add Files press, once every pass and alignment in it has ended. ``group`` goes to
    ``zoom_model.place_group`` and ``placement_notes``, as one history step. ``scans`` is ``{path: zoom_sources.Scan}``,
    which a drag frame draws from. A file that could not be read is in neither, nor is a stain held back because of it,
    and :attr:`ZoomEngine.notes` says so of both. ``notes`` are the group's sentences that no later read takes back: a file
    of it that is no TIFF. A group with nothing left still comes, and makes no history step."""
    group: PlacedGroup
    scans: dict
    notes: tuple = ()


@dataclass(frozen=True)
class Reading:
    """The numbers of the reading strip's ``Reading B1 Hoechst, 340 Of 761 MB, About 5 s Left, File 2 Of 4``. ``doing``
    is Reading, Checking (the hash) or Aligning. ``done`` and ``total`` are bytes of pixel data and move only while
    reading, since a hash and the aligner report nothing. ``seconds_left`` is None until there is a rate to go on."""
    doing: str
    path: str
    done: int
    total: int
    seconds_left: float | None
    file: int
    files: int


@dataclass(frozen=True)
class EngineStatus:
    """What ``on_status`` is handed whenever any of this changes. ``keys`` is every key asked for and not yet delivered,
    so a channel can show it is being measured. ``notes`` is :attr:`ZoomEngine.notes`."""
    idle: bool
    keys: frozenset
    reading: Reading | None
    notes: list
    exporting: bool


def _file_key(path) -> str:
    """What a note is filed under: the whole path, since before-Raman and after-Raman sets share their file names, in
    one spelling, since a file dialog's slashes are not the ones an OSError gives back. Its sentence says the name."""
    return os.path.normcase(os.path.abspath(path))


@dataclass(eq=False)
class _Job:
    """One request, as the worker sees it. A ``fn`` that takes an argument is handed this: it may ask :attr:`cancelled`
    between reads and read through :meth:`read_window`, or say :meth:`on_file` itself, so that a failure names the file
    and a success takes back its note. ``consequence`` ends the note."""
    engine: ZoomEngine
    key: object
    kind: str
    fn: object
    priority: int
    order: int
    steps: object = None
    task: object = None
    reading: Reading | None = None
    file_path: str | None = None
    files_read: set = field(default_factory=set)
    consequence: str = _THE_IMAGE_STAYS

    @property
    def cancelled(self) -> bool:
        """Whether anything this job goes on to find would be dropped. Read on the worker, between reads."""
        engine = self.engine
        return engine._stop.is_set() or engine._wanted.get(self.key) is not self

    def on_file(self, path):
        self.file_path = path
        self.files_read.add(_file_key(path))

    def read_window(self, identity, *window, **options):
        """``zoom_sources.read_window`` through the engine's reader, naming the file first. It has the shape
        ``zoom_render.panel_rgb`` takes as its ``reader``, so a refine job is ``panel_rgb(S, panel, job.read_window)``."""
        self.on_file(identity.path)
        return self.engine.reader.read_window(identity, *window, **options)

    def report(self, what, value=None):
        self.task.report((self, what, value))

    def deliver(self, value):
        """``value`` to ``on_result``, with the files it came from, whose notes it takes back."""
        files = tuple(self.files_read)
        self.files_read.clear()
        self.report(_RESULT, (value, files))


def _path_of(job, exc) -> str | None:
    """The file a failure was about: the one the error names if it does, since a measure reads two. None if the job had
    not reached a file."""
    filename = getattr(exc, "filename", None)
    return filename if isinstance(filename, str) else job.file_path


def _is_no_tiff(path, exc) -> bool:
    """A folder, or a file without a TIFF's first bytes, which is tifffile's own wording for that and only that."""
    return os.path.isdir(path) or (isinstance(exc, tifffile.TiffFileError) and str(exc).startswith("not a TIFF"))


def _hold_back_stains(job, placed, scans, failed) -> list:
    """``placed`` without its stains, each saying so, and with its scan let go. The file that failed has no known kind
    and may be the gray file a stain belongs with (spec section 7.3), so a stain placed now could join the wrong one.
    Its sentence stays until a later press adds it, so this press's delivery must not take it back."""
    for file in placed:
        if file.kind == "stain":
            del scans[file.path]
            job.files_read.discard(_file_key(file.path))
            job.report(_NOTE, (_file_key(file.path), f"{os.path.basename(file.path)} Was Not Added, "
                                                     f"Since {os.path.basename(failed)} Could Not Be Read. "
                                                     f"{_ADD_ONLY_WHAT_IS_MISSING}"))
    return [file for file in placed if file.kind != "stain"]


def _pairs_to_measure(files) -> list:
    """``(reference, stain)`` for each stain ``plan_wells`` puts on a Bright Field Or DIC, each pair of files once. A
    stain-only well has nothing to be measured against."""
    pairs = {}
    for well in plan_wells(files):
        for stain in well[1:]:
            if well[0].kind == "gray":
                pairs[(stain.sha256, well[0].sha256)] = (well[0], stain)
    return list(pairs.values())


def _placed_identity(file) -> zoom_sources.FileIdentity:
    return zoom_sources.FileIdentity(file.path, file.size, file.mtime_ns, file.sha256)


def _bar(job, path, number, files):
    """A pass's ``on_progress``, which comes in bytes. Said once per percent, since each report is a queued signal."""
    started = time.perf_counter()
    seen = -1

    def progress(done, total):
        nonlocal seen
        percent = done * 100 // max(total, 1)
        if percent != seen:
            seen = percent
            left = (time.perf_counter() - started) * (total - done) / done if done else None
            job.report(_READING, Reading("Reading", path, done, total, left, number, files))
    return progress


class ZoomEngine:
    """The one job engine. Everything public is called on the main thread, and so are ``on_result`` and ``on_status``.

    - ``on_result(key, value)``: only for what succeeded and is still wanted. For :meth:`request`, what ``fn`` returned.
      For :meth:`add_files`, a :class:`FilesRead` per group. For :meth:`align`, a ``zoom_align.AlignResult``.
    - ``on_status(status)``: an :class:`EngineStatus`.

    ``reader`` is what the engine's own jobs read through: :class:`DiskReader`, or a test's. ``owner`` goes to
    ``run_task``.
    """

    def __init__(self, owner, reader, on_result, on_status):
        self._owner = owner
        self.reader = reader
        self._on_result, self._on_status = on_result, on_status
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._wanted = {}           # key -> its job, from the request until its end is delivered or it is dropped
        self._pending = []          # the jobs waiting for the worker, all of them in _wanted
        self._asked = 0
        self._armed = False         # a start is on its way from the event loop
        self._draining = False      # a worker is looking at the list, or is about to
        self._workers = 0           # workers whose end has not been delivered yet
        self._notes = {}            # a file's _file_key -> its sentence
        self._exporting = False
        self._export_stop = None

    # --- asking ----------------------------------------------------------------------------------------------

    def request(self, key, kind, fn, priority):
        """Run ``fn`` on the worker and give ``on_result`` what it returns. Lower ``priority`` goes first, and then
        whichever was asked for first. ``fn`` takes no argument, or the job (:class:`_Job`).

        A ``fn`` that returns a generator runs a step at a time, and the worker looks at the list again after each. What
        it yields goes to ``on_result``, and a bare ``yield`` only gives way. So a pass does not keep a visible refine
        waiting for a whole group."""
        if self._stop.is_set():
            return
        with self._lock:
            held = self._wanted.get(key)
            if held is not None:
                held.priority = min(held.priority, priority)
                return
            self._asked += 1
            job = _Job(self, key, kind, fn, priority, self._asked)
            self._wanted[key] = job
            self._pending.append(job)
        self._start_soon()
        self._say()

    def add_files(self, key, paths):
        """One Add Files press: each file's pass and hash, then the aligner on each stain with a Bright Field Or DIC,
        and one ``on_result(key, FilesRead)`` per group of ``zoom_model.group_files``. ``key`` is this press's own, since
        a key still wanted asks for nothing new. Drop the rest of the press with :meth:`cancel`."""
        paths = list(paths)
        self.request(key, KIND_PASS, lambda job: self._read_steps(job, paths), PRIORITY_READ)

    def align(self, key, dic, stain, plane, *, confirmed=False):
        """One measure for Align Again, Move To, Combine or Treat As Same Field, each a ``FileIdentity``, with
        ``on_result(key, AlignResult)`` for ``zoom_model.apply_alignment``. ``apply_alignment`` with a ``channel_id``
        always lands, so a choice made by hand while this runs has to :meth:`cancel` this key."""
        def work(job):
            job.on_file(stain.path)
            job.consequence = _NOT_ALIGNED
            job.report(_READING, Reading("Aligning", stain.path, 0, 0, None, 1, 1))
            return self.reader.measure(dic, stain, plane, confirmed=confirmed)
        self.request(key, KIND_ALIGN, work, PRIORITY_READ)

    def scan_file(self, key, identity):
        """One file's pass for a channel the figure already holds, as after Open or Look Again, with ``on_result(key,
        Scan)``, or ``None`` once told to stop. No hash: its ``identity`` already has what the figure stored, and a file
        that is no longer that one is :class:`zoom_sources.FileChanged`, and a note."""
        def work(job):
            job.on_file(identity.path)
            scan = self.reader.scan(identity.path, on_progress=_bar(job, identity.path, 1, 1),
                                    should_stop=lambda: job.cancelled)
            if scan is not None and (scan.identity.size, scan.identity.mtime_ns) != (identity.size, identity.mtime_ns):
                raise zoom_sources.FileChanged(identity.path)
            return scan
        self.request(key, KIND_PASS, work, PRIORITY_READ)

    # --- no longer wanting -----------------------------------------------------------------------------------

    def _drop(self, keys):
        """A job suspended at a yield on the list holds its generator, whose frame holds the job: a cycle that pinned the
        worker's Task and its signal carrier until the collector found them, on whatever thread that was. Letting the
        generator go here breaks it, and the job then goes by refcount. One running does the same at its next step."""
        with self._lock:
            for key in keys:
                self._wanted.pop(key, None)
            waiting, self._pending = self._pending, [job for job in self._pending if self._wanted.get(job.key) is job]
            for job in waiting:
                if job not in self._pending:
                    job.steps = None
        self._say()

    def want_only(self, keys):
        """Of the refines, only ``keys`` are still wanted. A pass and an aligner stay, since a drag must not lose a file
        being added: those go by :meth:`cancel` or :meth:`cancel_all`."""
        keep = set(keys)
        with self._lock:
            dropped = [key for key, job in self._wanted.items() if job.kind in _REFINES and key not in keep]
        self._drop(dropped)

    def cancel(self, key):
        """``key`` is no longer wanted. Off the list if it is waiting. If it is running, a pass stops at its next batch,
        anything else finishes, and either way nothing of it lands."""
        self._drop([key])

    def cancel_all(self):
        """Nothing on the list is wanted any more, as when New is pressed. Quiet: a job dropped has nothing to say. An
        export is left alone, since it has its own copy of the figure: see :meth:`cancel_export`."""
        with self._lock:
            keys = list(self._wanted)
        self._drop(keys)

    def stop(self):
        """Nothing more starts and nothing more is said, as the panel goes. Returns at once, whatever is running: a read
        ends as :meth:`cancel` says, and an export is told to stop and removes its own temp file."""
        self.cancel_all()
        self._stop.set()
        self.cancel_export()

    # --- what it says ----------------------------------------------------------------------------------------

    def idle(self) -> bool:
        """Nothing is wanted, no thread is running and nothing is left to deliver. A job cancelled while it cannot be
        interrupted still counts until its thread has ended."""
        return not (self._wanted or self._workers or self._armed or self._exporting)

    @property
    def notes(self) -> list:
        """One sentence per file not read or held back, until it reads again or :meth:`clear_notes`."""
        return list(self._notes.values())

    def clear_notes(self):
        """For New and Open: the sentences are about a figure that has gone."""
        self._notes.clear()
        self._say()

    def status(self) -> EngineStatus:
        with self._lock:
            jobs = list(self._wanted.values())
        reading = next((job.reading for job in jobs if job.reading is not None), None)
        return EngineStatus(self.idle(), frozenset(job.key for job in jobs), reading, self.notes, self._exporting)

    def _say(self):
        if self._stop.is_set():
            return
        try:
            self._on_status(self.status())
        except Exception:
            _logger.exception("the Zoom Figure panel could not take in the engine's status")

    # --- the worker ------------------------------------------------------------------------------------------

    def _start_soon(self):
        """Inline under ``RAMAN_SYNC_COMPUTE``. Otherwise from the event loop, so that everything asked for in this tick
        is on the list before the worker looks at it, and a visible refine asked for second still goes first."""
        with self._lock:
            if self._draining or self._armed or not self._pending:
                return
            self._armed = True
        if qt_worker.is_synchronous():
            self._start_worker()
        else:
            QTimer.singleShot(0, self._start_worker)

    def _start_worker(self):
        with self._lock:
            self._armed = False
            nothing_to_start = self._draining or not self._pending or self._stop.is_set()
            if not nothing_to_start:
                self._draining = True
        if nothing_to_start:
            self._say()         # what was asked for went in the same tick, so this start was all ``idle`` waited on
            return
        self._workers += 1
        qt_worker.run_task(self._drain, on_progress=self._on_report, on_done=self._on_worker_end,
                           on_error=self._on_worker_failed, owner=self._owner, name=_ZOOM_READ, on_quit=self._stop.set)

    def _drain(self, task):
        while True:
            job = self._take_next()
            if job is None:
                return
            self._run(task, job)

    def _take_next(self):
        """The next job, or None, which also ends the draining in the same breath, so that a request cannot slip between
        a worker finding the list empty and leaving."""
        with self._lock:
            if self._pending and not self._stop.is_set():
                job = min(self._pending, key=lambda j: (j.priority, j.order))
                self._pending.remove(job)
                return job
            self._draining = False
            return None

    def _run(self, task, job):
        """One job, or one step of one. Whatever it raises is its own failure, and never the worker's."""
        job.task = task
        try:
            if job.steps is None:
                answer = qt_worker._call_fn(job.fn, job)
                if not inspect.isgenerator(answer):
                    job.deliver(answer)
                    job.report(_ENDED)
                    return
                job.steps = answer
            answer = next(job.steps, _NO_MORE_STEPS)
            if answer is _NO_MORE_STEPS:
                job.report(_ENDED)
                return
            if answer is not None:
                job.deliver(answer)
            with self._lock:
                if self._wanted.get(job.key) is job:
                    self._pending.append(job)
                else:
                    job.steps = None           # see _drop: the generator is suspended here, on this thread
        except Exception as exc:
            self._not_available(job, exc, job.consequence)
            job.report(_ENDED)

    def _not_available(self, job, exc, consequence, *, filed=True) -> str | None:
        """The sentence, filed under its file until that file reads again, or with ``filed`` False only handed back, for
        a caller that says it once. None when the job had named no file, which is a bug and goes only to the log."""
        path = _path_of(job, exc)
        if path is None:
            _logger.error("a Zoom Figure job failed before it named a file: %r", job.key, exc_info=exc)
            return None
        job.files_read.discard(_file_key(path))
        _logger.warning("Zoom Figure: %s is not available: %r", path, exc, exc_info=exc)
        words = "Is Not A TIFF" if _is_no_tiff(path, exc) else "Is Not Available"
        sentence = f"{os.path.basename(path)} {words}, {consequence}."
        if filed:
            job.report(_NOTE, (_file_key(path), sentence))
        return sentence

    def _on_report(self, report):
        """On the main thread. ``qt_worker`` logs a slot that raises at debug level, which nobody would ever read."""
        job, what, value = report
        try:
            with self._lock:
                if self._wanted.get(job.key) is not job:
                    return
                if what == _ENDED:
                    del self._wanted[job.key]
            if what == _RESULT:
                answer, files = value
                for file_key in files:
                    self._notes.pop(file_key, None)
                self._on_result(job.key, answer)
            elif what == _NOTE:
                self._notes[value[0]] = value[1]
            elif what == _READING:
                job.reading = value
            self._say()
        except Exception:
            _logger.exception("the Zoom Figure panel could not take in %s for %r", what, job.key)

    def _on_worker_end(self, _result):
        self._workers -= 1
        self._say()

    def _on_worker_failed(self, exc):
        """Nothing a job does reaches here, so this is a bug in the engine. What was wanted is dropped, or the strip and
        ``idle`` would wait for ever on a worker that has gone, and the next request starts a new one."""
        _logger.error("the Zoom Figure worker failed, so what was waiting is dropped: %r", exc, exc_info=exc)
        with self._lock:
            self._draining = False
        self._workers -= 1
        self.cancel_all()

    # --- Add Files ---------------------------------------------------------------------------------------------

    def _read_steps(self, job, paths):
        """Every group of one press, a step per file and per measure. A file that fails says so and the rest go on,
        except its group's stains, which wait for a second press. A measure that fails leaves its stain Not Checked,
        which refuses an export."""
        groups = group_files(paths)
        files, number = sum(map(len, groups)), 0
        for group in groups:
            placed, scans, failed, notes = [], {}, [], []
            for path in group:
                number += 1
                read = self._read_file(job, path, number, files, notes)
                if job.cancelled:
                    return
                if read is None:
                    failed.append(path)
                elif read is not _NO_TIFF:         # no gray file of this group either, so its stains need not wait for one
                    placed.append(read[0])
                    scans[read[0].path] = read[1]
                yield
            if failed:
                placed = _hold_back_stains(job, placed, scans, failed[0])
            alignments = {}
            for dic, stain in _pairs_to_measure(placed):
                result = self._measure_pair(job, dic, stain, number, files)
                if job.cancelled:
                    return
                if result is not None:
                    alignments[(stain.sha256, dic.sha256)] = result
                yield
            yield FilesRead(PlacedGroup(tuple(placed), alignments), scans, tuple(notes))

    def _read_file(self, job, path, number, files, notes):
        """``(PlacedFile, Scan)``, None for a file that could not be read, whose note is filed, or ``_NO_TIFF`` for one
        that is plainly no TIFF, whose sentence goes in ``notes`` with its group instead (the module's docstring)."""
        job.on_file(path)
        try:
            return self._pass_and_hash(job, path, number, files)
        except Exception as exc:
            no_tiff = _is_no_tiff(job.file_path, exc)
            sentence = self._not_available(job, exc, _NOT_ADDED, filed=not no_tiff)
            if no_tiff and sentence:
                notes.append(sentence)
            return _NO_TIFF if no_tiff else None

    def _pass_and_hash(self, job, path, number, files):
        """``(PlacedFile, Scan)``, or None once cancelled. A pass does not hash and a late alignment is matched by hash,
        so each file has one before anything is placed. The hash comes second because the pass has just warmed the
        cache, and a save landing during either starts both again (spec section 8.4)."""
        for _ in range(_PASS_TRIES):
            try:
                scan = self.reader.scan(path, on_progress=_bar(job, path, number, files),
                                        should_stop=lambda: job.cancelled)
                if scan is None or job.cancelled:
                    return None
                job.report(_READING, Reading("Checking", path, 0, 0, None, number, files))
                hashed = self.reader.identity(path, with_hash=True)
            except zoom_sources.FileChanged:
                continue
            if (hashed.size, hashed.mtime_ns) == (scan.identity.size, scan.identity.mtime_ns):
                return PlacedFile.from_scan(scan, sha256=hashed.sha256), scan
        raise zoom_sources.FileChanged(path)

    def _measure_pair(self, job, dic, stain, number, files):
        job.on_file(stain.path)
        job.report(_READING, Reading("Aligning", stain.path, 0, 0, None, number, files))
        try:
            return self.reader.measure(_placed_identity(dic), _placed_identity(stain), stain.plane)
        except Exception as exc:
            self._not_available(job, exc, _NOT_ALIGNED)
            return None

    # --- the export --------------------------------------------------------------------------------------------

    def export(self, work, *, on_done, on_error, on_progress=None) -> bool:
        """Run ``work(should_stop, report)`` on a worker of its own, alongside any reads, for what it returns or raises.
        ``report(value)`` reaches ``on_progress``. Cancelled through ``should_stop``, never ``Task.cancel``, because a
        cancelled task delivers nothing and a button waiting on that would stay disabled for ever. So ``work`` raises
        its ``Cancelled``, and ``on_error`` hears it. Says False, and does nothing, if one is already running."""
        if self._exporting or self._stop.is_set():
            return False
        self._exporting = True
        stop = self._export_stop = threading.Event()

        def ended(callback):
            def landed(value):
                self._exporting = False
                if not self._stop.is_set():
                    try:
                        callback(value)
                    except Exception:
                        _logger.exception("the Zoom Figure panel could not take in the end of its export")
                self._say()
            return landed
        qt_worker.run_task(lambda task: work(stop.is_set, task.report), on_done=ended(on_done),
                           on_error=ended(on_error), on_progress=on_progress, owner=self._owner, name=_ZOOM_EXPORT,
                           on_quit=stop.set)
        self._say()
        return True

    def cancel_export(self):
        if self._export_stop is not None:
            self._export_stop.set()
