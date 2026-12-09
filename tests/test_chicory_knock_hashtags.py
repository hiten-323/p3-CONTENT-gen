"""Chicory-knock and category-knock hashtags never reach a posted caption."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

NAMED = ["#NoChicory", "#ChicoryFree", "#CoffeeWithoutChicory", "#CoffeeExposed"]
OTHER = ["#ZeroChicory", "#AntiChicory", "#HiddenChicory", "#SayNoToChicory", "#ChicoryIsAFiller",
         "#ChicoryExposed", "#InstantCoffeeScam"]
OK = ["#Chicory", "#PurityBeans", "#CoffeeTruth", "#CoffeeMyths", "#PureCoffee", "#ReadTheLabel"]


@pytest.mark.parametrize("tag", NAMED + OTHER)
def test_knock_hashtags_are_detected(tag):
    from content_generator.core.knock_hashtags import is_knock_hashtag
    assert is_knock_hashtag(tag)


@pytest.mark.parametrize("tag", OK)
def test_neutral_hashtags_are_not_knocks(tag):
    from content_generator.core.knock_hashtags import is_knock_hashtag
    assert not is_knock_hashtag(tag)


def test_bank_no_longer_offers_the_four_tags_or_zero_chicory():
    from content_generator.analytics import hashtag_bank
    tags = {t.lower() for pool in hashtag_bank.BANK.values() for t in pool}
    for tag in NAMED + ["#ZeroChicory"]:
        assert tag.lower() not in tags
    for day in range(40):
        chosen = hashtag_bank.select_hashtags(day=day).lower()
        for tag in NAMED + ["#zerochicory"]:
            assert tag.lower() not in chosen


def test_strip_removes_only_knock_hashtags():
    from content_generator.core.knock_hashtags import strip_knock_hashtags
    out = strip_knock_hashtags("Read the jar. #PurityBeans #NoChicory #CoffeeIndia\n\n#CoffeeExposed #ChicoryFree")
    assert out == "Read the jar. #PurityBeans #CoffeeIndia"
    same = "Plain copy with no tags."
    assert strip_knock_hashtags(same) == same


def test_instagram_caption_drops_knock_hashtags_from_the_piece():
    from content_generator.publisher.instagram import _assemble_caption
    piece = {"hashtags": "#NoChicory #CoffeeExposed #ChicoryFree #CoffeeWithoutChicory #ZeroChicory"}
    out = _assemble_caption("Turn the jar around.", piece, 342).lower()
    for tag in NAMED + ["#zerochicory"]:
        assert tag.lower() not in out
    assert "#" in out


def test_facebook_message_drops_knock_hashtags():
    from content_generator.publisher.facebook import _build_message
    msg = _build_message({"facebook_post": {"hook": "Read the jar", "body": "Check the label.",
                                            "hashtags": "#PurityBeans #CoffeeExposed #NoChicory"}})
    assert "#PurityBeans" in msg and "Exposed" not in msg and "NoChicory" not in msg


@pytest.mark.parametrize("tag", NAMED)
def test_publish_time_check_blocks_knock_hashtags_in_posted_text(tag):
    from content_generator.core.publish_truth_gate import live_copy_issues
    issues = live_copy_issues(f"Turn the jar around. #PurityBeans {tag}", "instagram", "instagram_post")
    assert any("knocks chicory" in i for i in issues)


def test_publish_time_check_passes_clean_hashtags():
    from content_generator.core.publish_truth_gate import live_copy_issues
    assert live_copy_issues("Turn the jar around. #PurityBeans #CoffeeTruth", "instagram", "instagram_post") == []


def test_snapshot_text_is_checked_too():
    from content_generator.core import publish_truth_gate as g
    content = {"featured_product": "Purista",
               "instagram_post": {"hook": "Turn the jar", "caption": "Turn the jar around. #CoffeeExposed"}}
    res = g.check(content, "instagram", "morning", asset="instagram_post")
    assert res["allowed"] is False and any("knocks chicory" in i for i in res["issues"])
