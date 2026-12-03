"""founder_policies.yaml, the reel registry and the workflow crons must agree.

Owner decision (2 Nov 2026): two reels a day, growth_reel at 09:53 IST and
reel_1 at 21:53 IST, reel_2 retired. This test fails the moment any of the
three sources drifts from the others.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from content_generator.core import founder_policy, reel_schedule

ROOT = Path(__file__).resolve().parents[1]
SLOT_IST = {"morning": "09:53", "evening": "21:53"}


def _policy_content() -> dict:
    return yaml.safe_load((ROOT / "founder_policies.yaml").read_text(encoding="utf-8"))["content"]


def _cron_ist_times() -> set[str]:
    text = (ROOT / ".github/workflows/daily.yml").read_text(encoding="utf-8")
    out = set()
    for minute, hour in re.findall(r"cron:\s*'(\d+) (\d+) \* \* \*'", text):
        total = (int(hour) * 60 + int(minute) + 330) % (24 * 60)
        out.add(f"{total // 60:02d}:{total % 60:02d}")
    return out


def test_policy_reel_count_matches_registry():
    content = _policy_content()
    assert content["reels_per_day"] == reel_schedule.MAX_REELS_PER_DAY == len(reel_schedule.PUBLISHED_REELS) == 2


def test_policy_reel_slots_match_registry():
    content = _policy_content()
    slots = content["reel_slots"]
    assert set(slots) == set(reel_schedule.PUBLISHED_REELS) == set(reel_schedule.REEL_SLOT)
    for reel, ist in slots.items():
        assert SLOT_IST[reel_schedule.REEL_SLOT[reel]] == ist, reel
    assert slots == {"growth_reel": "09:53", "reel_1": "21:53"}


def test_retired_reels_never_scheduled():
    content = _policy_content()
    assert set(content["retired_reels"]) == set(reel_schedule.RETIRED_REELS)
    assert not set(content["retired_reels"]) & set(content["reel_slots"])
    assert "reel_2" not in str(content.get("reel_slots"))


def test_workflow_crons_fire_at_policy_reel_times():
    times = _cron_ist_times()
    for ist in _policy_content()["reel_slots"].values():
        assert ist in times, (ist, times)


def test_code_defaults_mirror_policy_file():
    defaults = founder_policy._DEFAULTS["content"]
    content = _policy_content()
    for key in ("reels_per_day", "reel_slots", "retired_reels"):
        assert defaults[key] == content[key], key


def test_contract_preflight_blocks_publishing_in_both_workflows():
    listed = [l.strip() for l in (ROOT / "tests/contract_preflight.txt").read_text().splitlines()
              if l.strip() and not l.startswith("#")]
    for path in listed:
        assert (ROOT / path).is_file(), path
    for name in ("daily.yml", "retry-unposted.yml"):
        wf = yaml.safe_load((ROOT / ".github/workflows" / name).read_text(encoding="utf-8"))
        steps = next(iter(wf["jobs"].values()))["steps"]
        names = [s.get("name", "") for s in steps]
        i = next(k for k, s in enumerate(steps) if s.get("id") == "contract_preflight")
        pre = steps[i]
        assert "continue-on-error" not in pre, name  # blocking, fail-closed
        assert "tests/contract_preflight.txt" in pre["run"]
        assert i < names.index("Load engine state branch")
        for s in steps[i + 1:]:
            if "publish" in s.get("name", "").lower() and "if" in s:
                assert "always()" not in s["if"] or "contract_preflight" in s["if"], (name, s["name"])
    daily = yaml.safe_load((ROOT / ".github/workflows/daily.yml").read_text(encoding="utf-8"))
    full = [s for s in next(iter(daily["jobs"].values()))["steps"] if s.get("id") == "test_contracts"][0]
    assert full.get("continue-on-error") is True  # full suite stays non-blocking
