"""
Continuous Learning Engine — closes the loop between published content
and future generation.

Historical performance is always scored under the KPI stamped when the asset
was created. A later founder-policy change may discount old evidence, but must
never silently rewrite the yardstick under which an experiment originally ran.
"""
from content_generator.core.ist_dates import today_ist
import datetime
import json
import logging
import os
import tempfile

logger = logging.getLogger(__name__)
_LEARNING_DIR = os.getenv("LEARNING_DIR", os.path.join("output", "learning"))
_LOG_PATH = os.path.join(_LEARNING_DIR, "performance_log.json")

METRIC_FIELDS = [
    "views", "reach", "impressions", "watch_time_s", "avg_view_duration_s",
    "completion_rate", "shares", "saves", "comments", "engaged_users", "profile_visits",
    "follows_gained", "website_clicks", "likes", "revenue", "orders",
]


def _load_log(*, strict: bool = False) -> list[dict]:
    if not os.path.exists(_LOG_PATH):
        return []
    try:
        with open(_LOG_PATH, "r", encoding="utf-8") as f:
            payload = json.load(f)
        if not isinstance(payload, list) or any(not isinstance(item, dict) for item in payload):
            raise ValueError("performance log must be a JSON array of objects")
        return payload
    except (OSError, ValueError, TypeError) as exc:
        logger.warning("[learning] Could not read log: %s", exc)
        if strict:
            raise ValueError(f"Refusing to overwrite invalid performance log: {_LOG_PATH}") from exc
        return []


def _save_log(entries: list[dict]) -> None:
    """Write learning history atomically so a crash cannot truncate the log."""
    parent = os.path.dirname(os.path.abspath(_LOG_PATH))
    os.makedirs(parent, exist_ok=True)
    tmp_name = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=parent,
            prefix=f".{os.path.basename(_LOG_PATH)}.", suffix=".tmp", delete=False,
        ) as handle:
            tmp_name = handle.name
            json.dump(entries, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, _LOG_PATH)
    finally:
        if tmp_name and os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                logger.warning("[learning] Could not clean temp log file %s", tmp_name)


def record_performance(
    asset_id: str, track: str, hook: str = "", topic: str = "",
    format_used: str = "", posted_at: str = "", metrics: dict = None,
    notes: str = "", audio_category: str = "", kpi_at_creation: str = "",
    policy_version: str = "", attention_mechanism: str = "",
    scroller_state: str = "", psychology_frame: str = "",
    hook_strategy: str = "", payoff_type: str = "", decision_version: str = "",
    platform: str = "", observation_window: str = "", publication_id: str = "",
) -> dict:
    """Record performance idempotently and preserve the creation-time objective."""
    entries = _load_log(strict=True)
    normalized_platform = str(platform or "").strip().lower()
    normalized_window = str(observation_window or "").strip().lower()
    entry = {
        "asset_id": asset_id, "track": track, "platform": normalized_platform or None,
        "observation_window": normalized_window or None,
        "publication_id": str(publication_id or "").strip() or None, "kpi": kpi_at_creation,
        "policy_version": policy_version, "hook": hook, "topic": topic,
        "format": format_used, "attention_mechanism": attention_mechanism or None,
        "scroller_state": scroller_state or None, "psychology_frame": psychology_frame or None,
        "hook_strategy": hook_strategy or None, "payoff_type": payoff_type or None,
        "decision_version": decision_version or None, "audio_category": audio_category,
        "posted_at": posted_at or today_ist().isoformat(),
        "recorded_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "metrics": {k: v for k, v in (metrics or {}).items() if k in METRIC_FIELDS},
        "notes": notes,
    }
    # Retries, overlapping Actions runs and ledger replays must not inflate
    # the sample count. A platform/window observation is one independent sample.
    # One learning sample per published post; later 72h/7d observations update
    # that same sample instead of counting one creative as multiple experiments.
    key = (normalized_platform, str(publication_id or "").strip() or str(asset_id))
    replaced = False
    for index, previous in enumerate(entries):
        previous_key = (
            str(previous.get("platform") or "").strip().lower(),
            str(previous.get("publication_id") or previous.get("asset_id") or ""),
        )
        if previous_key == key:
            # Keep existing useful creative metadata if a replay lacks it.
            for field in ("hook", "topic", "format", "kpi", "policy_version",
                          "attention_mechanism", "hook_strategy", "payoff_type",
                          "decision_version", "scroller_state", "psychology_frame"):
                if not entry.get(field) and previous.get(field):
                    entry[field] = previous[field]
            entries[index] = entry
            replaced = True
            break
    if not replaced:
        entries.append(entry)
    _save_log(entries)
    logger.info("[learning] %s performance for %s (%s/%s)",
                "Updated" if replaced else "Recorded", asset_id,
                normalized_platform or "legacy", normalized_window or "legacy")
    return entry


_HALF_LIFE_DAYS = 30.0
_CROSS_OBJECTIVE_DISCOUNT = 0.4
_MIN_OBSERVED_SIGNALS = 2
# A single winner is an anecdote, not a learned rule. Keep the engine exploratory
# until a mechanism has enough independent observations to support reuse.
_MIN_LEARNING_SAMPLES = 30  # honest threshold: no top/bottom-20% teaching on noise


def _entry_kpi(entry: dict) -> str | None:
    """Return the KPI recorded when the asset was created; None means legacy."""
    stamped = str(entry.get("kpi") or "").strip().lower()
    return stamped or None


def _observed_count(entry: dict) -> int:
    from content_generator.core.reward import observed_metrics
    return len(observed_metrics(entry.get("metrics", {}), _entry_kpi(entry)))


def _is_measurable(entry: dict) -> bool:
    """Only teach from records with enough actually observed KPI signals."""
    return _observed_count(entry) >= _MIN_OBSERVED_SIGNALS


def _engagement_score(m: dict, kpi: str | None = None) -> float:
    """Score metrics under the creation-time KPI (or active KPI for legacy)."""
    from content_generator.core.reward import score as _reward
    return _reward(m, kpi)


def _recency_factor(entry: dict) -> float:
    ts = str(entry.get("posted_at") or entry.get("recorded_at") or "")[:10]
    if not ts:
        return 1.0
    try:
        age = (today_ist() - datetime.date.fromisoformat(ts)).days
    except Exception:
        return 1.0
    return float(0.5 ** (max(age, 0) / _HALF_LIFE_DAYS))


def _objective_factor(entry: dict) -> float:
    """Discount different-objective evidence without re-scoring its metrics."""
    stamped = _entry_kpi(entry)
    if not stamped:
        return 1.0
    try:
        from content_generator.core.reward import get_active_kpi
        return 1.0 if stamped == get_active_kpi() else _CROSS_OBJECTIVE_DISCOUNT
    except Exception as e:
        logger.debug("[learning] objective compare unavailable: %s", e)
        return 1.0


_MIN_MEANINGFUL_REACH = 200


def _has_meaningful_reach(entry: dict) -> bool:
    m = entry.get("metrics") or {}
    for key in ("reach", "views", "impressions"):
        value = m.get(key)
        if isinstance(value, (int, float)) and value >= _MIN_MEANINGFUL_REACH:
            return True
    return False


def is_teachable(entry: dict) -> bool:
    """Exclude rejected claims, thin measurement, and sub-meaningful reach.

    At 0-1 likes / tiny reach, top-vs-bottom classification is noise; those
    entries stay recorded but never teach the generator.
    """
    if not _is_measurable(entry):
        return False
    hook = str(entry.get("hook") or "")
    if not hook:
        return True
    try:
        from content_generator.core.claim_verifier import verify_claims
        findings = verify_claims(hook)
    except Exception as e:
        logger.debug("[learning] claim check unavailable: %s", e)
        return True
    if findings:
        logger.debug("[learning] %s excluded from learning — hook carries %s",
                     entry.get("asset_id"), [f["type"] for f in findings])
        return False
    return True


def _weighted_score(entry: dict) -> float:
    return (
        _engagement_score(entry.get("metrics", {}), _entry_kpi(entry))
        * _recency_factor(entry)
        * _objective_factor(entry)
    )


def analyze() -> dict:
    entries = _load_log()
    measured = [e for e in entries if e.get("metrics") and _is_measurable(e)]
    scored = [(e, _weighted_score(e)) for e in measured]
    if not scored:
        return {"winners": [], "failed": [], "median_score": 0.0, "count": 0,
                "unmeasurable": len(entries)}
    scores = sorted(s for _, s in scored)
    median = scores[len(scores) // 2]
    winners = [e for e, s in scored if s >= median and s > 0 and is_teachable(e)]
    failed = [e for e, s in scored
              if s <= median * 0.5 and _objective_factor(e) == 1.0]
    return {"winners": winners, "failed": failed, "median_score": median,
            "count": len(scored), "unmeasurable": len(entries) - len(measured)}


def _infer_reason(entry: dict) -> str:
    m = entry.get("metrics", {})
    revenue = m.get("revenue")
    if revenue is not None and revenue > 0:
        return f"generated Rs {revenue:.0f} in attributed sales — conversion structure"
    views = m.get("views") if m.get("views") is not None else m.get("reach")
    if views is None or views <= 0:
        return ""
    rates = {}
    for key, label in (("saves", "high save rate — reference/utility value"),
                       ("shares", "high share rate — identity/social value"),
                       ("comments", "high comment rate — opinion/conversation trigger")):
        value = m.get(key)
        if value is not None:
            rates[label] = value / views
    if not rates:
        return ""
    return max(rates.items(), key=lambda item: item[1])[0]


def get_learning_block(max_items: int = 5) -> str:
    """Return recency- and objective-aware patterns only after enough evidence exists."""
    entries = _load_log()
    eligible = [e for e in entries if e.get("metrics") and is_teachable(e)
                and _has_meaningful_reach(e)]
    if len(eligible) < _MIN_LEARNING_SAMPLES:
        return ""

    # Prefer mechanism groups with enough evidence. If none has reached the
    # threshold, fall back to the overall evidence pool without pretending a
    # sparse mechanism is statistically established.
    mechanism_counts: dict[str, int] = {}
    for e in eligible:
        mechanism = str(e.get("attention_mechanism") or "").strip().lower()
        if mechanism:
            mechanism_counts[mechanism] = mechanism_counts.get(mechanism, 0) + 1
    mature_mechanisms = {k for k, v in mechanism_counts.items() if v >= _MIN_LEARNING_SAMPLES}
    if mature_mechanisms:
        eligible = [
            e for e in eligible
            if not str(e.get("attention_mechanism") or "").strip()
            or str(e.get("attention_mechanism") or "").strip().lower() in mature_mechanisms
        ]

    scored = sorted(
        ((e, _weighted_score(e)) for e in eligible),
        key=lambda x: x[1], reverse=True,
    )
    seen, unique = set(), []
    for entry, weighted in scored:
        key = (str(entry.get("hook", "")).strip().lower(),
               str(entry.get("topic", "")).strip().lower())
        if key not in seen:
            seen.add(key)
            unique.append((entry, weighted))
    scored = unique
    if len(scored) < _MIN_LEARNING_SAMPLES:
        return ""

    n_top = max(1, len(scored) // 5)
    top = scored[:n_top]
    same_obj = [(e, s) for e, s in scored if _objective_factor(e) == 1.0]
    bottom = same_obj[-n_top:] if same_obj else []

    lines = [
        "VIRAL MEMORY (this account's actual measured results — compounds over months):",
        "Use ONLY hook/topic structures similar to the TOP 20%. AVOID the bottom 20%.",
        "Evidence rule: no mechanism is considered learned until it has at least 30 measured observations with meaningful reach.",
        "TOP 20% — reuse these structures:",
    ]
    for e, _ in top[:max_items]:
        desc = " | ".join(filter(None, [e.get("hook"), e.get("topic"), e.get("format")]))
        reason = _infer_reason(e)
        if desc:
            lines.append(f"  + {desc}" + (f"  [why: {reason}]" if reason else ""))
    lines.append("BOTTOM 20% — never repeat these structures:")
    for e, _ in bottom[:max_items]:
        desc = " | ".join(filter(None, [e.get("hook"), e.get("topic"), e.get("format")]))
        if desc:
            lines.append(f"  - {desc}")
    return "\n".join(lines)




def _with_daily_feedback(target: str, measured: str, label: str = "") -> str:
    """Append the compact daily feedback block without replacing measured signals.

    With a piece ``label`` the block carries that content type's own gate lessons.
    """
    feedback = ""
    try:
        from content_generator.core.daily_feedback import PIECE_TYPES, build_feedback_block
        feedback = build_feedback_block(label if label in PIECE_TYPES else target) or ""
    except Exception as exc:
        logger.debug("[learning-engine] daily feedback unavailable: %s", exc)
    parts = [p for p in (measured, feedback) if p]
    return "\n\n".join(parts)


def get_platform_learning_block(platform: str, max_items: int = 3, label: str = "") -> str:
    """Return measured wins and cautions for one platform after 30 independent posts.

    Daily feedback (gate digest, do-not-repeat, last-7-day top/bottom when
    there is a real audience signal) is appended and must never replace the
    provisional/measured block built from the performance log.
    """
    target = str(platform or "").strip().lower()
    if not target:
        return ""
    entries = [
        e for e in _load_log()
        if str(e.get("platform") or "").strip().lower() == target
        and e.get("metrics") and is_teachable(e)
    ]
    # Deduplicate by asset/window even if an old log was manually merged.
    unique: dict[tuple[str, str], dict] = {}
    for entry in entries:
        key = str(entry.get("publication_id") or entry.get("asset_id") or "")
        unique[key] = entry
    eligible = list(unique.values())
    if not eligible:
        return _with_daily_feedback(target, "", label)
    # Winner/caution claims require the full honest-learning threshold:
    # 30 independent posts with meaningful reach. Below that, measured
    # posts still surface as provisional diagnostics with no winner claims.
    meaningful = [e for e in eligible if _has_meaningful_reach(e)]
    if len(meaningful) >= _MIN_LEARNING_SAMPLES:
        eligible = meaningful
    if len(meaningful) < _MIN_LEARNING_SAMPLES:
        # Do not wait a week or five posts before the next generation can react.
        # Surface the actual observations immediately, but label them provisional
        # and forbid winner/loser claims until the independent sample threshold.
        recent = sorted(
            eligible,
            key=lambda e: str(e.get("posted_at") or e.get("recorded_at") or ""),
            reverse=True,
        )[:max_items]
        lines = [
            f"PROVISIONAL {target.upper()} SIGNALS ({len(eligible)} measured independent post(s); not enough evidence to declare winners):",
            "Use these as diagnostic observations for tomorrow, not as proven rules. Test a controlled variation and keep exploring.",
            "Recent measured posts:",
        ]
        metric_keys = (
            "views", "reach", "impressions", "likes", "shares", "saves",
            "comments", "follows_gained", "website_clicks", "orders", "revenue",
        )
        for entry in recent:
            description = " | ".join(filter(None, [
                entry.get("hook"), entry.get("topic"), entry.get("format")
            ]))
            observed = entry.get("metrics") or {}
            summary = ", ".join(
                f"{key}={observed[key]}" for key in metric_keys
                if key in observed and observed[key] is not None
            )
            if description or summary:
                lines.append("  - " + (description or "Published asset") + (f" — observed: {summary}" if summary else ""))
        lines.append("Change one meaningful creative variable at a time; never infer causation from a single post.")
        return _with_daily_feedback(target, "\n".join(lines), label)
    scored = sorted(((e, _weighted_score(e)) for e in eligible), key=lambda pair: pair[1], reverse=True)
    n = max(1, len(scored) // 5)
    winners = scored[:n]
    same_objective = [(e, score) for e, score in scored if _objective_factor(e) == 1.0]
    cautions = same_objective[-n:] if same_objective else []
    lines = [
        f"MEASURED {target.upper()} LEARNING (only this platform's own observations; {len(eligible)} independent posts):",
        "Reuse the winning structures as hypotheses, not guarantees. Do not copy wording verbatim.",
        "Better-performing structures:",
    ]
    for entry, _score in winners[:max_items]:
        description = " | ".join(filter(None, [entry.get("hook"), entry.get("topic"), entry.get("format")]))
        reason = _infer_reason(entry)
        if description:
            lines.append(f"  + {description}" + (f" [observed signal: {reason}]" if reason else ""))
    lines.append("Structures to rework or test differently:")
    for entry, _score in cautions[:max_items]:
        description = " | ".join(filter(None, [entry.get("hook"), entry.get("topic"), entry.get("format")]))
        if description:
            lines.append(f"  - {description}")
    lines.append("Use these as directional evidence; preserve brand policy and keep testing alternatives.")
    return _with_daily_feedback(target, "\n".join(lines), label)
