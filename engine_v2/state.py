"""Explicit piece state machine. Held is not failed.

generated -> safety_checked -> scheduled -> published -> link_verified
Any pre-publish state may go to held (intentional, reported, retryable) or
failed (real error, fail-closed, terminal). link_verified is reachable only
from published and only through engine_v2.verify, which requires an actual
link check. There is no transition that skips safety_checked.
"""
from __future__ import annotations

import enum
from dataclasses import dataclass, field


class State(enum.Enum):
    GENERATED = "generated"
    SAFETY_CHECKED = "safety_checked"
    SCHEDULED = "scheduled"
    PUBLISHED = "published"
    LINK_VERIFIED = "link_verified"
    HELD = "held"
    FAILED = "failed"


class HoldReason(enum.Enum):
    SHADOW_MODE = "shadow_mode"
    KILL_SWITCH = "kill_switch"
    TIMED_SLOT = "timed_slot"
    DAILY_CAP = "daily_cap"
    AUTH_HELD = "auth_held"          # e.g. Threads/YouTube held by owner choice
    DEDUP = "dedup_30d"
    SAFETY = "safety_gate"


class FailReason(enum.Enum):
    GENERATION = "generation_failed"
    PUBLISH_ERROR = "publish_error"
    INVALID_LINK = "invalid_link"
    UNKNOWN = "unknown"


ALLOWED: dict[State, frozenset[State]] = {
    State.GENERATED: frozenset({State.SAFETY_CHECKED, State.HELD, State.FAILED}),
    State.SAFETY_CHECKED: frozenset({State.SCHEDULED, State.HELD, State.FAILED}),
    State.SCHEDULED: frozenset({State.PUBLISHED, State.HELD, State.FAILED}),
    State.PUBLISHED: frozenset({State.LINK_VERIFIED, State.FAILED}),
    State.HELD: frozenset({State.SCHEDULED, State.FAILED}),
    State.LINK_VERIFIED: frozenset(),
    State.FAILED: frozenset(),
}


class InvalidTransition(Exception):
    pass


@dataclass
class Piece:
    platform: str
    text: str
    idempotency_key: str
    state: State = State.GENERATED
    reason: str = ""
    url: str = ""
    web_verified: bool = False
    app_link_ok: bool | None = None   # None = not checked in app
    history: list[str] = field(default_factory=list)

    def transition(self, to: State, reason: str = "") -> None:
        if to not in ALLOWED[self.state]:
            raise InvalidTransition(
                f"{self.platform}: {self.state.value} -> {to.value} not allowed")
        self.history.append(f"{self.state.value}->{to.value}:{reason}")
        self.state = to
        self.reason = reason

    def hold(self, reason: HoldReason) -> None:
        self.transition(State.HELD, reason.value)

    def fail(self, reason: FailReason, detail: str = "") -> None:
        self.transition(State.FAILED, f"{reason.value}:{detail}".rstrip(":"))
