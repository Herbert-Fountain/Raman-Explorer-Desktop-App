"""The placement audit, on a sample form in a hidden window: can each control be reached, and is its text cut off?

Text needs real fonts, and offscreen has none until files are loaded, so those tests load them. A form with one
seeded defect has to turn exactly that control red, and the clean form has to stay green, or a red row means nothing.
"""
import json
import os
import subprocess
import sys

import numpy as np
import pytest
from PIL import Image
from qtpy.QtCore import QPoint, Qt
from qtpy.QtGui import QFontDatabase
from qtpy.QtWidgets import (QAbstractButton, QApplication, QCheckBox, QComboBox, QDialog, QGroupBox, QLabel, QLineEdit,
                            QListWidget, QPushButton, QRadioButton, QScrollArea, QSlider, QSpinBox, QTabBar,
                            QTableWidget, QToolBar, QToolButton, QVBoxLayout, QWidget)

import raman
from raman.app.zoom_eval import placement

CHILD_ENV = {**os.environ, "PYTHONPATH": os.path.dirname(os.path.dirname(raman.__file__))}
COLUMN = {"too_long": "clipped", "hidden": "hidden", "covered": "covered_by", "clipped_label": "clipped",
          "clipped_combo": "clipped"}
SEEDED_CONTROL = {"too_long": "btn_export", "hidden": "btn_apply", "covered": "btn_apply",
                  "clipped_label": "lbl_status", "clipped_combo": "cmb_blend"}


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def real_fonts(_app):
    """Fonts a text check can trust, on any platform, and the process left as it was afterwards."""
    font, ids = QApplication.font(), placement.load_real_fonts()
    if not QFontDatabase.families():
        pytest.skip("this machine has no font files to load")
    yield
    for font_id in ids:
        QFontDatabase.removeApplicationFont(font_id)
    QApplication.setFont(font)


def _hidden_window(root, size=None):
    """Show ``root`` the one way a harness may: flagged, so it never reaches the real screen."""
    root.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    if size is not None:
        root.resize(*size)
    root.show()
    QApplication.processEvents()
    return root


@pytest.fixture
def shown(real_fonts):
    """Shows what it is given, hidden, and closes it after the test."""
    windows = []

    def show(root, size=None):
        windows.append(root)
        return _hidden_window(root, size)
    yield show
    for root in windows:
        root.close()
    QApplication.processEvents()


@pytest.fixture
def seeded_form(shown):
    return lambda defect=None: shown(placement.sample_form(defect))


@pytest.fixture
def fake_font_form(seeded_form, monkeypatch):
    """The form with the seeded clipped label, in a process whose font database is empty, as offscreen's is with no
    files loaded. The child-process test below takes the real empty database, where only a Windows machine has one."""
    form = seeded_form("clipped_label")
    monkeypatch.setattr(QFontDatabase, "families", staticmethod(lambda *a: []))
    return form


def _row(rows, name):
    hits = [r for r in rows if r["name"] == name]
    assert len(hits) == 1, f"{name}: {len(hits)} rows"
    return hits[0]


# ---- the seeded defects -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("defect", ["too_long", "hidden", "covered", "clipped_label", "clipped_combo"])
def test_audit_catches_each_seeded_defect(seeded_form, defect):
    rows = placement.audit(seeded_form(defect))
    assert any(r[COLUMN[defect]] for r in rows)


@pytest.mark.parametrize("defect", list(COLUMN))
def test_a_seeded_defect_turns_only_its_own_control_red(seeded_form, defect):
    rows = placement.audit(seeded_form(defect))
    assert [r["name"] for r in rows if r["problems"]] == [SEEDED_CONTROL[defect]]
    assert _row(rows, SEEDED_CONTROL[defect])[COLUMN[defect]]


def test_the_clean_form_stays_green(seeded_form):
    rows = placement.audit(seeded_form(None))
    assert len(rows) >= 6
    assert [(r["name"], r["problems"]) for r in rows if r["problems"]] == []
    for column in set(COLUMN.values()):
        assert not any(r[column] for r in rows), column


def test_a_clipped_control_gives_both_widths(seeded_form):
    row = _row(placement.audit(seeded_form("too_long")), "btn_export")
    assert row["text_need"] > row["text_have"] > 0 and row["clipped"] is True


def test_a_covered_control_names_its_cover(seeded_form):
    row = _row(placement.audit(seeded_form("covered")), "btn_apply")
    assert "A Note" in row["covered_by"]


def test_a_hidden_control_has_no_position(seeded_form):
    row = _row(placement.audit(seeded_form("hidden")), "btn_apply")
    assert row["hidden"] is True and row["rect"] is None and row["reachable"] is False
    assert row["clipped"] is None and row["covered_by"] is None


def test_a_row_has_every_column(seeded_form):
    wanted = {"name", "text", "hidden", "rect", "below_fold", "scroll_needed", "reachable", "covered_by", "text_need",
              "text_have", "clipped"}
    rows = placement.audit(seeded_form(None))
    assert all(wanted <= set(r) for r in rows)
    json.dumps(rows)
    assert _row(rows, "btn_export")["text"] == "Export TIFF"
    assert _row(rows, "cmb_blend")["text"] == "Screen"
    assert _row(rows, "sld_contrast")["hidden"] is False


# ---- the fold ---------------------------------------------------------------------------------------------------

def test_a_control_below_the_fold_is_reachable_by_scrolling(seeded_form):
    form = seeded_form(None)
    rows = placement.audit(form)
    low, high = _row(rows, "btn_last"), _row(rows, "btn_export")
    assert low["below_fold"] is True and low["scroll_needed"] > 0 and low["reachable"] is True
    assert not low["problems"], "below the fold alone is not a defect: a sidebar scrolls"
    assert high["below_fold"] is False and high["scroll_needed"] == 0 and high["reachable"] is True
    area, button = form.findChild(QScrollArea), form.findChild(QPushButton, "btn_last")
    area.verticalScrollBar().setValue(low["scroll_needed"])
    assert button.mapTo(area.viewport(), QPoint(0, button.height())).y() == area.viewport().height(), "just whole"


def test_the_fold_is_read_from_the_top_and_the_bars_are_put_back(seeded_form):
    form = seeded_form(None)
    bar = form.findChild(QScrollArea).verticalScrollBar()
    at_top = placement.audit(form)
    bar.setValue(bar.maximum())
    assert bar.value() > 0
    scrolled = placement.audit(form)
    assert bar.value() == bar.maximum()
    assert [r["below_fold"] for r in scrolled] == [r["below_fold"] for r in at_top]
    assert [r["rect"] for r in scrolled] == [r["rect"] for r in at_top]


def test_one_rows_scrolling_does_not_move_the_next(seeded_form):
    form = seeded_form(None)
    alone = _row(placement.audit(form, names=["btn_export"]), "btn_export")
    after_a_scroll = _row(placement.audit(form, names=["btn_last", "btn_export"]), "btn_export")
    assert after_a_scroll["rect"] == alone["rect"] and after_a_scroll["below_fold"] is False


def _tall_form(height):
    root = QWidget()
    layout = QVBoxLayout(root)
    area = QScrollArea()
    area.setWidgetResizable(True)
    layout.addWidget(area)
    content = QWidget()
    inner = QVBoxLayout(content)
    area.setWidget(content)
    tall = QPushButton("Tall")
    tall.setObjectName("btn_tall")
    tall.setFixedHeight(height)
    inner.addWidget(tall)
    return root


def test_a_control_taller_than_its_viewport_is_not_reachable(shown):
    rows = placement.audit(shown(_tall_form(900), (300, 300)))
    row = _row(rows, "btn_tall")
    assert row["reachable"] is False and row["problems"]


def test_a_form_wider_than_its_box_cannot_show_its_controls(shown):
    """Measured on the first native run of the sample form: one long combo item widened the whole sidebar past its
    viewport, and every control that followed the layout's width ran under the edge."""
    root = _tall_form(30)
    root.findChild(QPushButton).setMinimumWidth(600)
    row = _row(placement.audit(shown(root, (300, 300))), "btn_tall")
    assert row["below_fold"] is True and row["reachable"] is False


def test_a_control_past_the_window_with_no_scroll_area_is_not_reachable(shown):
    root = QWidget()
    off = QPushButton("Off", root)
    off.setObjectName("btn_off")
    off.setGeometry(280, 280, 60, 30)
    row = _row(placement.audit(shown(root, (300, 300))), "btn_off")
    assert row["below_fold"] is True and row["reachable"] is False and row["problems"]
    assert row["rect"] == (280, 280, 60, 30) and row["visible"] == (280, 280, 20, 20)


# ---- text -------------------------------------------------------------------------------------------------------

def test_audit_skips_text_when_fonts_are_fake(fake_font_form):
    rows = placement.audit(fake_font_form)
    assert all(r["clipped"] is None for r in rows)
    assert all(r["text_need"] is None and r["text_have"] is None for r in rows)
    assert "fake" in _row(rows, "lbl_status")["text_what"], "it has to say so, or a blank column reads as a pass"


@pytest.mark.skipif(sys.platform != "win32", reason="elsewhere offscreen finds the system's fonts")
def test_offscreen_with_no_font_files_really_reads_as_fake():
    code = ("import os; os.environ['QT_QPA_PLATFORM'] = 'offscreen'\n"
            "from qtpy.QtCore import Qt\n"
            "from qtpy.QtWidgets import QApplication\n"
            "from raman.app.zoom_eval import placement\n"
            "app = QApplication([])\n"
            "form = placement.sample_form('clipped_label')\n"
            "form.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)\n"
            "form.show(); app.processEvents()\n"
            "rows = placement.audit(form)\n"
            "raise SystemExit(0 if all(r['clipped'] is None for r in rows) else 3)\n")
    assert subprocess.run([sys.executable, "-B", "-c", code], env=CHILD_ENV, timeout=120).returncode == 0


def test_a_rich_text_label_is_measured_without_its_tags(shown):
    root = QWidget()
    label = QLabel("<b><span style='color:#ff0000'>Short</span></b>", root)
    label.setObjectName("lbl_rich")
    label.setGeometry(10, 10, 120, 24)
    row = _row(placement.audit(shown(root, (200, 100))), "lbl_rich")
    assert row["clipped"] is False and row["text_need"] < 120


def test_a_wrapped_label_is_judged_on_its_height(shown):
    root = QWidget()
    label = QLabel("Several words that take more than one line at this width " * 2, root)
    label.setObjectName("lbl_wrap")
    label.setWordWrap(True)
    label.setGeometry(10, 10, 120, 24)
    row = _row(placement.audit(shown(root, (200, 100))), "lbl_wrap")
    assert row["clipped"] is True and "height" in row["text_what"]


def test_a_shortcut_mark_is_not_measured_as_a_letter(shown):
    root = QWidget()
    button = QPushButton("Save && &Close", root)    # Qt draws this as "Save & Close"
    button.setObjectName("btn_marks")
    button.setGeometry(10, 10, 280, 30)
    row = _row(placement.audit(shown(root, (300, 60))), "btn_marks")
    assert row["text_need"] == button.fontMetrics().horizontalAdvance("Save & Close")


@pytest.mark.parametrize("make", [
    lambda: QCheckBox("Show The Scale Bar On Every Panel"),
    lambda: QRadioButton("Show The Scale Bar On Every Panel"),
    lambda: QToolButton(text="Show The Scale Bar On Every Panel"),
    lambda: QLineEdit("Show The Scale Bar On Every Panel"),
    lambda: QGroupBox("Show The Scale Bar On Every Panel"),
    lambda: QSpinBox(suffix=" Micrometers Across Every Panel"),
], ids=["check", "radio", "tool", "edit", "group", "spin"])
def test_each_kind_of_control_can_read_clipped(shown, make):
    root = QWidget()
    control = make()
    control.setParent(root)
    control.setObjectName("control")
    control.setGeometry(10, 10, 70, 30)
    row = _row(placement.audit(shown(root, (200, 60))), "control")
    assert row["clipped"] is True and row["text_need"] > row["text_have"]


def test_a_spin_box_gets_one_row_and_not_its_inner_edit(shown):
    root = QWidget()
    spin = QSpinBox(root)
    spin.setObjectName("spn_gap")
    spin.setGeometry(10, 10, 120, 26)
    assert spin.findChild(QLineEdit).objectName().startswith("qt_"), "the control: Qt's inner edit is named"
    rows = placement.audit(shown(root, (200, 60)))
    assert [r["name"] for r in rows] == ["spn_gap"] and rows[0]["clipped"] is False


def test_a_list_wider_than_its_box_is_clipped(shown):
    root = QWidget()
    listing = QListWidget(root)
    listing.setObjectName("lst_wells")
    listing.addItem("A very long well name that will not fit in this box at all, not even close")
    listing.setGeometry(10, 10, 120, 80)
    row = _row(placement.audit(shown(root, (200, 120))), "lst_wells")
    assert row["clipped"] is True and row["text_need"] > row["text_have"]


# ---- which controls ---------------------------------------------------------------------------------------------

def test_names_limits_the_rows(seeded_form):
    rows = placement.audit(seeded_form(None), names=["btn_export", "cmb_blend"])
    assert [r["name"] for r in rows] == ["btn_export", "cmb_blend"]


def test_a_name_that_is_gone_raises_rather_than_passing(seeded_form):
    with pytest.raises(AssertionError, match="btn_renamed"):
        placement.audit(seeded_form(None), names=["btn_renamed"])


def test_qts_own_internals_get_no_row(shown):
    """A scroll bar, an editable combo's line edit, a line edit's clear button, a tab bar's scroll and close buttons, a
    tool bar's action button and a table's corner: each measured, and none is the app's to name."""
    combo = QComboBox(editable=True)
    edit = QLineEdit("0.35")
    edit.setClearButtonEnabled(True)
    tabs = QTabBar(tabsClosable=True)
    for i in range(20):
        tabs.addTab(f"Tab {i}")
    tools = QToolBar()
    tools.addAction("Export")
    root = QWidget()
    layout = QVBoxLayout(root)
    for name, w in (("cmb", combo), ("edit", edit), ("tabs", tabs), ("tools", tools), ("spin", QSpinBox()),
                    ("table", QTableWidget(2, 2)), ("area", QScrollArea())):
        w.setObjectName(name)
        layout.addWidget(w)
    rows = placement.audit(shown(root, (300, 400)))
    assert combo.findChild(QLineEdit) and edit.findChild(QToolButton), "the control: Qt's internals exist"
    assert tabs.findChildren(QAbstractButton) and tools.findChild(QToolButton), "the control"
    assert sorted(r["name"] for r in rows) == ["cmb", "edit", "spin", "table"]


def test_an_unnamed_control_gets_a_row_that_says_so(shown):
    """Design section 9.2 asks whether every control can be reached, and with no row a button built in a loop could be
    covered or off screen with the audit clean."""
    root = QWidget()
    layout = QVBoxLayout(root)
    for control in (QPushButton("Apply"), QComboBox(), QLineEdit("0.35"), QSlider(Qt.Orientation.Horizontal)):
        layout.addWidget(control)
    rows = placement.audit(shown(root, (300, 200)))
    assert [r["name"] for r in rows] == [""] * 4
    assert [r["problems"] for r in rows] == [[f"{kind} has no objectName"] for kind in (
        "QPushButton 'Apply'", "QComboBox ''", "QLineEdit '0.35'", "QSlider ''")]


def test_an_unnamed_control_is_judged_like_any_other(shown):
    """Measured before the fix: this button, fully under an opaque label, gave no rows and no problems."""
    root = QWidget()
    button = QPushButton("Apply", root)
    button.setGeometry(10, 10, 120, 30)
    cover = QLabel("A Note", root)
    cover.setAutoFillBackground(True)
    cover.setGeometry(10, 10, 120, 30)
    rows = placement.audit(shown(root, (200, 60)))
    assert len(rows) == 1 and "A Note" in rows[0]["covered_by"] and len(rows[0]["problems"]) == 2


def test_a_named_child_of_a_composite_keeps_its_row(shown):
    """Only what has no name is taken for Qt's: the app's own named button in a tool bar is the app's."""
    tools = QToolBar()
    button = QPushButton("Export")
    button.setObjectName("btn_in_tools")
    tools.addWidget(button)
    root = QWidget()
    QVBoxLayout(root).addWidget(tools)
    assert [r["name"] for r in placement.audit(shown(root, (300, 100)))] == ["btn_in_tools"]


def test_a_control_in_a_window_not_open_reads_hidden(seeded_form):
    """A dialog built ahead of time holds named controls, and the walk up from one stops at the dialog. Its unnamed
    ones wait until it is open and audited itself: a Qt-built dialog holds a few that no one here chose."""
    form = seeded_form(None)
    dialog = QDialog(form)
    _named = QPushButton("Dialog Button", dialog)
    _named.setObjectName("btn_in_dialog")
    QPushButton("Unnamed Dialog Button", dialog)
    rows = placement.audit(form)
    row = _row(rows, "btn_in_dialog")
    assert row["hidden"] is True and row["rect"] is None
    assert all(r["name"] for r in rows)


def test_audit_refuses_a_window_not_shown(_app):
    form = placement.sample_form(None)
    with pytest.raises(placement.AuditRefused, match="not shown"):
        placement.audit(form)


# ---- the picture ------------------------------------------------------------------------------------------------

def _is_red(a):
    return (a[..., 0] > 200) & (a[..., 1] < 60) & (a[..., 2] < 60)


def _is_green(a):
    return (a[..., 0] < 60) & (a[..., 1] > 170) & (a[..., 2] < 60)


def test_overlay_boxes_a_bad_control_red_and_a_good_one_green(seeded_form, tmp_path):
    form = seeded_form("too_long")
    rows = placement.audit(form)
    path = placement.overlay(form, rows, str(tmp_path / "a b & c.png"))
    picture = np.asarray(Image.open(path).convert("RGB"))
    ratio = picture.shape[1] / form.width()

    def edge(name):
        x, y, w, _h = _row(rows, name)["rect"]
        return picture[int(y * ratio), int(x * ratio) + 2:int((x + w) * ratio) - 2]

    assert _is_red(edge("btn_export")).mean() > 0.9
    assert _is_green(edge("cmb_blend")).mean() > 0.9
    assert not _is_red(edge("cmb_blend")).any()


def test_overlay_of_a_clean_form_has_no_red(seeded_form, tmp_path):
    form = seeded_form(None)
    path = placement.overlay(form, placement.audit(form), str(tmp_path / "o.png"))
    picture = np.asarray(Image.open(path).convert("RGB"))
    assert not _is_red(picture).any() and _is_green(picture).any()


def test_overlay_is_drawn_at_the_top_whatever_the_bars_say(seeded_form, tmp_path):
    form = seeded_form(None)
    rows = placement.audit(form)
    top = placement.overlay(form, rows, str(tmp_path / "top.png"))
    bar = form.findChild(QScrollArea).verticalScrollBar()
    bar.setValue(bar.maximum())
    scrolled = placement.overlay(form, rows, str(tmp_path / "scrolled.png"))
    assert bar.value() == bar.maximum() > 0
    assert np.array_equal(np.asarray(Image.open(top)), np.asarray(Image.open(scrolled)))


def test_an_overlay_that_cannot_be_written_says_so(seeded_form, tmp_path):
    """``QPixmap.save`` says False and raises nothing, so the caller would get a path to nothing."""
    form = seeded_form(None)
    (tmp_path / "o.png").mkdir()
    with pytest.raises(OSError, match="o.png"):
        placement.overlay(form, placement.audit(form), str(tmp_path / "o.png"))


def test_overlay_cannot_hide_a_problem_it_cannot_box(seeded_form, tmp_path):
    """A hidden control has no box, and a green picture must not read as all clear, so it gets a line under the grab."""
    clean, bad = seeded_form(None), seeded_form("hidden")
    tall = [Image.open(placement.overlay(form, placement.audit(form), str(tmp_path / f"{i}.png"))).height
            for i, form in enumerate((clean, bad))]
    assert tall[1] > tall[0]


# ---- the self-test ----------------------------------------------------------------------------------------------

def test_selftest_catches_all_five_and_writes_its_pictures(real_fonts, tmp_path):
    result = placement.selftest(str(tmp_path))
    assert result["ok"] and result["caught"] == {defect: True for defect in COLUMN}
    assert result["clean_flags"] == []
    assert sorted(p.name for p in tmp_path.glob("form_*.png")) == sorted(
        f"form_{name}.png" for name in ("clean", *COLUMN))


def test_selftest_says_no_when_the_audit_misses_a_defect(real_fonts, tmp_path, monkeypatch):
    real = placement.audit

    def blind(root, **kw):
        return [{**r, "covered_by": None, "problems": []} for r in real(root, **kw)]
    monkeypatch.setattr(placement, "audit", blind)
    result = placement.selftest(str(tmp_path))
    assert not result["ok"] and result["caught"]["covered"] is False


def test_the_module_runs_as_a_command_through_spaces_and_an_ampersand(tmp_path):
    out = tmp_path / "a b & c"
    r = subprocess.run([sys.executable, "-B", "-m", "raman.app.zoom_eval.placement", "--selftest", "--platform",
                        "offscreen", "--out", str(out)], env=CHILD_ENV, timeout=120, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (out / "placement.json").exists() and (out / "form_clean.png").exists()
