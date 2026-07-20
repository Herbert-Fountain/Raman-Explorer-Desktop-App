"""mode_wiring.py — build the menubar mode actions from a declarative spec list. Qt-only surface,
no napari import at module load. Extracted from napari_explorer.main() so main() stays under the
function-length gate and a new central-swap mode is ONE ModeSpec entry, not ~20 inline lines.

Each ModeSpec is (name, label, enter): `name` is the ModeRouter/ModeStyler key, `label` the menubar
text (with the '&' accelerator), `enter` the zero-arg switch callback. `build_mode_actions` creates one
QAction per spec, wires triggered->enter, inserts them (before `after_action`, or appends), and returns
a handle exposing {name: QAction} so callers can style/register them.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class ModeSpec:
    name: str
    label: str
    enter: Callable[[], None]


class ModeMenuHandle:
    def __init__(self, actions):
        self.actions = actions          # {name: QAction}, insertion order preserved


def build_mode_actions(menubar, specs, after_action=None) -> ModeMenuHandle:
    from qtpy.QtWidgets import QAction

    actions = {}
    for spec in specs:
        act = QAction(spec.label, menubar)
        act.triggered.connect(lambda _checked=False, e=spec.enter: e())
        if after_action is not None:
            menubar.insertAction(after_action, act)   # inserts BEFORE the reference
        else:
            menubar.addAction(act)
        actions[spec.name] = act
    return ModeMenuHandle(actions)
