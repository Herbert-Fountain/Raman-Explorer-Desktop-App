"""witec_ui_driver.py -- UIA GUI-automation backend for WITec Control (COM-free).

A drop-in alternative to witec_driver.py that drives WITecControl.exe's native
Delphi/VCL UI instead of the COM interface. It implements the same informal
DriverProtocol (see src/witec_driver.py), so acquire_cli.run_acquisition() works
with it unchanged -- same focus-surface build, same orchestration, just a
different backend. Use this when the COM parameter server is unavailable
(GUID_NULL) but the UI is reachable.

BACKEND = UIA (not win32). Confirmed on WITec Control SIX 6.2.11.148:
WITecControl.exe is a VCL app whose TControlForm ("Control") holds a TTreeView of
the full WITec parameter model. Under the **win32** backend every tree node
caption reads back blank (VCL owner-drawn / callback text), so params can't be
found by name. Under the **UIA** backend the same tree exposes 158 named
TreeItems -- `Position (Z, Microscope) [µm]`, `Current Position X`/`Y`,
`Go to Position`, the `Auto Focus` params, and `Single Spectrum` -> exactly what
the driver needs (see deploy/uiread_out.txt, deploy/ui_uia_values.py output).

Value cells are NOT passive UIA data: a TreeItem's ValuePattern returns a 0-3
structural index, not the µm value. The value is row-drawn and reachable only by
**selecting** the node (SelectionItemPattern) -> the value then appears in a
right-panel editor (`TCEdit`/`TCEditInt`/`TCEditFloat`), which we read/write over
win32. So this driver is UIA-for-navigation + win32-for-the-value-edit. Proven by
deploy/... z_read_probe: selecting `Position (Z, Microscope) [µm]` surfaced a
TCEditFloat we read back.

IMPORTANT (instrument unlock): while COM "Allow Remote Access" is ON the WITec UI
is locked ("local control locked out") and win32/UIA *input* (writing edits,
invoking actions) is swallowed -- selection-navigation still works, but setting a
value or triggering a move/autofocus/acquire does not. Revoke remote access before
using the move_*/autofocus/acquire paths.

pywinauto is imported lazily (inside connect()) so this module imports anywhere.

=============================================================================
STATUS (live findings 2026-07-04, instrument UNLOCKED):
  READS -> Video Control (WPF), NOT the WITecControl side panel. The side-panel
  `Position (Z, Microscope)` / `Current Position X/Y` tree nodes read 0 in an
  UNUSED coordinate frame; the live stage position is on the Video Control
  ('Microscope Z' S: = software-Z; 'Sample Position' X:/Y:). get_software_z /
  get_sample_xy read there and are verified against the on-screen values.

  MOVES -> DISABLED. move_z/move_xy raise NotImplementedError: the scaffold's
  side-panel Go-To targets that wrong frame (writing an absolute target there
  could slew the stage millimetres off the sample). A relative jog works (Video
  Control D-pad, coordinate-click) but a verified Sample-frame ABSOLUTE go-to is
  still TBD -- that is the next blocker for the 2030-cell scan.

  autofocus/acquire/_wait_idle remain scaffold (side-panel nodes + `Stop`-enabled
  polling), unverified. Do NOT run any input path unattended (STATUS.md safety).
=============================================================================

DriverProtocol methods (semantics identical to witec_driver.WitecDriver):
    connect()                      attach to the Control-form UI (UIA)
    request_write_access() -> bool True (no COM write access needed for UI drive)
    get_software_z() -> float      current software Z (µm), read from Video Control
    get_sample_xy() -> (x, y)      current stage X/Y (µm), read from Video Control
    move_z(z)                      DISABLED (raises) -- wrong-frame node; move TBD
    move_xy(x, y)                  DISABLED (raises) -- wrong-frame node; move TBD
    autofocus() -> float           trigger spectral autofocus, wait, return focused Z
    acquire(name)                  set acc/int-time + label, trigger single spectrum, wait
    save_project(name, directory)  save the .wip (or rely on Auto Save)
    release()                      detach
"""
from __future__ import annotations

import re
import time


class WitecUIDriver:
    """UIA GUI-automation backend for WITecControl.exe. See module docstring."""

    # --- Control-form identity ------------------------------------------------
    _CONTROL_TITLE = "Control"
    _CONTROL_CLASS = "TControlForm"

    # --- Video Control (WPF) -- the LIVE, trustworthy position readout --------
    # WITec.MicroscopeControl.App.exe. Unlike WITecControl.exe (VCL) this WPF app
    # is fully UIA-readable: the 'Microscope Z' (U:/S:) and 'Sample Position'
    # (X:/Y:) groups expose the live stage position as Text elements. This is the
    # correct source for get_software_z/get_sample_xy -- the WITecControl side-panel
    # 'Position (Z, Microscope)'/'Current Position X/Y' nodes read 0 in an UNUSED
    # coordinate frame and must NOT be trusted (verified live 2026-07-04).
    _VIDEO_TITLE = "WITec Video Control"

    # --- parameter-tree node names (exact UIA TreeItem captions) -------------
    _Z_NODE = "Position (Z, Microscope) [µm]"   # 'Position (Z, Microscope) [µm]'
    _X_NODE = "Current Position X"
    _Y_NODE = "Current Position Y"
    _GOTO_NODE = "Go to Position"
    _AF_SECTION = "Auto Focus"
    _AF_RANGE_NODE = "Max. Search Range [µm]"
    _AF_CENTER_NODE = "Center [µm]"
    _AF_STEP_NODE = "Step Size Multiplier"
    _AF_MININT_NODE = "Min. Integration Time [s]"
    _AF_MASK_NODE = "Mask"
    _SS_SECTION = "Single Spectrum"
    _SS_ACQ_NODE = "Acq. Single Spectrum"
    _SS_INT_NODE = "Integration Time [s]"
    _SS_ACC_NODE = "Accumulations"
    _STOP_NODE = "Stop"

    # right-panel value editors are TCEdit / TCEditInt / TCEditFloat
    _EDIT_CLASS_RE = re.compile(r"TCEdit")
    _FLOAT_EDIT_CLASS = "TCEditFloat"
    _INT_EDIT_CLASS = "TCEditInt"

    def __init__(self, *, accumulations: int = 5, integration_time_s: float = 1.0,
                 af_range_um: float = 100.0, af_center_um: float = 40.0,
                 af_min_int_s: float = 0.05, af_mask: str = "100;3600",
                 move_timeout_s: float = 60.0, af_timeout_s: float = 120.0,
                 acq_timeout_s: float = 300.0, settle_s: float = 0.4):
        self.accumulations = accumulations
        self.integration_time_s = integration_time_s
        self.af_range_um = af_range_um
        self.af_center_um = af_center_um
        self.af_min_int_s = af_min_int_s
        self.af_mask = af_mask
        self.move_timeout_s = move_timeout_s
        self.af_timeout_s = af_timeout_s
        self.acq_timeout_s = acq_timeout_s
        self.settle_s = settle_s
        self._app = None          # pywinauto Application (uia backend)
        self._win = None          # UIA wrapper for the Control form
        self._hwnd = None         # Control-form HWND (for win32 edit read/write)
        self._w32 = None          # win32 WindowSpecification on _hwnd
        self._video = None        # UIA wrapper for the Video Control (WPF) window
        self._video_hwnd = None   # Video Control HWND

    # --- lifecycle -----------------------------------------------------------
    def connect(self) -> None:
        """Attach (UIA) to the main Control form -- the one TControlForm that
        actually contains the parameter tree (there are decoy 'Control' windows
        with empty trees, e.g. 'Create Point Array')."""
        from pywinauto import Application, Desktop

        self._win = self._find_control_form(Desktop)
        if self._win is None:
            raise RuntimeError(
                "could not find the WITec Control form with the parameter tree "
                "(is WITecControl.exe running with a project open?)")
        self._hwnd = self._win.handle
        # keep an Application handle too, and a win32 view for reading value edits
        self._app = Application(backend="uia").connect(handle=self._hwnd)
        self._w32 = Desktop(backend="win32").window(handle=self._hwnd)
        # the Video Control (WPF) holds the LIVE stage position -- required for reads
        self._video = self._find_video(Desktop)
        if self._video is None:
            raise RuntimeError(
                "WITec Video Control window not found -- it holds the live stage "
                "position (is WITec.MicroscopeControl.App running?)")
        self._video_hwnd = self._video.handle

    def _find_video(self, Desktop):
        """Return the UIA wrapper of the 'WITec Video Control' WPF window, or None."""
        for w in Desktop(backend="uia").windows():
            try:
                if (w.window_text() or "").strip() == self._VIDEO_TITLE:
                    return w
            except Exception:
                continue
        return None

    def _find_control_form(self, Desktop):
        """Return the UIA wrapper of the TControlForm that owns the Z node, or None."""
        for w in Desktop(backend="uia").windows(class_name=self._CONTROL_CLASS):
            try:
                if any((it.window_text() or "") == self._Z_NODE
                       for it in w.descendants(control_type="TreeItem")):
                    return w
            except Exception:
                continue
        return None

    def request_write_access(self) -> bool:
        return True  # no COM write access needed when driving the UI directly

    def release(self) -> None:
        self._app = self._win = self._w32 = None
        self._hwnd = None

    # --- stage / focus -------------------------------------------------------
    def get_software_z(self) -> float:
        """Current microscope SOFTWARE Z (µm), read from the Video Control panel's
        `Microscope Z` -> `S:` readout (the WPF app IS UIA-readable). This is the
        live, trustworthy source; the equivalent of the COM driver's
        `ZAxis.CurrentSoftwarePos`. NOT the WITecControl side-panel
        `Position (Z, Microscope)` node -- that reads 0.000 (an entry field in an
        unused frame), verified live 2026-07-04."""
        v = self._read_labeled_value("Microscope Z", "S:")
        if v is None:
            raise RuntimeError(
                "could not read software Z ('S:') from the Video Control 'Microscope "
                "Z' group")
        return v

    def get_sample_xy(self):
        """Current stage (X, Y) in µm, read from the Video Control `Sample Position`
        -> `X:`/`Y:` readout -- the calibrated Sample frame the point-list CSV uses.
        (Additive to DriverProtocol; the orchestrator commands moves but this gives a
        trustworthy read-back / first-point sanity check.)"""
        x = self._read_labeled_value("Sample Position", "X:")
        y = self._read_labeled_value("Sample Position", "Y:")
        if x is None or y is None:
            raise RuntimeError(
                "could not read Sample X/Y from the Video Control 'Sample Position' "
                "group")
        return (x, y)

    def move_z(self, z: float) -> None:
        """DISABLED pending a verified absolute-Z control.

        The scaffold drove the side-panel `Position (Z, Microscope)` node -- but that
        reads 0.000, not the live 66.09 µm software-Z shown on the Video Control, so
        it is the WRONG node/frame for an absolute set (verified live 2026-07-04).
        Raises rather than risk an unintended Z move. The correct absolute-Z control
        (Video Control 'Microscope Z', or a re-checked tree node) is still TBD."""
        raise NotImplementedError(
            "UI-backend absolute Z move not yet verified -- the side-panel Z node is "
            "not the live software-Z; see STATUS.md 2026-07-04")

    def move_xy(self, x: float, y: float) -> None:
        """DISABLED pending a verified absolute-XY control.

        The scaffold drove the side-panel `Current Position X/Y` + `Go to Position`
        nodes -- but those live in an UNUSED coordinate frame: they read 0 while the
        real Sample position is X≈4655 / Y≈7885 on the Video Control. Writing an
        absolute target there could slew the stage millimetres off the sample
        (verified live 2026-07-04). Raises rather than risk that. The Video Control
        D-pad moves relative-only; a Sample-frame ABSOLUTE go-to must be found and
        verified before this is implemented."""
        raise NotImplementedError(
            "UI-backend absolute XY move not yet verified -- side-panel Go-To is the "
            "wrong coordinate frame (would slew mm off); see STATUS.md 2026-07-04")

    def autofocus(self) -> float:
        """Set the Auto Focus parameters, trigger it, wait, return the focused Z.

        Autofocus must run on background/glass, never on cells (bleaching)."""
        # push AF settings into their section nodes (1:1 with COM AutofocusSettings)
        self._set_section_param(self._AF_SECTION, self._AF_RANGE_NODE, self.af_range_um,
                                self._FLOAT_EDIT_CLASS)
        self._set_section_param(self._AF_SECTION, self._AF_CENTER_NODE, self.af_center_um,
                                self._FLOAT_EDIT_CLASS)
        self._set_section_param(self._AF_SECTION, self._AF_STEP_NODE, 1,
                                self._INT_EDIT_CLASS)
        self._set_section_param(self._AF_SECTION, self._AF_MININT_NODE, self.af_min_int_s,
                                self._FLOAT_EDIT_CLASS)
        # Mask is a string like "100;3600" -> a plain TCEdit
        self._set_section_param(self._AF_SECTION, self._AF_MASK_NODE, self.af_mask, None)
        # trigger the Auto Focus section action (the 'Auto Focus' node carries Invoke)
        self._invoke_node(self._AF_SECTION)
        self._wait_idle(self.af_timeout_s, section=self._AF_SECTION)
        return self.get_software_z()

    # --- acquisition ---------------------------------------------------------
    def acquire(self, name: str) -> None:
        """Ensure Single Spectrum accumulations/integration time, trigger
        acquisition, wait for completion.

        VERIFY LIVE: 'Integration Time [s]' and 'Accumulations' appear multiple
        times in the tree -- _set_section_param scopes them to the Single Spectrum
        section by tree order; confirm the right nodes are hit. Spectrum labelling
        via the 'Sample Name' node is best-effort (COM sets SampleName)."""
        self._set_section_param(self._SS_SECTION, self._SS_INT_NODE,
                                self.integration_time_s, self._FLOAT_EDIT_CLASS)
        self._set_section_param(self._SS_SECTION, self._SS_ACC_NODE,
                                self.accumulations, self._INT_EDIT_CLASS)
        # optional: label the spectrum via the 'Sample Name' node (best-effort)
        try:
            self._set_section_param(None, "Sample Name", name, None)
        except Exception:
            pass
        self._invoke_node(self._SS_ACQ_NODE)
        self._wait_idle(self.acq_timeout_s, section=self._SS_SECTION)

    def save_project(self, name: str, directory: str) -> None:
        """Save the WITec project, or rely on Auto Save Project.

        VERIFY LIVE: no Save node was mapped in the Control tree; Auto Save is the
        assumed path. If a final explicit save is required, map the File-menu / Save
        toolbar action here."""
        # Auto Save is expected to persist each spectrum; a no-op keeps the
        # orchestrator flowing. Left as a mapped-later action rather than a hard
        # failure so dry-runs and Auto-Save setups are not blocked.
        return None

    # --- UIA node helpers ----------------------------------------------------
    def _tree_items(self):
        """All TreeItem wrappers in tree order, as (name, wrapper) pairs."""
        items = []
        for it in self._win.descendants(control_type="TreeItem"):
            try:
                items.append(((it.window_text() or ""), it))
            except Exception:
                items.append(("", it))
        return items

    def _node(self, name: str):
        """First TreeItem whose caption == name (raises if absent)."""
        for nm, it in self._tree_items():
            if nm == name:
                return it
        raise LookupError(f"parameter node not found in Control tree: {name!r}")

    def _node_in_section(self, section: str, name: str):
        """The first TreeItem named `name` that appears AFTER the `section` node in
        tree order -- disambiguates repeated captions (e.g. the Single Spectrum
        'Integration Time [s]' vs the many others). If section is None, first match."""
        items = self._tree_items()
        start = 0
        if section is not None:
            start = None
            for i, (nm, _it) in enumerate(items):
                if nm == section:
                    start = i + 1
                    break
            if start is None:
                raise LookupError(f"section node not found: {section!r}")
        for nm, it in items[start:]:
            if nm == name:
                return it
        raise LookupError(f"node {name!r} not found after section {section!r}")

    def _select_node(self, name: str) -> None:
        """SelectionItemPattern.select() on a node -- pure navigation, surfaces its
        value in the right-panel editor. No motion / no acquisition."""
        self._node(name).select()

    def _invoke_node(self, name: str) -> None:
        """Trigger an action node: try InvokePattern, else fall back to select+Enter
        (some action nodes, e.g. `Go to Position`, expose no Invoke pattern)."""
        node = self._node(name)
        try:
            node.iface_invoke.Invoke()
            return
        except Exception:
            pass
        node.select()
        time.sleep(self.settle_s)
        node.type_keys("{ENTER}")

    def _set_section_param(self, section, node_name, value, prefer_class):
        """Select a (section-scoped) value node and write `value` into its
        right-panel editor."""
        node = (self._node_in_section(section, node_name)
                if section is not None else self._node(node_name))
        node.select()
        time.sleep(self.settle_s)
        self._write_edit(value, prefer_class=prefer_class)

    # --- Video Control (WPF) live-readout helpers ----------------------------
    def _video_group(self, name):
        """The Video Control GroupBox with the given caption (e.g. 'Sample
        Position', 'Microscope Z')."""
        for c in self._video.descendants():
            try:
                if (c.friendly_class_name() == "GroupBox"
                        and (c.window_text() or "").strip() == name):
                    return c
            except Exception:
                pass
        raise LookupError(f"Video Control group not found: {name!r}")

    def _read_labeled_value(self, group_name, label):
        """Read the numeric value on the same row as `label` ('S:', 'X:', 'Y:', ...)
        inside a Video Control group. Pairs value-to-label by row (vertical center)
        and drops the right-edge increment ('0') boxes, so it is robust to the
        group's exact layout. Returns float or None."""
        g = self._video_group(group_name)
        gr = g.rectangle()
        label_cy = None
        floats = []  # (row_center_y, value)
        for c in g.descendants(control_type="Text"):
            t = (c.window_text() or "").strip()
            r = c.rectangle()
            cx = (r.left + r.right) // 2
            cy = (r.top + r.bottom) // 2
            if t == label:
                label_cy = cy
            v = _parse_float(t)
            # keep numeric readouts; exclude the small '0' step boxes at the right edge
            if v is not None and cx < gr.right - 25:
                floats.append((cy, v))
        if label_cy is None or not floats:
            return None
        # the value whose row is closest to the label's row
        floats.sort(key=lambda p: abs(p[0] - label_cy))
        return floats[0][1]

    # --- win32 right-panel value-edit helpers --------------------------------
    def _right_panel_edits(self):
        """Fresh win32 scan of the Control form's right-panel editors:
        list of (class_name, control_id, text)."""
        out = []

        def rec(w):
            try:
                cls = w.class_name()
            except Exception:
                cls = ""
            if self._EDIT_CLASS_RE.search(cls):
                try:
                    txt = w.window_text()
                except Exception:
                    txt = ""
                try:
                    cid = w.control_id()
                except Exception:
                    cid = None
                out.append((cls, cid, txt, w))
            try:
                for c in w.children():
                    rec(c)
            except Exception:
                pass

        rec(self._w32)
        return out

    def _read_float_edit(self):
        """Parse the visible right-panel float value (µm). Prefers a TCEditFloat,
        falls back to the first edit whose text parses as a float. Returns None if
        nothing numeric is showing (UI likely locked)."""
        edits = self._right_panel_edits()
        # prefer the dedicated float editor
        for cls, _cid, txt, _w in edits:
            if cls == self._FLOAT_EDIT_CLASS:
                v = _parse_float(txt)
                if v is not None:
                    return v
        # fallback: any edit whose text is a bare number
        for _cls, _cid, txt, _w in edits:
            v = _parse_float(txt)
            if v is not None:
                return v
        return None

    def _write_edit(self, value, prefer_class=None) -> None:
        """Write `value` into the right-panel editor (prefer a specific class, e.g.
        TCEditFloat) and commit with Enter.

        VERIFY LIVE: while the UI is LOCKED this write is silently ignored. Confirm
        the value sticks (read it back) before relying on it."""
        edits = self._right_panel_edits()
        target = None
        if prefer_class is not None:
            for cls, _cid, _txt, w in edits:
                if cls == prefer_class:
                    target = w
                    break
        if target is None:
            # fall back to the last edit (rightmost/most-recently-surfaced value)
            if not edits:
                raise RuntimeError("no right-panel value editor is visible to write to")
            target = edits[-1][3]
        text = _fmt(value)
        try:
            target.set_edit_text(text)
        except Exception:
            target.set_text(text)
        target.type_keys("{ENTER}")

    # --- idle / busy ---------------------------------------------------------
    def _wait_idle(self, timeout_s: float, section=None, poll_s: float = 0.2) -> None:
        """Block until the relevant action finishes, by polling a `Stop` node's
        enabled state (enabled == a sequencer/action is running). Waits briefly for
        the action to *start* first, since the trigger is not instantaneous.

        VERIFY LIVE: (1) every section has its own `Stop` node -- confirm the
        section-scoped one is the right busy signal; (2) confirm the polarity
        (enabled==busy). Mirrors the COM driver's ActiveSequencer wait."""
        try:
            stop = self._node_in_section(section, self._STOP_NODE)
        except LookupError:
            stop = self._node(self._STOP_NODE)
        t0 = time.monotonic()
        # wait for the action to start (Stop becomes enabled)
        while not _is_enabled(stop):
            if time.monotonic() - t0 > 2.0:
                return  # nothing started -> treat as already idle
            time.sleep(0.05)
        # wait for it to finish (Stop disabled again)
        while _is_enabled(stop):
            if time.monotonic() - t0 > timeout_s:
                raise TimeoutError(
                    f"WITec action did not finish within {timeout_s}s "
                    f"(section={section!r})")
            time.sleep(poll_s)


# --- module-level small helpers ---------------------------------------------
def _parse_float(txt):
    """Parse a WITec Video-Control coordinate string ('0.000', '66,09', '-636,1') to float, or None.

    These values are physical stage/scan coordinates (small µm/step values), NEVER thousands-grouped, and
    the WITec software is a German vendor: on a comma-decimal Windows locale the UI renders '66,09' µm. So
    a lone comma is a DECIMAL separator, not a thousands separator. The previous blanket ``replace(',','')``
    turned '66,09' into 6609.0 — a 1000x error that poisons z_start / the Z safety window / the focus
    surface. When BOTH separators appear, the rightmost is the decimal and the other groups thousands.
    """
    if txt is None:
        return None
    s = str(txt).strip()
    if not s:
        return None
    has_dot, has_comma = "." in s, "," in s
    if has_dot and has_comma:
        if s.rfind(",") > s.rfind("."):        # '1.234,56' → European: comma is the decimal
            s = s.replace(".", "").replace(",", ".")
        else:                                  # '1,234.56' → comma groups thousands
            s = s.replace(",", "")
    elif has_comma:
        s = s.replace(",", ".") if s.count(",") == 1 else s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        m = re.search(r"[-+]?\d*[.]?\d+", s)
        return float(m.group()) if m else None


def _fmt(value):
    """Format a value for a VCL edit: ints stay integer-looking, floats trimmed."""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value) if value != int(value) else str(int(value))
    return str(value)


def _is_enabled(node) -> bool:
    """Best-effort UIA is-enabled for a TreeItem wrapper."""
    try:
        return bool(node.is_enabled())
    except Exception:
        try:
            return bool(node.element_info.enabled)
        except Exception:
            return False
