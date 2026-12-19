"""
Autonomous daily content scheduler.

Full pipeline with health checks, retry, watchdog, and weekly summary:

  05:00  Health check
  05:05  Research (trends + competitors)
  06:00  Generate content
  06:30  Editorial review
  06:45  Assign business objectives
  06:50  Store in semantic memory
  06:55  Save output
  07:00  Nurture dispatch (stalling leads -> WhatsApp/email)
  07:05  Weekly summary (Mondays only)

APScheduler required for daemon mode:  pip install apscheduler
run_now() works without APScheduler for manual / CI use.

Environment variables:
  SCHEDULER_HOUR    (default 6)
  SCHEDULER_MINUTE  (default 0)
  SCHEDULER_TZ      (default Asia/Kolkata)
  ENABLE_EDITORIAL_REVIEW (default true)
  ENABLE_WEEKLY_SUMMARY   (default true)
"""
import json
import logging
import os
import re
import time
import datetime

logger = logging.getLogger(__name__)


# ── Full pipeline ─────────────────────────────────────────────────────────────


def _refresh_shopify_prices() -> None:
    """Pull live Shopify prices before any content is written. Soft-fails."""
    try:
        from content_generator.core.price_truth import refresh
        refresh()
    except Exception as exc:
        logger.warning("[prices] refresh skipped: %s", exc)
    try:
        from content_generator.core.price_truth import stale_snapshot_warning
        stale = stale_snapshot_warning()
        if stale:
            logger.error("[prices] STALE: %s", stale)
            print(f"::warning::{stale}")
    except Exception as exc:
        logger.warning("[prices] freshness check skipped: %s", exc)


def run_full_pipeline(day_number: int = None) -> dict:
    """
    Execute the complete autonomous content pipeline end-to-end.

    Steps: lock -> health -> research -> generate -> editorial -> objectives ->
           memory -> save -> snapshot -> nurture -> founder_report -> summary
    Every step is wrapped in watchdog + retry. One failing step never kills the others.
    """
    from content_generator.scheduler.run_lock import RunLock

    # ── Run lock — skip if today already ran (bypassed in dry-run mode) ───────
    is_dry = bool(os.getenv("DRY_RUN"))
    lock = RunLock()
    if not is_dry:
        lock.__enter__()
        if lock.already_ran:
            logger.info("[scheduler] Today's run already completed — exiting")
            return {"_skipped": True, "reason": "already_ran_today"}

    # The lock is marked completed only after the work finishes, and released if
    # it raises. This path called __enter__() and never __exit__(), release() or
    # mark_completed() — the same defect already fixed in scheduler/slots.py but
    # left here, so the generate lock was written "started" and never closed.
    # Observed live: output/.running stuck at "2026-08-19|2632|started" while
    # the run had long since finished. A retry or manual dispatch inside the
    # 45-minute staleness window is then skipped as "a run is still in flight".
    try:
        result = _run_generate_slot(day_number)
    except Exception:
        if not is_dry:
            lock.release()          # crashed — let the next attempt proceed
        raise
    if not is_dry:
        lock.mark_completed()
    return result


def _run_generate_slot(day_number: int = None) -> dict:
    """The generate slot's work. The lock lifecycle belongs to run_full_pipeline."""
    from content_generator.scheduler.watchdog import timed_step, run_with_hard_timeout
    from content_generator.scheduler.retry_manager import RetryManager
    from content_generator.scheduler.health_monitor import assert_healthy

    rm = RetryManager(default_max_retries=2, default_base_wait=30)
    t0 = time.time()

    # Resolve the day number ONCE up front so every path — including the
    # emergency fallback — carries the correct day (not 0).
    if day_number is None:
        from content_generator.rotation import get_day_number
        day_number = get_day_number()

    logger.info("[scheduler] ======= AUTONOMOUS PIPELINE START =======")

    # ── 0. Health check ───────────────────────────────────────────────────────
    with timed_step("health_check", timeout_s=30):
        assert_healthy()

    # ── 0.5 Insights — auto-record yesterday's post performance ──────────────
    # Runs BEFORE generation so today's prompts learn from yesterday's results.
    # fatal=False: on 2026-08-21 this step timed out and the TimeoutError
    # propagated out of run_full_pipeline, so the day produced no content at
    # all. Measurement informs content; it must never be able to prevent it.
    with timed_step("insights_fetch", timeout_s=180, fatal=False):
        rm.run(
            fn=lambda: _do_fetch_insights(),
            label="insights_fetch",
            max_retries=0,
        )

    # ── 0.6 Revenue attribution — Shopify orders -> post-level learning ──────
    with timed_step("revenue_attribution", timeout_s=120, fatal=False):
        rm.run(
            fn=lambda: _do_revenue_attribution(),
            label="revenue_attribution",
            max_retries=0,
        )

    # ── 1. Research ───────────────────────────────────────────────────────────
    research: dict = {}
    with timed_step("research", timeout_s=120):
        step = rm.run(
            fn=lambda: _do_research(day_number=day_number),
            label="research",
            max_retries=1,
        )
        if step.success:
            research = step.value

    # ── 2. Generate (with emergency fallback) ─────────────────────────────────
    from content_generator.pipeline.generator import generate_daily_content, save_content

    content: dict = {}
    # timeout_s must cover the retry policy or the watchdog fires mid-schedule.
    # RetryManager backs off 60*2^(n-1) + jitter(0,60), so 3 attempts wait
    # 180-300s BEFORE counting the attempts themselves. On 2026-09-07 three
    # attempts plus waits ran 833s against a 600s budget: the timer fired at
    # 05:18:37 while attempt 3 had not started, and the run continued to 05:22:30.
    #
    # fatal=False because of what happened next. The pipeline built the
    # emergency fallback at 05:22:30 — successfully — and then timed_step's
    # __exit__ raised the TimeoutError and killed the run, discarding it. Day
    # 249 has no content file at all. The fallback exists precisely so a bad
    # provider day still ships; a watchdog that throws it away defeats the
    # entire mechanism. Same defect class as insights_fetch above.
    with timed_step("content_generation", timeout_s=1500, fatal=False):
        step = rm.run(
            fn=lambda: generate_daily_content(day_number=day_number, research_context=research),
            label="content_generation",
            max_retries=2,
            base_wait=60,
        )
        if step.success:
            content = step.value
        else:
            # Emergency fallback — never miss a day
            logger.error("[scheduler] All LLM providers failed — activating emergency fallback")
            from content_generator.scheduler.fallback import emergency_content_set
            content = emergency_content_set(day_number=day_number)

    dn = content.get("day_number", 0)

    # ── 3. Brand injection + editorial review ────────────────────────────────
    _inject_brand_into_content(content, day=dn)
    _refresh_shopify_prices()

    # ── 3a. Distinctness gate (before scoring) ───────────────────────────────
    # Every piece today must be its own idea, and no surface may repeat an
    # opening from the last 14 days. Collisions are regenerated here, so the
    # editorial gate below scores the distinct version. No gate is lowered.
    with timed_step("distinctness_gate", timeout_s=int(os.getenv("DISTINCT_TIMEOUT_S", "420")), fatal=False):
        _do_distinctness(content, stage="pre_editorial")

    # Soft deadline inside the review loop stops new attempts before the hard
    # timeout, so pieces that already PASSED are kept and saved. Previously the
    # hard timeout raised and the run exited, discarding passing drafts (day 286:
    # an 8.4 Threads post was lost). Unpassed pieces stay unapproved (held) and
    # retry-unposted.yml picks them up; the 8.0 gate is unchanged.
    import time as _time
    _editorial_budget = int(os.getenv("EDITORIAL_TIMEOUT_S", "1800"))
    _EDITORIAL_DEADLINE["at"] = _time.monotonic() + max(60, _editorial_budget - 240)
    try:
        run_with_hard_timeout(
            "editorial_review",
            lambda: rm.run(fn=lambda: _do_editorial(content), label="editorial_review", max_retries=1),
            timeout_s=_editorial_budget,
        )
    except TimeoutError as exc:
        _EDITORIAL_DEADLINE["at"] = 0.0  # tell the abandoned worker to stop now
        logger.error("[editorial] %s — keeping pieces that already passed; the rest stay held "
                     "for retry-unposted", exc)
    finally:
        _EDITORIAL_DEADLINE["at"] = None

    # ── 3b. Distinctness re-check after editorial rewrites ───────────────────
    # Editorial regenerations can drift back into a collision. Anything still
    # colliding is regenerated once more and re-scored by the same editorial
    # gate before it can be approved.
    with timed_step("distinctness_recheck", timeout_s=int(os.getenv("DISTINCT_TIMEOUT_S", "420")), fatal=False):
        _do_distinctness(content, stage="post_editorial",
                         rescore=lambda labels: _rescore_with_deadline(content, labels), max_rounds=1)

    # ── 4. Business objectives ────────────────────────────────────────────────
    with timed_step("objective_assignment", timeout_s=10):
        step = rm.run(
            fn=lambda: _do_objectives(content, dn),
            label="objective_assignment",
        )
        if step.success and step.value:
            content = step.value

    with timed_step("growth_engine", timeout_s=int(os.getenv("GROWTH_TIMEOUT_S", "1200")), fatal=False):
        try:
            from content_generator.core.growth_engine import enforce_portfolio
            content["growth_portfolio"] = enforce_portfolio(
                content,
                regenerate=lambda label, piece, feedback: _regenerate_piece(label, piece, feedback, content),
            )
        except Exception as exc:
            logger.exception("[growth] portfolio gate failed")
            content["growth_portfolio"] = {"passes": False, "error": type(exc).__name__}

    # ── 5. Semantic memory ────────────────────────────────────────────────────
    with timed_step("memory_store", timeout_s=30):
        rm.run(fn=lambda: _do_memory(content, dn), label="memory_store", max_retries=1)

    # ── 6. Save ───────────────────────────────────────────────────────────────
    filepath = ""
    with timed_step("save_output", timeout_s=30):
        step = rm.run(fn=lambda: save_content(content), label="save_output")
        if step.success:
            filepath = step.value

    # ── 7. Daily snapshot ─────────────────────────────────────────────────────
    with timed_step("snapshot", timeout_s=30):
        rm.run(fn=lambda: _do_snapshot(content, dn), label="snapshot", max_retries=1)

    # ── 7b. Render + inspect actual creatives before publish ─────────────────
    # The audit sees the rendered files, not just prompts or metadata.
    image_results = {}
    with timed_step("image_generation", timeout_s=int(os.getenv("IMAGE_GEN_TIMEOUT_S", "900")), fatal=False):
        step = rm.run(fn=lambda: _do_generate_images(content, dn), label="image_generation", max_retries=1)
        if step.success and isinstance(step.value, dict):
            image_results = step.value


    with timed_step("creative_post_audit", timeout_s=120, fatal=False):
        try:
            from content_generator.analytics.creative_post_audit import audit_generated_creatives, audit_summary
            audit = audit_generated_creatives(
                day_number=dn,
                generation_id=str(content.get("generation_id") or ""),
                image_results=image_results,
                content=content,
            )
            content["_creative_audit"] = audit
            logger.info("[creative-audit] %s", audit_summary(audit))
            # Persist before publishing so the NEXT generation can consume it.
            from content_generator.pipeline.generator import save_content
            save_content(content)
        except Exception as e:
            logger.warning("[creative-audit] non-blocking audit failed: %s", e)

    # ── 8. Nurture dispatch ───────────────────────────────────────────────────
    nurture_result: dict = {}
    with timed_step("nurture_dispatch", timeout_s=120):
        step = rm.run(fn=_do_nurture, label="nurture_dispatch", max_retries=1)
        if step.success:
            nurture_result = step.value or {}

    # ── 9. Publish to all platforms ───────────────────────────────────────────
    publish_result: dict = {}
    with timed_step("publish", timeout_s=300):
        step = rm.run(
            fn=lambda: _do_publish_if_enabled(content, dn),
            label="publish",
            max_retries=1,
        )
        if step.success:
            publish_result = step.value or {}

    # ── 10. Founder WhatsApp report ───────────────────────────────────────────
    with timed_step("founder_report", timeout_s=60):
        rm.run(
            fn=lambda: _do_founder_report(content, nurture_result, publish_result),
            label="founder_report",
        )

    # ── 11. Weekly summary (Mondays only) ─────────────────────────────────────
    if os.getenv("DRY_RUN", "").strip().lower() not in ("1", "true", "yes", "on"):
        _maybe_weekly_summary()

    elapsed = round(time.time() - t0, 1)
    logger.info("[scheduler] ======= DONE in %.1fs -> %s =======", elapsed, filepath)

    # Log retry history
    failed = [h for h in rm.history if not h["success"]]
    if failed:
        logger.warning("[scheduler] Steps that needed retry: %s", [h["label"] for h in failed])

    # Concise DAILY SUMMARY — the human-readable "what happened today" line, so
    # the founder/ops don't have to read 700 log lines.
    try:
        _log_daily_summary(content, publish_result, elapsed, failed)
    except Exception as e:
        logger.debug("[scheduler] daily summary failed: %s", e)

    # Carry the publish outcome out with the result. CI needs to assert that
    # something actually reached a platform — a run that generates perfectly
    # and posts nothing is a green tick and silence. publish_result was
    # computed and then dropped on the floor at the return.
    try:
        content["_publish"] = publish_result or {}
        content["published_platforms"] = list(
            (publish_result or {}).get("published_platforms") or [])
    except Exception as e:                      # never let telemetry break a run
        logger.debug("[scheduler] could not attach publish result: %s", e)

    return content


def _record_quality_telemetry(content: dict, pub: dict, elapsed: float,
                              failed: list, emergency: bool) -> None:
    """Per-run quality metrics (scores, failure rates, latencies) for trending."""
    from content_generator.analytics.telemetry import record_quality

    pieces = [p for p in (content.get("reels") or []) if isinstance(p, dict) and p]
    for key in ("carousel", "instagram_post", "linkedin_post", "blog_post",
                "yt_short", "stories", "growth_reel"):
        p = content.get(key)
        if isinstance(p, dict) and p:
            pieces.append(p)

    scores, confs = [], []
    for p in pieces:
        sc = (p.get("editorial_score") or {}).get("overall")
        if sc is not None:
            scores.append(sc)
        conf = (p.get("audio") or {}).get("confidence")
        if conf is not None:
            confs.append(conf)

    valid, rejects = 0, 0
    try:
        from content_generator.core.editorial_engine import get_valid_assets, get_current_pass_score
        valid = len(get_valid_assets(content))
        threshold = get_current_pass_score()
        rejects = sum(1 for s in scores if float(s) < threshold)
    except Exception as e:
        logger.debug("[telemetry] valid-asset count unavailable: %s", e)

    providers = {}
    try:
        from content_generator.providers.llm_router import get_usage_log
        providers = get_usage_log() or {}
    except Exception as e:
        logger.debug("[telemetry] provider usage unavailable: %s", e)

    publish_ms = sum(int(r.get("duration_ms", 0)) for r in (pub or {}).values()
                     if isinstance(r, dict))

    record_quality(
        day_number=content.get("day_number"),
        generation_ms=max(0, int(elapsed * 1000) - publish_ms),
        publish_ms=publish_ms,
        editorial_scores=scores, confidences=confs,
        assets_generated=len(pieces), assets_valid=valid,
        editorial_rejections=rejects, retries=len(failed or []),
        providers_used=providers, emergency=emergency,
    )


def _log_daily_summary(content: dict, publish_result: dict, elapsed: float, failed: list) -> None:
    """One compact block summarizing the run: providers, publishing, learning."""
    pub = publish_result or {}
    summary = pub.get("summary", "n/a")
    emergency = bool(content.get("_emergency")) or content.get("day_number") == 0 and "emergency" in str(content).lower()

    try:
        _record_quality_telemetry(content, pub, elapsed, failed, emergency)
    except Exception as e:
        logger.debug("[telemetry] quality record skipped: %s", e)

    # Provider usage from the usage log if present
    prov = ""
    try:
        from content_generator.providers.llm_router import get_usage_log
        used = get_usage_log() or {}
        if used:
            prov = ", ".join(f"{k}:{v}" for k, v in list(used.items())[:6])
    except Exception as _e:
        logger.debug("[daily] optional step failed: %s", _e)

    lines = [
        "================= DAILY SUMMARY =================",
        f"Day {content.get('day_number', '?')} | {elapsed:.0f}s"
        + (" | ** EMERGENCY MODE **" if emergency else ""),
        f"Publishing: {summary}",
    ]
    if prov:
        lines.append(f"LLM providers used: {prov}")
    if failed:
        lines.append(f"Steps retried/failed: {', '.join(h['label'] for h in failed)}")
    try:
        from content_generator.core.learning_engine import analyze
        n = analyze().get("count", 0)
        lines.append(f"Learning: {n} posts with performance data so far")
    except Exception as e:
        logger.debug("[summary] learning count unavailable: %s", e)
    # Close the post-publish loop: measured losers become retired hook
    # templates for tomorrow. Insufficient evidence retires nothing.
    try:
        from content_generator.core.hook_retirement import retire_from_learning
        retired = retire_from_learning()
        if retired.get("added_hooks") or retired.get("added_strategies"):
            lines.append(
                "Learning retirement: %d hook(s), %d strategie(s) retired"
                % (len(retired["added_hooks"]), len(retired["added_strategies"]))
            )
    except Exception as e:
        logger.warning("[summary] hook retirement update failed: %s", e)
    try:
        from content_generator.analytics.telemetry import format_report
        lines.append(format_report(7))
    except Exception as e:
        logger.debug("[summary] ops report unavailable: %s", e)
    lines.append("================================================")
    logger.info("\n".join(lines))

    # Engine self-audit — assurance layer that makes regressions visible
    # immediately after any future change.
    try:
        from content_generator.analytics.self_audit import run_self_audit
        run_self_audit(content, pub)
    except Exception as e:
        logger.debug("[summary] self-audit unavailable: %s", e)
    return
    logger.info("\n".join(lines))


# ── Step implementations ──────────────────────────────────────────────────────

def _do_research(day_number: int | None = None) -> dict:
    from content_generator.agents.research import run_research
    return run_research(day_number=day_number)


def _max_regen() -> int:
    """Extra rewrites after the first draft. A 7.9 used to stop after one try."""
    try:
        return max(0, int(os.getenv("QUALITY_MAX_REGEN", "3")))
    except ValueError:
        return 3


def _validate_piece_copy(label: str, piece: dict) -> tuple[bool, list[str]]:
    from content_generator.core.brand_validator import validate_asset
    return validate_asset(label, piece)


def _inject_brand_into_piece(label: str, piece: dict) -> dict:
    """
    Ensure brand name and website appear in every text field.
    Appends a natural CTA line only when missing — never duplicates.
    """
    from content_generator.core.utm import site_link, tag_store_links
    TEXT_FIELDS = {
        "reel_1":         ["caption", "cta"],
        "carousel":       ["caption", "cta"],
        "instagram_post": ["caption", "cta"],
        "linkedin_post":  ["cta"],
        "blog_post":      ["conclusion"],
        "yt_short":       ["cta", "description", "tagline"],
        "growth_reel_fb": ["caption", "cta"],
        "evening_yt_short": ["description", "cta"],
    }
    fields = TEXT_FIELDS.get(label, [])
    for field in fields:
        val = piece.get(field)
        if not isinstance(val, str) or not val.strip():
            continue
        low = val.lower()
        needs_brand   = "purity beans" not in low
        needs_website = "p3online.in" not in low
        # Rotate the appended brand line so captions aren't a chicory sermon
        # every day (one-note-messaging fix). Deterministic by piece text.
        feat = str(piece.get("featured_product") or piece.get("product") or "")
        line = _brand_tagline(val, feat)
        # One of the rotated pure taglines does not name the brand, so the injected
        # line could still fail "Missing brand mention" (growth_reel_fb / evening_yt_short).
        if "purity beans" not in line.lower():
            line = "Purity Beans — " + line
        if needs_brand and needs_website:
            piece[field] = val.rstrip() + f" {line} Shop: {site_link(label)}"
        elif needs_brand:
            piece[field] = val.rstrip() + " — Purity Beans"
        elif needs_website:
            piece[field] = val.rstrip() + f" Shop: {site_link(label)}"

    # CTA field is mandatory on brand-track assets — create it if the LLM skipped it
    if label in ("reel_1", "carousel", "instagram_post") and not str(piece.get("cta", "")).strip():
        feat = str(piece.get("featured_product") or piece.get("product") or "")
        piece["cta"] = f"{_brand_tagline(str(piece), feat)} Shop Purity Beans: {site_link(label)}"

    # Carousel: the schema requires the FINAL SLIDE to carry brand + website.
    # Injection previously only touched caption/cta, so any carousel whose last
    # slide omitted the link was rejected outright (a silent daily loss).
    if label == "reel_1":
        caption_and_cta = f"{piece.get('caption', '')} {piece.get('cta', '')}"
        try:
            from content_generator.core.brand_validator import validate_brand_facts
            if not validate_brand_facts(caption_and_cta):
                feat = str(piece.get("featured_product") or "").lower()
                if "ultra" in feat:
                    line = "Purity Beans — Ultra Blend is 80% Arabica."
                else:
                    line = "Bold, Purista, Purica, and Prima are pure coffee."
                if piece.get("caption"):
                    piece["caption"] = piece["caption"].rstrip() + f" {line}"
                else:
                    piece["cta"] = (str(piece.get("cta") or "").rstrip() + f" {line}").strip()
        except Exception:
            pass

    if label == "yt_short":
        scenes = piece.get("scenes")
        spoken_all = " ".join([str(s.get("spoken") or "") + " " + str(s.get("on_screen") or "")
                              for s in (scenes or []) if isinstance(s, dict)])
        full_text = " ".join([str(piece.get(k) or "") for k in ("tagline", "product", "cta", "description")] + [spoken_all]).lower()
        if "purity beans" not in full_text:
            if isinstance(scenes, list) and scenes and isinstance(scenes[-1], dict):
                last = scenes[-1]
                if last.get("spoken"):
                    last["spoken"] = str(last["spoken"]).rstrip() + " — Purity Beans."
                elif last.get("on_screen"):
                    last["on_screen"] = str(last["on_screen"]).rstrip() + " | Purity Beans"
            elif piece.get("tagline"):
                piece["tagline"] = str(piece["tagline"]).rstrip() + " — Purity Beans"
            elif piece.get("cta"):
                piece["cta"] = str(piece["cta"]).rstrip() + " — Purity Beans"

    if label == "carousel":
        slides = piece.get("slides")
        if isinstance(slides, list) and slides and isinstance(slides[-1], dict):
            last = slides[-1]
            body = str(last.get("body") or "")
            low  = body.lower()
            if "purity beans" not in low:
                body = (body.rstrip() + " Purity Beans.").strip()
            if "p3online.in" not in body.lower():
                body = (body.rstrip() + f" Shop: {site_link(label)}").strip()
            last["body"] = body
    # Any store link already in the copy (model-written or older template)
    # gets its UTM tags here, before the product-truth gate sees it. This
    # walks every nested field: on 15 Nov a model-written link inside a
    # YouTube Short scene/script list was never tagged, so the Short failed
    # "published links require utm_*" on all 9 ladder attempts.
    _tag_links_everywhere(piece, label)
    if label == "stories":
        _ensure_story_brand_fact(piece)
    return piece


def _tag_links_everywhere(node, label: str, _depth: int = 0):
    """Tag every p3online.in link in any nested string of a piece, in place."""
    from content_generator.core.utm import tag_store_links
    if _depth > 6:
        return node
    if isinstance(node, dict):
        for key, val in list(node.items()):
            if isinstance(val, str):
                node[key] = tag_store_links(val, label)
            elif isinstance(val, (dict, list)):
                _tag_links_everywhere(val, label, _depth + 1)
    elif isinstance(node, list):
        for i, val in enumerate(node):
            if isinstance(val, str):
                node[i] = tag_store_links(val, label)
            elif isinstance(val, (dict, list)):
                _tag_links_everywhere(val, label, _depth + 1)
    return node


# One true, product-matched brand fact per featured jar. Ultra Blend is the
# 80/20 chicory blend and is never called pure.
_STORY_FACTS = (
    ("ultra", "Ultra Blend: 80% Arabica, 20% chicory."),
    ("purista", "Purista is pure Robusta."),
    ("purica", "Purica is pure Arabica."),
    ("prima", "Prima is pure Arabica."),
    ("bold", "Bold is pure coffee."),
)
_STORY_TEXT_KEYS = ("headline", "hook", "chosen_hook", "sub", "subtext", "poll", "caption")


def _ensure_story_brand_fact(piece: dict) -> dict:
    """A Story frame is one short line and often drops the brand fact.

    The brand validator still requires one, so 15 Nov's Story failed
    "Missing required brand facts" on all 9 attempts. Add a single fact that
    matches the featured jar to the sub line, only when no fact is present.
    """
    from content_generator.core.brand_validator import validate_brand_facts
    if not isinstance(piece, dict):
        return piece
    text = " ".join(str(piece.get(k) or "") for k in _STORY_TEXT_KEYS)
    if validate_brand_facts(text):
        return piece
    featured = str(piece.get("featured_product") or piece.get("product") or "").lower()
    scope = featured or text.lower()
    fact = next((f for key, f in _STORY_FACTS if key in scope),
                "Bold, Purista, Purica and Prima are pure coffee.")
    field = "sub" if "sub" in piece or "subtext" not in piece else "subtext"
    current = str(piece.get(field) or "").strip()
    piece[field] = f"{current} {fact}".strip() if current else fact
    return piece


# Rotating brand taglines — not every one mentions chicory (one-note fix).
# Every tagline MUST contain a required brand fact (see BRAND_FACT_ALIASES) —
# the tagline is the safety net when the LLM caption omits one, and a tagline
# without a fact fails brand validation and gets the whole asset rejected.
# Framing still varies, and only 2 of 6 mention chicory (no daily sermon).
_BRAND_TAGLINES = (
    "Bold, Purista, Purica, and Prima are pure coffee.",
    "Purity Beans — Ultra Blend is 80% Arabica.",
    "Purity Beans — pure Arabica in Purica and Prima.",
    "Try Purity Beans — zero chicory on the pure coffee jars.",
    "Purity Beans — Purista is pure Robusta. Bold is pure coffee.",
    "Purity Beans — read the label: 80% Arabica in Ultra Blend.",
)

def _brand_tagline(seed_text: str, featured_product: str = "") -> str:
    feat = (featured_product or "").lower()
    if "ultra" in feat:
        ultra_taglines = (
            "Purity Beans — Ultra Blend is 80% Arabica.",
            "Purity Beans — read the label: 80% Arabica in Ultra Blend.",
        )
        return ultra_taglines[hash(seed_text) % len(ultra_taglines)]
    pure_taglines = (
        "Bold, Purista, Purica, and Prima are pure coffee.",
        "Purity Beans — pure Arabica in Purica and Prima.",
        "Purity Beans — Purista is pure Robusta. Bold is pure coffee.",
    )
    return pure_taglines[hash(seed_text) % len(pure_taglines)]


_UNSUPPORTED_STATS = [
    "9 out of 10", "70% of indians", "only 35%", "rs 4,000 crore",
    "studies show", "research shows", "proven by", "clinically",
    "survey says", "according to studies",
]

# Numeric claims we are ALLOWED to make (our own verifiable product facts).
# Everything else numeric about coffee/chicory/the market is unsupported.
_ALLOWED_NUMERIC = re.compile(
    r"\b100\s*%\s*(pure\s+)?coffee|\b100\s*percent\s+coffee|zero\s+chicory|"
    r"\b0\s*%\s*chicory|\b100\s*%\s*pure|"
    r"\b100\s*(?:%|percent)\s*(?:pure\s+)?(?:arabica|robusta)|"
    r"\b80\s*(?:%|percent)\s*(?:coffee|arabica)|"
    r"\brs\.?\s*\d+\s*(/-)?\s*(per\s+cup|a\s+cup)?",
    re.I,
)
_PERCENT_TOKEN = re.compile(r"\b\d+\s*(?:%|percent\b)", re.I)
_ALLOWED_PERCENT_SPAN = re.compile(
    r"^(?:100\s*(?:%|percent)\s*(?:pure\s+)?(?:coffee|arabica|robusta)"
    r"|100\s*%\s*pure"
    r"|0\s*(?:%|percent)\s*chicory"
    r"|80\s*(?:%|percent)\s*(?:coffee|arabica)"
    r"|20\s*(?:%|percent)\s*chicory)\b",
    re.I,
)
_THIRTY_CHICORY = re.compile(r"^20\s*(?:%|percent)\s*chicory\b", re.I)  # Ultra Blend's chicory share


def _percent_claims_allowed(sentence: str) -> bool:
    """Every percentage in the sentence has to be one of our jar facts."""
    matches = list(_PERCENT_TOKEN.finditer(sentence))
    if not matches:
        return False
    for match in matches:
        span = sentence[match.start(): match.end() + 40]
        if not _ALLOWED_PERCENT_SPAN.match(span):
            return False
        # 20% chicory is a fact about Ultra Blend only. The same number
        # attached to another jar, or to no jar, is not a verified fact.
        if _THIRTY_CHICORY.match(span) and not re.search(r"ultra[\s-]?blend", sentence, re.I):
            return False
    return True


# Any other numeric/statistical claim pattern — fabricated unless whitelisted.
# Quantities spelled as words. "40%" was caught; "50 percent" and "fifty
# percent" were not — the pattern required the % symbol, so the exact claim
# class that reached a live post ("40% CHICORY FILLER") still had two open doors.
_WORD_QTY = (r"half|third|quarter|ten|fifteen|twenty|thirty|forty|fifty|"
             r"sixty|seventy|eighty|ninety|hundred")

_STAT_PATTERNS = re.compile(
    r"\d+\s*%|"                                        # 40%, 40 %
    r"\b\d+\s*(?:per\s?cent|percent)\b|"               # 50 percent
    rf"\b(?:{_WORD_QTY})\s*(?:per\s?cent|percent)\b|"  # fifty percent
    rf"\b(?:up\s+to|nearly|almost|about|around|over|more\s+than|as\s+much\s+as)"
    rf"\s+(?:{_WORD_QTY})\b|"                          # nearly half, up to fifty
    r"\b\d+\s*(out of|in)\s*\d+\b|"                    # 9 out of 10
    r"\b\d+\s*(x|times)\s+(more|less|better|stronger)\b|"
    r"\b(most|majority of|\d+)\s+(people|indians|brands|coffees)\s+(don'?t know|are|have|contain)\b",
    re.I,
)


def sentence_has_unsupported_statistic(sentence: str) -> bool:
    """True when a numeric claim is not a verified jar, price, or zero-chicory fact.

    One allowed percentage used to whitelist the rest of the sentence, so
    "pure coffee and 40% chicory" survived. Each percentage is checked.
    """
    if not sentence or not _STAT_PATTERNS.search(sentence):
        return False
    if _PERCENT_TOKEN.search(sentence):
        return not _percent_claims_allowed(sentence)
    return not bool(_ALLOWED_NUMERIC.search(sentence))

# Assertions about what is inside SOMEONE ELSE'S product.
#
# Purity Beans can state what is in its own jar — that is verifiable from its
# own label. It cannot state what a competitor puts in theirs without a
# citation, and the LLM has no such citation. This is the claim class that
# published as "40% CHICORY FILLER": a specific, unverifiable, defamatory-risk
# assertion about other manufacturers. A food brand carries real regulatory
# exposure for these, so they are stripped whether or not they carry a number.
_COMPETITOR_SUBJECT = re.compile(
    r"\b(?:other|most|many|some|popular|big|leading|major|top|cheap|"
    r"supermarket|store[-\s]?bought)\s+"
    r"(?:brands?|companies|coffees?|manufacturers?|blends?)\b"
    r"|\bcompetitors?\b|\brival\s+brands?\b",
    re.I,
)
_COMPOSITION_VERB = re.compile(
    r"\b(add|adds|adding|use|uses|using|contain|contains|containing|cut|cuts|"
    r"cutting|mix|mixes|mixing|blend|blends|dilute|dilutes|fill|fills|"
    r"pack|packs|load|loads|hide|hides|sneak|sneaks)\b", re.I,
)


# Promotional offers the engine must never invent. A live post promised
# "Try your first cup free" — no such campaign exists, which is a false offer
# to customers. Offers may only come from a real campaign, never from the LLM.
_INVENTED_OFFER = re.compile(
    r"\b(first\s+cup\s+free|free\s+(cup|sample|trial|shipping|delivery)|"
    r"\d+\s*%\s*off|flat\s+\d+\s*off|buy\s*\d+\s*get\s*\d+|"
    r"limited[- ]time\s+offer|discount\s+code|coupon)\b",
    re.I,
)


def _strip_invented_offers(text: str) -> str:
    """Remove promotional promises the brand has not actually authorised."""
    if not text:
        return text
    kept = []
    for sentence in re.split(r'(?<=[.!?])\s+', text):
        if _INVENTED_OFFER.search(sentence):
            logger.warning("[brand] stripped invented offer: %r", sentence[:90])
            continue
        kept.append(sentence)
    return " ".join(kept).strip()


def _strip_unsupported_stats(text: str) -> str:
    """
    Remove fabricated statistics.

    Previously this only matched a hardcoded phrase list, so a novel invented
    stat ("40% chicory filler") passed straight through to a live post — a
    false claim about competitor products, which is both a policy violation
    and a real regulatory risk for a food brand. Now any numeric/statistical
    claim is stripped unless it is one of our own verifiable facts
    (pure coffee, zero chicory, price per cup).
    """
    if not text:
        return text

    # 1. legacy exact phrases
    low = text.lower()
    for stat in _UNSUPPORTED_STATS:
        if stat in low:
            text = re.sub(r'[^.!?]*' + re.escape(stat) + r'[^.!?]*[.!?]',
                          '', text, flags=re.IGNORECASE).strip()

    # 2. pattern-based: drop any sentence carrying a non-whitelisted number claim
    kept = []
    for sentence in re.split(r'(?<=[.!?])\s+', text):
        if sentence_has_unsupported_statistic(sentence):
            logger.warning("[brand] stripped unsupported statistic: %r", sentence[:90])
            continue
        # 3. any claim about what a COMPETITOR puts in their product, with or
        #    without a number. "Competitors cut their blends with chicory" is
        #    unverifiable and carries the same regulatory risk as "40% chicory".
        if _COMPETITOR_SUBJECT.search(sentence) and _COMPOSITION_VERB.search(sentence):
            logger.warning("[brand] stripped unverifiable competitor claim: %r",
                           sentence[:90])
            continue
        kept.append(sentence)
    return " ".join(kept).strip()


_DEFAULT_HASHTAGS = (
    "#PurityBeans #PureCoffee #InstantCoffee #CoffeeLover "
    "#IndianCoffee #CoffeeIndia #MadeInIndia #PremiumCoffee #GlassJar "
    "#GourmetCoffee #CoffeeCommunity #CoffeeAddict #CoffeeGram #CoffeeCulture "
    "#SupportIndianBrands #IndianBrands #PurityBeansCoffee #BrewPure #PureCoffeeExperience "
    "#MorningCoffee #CoffeeTime #CoffeeDaily #CoffeeLife #CoffeeLove"
)

_DEFAULT_COMMENT = "Comment the first word you see on the jar label."
_DEFAULT_SAVE    = "Save this before your next grocery run — real coffee matters."
_DEFAULT_SHARE   = "Share with someone who starts every morning with coffee."


def _ensure_engagement_fields(piece: dict) -> None:
    """
    Auto-fill mandatory engagement fields.

    Fields must not just EXIST — the schema enforces min_length=10, so a short
    LLM answer like "Share it" (8 chars) fails validation and sinks the whole
    asset. Anything present-but-too-short is replaced with the default.
    Structural gaps (audio plan, loop, caption, score subscores, hook aliases)
    are filled by the same helper the publish gate uses.
    """
    from content_generator.core.piece_integrity import ensure_structural_fields
    ensure_structural_fields(piece, str(piece.get("id") or piece.get("type") or ""))


def _ensure_captions(content: dict) -> None:
    """
    Auto-fill missing caption fields before validation.
    Reel: derive from last frame spoken text.
    Carousel: derive from title + CTA.
    """
    from content_generator.core.piece_integrity import ensure_structural_fields
    reels = content.get("reels") or []
    for i, reel in enumerate(reels):
        if isinstance(reel, dict) and reel:
            ensure_structural_fields(reel, f"reel_{i + 1}")
    for key in ("carousel", "instagram_post", "growth_reel"):
        piece = content.get(key)
        if isinstance(piece, dict) and piece:
            ensure_structural_fields(piece, key)


def _inject_jar_creative_into_reels(content: dict, day: int) -> None:
    """
    For every reel that does not already have ai_image_hook_prompt / ai_video_motion_prompt,
    generate them using the actual jar images via jar_composer.
    This ensures every reel output has paste-ready Nano Banana Pro + Seedance prompts.
    """
    try:
        from content_generator.creative.jar_composer import build_reel_hook_prompt, get_jar_paths_for_content
    except Exception:
        return

    reels = content.get("reels") or []
    for i, reel in enumerate(reels):
        if not isinstance(reel, dict):
            continue
        # Only inject if the LLM did not already produce these fields
        if reel.get("ai_image_hook_prompt") and reel.get("ai_video_motion_prompt"):
            continue
        try:
            product = str(reel.get("product") or "")
            text = "\n".join(
                str(reel.get(key) or "")
                for key in ("product", "caption", "hook_text", "hook", "hook_spoken")
            )
            hook_package = build_reel_hook_prompt(
                day=day + i,
                product=product or None,
                text=text,
                style_for=str(content.get("featured_product") or ""),
            )
            reel["ai_image_hook_prompt"]    = hook_package["image_prompt"]
            reel["ai_video_motion_prompt"]  = hook_package["motion_prompt"]
            reel["reference_jar_paths"]     = hook_package["reference_jar_paths"]
            reel["hook_visual_concept"]     = hook_package["concept"]
            reel.setdefault("hook_text_overlay", hook_package["hook_text"])
            if hook_package.get("reel_inspiration"):
                reel["reel_inspiration"] = hook_package["reel_inspiration"]
            logger.info("[creative] Jar hook prompts injected into reel_%d", i + 1)
        except Exception as e:
            logger.warning("[creative] Could not inject jar hook into reel_%d: %s", i + 1, e)


# The LLM sometimes echoes the prompt's scaffolding into the copy itself
# ("Slide 1: ...", "**Frame 2**", "Hook:"). Rendered into an image it looks like
# a leaked template. Strip these labels from anything that becomes on-screen text.
#
# The patterns live in real_jar_composer because that module is the last gate
# before pixels. Importing them here (rather than re-declaring) means the copy
# path and the render path can never drift out of sync — which is exactly how
# "SLIDE 1:" reached a live post while a fix was in the tree.
from content_generator.creative.real_jar_composer import (   # noqa: E402
    _SCAFFOLD_LOOSE, _SCAFFOLD_STRICT,
)


def _clean_scaffolding(text: str) -> str:
    """
    Remove leading 'Slide 1:' / '**Frame 2**' style labels (repeatedly).
    Captions only — no glyph stripping here, emoji are wanted in captions.
    """
    if not isinstance(text, str):
        return text
    cleaned = text.strip()
    for _ in range(3):                       # handles "Slide 1: Hook: ..."
        new = _SCAFFOLD_STRICT.sub("", _SCAFFOLD_LOOSE.sub("", cleaned)).strip()
        if new == cleaned:
            break
        cleaned = new
    return cleaned


def _strip_scaffolding_everywhere(content: dict) -> None:
    """Clean every field that can end up as on-screen text or a headline."""
    def _clean_piece(piece: dict) -> None:
        if not isinstance(piece, dict):
            return
        for f in ("hook_text", "chosen_hook", "hook", "headline", "title",
                  "hook_spoken", "alt_hook", "hook_text_overlay"):
            if isinstance(piece.get(f), str):
                piece[f] = _clean_scaffolding(piece[f])
        for lst in ("frames", "script", "slides", "scenes"):
            for item in (piece.get(lst) or []):
                if isinstance(item, dict):
                    for f in ("on_screen", "heading", "headline", "spoken", "body"):
                        if isinstance(item.get(f), str):
                            item[f] = _clean_scaffolding(item[f])

    for reel in (content.get("reels") or []):
        _clean_piece(reel)
    for key in ("carousel", "instagram_post", "growth_reel", "yt_short", "stories"):
        piece = content.get(key)
        _clean_piece(piece)
        if key == "stories" and isinstance(piece, dict):
            for sub in piece.values():
                _clean_piece(sub)


def _inject_brand_into_content(content: dict, day: int = 0) -> None:
    """Run caption fill + engagement field fill + brand injection + stat scrubbing."""
    _strip_scaffolding_everywhere(content)
    _ensure_captions(content)
    _inject_jar_creative_into_reels(content, day)
    try:
        from content_generator.creative.product_reel_templates import attach_product_reels
        attach_product_reels(
            content,
            featured_product=str(content.get("featured_product") or ""),
        )
    except Exception as e:
        logger.warning("[creative] product reel template skipped: %s", e)

    # Decision layer: attach per-asset metadata (Company Memory records +
    # campaign/experiment/playbook) so every published asset carries reasoning
    try:
        from content_generator.intelligence.decision_layer import attach_asset_metadata
        attach_asset_metadata(content, day)
    except Exception as e:
        logger.debug("[creative] asset metadata skipped: %s", e)

    # Hook A/B: score all hook candidates, publish only the winner
    try:
        from content_generator.analytics.hook_selector import run_hook_ab
        run_hook_ab(content)
    except Exception as e:
        logger.warning("[creative] hook A/B skipped: %s", e)

    # Audio Director: attach a per-asset audio plan (auto-embed track + in-app
    # trending-audio recommendation for the manual posting path)
    try:
        from content_generator.creative.audio_director import get_audio_plan
        for reel in content.get("reels") or []:
            if isinstance(reel, dict) and reel:
                hook = str(reel.get("hook_text") or reel.get("caption") or "")
                reel["audio"] = get_audio_plan(hook, day)
        for key in ("carousel", "instagram_post", "facebook_post", "growth_reel", "stories", "yt_short"):
            piece = content.get(key)
            if isinstance(piece, dict) and piece:
                txt = str(piece.get("chosen_hook") or piece.get("hook") or piece.get("title") or piece.get("caption") or "")
                piece["audio"] = get_audio_plan(txt, day)
    except Exception as e:
        logger.warning("[creative] audio director skipped: %s", e)

    reels = content.get("reels") or []
    for i, label in enumerate(["reel_1"]):
        if i < len(reels) and isinstance(reels[i], dict):
            _ensure_engagement_fields(reels[i])
            _inject_brand_into_piece(label, reels[i])

    for label in ("carousel", "instagram_post", "linkedin_post", "blog_post", "yt_short"):
        piece = content.get(label)
        if isinstance(piece, dict) and piece:
            _ensure_engagement_fields(piece)
            _inject_brand_into_piece(label, piece)
            for field in ("caption", "body", "introduction", "conclusion", "hook", "script"):
                if isinstance(piece.get(field), str):
                    piece[field] = _strip_invented_offers(
                        _strip_unsupported_stats(piece[field]))

    try:
        from content_generator.campaigns.trial_diwali_push import attach
        from content_generator.core.ist_dates import asset_date
        attach(content, asset_date(content))
    except Exception as e:
        logger.warning("[creative] sales push attach skipped: %s", e)


def _schema_issues(label: str, piece: dict) -> list[str]:
    """Schema errors for this asset, or an empty list when it is valid."""
    from content_generator.core.schema_validation import (
        BlogSchema, CarouselSchema, InstagramSchema, LinkedinSchema, ReelSchema,
        YoutubeShortSchema, validate_or_fail,
    )
    schemas = {
        "reel_1": ReelSchema,
        "growth_reel": ReelSchema,
        "carousel": CarouselSchema,
        "instagram_post": InstagramSchema,
        "linkedin_post": LinkedinSchema,
        "blog_post": BlogSchema,
        "yt_short": YoutubeShortSchema,
    }
    if label == "threads_post":
        text = str(piece.get("text") or piece.get("body") or piece.get("content") or "").strip()
        if not text:
            return ["threads text is required"]
        if len(text) > 480:
            return ["threads text is over 480 characters"]
        return []
    schema = schemas.get(label)
    if schema is None:
        return []
    try:
        validate_or_fail(schema, piece)
    except Exception as e:
        text = str(e).strip().replace("\n", " ")
        return [text[:500]]
    return []


def _drop_unmeasured_score(piece: dict) -> None:
    """
    A brand-validation failure used to be stored as editorial overall 0.0.
    That is not a score. Remove it so the gate says the score is missing
    instead of reporting a number nobody measured.
    """
    score = piece.get("editorial_score")
    if not isinstance(score, dict):
        return
    feedback = str(score.get("feedback") or "")
    dims = ("shareability", "saveability", "emotion_pull", "hook_strength", "brand_clarity")
    measured = False
    for dim in dims:
        raw = score.get(dim)
        if raw in (None, ""):
            continue
        try:
            if float(raw) != 0.0 or not feedback.startswith("Brand copy validation failed"):
                measured = True
                break
        except (TypeError, ValueError):
            continue
    if feedback.startswith("Brand copy validation failed") or not measured:
        piece.pop("editorial_score", None)


def _fssai_scrub(node):
    """FSSAI: rewrite any '100%' claim in generated copy to 'pure' before gates."""
    from content_generator.core.product_truth import fssai_scrub
    return fssai_scrub(node)


# Set by run_daily: monotonic time after which _do_editorial stops starting new
# attempts (None = no deadline; 0.0 = stop immediately).
_EDITORIAL_DEADLINE: dict = {"at": None}


def _editorial_deadline_passed() -> bool:
    import time as _time
    at = _EDITORIAL_DEADLINE.get("at")
    return at is not None and _time.monotonic() >= at


# A close draft (editorial >= 8.0, viral >= 8.0) may keep its remaining close
# rounds for a short grace after the soft editorial deadline. The soft deadline
# sits 240s before the hard timeout, so the grace stays inside it. A deadline of
# 0.0 means the hard timeout already fired: no grace then.
_EDITORIAL_CLOSE_GRACE_S = min(200, max(0, int(os.getenv("EDITORIAL_CLOSE_GRACE_S", "120"))))


def _editorial_close_grace_left() -> bool:
    import time as _time
    at = _EDITORIAL_DEADLINE.get("at")
    if at is None:
        return True
    if at <= 0.0:
        return False
    return _time.monotonic() < at + _EDITORIAL_CLOSE_GRACE_S


def _put_piece(content: dict, key: str, idx, piece: dict) -> None:
    if idx is not None:
        content[key][idx] = piece
    else:
        content[key] = piece


def _materialize_missing_piece(content: dict, label: str, day_no: int, featured: str) -> dict | None:
    """Create a missing targeted asset. Gates still run on whatever comes back.

    Order: evergreen template (only where one exists), else a from-scratch
    regen, else the same platform prompt the daily pipeline uses.
    """
    from content_generator.core import fallback_ladder as ladder

    def _ready(piece: dict) -> dict:
        if featured and not piece.get("featured_product"):
            piece["featured_product"] = featured
        # Keep the new piece if the next rewrite fails. A passing score clears this.
        piece["needs_regen"] = True
        piece.setdefault("type", label)
        return piece

    evergreen = ladder.evergreen_piece(label, day_no)
    if isinstance(evergreen, dict) and evergreen:
        return _ready(evergreen)

    stub = {
        "type": label,
        "needs_regen": True,
        "featured_product": featured or content.get("featured_product"),
    }
    improved = _regenerate_piece(
        label, stub,
        "missing native asset — write a brand-new piece from scratch",
        content, from_scratch=True,
    )
    if isinstance(improved, dict) and improved:
        merged = _apply_regeneration(label, ladder.scratch_base(stub), improved)
        return _ready(merged or improved)

    built = _build_native_with_platform_prompt(label, content, day_no, featured)
    if isinstance(built, dict) and built:
        return _ready(built)
    return stub


def _build_native_with_platform_prompt(label: str, content: dict, day_no: int,
                                       featured: str) -> dict | None:
    """Same phase-1 builders generator.py uses for facebook, threads, and Shorts."""
    if label not in ("facebook_post", "threads_post", "yt_short", "growth_reel_fb", "evening_yt_short"):
        return None
    try:
        from content_generator.pipeline.generator import _optimized_pick
        from content_generator.prompts.brand import build_avoid_block
        from content_generator.prompts.growth_engine import prompt_block
        from content_generator.providers.llm_router import call as llm_call
        from content_generator.rotation import FACEBOOK_ANGLES, PRODUCTS, THREADS_ANGLES, pick

        product = str(featured or content.get("featured_product") or pick(PRODUCTS, day_no))
        avoid = build_avoid_block()
        if label == "facebook_post":
            from content_generator.prompts import facebook
            prompt = facebook.build(
                _optimized_pick(FACEBOOK_ANGLES, day_no, label="facebook_angle"), avoid, day_no)
            tokens = 800
        elif label == "threads_post":
            from content_generator.prompts import threads
            prompt = threads.build(
                _optimized_pick(THREADS_ANGLES, day_no, label="threads_angle"), avoid, day_no)
            tokens = 600
        elif label == "growth_reel_fb":
            from content_generator.prompts.evening_growth_reels import build_facebook_evening_growth
            prompt = build_facebook_evening_growth(day_no, product, avoid)
            tokens = 1500
        elif label == "evening_yt_short":
            from content_generator.prompts.evening_growth_reels import build_youtube_evening_growth
            prompt = build_youtube_evening_growth(day_no, product, avoid)
            tokens = 1500
        else:
            from content_generator.prompts import yt_short
            prompt = yt_short.build(product, day_no)
            tokens = 1500
        from content_generator.prompts.piece_craft import dedupe_paragraphs
        result = llm_call(dedupe_paragraphs(prompt + "\n\n" + prompt_block(label, product, day_no)), label, tokens)
        return result if isinstance(result, dict) and result else None
    except Exception as e:
        logger.warning("[editorial] native builder failed for %s: %s", label, e)
        return None


def _do_editorial(content: dict, only: set | None = None) -> None:
    import time as _time
    """
    Review each content piece. Regenerates up to QUALITY_MAX_REGEN times.
    Skips LLM review entirely if all providers are exhausted (circuit open).

    Structural and brand failures are retried. They are not written down as
    an editorial score of 0. A scoring parse failure is retried inside
    review_content and then surfaced on the piece.
    """
    _fssai_scrub(content)
    from content_generator.agents.editorial import EditorialScoreError, review_content
    from content_generator.core.editorial_engine import normalize_editorial_result, get_current_pass_score
    from content_generator.core.piece_integrity import ensure_structural_fields
    from content_generator.core.product_truth import omit_per_cup_for_non_ultra
    from content_generator.providers import llm_router

    providers_ok = llm_router.any_provider_available()
    if not providers_ok:
        logger.warning("[editorial] All providers exhausted — skipping LLM review, accepting content as-is")
        from content_generator.core.blog_flags import blog_enabled as _blog_on
        blog = content.get("blog_post")
        if _blog_on() and isinstance(blog, dict) and blog:
            reason = str(blog.get("hold_reason") or "").strip() or (
                "editorial review skipped because every AI provider was unavailable"
            )
            blog["hold_reason"] = reason
            blog["held"] = True
            logger.error("[blog] HELD blog_post: %s", reason)
        return

    from content_generator.core.product_truth import featured_product_name
    featured = featured_product_name(content)
    if featured and not content.get("featured_product"):
        content["featured_product"] = featured

    from content_generator.core.blog_flags import blog_enabled
    review_targets = [
        ("reel_1",         "reels",         0),
        ("growth_reel",    "growth_reel",    None),
        # Score the evening Short before Stories so a passing Short is not
        # left unscored after the global editorial deadline.
        ("evening_yt_short", "evening_yt_short", None),
        # Stories used to be scored last and often hit the editorial time
        # budget (editorial_below_8 / unscored). Score them immediately after
        # the day's reels so a passing Story is not dropped for the clock.
        ("stories",        "stories",        "story_1"),
        ("carousel",       "carousel",      None),
        ("instagram_post", "instagram_post", None),
        ("linkedin_post",  "linkedin_post",  None),
        ("facebook_post",  "facebook_post",  None),
        ("threads_post",   "threads_post",   None),
        ("yt_short",       "yt_short",       None),
        ("growth_reel_fb", "growth_reel_fb", None),
    ]
    # Blog regen only when explicitly enabled; Blogs bot owns Shopify blog.
    if blog_enabled():
        review_targets.insert(-2, ("blog_post", "blog_post", None))

    threshold = get_current_pass_score()
    from content_generator.core import fallback_ladder as ladder
    # Fallback ladder: generous retries rotating feedback -> alt angle ->
    # evergreen format, capped (QUALITY_LADDER_MAX, hard ceiling 12). Gate unchanged.
    attempts_allowed = max(_max_regen(), ladder.max_attempts()) + 1
    day_no = int(content.get("day_number") or 0)
    ladder_log = content.setdefault("fallback_ladder", {})

    for label, key, idx in review_targets:
        if only is not None and label not in only:
            continue
        if isinstance(idx, str):
            holder = content.get(key)
            piece = (holder.get(idx) if isinstance(holder, dict) else None) or {}
        elif idx is not None:
            pieces = content.get(key) or []
            piece  = pieces[idx] if isinstance(pieces, list) and len(pieces) > idx else {}
        else:
            piece  = content.get(key) or {}

        if not isinstance(piece, dict) or not piece:
            # A full pass still skips holes. Targeted regen (retry `only`) must
            # create the native asset — otherwise facebook/threads/yt stay missing
            # forever and the 8.0 gate never gets a piece to score.
            if only is None or label not in only or label == "blog_post":
                continue
            logger.warning("[editorial] %s missing — building a new piece for targeted regen", label)
            piece = _materialize_missing_piece(content, label, day_no, featured or "")
            if not isinstance(piece, dict) or not piece:
                continue
            if isinstance(idx, str):
                holder = content.get(key)
                if not isinstance(holder, dict):
                    holder = {}
                    content[key] = holder
                holder[idx] = piece
            elif idx is not None:
                slot = content.get(key)
                if not isinstance(slot, list):
                    slot = []
                    content[key] = slot
                while len(slot) <= idx:
                    slot.append({})
                slot[idx] = piece
            else:
                content[key] = piece
        if featured:
            # The publish gate judges process claims against the day's jar.
            # A piece-level SKU (Purica on a Bold day) used to pass here and
            # then fail prepublish forever.
            piece["featured_product"] = featured

        viral_score_misses = 0
        last_judge: dict = {}  # the viral judge's critique of the last rejected draft
        from content_generator.core import first_pass as _first_pass
        # A draft that already cleared every gate at the first pass, copy unchanged.
        first_pass_clear = _first_pass.cleared_unchanged(piece)
        _piece_budget = max(45, int(os.getenv("EDITORIAL_PIECE_TIMEOUT_S", "180")))
        _piece_deadline = _time.monotonic() + _piece_budget
        from content_generator.core.best_draft import BestDraft, held_summary
        best = BestDraft()
        close_extensions = 0

        for attempt in range(attempts_allowed):
            out_of_time = _editorial_deadline_passed() or _time.monotonic() >= _piece_deadline
            if out_of_time and best.close_rounds_left():
                # A close 8.x/8.x draft keeps up to 5 scored rounds on the
                # time-budget path too (gates unchanged; it still needs 9.0).
                if _time.monotonic() >= _piece_deadline and close_extensions < 2:
                    close_extensions += 1
                    _piece_deadline = _time.monotonic() + _piece_budget
                    logger.info("[editorial] %s close draft (%s) — extending its time budget for "
                                "close round %d/%d", label, held_summary(best.piece),
                                best.close_attempts + 1, 5)
                out_of_time = (
                    (_editorial_deadline_passed() and not _editorial_close_grace_left())
                    or _time.monotonic() >= _piece_deadline
                )
            if out_of_time:
                from content_generator.core.publish_bar import clears_quality_bar
                restored = False
                if best.better_than(piece):
                    # Hold the best measured draft with its true scores, not
                    # whatever the last rewrite left behind.
                    piece = best.restore()
                    _put_piece(content, key, idx, piece)
                    restored = True
                    logger.warning("[editorial] time budget reached — %s restored best draft from "
                                   "attempt %d (%s)", label, (best.attempt or 0) + 1,
                                   held_summary(piece))
                if clears_quality_bar(piece):
                    # Already measured at 8.0 editorial and 9.0 viral (or, with
                    # the viral advisory flag on, 8.0 editorial and every other
                    # gate). Do not stamp a time-budget hold that would leave a
                    # passing Short (or any other piece) unapproved.
                    piece.pop("editorial_error", None)
                    if not piece.get("gate_rejection"):
                        from content_generator.core import viral_advisory
                        viral_advisory.record_miss(label, piece, day_no)
                    logger.info(
                        "[editorial] time budget reached — %s already clears the 8.0/9.0 bar; keeping it",
                        label,
                    )
                    break
                if restored or best.rank is not None:
                    piece["editorial_error"] = (
                        "editorial time budget reached before this piece passed — best draft kept ("
                        + held_summary(piece) + ")"
                    )
                else:
                    piece.setdefault("editorial_error", "editorial time budget reached before this piece passed")
                logger.warning("[editorial] time budget reached — %s left unapproved (held for retry)", label)
                break
            _drop_unmeasured_score(piece)
            ensure_structural_fields(piece, label)
            # A from-scratch rewrite often returns only the new hook. Put the
            # brand line back before the brand gate, or the attempt is spent
            # on "Missing brand mention" and never re-scored.
            _inject_brand_into_piece(label, piece)
            omit_per_cup_for_non_ultra(piece, featured)
            from content_generator.core.process_match import align_process_piece
            from content_generator.core.product_truth import piece_copy_text
            before_copy = piece_copy_text(piece)
            align_process_piece(piece, featured)
            if piece_copy_text(piece) != before_copy:
                # The measured score belonged to the non-compliant draft.
                piece.pop("editorial_score", None)
                piece.pop("viral_potential", None)
                first_pass_clear = False
            if label == "threads_post":
                # Fill an empty hook from the first line and cap leftover
                # hashtags before the piece is judged unscoreable.
                from content_generator.publisher.threads_format import sanitize_threads
                from content_generator.core.ist_dates import today_ist
                piece.update(sanitize_threads(piece, date=today_ist().isoformat()))
            if label == "yt_short":
                # Fill missing scene fields from copy already on the scene, or
                # ask the model to repair only those fields, before this
                # attempt is counted as a schema failure.
                from content_generator.core.yt_short_repair import repair_yt_short
                repair_yt_short(piece)
            schema_issues = _schema_issues(label, piece)
            is_copy_ok, copy_issues = _validate_piece_copy(label, piece)
            feedback = ""
            if (attempt == 0 and first_pass_clear and not schema_issues and is_copy_ok
                    and _first_pass.keep_cleared(piece, featured)):
                if not _growth_gate_reason(content, label, piece):
                    # Do not re-roll the scorers on a draft that already cleared
                    # 8.0/9.0 and every gate; truth checks were re-run above.
                    piece.pop("editorial_error", None)
                    piece.pop("needs_regen", None)
                    best.offer(piece, attempt)
                    logger.info("[editorial] %s kept — cleared every gate at the first pass (%s)",
                                label, held_summary(piece))
                    break
                piece.pop("editorial_score", None)
                piece.pop("viral_potential", None)

            if schema_issues or not is_copy_ok:
                parts = []
                if schema_issues:
                    parts.append("schema: " + "; ".join(schema_issues))
                if not is_copy_ok:
                    parts.append(f"brand: {copy_issues}")
                feedback = " | ".join(parts)
                piece["editorial_error"] = feedback
                logger.warning(
                    "[editorial] %s not scoreable | %s | attempt %d/%d",
                    label, feedback, attempt + 1, attempts_allowed,
                )
            else:
                try:
                    review = normalize_editorial_result(review_content(piece, label=label))
                except EditorialScoreError as e:
                    piece["editorial_error"] = f"scoring_failed: {e}"
                    logger.error("[editorial] %s %s", label, piece["editorial_error"])
                    if attempt + 1 < attempts_allowed:
                        continue
                    break
                piece.pop("editorial_error", None)
                piece["editorial_score"] = review
                score = float(review.get("overall"))
                verdict = review.get("verdict", "")
                if verdict == "PASS":
                    from content_generator.core import viral_gate
                    if viral_gate.enabled():
                        vg = viral_gate.evaluate(label, piece)
                        piece["viral_potential"] = vg
                        if vg.get("overall") is None:
                            # The judge did not return a score. Keep this draft
                            # and score it again. A missing score is not a 7.
                            feedback = str(vg.get("error") or "viral scoring failed")
                            piece["editorial_error"] = feedback
                            viral_score_misses += 1
                            logger.warning(
                                "[viral] %s scoring failed (%s) — draft kept | attempt %d/%d",
                                label, feedback, attempt + 1, attempts_allowed,
                            )
                            if viral_score_misses <= 2 and attempt + 1 < attempts_allowed:
                                _remember_obstacle(label, feedback, "generation", gate="provider")
                                continue
                            verdict = "VIRAL_REJECT"
                        elif not vg.get("passed"):
                            verdict = "VIRAL_REJECT"
                            feedback = viral_gate.feedback_for(label, vg, attempt)
                            logger.warning("[viral] %s REJECT — viral %s < %.1f | attempt %d/%d",
                                           label, vg.get("overall"), viral_gate.PASS_MARK, attempt + 1, attempts_allowed)
                        else:
                            viral_score_misses = 0
                            logger.info("[viral] %s PASS — viral %.1f", label, vg["overall"])
                if verdict == "PASS":
                    # Run the downstream publish gates NOW so the loop regenerates against the
                    # specific reason instead of "passing" here and being dropped at publish time.
                    gate_reason = _growth_gate_reason(content, label, piece)
                    if gate_reason:
                        from content_generator.core import rejection_briefs
                        verdict = "GATE_REJECT"
                        feedback, scratch = rejection_briefs.brief(label, gate_reason, attempt, day_no)
                        if scratch and label != "blog_post":
                            piece["needs_regen"] = True
                        piece["gate_rejection"] = gate_reason[:300]
                        logger.warning("[editorial] %s PASSED score but REJECTED by %s | attempt %d/%d — targeted regen",
                                       label, gate_reason[:200], attempt + 1, attempts_allowed)
                    else:
                        piece.pop("gate_rejection", None)
                best.offer(piece, attempt)
                if verdict == "PASS":
                    if label == "blog_post" and not str(piece.get("hold_reason") or "").startswith("provider_failure"):
                        piece.pop("hold_reason", None)
                        piece.pop("held", None)
                    piece.pop("needs_regen", None)
                    if attempt > 0:
                        # Record the critique the writer acted on, not "a later draft passed".
                        _remember_fixed(label, "", judge=last_judge.get(label))
                    logger.info("[editorial] %s PASS — score %.1f (threshold %.1f)", label, score, threshold)
                    break
                if verdict not in ("VIRAL_REJECT", "GATE_REJECT"):
                    feedback = str(review.get("feedback") or "")
                    from content_generator.core import rejection_briefs
                    if rejection_briefs.category(label, feedback):
                        feedback, scratch = rejection_briefs.brief(label, feedback, attempt, day_no)
                        if scratch and label != "blog_post":
                            piece["needs_regen"] = True
                logger.warning(
                    "[editorial] %s REJECT — score %.1f | feedback: %s | attempt %d/%d",
                    label, score, feedback, attempt + 1, attempts_allowed,
                )

            if attempt + 1 < attempts_allowed:
                judge = piece.get("viral_potential") if isinstance(piece.get("viral_potential"), dict) else None
                if judge:
                    last_judge[label] = judge
                _remember_obstacle(label, feedback, "generation", judge=judge)
                if best.close() and best.better_than(piece):
                    # Never trade a close 8.x draft for a weaker later attempt:
                    # the next rewrite starts from the best measured draft.
                    piece = best.restore()
                    _put_piece(content, key, idx, piece)
                    vp = piece.get("viral_potential")
                    if isinstance(vp, dict) and vp.get("overall") is not None:
                        from content_generator.core import viral_gate as _vg
                        feedback = _vg.feedback_for(label, vp, attempt)
                    logger.info("[editorial] %s regressed — rewriting from best draft (attempt %d, %s)",
                                label, (best.attempt or 0) + 1, held_summary(piece))
                rung = ladder.rung_for(attempt + 1)
                logger.info("[ladder] %s attempt %d/%d rung=%s", label, attempt + 2, attempts_allowed, rung)
                ladder_log.setdefault(label, []).append({"attempt": attempt + 1, "rung": rung, "feedback": str(feedback)[:300]})
                merged = None
                if rung == "evergreen":
                    eg = ladder.evergreen_piece(label, day_no, attempt + 1)
                    if eg:
                        if featured:
                            eg.setdefault("featured_product", featured)
                        ensure_structural_fields(eg, label)
                        if not _schema_issues(label, eg):
                            merged = eg
                fresh = label != "blog_post" and (ladder.is_banned_claim_failure(feedback)
                                                  or bool(piece.get("needs_regen")))
                if merged is None and fresh:
                    # A banned claim (e.g. the wrong per-cup price) in a saved draft: a rewrite
                    # of that draft keeps copying it, so build a new one from scratch.
                    # needs_regen uses the same path; the log used to call every case a banned claim.
                    why = "banned claim" if ladder.is_banned_claim_failure(feedback) else "needs a new native draft"
                    logger.warning("[ladder] %s regenerating from scratch (%s)", label, why)
                    ladder_log[label][-1]["rung"] = "from_scratch"
                    improved = _regenerate_piece(label, piece, feedback, content, from_scratch=True)
                    if not improved:
                        # Never keep a banned draft: drop its copy so no later
                        # retry or publish path can reuse it.
                        from content_generator.core.draft_purge import purged_piece
                        logger.warning("[editorial] Fresh generation failed for %s — discarding banned draft", label)
                        if not piece.get("needs_regen"):
                            dropped = purged_piece(piece, [str(feedback)[:200]])
                            if idx is not None:
                                content[key][idx] = dropped
                            else:
                                content[key] = dropped
                            piece = dropped
                        continue
                    merged = _apply_regeneration(label, ladder.scratch_base(piece), improved)
                elif merged is None:
                    improved = _regenerate_piece(
                        label, piece, ladder.build_feedback(rung, feedback, attempt + 1, day_no), content)
                    if not improved:
                        logger.warning("[editorial] Regeneration failed for %s — keeping current piece", label)
                        continue
                    merged = _apply_regeneration(label, piece, improved)
                if merged is None:
                    logger.warning(
                        "[editorial] regenerated %s failed schema — keeping current piece",
                        label,
                    )
                    continue
                from content_generator.core.publish_bar import clear_ladder_hold
                clear_ladder_hold(merged)
                if idx is not None:
                    content[key][idx] = merged
                    piece = merged
                else:
                    content[key] = merged
                    piece = merged
            else:
                reason = feedback or piece.get("editorial_error") or piece.get("hold_reason") or "below threshold"
                logger.error(
                    "[editorial] %s still not publishable after %d attempts: %s",
                    label, attempts_allowed, reason,
                )
                ladder_log.setdefault(label, []).append({"status": "exhausted", "reason": str(reason)[:300]})
                try:
                    from content_generator.scheduler.watchdog import _alert
                    _alert(f"FALLBACK LADDER EXHAUSTED — {label} held after {attempts_allowed} attempts: {str(reason)[:300]}")
                except Exception:
                    logger.error("[ladder] alert failed for %s", label)
                if best.better_than(piece):
                    piece = best.restore()
                    _put_piece(content, key, idx, piece)
                    reason = f"{reason} — best draft kept ({held_summary(piece)})"
                    logger.warning("[editorial] %s ladder exhausted — holding best draft from attempt %d",
                                   label, (best.attempt or 0) + 1)
                from content_generator.core import viral_advisory
                if viral_advisory.accept(label, piece, day_no):
                    # Owner instruction 8 Dec 2026 ("keep posting daily for all
                    # platforms and all types"): the best draft of the ladder that
                    # clears every gate except the 9.0 viral score publishes, and
                    # the miss goes to the learning files.
                    logger.warning(
                        "[editorial] %s ladder exhausted on the 9.0 viral score only — publishing the best "
                        "draft on advisory (%s)", label, held_summary(piece))
                    ladder_log.setdefault(label, []).append(
                        {"status": "advisory_publish", "reason": held_summary(piece)})
                    continue
                from content_generator.core.publish_bar import hold_exhausted
                hold_exhausted(piece, str(reason))
                _remember_obstacle(label, str(reason), "generation", gate="ladder_exhausted")
                logger.error("[editorial] HELD %s: %s", label, piece.get("hold_reason"))

    if only is None:
        _score_sales_push(content)


def _remember_obstacle(label: str, feedback: str, stage: str, gate: str = "",
                       judge: dict | None = None) -> None:
    try:
        from content_generator.core.obstacle_lessons import classify, platform_for, record
        text = str(feedback or "").strip()
        if not text:
            return
        record(platform_for(label), label, stage, gate or classify(text), text[:300], text[:400], judge=judge)
    except Exception as exc:
        logger.debug("[lessons] record skipped for %s: %s", label, exc)


def _remember_fixed(label: str, fix: str, judge: dict | None = None) -> None:
    try:
        from content_generator.core.obstacle_lessons import mark_fixed
        mark_fixed(label, fix, judge=judge)
    except Exception as exc:
        logger.debug("[lessons] mark_fixed skipped for %s: %s", label, exc)


def _score_one_sales_piece(piece: dict, label: str) -> str:
    """Score one campaign piece. Returns the publish-bar reason, or ""."""
    from content_generator.agents.editorial import EditorialScoreError, review_content
    from content_generator.core import viral_gate
    from content_generator.core.editorial_engine import normalize_editorial_result
    from content_generator.core.publish_bar import quality_block

    try:
        review = normalize_editorial_result(review_content(piece, label=label))
    except EditorialScoreError as exc:
        if piece.get("held") not in ("visual_or_variety_gate", "provenance", "render_error"):
            piece["held"] = "editorial_gate"
        _remember_obstacle(label, f"scoring_failed: {exc}", "generation", gate="provider")
        return "editorial_gate"
    piece["editorial_score"] = review
    if viral_gate.enabled():
        piece["viral_potential"] = viral_gate.evaluate(label, piece)
    reason = quality_block(piece, label)
    if reason:
        if piece.get("held") not in ("visual_or_variety_gate", "provenance", "render_error"):
            piece["held"] = "quality_gate"
        piece["quality_hold"] = reason[:300]
        feedback = ""
        viral = piece.get("viral_potential")
        if isinstance(viral, dict):
            feedback = str(viral.get("feedback") or "")
        _remember_obstacle(label, feedback or reason, "generation")
    elif piece.get("held") in ("quality_gate", "editorial_gate", "viral_gate"):
        piece.pop("held", None)
        piece.pop("quality_hold", None)
    return reason


def _retry_sales_story_opening(piece: dict) -> None:
    """One or two new openings. The price, URL, codes, and CTA are not rewritten."""
    from content_generator.campaigns.trial_diwali_push import apply_opening
    from content_generator.providers.llm_router import any_provider_available, call as llm_call

    if not any_provider_available():
        return
    feedback = str(piece.get("quality_hold") or "")
    viral = piece.get("viral_potential")
    if isinstance(viral, dict) and viral.get("feedback"):
        feedback = f"{feedback}\n{viral.get('feedback')}"
    prompt = (
        "Rewrite only the opening of this Instagram story. Return JSON "
        '{"opening": "..."} with at most two sentences. Open on a real moment '
        "with the jar, not on the price and not on a category label. Do not "
        "include a price, a discount code, a date, a URL, a health claim, or "
        "the words fresh, limited, or hurry.\n\n"
        f"WHY THE LAST DRAFT FAILED:\n{feedback[:500]}\n\n"
        f"CAPTION:\n{piece.get('caption')}"
    )
    for _ in range(4):
        try:
            raw = llm_call(prompt, "sales_story_opening", 200)
        except Exception as exc:
            logger.warning("[sales-push] opening rewrite skipped: %s", type(exc).__name__)
            return
        opening = raw.get("opening") if isinstance(raw, dict) else ""
        if not apply_opening(piece, str(opening or "")):
            continue
        if not _score_one_sales_piece(piece, "sales_story"):
            return


def _score_sales_push(content: dict) -> None:
    """Score the campaign story. A failed bar may replace the opening only."""
    block = content.get("sales_push") if isinstance(content, dict) else None
    if not isinstance(block, dict) or not block.get("active"):
        return
    for surface in ("story", "reel"):
        piece = block.get(surface)
        if not isinstance(piece, dict) or not piece:
            continue
        reason = _score_one_sales_piece(piece, f"sales_{surface}")
        if surface == "story" and reason and reason != "editorial_gate":
            _retry_sales_story_opening(piece)


def _growth_gate_reason(content: dict, label: str, piece: dict) -> str:
    """The specific downstream gate that would still drop this asset ('' if none)."""
    try:
        from content_generator.core import rejection_briefs
        if label == "blog_post":
            hits = rejection_briefs.stock_mentions(piece)
            return f"blog mentions stock status / inventory: {', '.join(hits)}" if hits else ""
        from content_generator.core.editorial_engine import asset_gate_reason, portfolio_sales_rejection
        reason = asset_gate_reason(content, label, piece) or portfolio_sales_rejection(content, label)
        if reason:
            return reason
        # Same growth-engine review the pre-publish gate runs (a REGENERATE there
        # used to park the piece forever because nothing regenerated it).
        from content_generator.core.growth_engine import review_asset
        from content_generator.prompts.growth_engine.plans import LABEL_PLATFORM
        if label in LABEL_PLATFORM:
            g = review_asset(LABEL_PLATFORM[label], piece, content, label=label)
            if g.get("decision") != "PASS":
                return f"growth engine {str(g.get('decision')).lower()}: {str(g.get('feedback') or '')[:240]}"
        return ""
    except Exception as e:  # never let a checker crash the loop; the publish gate still runs
        logger.warning("[editorial] growth gate pre-check failed for %s: %s", label, e)
        return ""


def _apply_regeneration(label: str, original: dict, improved: dict) -> dict | None:
    """
    Merge a rewrite onto the original and reject it when the schema no longer holds.

    The model often returns a short hook rewrite. Replacing the piece with that
    object dropped every field the publish gate requires.
    """
    from content_generator.core.piece_integrity import (
        ensure_structural_fields, merge_regenerated_piece,
    )
    from content_generator.core.schema_validation import (
        BlogSchema, CarouselSchema, InstagramSchema, LinkedinSchema, ReelSchema,
        validate_or_fail,
    )
    from content_generator.core.schema_validation import YoutubeShortSchema
    schemas = {
        "reel_1": ReelSchema,
        "growth_reel": ReelSchema,
        "carousel": CarouselSchema,
        "instagram_post": InstagramSchema,
        "linkedin_post": LinkedinSchema,
        "blog_post": BlogSchema,
        "yt_short": YoutubeShortSchema,
    }
    if label == "facebook_post":
        from content_generator.core.piece_integrity import accept_facebook_regen
        accepted = accept_facebook_regen(improved, original)
        if not accepted:
            logger.warning("[editorial] regenerated facebook_post was not a complete native post")
            return None
        return ensure_structural_fields(accepted, label)
    if label == "threads_post":
        from content_generator.prompts.threads import accept_threads_regen
        accepted = accept_threads_regen(improved, original)
        if not accepted:
            logger.warning("[editorial] regenerated threads_post was not a native post")
            return None
        return ensure_structural_fields(accepted, label)
    merged = ensure_structural_fields(merge_regenerated_piece(original, improved), label)
    if label == "yt_short":
        from content_generator.core.yt_short_repair import repair_yt_short
        repair_yt_short(merged, allow_llm=False)
        try:
            validate_or_fail(YoutubeShortSchema, merged)
        except Exception as e:
            logger.warning("[editorial] regenerated yt_short failed schema: %s", e)
            return None
        return merged
    if label == "blog_post" and not str((improved or {}).get("hold_reason") or "").strip():
        merged.pop("hold_reason", None)
        merged.pop("held", None)
    schema = schemas.get(label)
    if schema is None:
        return merged
    try:
        validate_or_fail(schema, merged)
    except Exception as e:
        logger.warning("[editorial] regenerated %s failed schema: %s", label, e)
        return None
    return merged


def _regenerate_piece(label: str, piece: dict, feedback: str, content: dict,
                      from_scratch: bool = False) -> dict | None:
    """
    Regenerate a single content piece using the original generator with feedback context.
    Returns improved piece dict, or None if regeneration fails.
    """
    try:
        from content_generator.providers.llm_router import call as llm_call
        from content_generator.prompts.brand import brand_block
        from content_generator.core.editorial_engine import get_current_pass_score

        threshold = get_current_pass_score()
        if label == "facebook_post":
            from content_generator.prompts.facebook import regeneration_prompt
            from content_generator.core.piece_integrity import accept_facebook_regen
            regen_prompt = regeneration_prompt(
                piece, feedback, threshold, brand_block(), from_scratch=from_scratch)
            result = llm_call(
                regen_prompt,
                label=f"{'fresh' if from_scratch else 'regen'}_{label}",
                max_tokens=1200,
            )
            accepted = accept_facebook_regen(result)
            if accepted:
                logger.info("[editorial] Regeneration successful for %s", label)
                return accepted
            logger.warning("[editorial] facebook_post regen was not a complete native post")
            return None
        if label == "threads_post":
            from content_generator.prompts.threads import accept_threads_regen, regeneration_prompt
            regen_prompt = regeneration_prompt(
                piece, feedback, threshold, brand_block(), from_scratch=from_scratch)
            result = llm_call(
                regen_prompt,
                label=f"{'fresh' if from_scratch else 'regen'}_{label}",
                max_tokens=600,
            )
            accepted = accept_threads_regen(result, None if from_scratch else piece)
            if accepted:
                logger.info("[editorial] Regeneration successful for %s", label)
                return accepted
            logger.warning("[editorial] threads_post regen was not a native post")
            return None
        piece_json = json.dumps(piece, ensure_ascii=False)[:6000]
        regen_prompt = (
            f"{brand_block()}\n\n"
            f"TASK: Rewrite this content piece so it can pass schema and an editorial score of {threshold}.\n\n"
            f"ORIGINAL PIECE ({label}):\n{piece_json}\n\n"
            f"REJECTION:\n{feedback}\n\n"
            f"REQUIREMENTS:\n"
            f"- Fix the rejection. Do not answer with a shorter stub.\n"
            f"- Reel frames: at least 5 objects, each with on_screen and spoken. on_screen is a NON-EMPTY "
            f"2-6 word text overlay on every frame (never an empty string, never a link).\n"
            f"- Carousel and Instagram: caption at least 50 characters, plus comment_trigger, save_trigger, share_trigger, and hashtags.\n"
            f"- Blog: introduction, body of at least 800 words, and conclusion. Do not rename them to intro or body_html.\n"
            f"- Return the FULL object. Do not drop caption, hashtags, triggers, "
            f"frames, slides, script, audio, loop_note, or editorial subscores.\n"
            f"- Do not include an editorial_score. Scoring happens after you return.\n"
            f"- Keep STOP, CURIOSITY, VALUE, TRUST, FOLLOW, BUY. Do not use a banned generic opener.\n"
            f"- Do not copy another platform's hook or CTA. The featured SKU controls the claims.\n"
            f"- Per-cup price and cup count are for Ultra Blend only, and only in a sentence that names Ultra Blend. "
            f"For Bold, Purista, Purica, Prima, or any other jar, omit the figure.\n"
            f"- Freeze-dried is only Purica and Purista. Bold is agglomerated pure coffee. "
            f"You must not call Bold freeze-dried. "
            f"Do not name a process for Ultra Blend. A process mention must match the featured or linked product, "
            f"or rewrite it. Freeze-drying education links Purica, Purista, Variety Box, or Gourmet Duo Mini. "
            f"A freeze-dried vs agglomerated comparison may link Bold for the agglomerated side only.\n"
            f"Name the product in the first lines, close the curiosity loop, and give a specific follow reason. "
            f"Never write the word fully. This is not a blog.\n\n"
            f"Return ONLY the improved JSON object."
        )
        try:
            from content_generator.core.obstacle_lessons import prompt_block as lesson_block
            extra = lesson_block(label)
            if extra:
                regen_prompt += "\n\n" + extra
        except Exception:
            logger.debug("[lessons] regen prompt suffix skipped for %s", label)
        try:
            from content_generator.core.first_pass import brief as _first_pass_brief
            _fp_extra = _first_pass_brief(label)
            if _fp_extra:
                regen_prompt += "\n\n" + _fp_extra
        except Exception:
            pass
        if from_scratch:
            from content_generator.core.fallback_ladder import scratch_prompt
            regen_prompt = scratch_prompt(label, piece, feedback, threshold, brand_block())
        elif label in ("yt_short", "reel_1", "growth_reel", "instagram_post", "carousel"):
            from content_generator.prompts.piece_craft import craft_block
            regen_prompt += "\n\nJUDGE CRITIQUE TO FIX:\n" + str(feedback or "") + "\n\n" + craft_block(label)
        if label == "yt_short":
            from content_generator.prompts.yt_short import scene_contract
            regen_prompt += "\n\n" + scene_contract()
        if label == "blog_post":
            from content_generator.core.blog_writer import generate_blog_post
            improved = generate_blog_post(
                int(content.get("day_number") or 0),
                context_suffix=f"REJECTION TO FIX:\n{feedback}",
                write_files=False,
            )
            if improved.get("body"):
                if improved.get("hold_reason"):
                    logger.error("[blog] HELD blog_post during rewrite: %s", improved["hold_reason"])
                else:
                    logger.info("[editorial] Regeneration successful for %s", label)
                return improved
            return None
        try:
            from content_generator.core import coffee_science
            _sci = coffee_science.prompt_block(label, coffee_science.pack_date(content))
            if _sci:
                regen_prompt += "\n\n" + _sci
        except Exception:
            logger.debug("[coffee-science] regen prompt suffix skipped for %s", label)
        result = llm_call(regen_prompt, label=f"{'fresh' if from_scratch else 'regen'}_{label}", max_tokens=1500)
        if isinstance(result, dict) and result:
            logger.info("[editorial] Regeneration successful for %s", label)
            return result
    except Exception as e:
        logger.warning("[editorial] Regeneration error for %s: %s", label, e)
    return None


def _rescore_with_deadline(content: dict, labels) -> None:
    """Editorial re-score of regenerated pieces, bounded so it ends inside its step."""
    import time as _time
    budget = int(os.getenv("DISTINCT_RESCORE_S", "300"))
    _EDITORIAL_DEADLINE["at"] = _time.monotonic() + max(30, budget)
    try:
        _do_editorial(content, only=set(labels))
    finally:
        _EDITORIAL_DEADLINE["at"] = None


def _do_distinctness(content: dict, *, stage: str, rescore=None, max_rounds: int | None = None) -> dict:
    """Run the distinctness gate with the normal piece regenerator. Non-blocking."""
    flag = os.getenv("DISTINCTNESS_GATE", "").strip()
    if flag == "0" or (flag != "1" and os.getenv("PYTEST_CURRENT_TEST")):
        return {}
    try:
        from content_generator.core.distinctness import MAX_ROUNDS, enforce_distinctness

        def _regen(label: str, piece: dict, feedback: str):
            improved = _regenerate_piece(label, piece, feedback, content)
            if not isinstance(improved, dict) or not improved:
                return None
            return _apply_regeneration(label, piece, improved)

        return enforce_distinctness(
            content, _regen, rescore=rescore, stage=stage,
            max_rounds=MAX_ROUNDS if max_rounds is None else max_rounds,
        )
    except Exception as exc:
        logger.warning("[distinctness] %s gate failed: %s", stage, type(exc).__name__)
        return {}


def _do_objectives(content: dict, dn: int) -> dict:
    from content_generator.objectives.mapper import assign_all
    return assign_all(content, dn)


def _do_memory(content: dict, dn: int) -> None:
    from content_generator.memory.semantic import store_content
    pieces = {
        f"reel_1_day{dn}":   content.get("reels", [{}])[0] if content.get("reels") else {},
        f"carousel_day{dn}": content.get("carousel", {}),
        f"linkedin_day{dn}": content.get("linkedin_post", {}),
        f"blog_day{dn}":     content.get("blog_post", {}),
    }
    for cid, piece in pieces.items():
        if piece and isinstance(piece, dict):
            store_content(cid, piece)


def _do_snapshot(content: dict, day_number: int) -> str:
    from content_generator.scheduler.snapshot import save_daily_snapshot
    return save_daily_snapshot(content=content, day_number=day_number)


def _do_generate_images(content: dict, day_number: int) -> dict:
    """
    Generate actual image files from AI prompts in the content dict.
    Saves carousel slides and reel thumbnail to output/creative/.
    These files are then found by instagram.py and linkedin.py publishers.
    """
    # Brand images are composed from REAL jar photos (brand_assets/*.png).
    # Text-to-image AI cannot see reference images and invents fake jars with
    # gibberish labels — so AI generation is only the fallback, never primary.
    from content_generator.creative.real_jar_composer import (
        compose_carousel_slides,
        compose_reel_thumbnail,
        compose_post_image,
    )

    results = {"carousel": [], "reel": None, "instagram_post": None, "facebook_post": None}

    # The sales story has to render before the daily reel and short spend
    # CINEMATIC_TOTAL_BUDGET_S. At the end of this function the budget is
    # already below one estimated render, and the story was held without a try.
    try:
        from content_generator.campaigns.trial_diwali_push import render_assets
        from content_generator.core.ist_dates import asset_date
        results["sales_push"] = render_assets(content, day_number, asset_date(content))
    except Exception as e:
        logger.warning("[images] sales push render skipped: %s", e)

    # Carousel slides — one real jar photo per slide, rotating daily
    carousel = content.get("carousel") or {}
    slides   = carousel.get("slides") or []
    # DCG-26: every carousel slide shows the day's featured jar, not a fixed one.
    from content_generator.core.product_truth import featured_product_name as _featured_name
    from content_generator.creative.hero_cards import short_hook as _short_hook, whole_sentence as _whole_sentence
    from content_generator.creative.sku_rotation import norm as _sku_norm
    carousel_product = str(carousel.get("featured_product") or _featured_name(content) or "") or None
    if slides:
        paths = compose_carousel_slides(slides, day_number, product=carousel_product)

        # Quality tier: Gemini places the REAL jar into a cinematic scene for
        # the cover slide (label preserved). Card version replaced on success.
        try:
            from content_generator.creative.gemini_scene import generate_scene_with_real_jar
            first = slides[0] if isinstance(slides[0], dict) else {}
            scene = (first.get("visual")
                     or "dark marble kitchen counter at dawn, warm golden side light, "
                        "soft steam rising from a cup beside the jar, deep shadows, "
                        "premium editorial FMCG photography")
            cover = generate_scene_with_real_jar(
                scene, day=day_number, idx=0, product=carousel_product,
                label=f"carousel_slide_1_day{day_number}_scene",
            )
            if cover and paths:
                paths[0] = cover
                logger.info("[images] Carousel cover upgraded to Gemini scene")
        except Exception as e:
            logger.debug("[images] Gemini cover skipped: %s", e)

        results["carousel"] = paths
        logger.info("[images] Composed %d carousel slides from real jar photos", len(paths))

    if not results["carousel"] and slides:
        # Fallback: Pillow composition with real jar photos
        try:
            paths = compose_carousel_slides(slides, day_number, product=carousel_product)
            results["carousel"] = paths
            if paths:
                logger.info("[images] Composed %d fallback carousel slides from real jar photos", len(paths))
        except Exception as e:
            logger.error("[images] Carousel real jar composer fallback failed: %s", e)

    # DCG-27: middle-slide sentences that did not fit a bold idea slide go to the caption.
    if slides and results["carousel"]:
        try:
            from content_generator.creative.real_jar_composer import carousel_caption_overflow
            from content_generator.creative.idea_slides import append_overflow_to_caption
            _overflow = carousel_caption_overflow()
            if _overflow:
                _new_caption = append_overflow_to_caption(str(carousel.get("caption") or ""), _overflow)
                if _new_caption != str(carousel.get("caption") or ""):
                    carousel["caption"] = _new_caption
                    logger.info("[images] Moved %d middle-slide sentence(s) to the carousel caption", len(_overflow))
        except Exception as e:
            logger.debug("[images] caption overflow skipped: %s", e)

    # Reel thumbnail — Gemini scene with real jar first, card composer fallback
    reel = content.get("reels", [{}])[0] if content.get("reels") else {}
    if reel:
        path = None
        try:
            from content_generator.creative.gemini_scene import generate_scene_with_real_jar
            scene = (reel.get("hook_visual_concept")
                     or reel.get("visual_direction")
                     or "dramatic dark studio, single warm gold beam on the jar, "
                        "coffee granules scattered on black marble, faint steam")
            path = generate_scene_with_real_jar(
                str(scene)[:400], day=day_number, idx=7,
                label=f"reel_1_thumb_day{day_number}",
            )
        except Exception as e:
            logger.debug("[images] Gemini reel thumb skipped: %s", e)
        if not path:
            path = compose_reel_thumbnail(reel, day_number, label="reel_1")
        if not path:
            try:
                from content_generator.creative.cinematic_frame import compose_cinematic_frame
                hook_txt = str(reel.get("hook_text") or reel.get("hook") or "READ THE LABEL")
                path = compose_cinematic_frame(
                    headline=hook_txt, day=day_number, idx=7, product=reel.get("product"),
                    label=f"reel_1_thumb_day{day_number}",
                )
            except Exception as e:
                logger.debug("[images] Cinematic frame reel thumb skipped: %s", e)
        results["reel"] = path
        if path:
            logger.info("[images] Reel thumbnail from real jar photo: %s", path)

        # Render motion reel video (MP4) with audio from music_library
        try:
            from content_generator.creative.reel_video import build_reel_video
            from content_generator.core.ist_dates import asset_date
            reel_video_path = build_reel_video(
                reel, day=day_number, label="reel_1_video", on_date=asset_date(content),
            )
            if reel_video_path:
                results["reel_video"] = reel_video_path
                logger.info("[images] Reel motion video rendered: %s", reel_video_path)
        except Exception as e:
            logger.warning("[images] Reel motion video generation failed: %s", e)

    # Render dedicated YouTube Short video (MP4) from yt_short scenes with 120 BPM beat sync
    yt_short = content.get("yt_short") or {}
    if yt_short:
        try:
            from content_generator.creative.short_video import build_short_video
            from content_generator.core.ist_dates import asset_date
            short_video_path = build_short_video(
                yt_short, day=day_number, label="short_video", on_date=asset_date(content),
            )
            if short_video_path:
                results["short_video"] = short_video_path
                logger.info("[images] Dedicated YouTube Short video rendered: %s", short_video_path)
        except Exception as e:
            logger.warning("[images] YouTube Short video generation failed: %s", e)

    # Instagram Story frame + Story Video (MP4) with beat-synced audio
    try:
        from content_generator.publisher.story_copy import resolve_story_copy
        from content_generator.creative.cinematic_frame import compose_cinematic_frame
        from content_generator.creative.story_video import build_story_video
        story_copy = resolve_story_copy(content, day=day_number)
        story_product = None
        try:
            from content_generator.rotation import PRODUCTS, pick as pick_product
            story_product = _featured_name(content) or pick_product(PRODUCTS, day_number)
        except Exception as prod_exc:
            logger.debug("[images] story product pick skipped: %s", prod_exc)
        from content_generator.core.ist_dates import asset_date
        story_day = asset_date(content)
        story_frame = compose_cinematic_frame(
            headline=story_copy["headline"],
            sub=story_copy["sub"],
            day=day_number,
            idx=9,
            product=story_product,
            width=1080,
            height=1920,
            label=f"story_day{day_number}",
            format_type="story",
            on_date=story_day,
        )
        if story_frame and os.path.exists(story_frame):
            try:
                from content_generator.creative.rendered_asset_qa import audit_rendered_images
                qa_check = audit_rendered_images([story_frame])
                if not qa_check.get("ok"):
                    logger.info("[images] Story frame audit flagged %s; re-rendering with exposure boost", qa_check.get("issues"))
                    boosted = compose_cinematic_frame(
                        headline=story_copy["headline"],
                        sub=story_copy["sub"],
                        day=day_number,
                        idx=9,
                        product=story_product,
                        width=1080,
                        height=1920,
                        label=f"story_day{day_number}",
                        format_type="story",
                        on_date=story_day,
                        exposure_boost=True,
                    )
                    if boosted and os.path.exists(boosted):
                        story_frame = boosted
            except Exception as gate_exc:
                logger.debug("[images] Story frame pre-audit skipped: %s", gate_exc)
        results["story_frame"] = story_frame
        if story_frame:
            results["story_video"] = build_story_video(
                image_path=story_frame,
                headline=story_copy["headline"],
                day=day_number,
                duration=float(os.getenv("STORY_MOTION_SECONDS","10")),
                label=f"story_video_day{day_number}",
                on_date=story_day,
                reference_text=f"{story_copy['headline']} {story_copy['sub']}",
                sub=story_copy["sub"],
                product=story_product,
            )
            if results["story_video"]:
                logger.info("[images] Story video rendered: %s", results["story_video"])
    except Exception as e:
        logger.warning("[images] Story asset generation skipped: %s", e)

    # Instagram feed post image — composed from real jar photo
    ig_post = content.get("instagram_post") or {}
    if ig_post and isinstance(ig_post, dict):
        ig_img = None
        headline = (ig_post.get("image_hook")
                    or ig_post.get("hook_line")
                    or ig_post.get("hook")
                    or (ig_post.get("caption", "").split("\n")[0][:60] if ig_post.get("caption") else "")
                    or "PURE COFFEE")
        # The caption's last line is usually the "Restock Bold: <UTM link>" CTA. Links
        # belong in the caption only, never on the image, so URL lines are dropped
        # before the on-image subtext is chosen (DCG-25).
        from content_generator.creative.onscreen_guard import drop_url_lines
        _caption_text = drop_url_lines(str(ig_post.get("caption") or ""))
        body = (_caption_text.split("\n")[-1][:120]
                if _caption_text and "\n" in _caption_text else "")
        # The packshot is the SKU the copy is about, not the day's jar rotation.
        from content_generator.core.product_truth import featured_product_name
        ig_product = str(ig_post.get("featured_product") or featured_product_name(content) or "")
        try:
            from content_generator.creative.gemini_scene import generate_scene_with_real_jar
            scene_prompt = (ig_post.get("image_prompt")
                            or "dark marble kitchen counter at dawn, warm golden side light, "
                               "pure coffee granules scattered, deep shadows, premium editorial FMCG photography")
            ig_img = generate_scene_with_real_jar(
                str(scene_prompt)[:400], day=day_number, idx=1,
                product=ig_product or None,
                label=f"instagram_post_day{day_number}",
            )
        except Exception as e:
            logger.debug("[images] Gemini scene for instagram_post skipped: %s", e)
        if not ig_img:
            ig_img = compose_post_image(
                # Seven words or fewer on the image; never a mid-word cut (DCG-26).
                headline=_short_hook(str(headline), _sku_norm(ig_product)),
                body=_whole_sentence(str(body), 140),
                day=day_number,
                idx=1,
                width=1080,
                height=1080,
                product=ig_product or None,
                label=f"instagram_post_day{day_number}",
            )
        results["instagram_post"] = ig_img
        if ig_img:
            logger.info("[images] Instagram post image composed from real jar photo: %s", ig_img)

    # Facebook post image — composed from real jar photo
    fb_post = content.get("facebook_post") or {}
    if fb_post and isinstance(fb_post, dict):
        fb_hook = fb_post.get("image_hook") or fb_post.get("hook") or "PURE COFFEE. ZERO CHICORY."
        fb_img = compose_post_image(
            headline=_short_hook(str(fb_hook), _sku_norm(str(fb_post.get("featured_product") or _featured_name(content) or ""))),
            body="",
            day=day_number,
            idx=2,
            width=1080,
            height=1080,
            product=str(fb_post.get("featured_product") or featured_product_name(content) or "") or None,
            label=f"facebook_post_day{day_number}",
        )
        results["facebook_post"] = fb_img
        if fb_img:
            logger.info("[images] Facebook post image composed from real jar photo: %s", fb_img)

    # UGC + Avatar + Reel Hook — jar-reference creative package
    try:
        from content_generator.creative.ugc_generator import generate_daily_ugc
        product_slug = None
        first_reel = (content.get("reels") or [None])[0]
        if isinstance(first_reel, dict):
            product_slug = first_reel.get("product_slug") or first_reel.get("product")
        ugc_result = generate_daily_ugc(day=day_number, product=product_slug)
        results["ugc_package"] = ugc_result
        brief = ugc_result.get("tool_brief_path")
        logger.info("[images] UGC creative package generated. Tool brief: %s", brief)
    except Exception as e:
        logger.warning("[images] UGC generation failed (non-blocking): %s", e)
        results["ugc_package"] = None

    return results





def _do_fetch_insights() -> dict:
    """Fetch yesterday's Instagram metrics and feed the learning engine. Non-blocking."""
    # Version Manager: record the active policy version (audit trail)
    try:
        from content_generator.core.founder_policy import record_policy_version
        record_policy_version()
    except Exception as e:
        logger.debug("[policy] version record skipped: %s", e)
    from content_generator.analytics.insights_fetcher import fetch_pending_insights
    from content_generator.analytics.platform_learning import (
        fetch_pending_platform_metrics, reconcile_verified_publications,
    )
    results = {}
    # Ledger reconciliation is independent of the dispatcher so recovery-published
    # posts also enter the measurement loop. Failures here must never block content.
    try:
        results["reconciliation"] = reconcile_verified_publications()
    except Exception as e:
        logger.warning("[learning] publication reconciliation failed: %s", e)
        results["reconciliation"] = {"error": type(e).__name__}
    try:
        results["instagram"] = fetch_pending_insights()
    except Exception as e:
        logger.warning("[learning] Instagram measurement failed: %s", e)
        results["instagram"] = {"error": type(e).__name__}
    try:
        results["other_platforms"] = fetch_pending_platform_metrics()
    except Exception as e:
        logger.warning("[learning] cross-platform measurement failed: %s", e)
        results["other_platforms"] = {"error": type(e).__name__}
    # Turn every platform's measured posts into reuse/retire decisions for the
    # next generation (post_outcomes.json). Never blocks content.
    try:
        from content_generator.analytics.post_outcomes import refresh as refresh_outcomes
        results["outcomes"] = refresh_outcomes()
    except Exception as e:
        logger.warning("[learning] outcome refresh failed: %s", e)
        results["outcomes"] = {"error": type(e).__name__}
    return results


def _do_revenue_attribution() -> dict:
    """Pull Shopify orders, attribute Instagram revenue to posts. Non-blocking."""
    from content_generator.analytics.revenue_attribution import run_revenue_attribution
    return run_revenue_attribution()


def _publishing_enabled() -> bool:
    """Publishing is on by default; only a dry run or the config pause holds it.

    The PUBLISHING_ENABLED repository variable no longer gates publishing
    (owner, 16 Nov 2026). Pause with config/publishing_pause.json.
    """
    from content_generator.core.publishing_pause import dry_run, publishing_paused
    if dry_run():
        return False
    return not publishing_paused()


def _do_publish_if_enabled(content: dict, day_number: int) -> dict:
    """Keep the generate slot available while publishing is paused or in a dry run."""
    if not _publishing_enabled():
        logger.warning("[publish] publishing paused (config/publishing_pause.json) or dry run — generation-only run; no platform calls")
        return {
            "skipped": True,
            "reason": "publishing_disabled",
            "published_platforms": [],
            "summary": "Generation only; publishing disabled",
        }
    return _do_publish(content, day_number)


def _do_publish(content: dict, day_number: int) -> dict:
    """Post today's content, filtering out any invalid/failed assets."""
    from content_generator.core.editorial_engine import get_valid_assets
    from content_generator.core.brand_guard import MIN_REQUIRED_ASSETS

    # Founder policy: auto_publish=false => generate + save only (dry run)
    try:
        from content_generator.core.founder_policy import policy
        if not policy().get("auto_publish", True):
            logger.warning("[publish] auto_publish=false in founder_policies.yaml — "
                           "content generated and saved but NOT posted")
            return {"skipped": True, "reason": "auto_publish_disabled",
                    "published_platforms": [], "summary": "Dry run (auto_publish off)"}
    except Exception as _e:
        # Fail closed: unreadable policy must never publish.
        logger.error("[publish] policy unreadable (%s) — holding (fail closed)", type(_e).__name__)
        return {"skipped": True, "reason": "policy_unavailable",
                "published_platforms": [], "summary": "Held: founder policy unavailable"}

    # Autonomous mode (owner, 19 Dec 2026): automated safety gate replaces
    # per-piece owner approval; one idea, five native adaptations.
    try:
        from content_generator.core.autonomous_gate import autonomous_enabled, filter_to_autonomous
        if autonomous_enabled():
            from content_generator.core.editorial_engine import approved_assets
            content, _kept, _holds = filter_to_autonomous(content, set(approved_assets(content)))
            if not _kept:
                logger.warning("[publish] autonomous gate held everything: %s", _holds)
                return {"skipped": True, "reason": "autonomous_gate_held",
                        "published_platforms": [], "holds": _holds,
                        "summary": "Held: no piece passed the automated safety gate"}
            logger.info("[publish] autonomous gate kept %s; holds %s", _kept, _holds)
        else:
            # Owner approval gate: auto_publish can never bypass exact-piece approval.
            from content_generator.core.approval_gate import filter_to_owner_approved
            content, _owner_approved = filter_to_owner_approved(content)
            if not _owner_approved:
                logger.warning("[publish] owner approval required — no piece carries "
                               "an owner_approval matching its exact caption/media; holding")
                return {"skipped": True, "reason": "owner_approval_required",
                        "published_platforms": [],
                        "summary": "Held: owner approval of exact caption/media required"}
    except Exception as _e:
        logger.error("[publish] approval gate error (%s) — holding (fail closed)", type(_e).__name__)
        return {"skipped": True, "reason": "owner_approval_required",
                "published_platforms": [], "summary": "Held: approval gate unavailable"}

    # 1. Get validated assets
    valid_assets = get_valid_assets(content)
    logger.info("[editorial] Valid publishable assets found: %s", valid_assets)

    # 2. Emergency block — never publish unvalidated content
    if len(valid_assets) == 0:
        logger.error(
            "[publish] 0 valid assets — aborting publish! "
            "Missing a day is preferable to publishing unsafe content."
        )
        return {"skipped": True, "reason": "no_valid_assets",
                "published_platforms": [], "summary": "Publish aborted: 0 valid assets."}
    elif len(valid_assets) < MIN_REQUIRED_ASSETS:
        logger.warning(
            "[publish] Only %d valid assets (need %d) — proceeding with available validated assets.",
            len(valid_assets), MIN_REQUIRED_ASSETS
        )
    filtered_content = content.copy()
    
    if "reel_1" not in valid_assets:
        if filtered_content.get("reels"):
            filtered_content["reels"][0] = {}
    if "carousel" not in valid_assets:
        filtered_content["carousel"] = {}
    if "instagram_post" not in valid_assets:
        filtered_content["instagram_post"] = {}
    # Leave blog_post, linkedin_post, and yt_short in place. Those publishers
    # post only when the piece is in approved_assets, and need the original to
    # log held / rejected / missing. Blanking the blog used to drop the draft
    # and the reason it was held.

    from content_generator.publisher.dispatcher import publish_all
    result = publish_all(filtered_content, day_number=day_number)

    # Track published media across platforms so insights and attribution can learn from real data
    try:
        from content_generator.analytics.insights_fetcher import track_dispatch_results
        track_dispatch_results(result, filtered_content, day_number=day_number)
    except Exception as e:
        logger.warning("[publish] Could not track published posts for insights: %s", e)

    return result


def _do_founder_report(content: dict, nurture_result: dict, publish_result: dict = None) -> bool:
    if os.getenv("DRY_RUN", "").strip().lower() in ("1", "true", "yes", "on"):
        logger.info("[dry-run] founder notification suppressed")
        return False
    from content_generator.scheduler.founder_report import send_founder_report
    pipeline = {**(nurture_result or {}), "publish": publish_result or {}}
    return send_founder_report(content=content, pipeline_result=pipeline)


def _do_nurture() -> dict:
    if os.getenv("DRY_RUN", "").strip().lower() in ("1", "true", "yes", "on"):
        logger.info("[dry-run] customer nurture suppressed")
        return {"skipped": True, "reason": "dry_run", "dispatched": 0}
    """
    Daily nurture step — find stalling leads and send follow-up messages.

    Strategy:
      1. Fetch all stalling leads (stuck beyond STAGE_MAX_DAYS for their segment/stage)
      2. Check nurture_log — skip leads messaged in the last 3 days (avoid spam)
      3. Dispatch WhatsApp (if phone) or email (if @) via template for their stage
      4. Return summary of dispatched messages

    Runs whether or not WhatsApp/SMTP are configured — degrades to log-only.
    """
    if os.getenv("NURTURE_ENABLED", "false").strip().lower() not in ("1", "true", "yes", "on"):
        logger.info("[nurture] NURTURE_ENABLED is not true — customer follow-up dispatch skipped")
        return {"skipped": True, "reason": "nurture_disabled", "dispatched": 0}

    from content_generator.leads.lead_capture import get_stalling_leads
    from content_generator.nurture.whatsapp import dispatch_nurture_batch
    from content_generator.nurture.email_sequences import dispatch_email_batch

    stalling = get_stalling_leads()
    if not stalling:
        logger.info("[nurture] No stalling leads — nothing to dispatch")
        return {"dispatched": 0, "stalling": 0}

    # Filter to leads not already nurtured in last 3 days
    eligible = _filter_recently_nurtured(stalling, cooldown_days=3)
    if not eligible:
        logger.info(
            "[nurture] %d stalling leads but all nurtured recently — skipping",
            len(stalling),
        )
        return {"dispatched": 0, "stalling": len(stalling)}

    logger.info("[nurture] Dispatching to %d stalling leads", len(eligible))

    # WhatsApp for phone numbers, email for @-addresses
    wa_results    = dispatch_nurture_batch(eligible)
    email_results = dispatch_email_batch(eligible)

    total = len([r for r in wa_results + email_results if r.get("success")])
    logger.info("[nurture] Dispatched %d messages to %d leads", total, len(eligible))
    return {"dispatched": total, "stalling": len(stalling), "eligible": len(eligible)}


def _filter_recently_nurtured(leads: list[dict], cooldown_days: int = 3) -> list[dict]:
    """Remove leads that already received a nurture message within cooldown_days."""
    try:
        from content_generator.analytics.metrics_store import _ensure_init, _conn
        _ensure_init()
        cutoff = (datetime.datetime.now() - datetime.timedelta(days=cooldown_days)).isoformat()
        with _conn() as con:
            rows = con.execute(
                "SELECT DISTINCT lead_id FROM nurture_log WHERE created_at >= ?",
                (cutoff,),
            ).fetchall()
        recent_ids = {r["lead_id"] for r in rows}
        return [l for l in leads if l.get("lead_id") not in recent_ids]
    except Exception as e:
        logger.debug("[nurture] filter_recently_nurtured failed: %s — using all", e)
        return leads


def _maybe_weekly_summary() -> None:
    if os.getenv("ENABLE_WEEKLY_SUMMARY", "true").lower() != "true":
        return
    from content_generator.core.ist_dates import today_ist
    if today_ist().weekday() != 0:   # 0 = Monday IST, not the runner's UTC date
        return
    try:
        from content_generator.dashboard.weekly_summary import generate_weekly_summary
        generate_weekly_summary(days=7)
    except Exception as e:
        logger.warning("[scheduler] Weekly summary failed: %s", e)
    try:
        # Auto-refresh brand equity signals (Trends, UGC hashtag, comment
        # sentiment) BEFORE the brief so it reports fresh numbers
        from content_generator.analytics.brand_signals import update_brand_equity_inputs
        update_brand_equity_inputs()
    except Exception as e:
        logger.warning("[scheduler] Brand signals update failed: %s", e)
    try:
        from content_generator.analytics.founder_brief import generate_founder_brief
        generate_founder_brief()
    except Exception as e:
        logger.warning("[scheduler] Founder brief failed: %s", e)


# ── Manual trigger ────────────────────────────────────────────────────────────

def dry_run_asset_report(content: dict) -> dict:
    """Render and gate all nine required surfaces without calling any publisher."""
    import os
    from content_generator.core.editorial_engine import get_valid_assets
    from content_generator.core.publish_bar import quality_block
    from content_generator.core.product_truth import (
        asset_product_truth_findings, featured_product_name, piece_copy_text,
    )
    from content_generator.core.process_match import process_match_findings

    valid = set(get_valid_assets(content))
    reels = content.get("reels") if isinstance(content.get("reels"), list) else []
    stories = content.get("stories") if isinstance(content.get("stories"), dict) else {}
    day = int(content.get("day_number") or 0)
    featured = featured_product_name(content)
    creative_audit = content.get("_creative_audit") if isinstance(content.get("_creative_audit"), dict) else {}
    image_assets = creative_audit.get("image_assets") if isinstance(creative_audit.get("image_assets"), list) else []
    pieces = [
        ("ig_post", "instagram_post", content.get("instagram_post"), True),
        ("ig_story", "stories", stories.get("story_1"), False),
        ("ig_carousel", "carousel", content.get("carousel"), True),
        ("growth_reel", "growth_reel", content.get("growth_reel"), True),
        ("reel_1", "reel_1", reels[0] if reels else content.get("reel_1"), True),
        ("facebook", "facebook_post", content.get("facebook_post"), True),
        ("threads", "threads_post", content.get("threads_post"), True),
        ("linkedin", "linkedin_post", content.get("linkedin_post"), True),
        ("youtube_short", "yt_short", content.get("yt_short"), True),
    ]
    image_platform = {
        "ig_post": "instagram",
        "ig_carousel": "instagram_carousel",
        "facebook": "facebook",
    }
    results = []
    for name, label, piece, schema_required in pieces:
        reasons = []
        if not isinstance(piece, dict) or not piece:
            reasons.append("missing_piece")
        else:
            if schema_required and label not in valid:
                reasons.append("schema_or_brand_gate")
            block = quality_block(piece, label)
            if block:
                reasons.append(str(block))
            findings = asset_product_truth_findings(piece, featured=featured)
            if findings:
                reasons.extend("product_truth:" + str(x.get("reason") or "claim_rejected") for x in findings[:3])
            copy_text = piece_copy_text(piece)
            process_hits = process_match_findings(copy_text, featured=featured)
            if process_hits:
                reasons.extend("process_match:" + str(x.get("reason") or "mismatch") for x in process_hits[:3])

            if name in image_platform:
                platform = image_platform[name]
                candidates = [row for row in image_assets if row.get("platform") == platform]
                if not candidates:
                    reasons.append("missing_rendered_real_photo_asset")
                else:
                    if not any(row.get("jar_verified") for row in candidates):
                        reasons.append("real_jar_provenance_unverified")
                    paths = [row.get("path") for row in candidates if row.get("path") and os.path.exists(row["path"])]
                    if not paths:
                        reasons.append("rendered_image_file_missing")
                    else:
                        from content_generator.creative.rendered_asset_qa import audit_rendered_images
                        qa = audit_rendered_images(paths)
                        if not qa.get("ok"):
                            reasons.append("rendered_asset_qa:" + ";".join(qa.get("issues") or ["failed"]))

            elif name == "ig_story":
                try:
                    from content_generator.publisher.story_copy import resolve_story_copy
                    from content_generator.publisher.product_links import story_link_line
                    from content_generator.creative.cinematic_frame import compose_cinematic_frame
                    from content_generator.creative.rendered_asset_qa import audit_rendered_images
                    from content_generator.creative.story_video import build_story_video
                    from content_generator.publisher.instagram import _static_story_visual_hold
                    story_copy = resolve_story_copy(content, day=day)
                    headline = str(story_copy.get("headline") or "")
                    sub = story_link_line(str(story_copy.get("sub") or ""))
                    story_text = headline + "\n" + sub
                    story_claims = asset_product_truth_findings({"caption": story_text}, featured=featured)
                    if story_claims:
                        reasons.extend("story_product_truth:" + str(x.get("reason") or "claim_rejected") for x in story_claims[:3])
                    story_process = process_match_findings(story_text, featured=featured)
                    if story_process:
                        reasons.extend("story_process_match:" + str(x.get("reason") or "mismatch") for x in story_process[:3])
                    try:
                        from content_generator.rotation import PRODUCTS, pick
                        product = pick(PRODUCTS, day)
                    except Exception:
                        product = featured
                    image_path = compose_cinematic_frame(
                        headline=headline, sub=sub, day=day, idx=9, product=product,
                        width=1080, height=1920, label=f"dry_run_story_day{day}", format_type="story",
                    )
                    if not image_path:
                        from content_generator.creative.real_jar_composer import compose_post_image
                        image_path = compose_post_image(
                            headline=headline, body=sub, day=day, idx=9,
                            width=1080, height=1920, label=f"dry_run_story_day{day}",
                        )
                    if not image_path:
                        reasons.append("story_render_failed")
                    else:
                        qa = audit_rendered_images([image_path])
                        if not qa.get("ok"):
                            reasons.append("story_rendered_asset_qa:" + ";".join(qa.get("issues") or ["failed"]))
                        video_path = build_story_video(
                            image_path=image_path, headline=headline, sub=sub, day=day,
                            label=f"dry_run_story_day{day}", reference_text=story_text,
                        )
                        if not video_path:
                            static_hold = _static_story_visual_hold(image_path)
                            if static_hold:
                                reasons.append("story_visual_gate_hold:" + str(static_hold.get("error") or "score_below_8_or_unavailable"))
                except Exception as exc:
                    reasons.append("story_render_exception:" + type(exc).__name__)

            elif name in {"growth_reel", "reel_1"}:
                try:
                    from content_generator.creative.reel_video import build_reel_video
                    video_path = build_reel_video(piece, day, name)
                    if not video_path:
                        reasons.append("video_render_or_8.0_visual_gate_hold")
                except Exception as exc:
                    reasons.append("video_render_exception:" + type(exc).__name__)

            elif name == "youtube_short":
                try:
                    from content_generator.publisher import youtube
                    from content_generator.creative import visual_gate
                    video_path = youtube._find_video(content)
                    if not video_path:
                        video_path = youtube._create_slideshow_short(content, day)
                    video_passed = False
                    if video_path:
                        verdict = visual_gate.evaluate_video(video_path, None, visual_gate.recent_layouts())
                        video_passed = bool(verdict.get("passed"))
                        if not video_passed:
                            _remember_obstacle("yt_short", "; ".join(verdict.get("reasons") or ["visual_gate_hold"]),
                                                "visual_gate", gate="yt_short_visual_gate")
                            video_path = None
                    if not video_path:
                        try:
                            from content_generator.creative.ken_burns import render_reel
                            video_path = render_reel(piece, day, "yt_short", content.get("date"),
                                                     fast=True, use_broll=False)
                        except Exception as exc:
                            logger.warning("[dry-run] local YouTube Short FFmpeg fallback unavailable: %s",
                                           type(exc).__name__)
                    if video_passed:
                        pass  # the found Short already passed the 8.0 visual gate
                    elif video_path:
                        # Local fallback render: it must pass the same 8.0 gate.
                        verdict = visual_gate.evaluate_video(video_path, None, visual_gate.recent_layouts())
                        if not verdict.get("passed"):
                            reasons.append("youtube_short_visual_gate:" + ";".join(verdict.get("reasons") or ["below_8_or_unavailable"]))
                    else:
                        reasons.append("youtube_short_render_or_8.0_visual_gate_hold")
                except Exception as exc:
                    reasons.append("youtube_short_render_exception:" + type(exc).__name__)

            for raw_url in re.findall(r"https?://[^\s)]+", copy_text):
                clean_url = raw_url.rstrip(".,;!?")
                from urllib.parse import urlsplit, parse_qs
                params = parse_qs(urlsplit(clean_url).query)
                missing = [key for key in ("utm_source", "utm_medium", "utm_campaign") if not params.get(key)]
                if missing:
                    reasons.append("utm_missing:" + ",".join(missing))
                    break

        status = "PASS" if not reasons else "HOLD"
        if reasons:
            _remember_obstacle(label, "; ".join(reasons), "dry_run", gate="dry_run_gate")
        results.append({"piece": name, "status": status, "reasons": reasons})
    return {"dry_run": True, "publishing": False, "pieces": results,
            "passed": sum(1 for row in results if row["status"] == "PASS"),
            "held": sum(1 for row in results if row["status"] != "PASS"),
            "all_passed": all(row["status"] == "PASS" for row in results)}




def run_now(day_number: int = None, dry_run: bool = False) -> dict:
    """Run the full pipeline immediately; dry_run suppresses every outbound action."""
    if dry_run:
        os.environ["DRY_RUN"] = "1"
        os.environ["PUBLISHING_ENABLED"] = "false"
        os.environ["NURTURE_ENABLED"] = "false"
    return run_full_pipeline(day_number=day_number)


# ── APScheduler daemon ────────────────────────────────────────────────────────

def start_scheduler() -> None:
    """
    Start the APScheduler blocking daemon.
    Runs daily at SCHEDULER_HOUR:SCHEDULER_MINUTE IST.
    Requires:  pip install apscheduler
    """
    try:
        from apscheduler.schedulers.blocking import BlockingScheduler
        from apscheduler.triggers.cron import CronTrigger
    except ImportError:
        logger.error(
            "[scheduler] APScheduler not installed.\n"
            "  pip install apscheduler\n"
            "  Then retry."
        )
        return

    hour   = int(os.getenv("SCHEDULER_HOUR",   "6"))
    minute = int(os.getenv("SCHEDULER_MINUTE", "0"))
    tz     = os.getenv("SCHEDULER_TZ", "Asia/Kolkata")

    scheduler = BlockingScheduler(timezone=tz)
    scheduler.add_job(
        run_full_pipeline,
        trigger=CronTrigger(hour=hour, minute=minute, timezone=tz),
        id="daily_content",
        name="Purity Beans daily pipeline",
        misfire_grace_time=600,
        replace_existing=True,
    )

    logger.info(
        "[scheduler] Daemon started — runs daily at %02d:%02d %s",
        hour, minute, tz,
    )
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("[scheduler] Daemon stopped.")


# ── CLI entry point ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    from content_generator import configure
    configure(load_env=True, setup_logging=True)
    from content_generator.providers.llm_router import log_provider_status
    log_provider_status()

    if "--now" in sys.argv:
        import json
        from content_generator.scheduler.slots import slots_enabled, get_current_slot, run_publish_slot
        # --day N regenerates a specific day. run_now/run_full_pipeline have
        # accepted day_number all along; nothing ever parsed it, so the
        # workflow's day_number input was collected and silently discarded —
        # the operator believed a day had been regenerated when it had not.
        _day = None
        if "--day" in sys.argv:
            _i = sys.argv.index("--day")
            if _i + 1 < len(sys.argv):
                try:
                    _day = int(sys.argv[_i + 1])
                except ValueError:
                    sys.exit(f"--day expects an integer, got {sys.argv[_i + 1]!r}")
            else:
                sys.exit("--day requires a number")

        slot = get_current_slot() if slots_enabled() else "generate"
        if slot == "generate":
            _dry = "--dry-run" in sys.argv
            result = run_now(day_number=_day, dry_run=_dry)
            if _dry:
                report = dry_run_asset_report(result)
                print(json.dumps(report, indent=2, ensure_ascii=False))
                if not report["all_passed"]:
                    sys.exit(2)
            else:
                print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            # Publish-only slots are never accepted in dry-run mode.
            if "--dry-run" in sys.argv:
                print(json.dumps({"dry_run": True, "publishing": False,
                                  "error": "dry-run requires slot=generate"}, indent=2))
                sys.exit(2)
            result = run_publish_slot(slot)
            print(json.dumps(result, indent=2, ensure_ascii=False))
    elif "--report" in sys.argv:
        from content_generator.dashboard.reports import print_report
        print_report(days=7)
    elif "--weekly" in sys.argv:
        from content_generator.dashboard.weekly_summary import generate_weekly_summary
        generate_weekly_summary()
    elif "--health" in sys.argv:
        from content_generator.scheduler.health_monitor import get_health_report
        import json
        print(json.dumps(get_health_report(), indent=2))
    elif "--unlock" in sys.argv:
        # Emergency: clear a stuck run lock so next invocation runs
        from content_generator.scheduler.run_lock import RunLock
        RunLock.force_clear()
        print("Run lock cleared.")
    elif "--snapshots" in sys.argv:
        from content_generator.scheduler.snapshot import list_snapshots
        for s in list_snapshots(limit=10):
            print(s)
    else:
        start_scheduler()
