# Notes for users, 16 to 19 December 2026

Moved from README.md on 29 December 2026.

- 16 December 2026: `session-check start` and `end` now measure sizes and say what is over a limit: a
  file in git (or about to be) over 20 MB; a file anywhere in the history over 50 MB, or over the
  100 MB GitHub refuses, even one deleted since; a history over 500 MB; `CLAUDE.md` with the files it
  names by `@` over 40,000 bytes, and `LOBSTER-RULES.md` on its own over the same; the Claude Code
  memory folder over 20,000 bytes. New facts list the history's size and CLAUDE.md's. The limits are
  settings in `~/.lobster-tools.conf` (`GIT_FILE_WARN`, `GIT_BLOB_WARN`, `GIT_HISTORY_WARN`,
  `CLAUDE_MD_WARN`, `MEMORY_WARN`); a bad one stops it with exit 2. `--json` now works with `start`
  and `end`. See "Sizes" under "`session-check`".
- 18 December 2026: `session-check context --measures` adds what the whole transcript says of a
  session: `requests`, `startup`, `latest`, `growth` and `read` (tokens read in all), as five more keys
  of `--json` after the usual ones, or one more line; without the flag nothing changes. It reads the
  whole file, about 0.4 s for 75 MB. See "`session-check context`".
- 18 December 2026: `session-check` no longer reads a shortened flag as the whole one (`--transcrip`
  was `--transcript`, `--sess` was `--session`): it refuses it, exit 2, as every command should
  (rule 7 of the shared rules). Spell a flag out in full. The other commands of this repository still
  accept shortened flags; they are put right at their next change.
- 19 December 2026: a new command, `move-history`, moves the old entries of a diary, or the sections of a
  plan you name, to the end of a history file, and checks that nothing is lost before it replaces the
  file. Commit both files before and after. `session-check start` now counts the lines it moved, so a
  diary it shortened is not reported as a loss; a diary shortened by hand still is. See "`move-history`".
- 19 December 2026: `session-check start` and `end` also measure the project's own `PLAN.md` and
  `DIARY.md`: each size is a fact, and over 100,000 bytes a line under "To tell" says to move the old
  parts out with `move-history`. So a project with a big one now gets exit 1 until it is trimmed. The
  limits are `PLAN_MD_WARN` and `DIARY_MD_WARN` in `~/.lobster-tools.conf`; `--json`'s `sizes` has
  `plan_md` and `diary_md`, null when there is no such file. No exit code changes its meaning.
- 19 December 2026: `lobster-mail status` has `--waiting-for WHO` (a mailbox's name, or `user`; repeat
  it for several), and every `reported` object in the JSON has `waiting_for`, the names as a list
  (`[]` when none; a text starting `waiting for user:` reads as `["user"]`). The status text then
  begins `waiting for user and a-project: `, and the 60 characters count all of it. A status set
  before this change reads as `[]` (or `["user"]`). Also: every `lobster-mail` verb now refuses a
  shortened flag (`--sess` for `--session`), exit 2; write the flag in full.
