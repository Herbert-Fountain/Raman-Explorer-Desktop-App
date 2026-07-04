# READ-ONLY: for key parameter TreeItems in the Control form, discover WHERE the
# editable/readable value lives (ValuePattern on the item? a child Edit/Text?) and
# read the current value -- so get_software_z() and the setters target the right
# element. Also read is_enabled() on the action 'Stop' items (idle signal).
# Passive: no input, no state change. Safe with COM remote access on.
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

CONTROL_HWND = 180553090
WANT = ("Position (Z, Microscope)", "Current Position X", "Current Position Y",
        "Go to Position", "Max. Search Range", "Center [µm]", "Step Size Multiplier",
        "Min. Integration Time", "Mask", "Acq. Single Spectrum", "Auto Focus",
        "Integration Time [s]", "Accumulations", "Move Z Microscope", "Distance [µm]")

def describe(el, indent="      "):
    """Best-effort: pull name, control type, legacy MSAA value, ValuePattern,
    enabled state, and available invoke/value patterns for a uia wrapper."""
    info = {}
    try: info["name"] = el.window_text()
    except Exception: info["name"] = "?"
    try: info["type"] = el.friendly_class_name()
    except Exception: info["type"] = "?"
    try: info["enabled"] = el.is_enabled()
    except Exception: info["enabled"] = "?"
    # legacy MSAA value
    try:
        lp = el.legacy_properties()
        info["legacy_value"] = lp.get("Value")
        info["legacy_name"] = lp.get("Name")
    except Exception as e:
        info["legacy_value"] = f"<err {str(e)[:30]}>"
    # ValuePattern
    try:
        info["value_pattern"] = el.iface_value.CurrentValue
    except Exception:
        info["value_pattern"] = None
    # which patterns are supported
    pats = []
    for p in ("iface_value", "iface_invoke", "iface_toggle", "iface_selection_item",
              "iface_expand_collapse", "iface_range_value"):
        try:
            getattr(el, p)
            pats.append(p.replace("iface_", ""))
        except Exception:
            pass
    info["patterns"] = ",".join(pats) or "-"
    emit(f"{indent}name={info['name']!r} type={info['type']} enabled={info['enabled']} "
         f"legacyVal={info['legacy_value']!r} valPat={info['value_pattern']!r} "
         f"pats=[{info['patterns']}]")

def main():
    from pywinauto import Application
    app = Application(backend="uia").connect(handle=CONTROL_HWND)
    win = app.window(handle=CONTROL_HWND)
    emit(f"===== value/pattern probe of Control form (hwnd {CONTROL_HWND}) =====")
    desc = list(win.descendants())
    emit(f"total UIA descendants: {len(desc)}")
    for el in desc:
        try:
            nm = el.window_text() or ""
        except Exception:
            nm = ""
        if any(w in nm for w in WANT):
            emit(f"\n>>> TreeItem/element matched: {nm!r}")
            describe(el, indent="      self:  ")
            # look at children (value often a child Edit/Text/Spinner)
            try:
                kids = el.children()
            except Exception:
                kids = []
            for k in kids[:6]:
                describe(k, indent="        child: ")
    with open("uivals_out.txt", "w", encoding="utf-8") as f:
        f.write(_LOG.getvalue())

if __name__ == "__main__":
    main()
