"""Backup publish slot: GitHub schedules can be delayed hours or dropped
(27 Dec 2026 run arrived 16:46 IST for the 09:53 slot). A second daily
cron at 12:53 IST must run the same live path; per-platform idempotency
in cli._restore_existing_live keeps it from duplicating published posts.
"""

from pathlib import Path

WORKFLOW = Path(".github/workflows/daily.yml").read_text(encoding="utf-8")


def test_backup_cron_present():
    assert '- cron: "23 4 * * *"' in WORKFLOW  # 09:53 IST primary
    assert '- cron: "23 7 * * *"' in WORKFLOW  # 12:53 IST backup


def test_backup_slot_runs_live_and_media():
    # Media step and Daily pack live branch must both accept the backup cron,
    # otherwise the backup would silently dry-run.
    assert WORKFLOW.count("23 7 * * *") >= 3
