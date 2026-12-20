"""The automated video-background ladder must never call paid render APIs."""


def test_paid_video_apis_are_not_in_the_runtime_provider_ladder(monkeypatch):
    monkeypatch.setenv("PIXAZO_API_KEY", "must-not-enable-paid-provider")
    monkeypatch.setenv("RUNWAY_API_KEY", "must-not-enable-paid-provider")

    from content_generator.creative import ai_backgrounds
    from content_generator.creative import background_probe

    paid = {"pixazo", "runway"}
    assert paid.isdisjoint(ai_backgrounds.PROVIDER_ORDER)
    assert paid.isdisjoint(ai_backgrounds._providers())
    assert paid.isdisjoint(background_probe.ORDER)
    assert ai_backgrounds._configured("pixazo") is False
    assert ai_backgrounds._configured("runway") is False
