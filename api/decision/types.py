"""Shared result type for the decision engine.

Every layer returns a `Decision` so the pipeline is uniformly inspectable
and the muse can cite its own reasoning back to the user.
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class Decision(BaseModel):
    """The uniform result shape for every decision layer.

    - `choice` is whatever was picked (usually a dict summary of the winner,
      `False` for the send gate when blocked, or `None` when nothing was
      available to pick).
    - `reason` is a one-liner explaining *why this specifically won*, so
      the muse can narrate itself back to the user.
    - `score_debug` is the raw candidate + score table for logs / tests.
    """

    choice: Optional[Any] = None
    reason: str
    score_debug: dict[str, Any] = Field(default_factory=dict)
