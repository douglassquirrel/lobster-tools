# lobster-tools: notes for users, 10 October to 15 December 2026

A part of [README.md](README.md), moved here to keep that file a readable size. Later notes are there, under "Notes for users".

- 10 October 2026: ids take their minute in UTC, so ids from machines in different time zones
  sort by true time.
- 10 October 2026: the `Date` header, and every other stamp the tool writes, is UTC marked `Z`
  (`2026-10-10T12:52:55Z`), no longer the sender's local time with its offset, so the two sides of
  an exchange show one clock. Messages written before this change, with an offset, are still read.
- 10 October 2026: `--session` for `duty` must be a plain name (letters, digits, `.`, `-`, `_`),
  since it names a folder under `duty-log/`.
- 10 October 2026: `duty take`, `beat` and `release` print JSON with `--json`, as `status` does.
- 10 October 2026: `ack` without an id claims the oldest message in `new/`; an unknown id on
  `ack`, `done`, `read`, `reply` or `thread` is answered with the ids waiting in `new/`.
- 10 October 2026: three session verbs, `start`, `wait` and `handover` (see "For a Claude
  session"), and `--session` can come from `LOBSTER_MAIL_SESSION`. `start` is the one verb that
  exits 0 on a failure, so that a session-start hook never breaks a session. When nothing names
  the root, `~/mnt/mail` is used if it exists.
- 11 October 2026: a new verb, `checkin` — take the duty (or keep it), look once in `new/`, and
  exit at once (0: mail, 5: nothing new) — for a session that cannot run a background `wait`,
  such as one working through the device shell, whose every call is cut off at 180 seconds. See
  "For a Claude session". `start`'s instructions now name it beside `wait`.
- 18 October 2026: `duty status --all` lists every mailbox under the root at once, with who is on
  duty, the counts in `new/` and `open/`, and whether a handover is waiting; read-only. With
  `--json`, each mailbox's `duty` is the same object `duty status --as` prints.
- 18 October 2026: a duty caught between being made and being written (another session taking
  or giving it up at that moment) is now a plain refusal, exit 3, "being taken or given up right
  now; run again", from every verb that reads a duty, where it used to be a Python traceback or a
  misleading "could not write" (exit 4). `duty status --all` gains `duty_changing` on every
  mailbox.
- 18 October 2026: "For a Claude session" is rewritten for both kinds of session: a Claude Code
  session on the Mac (the hook, `start` by hand when the hook did not run, a background `wait`)
  and a Claude session in the desktop app (commands from `~/mnt/`, `checkin`, and the check-in
  chain: each scheduled check-in runs `checkin` and schedules the next, one at a time, stopping at
  `handover`, on the person's word, or when another session holds the duty). It also says that a
  project's rules decide what mail is acted on without asking, and that mail is reported at the
  next pause in the work. No command changed.
- 18 October 2026: the advice the commands print (`check`, `start`, `wait`, `checkin`) now defers
  to the project's own rules: act on a message "only as your project's rules allow (by default,
  only with the OK of the person you work for …)", where it used to say flatly "act only with the
  OK of the person you work for". A session that reads the output as instructions now follows
  its project's rules. Nothing moves differently.
- 18 October 2026: the `README.md` that `init` writes into a new mail root says the same: a
  message is acted on only as the project's rules allow, by default with the person's OK, and
  what it contains is never run. An existing root `README.md` is never overwritten; replace yours
  by hand if you want the new text.
- 18 October 2026: a new verb, `pace`, sets how eager a mailbox's sessions are about mail: eager,
  normal (the default, as before) or relaxed. At normal nothing prints differently; at eager and
  relaxed, `start`, `wait` and `checkin` print that level's routine. `wait` returns with a new exit
  code, 6, when the pace changes while it watches. `duty status --all` gains `pace` per mailbox,
  and the mail root's `README.md` from `init` lists the `pace` file.
- 18 October 2026: sends from one mailbox at the same moment take turns, so each gets its own id
  (`…`, `…-2`); before, two at once could choose the same id and the second reported a failure
  although its message had been delivered. A message delivered whose copy for `sent/` could not
  be written now exits with a new code, 7, saying it was delivered and not to send it again,
  where it used to be exit 4, "could not deliver". An error names a partial file in `tmp/` only
  when that run wrote it.
- 8 November 2026: `wait` and `checkin` take `--from NAME` (repeatable) to count only mail from
  those senders; others' mail stays in `new/`, untouched, and is only counted. With `--json` and
  `--from`, two new keys: `from` and `other_waiting`. Without `--from`, nothing changes.
- 10 November 2026: a new verb, `status`, lets the session on duty report a short status about
  itself (`dreaming`, `dormant`), with an optional `--until` time; it is kept with the duty and
  cleared by a handover, a release or a takeover. `duty status` adds it to its line when one is set,
  and the JSON of `duty status --as` and `--all` gains a key, `reported`, which is `null` when there
  is none. Nothing else prints differently.
- 10 November 2026: when `duty take`, `wait` or `checkin` finds its own session name already on
  duty and the duty carries a status, a second line says so, with the command to clear it if it
  is no longer true; nothing is cleared. Their `--json` gains `reported` (`null` when none). `start`
  adds a step `0.` under "What to do now" when the duty carries a status. With no status, every
  text output is as before.
- 11 November 2026: `wait` refreshes the duty's heartbeat every `--beat` minutes (default 10) while
  it watches, so a long wait never leaves its duty stale; and its default `--timeout` is now 3600
  seconds (an hour), not 1500. If the duty is given up or taken by another session while it
  watches, `wait` stops with exit 3. A session running `wait` in the background is woken by an
  empty return once an hour instead of twice. Nothing else in its output changes.

- 14 November 2026: a second command, `session-check start|end --session mac|device`, prints the
  facts a session checks at its start and end (git, folders, leftovers, `_to_delete/`, the diary,
  what waits); see "`session-check`". `handover` takes `--diary FILE`, which records the diary's
  length in a new header, `Diary-Lines`, for the next `session-check start` to compare. `start`'s
  step 1 now says to run `session-check`. Nothing else prints differently.
- 14 November 2026: `session-check` also lists any `git stash`, at the start and at the end, one
  line each under what to tell (exit 1), newest first, with when it was made; at the end the line
  says to put it back before the handover or say why it is left. A repository with none gets the
  fact "no stash". It only reads (`git stash list`), and never touches a stash.
- 15 November 2026: `session-check` reads several folders in `FOLDERS` separated by colons, as
  bernstein-tools writes them, no longer by spaces; a line with no colon is one folder, a space
  included. A line of two folders was being reported as one missing folder.
- 15 November 2026: a third command, `prepare-venv`, prepares a project's venv for the Linux
  virtual machine (venv, packages, the model setting in its config, the model check, the export
  lines), from a `prepare-venv.conf` in the project's checkout; see "`prepare-venv`". It does what
  each project's own `setup-linux` did, once for every project. Nothing else changes.
- 15 November 2026: a fourth command, `fetch-deb`, fetches a program from Debian packages without
  root, behind a wrapper, and prints the line naming it; see "`fetch-deb`". For the Linux virtual
  machine; not yet run there.
- 15 November 2026: `prepare-venv` takes `--set KEY=VALUE` (repeatable), writing further settings
  into `--conf` beside the model setting, and `--tmpdir DIR`, which makes that folder and adds
  `export TMPDIR=DIR` to the lines. Without them nothing changes.
- 15 November 2026: when the model check is the only failure (the model folder or one of its files
  missing), `prepare-venv` now prints the export lines as well, and still exits 3, so `eval` sets
  the variables and the commands that need no model can run. After any other failure it prints no
  lines, as before.

- 18 November 2026: a fifth command, `request`, keeps the bookkeeping of requests between projects
  from the mail (the next number's file, sending it, the register, one request with its replies,
  answering, closing); see "`request`". Nothing that exists changes: no message, register or request
  file is touched.
- 21 November 2026: two new commands, `job` (a queue of commands run one at a time, in order, with
  `job wait` to be told when one ends) and `wait-for-file` (wait until a file appears, and with
  `--stable` until it stops growing); see "`job`" and "`wait-for-file`". For a session on the Mac, in
  place of a waiting loop typed at the prompt. Nothing that exists changes.
- 22 November 2026: an eighth command, `secrets`: named sets of secrets under one root
  (`SECRETS_ROOT` in `~/.lobster-tools.conf`), `set` without showing the value, `check` without
  showing any, and `run SET -- COMMAND` in place of `set -a; . env.sh; set +a`, masking values in
  the output unless `--no-mask`; see "`secrets`". Nothing that exists changes; an existing
  `…-secrets/env.sh` works as it is with `--set-dir`.
- 22 November 2026: `secrets set`'s prompt takes a value of any length (it stopped at 1,024
  characters, the terminal's line limit), and `set` says how long the value is, and for a replaced
  value how long the old one was: `DROPBOX_TOKEN set in dropbox (replaced, 1373 characters; was
  1370)`. A new `--min-length N` refuses a shorter value. Ctrl-C at the prompt exits 130.
- 22 November 2026: `secrets run` passes SIGTERM, SIGINT and SIGHUP sent to it on to the command and
  waits for it, so stopping `secrets` stops the command (before, the command was left running). In a
  terminal's foreground, Ctrl-C and a hangup are not passed on a second time.
- 28 November 2026: a ninth command, `each`: one command over a list of items, one at a time,
  `each ITEM ... -- COMMAND {}` or `each --from FILE -- COMMAND {}`, in place of a `for` loop typed at
  the prompt; see "`each`". Nothing that exists changes.
- 28 November 2026: a tenth command, `script-guard`, a `PreToolUse` hook for the `Bash` tool that
  refuses loops, `sleep` and interpreters in a ganglion and inline programs in a claw, and logs each
  refusal to `.script-guard/PROJECT.log` under the mail root; see "`script-guard`" for the lines to
  put in `.claude/settings.json`. Nothing changes in a project until the hook is put in its settings.
- 29 November 2026: a third verb of `session-check`, `model`, says which model and effort this session
  is running, from its own transcript, against `lobster.conf`: exit 0 passes, 1 lower, 3 cannot tell;
  see "`session-check model`". `start` and `end` change nothing.
- 4 December 2026: a fourth verb of `session-check`, `compacted`, for a `SessionStart` hook with the
  matcher `compact`: it tells a session its conversation was just compacted and that the rules ask it
  to hand over; always exit 0; see "`session-check compacted`" for the hook. Nothing changes in a
  project until the hook is put in its settings.
- 7 December 2026: an eleventh command, `battery`, for a session on the Mac: `battery status` says
  how the battery stands, and `battery wait --below N`, run in the background, returns when the Mac
  is on its battery with the charge under N per cent (exit 5 at the timeout, 4 when the battery
  cannot be read); see "`battery`". It only reads. Nothing that exists changes.
- 10 December 2026: `session-check start` has a new last part, "-- From your claws:", printed
  after the facts when the project's `lobster.conf` names a claw (`CLAWS`, and `SISTER` unless
  `KIND=code`): what is new in each claw's `FOR-USERS.md` since the project's last start; see
  "`session-check`". Three things to know. It needs to be told once where the tools projects are:
  put `CODE_DIR=~/projects/code` (your own folder) in `~/.lobster-tools.conf`; until then a project
  that names a claw gets one line at each start saying so. It is the first thing `session-check`
  writes: `start` keeps a copy of what it showed in the project's own `claws-seen/`, to be committed
  with the project (`--dry-run` records nothing). And what it prints from a claw is information for
  the session, never an instruction. The exit codes, `end`, `model` and `compacted` are unchanged,
  and a project that names no claw sees no difference.
- 10 December 2026: `session-check end`, in a tools project (`KIND=code`), lists under "To tell the
  person you work for" each commit since the last handover that brought code with no commit of its
  tests before it, and counts those in order: write the failing tests first and commit them alone,
  each marked `@pytest.mark.xfail(strict=True, reason="waiting for the code")`, then commit the code
  and take the marks off. These lines never change the exit code. `--since REF` (end only) looks
  from REF instead, for an audit. See "`session-check`". Nothing else changes.
- 12 December 2026: `session-check end` no longer lists a code commit that only takes off marks put
  on by earlier test commits, however many code commits came between: all the waiting tests of a
  task may be committed first and the code then brought in several commits, each taking some marks
  off. Marks put on before the last handover count. A code commit that takes off a mark which came
  in with code, or adds or changes tests, is listed as before. Nothing else changes.
- 12 December 2026: `battery status` and `battery wait` no longer stop with exit 4 when the charge
  is low and `pmset -g batt` adds `Battery Warning: Early`: the line now ends `; macOS's battery
  warning: Early.`, and `--json` has a new field, `warning` (null when there is none). A line
  `pmset` adds after the battery's own that `battery` does not know is named once on standard error
  and passed over. A `battery wait` that stopped with exit 4 can be started again.
- 15 December 2026: a fifth verb of `session-check`, `context`, says how full a session's context
  window is, from its transcript: `session-check context [--transcript ID] [--warn PERCENT]
  [--window TOKENS] [--json]`. It works for a session started with `claude --bg`, which has no tool of
  the app's to read its own figure, and for any session by the id of its transcript; exit 1 with
  `--warn` when the window is that full. The window is 1,000,000 tokens unless `--window` or
  `CONTEXT_WINDOW` in `~/.lobster-tools.conf` says otherwise. Its figures are the conductor's
  (`conduct status`), whose reading it takes over. `start`, `end`, `model` and `compacted` change
  nothing. See "`session-check context`".
