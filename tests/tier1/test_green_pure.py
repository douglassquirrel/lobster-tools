"""commit-green's reading and writing of a test file, on text alone."""
import pytest

MARK = '@pytest.mark.xfail(strict=True, reason="waiting for the code")'


def test_marks_go_in_above_the_lines_given_and_come_out_leaving_the_text_as_it_was():
    from lobstertools import marks
    text = "import pytest\n\ndef test_a():\n    pass\n\nclass T:\n\t@x\n\tdef test_b(self):\n\t\tpass"
    marked = marks.marked("t.py", text, {2, 6})
    assert marked == ("import pytest\n\n%s\ndef test_a():\n    pass\n\nclass T:\n\t%s\n\t@x\n\tdef test_b(self):\n\t\tpass"
                      % (MARK, MARK))
    assert marks.unmarked("t.py", marked) == text


def test_windows_line_ends_are_kept():
    from lobstertools import marks
    text = "import pytest\r\ndef test_a():\r\n    pass\r\n"
    assert marks.marked("t.py", text, {1}) == "import pytest\r\n%s\r\ndef test_a():\r\n    pass\r\n" % MARK
    assert marks.unmarked("t.py", marks.marked("t.py", text, {1})) == text


@pytest.mark.parametrize("text", ["def test_a():\n    pass\n", '"""Words."""\ndef test_a():\n    pass\n',
                                  "import os\nimport pytest as p\ndef test_a():\n    pass\n",
                                  "def helper():\n    import pytest\ndef test_a():\n    pass\n"])
def test_pytest_is_brought_in_where_its_name_is_not_there_and_goes_again(text):
    from lobstertools import marks
    marked = marks.marked("t.py", text, {text.splitlines().index("def test_a():")})
    compile(marked, "x", "exec")
    assert marked.count("import pytest  # noqa") == 1 and marked.index("import pytest  # noqa") < marked.index(MARK)
    assert marks.unmarked("t.py", marked) == text


def test_a_mark_in_a_string_is_not_taken_out():
    from lobstertools import marks
    text = "import pytest\nMARK = '%s'\n" % MARK
    assert marks.unmarked("t.py", text) == text


def test_git_and_the_two_programs_are_given_nothing_but_their_argument_lists():
    from lobstertools import green
    good = [["git", "rev-parse", "--show-toplevel"], ["git", "rev-parse", "--short", "HEAD"],
            ["git", "symbolic-ref", "--quiet", "--short", "HEAD"], ["git", "cat-file", "-p", "HEAD:tests/test_x.py"],
            ["git", "--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=all"],
            ["git", "rev-parse", "--verify", "--quiet", "HEAD"],
            ["git", "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", "--root", "HEAD"],
            ["git", "add", "--intent-to-add", "--", ":(literal)a"],
            ["git", "commit", "--quiet", "--only", "-m", "x", "--", ":(literal)a", ":(literal)b"],
            ["/p/.venv/bin/ruff", "check", "."]]
    bad = [["git", "push"], ["git", "add", "--intent-to-add", "--", "*.py"], ["git", "commit", "--quiet", "--only", "-m", "x", "--", "a"],
           ["git", "symbolic-ref", "HEAD", "refs/heads/x"], ["git", "cat-file", "-p", "main"],
           ["git", "add", "-A"], ["git", "commit", "-am", "x"], ["git", "commit", "--quiet", "--only", "-m", "x"],
           ["git", "commit", "--quiet", "--only", "-m", "x", "--"], ["git", "commit", "--amend"], ["git", "reset", "--hard"],
           ["git", "checkout", "--", "a"], ["/p/.venv/bin/ruff", "check", "--fix", "."], ["pytest"], ["rm", "-rf", "/"], []]
    bad.append(["git", "rev-parse", "--git-path", "HEAD"])
    assert [green.allowed(argv) for argv in good + bad] == [True] * len(good) + [False] * len(bad)
    for argv in bad:
        with pytest.raises(ValueError, match="commit-green runs only"):
            green.start(argv, "/")


@pytest.mark.parametrize("name", ["rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD",
                                  "sequencer", "BISECT_LOG"])
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_git_can_say_where_each_operation_keeps_its_state(name):
    from lobstertools import green
    assert green.allowed(["git", "rev-parse", "--git-path", name])
