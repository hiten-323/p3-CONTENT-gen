import os

import pytest

# imageio-ffmpeg downloads a binary with no short timeout when this is unset.
if os.path.isfile("/usr/bin/ffmpeg"):
    os.environ.setdefault("IMAGEIO_FFMPEG_EXE", "/usr/bin/ffmpeg")


@pytest.fixture(autouse=True)
def _reset_nvidia_model_health():
    """NVIDIA model health is process-wide; keep tests independent."""
    from content_generator.providers import nvidia
    nvidia._reset_model_health()
    yield
    nvidia._reset_model_health()


import pytest as _pytest_cinematic


@_pytest_cinematic.fixture(autouse=True)
def _legacy_video_path_in_tests(monkeypatch):
    """Legacy reel/short/story tests assert the frame-based path; cinematic has its own tests."""
    monkeypatch.setenv("CINEMATIC_VIDEO", "0")
    monkeypatch.setenv("LLM_MODEL_DISCOVERY", "0")  # no live /models calls in tests


@pytest.fixture(autouse=True)
def _sku_rotation_without_run_history(monkeypatch):
    """DCG-26: the day's jar must not depend on the repo's ledger or today's date in tests."""
    monkeypatch.setenv("SKU_ROTATION_HISTORY", "0")


@pytest.fixture(autouse=True)
def _static_fallback_gate_off_for_legacy_render_tests(monkeypatch):
    """Legacy render tests assert paths without a vision provider; the 8.0 static gate has its own tests."""
    monkeypatch.setenv("STATIC_FALLBACK_VISUAL_GATE", "0")


@pytest.fixture(autouse=True)
def _instagram_not_paused_by_default(monkeypatch):
    """The committed owner kill switch must not change unrelated tests' behaviour."""
    monkeypatch.setenv("INSTAGRAM_PUBLISH_PAUSED", "false")


_CREATIVE_DIR = os.path.join("output", "creative")
_ARTIFACT_EXT = (".jpg", ".jpeg", ".png", ".mp4", ".mp3", ".wav", ".webp", ".vgate")


def _creative_snapshot() -> set[str]:
    try:
        return set(os.listdir(_CREATIVE_DIR))
    except OSError:
        return set()


def pytest_sessionstart(session):
    session.config._creative_before = _creative_snapshot()


def pytest_sessionfinish(session, exitstatus):
    """Tests must not leave images in the engine's creative output.

    daily.yml runs the whole suite inside the engine-state checkout and then commits
    output/creative/, so test renders (adaptation_test_*, test_reel_thumb_*, c0_*,
    avatar_day1_* ...) were pushed to engine-state (run #804, 7 Dec 2026). Anything
    the session created there is removed; files that already existed are untouched.
    """
    before = getattr(session.config, "_creative_before", None)
    if before is None:
        return
    for name in _creative_snapshot() - before:
        path = os.path.join(_CREATIVE_DIR, name)
        if os.path.isfile(path) and name.lower().endswith(_ARTIFACT_EXT):
            try:
                os.remove(path)
            except OSError:
                pass


@pytest.fixture
def strict_viral_bar(monkeypatch):
    """The legacy strict "9.0 viral or held" behaviour (VIRAL_SCORE_ADVISORY_FOR_PUBLISH=0).

    Since the owner's 8 Dec 2026 instruction ("keep posting daily for all platforms and all
    types") the viral score is advisory by default. Tests that assert the strict gate itself
    (the flag-off path, which must keep working) opt in with this fixture.
    """
    monkeypatch.setenv("VIRAL_SCORE_ADVISORY_FOR_PUBLISH", "0")
