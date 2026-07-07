"""Muse decision engine.

Four pure layers that decide, in order:

    send_gate    - should we nudge at all right now?
    project_picker - which project needs a nudge most?
    door_picker  - which 5-minute door inside that project?
    phrasing_picker - what exact words does the muse use?

Each returns a `Decision(choice, reason, score_debug)` so the muse can
explain itself. `choice` is the picked thing, `reason` is a one-line
human-readable why, `score_debug` is inspectable candidate scoring.
"""

from api.decision.door_picker import pick_door
from api.decision.phrasing_picker import pick_phrasing
from api.decision.project_picker import pick_project
from api.decision.send_gate import should_send
from api.decision.types import Decision

__all__ = [
    "Decision",
    "pick_door",
    "pick_phrasing",
    "pick_project",
    "should_send",
]
