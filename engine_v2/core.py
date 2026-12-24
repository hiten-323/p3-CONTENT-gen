"""Shadow-mode daily pack builder.

Fail-closed rules enforced here, before any publisher could exist:
- shadow mode cannot publish: no publisher may be injected, and publish()
  always holds with reason shadow_mode;
- kill switch (config paused:true or env PUBLISHING_PAUSED=true) holds all;
- one core idea per day, one piece per platform per day;
- idempotency keys make reruns return the existing piece, never a duplicate;
- 30-day dedup on the core hook;
- every piece must pass facts.validate_text or it is held by the safety gate;
- platform auth/timed-slot holds are held, never failed.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from . import adapters, facts
from .state import HoldReason, Piece, State

DEDUP_DAYS = 30
DEDUP_SIMILARITY = 0.8


def is_paused(pause_config: dict | None, env: dict | None) -> bool:
    if env and str(env.get("PUBLISHING_PAUSED", "")).lower() == "true":
        return True
    return bool(pause_config and pause_config.get("paused") is True)


def idempotency_key(day: date, idea_id: str, platform: str) -> str:
    raw = f"{day.isoformat()}|{idea_id}|{platform}".encode()
    return hashlib.sha256(raw).hexdigest()[:32]


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def hook_similarity(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


@dataclass(frozen=True)
class Idea:
    idea_id: str
    hook: str
    body: str


@dataclass
class Pack:
    day: date
    idea: Idea
    pieces: dict[str, Piece] = field(default_factory=dict)
    pack_hold: str = ""   # set when the whole pack is held (cap/dedup/kill)

    def line(self, platform: str) -> str:
        p = self.pieces[platform]
        bits = [platform, p.state.value]
        if p.reason:
            bits.append(p.reason)
        if p.url:
            bits.append(p.url)
            bits.append("web-verified" if p.web_verified else "not-verified")
            if p.app_link_ok is False:
                bits.append("app-link-failing")
        return " | ".join(bits)


class ShadowEngine:
    """mode='shadow' is the only mode that exists until cutover is approved."""

    def __init__(self, mode: str = "shadow", publisher=None,
                 history: list[tuple[date, str]] | None = None,
                 idea_by_day: dict[date, str] | None = None):
        if mode != "shadow":
            raise ValueError("engine_v2 has no live mode before cutover approval")
        if publisher is not None:
            raise ValueError("shadow mode refuses a publisher")
        self.mode = mode
        self._registry: dict[str, Piece] = {}       # idempotency_key -> piece
        self._idea_by_day = dict(idea_by_day or {})  # day -> idea_id
        self._history = list(history or [])          # (day, hook) for dedup

    # -- pack building -----------------------------------------------------
    def build_pack(self, day: date, idea: Idea, *,
                   pause_config: dict | None = None,
                   env: dict | None = None,
                   platform_health: dict[str, str] | None = None,
                   platform_variants: dict[str, str] | None = None) -> Pack:
        health = platform_health or {}
        variants = platform_variants or {}
        pack = Pack(day=day, idea=idea)

        existing_idea = self._idea_by_day.get(day)
        if existing_idea is not None and existing_idea != idea.idea_id:
            pack.pack_hold = HoldReason.DAILY_CAP.value
        elif self._is_duplicate(day, idea):
            pack.pack_hold = HoldReason.DEDUP.value
        elif is_paused(pause_config, env):
            pack.pack_hold = HoldReason.KILL_SWITCH.value

        for platform in adapters.PLATFORMS:
            key = idempotency_key(day, idea.idea_id, platform)
            if key in self._registry:            # idempotent rerun
                pack.pieces[platform] = self._registry[key]
                continue
            piece = Piece(
                platform=platform,
                text=adapters.adapt(platform, idea.hook, idea.body,
                                    variant=variants.get(platform, "")),
                idempotency_key=key,
            )
            self._registry[key] = piece
            pack.pieces[platform] = piece
            self._gate(piece, pack.pack_hold, health.get(platform, "ok"))

        if not pack.pack_hold:
            self._idea_by_day[day] = idea.idea_id
            if (day, idea.hook) not in self._history:
                self._history.append((day, idea.hook))
        return pack

    def _is_duplicate(self, day: date, idea: Idea) -> bool:
        for past_day, hook in self._history:
            if past_day == day:
                continue
            if day - timedelta(days=DEDUP_DAYS) <= past_day < day:
                if hook_similarity(hook, idea.hook) >= DEDUP_SIMILARITY:
                    return True
        return False

    def _gate(self, piece: Piece, pack_hold: str, health: str) -> None:
        violations = facts.validate_text(piece.text)
        if violations:
            piece.hold(HoldReason.SAFETY)
            piece.reason = "safety_gate:" + ",".join(
                f"{v.rule}({v.detail})" for v in violations)
            return
        piece.transition(State.SAFETY_CHECKED)
        if pack_hold:
            piece.hold(HoldReason(pack_hold))
        elif health == "auth_held":
            piece.hold(HoldReason.AUTH_HELD)
        elif health == "timed_slot":
            piece.hold(HoldReason.TIMED_SLOT)
        elif health != "ok":
            piece.hold(HoldReason.AUTH_HELD)
            piece.reason = f"auth_held:unknown_health={health}"
        else:
            piece.transition(State.SCHEDULED)

    # -- publishing: impossible in shadow ----------------------------------
    def publish(self, piece: Piece) -> Piece:
        """Shadow mode never publishes. Scheduled pieces hold as shadow_mode."""
        if piece.state is State.SCHEDULED:
            piece.hold(HoldReason.SHADOW_MODE)
        return piece

    def publish_pack(self, pack: Pack) -> Pack:
        for piece in pack.pieces.values():
            self.publish(piece)
        return pack
