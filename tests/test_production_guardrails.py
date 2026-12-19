"""Production guardrails (Dec 2026): approval gate, fact bank, dedup,
learning thresholds, formula caps. No publishing, no network."""
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _policy():
    return yaml.safe_load((ROOT / "founder_policies.yaml").read_text(encoding="utf-8"))


def test_autonomous_mode_with_kill_switch_present():
    # Owner decision 19 Dec 2026 superseded approval-first: fully autonomous,
    # 1 idea/day on 5 platforms, safety gates on. Kill switch file must exist.
    pause = json.loads((ROOT / "config/publishing_pause.json").read_text())
    assert pause["paused"] is False
    content = _policy()["content"]
    assert content["auto_publish"] is True
    assert content["autonomous_mode"] is True
    assert content["require_owner_approval"] is False
    assert _policy()["publishing"]["max_daily_posts"]["instagram"] == 1
    assert _policy()["publishing"]["max_daily_posts"]["facebook"] == 1


def test_approval_gate_exact_piece_only(monkeypatch):
    # Approval-first gate still works when re-enabled; autonomous mode is the
    # current policy, so force the switch on for this unit test.
    monkeypatch.setenv("OWNER_APPROVAL_REQUIRED", "true")
    from content_generator.core.approval_gate import (
        filter_to_owner_approved, owner_approved, piece_fingerprint,
    )
    piece = {"caption": "A quiet cup.", "image_url": "jar.png", "hashtags": "#PurityBeans"}
    assert not owner_approved(piece)
    piece["owner_approval"] = {
        "approved": True, "approved_by": "Hiten",
        "approved_at": "2026-12-19T09:30:00+05:30",
        "fingerprint": piece_fingerprint(piece),
    }
    assert owner_approved(piece)
    changed = dict(piece, caption="A different cup.")
    assert not owner_approved(changed)  # edit after approval re-holds the piece
    filtered, kept = filter_to_owner_approved(
        {"instagram_post": piece, "carousel": {"caption": "unapproved"}})
    assert kept == ["instagram_post"]
    assert filtered["carousel"] == {}


def test_verified_fact_bank_omits_unconfirmed():
    from content_generator.core.verified_facts import verified_facts_block
    block = verified_facts_block()
    assert "never invent an anecdote" in block.lower()
    assert "80% Arabica and 20% chicory" in block
    assert "price" in block.lower() and "omit" in block.lower()
    data = json.loads((ROOT / "config/verified_facts.json").read_text())
    assert data["angle_caps"]["chicory_label_angle_max_per_week"] == 1
    assert data["angle_caps"]["comment_a_word_max_per_week"] == 1


def test_brand_block_ratio_confirmed_price_omitted():
    from content_generator.prompts.brand import brand_block
    block = brand_block()
    assert "80% Arabica and 20% chicory" in block
    assert "₹309" not in block
    assert "VERIFIED FACT BANK" in block


def test_formula_caps():
    from content_generator.analytics.hashtag_bank import select_hashtags
    assert 3 <= len(select_hashtags(1).split()) <= 5
    for rel in ("content_generator/prompts/instagram_post.py",
                "content_generator/prompts/carousel.py",
                "content_generator/prompts/reels.py"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "HASHTAG_25" not in text
        assert "40-90" in text
    from config.brand_config import HASHTAG_SETS
    for name, tags in HASHTAG_SETS.items():
        if name == "blog":
            continue
        assert len([t for t in tags.split() if t.startswith("#")]) <= 5, name


def test_distinctness_30_day_cross_platform():
    from content_generator.core import distinctness
    assert distinctness.NOVELTY_DAYS == 30
    content = {"instagram_post": {"hook_line": "Turn the jar around and read the label"}}
    history = [{"label": "threads_post", "surface": "threads", "date": "2026-12-01",
                "hook": "Turn the jar around and read the label",
                "opener": "turn jar around read", "angle": "", "concept": "label_reading",
                "template": ""}]
    collisions = distinctness.find_collisions(content, history)
    assert collisions and collisions[0]["kind"] == "recent_repeat"


def test_learning_thresholds_honest():
    from content_generator.core import learning_engine
    assert learning_engine._MIN_LEARNING_SAMPLES >= 30
    tiny = {"hook": "x", "metrics": {"reach": 12, "likes": 1, "saves": 0}}
    assert not learning_engine._has_meaningful_reach(tiny)
