# READ-ONLY: can we recover the TTreeView node text (and Messages list rows) via
# the UIA/MSAA layer, since win32 TVM_GETITEM returned empty (callback text)?
# Passive: reads names only, no input, safe with COM remote access still on.
import sys, io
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

CONTROL_HWND = 180553090   # main TControlForm "Control"
MESSAGES_HWND = 9963050    # TMessageForm "Messages"

def dump_uia(hwnd, label, max_items=120):
    from pywinauto import Application
    try:
        app = Application(backend="uia").connect(handle=hwnd)
        win = app.window(handle=hwnd)
    except Exception as e:
        emit(f"[{label}] uia connect failed: {str(e)[:80]}")
        return
    emit(f"\n===== UIA dump of {label} (hwnd {hwnd}) =====")
    n = 0
    try:
        for c in win.descendants():
            try:
                ctype = c.friendly_class_name()
            except Exception:
                ctype = "?"
            try:
                name = (c.window_text() or "").strip()
            except Exception:
                name = ""
            # only surface things with a name or that are tree/list/edit-ish
            if name or ctype in ("TreeItem", "ListItem", "Edit", "ComboBox",
                                 "DataItem", "Text", "Button"):
                emit(f"  [{ctype}] {name[:60]!r}")
                n += 1
            if n >= max_items:
                emit("  ... (truncated)")
                break
    except Exception as e:
        emit(f"  descendants() failed: {str(e)[:80]}")
    emit(f"  ({n} named/interesting UIA elements)")

if __name__ == "__main__":
    dump_uia(CONTROL_HWND, "Control form")
    dump_uia(MESSAGES_HWND, "Messages form")
    with open("uiread_out.txt", "w", encoding="utf-8") as f:
        f.write(_LOG.getvalue())
