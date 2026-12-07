"""Persistent obstacle lessons, fed back into generation and regen prompts.

Append a lesson whenever a draft is rejected or a publish is blocked.
Repeated content-type (piece name)+gate+normalized_reason_code rows increment ``count`` instead of
growing a new row. The lessons file is capped at 500 rows (LRU by last_seen).
Prompt text is deduplicated and capped so history cannot blow the context window.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

_MAX_PROMPT = 900
_MAX_LINES = 8
_MAX_LESSONS_FILE_ROWS = 500
_MAX_COUNT = 9999
_SECRET = re.compile(
    r"(bearer\s+\S+|EAA[A-Za-z0-9]+|sk-[A-Za-z0-9]+|ghp_[A-Za-z0-9]+|api[_-]?key\s*[:=]\s*\S+)",
    re.I,
)

_PLATFORM = {
    "facebook_post": "facebook",
    "threads_post": "threads",
    "linkedin_post": "linkedin",
    "yt_short": "youtube",
    "blog_post": "shopify",
    "carousel": "instagram",
    "instagram_post": "instagram",
    "reel_1": "instagram",
    "reel_2": "instagram",
    "growth_reel": "instagram",
    "growth_reel_fb": "facebook",
    "evening_yt_short": "youtube",
    "stories": "instagram_story",
    "sales_story": "instagram_campaign",
    "sales_reel": "instagram_campaign",
}


def platform_for(label: str) -> str:
    return _PLATFORM.get(str(label or ""), str(label or "unknown"))


def scope_for(label: str, platform: str = "") -> str:
    """Lessons are keyed by content type (piece name), so each type learns on its own.

    Several types share a platform (carousel, instagram_post, reel_1 and growth_reel
    are all "instagram"); keying by platform let one type's hold drown another's.
    Unknown labels fall back to the platform, as before.
    """
    label = str(label or "")
    if label in _PLATFORM:
        return label
    return str(platform or platform_for(label))


# A note that only says a later draft passed teaches the writer nothing.
_NON_FIX = re.compile(r"later draft passed|passed the same gates", re.I)


def is_real_fix(text: str) -> bool:
    return bool(str(text or "").strip()) and not _NON_FIX.search(str(text))


def fix_from_judge(judge: dict | None) -> str:
    """A concrete fix from the viral judge: weakest dimensions, its feedback, and better_hook."""
    if not isinstance(judge, dict):
        return ""
    weak = [str(w) for w in (judge.get("weakest") or []) if str(w).strip()]
    feedback = scrub(judge.get("feedback") or "")
    better = scrub(judge.get("better_hook") or "")
    parts = []
    if weak or feedback:
        head = f"Lift {', '.join(weak[:3])}" if weak else "Judge"
        parts.append(f"{head}: {feedback}" if feedback else head + ".")
    if better:
        parts.append(f"Stronger hook: {better}")
    return scrub(" ".join(parts))


def lessons_path() -> Path:
    override = os.getenv("OBSTACLE_LESSONS_PATH", "").strip()
    if override:
        return Path(override)
    return Path("output") / "learning" / "obstacle_lessons.json"


def _writes_enabled() -> bool:
    if os.getenv("OBSTACLE_LESSONS_PATH", "").strip():
        return True
    return not os.getenv("PYTEST_CURRENT_TEST")


def scrub(text: str) -> str:
    cleaned = _SECRET.sub("[redacted]", str(text or ""))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:500]


def classify(feedback: str) -> str:
    text = str(feedback or "").lower()
    if "ladder" in text:
        return "ladder_exhausted"
    if "viral_scoring_failed" in text or "scoring_failed" in text or "no json" in text:
        return "provider"
    if "generic" in text and "hook" in text:
        return "generic_hook"
    if "no tension" in text or "without tension" in text or "lack tension" in text or "no stakes" in text:
        return "tension"
    if "promotional" in text or "sales-led" in text or "too salesy" in text or "primarily promotional" in text:
        return "salesy_follow"
    if "viral" in text or "honesty" in text:
        return "llm_viral"
    if "product truth" in text or "fssai" in text or "chicory" in text or "per-cup" in text:
        return "product_truth"
    if "freeze-dried" in text or "process" in text or "agglomerat" in text:
        return "process_match"
    if "schema" in text or "field required" in text or "duration_s" in text:
        return "schema"
    if "provenance" in text or "unregistered_image" in text:
        return "provenance"
    if "visual" in text or "variety" in text or "aesthetic" in text or "render" in text or "layout" in text or "pale_background" in text:
        return "aesthetic"
    if "banned claim" in text or "lab tested" in text or "lab-tested" in text or "zero acidity" in text or "100%" in text or "fresh" in text:
        return "banned_claim"
    if "empty content" in text or "480" in text or "brand" in text or "brand mention" in text:
        return "brand"
    if "payoff" in text or "curiosity" in text or "hook/payoff" in text:
        return "payoff"
    if "north-star" in text or "shareability" in text or "no copy" in text:
        return "shareability"
    if "editorial" in text or "score" in text:
        return "editorial"
    if "401" in text or "403" in text or "429" in text or "provider" in text:
        return "provider"
    return "other"


def normalized_reason_code(reason: str, gate: str = "", feedback: str = "") -> str:
    """Extract a canonical normalized reason code (not full free-text feedback)."""
    combined = f"{reason} {feedback} {gate}".lower()
    
    # Specific banned claim extraction
    if "100%" in combined:
        return "banned_claim:100%"
    if "fresh" in combined:
        return "banned_claim:fresh"
    if "lab tested" in combined or "lab-tested" in combined:
        return "banned_claim:lab_tested"
    if "single-origin" in combined or "single origin" in combined:
        return "banned_claim:single_origin"
    if "zero acidity" in combined:
        return "banned_claim:zero_acidity"
    if "bean" in combined and "green bean" in combined:
        return "banned_claim:bean_wording"

    # Provider failures: distinguish by provider name so each provider has its own failure tracker
    if "provider" in combined or gate in ("provider", "creative") or "hf_" in combined:
        for prov in (
            "hf_cogvideo", "hf_hunyuan", "hf_wan_i2v", "hf_wan", "hf_ltx",
            "kaggle_bank", "pixazo", "runway", "pexels", "pixabay",
            "gemini", "groq", "cerebras", "xai", "mistral", "openrouter",
            "nvidia", "cloudflare"
        ):
            if prov in combined:
                return f"provider:{prov}"
        
    code = classify(f"{reason} {feedback}")
    if code != "other":
        return code
    if gate and gate.strip().lower() not in ("editorial", "viral", "schema", "other"):
        return gate.strip().lower().replace(" ", "_")
    return code


def _lesson_id(platform: str, gate: str, code: str) -> str:
    return f"{platform}|{gate}|{code}"


def _empty() -> dict:
    return {"version": 1, "lessons": []}


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty()
    if not isinstance(data, dict) or not isinstance(data.get("lessons"), list):
        return _empty()
    return data


def _save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    compacted = compact_lessons(data)
    blob = json.dumps(compacted, indent=2, sort_keys=True) + "\n"
    fd, tmp = tempfile.mkstemp(prefix="lessons-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(blob)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def record(platform: str, label: str, stage: str, gate: str, reason: str,
           feedback: str = "", *, fix: str = "", status: str = "",
           count: int = 1, first_seen: str = "", last_seen: str = "",
           judge: dict | None = None) -> dict | None:
    """Append or bump one lesson. Returns the stored row, or None when writes are off.

    An empty (or "later draft passed") fix is filled from the judge's weakest
    dimensions / feedback / better_hook when the caller passes ``judge``.
    """
    if not _writes_enabled():
        return None
    platform = str(platform or platform_for(label))
    label = str(label or "")
    gate = str(gate or classify(reason))
    reason = scrub(reason) or "unspecified"
    feedback = scrub(feedback)
    fix = scrub(fix) if is_real_fix(fix) else fix_from_judge(judge)
    today = date.today().isoformat()
    first_seen = first_seen or today
    last_seen = last_seen or today
    bump = _clamp_count(count)

    code = normalized_reason_code(reason, gate, feedback)
    key = _lesson_id(scope_for(label, platform), gate, code)

    path = lessons_path()
    data = _load(path)
    lessons = [row for row in data.get("lessons") or [] if isinstance(row, dict)]
    found = next((row for row in lessons if row.get("id") == key), None)
    
    sample = (feedback or reason)[:300]
    
    if found is None:
        samples = [sample] if sample else []
        found = {
            "id": key,
            "platform": platform,
            "label": label,
            "stage": str(stage or "generation"),
            "gate": gate,
            "reason": reason,
            "code": code,
            "feedback": feedback,
            "recent_samples": samples,
            "fix": fix,
            "count": bump,
            "first_seen": first_seen,
            "last_seen": last_seen,
            "status": status or "gate_holding",
        }
        lessons.append(found)
    else:
        found["count"] = _clamp_count(int(found.get("count") or 0) + bump)
        found["last_seen"] = last_seen
        samples = list(found.get("recent_samples") or [])
        if sample and sample not in samples:
            samples.append(sample)
        found["recent_samples"] = samples[-3:]
        if reason:
            found["reason"] = reason
        if feedback:
            found["feedback"] = feedback
        if fix:
            found["fix"] = fix
        elif not is_real_fix(found.get("fix")):
            found["fix"] = ""
        if status:
            found["status"] = status
        elif found.get("status") == "fixed":
            found["status"] = "gate_holding"
        found["stage"] = str(stage or found.get("stage") or "generation")
        found["code"] = code
        found["label"] = label

    data["version"] = 1
    data["lessons"] = lessons
    _save(path, data)
    return found


def mark_fixed(label: str, fix: str, gate: str = "", judge: dict | None = None) -> None:
    """Note what cleared the latest open lesson for this asset.

    "later draft passed the same gates" is not a fix; the judge's critique of the
    rejected draft (what the writer acted on) is recorded instead, when given.
    """
    if not _writes_enabled():
        return
    path = lessons_path()
    data = _load(path)
    lessons = [row for row in data.get("lessons") or [] if isinstance(row, dict)]
    platform = platform_for(label)
    candidates = [
        row for row in lessons
        if row.get("label") == label and row.get("platform") == platform
        and row.get("status") != "external"
        and (not gate or row.get("gate") == gate)
    ]
    if not candidates:
        return
    row = candidates[-1]
    row["status"] = "fixed"
    real = scrub(fix) if is_real_fix(fix) else fix_from_judge(judge)
    row["fix"] = real or (row.get("fix") if is_real_fix(row.get("fix")) else "")
    row["last_seen"] = date.today().isoformat()
    data["lessons"] = lessons
    _save(path, data)


def _clamp_count(value: object) -> int:
    try:
        count = int(value or 1)
    except (TypeError, ValueError):
        count = 1
    return max(1, min(count, _MAX_COUNT))


def _days_seen(row: dict) -> int:
    try:
        first = date.fromisoformat(str(row.get("first_seen") or "")[:10])
        last = date.fromisoformat(str(row.get("last_seen") or "")[:10])
        return max(1, (last - first).days + 1)
    except ValueError:
        return 1


def _rebase_saturated(row: dict) -> None:
    """A count stuck at the cap is an artifact of the old summing merge, not a frequency.

    217 of 500 rows sat at 9999 on 7 Dec 2026, so every lesson looked equally
    urgent. Such a count is replaced by the number of days the lesson was seen
    (an honest lower bound); live counts grow by one per occurrence again.
    """
    if _clamp_count(row.get("count")) >= _MAX_COUNT:
        row["count"] = _days_seen(row)
        row["count_rebased"] = True


def compact_lessons(data: dict) -> dict:
    """Merge rows with the same (platform, gate, normalized_reason_code) into one row.

    Idempotent: compacting an already-compacted file returns the same counts.
    Canonical rows (id already equals the canonical key) are copies of one
    history, so duplicates keep the MAX count. Legacy free-text rows are folded
    (summed) only while no canonical row exists for their key; once it exists
    they were already counted and are dropped. The old version summed legacy
    rows into the canonical row on every save, and the engine-state merge
    brought the legacy rows back each run, so counts grew to millions
    ("generic_hook 2865642x") and the file never shrank (14,435 rows, 17 MB).

    Capped at 500 rows, newest first.
    """
    lessons = [row for row in data.get("lessons") or [] if isinstance(row, dict)]
    by_key: dict[str, dict] = {}
    legacy: dict[str, list[dict]] = {}

    def _key_for(row: dict) -> tuple[str, str, str, str]:
        platform = str(row.get("platform") or platform_for(row.get("label", "")))
        gate = str(row.get("gate") or classify(row.get("reason", "")))
        code = row.get("code") or normalized_reason_code(
            str(row.get("reason") or ""), gate, str(row.get("feedback") or ""))
        legacy_key = _lesson_id(platform, gate, str(code))
        if str(row.get("id") or "") == legacy_key:
            # A row keyed by platform before lessons were keyed by content type:
            # keep it as is (still read as a platform-wide fallback).
            return legacy_key, platform, gate, str(code)
        scope = scope_for(str(row.get("label") or ""), platform)
        return _lesson_id(scope, gate, str(code)), platform, gate, str(code)

    def _absorb(cur: dict, row: dict, *, add: bool) -> None:
        count = _clamp_count(row.get("count"))
        cur_count = _clamp_count(cur.get("count"))
        cur["count"] = _clamp_count(cur_count + count) if add else max(cur_count, count)
        last_seen = str(row.get("last_seen") or "")
        first_seen = str(row.get("first_seen") or "")
        if last_seen and last_seen > str(cur.get("last_seen") or ""):
            cur["last_seen"] = last_seen
            for field in ("reason", "feedback", "status", "label", "stage"):
                if row.get(field):
                    cur[field] = row[field]
        if first_seen and (not cur.get("first_seen") or first_seen < str(cur.get("first_seen"))):
            cur["first_seen"] = first_seen
        if not cur.get("fix") and row.get("fix"):
            cur["fix"] = row["fix"]
        samples = list(cur.get("recent_samples") or [])
        for sample in list(row.get("recent_samples") or []):
            if sample and sample not in samples:
                samples.append(sample)
        cur["recent_samples"] = samples[-3:]

    def _fresh(row: dict, key: str, platform: str, gate: str, code: str) -> dict:
        merged = dict(row)
        merged.update({"id": key, "platform": platform, "gate": gate, "code": code,
                       "count": _clamp_count(row.get("count")),
                       "reason": str(row.get("reason") or ""),
                       "feedback": str(row.get("feedback") or "")})
        sample = scrub(str(row.get("feedback") or row.get("reason") or ""))[:300]
        samples = list(row.get("recent_samples") or [])
        if sample and sample not in samples:
            samples.append(sample)
        merged["recent_samples"] = samples[-3:]
        return merged

    for row in lessons:
        if row.get("id") and not any(row.get(f) for f in ("platform", "label", "gate", "reason", "feedback")):
            # Nothing to classify: keep the row under its own id (never fold it).
            rid = str(row["id"])
            if rid in by_key:
                _absorb(by_key[rid], row, add=False)
            else:
                by_key[rid] = dict(row, count=_clamp_count(row.get("count")))
            continue
        key, platform, gate, code = _key_for(row)
        if str(row.get("id") or "") != key:
            legacy.setdefault(key, []).append(row)
            continue
        if key in by_key:
            _absorb(by_key[key], row, add=False)
        else:
            by_key[key] = _fresh(row, key, platform, gate, code)

    for key, rows in legacy.items():
        if key in by_key:
            continue  # already folded into the canonical row on an earlier save
        _, platform, gate, code = _key_for(rows[0])
        cur = _fresh(rows[0], key, platform, gate, code)
        for row in rows[1:]:
            _absorb(cur, row, add=True)
        by_key[key] = cur

    for row in by_key.values():
        _rebase_saturated(row)
        if row.get("fix") and not is_real_fix(row.get("fix")):
            row["fix"] = ""
    # Pinned banned claims stay on top, then newest, then most frequent.
    sorted_lessons = sorted(
        by_key.values(),
        key=lambda r: (
            1 if r.get("gate") == "banned_claim" else 0,
            str(r.get("last_seen") or ""),
            int(r.get("count") or 0),
        ),
        reverse=True,
    )
    return {"version": 1, "lessons": sorted_lessons[:_MAX_LESSONS_FILE_ROWS]}


def prompt_block(label: str) -> str:
    """Recent lessons for this content type, deduplicated and capped. External rows are omitted.

    Rows keyed by this piece name come first. Older rows keyed by platform (before
    lessons were keyed by content type) are still read, after them, as a fallback.
    """
    scope = scope_for(label)
    platform = platform_for(label)
    data = _load(lessons_path())
    live = [row for row in data.get("lessons") or []
            if isinstance(row, dict) and row.get("status") != "external"]
    own = [row for row in live if str(row.get("id") or "").split("|")[0] == scope]
    # Old rows were keyed by platform (any id not starting with a piece name).
    legacy = [row for row in live if row not in own
              and str(row.get("id") or "").split("|")[0] not in _PLATFORM
              and row.get("platform") == platform]
    rows = own + legacy
    if not rows:
        return ""

    def newest(group):
        return sorted(group, key=lambda row: (str(row.get("last_seen") or ""), int(row.get("count") or 0)),
                      reverse=True)

    # Pinned claim bans stay in the prompt
    pinned = [row for row in rows if row.get("gate") == "banned_claim"]
    # Newest first: a lesson last seen weeks ago must not outrank today's hold.
    # This type's own lessons rank above the old platform-wide ones.
    rest = (newest([row for row in own if row.get("gate") != "banned_claim"])
            + newest([row for row in legacy if row.get("gate") != "banned_claim"]))

    if len(pinned) >= _MAX_LINES:
        chosen = pinned[:_MAX_LINES]
    else:
        chosen = pinned + rest[:(_MAX_LINES - len(pinned))]

    lines = ["OBSTACLE LESSONS (do not repeat these; a repeat fails the gate):"]
    seen_lines = set()

    for row in chosen:
        reason = scrub(row.get("reason") or row.get("code") or "")
        fix = scrub(row.get("fix") or "") if is_real_fix(row.get("fix")) else ""
        feedback = scrub(row.get("feedback") or "")
        bit = f"- {row.get('gate')}: {reason}"
        if feedback and feedback.lower() not in reason.lower():
            bit += f" Judge: {feedback}"
        if fix:
            bit += f" Fix: {fix}"
        bit = bit[:280]

        if bit not in seen_lines:
            seen_lines.add(bit)
            lines.append(bit)

    text = "\n".join(lines)
    if len(text) <= _MAX_PROMPT:
        return text
    return text[:_MAX_PROMPT].rsplit("\n", 1)[0]
