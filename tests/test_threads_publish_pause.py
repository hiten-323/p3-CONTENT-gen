import json

from content_generator.core import threads_pause
from content_generator.publisher import threads
from content_generator.scheduler import retry_unposted


def test_threads_pause_config_excludes_retry_target(monkeypatch, tmp_path):
    path = tmp_path / "threads_pause.json"
    path.write_text(json.dumps({"paused": True}), encoding="utf-8")
    monkeypatch.setattr(threads_pause, "PAUSE_FILE", str(path))
    monkeypatch.delenv("THREADS_PUBLISH_PAUSED", raising=False)
    assert threads_pause.threads_paused()
    assert "threads" not in retry_unposted.active_targets()


def test_threads_pause_is_overridable_only_by_explicit_owner_setting(monkeypatch, tmp_path):
    path = tmp_path / "threads_pause.json"
    path.write_text(json.dumps({"paused": True}), encoding="utf-8")
    monkeypatch.setattr(threads_pause, "PAUSE_FILE", str(path))
    monkeypatch.setenv("THREADS_PUBLISH_PAUSED", "false")
    assert not threads_pause.threads_paused()


def test_paused_threads_publisher_never_attempts_network(monkeypatch, tmp_path):
    path = tmp_path / "threads_pause.json"
    path.write_text(json.dumps({"paused": True}), encoding="utf-8")
    monkeypatch.setattr(threads_pause, "PAUSE_FILE", str(path))
    monkeypatch.delenv("THREADS_PUBLISH_PAUSED", raising=False)
    monkeypatch.setenv("THREADS_ACCESS_TOKEN", "test-token")
    monkeypatch.setenv("THREADS_USER_ID", "test-user")

    def forbidden(*args, **kwargs):
        raise AssertionError("Threads network call must not run while paused")

    monkeypatch.setattr(threads, "create_thread_container", forbidden)
    result = threads.post_content({"threads_post": "A test post"}, day=1)
    assert result["paused"] is True
    assert result["attempted"] is False
    assert result["error"] == "threads_paused"
