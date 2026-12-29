"""Lean reel plan/renderer from approved media only. Dry-run by default.

Reel-inspired video-editor agent, lean version: no Remotion, no AI
packaging/faces. A plan is three caption scenes (hook, body, brand line)
over one owner-approved product photo from config/media.json, vertical
1080x1920. Rendering shells out to ffmpeg only when explicitly asked
(dry_run=False); any failure returns a held reason instead of raising,
so video can never block the daily image publish.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import textwrap
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from . import facts
from .core import Idea
from .media import MediaItem, load_manifest, select_media, verified_cdn_image

WIDTH, HEIGHT = 1080, 1920
SCENE_SECONDS = 3
BRAND_LINE = "Purity Beans by Pure Pantry Provisions - p3online.in"


@dataclass(frozen=True)
class ReelPlan:
    day: date
    idea_id: str
    media: MediaItem
    scenes: tuple[str, ...]      # caption text per scene, fact-gate passed
    width: int = WIDTH
    height: int = HEIGHT
    scene_seconds: int = SCENE_SECONDS

    @property
    def duration_seconds(self) -> int:
        return self.scene_seconds * len(self.scenes)


def build_reel_plan(day: date, idea: Idea,
                    media: MediaItem | None = None) -> ReelPlan | None:
    """Plan from approved media + verified copy; None = hold, never fake."""
    item = media if media is not None else select_media(
        day, idea_text=f"{idea.hook}\n\n{idea.body}")
    if item is None:
        return None
    if item.source_png == "store-cdn":
        if item not in load_manifest():
            return None
    elif not item.source_png.startswith("brand_assets/approved_photos/"):
        return None
    scenes = (idea.hook.strip(), idea.body.strip(), BRAND_LINE)
    if any(not s or facts.validate_text(s) for s in scenes):
        return None
    return ReelPlan(day=day, idea_id=idea.idea_id, media=item, scenes=scenes)


def _caption_path(caption_dir: Path, idx: int) -> Path:
    return caption_dir / f"scene_{idx}.txt"


def _filter_path(path: Path) -> str:
    # Two escaping levels: filter option value, then the filtergraph.
    value = str(path.absolute())
    value = "".join("\\" + c if c in "\\':" else c for c in value)
    return "".join("\\" + c if c in "\\'[],;" else c for c in value)


def _drawtext(caption_path: Path) -> str:
    # The file preserves real newlines; expansion=none keeps %, :, quotes
    # and backslashes literal instead of interpreting caption text.
    return (f"drawtext=textfile={_filter_path(caption_path)}:expansion=none:"
            "fontsize=54:fontcolor=white:"
            "x=(w-text_w)/2:y=h-520:box=1:boxcolor=black@0.55:boxborderw=24")


def ffmpeg_command(plan: ReelPlan, image_path: Path, out_path: Path, *,
                   caption_dir: Path | None = None) -> list[str]:
    """One still approved photo, caption scenes timed across the reel."""
    if caption_dir is None:
        # Dry runs describe the command without creating caption files.
        caption_dir = out_path.parent / f"{out_path.stem}_captions"
    filters = [f"scale={plan.width}:{plan.height}:force_original_aspect_ratio=decrease",
               f"pad={plan.width}:{plan.height}:(ow-iw)/2:(oh-ih)/2:white"]
    for idx, scene in enumerate(plan.scenes):
        start = idx * plan.scene_seconds
        end = start + plan.scene_seconds
        filters.append(
            _drawtext(_caption_path(caption_dir, idx)) + f":enable='between(t,{start},{end})'")
    return ["ffmpeg", "-y", "-loop", "1", "-i", str(image_path),
            "-t", str(plan.duration_seconds), "-r", "30",
            "-vf", ",".join(filters),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out_path)]


def render_reel(plan: ReelPlan | None, out_path: Path, *,
                dry_run: bool = True, root: Path = Path(".")) -> dict:
    """Render or explain the hold. Never raises; video never blocks daily."""
    if plan is None:
        return {"state": "held", "reason": "video:no_approved_media_or_copy"}
    if plan.media.source_png == "store-cdn":
        cdn_image, reason = verified_cdn_image(plan.media, root)
        if cdn_image is None:
            return {"state": "held", "reason": reason}
        image = cdn_image
    elif plan.media.source_png.startswith("brand_assets/approved_photos/"):
        image = root / plan.media.source_png
    else:
        return {"state": "held", "reason": "video:no_approved_media_or_copy"}
    try:
        if dry_run:
            cmd = ffmpeg_command(plan, image, out_path)
            return {"state": "held", "reason": "video:dry_run", "command": cmd}
        if shutil.which("ffmpeg") is None:
            return {"state": "held", "reason": "video:ffmpeg_missing"}
        if not image.exists():
            return {"state": "held", "reason": "video:approved_media_missing"}
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="p3-short-captions-") as tmp:
            caption_dir = Path(tmp)
            for idx, scene in enumerate(plan.scenes):
                _caption_path(caption_dir, idx).write_text(
                    "\n".join(textwrap.wrap(scene, width=28)), encoding="utf-8")
            cmd = ffmpeg_command(plan, image, out_path, caption_dir=caption_dir)
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    except Exception as exc:  # timeout/OS error -> held, daily unaffected
        return {"state": "held", "reason": f"video:render_error:{type(exc).__name__}"}
    if proc.returncode != 0 or not out_path.exists():
        return {"state": "held", "reason": "video:render_failed"}
    return {"state": "rendered", "path": str(out_path),
            "duration_seconds": plan.duration_seconds}
