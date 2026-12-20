"""Threads publish kill switch (owner-controlled).

A paused Threads asset is not sent, not counted as a publish attempt, and is
excluded from retry/regeneration targets. Re-enable only after the owner
confirms the token is renewed and explicitly changes this switch.

Control (first match wins):
  1. env THREADS_PUBLISH_PAUSED (true/false);
  2. config/threads_pause.json -> {"paused": true|false}.
"""
from __future__ import annotations

import json
import logging
import os

logger = logging.getLogger(__name__)

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}
PAUSE_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "config", "threads_pause.json",
)
PAUSED_ERROR = "threads_paused"


def threads_paused() -> bool:
    raw = str(os.getenv("THREADS_PUBLISH_PAUSED", "") or "").strip().lower()
    if raw in _TRUE:
        return True
    if raw in _FALSE:
        return False
    path = os.getenv("THREADS_PAUSE_FILE", PAUSE_FILE)
    try:
        with open(path, encoding="utf-8") as fh:
            return bool(json.load(fh).get("paused"))
    except FileNotFoundError:
        return False
    except Exception as exc:
        logger.error("[threads-pause] could not read %s (%s); treating Threads as PAUSED", path, exc)
        return True


def paused_result() -> dict:
    """Publisher-shaped result for an owner-paused Threads call."""
    logger.warning("[threads] PAUSED by owner kill switch — not attempted")
    return {
        "success": False,
        "attempted": False,
        "skipped": True,
        "paused": True,
        "post_id": "",
        "url": "",
        "error": PAUSED_ERROR,
    }
