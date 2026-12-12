"""session-check end's part on the order of tests and code (Request 60; PLAN.md "`session-check
end` lists code committed before its tests"), the pure parts: reading `git log`'s output, what each
path is, what a code commit does to its tests, and which code commits are in order. The log text is
in the form real git 2.55 printed for an invented history (kept-scripts/check-git-log-order-
2026-12-10.sh); every name in it is invented.

The module is imported inside each test, so that these tests could be committed, marked as waiting,
before the module existed."""
import importlib

import pytest


def order():
    return importlib.import_module("lobstertools.order")


A = "a" * 40
B = "b" * 40
C = "c" * 40

# The log as real git prints it with the part's arguments (\x01 before each commit's line).

GLAZE = (
    "\x01%s\x01%s\x01Glaze\n"
    "\n"
    ":100644 100644 7aaebda 31de17a M\tkiln/core.py\n"
    ":100644 100644 6888b52 b3a294a M\ttests/tier1/test_glaze.py\n"
    "\n"
    "diff --git a/kiln/core.py b/kiln/core.py\n"
    "index 7aaebda..31de17a 100644\n"
    "--- a/kiln/core.py\n"
    "+++ b/kiln/core.py\n"
    "@@ -2,0 +3,4 @@ def fire():\n"
    "+\n"
    "+\n"
    "+def glaze():\n"
    "+    return 2\n"
    "diff --git a/tests/tier1/test_glaze.py b/tests/tier1/test_glaze.py\n"
    "index 6888b52..b3a294a 100644\n"
    "--- a/tests/tier1/test_glaze.py\n"
    "+++ b/tests/tier1/test_glaze.py\n"
    "@@ -4,2 +3,0 @@ import pytest\n"
    "-@pytest.mark.xfail(strict=True,\n"
    "-                   reason=\"waiting for the code\")\n"
) % (B, A)

WHEEL = (
    "\x01%s\x01%s\x01Wheel, with its test\n"
    "\n"
    ":000000 100644 0000000 7d4290a A\t\"kiln/na\\303\\257ve.py\"\n"
    ":100644 100644 170f62c 2fa992c M\tnotes.txt\n"
    ":000000 100644 0000000 cf9a896 A\ttests/tier1/test_spin wheel.py\n"
    ":000000 100755 0000000 82a1499 A\twheel\n"
    "\n"
    "diff --git \"a/kiln/na\\303\\257ve.py\" \"b/kiln/na\\303\\257ve.py\"\n"
    "new file mode 100644\n"
    "index 0000000..7d4290a\n"
    "--- /dev/null\n"
    "+++ \"b/kiln/na\\303\\257ve.py\"\n"
    "@@ -0,0 +1 @@\n"
    "+x = 1\n"
    "diff --git a/notes.txt b/notes.txt\n"
    "index 170f62c..2fa992c 100644\n"
    "--- a/notes.txt\n"
    "+++ b/notes.txt\n"
    "@@ -1 +0,0 @@\n"
    "--- a line that begins with dashes\n"
    "diff --git a/tests/tier1/test_spin wheel.py b/tests/tier1/test_spin wheel.py\n"
    "new file mode 100644\n"
    "index 0000000..cf9a896\n"
    "--- /dev/null\n"
    "+++ b/tests/tier1/test_spin wheel.py\t\n"
    "@@ -0,0 +1,2 @@\n"
    "+def test_spin():\n"
    "+    pass\n"
    "diff --git a/wheel b/wheel\n"
    "new file mode 100755\n"
    "index 0000000..82a1499\n"
    "--- /dev/null\n"
    "+++ b/wheel\n"
    "@@ -0,0 +1,2 @@\n"
    "+#!/usr/bin/env python3\n"
    "+print(1)\n"
) % (C, B)

MERGE = "\x01%s\x01%s %s\x01Merge branch 'side'\n" % ("d" * 40, C, B)


# Reading the log

def test_each_commit_is_read_with_its_hash_parents_and_subject():
    commits = order().parse_log((GLAZE + WHEEL + MERGE).encode("utf-8"))
    assert [(c.hash, c.parents, c.subject) for c in commits] == [
        (B, [A], "Glaze"), (C, [B], "Wheel, with its test"), ("d" * 40, [C, B],
                                                              "Merge branch 'side'")]
    assert commits[2].changes == []


def test_each_file_is_read_with_its_mode_and_the_lines_taken_away_and_added():
    glaze = order().parse_log(GLAZE.encode("utf-8"))[0]
    assert [(c.path, c.mode, c.removed, c.added) for c in glaze.changes] == [
        ("kiln/core.py", "100644", [], ["", "", "def glaze():", "    return 2"]),
        ("tests/tier1/test_glaze.py", "100644",
         ["@pytest.mark.xfail(strict=True,", "                   reason=\"waiting for the code\")"],
         []),
    ]


def test_a_quoted_name_a_name_with_a_space_and_an_executable_are_read_as_git_meant_them():
    wheel = order().parse_log(WHEEL.encode("utf-8"))[0]
    assert [(c.path, c.mode) for c in wheel.changes] == [
        ("kiln/naïve.py", "100644"), ("notes.txt", "100644"),
        ("tests/tier1/test_spin wheel.py", "100644"), ("wheel", "100755")]
    assert wheel.changes[0].added == ["x = 1"]
    assert wheel.changes[2].added == ["def test_spin():", "    pass"]


def test_a_line_taken_away_that_begins_with_dashes_is_a_line_not_a_header():
    wheel = order().parse_log(WHEEL.encode("utf-8"))[0]
    assert wheel.changes[1].removed == ["-- a line that begins with dashes"]
    assert wheel.changes[1].added == []


def test_a_file_deleted_keeps_the_mode_it_had_and_no_newline_markers_are_passed_over():
    text = ("\x01%s\x01%s\x01Drop the kiln\n\n"
            ":100755 000000 82a1499 0000000 D\tkiln-tool\n\n"
            "diff --git a/kiln-tool b/kiln-tool\n"
            "deleted file mode 100755\n"
            "index 82a1499..0000000\n"
            "--- a/kiln-tool\n"
            "+++ /dev/null\n"
            "@@ -1,2 +0,0 @@\n"
            "-#!/bin/sh\n"
            "-echo hot\n"
            "\\ No newline at end of file\n") % (B, A)
    change = order().parse_log(text.encode("utf-8"))[0].changes[0]
    assert (change.path, change.mode, change.removed) == ("kiln-tool", "100755",
                                                          ["#!/bin/sh", "echo hot"])


def test_an_empty_log_is_no_commits():
    assert order().parse_log(b"") == []


@pytest.mark.parametrize("quoted, plain", [
    ('"a\\tb"', "a\tb"), ('"back\\\\slash"', "back\\slash"), ('"say \\"hi\\""', 'say "hi"'),
    ('"caf\\303\\251"', "café"), ("plain name.py", "plain name.py"), ('"new\\nline"', "new\nline"),
])
def test_a_name_git_quoted_is_unquoted(quoted, plain):
    assert order().unquote(quoted) == plain


# What each path is ("Settled" 93)

@pytest.mark.parametrize("path, mode, kind", [
    ("tests/tier1/test_glaze.py", "100644", "test"),
    ("tests/stubs/git", "100755", "test"),
    ("tests/README.md", "100644", "test"),
    ("pkg/test/helpers.py", "100644", "test"),
    ("test_top.py", "100644", "test"),
    ("pkg/kiln_test.py", "100644", "test"),
    ("conftest.py", "100644", "test"),
    ("kiln/core.py", "100644", "code"),
    ("setup.py", "100644", "code"),
    ("wheel", "100755", "code"),
    ("README.md", "100644", "neither"),
    ("PLAN.md", "100644", "neither"),
    ("pyproject.toml", "100644", "neither"),
    ("requirements-dev.txt", "100644", "neither"),
    ("docs/guide.md", "100644", "neither"),
    ("tools/run.sh", "100755", "neither"),
    ("wheel", "100644", "neither"),
    ("contest.py", "100644", "code"),
    ("latest/x.md", "100644", "neither"),
])
def test_each_path_is_a_test_code_or_neither(path, mode, kind):
    assert order().path_kind(path, mode) == kind


# What a code commit does to its tests

def change(path, removed=(), added=()):
    return order().Change(path, "100644", list(removed), list(added))


def test_taking_off_a_waiting_mark_over_two_lines_leaves_the_tests_unchanged():
    assert order().change_to_tests([change("tests/test_k.py", removed=[
        "@pytest.mark.xfail(strict=True,", '                   reason="waiting for the code")'])]) \
        is None


def test_taking_off_a_skip_mark_a_pytestmark_list_blank_lines_and_the_import_is_no_change():
    removed = ["import pytest", "",
               "pytestmark = [", "    pytest.mark.skipif(os.environ.get('LMT_MIAO_TESTS') != '1',",
               "                       reason='until Miao'),", "]", "",
               "@pytest.mark.skip(reason=\"waiting for the code\")"]
    assert order().change_to_tests([change("tests/test_k.py", removed=removed)]) is None


def test_a_new_test_in_a_code_commit_is_tests_added():
    assert order().change_to_tests([change("tests/test_k.py", added=["def test_hot():", "    pass"])]) \
        == "tests added in the same commit"


@pytest.mark.parametrize("line", ["    def test_hot(self):", "async def test_hot():",
                                  "class TestKiln:"])
def test_a_method_an_async_test_and_a_test_class_are_tests_added(line):
    assert order().change_to_tests([change("tests/test_k.py", added=[line])]) \
        == "tests added in the same commit"


def test_another_line_added_to_a_test_is_tests_changed():
    assert order().change_to_tests([change("tests/test_k.py", added=["    assert hot() == 2"])]) \
        == "tests changed in the same commit"


def test_a_line_taken_out_of_a_test_that_is_not_a_mark_is_tests_changed():
    assert order().change_to_tests([change("tests/test_k.py", removed=["    assert hot() == 1"])]) \
        == "tests changed in the same commit"


def test_a_test_added_anywhere_is_said_before_a_test_changed():
    assert order().change_to_tests([
        change("tests/test_a.py", removed=["    assert 1"]),
        change("tests/test_b.py", added=["def test_b():"])]) == "tests added in the same commit"


def test_blank_lines_added_and_lines_in_code_or_docs_are_no_change_to_tests():
    assert order().change_to_tests([change("tests/test_k.py", added=["", "   "]),
                                change("kiln/core.py", removed=["x"], added=["def test_x():"]),
                                change("README.md", added=["def test_y():"])]) is None


# Which code commits are in order

def commit(name, *changes, parents=None):
    return order().Commit(name * 40, [p * 40 for p in (parents or ["0"])], "Subject " + name,
                          list(changes))


def kiln_tests():
    return change("tests/test_k.py", added=["@pytest.mark.xfail(strict=True)", "def test_k():"])


def code_only():
    return change("kiln/core.py", added=["def k():"])


def judged(commits, tests_before=False):
    return [(c.hash[0], why) for c, why in order().judge(commits, tests_before)]


def test_a_test_commit_then_a_code_commit_taking_the_mark_off_is_in_order():
    off = change("tests/test_k.py", removed=["@pytest.mark.xfail(strict=True)"])
    assert judged([commit("a", kiln_tests()), commit("b", code_only(), off)]) == [("b", None)]


def test_code_and_its_new_test_in_one_commit_is_out_of_order():
    both = commit("a", code_only(), change("tests/test_k.py", added=["def test_k():"]))
    assert judged([both], tests_before=True) == [("a", "tests added in the same commit")]


def test_two_code_commits_after_one_test_commit_the_second_has_no_test_commit_before_it():
    assert judged([commit("a", kiln_tests()), commit("b", code_only()), commit("c", code_only())]) \
        == [("b", None), ("c", "no test commit before it")]


def test_a_commit_of_neither_between_tests_and_code_changes_nothing():
    readme = commit("r", change("README.md", added=["x"]))
    assert judged([commit("a", kiln_tests()), readme, commit("b", code_only())]) == [("b", None)]
    assert judged([commit("b", code_only()), readme, commit("c", code_only())],
                  tests_before=True) == [("b", None), ("c", "no test commit before it")]


def test_the_first_code_commit_goes_by_what_came_before_the_run():
    assert judged([commit("a", code_only())], tests_before=True) == [("a", None)]
    assert judged([commit("a", code_only())], tests_before=False) \
        == [("a", "no test commit before it")]


def test_a_merge_is_passed_over():
    merge = commit("m", code_only(), parents=["1", "2"])
    assert judged([commit("a", kiln_tests()), merge, commit("b", code_only())]) == [("b", None)]


def test_only_neither_and_test_commits_judge_nothing():
    assert judged([commit("a", kiln_tests()), commit("r", change("PLAN.md"))]) == []


def test_the_history_before_the_run_is_looked_at_only_when_code_comes_before_any_test():
    o = order()
    readme = commit("r", change("README.md", added=["x"]))
    assert o.needs_earlier([readme, commit("b", code_only())]) is True
    assert o.needs_earlier([readme, commit("a", kiln_tests()), commit("b", code_only())]) is False
    assert o.needs_earlier([readme]) is False
    assert o.needs_earlier([]) is False


def test_the_history_before_the_run_newest_first_says_whether_tests_came_last():
    o = order()
    readme = commit("r", change("README.md", added=["x"]))
    merge = commit("m", code_only(), parents=["1", "2"])
    assert o.tests_came_last([readme, merge, commit("a", kiln_tests()),
                              commit("b", code_only())]) is True
    assert o.tests_came_last([commit("b", code_only()), commit("a", kiln_tests())]) is False
    assert o.tests_came_last([readme]) is False
    assert o.tests_came_last([]) is False


# What is printed

def test_the_lines_name_each_commit_out_of_order_and_count_those_in_order():
    o = order()
    good, bad = commit("a", code_only()), commit("b", code_only())
    bad = bad._replace(subject='Spin the "wheel"')
    tell, fact = o.part("kiln-code/kiln", [(good, None), (bad, "no test commit before it")],
                        "since the last handover (2026-12-10T18:35:05Z)")
    assert tell == [('git, kiln-code/kiln: code committed before its tests (no test commit before '
                     'it): bbbbbbb Spin the "wheel"')]
    assert fact == ("git, kiln-code/kiln: 1 code commit in order since the last handover "
                    "(2026-12-10T18:35:05Z)")


def test_with_no_code_commits_the_line_says_so_and_two_are_counted_in_the_plural():
    o = order()
    assert o.part("kiln", [], "since 1a2b3c4") == ([], "git, kiln: no code commits since 1a2b3c4")
    pair = [(commit("a", code_only()), None), (commit("b", code_only()), None)]
    assert o.part("kiln", pair, "since x")[1] == "git, kiln: 2 code commits in order since x"
    one_bad = [(commit("a", code_only()), "tests changed in the same commit")]
    assert o.part("kiln", one_bad, "since x")[1] == "git, kiln: 0 code commits in order since x"


def test_the_log_is_asked_for_with_reading_arguments_only():
    o = order()
    assert o.window_args(["--since=2026-12-10T18:35:05Z"]) == [
        "log", "--since=2026-12-10T18:35:05Z", "--reverse", "--format=%x01%H%x01%P%x01%s", "--raw",
        "-p", "--no-renames", "--no-color", "--no-ext-diff", "-U0", "--"]
    assert o.earlier_args("1a2b3c4^") == [
        "log", "--format=%x01%H%x01%P%x01%s", "--raw", "--no-renames", "--no-color", "-n", "200",
        "1a2b3c4^", "--"]


@pytest.mark.parametrize("date, later", [
    ("2026-12-10T18:35:05Z", "2026-12-10T18:35:06Z"),
    ("2026-12-31T23:59:59Z", "2027-01-01T00:00:00Z"),
    ("not a date", "not a date"),
])
def test_the_run_begins_the_second_after_the_handover(date, later):
    """git log --since keeps a commit made in the very second it is given (seen with real git,
    10 December 2026), so the run is asked for from the second after the handover's Date."""
    assert order().after(date) == later


# Written after the code (10 December 2026), and each seen to fail against code broken on purpose:
# two guards against a patch git would not print.

def test_a_hunk_shorter_than_its_header_said_ends_where_the_next_line_is_not_its_own():
    text = ("\x01%s\x01%s\x01Short\n\n"
            ":100644 100644 1111111 2222222 M\ttests/test_k.py\n\n"
            "diff --git a/tests/test_k.py b/tests/test_k.py\n"
            "@@ -1,3 +1,0 @@\n"
            "-one\n"
            "\x01%s\x01%s\x01Next\n") % (B, A, C, B)
    commits = order().parse_log(text.encode("utf-8"))
    assert [c.subject for c in commits] == ["Short", "Next"]
    assert commits[0].changes[0].removed == ["one"]


def test_a_hunk_header_not_understood_is_passed_over():
    text = ("\x01%s\x01%s\x01Odd\n\n"
            ":100644 100644 1111111 2222222 M\ttests/test_k.py\n\n"
            "diff --git a/tests/test_k.py b/tests/test_k.py\n"
            "@@ something else @@\n"
            "-one\n") % (B, A)
    assert order().parse_log(text.encode("utf-8"))[0].changes[0].removed == []


# Request 62 ("Settled" 94): a code commit that only takes off marks put on by earlier tests-only
# commits is in order, however many code commits lie between. A mark is matched by its file and
# the text of its first line, counted (open question 129).

WAIT = '@pytest.mark.xfail(strict=True, reason="waiting for the code")'


def put_on(path, n=1):
    lines = []
    for i in range(n):
        lines += [WAIT, "def test_%d():" % i]
    return change(path, added=lines)


def take_off(path, n=1):
    return change(path, removed=[WAIT] * n)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_three_test_commits_then_four_code_commits_each_taking_marks_off_are_all_in_order():
    run = [commit("1", put_on("tests/test_a.py", 2)), commit("2", put_on("tests/test_b.py")),
           commit("3", put_on("tests/test_c.py")),
           commit("a", code_only(), take_off("tests/test_a.py")),
           commit("b", code_only(), take_off("tests/test_a.py")),
           commit("c", code_only(), take_off("tests/test_b.py")),
           commit("d", code_only(), take_off("tests/test_c.py"))]
    assert judged(run) == [("a", None), ("b", None), ("c", None), ("d", None)]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_mark_that_came_in_with_code_is_not_matched():
    run = [commit("a", code_only(), put_on("tests/test_a.py")),
           commit("b", code_only(), take_off("tests/test_a.py"))]
    assert judged(run, tests_before=True) == [("a", "tests added in the same commit"),
                                              ("b", "no test commit before it")]
    assert order().wants_marks(order().judge(run, True)) is True


# Guard: passed before the code (today's rule gives the same answer), so not marked as waiting.
def test_taking_a_matched_mark_off_while_adding_a_test_is_still_tests_added():
    run = [commit("1", put_on("tests/test_a.py")), commit("a", code_only()),
           commit("b", code_only(), take_off("tests/test_a.py"),
                  change("tests/test_b.py", added=["def test_b():"]))]
    assert judged(run) == [("a", None), ("b", "tests added in the same commit")]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_code_after_code_that_takes_no_mark_off_keeps_the_rule_of_a_test_commit_before_it():
    o = order()
    run = [commit("1", put_on("tests/test_a.py")), commit("a", code_only()),
           commit("b", code_only())]
    assert judged(run) == [("a", None), ("b", "no test commit before it")]
    assert o.wants_marks(o.judge(run, False)) is False


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_marks_put_on_before_the_run_are_matched_when_given():
    o = order()
    run = [commit("a", code_only()), commit("b", code_only(), take_off("tests/test_a.py"))]
    left = {("tests/test_a.py", WAIT): 1}
    assert [(c.hash[0], why) for c, why in o.judge(run, True, left)] == [("a", None), ("b", None)]
    assert [(c.hash[0], why) for c, why in o.judge(run, True)] == [
        ("a", None), ("b", "no test commit before it")]


# Guard: passed before the code, so not marked as waiting.
def test_a_mark_already_taken_off_by_a_test_commit_is_not_matched_again():
    run = [commit("1", put_on("tests/test_a.py")), commit("2", take_off("tests/test_a.py")),
           commit("a", code_only()), commit("b", code_only(), take_off("tests/test_a.py"))]
    assert judged(run) == [("a", None), ("b", "no test commit before it")]


# Guard: passed before the code, so not marked as waiting.
def test_a_mark_put_on_in_one_file_does_not_match_one_taken_off_in_another():
    run = [commit("1", put_on("tests/test_a.py")), commit("a", code_only()),
           commit("b", code_only(), take_off("tests/test_b.py"))]
    assert judged(run) == [("a", None), ("b", "no test commit before it")]


# Guard: passed before the code, so not marked as waiting.
def test_a_commit_taking_off_more_marks_than_were_put_on_is_listed():
    """Open question 131: every mark it takes off must be matched."""
    run = [commit("1", put_on("tests/test_a.py")), commit("a", code_only()),
           commit("b", code_only(), take_off("tests/test_a.py", 2))]
    assert judged(run) == [("a", None), ("b", "no test commit before it")]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_mark_over_two_lines_is_matched_by_its_first_line():
    first, second = "@pytest.mark.xfail(strict=True,", '                   reason="waiting")'
    run = [commit("1", change("tests/test_a.py", added=[first, second, "def test_a():"])),
           commit("a", code_only()),
           commit("b", code_only(), change("tests/test_a.py", removed=[first, second]))]
    assert judged(run) == [("a", None), ("b", None)]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_marks_left_before_the_run_are_counted_from_the_history_newest_first():
    o = order()
    earlier = [commit("c", code_only(), take_off("tests/test_a.py")),
               commit("b", code_only(), put_on("tests/test_b.py")),
               commit("a", put_on("tests/test_a.py", 2)),
               commit("m", put_on("tests/test_m.py"), parents=["1", "2"])]
    assert o.marks_left(earlier) == {("tests/test_a.py", WAIT): 1}
    assert o.marks_left([]) == {}


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_history_before_the_run_is_read_with_its_lines_only_when_asked():
    assert order().earlier_args("1a2b3c4^", lines=True) == [
        "log", "--format=%x01%H%x01%P%x01%s", "--raw", "-p", "--no-renames", "--no-color",
        "--no-ext-diff", "-U0", "-n", "200", "1a2b3c4^", "--"]
