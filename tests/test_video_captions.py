"""Short captions use real line breaks and display punctuation literally."""
import os
import shutil
import subprocess
import textwrap
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from PIL import Image

from engine_v2 import video
from engine_v2.media import MediaItem

HOOK = "Tins for three, glass jars for two."
BODY = "Ultra Blend: 80% Arabica and 20% chicory."
SPECIAL = "Coffee's mix: 80% Arabica %{pts}, [test]; end\\"
SCENES = (HOOK, BODY, video.BRAND_LINE)


@pytest.fixture
def reel(tmp_path, monkeypatch):
    rel = "brand_assets/approved_photos/test.png"
    image = tmp_path / rel
    image.parent.mkdir(parents=True)
    Image.new("RGB", (108, 192), (40, 40, 40)).save(image)
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(video.tempfile, "tempdir", str(temp))
    item = MediaItem(sku="ultra_blend", source_png=rel,
                     jpeg_path="brand_assets/media/test.jpg", alt="test")
    plan = video.ReelPlan(day=date(2026, 12, 29), idea_id="test",
                          media=item, scenes=SCENES)
    return plan, tmp_path, temp


def _filter_parts(cmd):
    vf = cmd[cmd.index("-vf") + 1]
    # Test temporary paths are plain, so commas only separate filters here.
    return [part for part in vf.split(",") if part.startswith("drawtext=")]


def test_render_writes_separate_literal_caption_files_and_cleans_up(reel, monkeypatch):
    plan, root, temp = reel
    plan = replace(plan, scenes=(HOOK, BODY, SPECIAL))
    captured = []

    def fake_run(cmd, **kwargs):
        filters = _filter_parts(cmd)
        assert len(filters) == len(plan.scenes)
        for caption_filter in filters:
            assert caption_filter.startswith("drawtext=textfile=")
            path = Path(caption_filter.split("textfile=", 1)[1].split(":expansion=", 1)[0])
            assert ":expansion=none:" in caption_filter
            assert "80%" not in caption_filter and "Ultra Blend:" not in caption_filter
            assert "Coffee's" not in caption_filter
            assert "\\n" not in caption_filter
            captured.append((path, path.read_text(encoding="utf-8")))
        Path(cmd[-1]).write_bytes(b"video")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(video.shutil, "which", lambda _: "/usr/bin/ffmpeg")
    monkeypatch.setattr(video.subprocess, "run", fake_run)
    result = video.render_reel(plan, root / "reel.mp4", dry_run=False, root=root)
    assert result["state"] == "rendered", result
    texts = [text for _, text in captured]
    assert texts == [
        "Tins for three, glass jars\nfor two.",
        "\n".join(textwrap.wrap(BODY, width=28)),
        "\n".join(textwrap.wrap(SPECIAL, width=28)),
    ]
    assert "80%" in texts[1] and "Ultra Blend:" in texts[1] and "20%" in texts[1]
    assert "%{pts}" in texts[2] and "Coffee's mix:" in texts[2]
    assert "\\" not in texts[0] and "\\" not in texts[1]
    paths = [path for path, _ in captured]
    assert len(set(paths)) == 3
    assert all(not path.exists() for path in paths)
    assert list(temp.iterdir()) == []
    assert plan.scenes == (HOOK, BODY, SPECIAL)


def test_dry_run_does_not_create_caption_files(reel):
    plan, root, temp = reel
    result = video.render_reel(plan, root / "out" / "reel.mp4", root=root)
    assert result["state"] == "held" and result["reason"] == "video:dry_run"
    filters = _filter_parts(result["command"])
    assert len(filters) == 3
    assert all("textfile=" in f and "expansion=none" in f and "\\n" not in f
               for f in filters)
    assert not (root / "out").exists()
    assert list(temp.iterdir()) == []


@pytest.mark.parametrize("failure", ["temp_dir", "write", "timeout", "nonzero"])
def test_caption_render_failures_hold_and_clean_up(reel, monkeypatch, failure):
    plan, root, temp = reel
    monkeypatch.setattr(video.shutil, "which", lambda _: "/usr/bin/ffmpeg")

    def fail(*args, **kwargs):
        if failure == "timeout":
            raise subprocess.TimeoutExpired("ffmpeg", 180)
        raise OSError("cannot create caption")

    original_write = Path.write_text

    def fail_second_write(self, *args, **kwargs):
        if self.name == "scene_1.txt":
            raise OSError("cannot write caption")
        return original_write(self, *args, **kwargs)

    if failure == "temp_dir":
        monkeypatch.setattr(video.tempfile, "TemporaryDirectory", fail)
    elif failure == "write":
        monkeypatch.setattr(Path, "write_text", fail_second_write)
    elif failure == "timeout":
        monkeypatch.setattr(video.subprocess, "run", fail)
    else:
        monkeypatch.setattr(video.subprocess, "run",
                            lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", ""))

    result = video.render_reel(plan, root / "reel.mp4", dry_run=False, root=root)
    assert result["state"] == "held"
    expected = {
        "temp_dir": "video:render_error:OSError",
        "write": "video:render_error:OSError",
        "timeout": "video:render_error:TimeoutExpired",
        "nonzero": "video:render_failed",
    }[failure]
    assert result["reason"] == expected
    assert list(temp.iterdir()) == []


def _frame(path, second=None, cmd=None):
    if cmd is None:
        cmd = ["ffmpeg", "-v", "error", "-ss", str(second), "-i", str(path),
               "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    return subprocess.run(cmd, capture_output=True, check=True, timeout=60).stdout


@pytest.mark.parametrize("special_dir", [False, True], ids=["plain", "escaped-path"])
def test_real_render_shows_line_breaks_and_literal_punctuation(reel, monkeypatch, special_dir):
    # CI starts without ffmpeg; install the same free renderer as the tin test.
    if shutil.which("ffmpeg") is None and os.environ.get("GITHUB_ACTIONS") == "true":
        subprocess.run(["sudo", "-n", "apt-get", "update", "-qq"],
                       check=True, timeout=180)
        subprocess.run(["sudo", "-n", "apt-get", "install", "-y", "-qq",
                        "ffmpeg", "fonts-dejavu-core"],
                       check=True, timeout=240,
                       env={**os.environ, "DEBIAN_FRONTEND": "noninteractive"})
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is not installed")
    plan, root, temp = reel
    if special_dir:
        temp = root / "temp space:quote',semi;[x]\\"
        temp.mkdir()
        monkeypatch.setattr(video.tempfile, "tempdir", str(temp))
    scenes = (HOOK, BODY, SPECIAL)
    plan = replace(plan, scenes=scenes, scene_seconds=1)
    out = root / "reel.mp4"
    original = video.ffmpeg_command

    def fast_command(*args, **kwargs):
        cmd = original(*args, **kwargs)
        return cmd[:-1] + ["-preset", "ultrafast", cmd[-1]]

    monkeypatch.setattr(video, "ffmpeg_command", fast_command)
    result = video.render_reel(plan, out, dry_run=False, root=root)
    assert result["state"] == "rendered", result
    assert list(temp.iterdir()) == []

    expected = [
        "Tins for three, glass jars\nfor two.",
        "\n".join(textwrap.wrap(BODY, width=28)),
        "\n".join(textwrap.wrap(SPECIAL, width=28)),
    ]

    def reference(text):
        ref = root / "reference.txt"
        ref.write_text(text, encoding="utf-8")
        vf = (f"drawtext=textfile={ref}:expansion=none:fontsize=54:fontcolor=white:"
              "x=(w-text_w)/2:y=h-520:box=1:boxcolor=black@0.55:boxborderw=24")
        vf = ("scale=1080:1920:force_original_aspect_ratio=decrease,"
              "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:white," + vf)
        return _frame(None, cmd=[
            "ffmpeg", "-v", "error", "-loop", "1", "-i",
            str(root / plan.media.source_png), "-vf", vf, "-frames:v", "1",
            "-f", "rawvideo", "-pix_fmt", "gray", "-"])

    def difference(a, b):
        assert len(a) == len(b) == 1080 * 1920
        lo, hi = 1080 * 1350, 1080 * 1750
        return sum(abs(a[i] - b[i]) for i in range(lo, hi, 4)) / len(range(lo, hi, 4))

    for idx, text in enumerate(expected):
        frame = _frame(out, idx + 0.5)
        assert sum(1 for value in frame[1080 * 1350:1080 * 1750] if value > 200) > 1000
        good = difference(frame, reference(text))
        assert good < 3, (idx, good)
        if idx == 0:
            bad = difference(frame, reference(text.replace("\n", "n")))
            assert bad > good + 1, (good, bad)
