"""Offline coverage for approved local and store-CDN video media."""
import io
import json
import os
import shutil
import socket
import subprocess
from dataclasses import replace
from datetime import date
from email.message import Message
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from engine_v2 import cli, media, video
from engine_v2.ideas import all_fallback_ideas
from engine_v2.persistence import StateStore
from engine_v2.publishers import Publisher

ROOT = Path(__file__).resolve().parents[1]
DAY = date(2026, 12, 29)
ITEMS = media.load_manifest(ROOT / "config/media.json")
IDEA = next(i for i in all_fallback_ideas(DAY) if i.idea_id == "fallback-35")
TIN = next(i for i in ITEMS if i.jpeg_path == "brand_assets/media/ultra_blend_tin_50g.jpg")


def _image(fmt="JPEG"):
    buf = io.BytesIO()
    Image.new("RGB", (64, 96), (180, 140, 60)).save(buf, fmt)
    return buf.getvalue()


class _Response(io.BytesIO):
    status = 200

    def __init__(self, url, data, ctype):
        super().__init__(data)
        self.url = url
        self.headers = Message()
        self.headers["Content-Type"] = ctype

    def geturl(self):
        return self.url


@pytest.fixture
def store(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    shutil.copy(ROOT / "config/media.json", tmp_path / "config/media.json")
    (tmp_path / "config/publishing_pause.json").write_text('{"paused": false}')
    monkeypatch.chdir(tmp_path)

    def no_network(*args, **kwargs):
        raise AssertionError("network is disabled in tests")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(media.urllib.request, "urlopen", no_network)
    state = SimpleNamespace(root=tmp_path, calls=[], data=_image(),
                            ctype="image/jpeg", fail=False)

    class Opener:
        def __init__(self, handlers):
            self.handlers = handlers

        def open(self, req, timeout=None):
            url = req.full_url
            state.calls.append(url)
            assert url in {i.public_url for i in ITEMS if i.source_png == "store-cdn"}
            if state.fail:
                raise OSError("download failed")
            return _Response(url, state.data, state.ctype)

    monkeypatch.setattr(media.urllib.request, "build_opener",
                        lambda *handlers: Opener(handlers))
    return state


@pytest.mark.parametrize("item", ITEMS, ids=lambda i: Path(i.jpeg_path).stem)
def test_every_manifest_item_plans_with_approved_file(store, item):
    assert {i.sku for i in ITEMS} == {"bold", "purista", "prima", "purica", "ultra_blend"}
    media.ensure_jpegs(store.root)
    if item.source_png == "store-cdn":
        expected = store.root / item.jpeg_path
    else:
        expected = store.root / item.source_png
        expected.parent.mkdir(parents=True, exist_ok=True)
        expected.write_bytes(_image("PNG"))
    assert expected.is_file()
    plan = video.build_reel_plan(DAY, IDEA, media=item)
    assert plan is not None and plan.media == item
    dry = video.render_reel(plan, store.root / "reel.mp4", root=store.root)
    assert dry["reason"] == "video:dry_run"
    assert dry["command"][dry["command"].index("-i") + 1] == str(expected)


def test_prepare_downloads_only_manifest_tin_urls(store):
    out = media.ensure_jpegs(store.root)
    assert out == [i.public_url for i in ITEMS]
    tins = [i for i in ITEMS if i.source_png == "store-cdn"]
    assert store.calls == [i.public_url for i in tins]
    for item in tins:
        assert media.verified_cdn_image(item, store.root) == (
            store.root / item.jpeg_path, "")


@pytest.mark.parametrize("changes", [
    {"public_url": "https://example.com/arbitrary.jpg"},
    {"public_url": media.PUBLIC_URL_PREFIX + "not-in-manifest.jpg"},
    {"jpeg_path": "brand_assets/media/other.jpg"},
    {"sku": "bold"},
    {"source_png": "somewhere/else.png"},
])
def test_outside_manifest_returns_none_and_holds(store, changes):
    media.ensure_jpegs(store.root)
    approved = video.build_reel_plan(DAY, IDEA, media=TIN)
    assert approved is not None
    outside = replace(TIN, **changes)
    calls = list(store.calls)
    plan = video.build_reel_plan(DAY, IDEA, media=outside)
    assert plan is None
    out = store.root / "reel.mp4"
    assert video.render_reel(plan, out, dry_run=False)["state"] == "held"
    forged = replace(approved, media=outside)
    assert video.render_reel(forged, out, dry_run=False)["state"] == "held"
    assert not out.exists()
    assert store.calls == calls


def test_missing_cdn_image_holds(store):
    plan = video.build_reel_plan(DAY, IDEA, media=TIN)
    assert plan is not None
    out = store.root / "reel.mp4"
    for dry_run in (True, False):
        assert video.render_reel(plan, out, dry_run=dry_run) == {
            "state": "held", "reason": "video:cdn_media_missing"}
    media.ensure_jpegs(store.root)
    (store.root / TIN.jpeg_path).unlink()
    assert video.render_reel(plan, out, dry_run=False) == {
        "state": "held", "reason": "video:cdn_media_missing"}
    assert not out.exists()


@pytest.mark.parametrize("damage", ["no_record", "changed_image", "changed_source"])
def test_unverified_cdn_image_holds(store, damage):
    media.ensure_jpegs(store.root)
    path = store.root / TIN.jpeg_path
    record = path.with_name(path.name + ".verified.json")
    if damage == "no_record":
        record.unlink()
    elif damage == "changed_image":
        path.write_bytes(b"not the downloaded image")
    else:
        saved = json.loads(record.read_text())
        saved["public_url"] = "https://example.com/other.jpg"
        record.write_text(json.dumps(saved))
    plan = video.build_reel_plan(DAY, IDEA, media=TIN)
    out = store.root / "reel.mp4"
    assert video.render_reel(plan, out, dry_run=False) == {
        "state": "held", "reason": "video:cdn_media_unverified"}
    assert not out.exists()


@pytest.mark.parametrize("failure", ["network", "html", "corrupt", "oversized"])
def test_failed_download_removes_previous_image_and_holds(store, monkeypatch, failure):
    media.ensure_jpegs(store.root)
    if failure == "network":
        store.fail = True
    elif failure == "html":
        store.ctype = "text/html"
    elif failure == "corrupt":
        store.data = b"broken jpeg"
    else:
        monkeypatch.setattr(media, "CDN_MAX_BYTES", 10)
    # Preparation must not block the other platforms' daily image posts.
    assert media.ensure_jpegs(store.root) == [i.public_url for i in ITEMS]
    plan = video.build_reel_plan(DAY, IDEA, media=TIN)
    out = store.root / "reel.mp4"
    assert video.render_reel(plan, out, dry_run=False) == {
        "state": "held", "reason": "video:cdn_media_missing"}
    assert not out.exists()


def test_manifest_removal_after_planning_holds(store):
    media.ensure_jpegs(store.root)
    plan = video.build_reel_plan(DAY, IDEA, media=TIN)
    manifest = store.root / "config/media.json"
    data = json.loads(manifest.read_text())
    data["items"] = [i for i in data["items"] if i["jpeg_path"] != TIN.jpeg_path]
    manifest.write_text(json.dumps(data))
    assert video.render_reel(plan, store.root / "reel.mp4", dry_run=False) == {
        "state": "held", "reason": "video:media_not_in_approved_manifest"}


def test_cdn_download_rejects_arbitrary_urls_and_redirects(store):
    outside = replace(TIN, public_url="https://example.com/arbitrary.jpg")
    with pytest.raises(ValueError):
        media._download_cdn(outside)
    assert store.calls == []
    handler = media._NoCDNRedirect()
    assert handler.redirect_request(
        None, None, 302, "Found", {}, "https://example.com/x.jpg") is None


@pytest.mark.parametrize("prepared", [True, False], ids=["verified", "missing"])
def test_daily_tin_short_renders_and_reaches_youtube(store, monkeypatch, prepared):
    # Exercise the real daily CLI and YouTube publisher with fake transports.
    # CI and the daily workflow run tests before ffmpeg is installed. Install
    # the same free renderer here so this test always creates a real video.
    if prepared and shutil.which("ffmpeg") is None and os.environ.get("GITHUB_ACTIONS") == "true":
        subprocess.run(["sudo", "-n", "apt-get", "update", "-qq"],
                       check=True, timeout=180)
        subprocess.run(["sudo", "-n", "apt-get", "install", "-y", "-qq",
                        "ffmpeg", "fonts-dejavu-core"],
                       check=True, timeout=240, env={**os.environ, "DEBIAN_FRONTEND": "noninteractive"})
    path = os.environ.get("PATH", os.defpath)
    for key in list(os.environ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("PATH", path)
    monkeypatch.setenv("ENGINE_ALLOW_FRESH_STATE", "1")
    monkeypatch.setenv("ENABLE_PLATFORMS", "youtube_shorts")
    monkeypatch.setenv("YOUTUBE_ACCESS_TOKEN", "test-token")
    monkeypatch.setattr(cli, "_select_idea", lambda *a, **k: (
        IDEA, "fallback_bank", {"selected_pattern": "", "steered": False}))
    monkeypatch.setattr(cli, "resolve_media_url", lambda *a, **k: TIN.public_url)
    monkeypatch.setattr(cli, "check_link", lambda p, u: SimpleNamespace(
        status="unreachable", detail="offline"))
    monkeypatch.setattr(cli, "collect_live_metrics", lambda *a, **k: None)

    uploads = []

    def post(url, payload, headers):
        assert url == Publisher._YT_UPLOAD
        return {"location": "https://upload.example.invalid/video"}

    def put(url, raw, headers):
        uploads.append(raw)
        return {"id": "TEST_SHORT"}

    class YouTubeOnly(Publisher):
        def __init__(self, env=None):
            super().__init__(env=env, transport=post, get_transport=post,
                             form_transport=post, bytes_transport=put)

        def publish(self, piece, **kwargs):
            if piece.platform != "youtube_shorts":
                return piece
            return super().publish(piece, **kwargs)

    monkeypatch.setattr(cli, "Publisher", YouTubeOnly)
    rendered_from = []
    original_command = video.ffmpeg_command

    def capture(plan, image_path, out_path, **kwargs):
        rendered_from.append(image_path)
        return original_command(plan, image_path, out_path, **kwargs)

    monkeypatch.setattr(video, "ffmpeg_command", capture)
    if prepared:
        media.ensure_jpegs(store.root)
    else:
        store.fail = True
        media.ensure_jpegs(store.root)

    plan = video.build_reel_plan(DAY, IDEA)
    assert plan is not None and plan.media == TIN

    state_dir = store.root / "state"
    cli.main(["daily", "--date", DAY.isoformat(), "--live",
              "--state-dir", str(state_dir)])
    piece = StateStore(state_dir).load()["days"][DAY.isoformat()]["pieces"]["youtube_shorts"]
    out = store.root / "output" / f"short_{DAY.isoformat()}.mp4"

    if not prepared:
        assert piece["state"] == "held"
        assert piece["reason"] == "video:cdn_media_missing"
        assert uploads == [] and not out.exists()
        return

    assert piece["state"] == "published", piece
    assert piece["url"] == "https://www.youtube.com/shorts/TEST_SHORT"
    assert out.is_file() and out.stat().st_size > 0
    assert uploads == [out.read_bytes()]
    assert out.read_bytes()[4:8] == b"ftyp"
    assert rendered_from == [Path(TIN.jpeg_path)]
    if shutil.which("ffprobe"):
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=codec_name,width,height",
             "-of", "json", str(out)],
            capture_output=True, text=True, check=True, timeout=30)
        stream = json.loads(probe.stdout)["streams"][0]
        assert stream == {"codec_name": "h264", "width": 1080, "height": 1920}
