"""Rendering a widget to an image. grab() and render(QImage), both platforms, with and without loaded fonts.
Usage: s2_render.py windows|offscreen|offscreen_fonts|windows_scale1
Writes s2_<tag>_grab.png, s2_<tag>_render.png, and prints font facts."""
import os, sys, json
tag = sys.argv[1]
if tag.startswith("offscreen"):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
else:
    os.environ["QT_QPA_PLATFORM"] = "windows"
if tag == "windows_scale1":
    os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
import numpy as np
from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QFont, QFontDatabase, QFontInfo, QFontMetrics, QImage, QPainter
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QStyleFactory
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
app = QApplication([])
print("=== tag", tag, "platform", app.platformName(), "style", app.style().objectName(), "available styles", QStyleFactory.keys())
print("default app font:", app.font().family(), app.font().pointSizeF(), "resolved:", QFontInfo(app.font()).family(), QFontInfo(app.font()).pixelSize())
print("font families known:", len(QFontDatabase.families()), QFontDatabase.families()[:8])
if tag == "offscreen_fonts":
    ids = []
    for f in (r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\segoeuib.ttf"):
        ids.append(QFontDatabase.addApplicationFont(f))
    print("addApplicationFont ids", ids, "families now", QFontDatabase.families()[:8])
    # the app-wide font must also be set, or a widget with no explicit family stays on the fake default
    app.setFont(QFont("Segoe UI", 9))
    print("app font after setFont:", QFontInfo(app.font()).family())


def facts(fam, pt=9, txt="Add Saved Wells"):
    f = QFont(fam, pt)
    fi = QFontInfo(f)
    fm = QFontMetrics(f)
    return dict(asked=fam, got=fi.family(), exact=fi.exactMatch(), px=fi.pixelSize(), adv=fm.horizontalAdvance(txt), h=fm.height(), asc=fm.ascent(), W_adv=fm.horizontalAdvance("W"), i_adv=fm.horizontalAdvance("i"))


for fam in ("Arial", "Segoe UI", "NoSuchFontAtAll"):
    print("  font facts", facts(fam))
print("  default QFont facts", facts(app.font().family()))

from sidebar_sample import build
win, scroll, root = build(seed_defects=False)
win.resize(1366, 768)
win.setAttribute(Qt.WA_DontShowOnScreen, True)
win.show()
for _ in range(20):
    app.processEvents()
print("visible", win.isVisible(), "exposed", win.windowHandle().isExposed(), "dpr", win.devicePixelRatioF(), "size", win.size().toTuple())
if app.platformName() == "windows":
    import ctypes
    print("IsWindowVisible", ctypes.windll.user32.IsWindowVisible(int(win.winId())))
pm = win.grab()
fn1 = f"s2_{tag}_grab.png"
pm.save(fn1, "PNG")
print("grab:", pm.width(), "x", pm.height(), "dpr", pm.devicePixelRatio())
# render into a QImage at device resolution
dpr = win.devicePixelRatioF()
img = QImage(int(win.width() * dpr), int(win.height() * dpr), QImage.Format_RGB32)
img.setDevicePixelRatio(dpr)
img.fill(0)
win.render(img)
fn2 = f"s2_{tag}_render.png"
img.save(fn2, "PNG")
print("render:", img.width(), "x", img.height())
# grab of only the sidebar, the piece worth reading
pm2 = scroll.grab()
pm2.save(f"s2_{tag}_sidebar.png", "PNG")


def as_np(im):
    im = im.convertToFormat(QImage.Format_RGB32)
    return np.frombuffer(im.constBits(), np.uint8).reshape(im.height(), im.bytesPerLine() // 4, 4)[..., :3].copy()


a = as_np(pm.toImage())
b = as_np(img)
same = a.shape == b.shape
print("grab vs render same shape", same, "max diff", int(np.abs(a.astype(int) - b.astype(int)).max()) if same else None,
      "pct differing", round(float((a != b).any(axis=2).mean() * 100), 3) if same else None)
# ink test: is there real text in the sidebar? count dark pixels inside the first buttons
btn = root.findChild(QPushButton, "btn_add_saved_wells")
print("button text width", QFontMetrics(btn.font()).horizontalAdvance(btn.text()), "button size", btn.size().toTuple(), "button font", QFontInfo(btn.font()).family())
crop = btn.grab().toImage()
ca = as_np(crop).astype(int)
bg = np.median(ca.reshape(-1, 3), axis=0)
print("button: pixels differing from background by >60:", int((np.abs(ca - bg).sum(axis=2) > 60).sum()), "of", ca.shape[0] * ca.shape[1])
g = scroll.grab().toImage()
print("sidebar size", g.width(), g.height())
# never shown: does grab work without show?
w2 = QPushButton("Never Shown Button")
w2.resize(200, 40)
pmx = w2.grab()
print("grab on a never-shown widget:", pmx.width(), pmx.height())
win.close()
app.processEvents()
