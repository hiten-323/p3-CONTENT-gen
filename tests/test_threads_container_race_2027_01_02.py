"""Threads HTTP400 race regression (2027-01-01/02).

First run of the day failed th_create HTTP400 "The requested resource
does not exist"; a later run with identical text/media succeeded.
Causes fixed: stale THREADS_USER_ID trusted over /me, no retry on
transient container create, status poll treating a not-yet-readable
container as fatal, and Publisher.sleep defaulting to a no-op.
"""
import io
import urllib.error

from engine_v2.core import ShadowEngine
from engine_v2.ideas import fallback_idea
from engine_v2.publishers import Publisher
from engine_v2.state import State
from datetime import date

START = date(2027, 1, 2)


def _threads_piece():
    pack = ShadowEngine().build_pack(
        START, fallback_idea(START), pause_config={"paused": False}, env={},
        platform_health={"youtube_shorts": "auth_held"})
    piece = pack.pieces["threads"]
    if piece.state is not State.SCHEDULED:
        piece.state = State.GENERATED
        piece.transition(State.SAFETY_CHECKED)
        piece.transition(State.SCHEDULED)
    return piece


def _http(code, msg="The requested resource does not exist"):
    return urllib.error.HTTPError(
        "https://graph.threads.net/v1.0/x", code, "err", {},
        io.BytesIO(('{"error": {"message": "%s", "code": 100,'
                    ' "error_subcode": 33}}' % msg).encode()))


def test_me_id_wins_and_status_race_is_tolerated():
    piece = _threads_piece()
    calls, sleeps = [], []
    status_hits = {"n": 0}

    def form(url, payload, headers):
        calls.append(url)
        if url.endswith("/threads"):
            assert "/999/threads" in url  # /me id, not stale env 123
            return {"id": "container1"}
        if url.endswith("/threads_publish"):
            return {"id": "post1"}
        raise AssertionError(url)

    def get(url, params, headers):
        if url.endswith("/me"):
            return {"id": "999"}
        if params.get("fields") == "permalink":
            return {"permalink": "https://www.threads.com/@x/post/ABC"}
        status_hits["n"] += 1
        if status_hits["n"] < 3:
            raise _http(400)
        return {"status": "FINISHED"}

    env = {"THREADS_ACCESS_TOKEN": "tok", "THREADS_USER_ID": "123",
           "ENABLE_PLATFORMS": "threads"}
    Publisher(env=env, form_transport=form, get_transport=get,
              sleep=sleeps.append).publish(
        piece, mode="live", media_url="https://example.com/x.jpg")
    assert piece.state is State.PUBLISHED
    assert piece.url == "https://www.threads.com/@x/post/ABC"
    assert sleeps  # real waiting between status polls


def test_create_400_retries_then_succeeds():
    piece = _threads_piece()
    attempts = {"n": 0}

    def form(url, payload, headers):
        if url.endswith("/threads"):
            attempts["n"] += 1
            if attempts["n"] < 3:
                raise _http(400)
            return {"id": "container1"}
        return {"id": "post1"}

    def get(url, params, headers):
        if url.endswith("/me"):
            return {"id": "999"}
        if params.get("fields") == "permalink":
            return {"permalink": "https://www.threads.com/@x/post/ABC"}
        return {"status": "FINISHED"}

    env = {"THREADS_ACCESS_TOKEN": "tok", "ENABLE_PLATFORMS": "threads"}
    Publisher(env=env, form_transport=form, get_transport=get,
              sleep=lambda s: None).publish(
        piece, mode="live", media_url="https://example.com/x.jpg")
    assert piece.state is State.PUBLISHED
    assert attempts["n"] == 3


def test_image_create_refused_falls_back_to_text():
    piece = _threads_piece()
    seen = []

    def form(url, payload, headers):
        if url.endswith("/threads"):
            seen.append(payload["media_type"])
            if payload["media_type"] == "IMAGE":
                raise _http(400)
            return {"id": "container1"}
        return {"id": "post1"}

    def get(url, params, headers):
        if url.endswith("/me"):
            return {"id": "999"}
        if params.get("fields") == "permalink":
            return {"permalink": "https://www.threads.com/@x/post/ABC"}
        return {"status": "FINISHED"}

    env = {"THREADS_ACCESS_TOKEN": "tok", "ENABLE_PLATFORMS": "threads"}
    Publisher(env=env, form_transport=form, get_transport=get,
              sleep=lambda s: None).publish(
        piece, mode="live", media_url="https://example.com/x.jpg")
    assert piece.state is State.PUBLISHED
    assert seen == ["IMAGE", "IMAGE", "IMAGE", "TEXT"]
