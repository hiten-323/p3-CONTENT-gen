"""Six publish slots: GitHub schedules can be delayed hours or dropped
(27 Dec 2026 run arrived 16:46 IST for the 09:53 slot; 29 Dec slots were
missed). Slots at 09:07, 09:53, 11:07, 12:53, 14:07 and 16:07 IST must
all run the same live path; per-platform idempotency in
cli._restore_existing_live keeps retries from duplicating published posts.
"""

from pathlib import Path

WORKFLOW = Path(".github/workflows/daily.yml").read_text(encoding="utf-8")
PUBLISH_SLOTS = ("37 3 * * *", "23 4 * * *", "37 5 * * *", "23 7 * * *", "37 8 * * *", "37 10 * * *")


def test_all_six_publish_crons_present():
    for cron in PUBLISH_SLOTS:
        assert f'- cron: "{cron}"' in WORKFLOW
    assert '- cron: "43 0 * * 1"' in WORKFLOW  # Monday weekly plan stays


def test_all_publish_slots_run_live_and_media():
    # Cron line + media gate + Daily pack gate + shell live set = 4 mentions
    # per slot; otherwise a slot would silently dry-run or skip media.
    for cron in PUBLISH_SLOTS:
        assert WORKFLOW.count(cron) >= 4
