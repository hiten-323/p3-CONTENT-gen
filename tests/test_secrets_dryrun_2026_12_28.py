"""Workflow secrets isolation + dry-run state fix (27 Dec audit #1/#4)."""
import re
from pathlib import Path

from engine_v2 import cli
from engine_v2.persistence import StateStore, empty_state

ROOT = Path(__file__).resolve().parents[1]


def test_secrets_only_in_daily_pack_step():
    daily = (ROOT / ".github/workflows/daily.yml").read_text()
    before_pack, _, pack_and_after = daily.partition("- name: Daily pack")
    assert "secrets." not in before_pack, (
        "platform tokens must not be in job env / test step env")
    assert pack_and_after.count("secrets.") >= 15
    # Persist step after Daily pack must not get secrets either.
    _, _, persist = pack_and_after.partition("- name: Persist state")
    assert "secrets." not in persist


def test_actions_and_deps_pinned():
    for name in ("daily.yml", "ci.yml"):
        text = (ROOT / ".github/workflows" / name).read_text()
        for uses in re.findall(r"uses:\s*(\S+)", text):
            assert re.search(r"@[0-9a-f]{40}$", uses), f"{name}: unpinned {uses}"
        assert "pip install -q pytest Pillow" not in text
        assert re.search(r"pytest==\d+\.\d+\.\d+", text)
        assert re.search(r"Pillow==\d+\.\d+\.\d+", text)


def test_dry_run_writes_report_only(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "publishing_pause.json").write_text('{"paused": false}')
    monkeypatch.setattr(
        cli, "resolve_media_url",
        lambda *a, **k: "https://cdn.shopify.com/s/files/1/0712/6315/8459/files/pb12.webp")
    state_dir = tmp_path / "state"
    store = StateStore(state_dir)
    seed = empty_state()
    seed["days"] = {"2026-12-27": {"idea": {"hook": "old"}, "pieces": {}}}
    seed["history"] = [{"day": "2026-12-27", "hook": "old", "idea_id": "x"}]
    store.save(seed)
    before = (state_dir / "shadow_state.json").read_text()

    rc = cli.main(["daily", "--date", "2026-12-28",
                   "--state-dir", str(state_dir)])
    assert rc == 0
    # State file byte-identical: no day record, history, counters saved.
    assert (state_dir / "shadow_state.json").read_text() == before
    loaded = StateStore(state_dir).load()
    assert "2026-12-28" not in loaded["days"]
    assert [h["day"] for h in loaded["history"]] == ["2026-12-27"]
    # Report is still written.
    assert (state_dir / "reports" / "2026-12-28.md").exists()
