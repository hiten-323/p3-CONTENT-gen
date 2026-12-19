"""YouTube Agent integration: hooks, package lint, triage, fact bank.

Drafts/diagnostics only -- no publishing, no network, no credentials.
"""
import json
from pathlib import Path

from content_generator.core import youtube_agent as yt

ROOT = Path(__file__).resolve().parents[1]


def test_five_hooks_distinct_formulas_scored_best_first():
    hooks = yt.generate_hooks(product="Ultra Blend")
    assert len(hooks) == 5
    assert len({h["formula"] for h in hooks}) == 5
    assert [h["score"] for h in hooks] == sorted(
        (h["score"] for h in hooks), reverse=True)
    assert all(h["heuristic"] for h in hooks)
    assert not any("70/30" in h["hook"] or "70%" in h["hook"] for h in hooks)


def test_hook_scoring_penalises_banned_opener_and_hype():
    good = yt.score_hook("Read the jar label before your next cup")
    bad = yt.score_hook("Did you know this amazing secret is shocking")
    assert good["score"] > bad["score"]


def test_select_best_hook_has_rationale():
    out = yt.select_best_hook(product="Purica")
    assert out["selected"]["hook"]
    assert "Heuristic only" in out["rationale"]
    assert len(out["alternatives"]) == 4


def test_package_lint_catches_truncation_duplication_vagueness():
    ok = yt.lint_package("Freeze-dried vs agglomerated coffee #Shorts",
                         "TASTE THE PROCESS")
    assert ok["ok"], ok
    bad = yt.lint_package(
        "Amazing best coffee ever you will love this secret trick today now",
        "Amazing best coffee ever you will love")
    assert not bad["ok"]
    joined = " ".join(bad["issues"])
    assert "truncates" in joined and "duplicates" in joined
    assert "vague" in joined and "#Shorts" in joined


def test_fact_bank_80_20_and_no_70_30():
    assert yt.fact_compliance_issues(yt.ULTRA_BLEND_FACT) == []
    assert any("70/30" in i for i in
               yt.fact_compliance_issues("Ultra Blend is 70/30 coffee"))
    assert any("pure" in i for i in
               yt.fact_compliance_issues("Ultra Blend is pure coffee"))
    assert yt.fact_compliance_issues("Comment LABEL for the guide")
    assert yt.fact_compliance_issues("#a #b #c #d #e #f")
    seo = yt.seo_package("Ultra Blend")
    assert "80% Arabica and 20% chicory" in seo["description"]
    assert "70" not in seo["description"]
    assert len(seo["hashtags"]) <= 5
    # The repo fact bank itself still locks 80/20.
    facts = json.loads((ROOT / "config/verified_facts.json").read_text())
    assert any("80% Arabica and 20% chicory" in f for f in facts["confirmed"])


def test_comment_triage_drafts_only_never_auto_posts():
    out = yt.triage_comments([
        {"author": "a", "text": "How much chicory is in Ultra Blend?"},
        {"author": "b", "text": "Where can I buy this? price please"},
        {"author": "c", "text": "earn money crypto https://example.invalid"},
        {"author": "d", "text": "Love this, tasty cup!"},
    ])
    assert out["drafts_only"] is True
    q = out["piles"]["question"][0]
    assert "80% Arabica and 20% chicory" in q["draft_reply"]
    assert "₹" not in out["piles"]["buying"][0]["draft_reply"]
    assert out["piles"]["spam"][0]["draft_reply"] is None
    for pile in out["piles"].values():
        for item in pile:
            assert item["auto_post"] is False and item["drafts_only"] is True


def test_weekly_plan_one_idea_per_day_chicory_cap():
    plan = yt.weekly_plan(["chicory label story", "chicory again"])
    assert len(plan["days"]) == 7 and plan["one_idea_per_day"]
    assert plan["chicory_label_cap_per_week"] == 1
    assert "hold" in plan["days"][1]["idea"]


def test_virality_rank_uses_supplied_data_only():
    out = yt.virality_rank([
        {"channel": "A", "title": "hit", "views": 1000,
         "channel_median_views": 100},
        {"channel": "B", "title": "unknown", "views": None},
    ])
    assert out["ranked"][0]["multiple_over_median"] == 10.0
    assert out["excluded"] and "not estimated" in out["excluded"][0]["reason"]


def test_edit_shorts_retention_chapters_helpers():
    segs = [
        {"start_s": 0, "end_s": 4, "text": "um read the jar label"},
        {"start_s": 4, "end_s": 20, "text": "steam"},
        {"start_s": 20, "end_s": 40, "text": "the pour tells the story here"},
    ]
    actions = {c["action"] for c in yt.edit_decision_list(segs)}
    assert "trim_filler" in actions and "cut_dead_air" in actions
    assert yt.shorts_candidates(segs)
    audit = yt.retention_audit([
        {"t_s": 0, "retention_pct": 100}, {"t_s": 3, "retention_pct": 60},
        {"t_s": 10, "retention_pct": 55}])
    assert audit["biggest_drop_pct_points"] == 40.0
    assert yt.retention_audit([])["ok"] is False
    assert yt.chapters(segs)["chapters"] == []  # Shorts-first stub
    assert yt.chapters(
        [{"start_s": 65, "title": "Pour"}], long_form=True
    )["chapters"][0] == "0:00 Intro"


def test_enrich_attaches_diagnostics_without_mutating_publishable_fields():
    piece = {"product": "Ultra Blend", "hook": "Read the jar label first",
             "title": "Ultra Blend ratio, on the jar #Shorts",
             "cover_text": "READ THE RATIO",
             "description": yt.ULTRA_BLEND_FACT}
    before = {k: piece[k] for k in ("title", "description", "hook")}
    yt.enrich_yt_short(piece, "Ultra Blend")
    assert {k: piece[k] for k in before} == before
    agent = piece["youtube_agent"]
    assert agent["drafts_only"] and agent["approval_required"]
    assert agent["fact_compliance_issues"] == []
    assert agent["package_lint"]["ok"], agent["package_lint"]


def test_prompt_block_keeps_guardrails():
    block = yt.prompt_block("Ultra Blend")
    assert "80% Arabica" in block and "superseded ratio" in block
    assert "owner approval" in block and "comment-a-word" in block
