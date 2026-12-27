"""Per-platform metrics collection and compounding next-day adaptation.

Design invariants (matching ENGINE.md & weekly.py):
- Collects real post metrics read-only from live platforms (Instagram, Facebook,
  LinkedIn, and Threads/YouTube when enabled); never blocks or fails daily
  publishing if an insights endpoint returns 400/403/timeout.
- Never stores or prints credentials or unredacted secrets.
- Honest learning gate: collects metrics and ranks candidates visibly every day,
  but stays strictly in `collect_only` mode (never auto-steers idea/variant
  selection) until `LEARNING_MIN_SAMPLES` (30) eligible samples exist.
- Once >= 30 eligible samples exist, ranks safe non-duplicate ideas with UCB1
  (exploit high-performing patterns while exploring under-tested angles) and
  applies each platform's winning native engagement closer (all facts-checked).
"""
from __future__ import annotations

import json
import math
import re
import urllib.error
import urllib.parse
from datetime import date, datetime, timedelta, timezone

from . import facts
from .adapters import PLATFORMS
from .core import DEDUP_SIMILARITY, Idea, hook_similarity
from .publishers import Publisher
from .weekly import (LEARNING_MIN_SAMPLES, effective_metrics_status,
                     learning_status)

IST = timezone(timedelta(hours=5, minutes=30))
_GRAPH = Publisher._GRAPH

PATTERN_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("ratio_truth", ("chicory", "80%", "20%", "ultra blend", "ratio", "split")),
    ("process_reveal", ("freeze-dried", "freeze-dry", "purista", "purica", "process", "agglomerated")),
    ("coffee_contrast", ("robusta", "arabica", "bold", "prima", "bean")),
    ("b2b_trade", ("distributor", "retailer", "stock", "store", "office", "pantry", "dm")),
    ("affiliate_math", ("affiliate", "creator code", "15%", "10%")),
)


# Brand and company names are not topic signals. "Purity Beans" contains
# "bean", and "Pure Pantry Provisions" contains "pantry"; matching those
# labelled engine/B2B copy as coffee_contrast or trade copy.
_NAME_NOISE = re.compile(r"\bpurity\s+beans\b|\bpure\s+pantry\s+provisions\b", re.I)


def classify_pattern(hook: str, body: str = "") -> str:
    """Deterministically group an idea into a reusable messaging pattern."""
    blob = _NAME_NOISE.sub(" ", f"{hook} {body}").lower()
    # An explicit affiliate/creator-code or trade invitation wins over incidental process
    # words ("freeze-dried") or a "store link" mention. Broad words such as
    # "store", "stock" and "pantry" stay in the later b2b rule only.
    if "affiliate" in blob or "creator code" in blob:
        return "affiliate_math"
    if any(kw in blob for kw in ("distributor", "retailer", "dm")):
        return "b2b_trade"
    for pattern, keywords in PATTERN_RULES:
        if pattern in ("affiliate_math", "b2b_trade"):
            continue
        if any(kw in blob for kw in keywords):
            return pattern
    return "brand_clarity"


def ensure_learning_state(state: dict) -> dict:
    """Initialize state['learning'] in place without breaking old schemas."""
    learning = state.get("learning")
    if not isinstance(learning, dict):
        learning = {}
        state["learning"] = learning
    if not isinstance(learning.get("samples"), dict):
        learning["samples"] = {}
    if not isinstance(learning.get("platforms"), dict):
        learning["platforms"] = {}
    if not isinstance(learning.get("last_collected_at"), str):
        learning["last_collected_at"] = ""
    if not isinstance(learning.get("notes"), list):
        learning["notes"] = []
    return learning


def engagement_score(sample: dict) -> float:
    """Weighted viral/compounding score emphasizing saves, shares & comments."""
    reach = float(sample.get("reach") or 0)
    likes = float(sample.get("likes") or 0)
    comments = float(sample.get("comments") or 0)
    saves = float(sample.get("saves") or 0)
    shares = float(sample.get("shares") or 0)
    return round(reach * 0.05 + likes * 1.0 + comments * 3.0 + saves * 4.0 + shares * 5.0, 2)


def _norm_url_path(url: str) -> str:
    parsed = urllib.parse.urlsplit(str(url or "").strip())
    return parsed.path.rstrip("/").lower()


def _parse_fb_post_id(url: str) -> str:
    m = re.search(r"facebook\.com/([^/?#]+)/posts/([^/?#]+)", str(url or ""), re.I)
    if not m:
        return ""
    return f"{m.group(1)}_{m.group(2)}"


def _parse_li_urn(url: str) -> str:
    m = re.search(r"linkedin\.com/feed/update/([^/?#]+)", str(url or ""), re.I)
    return urllib.parse.unquote(m.group(1)) if m else ""


def _parse_yt_id(url: str) -> str:
    m = re.search(r"youtube\.com/shorts/([^/?#]+)", str(url or ""), re.I)
    return m.group(1) if m else ""


def _sample_pattern(day_rec: dict, sample_existing: dict | None) -> str:
    idea = day_rec.get("idea") if isinstance(day_rec.get("idea"), dict) else {}
    if isinstance(sample_existing, dict) and sample_existing.get("pattern"):
        return str(sample_existing["pattern"])
    if idea.get("pattern"):
        return str(idea["pattern"])
    return classify_pattern(str(idea.get("hook") or ""), str(idea.get("body") or ""))


def _upsert_sample(learning: dict, *, day_iso: str, platform: str,
                   day_rec: dict, piece: dict, metrics: dict,
                   collected_at: str) -> None:
    key = f"{day_iso}|{platform}"
    prev = learning["samples"].get(key)
    idea = day_rec.get("idea") if isinstance(day_rec.get("idea"), dict) else {}
    has_real_metrics = bool(metrics) and any(
        k in metrics for k in ("likes", "comments", "reach", "saves", "shares", "views"))
    sample = {
        "day": day_iso,
        "platform": platform,
        "idea_id": str(idea.get("idea_id") or ""),
        "pattern": _sample_pattern(day_rec, prev),
        "variant": str(piece.get("variant") or (prev or {}).get("variant") or ""),
        "hook": str(idea.get("hook") or ""),
        "state": str(piece.get("state") or ""),
        "url": str(piece.get("url") or ""),
        "reach": int(metrics.get("reach") or 0),
        "likes": int(metrics.get("likes") or 0),
        "comments": int(metrics.get("comments") or 0),
        "saves": int(metrics.get("saves") or 0),
        "shares": int(metrics.get("shares") or 0),
        "collected_at": collected_at,
    }
    sample["score"] = engagement_score(sample)
    if sample["state"] not in ("published", "link_verified"):
        sample["metrics_status"] = "held"
    elif has_real_metrics or (
            isinstance(prev, dict)
            and prev.get("state") in ("published", "link_verified")
            and effective_metrics_status(prev) == "ok"):
        sample["metrics_status"] = "ok"
    else:
        sample["metrics_status"] = "pending_metrics"  # never fake missing metrics as zero-signal
    learning["samples"][key] = sample


def _fb_page_auth(fb_token: str, page_id: str, get_fn) -> dict:
    auth = {"Authorization": f"Bearer {fb_token}"}
    if not fb_token or not page_id:
        return auth
    try:
        rows = (get_fn(f"{_GRAPH}/me/accounts", {"fields": "id,access_token"}, auth)
                or {}).get("data") or []
        for row in rows:
            if isinstance(row, dict) and str(row.get("id") or "") == page_id and row.get("access_token"):
                return {"Authorization": f"Bearer {row['access_token']}"}
    except Exception:
        pass
    try:
        got = get_fn(f"{_GRAPH}/{page_id}", {"fields": "access_token"}, auth) or {}
        if got.get("access_token"):
            return {"Authorization": f"Bearer {got['access_token']}"}
    except Exception:
        pass
    return auth


def _collect_ig(targets: list[tuple[str, dict, dict]], env: dict, get_fn,
                notes: list[str]) -> dict[str, dict]:
    token = str(env.get("INSTAGRAM_ACCESS_TOKEN") or "").strip()
    fb_token = str(env.get("FACEBOOK_PAGE_ACCESS_TOKEN") or "").strip()
    if not token and not fb_token:
        return {}
    pub = Publisher(env=env, get_transport=get_fn)
    ig_auth = {"Authorization": f"Bearer {token or fb_token}"}
    cand_pairs = pub._instagram_account_candidates(ig_auth)
    acct = str(env.get("INSTAGRAM_ACCOUNT_ID") or "").strip()
    if acct.isdigit():
        cand_pairs = [(acct, token or fb_token, ig_auth)] + cand_pairs
    media_rows: list[dict] = []
    win_auth = ig_auth
    for cid, _ctok, cauth in cand_pairs:
        if not cid.isdigit():
            continue
        try:
            res = get_fn(
                f"{_GRAPH}/{cid}/media",
                {"fields": "id,permalink,like_count,comments_count", "limit": "25"},
                cauth,
            )
            rows = res.get("data") if isinstance(res, dict) else None
            if isinstance(rows, list) and rows:
                media_rows = [r for r in rows if isinstance(r, dict)]
                win_auth = cauth
                break
        except Exception:
            continue
    if not media_rows:
        notes.append("ig_metrics_unavailable")
        return {}
    by_path = {_norm_url_path(r.get("permalink", "")): r for r in media_rows if r.get("permalink")}
    out: dict[str, dict] = {}
    for day_iso, _rec, piece in targets:
        row = by_path.get(_norm_url_path(piece.get("url", "")))
        if not row:
            continue
        metrics = {
            "likes": int(row.get("like_count") or 0),
            "comments": int(row.get("comments_count") or 0),
            "reach": 0,
            "saves": 0,
            "shares": 0,
        }
        mid = str(row.get("id") or "")
        if mid:
            try:
                ins = get_fn(
                    f"{_GRAPH}/{mid}/insights",
                    {"metric": "reach,saved,shares"},
                    win_auth,
                )
                for item in (ins.get("data") or []) if isinstance(ins, dict) else []:
                    name = "saves" if item.get("name") == "saved" else item.get("name")
                    vals = item.get("values") or []
                    val = int((vals[0] or {}).get("value") or 0) if vals and isinstance(vals[0], dict) else 0
                    if name in metrics:
                        metrics[name] = val
            except Exception:
                notes.append("ig_insights_degraded")
        out[day_iso] = metrics
    return out


def _collect_fb(targets: list[tuple[str, dict, dict]], env: dict, get_fn,
                notes: list[str]) -> dict[str, dict]:
    token = str(env.get("FACEBOOK_PAGE_ACCESS_TOKEN") or "").strip()
    if not token:
        return {}
    page_id = str(env.get("FACEBOOK_PAGE_ID") or "").strip()
    if not page_id and targets:
        fb_id = _parse_fb_post_id(targets[0][2].get("url", ""))
        if "_" in fb_id:
            page_id = fb_id.split("_", 1)[0]
    auth = _fb_page_auth(token, page_id, get_fn)
    out: dict[str, dict] = {}
    for day_iso, _rec, piece in targets:
        fb_post_id = _parse_fb_post_id(piece.get("url", ""))
        if not fb_post_id:
            continue
        try:
            data = get_fn(
                f"{_GRAPH}/{fb_post_id}",
                {"fields": "reactions.summary(total_count),comments.summary(total_count),shares"},
                auth,
            ) or {}
            metrics = {
                "likes": int(((data.get("reactions") or {}).get("summary") or {}).get("total_count") or 0),
                "comments": int(((data.get("comments") or {}).get("summary") or {}).get("total_count") or 0),
                "shares": int((data.get("shares") or {}).get("count") or 0),
                "reach": 0,
                "saves": 0,
            }
            try:
                ins = get_fn(
                    f"{_GRAPH}/{fb_post_id}/insights",
                    {"metric": "post_impressions_unique"},
                    auth,
                ) or {}
                rows = ins.get("data") or []
                if rows and isinstance(rows[0], dict):
                    vals = rows[0].get("values") or []
                    if vals and isinstance(vals[0], dict):
                        metrics["reach"] = int(vals[0].get("value") or 0)
            except Exception:
                notes.append("fb_insights_degraded")
            out[day_iso] = metrics
        except Exception:
            notes.append("fb_metrics_unavailable")
    return out


def _collect_li(targets: list[tuple[str, dict, dict]], env: dict, get_fn,
                notes: list[str]) -> dict[str, dict]:
    token = str(env.get("LINKEDIN_ACCESS_TOKEN") or "").strip()
    if not token:
        return {}
    auth = {"Authorization": f"Bearer {token}", "X-Restli-Protocol-Version": "2.0.0"}
    out: dict[str, dict] = {}
    for day_iso, _rec, piece in targets:
        urn = _parse_li_urn(piece.get("url", ""))
        if not urn:
            continue
        try:
            encoded = urllib.parse.quote(urn, safe="")
            data = get_fn(f"https://api.linkedin.com/v2/socialActions/{encoded}", {}, auth) or {}
            likes = int((data.get("likesSummary") or {}).get("totalLikes") or 0)
            comments = int((data.get("commentsSummary") or {}).get("totalFirstLevelComments") or 0)
            out[day_iso] = {"likes": likes, "comments": comments, "shares": 0, "saves": 0, "reach": 0}
        except Exception:
            notes.append("li_metrics_unavailable")
    return out


def _collect_threads(targets: list[tuple[str, dict, dict]], env: dict, get_fn,
                     notes: list[str]) -> dict[str, dict]:
    token = str(env.get("THREADS_ACCESS_TOKEN") or "").strip()
    if not token:
        return {}
    auth = {"Authorization": f"Bearer {token}"}
    try:
        res = get_fn(
            "https://graph.threads.net/v1.0/me/threads",
            {"fields": "id,permalink"},
            auth,
        ) or {}
        by_path = {_norm_url_path(r.get("permalink", "")): r for r in (res.get("data") or []) if isinstance(r, dict)}
    except Exception:
        notes.append("threads_metrics_unavailable")
        return {}
    out: dict[str, dict] = {}
    for day_iso, _rec, piece in targets:
        row = by_path.get(_norm_url_path(piece.get("url", "")))
        if not row or not row.get("id"):
            continue
        try:
            ins = get_fn(
                f"https://graph.threads.net/v1.0/{row['id']}/insights",
                {"metric": "views,likes,replies,reposts,quotes"},
                auth,
            ) or {}
            m = {"reach": 0, "likes": 0, "comments": 0, "shares": 0, "saves": 0}
            for item in ins.get("data") or []:
                vals = item.get("values") or []
                v = int((vals[0] or {}).get("value") or 0) if vals and isinstance(vals[0], dict) else 0
                name = item.get("name")
                if name == "views":
                    m["reach"] = v
                elif name == "likes":
                    m["likes"] = v
                elif name == "replies":
                    m["comments"] = v
                elif name in ("reposts", "quotes"):
                    m["shares"] += v
            out[day_iso] = m
        except Exception:
            notes.append("threads_insights_degraded")
    return out


def _collect_yt(targets: list[tuple[str, dict, dict]], env: dict, get_fn,
                notes: list[str]) -> dict[str, dict]:
    token = str(env.get("YOUTUBE_ACCESS_TOKEN") or "").strip()
    if not token:
        pub = Publisher(env=env)
        if pub._can_refresh_youtube():
            try:
                token = pub._refresh_youtube_token()
            except Exception:
                notes.append("yt_token_refresh_failed")
                return {}
    if not token:
        return {}
    auth = {"Authorization": f"Bearer {token}"}
    out: dict[str, dict] = {}
    for day_iso, _rec, piece in targets:
        vid = _parse_yt_id(piece.get("url", ""))
        if not vid:
            continue
        try:
            res = get_fn(
                "https://www.googleapis.com/youtube/v3/videos",
                {"part": "statistics", "id": vid},
                auth,
            ) or {}
            items = res.get("items") or []
            if items and isinstance(items[0], dict):
                st = items[0].get("statistics") or {}
                out[day_iso] = {
                    "reach": int(st.get("viewCount") or 0),
                    "likes": int(st.get("likeCount") or 0),
                    "comments": int(st.get("commentCount") or 0),
                    "shares": 0,
                    "saves": 0,
                }
        except Exception:
            notes.append("yt_metrics_unavailable")
    return out


_COLLECTORS = {
    "instagram": _collect_ig,
    "facebook": _collect_fb,
    "linkedin": _collect_li,
    "threads": _collect_threads,
    "youtube_shorts": _collect_yt,
}


def collect_live_metrics(state: dict, *, env: dict | None = None,
                         get_transport=None, days_back: int = 30,
                         as_of: date | None = None) -> dict:
    """Fetch read-only engagement metrics for recent live posts across all platforms."""
    learning = ensure_learning_state(state)
    active_env = dict(env or {})
    get_fn = get_transport or Publisher._https_get
    ref_day = as_of or datetime.now(IST).date()
    cutoff = ref_day - timedelta(days=days_back)
    collected_at = datetime.now(IST).isoformat()
    notes: list[str] = []

    by_platform: dict[str, list[tuple[str, dict, dict]]] = {p: [] for p in PLATFORMS}
    for day_iso, day_rec in sorted(state.get("days", {}).items()):
        try:
            d = date.fromisoformat(day_iso)
        except ValueError:
            continue
        if d < cutoff or d > ref_day:
            continue
        pieces = day_rec.get("pieces") if isinstance(day_rec, dict) else None
        if not isinstance(pieces, dict):
            continue
        for plat, piece in pieces.items():
            if plat not in by_platform or not isinstance(piece, dict):
                continue
            if piece.get("state") not in ("published", "link_verified"):
                continue
            url = str(piece.get("url") or "")
            if not url.startswith("https://"):
                continue
            by_platform[plat].append((day_iso, day_rec, piece))
            # Ensure every live post is registered in learning.samples even before insights return
            if f"{day_iso}|{plat}" not in learning["samples"]:
                _upsert_sample(learning, day_iso=day_iso, platform=plat,
                               day_rec=day_rec, piece=piece, metrics={},
                               collected_at=collected_at)

    updated = 0
    for plat, targets in by_platform.items():
        if not targets:
            continue
        fn = _COLLECTORS.get(plat)
        if fn is None:
            continue
        found = fn(targets, active_env, get_fn, notes)
        for day_iso, day_rec, piece in targets:
            if day_iso in found:
                _upsert_sample(learning, day_iso=day_iso, platform=plat,
                               day_rec=day_rec, piece=piece,
                               metrics=found[day_iso], collected_at=collected_at)
                updated += 1

    learning["last_collected_at"] = collected_at
    learning["notes"] = list(dict.fromkeys(notes))[:20]
    rebuild_platform_profiles(state)
    return {"updated": updated, "notes": learning["notes"]}


def _summarize_samples(samples: list[dict]) -> dict:
    gate = learning_status(samples)
    pattern_agg: dict[str, dict] = {}
    variant_agg: dict[str, dict] = {}
    for s in samples:
        if effective_metrics_status(s) != "ok":
            # Metrics not collected (or legacy all-zero with no status):
            # do not treat as zero-performance evidence.
            continue
        pat = str(s.get("pattern") or "brand_clarity")
        sc = float(s.get("score") or engagement_score(s))
        rch = float(s.get("reach") or 0)
        row = pattern_agg.setdefault(pat, {"count": 0, "total_score": 0.0, "total_reach": 0.0})
        row["count"] += 1
        row["total_score"] += sc
        row["total_reach"] += rch
        var = str(s.get("variant") or "")
        vrow = variant_agg.setdefault(var, {"count": 0, "total_score": 0.0})
        vrow["count"] += 1
        vrow["total_score"] += sc

    pattern_stats = {
        pat: {
            "count": v["count"],
            "avg_score": round(v["total_score"] / v["count"], 2),
            "avg_reach": round(v["total_reach"] / v["count"], 1),
        }
        for pat, v in pattern_agg.items()
    }
    top_patterns = sorted(
        pattern_stats,
        key=lambda k: (pattern_stats[k]["avg_score"], pattern_stats[k]["count"]),
        reverse=True,
    )
    variant_stats = {
        var: {"count": v["count"], "avg_score": round(v["total_score"] / v["count"], 2)}
        for var, v in variant_agg.items()
    }
    non_empty_vars = [v for v in variant_stats if v]
    best_variant = (
        max(non_empty_vars, key=lambda v: (variant_stats[v]["avg_score"], variant_stats[v]["count"]))
        if non_empty_vars else ""
    )
    return {
        **gate,
        "total_samples": len(samples),
        "pattern_stats": pattern_stats,
        "top_patterns": top_patterns,
        "variant_stats": variant_stats,
        "best_variant": best_variant,
    }


def rebuild_platform_profiles(state: dict) -> dict:
    """Recompute per-platform and overall learning profiles from persisted samples."""
    learning = ensure_learning_state(state)
    all_samples = [s for s in learning["samples"].values() if isinstance(s, dict)]
    profiles: dict[str, dict] = {}
    for plat in PLATFORMS:
        plat_samples = [s for s in all_samples if s.get("platform") == plat]
        profiles[plat] = _summarize_samples(plat_samples)
    profiles["overall"] = _summarize_samples(all_samples)
    learning["platforms"] = profiles
    return profiles


def _ucb_score(pattern: str, pattern_stats: dict, total_samples: int,
               explore_c: float) -> float:
    stat = pattern_stats.get(pattern)
    if not stat or not stat.get("count"):
        return 1e6 + explore_c  # explore unseen verified patterns once eligible
    mean = float(stat.get("avg_score") or 0.0)
    count = int(stat["count"])
    bonus = explore_c * math.sqrt(math.log(max(total_samples, 1) + 1.0) / count)
    return round(mean + bonus, 4)


def select_next_idea(day: date, candidates: list[Idea],
                     history_hooks: list[str],
                     learning_state: dict | None,
                     *, explore_c: float = 12.0) -> tuple[Idea | None, dict]:
    """Select the next safe, non-duplicate idea using honest learning gates."""
    safe: list[Idea] = []
    for cand in candidates:
        if any(hook_similarity(cand.hook, h) >= DEDUP_SIMILARITY for h in history_hooks):
            continue
        if facts.validate_text(f"{cand.hook}\n\n{cand.body}"):
            continue
        safe.append(cand)
    if not safe:
        return None, {"mode": "no_safe_idea", "eligible_samples": 0,
                      "min_samples": LEARNING_MIN_SAMPLES}

    profiles = (learning_state or {}).get("platforms") if isinstance(learning_state, dict) else None
    overall = (profiles or {}).get("overall") if isinstance(profiles, dict) else None
    if not isinstance(overall, dict):
        all_samples = list(((learning_state or {}).get("samples") or {}).values()) \
            if isinstance(learning_state, dict) else []
        overall = _summarize_samples([s for s in all_samples if isinstance(s, dict)])

    may_steer = bool(overall.get("may_steer_generation"))
    if not may_steer:
        chosen = safe[0]
        return chosen, {
            "mode": str(overall.get("mode") or "collect_only"),
            "eligible_samples": int(overall.get("eligible_samples") or 0),
            "min_samples": int(overall.get("min_samples") or LEARNING_MIN_SAMPLES),
            "selected_pattern": classify_pattern(chosen.hook, chosen.body),
            "top_patterns": list(overall.get("top_patterns") or []),
            "steered": False,
        }

    pattern_stats = overall.get("pattern_stats") or {}
    total = int(overall.get("total_samples") or 0)
    scored = [
        (_ucb_score(classify_pattern(c.hook, c.body), pattern_stats, total, explore_c), idx, c)
        for idx, c in enumerate(safe)
    ]
    # Highest UCB score wins; break ties deterministically by original priority order
    best_score, _idx, chosen = max(scored, key=lambda item: (item[0], -item[1]))
    return chosen, {
        "mode": "eligible",
        "eligible_samples": int(overall.get("eligible_samples") or 0),
        "min_samples": int(overall.get("min_samples") or LEARNING_MIN_SAMPLES),
        "selected_pattern": classify_pattern(chosen.hook, chosen.body),
        "selected_ucb": best_score,
        "top_patterns": list(overall.get("top_patterns") or []),
        "steered": True,
    }


def choose_platform_variant(platform: str, pattern: str,
                            learning_state: dict | None) -> str:
    """Return learned closer variant once platform clears 30 eligible samples."""
    profiles = (learning_state or {}).get("platforms") if isinstance(learning_state, dict) else None
    prof = (profiles or {}).get(platform) if isinstance(profiles, dict) else None
    if not isinstance(prof, dict) or not prof.get("may_steer_generation"):
        return ""
    best = str(prof.get("best_variant") or "")
    if best:
        return best
    if pattern == "b2b_trade":
        return "b2b_dm"
    if pattern == "ratio_truth":
        return "save_ratio"
    if platform in ("instagram", "facebook", "youtube_shorts"):
        return "choice_debate"
    return "question"


def format_learning_summary(state: dict, selection_meta: dict | None = None) -> list[str]:
    """Concise zero-secret learning report lines for daily markdown & stdout."""
    learning = ensure_learning_state(state)
    profiles = learning.get("platforms") or rebuild_platform_profiles(state)
    overall = profiles.get("overall") or {}
    pending = int(overall.get("pending_metrics_samples") or 0)
    lines = [
        f"Learning: mode={overall.get('mode', 'collect_only')} " 
        f"eligible={overall.get('eligible_samples', 0)}/{overall.get('min_samples', LEARNING_MIN_SAMPLES)} " 
        f"samples={overall.get('total_samples', 0)} pending_metrics={pending}"
    ]
    if selection_meta:
        lines.append(
            f"Adaptation: pattern={selection_meta.get('selected_pattern', '')} "
            f"steered={bool(selection_meta.get('steered'))}"
        )
    for plat in PLATFORMS:
        p = profiles.get(plat) or {}
        top = ",".join((p.get("top_patterns") or [])[:2]) or "-"
        lines.append(
            f"  * {plat}: mode={p.get('mode', 'collect_only')} " 
            f"eligible={p.get('eligible_samples', 0)}/{p.get('min_samples', LEARNING_MIN_SAMPLES)} " 
            f"samples={p.get('total_samples', 0)} pending={int(p.get('pending_metrics_samples') or 0)} top_patterns={top}"
        )
    return lines
