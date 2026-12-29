# Notes for users, 21 December 2026 and about

Moved from README.md on 29 December 2026.

- 21 December 2026: `session-check start` and `end` now also say, under "To tell", a `README.md` over 250,000
  bytes (`README_MD_WARN`), and an `answered-questions.md` or `open-questions.md` over 200,000 each
  (`ANSWERED_QUESTIONS_MD_WARN`, `OPEN_QUESTIONS_MD_WARN`); `--json`'s `sizes` has `readme_md` (a list),
  `answered_questions_md` and `open_questions_md`. A line under "To tell" is exit 1, as every such line is.
- 21 December 2026: new command `keep-warm` (Request 117), to run as a background command in place of a
  30-minute timer: it returns after 50 minutes with no request in the session's transcript, exit 4 after
  4 hours with no real turn, 3 when the transcript cannot be found. `lobster-mail start` now ends its
  list with a step 5 telling a session to run it, and to stop it before the handover.
- 21 December 2026: `keep-warm` (Requests 118 and 119): a wake whose only tool calls start `keep-warm` again (a Bash call
  of one simple command that runs it by its own path, `--dry-run` too) is no longer a real turn, so the 4 idle hours now
  end in exit 4 (before, every restart counted as work). New exit 5: the newest reading in `USAGE_READINGS` (default
  `~/.bernstein/usage-readings.jsonl`) shows `weekly` 100 or more and its week not over: tell Squirrel, and do not start it
  again until told. `--dry-run` has a line about the readings file.
