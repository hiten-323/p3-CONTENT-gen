"""8.0 visual gate for static fallbacks (nightly review 9 Dec 2026).

Why: carousel slides 1 and 10 were held by the premium-card gate in run
48214453265, then went live in run 48232335533 as hero-card / legacy-poster
fallbacks that only ran deterministic heuristics. In run 48349442787 the reel_1
Ken Burns render scored 3.0 and was held, and the static thumbnail fallback went
live anyway. Every static fallback (IG feed post, FB post, carousel cover / CTA,
reel_1 image fallback) now has to clear visual_gate.evaluate (aesthetic 8.0,
vision required) before it is returned or published, or it is held. The gate is
never lowered here: a vision outage holds the piece.

A pass is remembered in a small sidecar (<image>.vgate) keyed by the file's
SHA-256, so a piece scored at render time is not re-scored at publish time, and a
file changed after scoring is scored again.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os

logger = logging.getLogger(__name__)

SIDECAR_EXT = ".vgate"


def enabled() -> bool:
    """On in production. The test suite turns it off for legacy render tests (conftest)."""
    return os.getenv("STATIC_FALLBACK_VISUAL_GATE", "1") != "0"


def _digest(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def sidecar(path: str) -> str:
    return str(path) + SIDECAR_EXT


def _threshold() -> float:
    from content_generator.creative import visual_gate
    return float(visual_gate.AESTHETIC_PASS)


def record_pass(path: str, verdict: dict | None = None) -> None:
    """Remember that this exact file cleared the 8.0 gate."""
    try:
        if not path or not os.path.isfile(path):
            return
        vision = (verdict or {}).get("vision") if isinstance(verdict, dict) else None
        score = vision.get("score") if isinstance(vision, dict) else None
        blob = {"passed": True, "sha256": _digest(path), "score": score,
                "threshold": _threshold()}
        with open(sidecar(path), "w", encoding="utf-8") as fh:
            json.dump(blob, fh)
    except Exception as exc:  # a missing sidecar only means the file is scored again
        logger.debug("[static-gate] pass not recorded for %s: %s", path, type(exc).__name__)


def has_pass(path: str) -> bool:
    """True only when the sidecar matches this file's bytes and the current 8.0 bar."""
    try:
        with open(sidecar(path), encoding="utf-8") as fh:
            blob = json.load(fh)
        if blob.get("passed") is not True or blob.get("sha256") != _digest(path):
            return False
        score = blob.get("score")
        if score is not None and float(score) < _threshold():
            return False
        return float(blob.get("threshold") or 0) >= _threshold()
    except Exception:
        return False


def clear(path: str | None) -> None:
    for p in (path, sidecar(path) if path else None):
        try:
            if p and os.path.isfile(p):
                os.remove(p)
        except OSError:
            pass


def check(path: str, meta: dict | None = None, recent_layouts=()) -> dict:
    """Run the full gate on one still. Returns the visual_gate verdict (passed/reasons)."""
    from content_generator.creative import visual_gate
    if not path or not os.path.isfile(path):
        return {"passed": False, "reasons": ["static_fallback_missing_file"]}
    if has_pass(path):
        return {"passed": True, "reasons": [], "cached": True}
    m = dict(meta or {})
    m["path"] = path
    m.setdefault("requires_jar", False)
    try:
        verdict = visual_gate.evaluate(m, recent_layouts)
    except Exception as exc:
        logger.error("[static-gate] gate failed closed: %s", type(exc).__name__)
        verdict = {"passed": False, "reasons": [f"visual_gate_error:{type(exc).__name__}"]}
    if not isinstance(verdict, dict):
        verdict = {"passed": False, "reasons": ["visual_gate_error:no_verdict"]}
    if verdict.get("passed") is True:
        record_pass(path, verdict)
    return verdict


def _reason(verdict: dict) -> str:
    reasons = [str(r) for r in (verdict.get("reasons") or []) if str(r).strip()]
    return "; ".join(reasons)[:300] or "visual gate failed"


def _lesson(label: str, reason: str) -> None:
    try:
        from content_generator.core.obstacle_lessons import platform_for, record
        record(platform_for(label), label, "publish", "static_fallback_visual_gate", reason,
               "A static fallback that misses the 8.0 visual gate stays held and is not posted.")
    except Exception:
        logger.debug("[static-gate] lesson not recorded for %s", label)


def hold(path: str, *, label: str, meta: dict | None = None) -> dict | None:
    """None when the still may be published; otherwise a held publish result.

    Same shape as instagram._static_story_visual_hold: nothing is uploaded.
    """
    if not enabled():
        return None
    verdict = check(path, meta)
    if verdict.get("passed") is True:
        return None
    reason = _reason(verdict)
    logger.error("[static-gate] %s held; static fallback below the 8.0 visual gate: %s", label, reason)
    _lesson(label, reason)
    return {
        "success": False,
        "media_id": "",
        "post_id": "",
        "url": "",
        "permalink": "",
        "attempted": False,
        "skipped": True,
        "held": True,
        "error": "prepublish_gate:visual_gate:" + reason,
    }


def gate_render(path: str | None, *, label: str, meta: dict | None = None) -> str | None:
    """Render-time use: return the path when it passes, else delete it and return None."""
    if not path or not enabled():
        return path
    verdict = check(path, meta)
    if verdict.get("passed") is True:
        return path
    reason = _reason(verdict)
    logger.error("[static-gate] %s render held below the 8.0 visual gate: %s", label, reason)
    _lesson(label, reason)
    clear(path)
    return None
