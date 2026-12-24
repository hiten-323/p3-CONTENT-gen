"""Durable, versioned, atomic shadow state (repo-committed JSON).

Fail-closed: corrupted, partial, wrong-schema or checksum-mismatched state
raises StateCorrupt and is never overwritten. Writes go to a temp file in
the same directory, are fsynced, then atomically replaced.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

SCHEMA_VERSION = 1
STATE_FILE = "shadow_state.json"


class StateCorrupt(Exception):
    pass


def _checksum(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(raw).hexdigest()


def empty_state() -> dict:
    return {"schema_version": SCHEMA_VERSION, "days": {}, "history": []}


def validate_state(state: object) -> dict:
    if not isinstance(state, dict):
        raise StateCorrupt("state is not an object")
    if state.get("schema_version") != SCHEMA_VERSION:
        raise StateCorrupt(f"unsupported schema_version {state.get('schema_version')!r}")
    if not isinstance(state.get("days"), dict):
        raise StateCorrupt("state.days is not an object")
    if not isinstance(state.get("history"), list):
        raise StateCorrupt("state.history is not a list")
    for day, record in state["days"].items():
        if not isinstance(record, dict) or "idea" not in record or "pieces" not in record:
            raise StateCorrupt(f"day record {day!r} is malformed")
    for entry in state["history"]:
        if not isinstance(entry, dict) or "day" not in entry or "hook" not in entry:
            raise StateCorrupt("history entry is malformed")
    if "learning" in state and not isinstance(state["learning"], dict):
        raise StateCorrupt("state.learning must be an object")
    return state


class StateStore:
    def __init__(self, state_dir: str | Path):
        self.dir = Path(state_dir)
        self.path = self.dir / STATE_FILE

    def load(self) -> dict:
        if not self.path.exists():
            return empty_state()
        try:
            wrapper = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise StateCorrupt(f"cannot read state: {exc}") from exc
        if not isinstance(wrapper, dict) or "payload" not in wrapper:
            raise StateCorrupt("state wrapper malformed")
        if wrapper.get("checksum") != _checksum(wrapper["payload"]):
            raise StateCorrupt("state checksum mismatch; refusing to use or overwrite")
        return validate_state(wrapper["payload"])

    def save(self, state: dict) -> None:
        validate_state(state)
        self.dir.mkdir(parents=True, exist_ok=True)
        wrapper = {"checksum": _checksum(state), "payload": state}
        text = json.dumps(wrapper, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".shadow_state.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def write_report(self, day_iso: str, markdown: str) -> Path:
        reports = self.dir / "reports"
        reports.mkdir(parents=True, exist_ok=True)
        path = reports / f"{day_iso}.md"
        fd, tmp = tempfile.mkstemp(dir=reports, prefix=".report.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(markdown)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return path
