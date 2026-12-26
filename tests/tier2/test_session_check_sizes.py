"""session-check's sizes (Requests 86 and 82; PLAN.md "`session-check` warns of a large file in git and
a large history"; "Settled" 98), through check.main on the invented project of test_session_check, with
its stub git answering the listings of objects, the index and the history from an invented spec. Big
files are sparse (truncated to a size, nothing written in them). No real git, no network."""
# ruff: noqa: F811  (every test takes the fixture env by the name it is imported under)
import json

import pytest
from test_session_check import env, facts, tell  # noqa: F401  (env: fixture)

from lobstertools import check

MB = 1000000
BIG_RULE = '(LOBSTER-RULES.md, "Logs and big files stay out of git")'


def objects(**blobs):
    """The listing `cat-file --batch-all-objects --batch-check` gives: a tree and a commit, and BLOBS."""
    lines = ["t0 tree 120", "c0 commit 230"] + ["%s blob %d" % (oid, size)
                                                 for oid, size in blobs.items()]
    return "".join(line + "\n" for line in lines)


def outer(env):
    return env.spec["repos"][str(env.project)]


def inner(env):
    return env.spec["repos"][str(env.project / "garden-tools")]


def verbs(env):
    return [c["args"][2] for c in env.calls()]


# 1. A tracked or staged file over GIT_FILE_WARN


def test_a_staged_file_of_21_mb_is_told_by_name_and_size(env):
    outer(env).update(objects=objects(a1=21 * MB, a2=19 * MB),
                      ls_files="100644 a1 0\tlogs/big run.log\x00100644 a2 0\tdata/ok.bin\0")
    code, out, err = env.run("start")
    assert tell(out) == ["git, garden-tools-code: logs/big run.log is 21.0 MB, over 20.0 MB: keep big "
                         "files out of git " + BIG_RULE]
    assert (code, err) == (1, "")


def test_a_file_changed_in_the_work_tree_is_measured_there_and_19_mb_is_not_told(env):
    (env.project / "notes").mkdir()
    with open(env.project / "notes" / "café $x.log", "wb") as handle:
        handle.truncate(21 * MB)
    with open(env.project / "small.log", "wb") as handle:
        handle.truncate(19 * MB)
    outer(env)["status"] = "# branch.oid 1\0# branch.head main\0? notes/café $x.log\0? small.log\0"
    _code, out, _ = env.run("end")
    told = [x for x in tell(out) if "MB" in x]
    assert told == ["git, garden-tools-code: notes/café $x.log is 21.0 MB, over 20.0 MB: keep big "
                    "files out of git " + BIG_RULE]


# 2. A blob in the history over GIT_BLOB_WARN, or over GitHub's 100 MB


@pytest.mark.git_program
def test_a_file_of_120_mb_deleted_later_is_still_a_fault_with_its_commit(env):
    inner(env).update(objects=objects(b1=120 * MB), rev_list="c0\nt0 \nb1 server-log/day.log\n",
                      found={"b1": "abc1234\nfed9876\n"})
    code, out, _ = env.run("start")
    assert tell(out) == [("git, garden-tools-code/garden-tools: GitHub will refuse a push of this "
                         "history: server-log/day.log is 120.0 MB in commit abc1234 (1 version in "
                         "the history)")]
    assert code == 1
    found = [c["args"][3:] for c in env.calls() if "--find-object=b1" in c["args"]]
    assert found == [["--all", "--reverse", "--format=%h", "--find-object=b1"]]


def test_a_file_committed_ten_times_growing_past_50_mb_is_said_once(env):
    grown = {"g%d" % i: (i + 1) * 6 * MB for i in range(10)}         # 6 MB up to 60 MB
    inner(env).update(objects=objects(**grown),
                      rev_list="".join("%s logs/grow.log\n" % oid for oid in grown),
                      found={"g9": "1234abc\n"})
    _, out, _ = env.run("start")
    assert tell(out) == [("git, garden-tools-code/garden-tools: logs/grow.log is 60.0 MB in commit "
                         "1234abc (10 versions in the history), over 50.0 MB, where GitHub warns")]


def test_a_dangling_blob_that_no_push_would_send_is_not_told(env):
    inner(env).update(objects=objects(d1=150 * MB), rev_list="c0\nt0 \n")
    code, out, _ = env.run("start")
    assert (code, tell(out)) == (0, [])
    assert "rev-list" in verbs(env)          # it was looked for, and not found in the history


def test_both_repositories_are_looked_at_and_each_named(env):
    outer(env).update(objects=objects(o1=55 * MB), rev_list="o1 big.bin\n", found={"o1": "aaa1111\n"})
    inner(env).update(objects=objects(i1=56 * MB), rev_list="i1 big.bin\n", found={"i1": "bbb2222\n"})
    _, out, _ = env.run("end")
    told = [x for x in tell(out) if "GitHub warns" in x]
    assert told == [
        ("git, garden-tools-code: big.bin is 55.0 MB in commit aaa1111 (1 version in the history), "
        "over 50.0 MB, where GitHub warns"),
        ("git, garden-tools-code/garden-tools: big.bin is 56.0 MB in commit bbb2222 (1 version in the "
        "history), over 50.0 MB, where GitHub warns")]


def test_when_no_blob_is_over_the_smallest_limit_only_the_one_listing_is_asked_for(env):
    outer(env)["objects"] = objects(s1=19 * MB)
    env.run("start")
    sizes_calls = [c["args"][2:] for c in env.calls() if c["args"][2] in ("cat-file", "ls-files",
                                                                          "rev-list")]
    assert sizes_calls == [["cat-file", "--batch-all-objects",
                            "--batch-check=%(objectname) %(objecttype) %(objectsize)"]] * 2
    assert not [c for c in env.calls() if any(a.startswith("--find-object") for a in c["args"])]


def test_a_listing_that_fails_cannot_be_told(env):
    inner(env)["objects_fails"] = True
    code, out, _ = env.run("start")
    assert code == 3
    assert ("git, garden-tools-code/garden-tools: the sizes in git could not be read: fatal: object "
            "database went wrong") in tell(out)


# 3. The history's size


def test_the_history_size_is_always_a_fact_and_told_over_500_mb(env):
    pack = env.project / ".git" / "objects" / "pack"
    pack.mkdir(parents=True)
    with open(pack / "pack-1.pack", "wb") as handle:
        handle.truncate(600 * MB)
    _code, out, _ = env.run("start")
    assert tell(out) == [("git, garden-tools-code: the history is 600.0 MB, over 500.0 MB: look for "
                         "big files in it before the next push")]
    assert "git, garden-tools-code: history 600.0 MB (packed and loose)" in facts(out)
    assert "git, garden-tools-code/garden-tools: history 0 bytes (packed and loose)" in facts(out)


# The limits


def test_the_limits_in_the_config_are_followed(env):
    (env.home / ".lobster-tools.conf").write_text(
        "GIT_FILE_WARN=1,000\nGIT_BLOB_WARN=2000\nGIT_HISTORY_WARN=10\nCLAUDE_MD_WARN=5\n"
        "MEMORY_WARN=1\n", encoding="utf-8")
    (env.project / "CLAUDE.md").write_bytes(b"x" * 6)
    inner(env).update(objects=objects(f1=1500), ls_files="100644 f1 0\tsmall.txt\0",
                      rev_list="f1 small.txt\n")
    _, out, _ = env.run("start")
    assert tell(out) == [
        "git, garden-tools-code/garden-tools: small.txt is 1.5 kB, over 1.0 kB: keep big files out "
        "of git " + BIG_RULE,
        "CLAUDE.md is 6 bytes with what it names, over 5: move history out of it before you hand over"]


def test_a_bad_limit_is_told_and_the_whole_check_made_with_the_default(env):
    (env.home / ".lobster-tools.conf").write_text("MEMORY_WARN=a lot\nCLAUDE_MD_WARN=5\n", encoding="utf-8")
    (env.project / "CLAUDE.md").write_bytes(b"x" * 6)
    code, out, err = env.run("start")
    assert (code, err) == (1, "")
    assert tell(out) == [
        ('MEMORY_WARN in ~/.lobster-tools.conf is "a lot", so the default, 20,000, is used: give a whole number of '
        "bytes, such as 20000000"),
        "CLAUDE.md is 6 bytes with what it names, over 5: move history out of it before you hand over"]


def test_a_settings_file_that_cannot_be_understood_is_told_and_the_defaults_used(env):
    (env.home / ".lobster-tools.conf").write_text("MEMORY_WARN=1\na stray word\n", encoding="utf-8")
    code, out, err = env.run("end")
    assert (code, err) == (1, "")
    assert tell(out) == [("~/.lobster-tools.conf cannot be read, so none of its settings is used: line 2 of the config "
                         "file is not KEY=value: 'a stray word'")]


# Request 82: CLAUDE.md and the memory


@pytest.mark.parametrize("size, told", [(41000, True), (39000, False)])
def test_claude_md_over_40000_bytes_is_told_and_under_it_is_a_fact(env, size, told):
    (env.project / "CLAUDE.md").write_bytes(b"x" * size)
    _code, out, _ = env.run("start")
    line = ("CLAUDE.md is %s bytes with what it names, over 40,000: move history out of it before you "
            "hand over" % format(size, ","))
    assert tell(out) == ([line] if told else [])
    assert "CLAUDE.md: %s bytes with what it names" % format(size, ",") in facts(out)


def test_claude_md_counts_what_it_names_and_lobster_rules_is_measured_on_its_own(env):
    (env.project / "CLAUDE.md").write_bytes(b"# x\n@LOBSTER-RULES.md\n@PLAN.md\n")
    (env.project / "LOBSTER-RULES.md").write_bytes(b"r" * 71954)
    (env.project / "LOBSTER-REFERENCE.md").write_bytes(b"f" * 90000)
    (env.project / "PLAN.md").write_bytes(b"p" * 40000)
    _, out, _ = env.run("start")
    assert tell(out) == [
        ("CLAUDE.md is 40,031 bytes with what it names, over 40,000: move history out of it before "
        "you hand over"),
        ("LOBSTER-RULES.md is 71,954 bytes, over 40,000: tell bernstein, whose file it is (it is "
        "never trimmed here)")]
    assert facts(out)[-2:] == ["CLAUDE.md: 40,031 bytes with what it names",
                               "LOBSTER-RULES.md: 71,954 bytes"]
    assert not [x for x in out.splitlines() if "REFERENCE" in x]


def memory_folder(env):
    from lobstertools import sizes
    return env.home / ".claude" / "projects" / sizes.memory_folder_name(str(env.project)) / "memory"


def test_three_memory_files_over_the_limit_are_told_with_their_sum(env):
    folder = memory_folder(env)
    folder.mkdir(parents=True)
    for name, size in (("MEMORY.md", 1000), ("a.md", 9000), ("b.md", 11000)):
        (folder / name).write_bytes(b"m" * size)
    _code, out, _ = env.run("end")
    assert ("the Claude Code memory is 21,000 bytes in 3 files, over 20,000: merge or trim it before "
            "you hand over (%s)" % folder) in tell(out)
    assert "the Claude Code memory: 21,000 bytes in 3 files" in facts(out)


def test_no_claude_md_and_no_memory_folder_say_nothing_to_tell(env):
    code, out, _ = env.run("start")
    assert (code, tell(out)) == (0, [])
    assert "CLAUDE.md: none" in facts(out)
    assert not [x for x in facts(out) if "memory" in x]


# --json


def test_json_gives_the_figures_whatever_they_are_and_records_nothing(env):
    (env.project / "CLAUDE.md").write_bytes(b"x" * 10)
    inner(env).update(objects=objects(b1=120 * MB), rev_list="b1 server-log/day.log\n",
                      found={"b1": "abc1234\n"})
    code, out, err = env.run("start", "--json")
    figures = json.loads(out)
    assert (code, err) == (1, "")
    assert figures["exit"] == 1 and figures["when"] == "start"
    assert figures["tell"][0].startswith("git, garden-tools-code/garden-tools: GitHub will refuse")
    assert "CLAUDE.md: 10 bytes with what it names" in figures["facts"]
    assert figures["sizes"] == {
        "limits": {"GIT_FILE_WARN": 20000000, "GIT_BLOB_WARN": 50000000,
                   "GIT_HISTORY_WARN": 500000000, "CLAUDE_MD_WARN": 40000, "MEMORY_WARN": 20000,
                   "PLAN_MD_WARN": 100000, "DIARY_MD_WARN": 100000, "README_MD_WARN": 250000,
                   "ANSWERED_QUESTIONS_MD_WARN": 200000, "OPEN_QUESTIONS_MD_WARN": 200000},
        "repositories": [
            {"name": "garden-tools-code", "history_bytes": 0, "files_over": [], "blobs_over": []},
            {"name": "garden-tools-code/garden-tools", "history_bytes": 0, "files_over": [],
             "blobs_over": [{"path": "server-log/day.log", "bytes": 120000000, "versions": 1,
                             "commit": "abc1234"}]}],
        "claude_md": {"bytes": 10}, "lobster_rules_md": None,
        "memory": None, "plan_md": None, "diary_md": {"bytes": 50}, "readme_md": [],
        "answered_questions_md": None, "open_questions_md": None}
    assert not (env.project / "claws-seen").exists()


# Reading only


@pytest.mark.parametrize("args", [["ls-files", "-s", "-z"], ["rev-list", "--objects", "--all"],
                                  ["count-objects", "-v"],
                                  ["cat-file", "--batch-all-objects", "--batch-check=%(objectsize)"]])
def test_run_git_allows_the_reading_verbs_of_the_sizes(args):
    assert check.reading(args)


@pytest.mark.parametrize("args", [["cat-file", "-p", "abc"], ["cat-file", "--batch"],
                                  ["cat-file", "--batch-all-objects", "--batch"],
                                  ["cat-file", "blob", "abc"], ["gc"], ["repack", "-a"]])
def test_run_git_refuses_cat_file_but_for_sizes_and_any_writing_verb(args):
    with pytest.raises(ValueError):
        check.run_git("/nowhere", args)


def test_every_git_call_of_a_run_with_a_big_blob_is_a_reading_verb(env):
    inner(env).update(objects=objects(b1=120 * MB), ls_files="100644 b1 0\tx.log\0",
                      rev_list="b1 x.log\n", found={"b1": "abc1234\n"})
    env.run("end")
    assert set(verbs(env)) <= {"status", "remote", "log", "stash", "cat-file", "ls-files", "rev-list"}
    assert {"cat-file", "ls-files", "rev-list"} <= set(verbs(env))


def test_a_blob_whose_commit_git_does_not_name_is_said_without_one(env):
    inner(env).update(objects=objects(b1=120 * MB), rev_list="b1 server-log/day.log\n")
    _, out, _ = env.run("start")
    assert tell(out) == [("git, garden-tools-code/garden-tools: GitHub will refuse a push of this "
                          "history: server-log/day.log is 120.0 MB (1 version in the history)")]


# CLAUDE_CONFIG_DIR: a second account's own folder (bernstein's Request 154)

@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_memory_measured_is_that_of_the_folder_the_variable_names(env, monkeypatch, tmp_path):
    from lobstertools import sizes
    usual = memory_folder(env)
    usual.mkdir(parents=True)
    (usual / "MEMORY.md").write_bytes(b"m" * 5000)
    second = tmp_path / "second-account" / "projects" / sizes.memory_folder_name(str(env.project)) / "memory"
    second.mkdir(parents=True)
    (second / "MEMORY.md").write_bytes(b"m" * 700)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "second-account"))
    _code, out, _ = env.run("start")
    assert "the Claude Code memory: 700 bytes in 1 file" in facts(out)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_variable_that_names_no_folder_is_told_and_no_memory_is_measured(env, monkeypatch, tmp_path):
    usual = memory_folder(env)
    usual.mkdir(parents=True)
    (usual / "MEMORY.md").write_bytes(b"m" * 5000)
    named = tmp_path / "nowhere"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(named))
    _code, out, _ = env.run("start")
    assert ("CLAUDE_CONFIG_DIR is set to %s, which is not a folder that is there, so the Claude Code memory "
            "was not measured" % named) in tell(out)
    assert not [x for x in facts(out) if "memory:" in x]
