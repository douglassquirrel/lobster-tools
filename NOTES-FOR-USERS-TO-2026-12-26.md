# Notes for users, 22 to 26 December 2026

Moved from README.md on 30 December 2026.

- 22 December 2026: `lobster-mail init NAME --send-only` (Request 07) makes a mailbox that only sends. Mail to it
  (`send`, `reply`, `request send`, `request answer`) is refused with exit 3, writing nothing; `wait`, `checkin`, `duty`,
  `handover` and `status` refuse `--as` it (exit 3; `start` says why and keeps exit 0). `duty status --all` shows it as
  `send-only (never read)`, and its `--json` entry gains `"send_only": true`; other entries are unchanged.
- 22 December 2026: `request list --all` (Request 04) lists every request under the mail root with the state on both
  sides (`asked:` waiting, claimed, answered, done or missing; `asker:` sent, answered or closed), days since the thread's
  newest message, `--for PROJECT`, `--open` and `--json`, reading only, from any folder. Also: `request` now refuses a
  shortened flag (`--ope` for `--open`), exit 2; write the flag in full.
- 22 December 2026: `move-history diary` (Request 126) works on a diary with no `## Log`, as the non-code and feeler
  templates lay one out: its dated `## ` headings are the entries, and the first line of the run says so. A diary with
  `## Log` is moved as before (with a first line only when it also has dated `## ` headings). A diary of dated list items
  is refused as before, now with the reason and `plan FILE --lines A-B` as the way to move it.
- 22 December 2026: `lobster-mail` and `request` refuse an option that takes one value when it is given twice (Request
  26), exit 2, writing nothing. Before, `send --to A --to B` sent to B only and exited 0: one send goes to one mailbox,
  so send once to each recipient. `--from` and `--waiting-for` may still be repeated. What was sent that way before
  cannot be found from the mail: a message records only the one `To` it went to.
- 22 December 2026: `move-history diary` (Request 128): a diary whose only entry holds 10 or more list items starting with a
  time or a date is refused, exit 2, with the reason and the `plan FILE --to HISTORY --lines A-B` way. Before, it said
  "Nothing to move", exit 0, and the file never shrank.
- 24 December 2026: a fourteenth command, `heat`, for a session on the Mac: `heat status` says how hot the Mac is by
  macOS's own level (0 nominal to 4 sleeping), and `heat wait --at-or-above LEVEL` or `--below LEVEL`, run in the
  background, returns when it gets there (exit 5 at the timeout, 4 when the level cannot be read); see "`heat`". It only
  reads. Nothing that exists changes.
- 24 December 2026: `script-guard` now refuses every command it has judged refused, also when the refusal cannot be
  logged. Before, a `~/.lobster-tools.conf` that was malformed, not UTF-8 or not readable (or a command or project name
  that could not be written to the log) made it say "refused" and then let the command run. It now says "this refusal is
  not logged" and why. Nothing to do: the hook takes effect at the next command.

- 25 December 2026: `lobster-mail start --project DIR`, the form the session-start hook runs, leaves the mailbox alone in
  a run that a timer of the Claude desktop app started (a scheduled task), and says so in one line. Before, such a run
  claimed and closed a waiting handover, and the project's next session found none. Nothing to do: hooks take it up at
  the next run. `start --as NAME` and every ordinary session are as before.
- 25 December 2026: `move-history` takes a line for a heading only when its `#` is at the left margin, in `plan` and `diary`
  alike. Before, a wrapped list line that happened to begin with `#`, indented one to three spaces, ended a section early,
  so only its first part moved. A real heading you indent is now plain text: `--section` cannot name it (`--lines` can).
- 25 December 2026: `job turn -- COMMAND` runs one command at a time over every project that uses it, in the
  session that asks, and ends with its exit code; `job list --turns` shows who has the turn; each run is a line
  in a shared record. See "`job turn`". Every `job` verb now refuses a shortened flag (`--time` for
  `--timeout`), exit 2: spell flags out. Nothing else in `job` changes.
- 25 December 2026: `lobster-mail wait --gather 10m` goes on for ten minutes after the first message and returns once,
  with all that came; `send`, `reply` and `handover` take `--urgent`, which ends a gathering at once and shows as
  `URGENT: ` in every listing. The listings' JSON has a new key, `urgent`. `start` says when to use each. While a watch
  gathers, `duty status` says until when (`gathering_until` in its JSON). Without the new flags nothing else changes,
  and older and newer versions read each other's mail.
- 25 December 2026: a fifteenth command, `diary add`, puts an entry in a project's `DIARY.md` with the date and time read
  from the clock; see "`diary add`". Nothing that exists changes. (Later that day: a line without a title gives the day too
  when the diary's last dated heading is of another day; and `move-history diary` counts a list item that starts with a time
  with its Z, `15:38Z`, as a dated one, as it did `15:38`.)
- 25 December 2026: `secrets set` at its prompt refuses a pasted value of more than one line, as `--stdin` did, and throws the
  rest of the paste away. Before, it stored the first line, said the value was set, and could leave the other lines to the
  shell, which shows and remembers them. **If you ever pasted a value of several lines there, look at your shell's history,
  and set that value anew.**
- 25 December 2026: `job turn` never starts a long run beside another. `--at-most` (and `TURN_AT_MOST`) now only says that it
  still waits and for whom; before, each run whose time had passed started beside the rest, and the Mac was overloaded. An
  `--under` run that goes on past `TURN_UNDER` is waited for. A `TURNS_DIR` that is not a full path is refused.
- 25 December 2026: `job` asks a lock, no longer a process number, whether a job whose runner stopped still runs; see "`job`".
  Before, a program that had been given the job's old number kept the queue shut, and `cancel --running` would have stopped
  it. A job with no lock to ask may now be "not known whether it still runs". A queue folder that cannot be read or written
  is a plain message, exit 1.
- 25 December 2026: `lobster-mail start` ends with 0 whatever it meets, says on standard output what it could not read, and
  closes the handover last. Before, a folder dropped into `new/`, or a `pace` file that was no text, ended it with an error
  after the handover was closed, and Claude Code shows a session nothing of a hook that fails. The same stray folder no longer
  stops `check`, `ack`, `wait` or `duty status --all`: it is listed as "cannot be read". Nothing to change in a hook.
- 25 December 2026: a mistake in `~/.lobster-tools.conf` no longer stops the mail or `secrets` when the root is given by its flag
  or its variable, and a wrong size limit no longer ends `session-check` with exit 2: it is told, and the default used.
- 25 December 2026: `request close` refuses while a reply waits in `new/`: `ack` and read it first. `ack` and `done` never write
  over a file of the same name, and take a `note.txt` by its name. A `duty/` left half made no longer keeps a mailbox from
  being watched. `session-check` tells first of a diary that has gone. `job wait` names the last job and how it ended, and
  refuses a queue that is not there, exit 4 (it said "empty", exit 0). `script-guard` knows `repeat` and `foreach`, a loop
  after `time` and what runs inside `${ }`, and no longer takes the words of an array for commands.
- 25 December 2026: `lobster-mail start` keeps within what Claude Code shows a session of a hook's output. A handover too long for that is
  cut, and its file named in the first lines: read it there. Before, a long one hid the waiting mail and what to do.
  Anything shorter is printed as before.
- 25 December 2026: `lobster-mail start` also names the last handover when it is closed already and no session has been on duty
  since, in case the start that closed it was shown to nobody: read the file it names if you have not.
- 25 December 2026: `job turn --clean COMMIT -- COMMAND` runs COMMAND on a clean copy of COMMIT, taken away afterwards, so that work can
  go on in the project's folder: `job turn --clean HEAD -- {project}/.venv/bin/pytest`. The run's line in the record has the
  full `commit`. Without the flag nothing changes.
- 25 December 2026: a sixteenth command, `commit-green`, commits tests alone while they wait for the code, and code only when `ruff` is
  clean and the tests named have just passed; see "`commit-green`". Nothing that exists changes.
- 25 December 2026: a seventeenth command, `near-tests`, prints the test files that a change concerns, for `pytest $(near-tests --for-pytest)` before
  the whole suite, and with `--commands` the commands that can load it; see "`near-tests`". Nothing that exists changes.
- 25 December 2026: two files for another project's code, to be copied: `whole.py` (files written whole, a stop held back over a few steps) and
  `stopeach.py` (for tests: stops a function at each of its calls to the system). No command changes.
- 25 December 2026: `commit-green` refuses when a test whose mark came off was skipped or left out; passes a stop on to pytest, so that fixtures are taken down;
  names, after a run that was killed, the test files that may be left with their marks off or on; and no longer lists a file named that has not changed.
- 25 December 2026: `job turn --clean` ends a git that hangs, after 5 minutes or at a second stop, and gives up the turn.
- 25 December 2026: two more files for another project's code: `running.py` (a program run, and at a stop asked once and given its time; it needs `whole.py`, whose
  `held_back` now gives the stops that have come) and `terminal.py` (for tests: a command at a real terminal). No command changes.
- 26 December 2026: an eighteenth command, `mac-state`, says the Mac's load, swap and largest program in one line; see "`mac-state`".
  Nothing that exists changes.
- 26 December 2026: `lobster-mail status --waiting-for`, and a `wait` that times out on such a status, now say when nobody is on
  duty at a project waited for, in one more line, and what to do. Exit codes are unchanged; `status --json` gains `duty_notes`
  only when there is something to say.
- 26 December 2026: another file for another project's tests, `typedline.py`: types a printed line as it stands, and runs nothing you have not chosen. No command changes.
- 26 December 2026: `session-check` (`model`, `context` and the memory size) and `keep-warm` go by `CLAUDE_CONFIG_DIR` when it is
  set and not empty, as Claude Code does for a second account, and never fall back to `~/.claude` from it. Nothing changes while it
  is not set.
- 26 December 2026: `commit-green --detached` commits on a commit checked out and no branch, in the main checkout or a linked
  worktree, unless a rebase, merge, cherry-pick, revert or bisect is under way there; its last line gives the commit's full id.
  Nothing changes without the flag.
- 26 December 2026: `near-tests --for-pytest` gives pytest a missing path on failure. Keep typing the first call before it: it is for a
  `near-tests` that does not start. Server reports now follow names as well as imports, and test selection follows more conftest
  dependencies, `python -m` entry points, namespace packages and `*_test.py` files.
