"""6 Dec 2026 audit: a re-introduced '100%' cost reel_1; test renders landed on engine-state."""
from __future__ import annotations

import pytest

from content_generator.core.piece_integrity import ensure_structural_fields
from content_generator.core.product_truth import fssai_scrub, product_truth_findings
from content_generator.core import viral_gate


def test_scrub_rewrites_hundred_percent_before_the_gate():
    piece = {"hook": "Your 100% Arabica jar lists chicory before coffee",
             "frames": [{"on_screen": "100% pure", "spoken": "Real 100 percent coffee"}]}
    ensure_structural_fields(piece, "reel_1")
    blob = str(piece)
    assert "100%" not in blob and "100 percent" not in blob.lower()
    assert "pure Arabica" in piece["hook"]
    assert not product_truth_findings(piece["hook"], featured="Purica")


def test_ban_is_unchanged_literal_hundred_percent_still_fails():
    assert viral_gate.honesty_issues({"caption": "Our jar is 100% pure"})
    assert product_truth_findings("Bold is 100% coffee")


def test_scrub_does_not_launder_untrue_purity():
    # "100% Arabica" on Ultra Blend becomes "pure Arabica", which product truth still rejects.
    piece = {"hook": "Ultra Blend is 100% Arabica"}
    fssai_scrub(piece)
    assert "100%" not in piece["hook"]
    assert product_truth_findings(piece["hook"], featured="Ultra Blend")


def test_judge_feedback_never_carries_a_hundred_percent_hook():
    result = {"overall": 8.4, "weakest": ["hook"], "scores": {},
              "feedback": "Lead with 100% Arabica.",
              "better_hook": "Your 100% Arabica jar lists chicory first"}
    text = viral_gate.feedback_for("reel_1", result)
    assert "100%" not in text


def test_judge_and_rewrite_prompts_carry_no_literal_hundred_percent():
    text = viral_gate.build_prompt("reel_1", {"caption": "x"})
    assert "100%" not in text
    assert "100%" not in viral_gate.feedback_for("reel_1", {"overall": 7, "weakest": [], "scores": {}})


@pytest.mark.usefixtures("strict_viral_bar")
def test_self_reported_viral_score_is_not_trusted():
    from content_generator.core.publish_bar import viral_block
    piece = {"viral_potential": {"overall": 9.2, "weakest": ["hook"]}}
    out = viral_block(piece)
    assert out.startswith("viral readiness gate") and "missing" in out
    assert not viral_block({"viral_potential": {"overall": 9.2, "passed": True, "honesty": []}})


def test_session_cleanup_hook_removes_only_new_images(tmp_path, monkeypatch):
    import types
    import tests.conftest as cf
    creative = tmp_path / "output" / "creative"
    creative.mkdir(parents=True)
    (creative / "keep_2026-12-06.jpg").write_bytes(b"x")
    monkeypatch.setattr(cf, "_CREATIVE_DIR", str(creative))
    session = types.SimpleNamespace(config=types.SimpleNamespace())
    cf.pytest_sessionstart(session)
    (creative / "adaptation_test_2026-12-07.jpg").write_bytes(b"x")
    (creative / "notes.json").write_text("{}")
    cf.pytest_sessionfinish(session, 0)
    assert (creative / "keep_2026-12-06.jpg").exists()
    assert not (creative / "adaptation_test_2026-12-07.jpg").exists()
    assert (creative / "notes.json").exists()


def test_publish_recovery_has_one_shot_generate_backstop():
    import pathlib
    import yaml
    root = pathlib.Path(__file__).resolve().parents[1]
    wf = yaml.safe_load((root / ".github/workflows/publish-recovery.yml").read_text(encoding="utf-8"))
    assert wf["permissions"].get("actions") == "write"
    steps = {s["name"]: s for s in wf["jobs"]["recover"]["steps"]}
    step = steps["Generate backstop (dropped or late daily cron)"]
    assert step.get("continue-on-error") is True
    run = step["run"]
    # one generate, ungated-nothing: normal run, never forced, never dry, only when no pack
    assert "slot=generate -f force_run=false" in run
    assert "force_run=true" not in run and "dry_run" not in run
    assert 'ACTIVE" = "0"' in run and 'DISPATCHED" = "0"' in run
    assert "engine-state" in run
