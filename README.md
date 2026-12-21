# Pure Pantry Content Engine (unified)

One engine, one workflow, five platforms. 1 core idea/day, 1 gate-passing
piece/platform/day (Instagram, Facebook, Threads, YouTube Shorts, LinkedIn),
planned as a 7-day week. No daily approval; safety gates and kill switch on.

- Weekly plan: `python -m engine_v2.cli weekly --start YYYY-MM-DD`
- Daily dry-run: `python -m engine_v2.cli daily --date YYYY-MM-DD`
- Daily live: add `--live` (still honours kill switch + auth holds)
- Tests: `python -m pytest tests -q` (57 tests, stdlib-only runtime)
- Kill switch: `config/publishing_pause.json` `paused:true` or
  env `PUBLISHING_PAUSED=true`
- Threads/YouTube auth-held by owner choice until owner re-enables.
- Verified facts only (Ultra Blend 80% Arabica / 20% chicory); invented
  anecdotes/prices are rejected by the safety gate.
- A post is `link_verified` only after its URL is actually opened/checked;
  web-verified and app-link state are reported separately.

See MIGRATION.md for the clean-rebuild audit, delete manifest and rollback.
