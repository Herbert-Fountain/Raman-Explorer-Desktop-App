"""Does the sidebar keep to its width, whatever a figure's channels and wells are called? Its scroll area has no horizontal bar, so a
control past the edge cannot be reached at all. On real fonts, since it is words that take the room: offscreen's own letters are
empty boxes of one width, so these load the font files as the placement audit's tests do. The sizes are the windows style's only
on the real platform, which the rig measures on real files.

Whether ANY text is cut off is judged only in Segoe UI, the sidebar's own font, in which its fixed widths were measured. A Linux
runner has none: there fontconfig's fonts are already loaded, so ``load_real_fonts`` adds nothing and the sidebar draws in a
fallback. In DejaVu Sans (offscreen on Windows with only its files, 2026-11-09) Export Options needs 133 px of the fold title's
116, against 112 in Segoe UI, and Project Not Saved 107 of 106. That says nothing of the app, a Windows one, so there the rest of
the audit is still asserted and the test then skips, naming the font."""
import pytest
from qtpy.QtGui import QFontDatabase, QFontInfo
from qtpy.QtWidgets import QAbstractButton, QApplication, QComboBox, QLineEdit, QWidget

from raman.app.test_zoom_figure_panel import (_a_folder_of_its_own, _app, _gray, _no_hidden_stain_unless_asked, _stain,  # noqa: F401
                                              add, fake_align, folder, make_panel, panel, settled, state)
from raman.app.zoom_eval import placement
from raman.session import zoom_ops as zo

_REAL_NAMES = ("Bright Field", "Hoechst 33342", "gamma-H2AX", "Lamin B1")
_LONG_LABEL = "P5 10_27_26 B1 Actin Positive Control Lyophilized"
_SIDEBAR_FONT = "Segoe UI"     # zoom_sections.ROOT_QSS's family; _FOLD_TITLE_W and the rest were measured in it


@pytest.fixture(scope="module")
def real_fonts(_app):  # noqa: F811
    font, ids = QApplication.font(), placement.load_real_fonts()
    if not QFontDatabase.families():
        pytest.skip("this machine has no font files to load")
    yield
    for font_id in ids:
        QFontDatabase.removeApplicationFont(font_id)
    QApplication.setFont(font)


def _named_well(panel, folder, count, *, well="P5_B1"):  # noqa: F811
    """A gray file and ``count - 1`` stains in one press, under ``_REAL_NAMES``."""
    paths = [_gray(folder / f"{well}_DIC.tif"), *[_stain(folder / f"{well}_Stain{i}.tif", seed=i + 5, plane=i % 3)
                                                  for i in range(count - 1)]]
    add(panel, *paths)
    wanted = state(panel)["wells"][-1]
    for c, name in zip(wanted["channels"], _REAL_NAMES):
        panel.wells._actions.rename_channel(c["id"], name)
    return wanted["id"]


def _everything_open(panel, well_id):
    panel.wells.open_well(well_id)
    panel.select_well(well_id)
    for fold in panel.folds.values():
        fold.set_open(True)
    panel.apply(zo.set_panels, 6)
    settled(panel)
    QApplication.processEvents()


def _past_the_edge(panel) -> list:
    """Every control any part of which lies past what the scroll area can show."""
    content, view = panel.side_area.widget(), panel.side_area.viewport()
    return [(w.objectName(), w.text() if hasattr(w, "text") else "") for w in content.findChildren(QWidget)
            if isinstance(w, (QAbstractButton, QComboBox, QLineEdit)) and w.isVisibleTo(content)
            and w.mapTo(content, w.rect().topRight()).x() >= view.width()]


def _assert_it_fits(panel):
    for _ in range(3):                     # a layout told by another's, each on a pass of the loop
        QApplication.processEvents()
    content, view = panel.side_area.widget(), panel.side_area.viewport()
    assert content.minimumSizeHint().width() <= view.width()
    assert panel.side_area.horizontalScrollBar().maximum() == 0, content.width()
    assert not _past_the_edge(panel)


def _text_cut(row) -> str:
    """The one problem placement's ``_row`` words for a control whose text is clipped, exactly, so nothing else is left out."""
    return f"{row['text_what']} clipped: needs {row['text_need']}, has {row['text_have']}"


def _assert_the_audit_finds_nothing(panel):
    """No control the app shows is out of reach, covered, or, in Segoe UI, cut off. Without Segoe UI the text problems are
    left out, the rest asserted, and the test skipped, so text that was never judged cannot read as a pass."""
    rows = [r for r in placement.audit(panel) if r["problems"] and r["problems"] != ["hidden by the app"]]
    if _SIDEBAR_FONT in QFontDatabase.families():     # the list itself: hasFamily first resolves the name as an alias
        assert not [(r["name"], r["text"], r["problems"]) for r in rows]
        return
    assert not [(r["name"], r["text"], rest) for r in rows if (rest := [p for p in r["problems"] if p != _text_cut(r)])]
    pytest.skip(f"text fit not judged: no {_SIDEBAR_FONT} on this machine, the font the sidebar's widths are sized for; "
                f"it drew in {QFontInfo(panel.font()).family()}")


@pytest.fixture
def room_panel(real_fonts, make_panel, fake_align):  # noqa: F811
    panel = make_panel()  # noqa: F811
    panel.resize(1366, 768)
    return panel


@pytest.mark.parametrize("count", [3, 4])
def test_three_or_four_channels_under_real_names_keep_to_the_sidebar(room_panel, folder, count):  # noqa: F811
    well_id = _named_well(room_panel, folder, count)
    _assert_it_fits(room_panel)
    _everything_open(room_panel, well_id)
    _assert_it_fits(room_panel)
    _assert_the_audit_finds_nothing(room_panel)


def test_a_long_well_label_keeps_to_the_sidebar_and_is_whole_in_its_tooltip(room_panel, folder):  # noqa: F811
    well_id = _named_well(room_panel, folder, 4)
    room_panel.wells._actions.rename_well(well_id, _LONG_LABEL)
    other = _named_well(room_panel, folder, 2, well="P5_B2")
    _everything_open(room_panel, well_id)
    _assert_it_fits(room_panel)
    assert room_panel.wells.block_of(well_id)._label.toolTip() == _LONG_LABEL
    room_panel.select_well(other)                 # its Move To lists the long label
    QApplication.processEvents()
    _assert_it_fits(room_panel)


def test_a_channel_named_at_length_keeps_to_the_sidebar(room_panel, folder):  # noqa: F811
    well_id = _named_well(room_panel, folder, 2)
    stain = state(room_panel)["wells"][0]["channels"][1]["id"]
    room_panel.wells._actions.rename_channel(stain, "Phalloidin-iFluor488PlusAnEvenLongerLotNumber1234567890 " * 2)
    _everything_open(room_panel, well_id)
    _assert_it_fits(room_panel)


def test_every_channel_name_is_there_to_read(room_panel, folder):  # noqa: F811
    """Bright Field needed 60 px of 58, and drew as Bright Fielc."""
    well_id = _named_well(room_panel, folder, 4)
    _everything_open(room_panel, well_id)
    assert not [r for r in placement.audit(room_panel) if r["name"] == "zoom_channel_name" and r["clipped"]]


def test_a_well_lists_the_names_that_fit_and_says_how_many_more(room_panel, folder):  # noqa: F811
    well_id = _named_well(room_panel, folder, 4)
    names = room_panel.wells.block_of(well_id)._names
    assert names.toolTip() == ", ".join(_REAL_NAMES)
    assert names.text().startswith("Bright Field") and names.text().endswith(" More") or names.text() == names.toolTip()
    assert not [r for r in placement.audit(room_panel) if r["name"] == "zoom_well_channels" and r["clipped"]]


def test_contrast_tabs_wrap_and_use_same_contrast_has_its_own_line(room_panel, folder):  # noqa: F811
    well_id = _named_well(room_panel, folder, 4)
    _everything_open(room_panel, well_id)
    tabs = room_panel.findChildren(QAbstractButton, "btn_contrast_tab")
    tick = room_panel.findChild(QAbstractButton, "tick_same_contrast")
    assert len(tabs) == 4 and len({tab.y() for tab in tabs}) > 1
    assert tick.mapToGlobal(tick.rect().topLeft()).y() > max(tab.mapToGlobal(tab.rect().bottomLeft()).y() for tab in tabs)
    assert not any(tab.parentWidget() is not tabs[0].parentWidget() for tab in tabs)


def test_tabs_made_when_a_well_is_selected_wrap_at_once(room_panel, folder):  # noqa: F811
    first = _named_well(room_panel, folder, 4)
    second = _named_well(room_panel, folder, 4, well="P5_B2")
    _everything_open(room_panel, first)
    room_panel.select_well(second)
    _assert_it_fits(room_panel)
    assert len({tab.y() for tab in room_panel.findChildren(QAbstractButton, "btn_contrast_tab") if tab.isVisibleTo(room_panel)}) > 1


def test_a_tab_pressed_stays_on_its_row(room_panel, folder):  # noqa: F811
    """The one showing is bold, and so wider, and a press must not send a tab to another row under the hand."""
    well_id = _named_well(room_panel, folder, 4)
    _everything_open(room_panel, well_id)
    tabs = room_panel.findChildren(QAbstractButton, "btn_contrast_tab")
    places = {tab.text(): tab.y() for tab in tabs}
    for tab in tabs:
        tab.click()
        QApplication.processEvents()
        assert {t.text(): t.y() for t in tabs} == places


def test_a_refused_well_with_every_choice_keeps_to_the_sidebar(room_panel, fake_align, folder):  # noqa: F811
    """Treat As Same Field beside Check By Eye and Use No Offset, and its footer's Show for a long label."""
    fake_align.needs_yes = True
    add(room_panel, _gray(folder / "P4_D1_DIC.tif", shape=(100, 120)), _stain(folder / "P4_D1_Hoechst.tif", shape=(96, 119)))
    well_id = state(room_panel)["wells"][0]["id"]
    room_panel.wells._actions.rename_well(well_id, _LONG_LABEL)
    settled(room_panel)
    QApplication.processEvents()
    assert "Treat As Same Field" in {b.text() for b in room_panel.findChildren(QAbstractButton) if b.isVisibleTo(room_panel)}
    _assert_it_fits(room_panel)
    footer = room_panel.footer
    assert footer.minimumSizeHint().width() <= footer.width()
    assert footer.show_well.toolTip().endswith(_LONG_LABEL) and footer.show_well.text() == "Show This Well"


def test_a_figure_at_its_widest_comes_through_the_audit_on_every_tab(room_panel, folder):  # noqa: F811
    well_id = _named_well(room_panel, folder, 4)
    _everything_open(room_panel, well_id)
    for tab in room_panel.findChildren(QAbstractButton, "btn_contrast_tab"):
        tab.click()
        QApplication.processEvents()
        _assert_it_fits(room_panel)
    _assert_the_audit_finds_nothing(room_panel)
