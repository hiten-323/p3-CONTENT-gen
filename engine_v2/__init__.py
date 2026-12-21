"""engine_v2: clean shadow-mode content engine core.

Shadow only: builds and validates the daily pack, cannot publish, and does
not touch the running autonomous engine. Cutover requires a separate owner
decision after shadow comparison criteria are met (see README.md).
"""
from .core import Idea, Pack, ShadowEngine, is_paused
from .state import FailReason, HoldReason, Piece, State

__all__ = ["Idea", "Pack", "ShadowEngine", "is_paused",
           "FailReason", "HoldReason", "Piece", "State"]
