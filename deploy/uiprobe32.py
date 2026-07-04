# win32-backend feasibility probe for WITec Control SIX.
# Question: does the classic Win32 message layer expose real native controls
# (Edit / Static / SysTreeView32 / ...) on the *acquisition* window, or is the UI
# opaque (custom-drawn / WPF single-HWND) like UIA already showed?
#
# v2: enumerate every top-level window grouped by OWNING PROCESS (not by title),
# so we can't miss the main WITecControl.exe window, and can tell Delphi/VCL
# (native child HWNDs -> automatable) apart from WPF (one HwndWrapper HWND, opaque).
import sys, io
from collections import Counter
import win32gui, win32process, psutil
from pywinauto import Desktop

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

_LOG = io.StringIO()
def emit(line=""):
    _LOG.write(line + "\n")
    try:
        sys.stdout.write(line + "\n")
    except Exception:
        sys.stdout.write(line.encode("ascii", "replace").decode("ascii") + "\n")

REAL = {
    "Edit": "Edit", "RichEdit20W": "Edit", "RichEdit50W": "Edit", "TEdit": "Edit",
    "TMemo": "Edit",
    # WITec's custom VCL edit/combo subclasses (the ones that actually hold values):
    "TCEdit": "Edit", "TCEditInt": "Edit", "TCEditFloat": "Edit", "TCMemo": "Edit",
    "TComboBox": "ComboBox", "TCComboBox": "ComboBox", "TColorBox": "ComboBox",
    "TListBox": "ListBox",
    "Static": "Static", "TStaticText": "Static", "TLabel": "Static", "TCLabel": "Static",
    "SysTreeView32": "TreeView", "TTreeView": "TreeView", "TCTreeView": "TreeView",
    "SysListView32": "ListView", "TListView": "ListView", "TCListView": "ListView",
    "ListBox": "ListBox", "ComboBox": "ComboBox", "ComboLBox": "ComboBox",
    "Button": "Button", "TButton": "Button", "TCheckBox": "CheckBox",
    "TGroupButton": "Button", "TCRadioGroup": "RadioGroup",
    "msctls_trackbar32": "Slider", "TTrackBar": "Slider",
    "SysTabControl32": "Tab", "TPageControl": "Tab", "msctls_updown32": "UpDown",
    "TTabControl": "Tab",
}

def procname(pid):
    try:
        return psutil.Process(pid).name()
    except Exception:
        return f"pid{pid}?"

def dump(win, depth, out, classes):
    try:
        cls = win.class_name() or ""
    except Exception:
        cls = "<?>"
    try:
        txt = (win.window_text() or "").strip()
    except Exception:
        txt = ""
    classes[cls] += 1
    tag = REAL.get(cls, "")
    if depth <= 5 or tag:
        out.append("  " * depth + f"[{cls}] {('<'+tag+'> ') if tag else ''}{txt[:45]!r}")
    try:
        for c in win.children():
            dump(c, depth + 1, out, classes)
    except Exception:
        pass

def main():
    # Map every visible top-level window to its owning process.
    tops = []  # (hwnd, pid, pname, title, cls)
    def cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
        except Exception:
            pid = -1
        pn = procname(pid)
        title = win32gui.GetWindowText(hwnd)
        cls = win32gui.GetClassName(hwnd)
        tops.append((hwnd, pid, pn, title, cls))
    win32gui.EnumWindows(cb, None)

    witec = [t for t in tops if "witec" in t[2].lower()]
    emit(f"visible top-level windows total: {len(tops)}; owned by WITec processes: {len(witec)}")
    by_proc = Counter(t[2] for t in witec)
    emit("WITec processes with visible top-level windows:")
    for pn, n in by_proc.most_common():
        emit(f"    {n:3d}  {pn}")

    dtop = Desktop(backend="win32")
    grand = Counter()
    for hwnd, pid, pn, title, cls in witec:
        emit(f"\n=== [{pn} pid {pid}] class={cls!r} title={title[:55]!r} hwnd={hwnd} ===")
        try:
            w = dtop.window(handle=hwnd)
        except Exception as e:
            emit(f"    (could not wrap: {str(e)[:60]})")
            continue
        classes = Counter()
        out = []
        dump(w, 0, out, classes)
        for ln in out[:100]:
            emit(ln)
        if len(out) > 100:
            emit(f"  ... ({len(out)-100} more lines suppressed)")
        emit("  -- class histogram --")
        for c, n in classes.most_common(25):
            mark = f"  <<< REAL:{REAL[c]}" if c in REAL else ""
            emit(f"    {n:4d}  {c}{mark}")
        grand.update(classes)

    emit("\n===== VERDICT =====")
    total = sum(grand.values())
    edits = sum(n for c, n in grand.items() if REAL.get(c) == "Edit")
    trees = sum(n for c, n in grand.items() if REAL.get(c) in ("TreeView", "ListView"))
    statics = sum(n for c, n in grand.items() if REAL.get(c) == "Static")
    buttons = sum(n for c, n in grand.items() if REAL.get(c) == "Button")
    real_hits = {c: n for c, n in grand.items() if c in REAL}
    emit(f"total child controls seen across WITec windows (win32): {total}")
    emit(f"distinct win32 classes: {len(grand)}")
    emit(f"Buttons={buttons}  Edit/Memo={edits}  Tree/List={trees}  Static/Label={statics}")
    emit(f"named real controls: {real_hits if real_hits else 'NONE'}")
    if edits or trees:
        emit("=> VIABLE: win32 exposes real editable/tree controls -> bridge feasible.")
    elif total <= len(witec) * 2:
        emit("=> OPAQUE: WITec top-level windows have ~no child HWNDs "
             "(WPF/custom-drawn) -> win32 sees the same wall as UIA.")
    else:
        emit("=> PARTIAL: some native controls but no Edit/Tree "
             "(likely only dialogs, not the acquisition surface).")

    with open("uiprobe32_out.txt", "w", encoding="utf-8") as f:
        f.write(_LOG.getvalue())

if __name__ == "__main__":
    main()
