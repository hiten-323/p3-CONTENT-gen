"""Keep the authentic jar visually dominant without overlapping the copy safe zone."""


def test_vertical_reel_jar_targets_more_than_half_frame_when_space_allows():
    from content_generator.creative.cinematic_frame import _target_jar_height

    assert _target_jar_height(1920, 1600) >= 960


def test_vertical_reel_jar_respects_limited_safe_space():
    from content_generator.creative.cinematic_frame import _target_jar_height

    assert _target_jar_height(1920, 700) == 680
