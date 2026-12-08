"""Owner override: one-shot, auditable, scoped, and OFF by default."""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from content_generator.core import owner_override as oo  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _reset():
    oo.deactivate()
    yield
    oo.deactivate()


def _piece(editorial=9.0, viral=7.0, **extra):
    piece = {"editorial_score": {"overall": editorial}, "viral": {"overall": viral, "honesty": []},
             "hook": "Real coffee, slowly.", "cta": "Shop at https://p3online.in/?utm_source=x&utm_medium=post&utm_campaign=c"}
    piece.update(extra)
    return piece


# --- default behavior is unchanged -----------------------------------------
def test_off_by_default_nothing_is_waived():
    assert oo.active() is False
    for label in oo.TARGET_PLATFORM:
        assert oo.waived(label) is False
    assert oo.audit_for_platform("linkedin") is None


def test_empty_targets_parse_to_nothing_and_runner_is_a_noop(monkeypatch, capsys):
    from content_generator.scheduler import owner_override_publish as runner
    assert oo.parse_targets("") == [] and oo.parse_targets(" , ;") == []
    monkeypatch.setenv("OWNER_OVERRIDE_TARGETS", "")
    monkeypatch.setattr(runner, "load_pack", lambda *a, **k: pytest.fail("must not load a pack"))
    assert runner.main() == 0
    assert "nothing to do" in capsys.readouterr().out


@pytest.mark.usefixtures("strict_viral_bar")
def test_viral_hold_still_blocks_without_override():
    from content_generator.core.publish_bar import quality_block
    assert "viral" in quality_block(_piece(), "linkedin_post").lower()
    assert quality_block(_piece(), "reel_1")


def test_thresholds_and_ban_unchanged_while_active():
    from content_generator.core import viral_gate
    from content_generator.core.editorial_engine import get_current_pass_score
    oo.activate(["linkedin_post"], "2026-12-04", "owner said so")
    assert viral_gate.PASS_MARK == 9.0
    assert get_current_pass_score() == 8.0
    assert any("100" in why for _rx, why in viral_gate._DISHONEST)
    src = (ROOT / "content_generator/core/owner_override.py").read_text()
    assert "100%" not in src.replace("percent-purity", "")


# --- the waiver is narrow ----------------------------------------------------
@pytest.mark.usefixtures("strict_viral_bar")
def test_waiver_is_scoped_to_named_labels_and_needs_activation():
    from content_generator.core.publish_bar import quality_block
    oo.activate(["linkedin_post"], "2026-12-04", "owner said so")
    assert quality_block(_piece(), "linkedin_post") == ""
    assert quality_block(_piece(), "yt_short") != ""
    assert quality_block(_piece(), "reel_1") != ""
    oo.deactivate()
    assert quality_block(_piece(), "linkedin_post") != ""


def test_ladder_exhausted_piece_is_waived_only_when_named():
    from content_generator.core.publish_bar import quality_block
    held = _piece(ladder_exhausted=True, publish_blocked="ladder_exhausted", held=True)
    assert quality_block(held, "linkedin_post")
    oo.activate(["linkedin_post"], "2026-12-04", "owner said so")
    assert quality_block(held, "linkedin_post") == ""


def test_editorial_floor_is_never_waived():
    from content_generator.core.publish_bar import quality_block
    oo.activate(["reel_1", "linkedin_post", "yt_short"], "2026-12-04", "owner said so")
    for score in (7.9, 5.0):
        assert "8.0" in quality_block(_piece(editorial=score), "reel_1")
    assert quality_block({"viral": {"overall": 9.5}}, "yt_short")  # unmeasured editorial


@pytest.mark.parametrize("bad", [
    "Only 3 jars left, hurry!", "Now 100% pure coffee", "Over 5,000 happy customers",
    "This detox coffee boosts immunity",
])
def test_honesty_screen_and_percent_ban_still_apply(bad):
    oo.activate(["linkedin_post"], "2026-12-04", "owner said so")
    from content_generator.core.publish_bar import quality_block
    block = quality_block(_piece(hook=bad), "linkedin_post")
    assert block and "honesty" in block


def test_product_truth_still_applies_through_asset_gate():
    from content_generator.core.editorial_engine import asset_gate_reason
    oo.activate(["linkedin_post"], "2026-12-04", "owner said so")
    bad = _piece(body="Shop now at https://p3online.in/products/bold")  # no UTM tags
    reason = asset_gate_reason({}, "linkedin_post", bad)
    assert reason.startswith("product truth")
    assert asset_gate_reason({}, "yt_short", _piece()) != ""  # not named -> normal viral hold


# --- activation rules ---------------------------------------------------------
def test_activation_needs_approval_date_and_known_targets():
    with pytest.raises(ValueError):
        oo.activate(["reel_1"], "2026-12-04", "")
    with pytest.raises(ValueError):
        oo.activate(["reel_1"], "", "ok")
    with pytest.raises(ValueError):
        oo.activate(["threads_post"], "2026-12-04", "ok")
    with pytest.raises(ValueError):
        oo.parse_targets("reel_1,story_1")
    assert oo.parse_targets("YouTube, linkedin ,reel_1") == ["linkedin_post", "yt_short", "reel_1"]


# --- audit trail ----------------------------------------------------------------
def test_ledger_publish_log_and_posts_carry_owner_override(tmp_path, monkeypatch):
    from content_generator.publisher import platform_verification as verifier
    from content_generator.publisher import publishing_ledger as ledger
    from content_generator.analytics import platform_learning as learning
    monkeypatch.setattr(verifier, "verify_remote_post",
                        lambda platform, record: {"state": "found", "method": "test", "detail": "ok"})
    monkeypatch.setattr(ledger, "_PATH", tmp_path / "ledger.json")
    monkeypatch.setattr(ledger, "publish_log_path", lambda: tmp_path / "publish_log.json")
    monkeypatch.setattr(learning, "LEDGER_PATH", tmp_path / "ledger.json")
    monkeypatch.setattr(learning, "POSTS_PATH", tmp_path / "posts.json")
    from content_generator.publisher import publish_claim
    monkeypatch.setattr(publish_claim, "acquire", lambda *a, **k: (True, "ref"))
    monkeypatch.setattr(publish_claim, "release", lambda *a, **k: None)
    content = {"date": "2026-12-04", "generation_id": "g", "_asset_metadata": [{"content_id": "c1"}]}

    oo.activate(["linkedin_post"], "2026-12-04", "t291u: post them anyhow")
    res = ledger.publish_with_ledger("linkedin", content, "generate", 337,
                                     lambda: {"success": True, "post_id": "urn:li:share:1", "url": "https://li/1"})
    assert res["success"]
    record = next(iter(json.loads((tmp_path / "ledger.json").read_text())["records"].values()))
    assert record["owner_override"]["reason"] == "owner_override"
    assert record["owner_override"]["approved_by"] == "t291u: post them anyhow"
    assert record["history"][-1]["reason"] == "owner_override"
    log = json.loads((tmp_path / "publish_log.json").read_text())
    assert log[-1]["reason"] == "owner_override" and log[-1]["owner_override"]["label"] == "linkedin_post"
    posts = json.loads((tmp_path / "posts.json").read_text())
    assert posts and posts[-1]["reason"] == "owner_override"
    assert posts[-1]["owner_override"]["approved_by"] == "t291u: post them anyhow"

    # Reconciling again over an existing, unstamped tracker row adds the stamp.
    row = posts[-1]; row.pop("owner_override"); row.pop("reason")
    (tmp_path / "posts.json").write_text(json.dumps(posts))
    learning.reconcile_verified_publications()
    assert json.loads((tmp_path / "posts.json").read_text())[-1]["reason"] == "owner_override"

    # A second publish is deduped by the ledger: no double posting.
    again = ledger.publish_with_ledger("linkedin", content, "generate", 337,
                                       lambda: pytest.fail("must not publish twice"))
    assert again["success"] and again["skipped"]


def test_no_audit_stamp_without_override(tmp_path, monkeypatch):
    from content_generator.publisher import platform_verification as verifier
    from content_generator.publisher import publishing_ledger as ledger
    monkeypatch.setattr(verifier, "verify_remote_post",
                        lambda platform, record: {"state": "found", "method": "t", "detail": "ok"})
    monkeypatch.setattr(ledger, "_PATH", tmp_path / "ledger.json")
    content = {"date": "2026-12-04", "generation_id": "g", "_asset_metadata": [{"content_id": "c1"}]}
    ticket = ledger.begin_attempt(content, "linkedin", "generate", 337)
    record = ledger.finish_attempt(ticket, {"success": True, "post_id": "p"})
    assert "owner_override" not in record


# --- runner ------------------------------------------------------------------------
def test_dated_utm_added_only_to_untagged_store_links():
    from content_generator.scheduler.owner_override_publish import add_dated_utm
    piece = {"tagline": "Visit https://p3online.in.", "cta": "https://p3online.in/?utm_source=a&utm_medium=b&utm_campaign=202510",
             "nested": [{"description": "Shop https://p3online.in/products/x now"}]}
    changed = add_dated_utm(piece, "yt_short", "2026-12-04")
    assert changed == 2
    assert piece["cta"].endswith("utm_campaign=202510")
    assert "utm_campaign=yt_20261204" in piece["tagline"] and piece["tagline"].endswith(".")
    assert "utm_source=youtube" in piece["nested"][0]["description"]


def test_runner_skips_live_labels_and_reports_each(tmp_path, monkeypatch):
    from content_generator.scheduler import owner_override_publish as runner
    pack = {"date": "2026-12-04", "day_number": 337,
            "linkedin_post": _piece(), "yt_short": _piece(), "reels": [_piece()]}
    monkeypatch.setattr(runner, "load_pack", lambda date, ref="": json.loads(json.dumps(pack)))
    from content_generator.core import live_piece_guard
    monkeypatch.setattr(live_piece_guard, "live_labels", lambda content, records=None: {"yt_short"})
    from content_generator.publisher import publishing_ledger
    monkeypatch.setattr(publishing_ledger, "records_for_content_date", lambda d: [])
    seen = []

    def fake(label, content, day, date=""):
        seen.append((label, oo.waived(label), oo.waived("yt_short")))
        return {"success": True, "post_id": f"id-{label}", "url": f"https://x/{label}"}
    monkeypatch.setattr(runner, "_publish_text_or_video", fake)
    monkeypatch.setattr(runner, "_publish_reel", lambda content, day, date, label="reel_1": fake(label, content, day))
    out = runner.run(["linkedin_post", "yt_short", "reel_1"], "2026-12-04", "approved")
    assert out["yt_short"]["skipped"] and "already_live" in out["yt_short"]["error"]
    assert all(s[1] for s in seen)
    assert out["linkedin_post"]["permalink"] == "https://x/linkedin_post"
    assert out["reel_1"]["success"]
    assert [s[0] for s in seen] == ["linkedin_post", "reel_1"]
    assert oo.active() is False  # always deactivated afterwards


def test_runner_refuses_piece_below_editorial_floor(monkeypatch):
    from content_generator.scheduler import owner_override_publish as runner
    pack = {"date": "2026-12-04", "day_number": 337, "linkedin_post": _piece(editorial=7.0)}
    monkeypatch.setattr(runner, "load_pack", lambda date, ref="": pack)
    from content_generator.publisher import publishing_ledger
    monkeypatch.setattr(publishing_ledger, "records_for_content_date", lambda d: [])
    monkeypatch.setattr(runner, "_publish_text_or_video", lambda *a, **k: pytest.fail("must not publish"))
    out = runner.run(["linkedin_post"], "2026-12-04", "approved")
    assert out["linkedin_post"]["success"] is False and "8.0" in out["linkedin_post"]["error"]


def test_reel_path_never_mirrors_to_facebook_or_posts_a_still(monkeypatch):
    from content_generator.scheduler import owner_override_publish as runner, slots
    captured = {}

    def fake_slot(slot, day, content, approved, slot_date, only_asset="", **kw):
        captured.update(kw, slot=slot, only=only_asset)
        return {"result": {"success": True, "media_id": "m1"}}
    monkeypatch.setattr(slots, "_publish_slot_reel", fake_slot)
    import content_generator.core.editorial_engine as ee
    monkeypatch.setattr(ee, "approved_assets", lambda c: {"reel_1": {}})
    res = runner._publish_reel({"date": "2026-12-04"}, 337, "2026-12-04")
    assert res["success"] and captured["mirror_facebook"] is False
    assert captured["allow_image_fallback"] is False and captured["only"] == "reel_1"


def test_pack_ref_must_be_a_commit_id():
    from content_generator.scheduler.owner_override_publish import load_pack
    with pytest.raises(ValueError):
        load_pack("2026-12-04", "main; rm -rf /")


# --- workflow ----------------------------------------------------------------------
def test_workflow_is_dispatch_only_with_empty_default_and_own_concurrency():
    import yaml
    wf = yaml.safe_load((ROOT / ".github/workflows/owner-override-publish.yml").read_text())
    trigger = wf.get("on") or wf.get(True)
    assert list(trigger) == ["workflow_dispatch"]
    assert trigger["workflow_dispatch"]["inputs"]["owner_override_targets"]["default"] == ""
    assert wf["concurrency"]["group"] == "purity-beans-owner-override"
    assert wf["concurrency"]["cancel-in-progress"] is False
    text = (ROOT / ".github/workflows/owner-override-publish.yml").read_text()
    assert "github.event.inputs" in text and "run: echo ${{ github.event.inputs" not in text
    # the chain/recovery workflows stay untouched by this feature
    for name in ("retry-unposted.yml", "publish-recovery.yml"):
        assert "owner_override" not in (ROOT / ".github/workflows" / name).read_text()


def test_workflow_yaml_has_no_duplicate_keys():
    """GitHub rejects a workflow with a duplicate mapping key; PyYAML silently accepts it."""
    import yaml

    class Strict(yaml.SafeLoader):
        pass

    def construct(loader, node, deep=False):
        keys = [loader.construct_object(k, deep=deep) for k, _ in node.value]
        dupes = {k for k in keys if keys.count(k) > 1}
        assert not dupes, f"duplicate workflow keys: {dupes}"
        return yaml.SafeLoader.construct_mapping(loader, node, deep)

    Strict.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, construct)
    yaml.load((ROOT / ".github/workflows/owner-override-publish.yml").read_text(), Strict)
