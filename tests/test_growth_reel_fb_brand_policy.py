from content_generator.core.brand_validator import validate_asset


def test_facebook_growth_reel_uses_non_branded_growth_policy_even_if_track_field_is_missing():
    piece = {
        "caption": (
            "The first cup in a busy home is rarely made the same way twice. "
            "Some people pour hot water first, others stir the coffee into a little "
            "cool water, and everyone has a strong opinion about the right order. "
            "Which method do you use, and what made you stick with it?"
        )
    }
    valid, issues = validate_asset("growth_reel_fb", piece)
    assert valid, issues
    assert not any("Missing required brand facts" in issue for issue in issues)
