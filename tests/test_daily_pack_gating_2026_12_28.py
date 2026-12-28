"""Daily pack must not run on the Monday weekly-plan schedule.

28 Dec 2026: the weekly cron (43 0 * * 1, 06:13 IST) arrived ~7h late at
12:56 IST. Daily pack had no step condition, so it ran a dry-run daily
pack, persisted a shadow_mode:dry_run report for the day, and the day
looked held while the real publish slots had not run yet.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DAILY = (ROOT / ".github/workflows/daily.yml").read_text()


def _step_block(name: str) -> str:
    _, _, rest = DAILY.partition(f"- name: {name}")
    block, _, _ = rest.partition("\n      - name:")
    return block


def test_daily_pack_gated_to_publish_slots_and_dispatch():
    block = _step_block("Daily pack")
    cond = re.search(r"^\s*if:\s*(.+)$", block, re.M)
    assert cond, "Daily pack step must have an if: condition"
    cond = cond.group(1)
    assert "workflow_dispatch" in cond
    assert "'23 4 * * *'" in cond  # 09:53 IST publish slot
    assert "'23 7 * * *'" in cond  # 12:53 IST backup slot
    assert "43 0" not in cond  # Monday weekly plan must not run daily pack


def test_live_condition_covers_both_publish_slots():
    block = _step_block("Daily pack")
    assert '"23 4 * * *"' in block
    assert '"23 7 * * *"' in block
    assert "--live" in block
