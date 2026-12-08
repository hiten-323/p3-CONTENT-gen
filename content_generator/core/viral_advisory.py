"""The 9.0 LLM viral score is ADVISORY for publishing; every other gate still blocks.

OWNER INSTRUCTION (Hiten, 8 Dec 2026): "keep posting daily for all platforms and
all types." The 9.0 viral gate was holding nearly every piece (viral 6-8), so
nothing posted. With this switch ON a piece publishes when it clears everything
else (editorial >= 8.0, the 8.0 visual gate, FSSAI / percent-purity scrub, product
truth, price truth, competitor-knock hold, banned words, the honesty screen for
fabricated urgency / prices / reviews / metrics, and the no-full-URL rule). The
viral score below 9.0 is logged as an "advisory miss" in the learning files so the
next day's briefs can lift the weakest dimensions.

WHAT IS NOT CHANGED
    * viral_gate.PASS_MARK stays 9.0 and the ladder still tries to reach it first.
    * The editorial floor, the visual gate and every truth / banned-word check.
    * The honesty screen (viral_gate.honesty_issues) still blocks, scored or not.

TURN IT OFF: set VIRAL_SCORE_ADVISORY_FOR_PUBLISH=0 (repo/Actions variable or
env). Flag OFF restores the strict "9.0 or held" behaviour exactly.
"""
from __future__ import annotations

import datetime as _dt
import json
import logging
import os
import re
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

FLAG = "VIRAL_SCORE_ADVISORY_FOR_PUBLISH"  # default ON (owner instruction, 8 Dec 2026)
_MAX_ROWS = 400
# A ladder exhaustion for any of these reasons is NOT a viral-only miss.
_NOT_VIRAL_ONLY = re.compile(
    r"schema|brand:|product truth|process|price|fssai|banned|honesty|prohibited|provenance|"
    r"visual|render|north-star|payoff|80/20|shareability|readiness|provider_failure", re.I)
_LOGGED: set = set()


def enabled() -> bool:
    return os.getenv(FLAG, "1").strip().lower() not in ("0", "false", "off", "no")


def _viral(piece) -> dict:
    vp = piece.get("viral_potential") if isinstance(piece, dict) else None
    return vp if isinstance(vp, dict) else {}


def viral_overall(piece) -> float | None:
    try:
        raw = _viral(piece).get("overall")
        return None if raw in (None, "") else float(raw)
    except (TypeError, ValueError):
        return None


def honesty_block(piece) -> str:
    """Non-empty when the honesty screen fails (always blocks, advisory or not)."""
    from content_generator.core.viral_gate import honesty_issues
    vp = _viral(piece)
    issues = [str(i) for i in (vp.get("honesty") or []) if str(i).strip()]
    try:
        issues += [i for i in honesty_issues(piece) if i not in issues]
    except Exception as exc:  # fail closed
        return f"viral readiness gate: honesty screen error ({type(exc).__name__}) — failing closed"
    if issues:
        return "viral readiness gate: honesty " + "; ".join(issues[:3])
    return ""


def is_miss(piece) -> bool:
    """A scored (or unscoreable) draft below the 9.0 mark that the strict gate would hold."""
    from content_generator.core.viral_gate import PASS_MARK
    overall = viral_overall(piece)
    vp = _viral(piece)
    if overall is None:
        return True
    return overall < PASS_MARK or ("passed" in vp and not vp.get("passed"))


def ladder_exhaustion_is_viral_only(piece) -> bool:
    """A FALLBACK LADDER hold that exists only because the viral score stayed under 9.0."""
    if not isinstance(piece, dict) or piece.get("gate_rejection"):
        return False
    reason = str(piece.get("hold_reason") or "")
    if "viral" not in reason.lower() or _NOT_VIRAL_ONLY.search(reason):
        return False
    from content_generator.core.owner_override import editorial_floor_ok
    return editorial_floor_ok(piece)


def publishable_on_advisory(piece) -> bool:
    """True when `piece` clears everything except a viral score under 9.0 (flag on)."""
    if not enabled() or not isinstance(piece, dict) or not piece:
        return False
    if piece.get("gate_rejection") or piece.get("ladder_exhausted") or piece.get("needs_regen"):
        return False
    held = piece.get("held")
    if held and not str(piece.get("hold_reason") or "").startswith("FALLBACK LADDER"):
        return False
    from content_generator.core.owner_override import editorial_floor_ok
    if not editorial_floor_ok(piece):
        return False
    return not honesty_block(piece)


def log_path() -> Path:
    override = os.getenv("VIRAL_ADVISORY_LOG_PATH", "").strip()
    return Path(override) if override else Path("output") / "learning" / "viral_advisory.json"


def _writes_enabled() -> bool:
    return bool(os.getenv("VIRAL_ADVISORY_LOG_PATH", "").strip()) or not os.getenv("PYTEST_CURRENT_TEST")


def advisory_row(label: str, piece: dict, day: int | None = None) -> dict:
    from content_generator.core.best_draft import scores
    from content_generator.core.viral_gate import PASS_MARK
    editorial, viral = scores(piece)
    vp = _viral(piece)
    return {
        "date": _dt.date.today().isoformat(),
        "day_number": day if day is not None else piece.get("day_number"),
        "label": label,
        "viral": viral,
        "pass_mark": PASS_MARK,
        "advisory_miss": True,
        "editorial": editorial,
        "published_on_advisory": True,
        "weakest": list(vp.get("weakest") or [])[:3],
        "scores": vp.get("scores") if isinstance(vp.get("scores"), dict) else {},
        "feedback": str(vp.get("feedback") or "")[:400],
        "better_hook": str(vp.get("better_hook") or "")[:200],
        "hook": str(piece.get("chosen_hook") or piece.get("hook") or piece.get("title") or "")[:160],
    }


def record_miss(label: str, piece: dict, day: int | None = None) -> dict | None:
    """Log the viral score and the advisory miss for tomorrow's adaptation. Never raises."""
    try:
        if not enabled() or not isinstance(piece, dict) or not is_miss(piece):
            return None
        row = advisory_row(label, piece, day)
        key = (row["date"], label, row["viral"], row["hook"])
        if key in _LOGGED:
            return row
        _LOGGED.add(key)
        piece["viral_advisory"] = {"miss": True, "viral": row["viral"], "pass_mark": row["pass_mark"],
                                   "weakest": row["weakest"]}
        if not _writes_enabled():
            return row
        path = log_path()
        try:
            rows = json.loads(path.read_text(encoding="utf-8")).get("rows", [])
        except (OSError, ValueError, AttributeError):
            rows = []
        rows = [r for r in rows if isinstance(r, dict)
                and (r.get("date"), r.get("label"), r.get("viral"), r.get("hook")) != key]
        rows.append(row)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix="viraladv-", dir=str(path.parent))
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"version": 1, "rows": rows[-_MAX_ROWS:]}, handle, indent=1, ensure_ascii=False)
        os.replace(tmp, path)
        # The same miss feeds tomorrow's prompts through the obstacle lessons.
        from content_generator.core import obstacle_lessons
        shown = "unscored" if row["viral"] is None else f"{row['viral']:.1f}"
        obstacle_lessons.record(
            obstacle_lessons.platform_for(label), label, "generation", "llm_viral",
            f"viral advisory miss: {shown}/{row['pass_mark']:.1f}, published anyway; lift the weakest dimensions",
            row["feedback"], status="advisory_published", judge=_viral(piece))
        return row
    except Exception as exc:
        logger.warning("[viral-advisory] could not log %s: %s", label, exc)
        return None


def accept(label: str, piece: dict, day: int | None = None) -> bool:
    """Mark a best-of-ladder draft publishable on advisory. Clears a stale ladder hold and logs the miss."""
    if not publishable_on_advisory(piece):
        return False
    from content_generator.core.publish_bar import clear_ladder_hold
    clear_ladder_hold(piece)
    piece.pop("editorial_error", None)
    record_miss(label, piece, day)
    return True


def release_stale_holds(piece: dict, label: str = "", day: int | None = None) -> bool:
    """A pack saved before this flag, held by a viral-only ladder exhaustion, becomes publishable."""
    if not enabled() or not isinstance(piece, dict):
        return False
    from content_generator.core.publish_bar import ladder_block
    flagged = piece.get("ladder_exhausted") or piece.get("publish_blocked") == "ladder_exhausted" \
        or str(piece.get("hold_reason") or "").startswith("FALLBACK LADDER")
    if not flagged or not ladder_exhaustion_is_viral_only(piece):
        return False
    from content_generator.core.owner_override import editorial_floor_ok
    if not editorial_floor_ok(piece) or honesty_block(piece):
        return False
    piece.pop("ladder_exhausted", None)
    piece.pop("needs_regen", None)
    if piece.get("publish_blocked") == "ladder_exhausted":
        piece.pop("publish_blocked", None)
    piece.pop("held", None)
    piece.pop("hold_reason", None)
    record_miss(label or str(piece.get("label") or ""), piece, day)
    return not ladder_block(piece)
