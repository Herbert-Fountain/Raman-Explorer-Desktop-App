"""A shared capture records HOW each colour's file becomes one plane, not only which file it is.

A colour carries a collapse rule: ``"plane"`` reads that colour's own RGB plane (every per-colour load),
``"max"`` the per-pixel maximum over the file's planes that a schema-3 session was measured on. A slide
reopened from a schema-3 session holds its colour under ``"max"``, and when its coverslips are saved the
capture is what a coverslip well is later rebuilt from. A capture that kept only ``{cid: path}`` let that
colour be re-read by its row's plane rule: different pixels from its sibling wells, or a refused file
when the stain sits in another plane.

Each rule case is ONE-HOT (exactly one colour is ``"max"``, parametrised over all three), so a rule
filed under the wrong colour, or bound by position rather than by colour id, lands on a different colour
in at least one case.
"""
import json

import pytest

from raman.session.capture_split import commit_capture, plan_slide_regions, register_capture
from raman.session.experiment import new_experiment
from raman.session.experiment_store import create_experiment, load_experiment, write_index
from raman.session.well_source import resolve_source

_BLUE, _GREEN, _RED = "/img/slide_Blue.tif", "/img/slide_Green.tif", "/img/slide_Red.tif"
_FILES = {"2": _RED, "0": _BLUE, "1": _GREEN}           # given out of slot order on purpose
_REGION = {"A2": (0, 0, 100, 100)}


def _exp():
    e = new_experiment(name="x", experiment_id="e")
    e.folder = "/tmp/e.rexp"
    return e


def _one_hot(max_cid):
    return {cid: ("max" if cid == max_cid else "plane") for cid in ("0", "1", "2")}


@pytest.mark.parametrize("max_cid", ["0", "1", "2"])
def test_register_capture_records_each_colours_rule_beside_its_file(max_cid):
    e = _exp()
    cap_id = register_capture(e, bf="/img/slide_BF.tif", fl=_BLUE, fl_channels=_FILES,
                              fl_collapse={max_cid: "max"})
    cap = e.captures[cap_id]
    assert cap["fl_collapse"] == _one_hot(max_cid)
    assert list(cap["fl_collapse"]) == ["0", "1", "2"], "stored in slot order, like the file map"
    assert cap["fl_channels"] == {"0": _BLUE, "1": _GREEN, "2": _RED}, "the file map is unchanged"


@pytest.mark.parametrize("max_cid", ["0", "1", "2"])
def test_a_crop_resolves_each_colours_recorded_rule(max_cid):
    e = _exp()
    commit_capture(e, bf="/img/slide_BF.tif", fl=_BLUE, fl_channels=_FILES,
                   fl_collapse={max_cid: "max"}, regions=_REGION)
    src = resolve_source(e.well("A2").source, e.captures)
    assert {cid: src.collapse_of(cid) for cid, _ in src.fl_channels} == _one_hot(max_cid)


@pytest.mark.parametrize("max_cid", ["0", "1", "2"])
def test_plan_slide_regions_threads_each_colours_rule_through(max_cid):
    e = _exp()
    plan_slide_regions(e, bf="/img/slide_BF.tif", fl=_BLUE, fl_channels=_FILES,
                       fl_collapse={max_cid: "max"}, split=lambda bf, wells: dict(_REGION))
    (cap,) = e.captures.values()
    assert cap["fl_collapse"] == _one_hot(max_cid)


def test_a_colour_given_no_rule_is_recorded_as_its_rows_plane_rule():
    """The map passed in only has to name the exception. Every colour file is still recorded with the
    rule it will be read by, so the record says so rather than leaving a reader to know the default."""
    e = _exp()
    cap_id = register_capture(e, bf="/img/slide_BF.tif", fl=_RED, fl_channels={"2": _RED, "1": _GREEN})
    assert e.captures[cap_id]["fl_collapse"] == {"1": "plane", "2": "plane"}


def test_a_capture_without_colours_gains_no_rule_key():
    """The legacy record shape is kept exactly when no colour file is given."""
    e = _exp()
    cap_id = register_capture(e, bf="/img/plate_BF.tif", fl="/img/plate_FL.tif")
    assert "fl_collapse" not in e.captures[cap_id]


def test_a_record_written_before_rules_were_stored_reads_every_colour_by_its_plane_rule():
    """Backward compatibility: a capture with a colour map and no rule map is what the first per-colour
    build wrote, and it read every one of those files by the plane rule."""
    caps = {"cap_1": {"bf": "/img/slide_BF.tif", "fl": _BLUE,
                      "fl_channels": {"0": _BLUE, "1": _GREEN, "2": _RED}}}
    src = resolve_source({"kind": "crop", "capture": "cap_1", "roi": [0, 0, 10, 10]}, caps)
    assert [src.collapse_of(cid) for cid, _ in src.fl_channels] == ["plane", "plane", "plane"]


def test_a_read_plan_built_without_rules_reads_its_colours_by_the_plane_rule():
    """``fl_collapse`` is a defaulted field of the read plan, so a plan constructed without it (any caller
    written before the field existed) must keep meaning what it meant then: every colour file by its
    row's plane rule."""
    from raman.session.well_source import ResolvedSource
    src = ResolvedSource(bf_path="/img/slide_BF.tif", fl_channels=(("0", _BLUE), ("2", _RED)))
    assert [src.collapse_of(cid) for cid, _ in src.fl_channels] == ["plane", "plane"]


def test_a_legacy_single_file_capture_resolves_no_colour_rules():
    """The bare ``fl`` path of a capture recorded before per-colour files keeps its own legacy handling
    (the max-merge, in the well swap); it names no colour, so it has no colour rule."""
    caps = {"cap_1": {"bf": "/img/plate_BF.tif", "fl": "/img/plate_FL.tif"}}
    src = resolve_source({"kind": "crop", "capture": "cap_1", "roi": [0, 0, 10, 10]}, caps)
    assert src.fl_channels == () and src.fl_collapse == ()
    assert src.fl_path == "/img/plate_FL.tif"


def test_a_file_source_resolves_its_rules_too():
    src = resolve_source({"kind": "file", "bf": "/img/A3_BF.tif",
                          "fl_channels": {"0": _BLUE, "2": _RED}, "fl_collapse": {"2": "max"}})
    assert src.fl_collapse == (("0", "plane"), ("2", "max"))


@pytest.mark.parametrize("bad, match", [
    ({"0": "mean"}, "rule"),                    # not one of the two rules
    ({"3": "max"}, "unknown channel"),          # not a colour slot
    ({"1": "max"}, "no file"),                  # a colour this capture names no file for
    ({0: "max", "0": "plane"}, "twice"),        # the same colour under two spellings
    (["max"], "map"),                           # not a map at all
])
def test_a_malformed_rule_map_is_refused_before_anything_is_recorded(bad, match):
    """Guessing a rule would read a colour's file into different pixels with nothing to say so."""
    e = _exp()
    with pytest.raises(ValueError, match=match):
        commit_capture(e, bf="/img/slide_BF.tif", fl=_BLUE, fl_channels={"0": _BLUE, "2": _RED},
                       fl_collapse=bad, regions=_REGION)
    assert e.captures == {}
    assert "A2" not in e.wells or not e.wells["A2"].source


def test_a_malformed_rule_in_a_stored_record_is_refused_when_resolved():
    caps = {"cap_1": {"bf": "/img/slide_BF.tif", "fl_channels": {"0": _BLUE},
                      "fl_collapse": {"0": "median"}}}
    with pytest.raises(ValueError, match="rule"):
        resolve_source({"kind": "crop", "capture": "cap_1", "roi": [0, 0, 10, 10]}, caps)


def test_the_rules_round_trip_through_the_experiment_index(tmp_path):
    """The experiment index is where a capture lives between sessions. The rule map is ADDITIVE (the
    index schema does not move): this build reads it back per colour, and the file map an earlier
    per-colour build reads is exactly what it was."""
    e = create_experiment(str(tmp_path / "e.rexp"), name="x")
    commit_capture(e, bf="/img/slide_BF.tif", fl=_GREEN, fl_channels=_FILES,
                   fl_collapse={"1": "max"}, regions={"A1": (0, 0, 50, 40)})
    write_index(e)
    raw = json.loads((tmp_path / "e.rexp" / "experiment.json").read_text(encoding="utf-8"))
    (cap_raw,) = raw["captures"].values()
    assert cap_raw["fl_collapse"] == {"0": "plane", "1": "max", "2": "plane"}
    assert cap_raw["fl_channels"] == {"0": _BLUE, "1": _GREEN, "2": _RED}
    back = load_experiment(str(tmp_path / "e.rexp"))
    src = resolve_source(back.well("A1").source, back.captures)
    assert src.fl_collapse == (("0", "plane"), ("1", "max"), ("2", "plane"))
