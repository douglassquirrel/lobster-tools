# lobster-tools: files for another project's code

A part of [README.md](README.md), moved here to keep that file a readable size.

### Files for another project's code: `whole.py`, `running.py`, `stopeach.py`, `terminal.py`, `typedline.py`

Not commands: files of `lobstertools/` that another Python project may copy into its own code (Python 3.9 or newer, the standard library), each alone, but `running.py`
together with `whole.py`.
Keep the lines at the top, which say where the copy is from and its date. A copy, since projects here do not import each other, and some code runs on servers
where this checkout is not.

**`whole.py`** puts files in place so that no stop (Ctrl-C, SIGTERM, a closed terminal) and no full disk leaves a part of one:

- `write_whole(path, data)`: the old file or the new, never a part. Written beside it, to the disk (`fsync`), and renamed. It keeps its mode; a symbolic link stays
  one, and another name of the same file (a hard link) keeps the old text.
- `put_if_free(ready, path)`: a finished file gets its name, or `FileExistsError` when somebody has it, and both stay. On a disk without hard links (exFAT) too: there a
  kill at the wrong moment can leave an empty file of that name.
- `put_together([(ready, path), ...], (ready, main))`: finished files get their names, all or none, and the main one is never there without the others, also after a
  kill. **A file that has one of the names is replaced, and removed at the end:** a caller that must not lose it looks first. It checks before it moves anything: a place given twice, a
  ready file that is not there, a folder in the way. It writes the new files and names to the disk before it removes the old.
- `with held_back(): ...`: a stop that comes in it is acted on after it, by the handler that was there before; so is any other signal the program has a
  handler for, such as a time limit by `SIGALRM`. The first three do this by themselves. A program started in it can be stopped as ever. In another thread
  than the main one no stop is held back.

A pair is (from, to), and all files of a call are on one disk. **After a stop the work is done or not begun** (or undone, when an error came as well), never half done: a caller that
gets a `KeyboardInterrupt` looks before it says which.

After an error, any error, everything is as it was before. Where that cannot be, `NotPut`, an `OSError`, names in `left` what is left behind; its `done` is `True` when the new files are in
place all the same, and only an old one could not be removed or the disk did not confirm the last write.

**`running.py`** runs a program and, when your command is stopped meanwhile, gives it its time:

```python
def then(ended):                                    # at a stop, before the stop goes its way, or when a limit was reached
    if ended.more:                                  # it, or what it had started, may still be writing there: remove nothing, but say what to do
        print("when nothing of group %s runs any more: ssh server rm -r jobs/17" % ended.pid, file=sys.stderr)
    else:
        running.clear_up(["ssh", "-o", "BatchMode=yes", "server", "rm -r jobs/17"], limit=60)
    running.say(ended)                              # last, so that a terminal that is held (Ctrl-S) holds up nothing but words

done = running.run(["server-copy", "film", "server:jobs/17"], time=70, after=running.LEAVE, told=then)
```

- **`run`** gives back `code`, `out`, `err` (bytes), `how` it ended, and `why` it was to end before its time: `None` (it was not), `"stop"` or `"limit"`. At a Ctrl-C, a SIGTERM, a closed window or a SIGQUIT, or after
  `limit` seconds, the program is asked to end **once**, with the signal `ask` (SIGTERM; SIGINT for pytest; `None` for one that must not be cut, git say), and given `time` seconds; who waits is told so on standard error.
  Further stops are only noted. Then it is killed with what is in its group (`KILL`), or left and named with its process number and the files it writes to (`LEAVE`; the default for one that is not asked).
  Then `told` is called; unless you give one, a line on standard error says what there is to say. After that a stop goes its way, to the handler that was there before: it is never lost.
- **After a limit look at `why`, not only at `code`:** a program that ends tidily when asked may end with 0, and one that was left has no code.
- **`clear_up`** is for what must be cleared up after a stop: no stop asks it to end. A Ctrl-C leaves the *waiting*; the clearing up goes on by itself, and is named. One that could not be started, or ended with another code
  than 0, is said, with its last line. Where no file can be made (a full disk) it runs all the same.
- **One that was left, or left something behind (`more`), may still be writing:** do not clear up under it. `more` is `True` for both.
- **`told` hears only of a stop that comes while this `run` waits,** not of one between two runs: what must be cleared up belongs in your own `except` or `finally` as well.
- **Once is certain,** since the program has a session of its own, where no signal of the terminal's reaches it. The price: it cannot ask anything at the terminal (a password, a passphrase, ssh's question about a
  host it does not know), Ctrl-Z does not hold it, and it runs on when your command is killed outright (SIGKILL).
- **A program that itself uses `run`** must be given more `time` than it gives. What has a session of its own is not seen from outside: "still runs in its group" is all that can be known.
- What the program writes goes to files, so none that is left ends for want of a reader. They lie in the folder for temporary files, readable by your account alone (set `tempfile.tempdir` or `TMPDIR` where that may
  not be), and are removed at the end; those of a program that was left are yours to remove, and all stay when your command is killed outright.
  **Nothing in them is masked:** under `secrets run` a program that prints a key puts it in these files.
- It works in the main thread alone, and says so in another. It does not show what the program writes while it runs.

**`terminal.py`** holds two things. **A question for something private** that ends safely, whatever is typed after it: `ask_private(prompt, tries=1, shown=False)` asks at the terminal (an empty answer asks again, up to
`tries`, then `""`), throws away what was typed ahead, and leaves as the screen's last line "nothing more is asked: what you type now goes to the shell". A command that asks twice, or prints more afterwards, gives `last=False`
and calls `nothing_more()` once, at its very end; a command that refuses before it asks calls `nothing_more()` too. It raises `NoTerminal`, `Stopped` (Ctrl-C, SIGTERM, a closed window) and `Refused` (several lines, not UTF-8, a key that is not text).
**It may be copied for a passphrase too** (the mends were read and passed, 31 December 2026). Before a person's passphrase goes through a copy, do two things, since it has only run on a Mac: run `tests/tier2/test_terminal_mends.py` on Linux; and try it by hand on a throwaway Ubuntu machine with invented answers, through `ssh -t` and `sudo`, once inside `tmux`: a try too many, a paste of three lines, words typed while it refuses. Neither the shell's history nor the command log may then hold any of them.
**For the person:** wait for the prompt, since what is typed before it stands readable on the screen. **For a copy:** with `last=False`, catch everything, also a stop, print it, and call `nothing_more()` last of all, also when `ask_private` raises.
**The limit:** throwing away what was typed ahead does not stop what is typed afterwards, so print nothing after that line. "All has come" means 0.2 s of quiet: the rest of a paste that pauses longer goes to the shell.
**And, for tests,** a command at a real terminal, stopped as a person stops it, so that the system decides who hears of it. `with Terminal(argv) as window:`, then `ctrl_c()` (the command and all in its
group), `close()` (the window closed), `term()` (the command alone), `wait(seconds)` for the exit code (-N when signal N ended it), `text()` for what was shown. At the end of the `with`, also when the test has failed,
the command and its group are killed if they still run; what it had started outside its group is named. A test that signals the command alone does not see what a Ctrl-C does to what it has started.

**`typedline.py`** is for tests: it types a line that your command tells a person to type, as it stands, to see that **the shell finds the program and the program
understands the words**. A test that only looks whether the text is printed does not see a bare name that is not on the PATH, or a flag left out.

```python
type_line(line, str(tmp_path), Parser(my_parse))             # found by the shell; the words go to your parser, and nothing runs
done = type_line(line, str(tmp_path), DryRun(of=(CLAW,)))    # typed by /bin/sh, with --dry-run added at its end
type_line(line, str(tmp_path), Harmless(of=(CLAW,)))         # typed as it stands: you vouch for the program
```

- **Nothing runs unless you choose** how it is made safe: without the third argument the line is refused. With `DryRun` and `Harmless` it is really typed, so they run only
  a program that lies at, or under, a path you name in `of=` (your command's own, or your stand-in's), and nothing without it. Each is a whole path, and not `/`.
- **A dry run is only as good as the program's flag.** A line with `--` in it is refused under `DryRun`, since the flag would be a plain word after it. So would it be to
  a program that hands on every word after its own without a `--`: choose `Parser` for that one.
- The line is typed in the folder you give, with none of your test's variables, a PATH of the system's folders alone, and that folder as `HOME` (`home=` to say
  another, for a line with `~/`). Programs may leave things there: macOS's `python3` leaves a `Library`.
- **Never run:** `sudo`, `ssh`, shells, `env`, `xargs`, `open` and the like, and any name in `never=`, in the program's place or after `--` (`sudo` and `ssh`
  anywhere: your own verb may be `open`). A `Parser` looks at their words (after `sudo`, the program's own; for `ssh`, the host and the command as one string).
- **Refused whole** (`Refused`): two commands, a pipe, a redirection, `$`, a backquote, a second line, a comment, a place to fill in (`NAME`, `<file>`; `literal=("TERM",)`
  for a word in capitals that is meant as it stands), and a word of the shell itself (`if`, `cd`, `exit`). A place to fill in is seen only when it is a whole word of
  three capitals or more: `--name=NAME`, `out/NAME.mp4` and `NN` are not caught.
- **`Failed`** (an `AssertionError`) names the line and says **not found** (also a file that may not be run, with that reason), **not understood** (argparse's way, exit 2
  with `usage:` on standard error) or **crashed** (a traceback, such as a module found only with your test's PATH). **Exit 2 without `usage:` is `Refused`**, since it
  cannot be told: give `misread=lambda code, out, err: ...` to say what your command means. Any other exit code counts as understood: your command may rightly refuse.
  A line that does not end is given up after `timeout=` seconds (30).

**`stopeach.py`** is for tests: it runs a function again and again, and stops it at each of its calls to the system in turn, which it finds by running:

```python
def look(ended):                                    # what must hold, however the run ended
    assert path.read_text() in ("old", "new")

stopeach.after_each(run, look, signal.SIGTERM, scene=make_the_files)
stopeach.after_each(run, look, OSError(errno.ENOSPC, "No space left on device"), scene=make_the_files)
```

A signal comes just after a call has ended; an error stands in place of the call, but for the closing of a file, which is done and then fails, as a real one does. When `look` finds
something wrong, the test fails with the place: "stopped at posix.close, call 7 of the run". It fails too when it could not look everywhere: when the last run, which nothing
stopped, failed or made other calls than the first, or when no call was seen at all. It found such a gap in `whole.py` itself as it was written. `signal.SIGINT` comes as a
`KeyboardInterrupt`, as Ctrl-C does. Another signal raises too, as in a program with a handler for it: one without a handler dies of SIGTERM at once, and that, like a kill (SIGKILL),
it cannot stand for.

**`after_each` returns the places it stopped at: look whether the calls that matter are among them.** It does not see what a program that was started does, another thread, or
what C code does for itself: `for line in handle`, a function of the system's handed on (`functools.partial(os.replace, a, b)`, `map(os.stat, paths)`), `sqlite3`, `ssl`.
A lock that only the end of the program lets go of is still held in the next run.

