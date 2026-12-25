"""script-guard on what the Mac's own shell, zsh, knows besides bash's words, on a loop after `time`, on what runs inside
${ } and $(( )), and on the words of an array, which nobody runs."""
import pytest
from test_guard_ganglion import judge

LOOPS = [
    ("repeat 3 echo x", "a loop (repeat)"),
    ("repeat 3; do ls; done", "a loop (repeat)"),
    ("foreach f (a b c); ls $f; end", "a loop (foreach)"),
    ("time for f in a b; do ls; done", "a loop (for)"),
    ("time -p while true; do ls; done", "a loop (while)"),
    ("time { until ls; do ls; done; }", "a loop (until)"),
    ("ls && time repeat 2 ls", "a loop (repeat)"),
]
INSIDE = [
    'echo "${a:-$(python3 -c 1)}"',
    "echo ${a:-`python3 -c 1`}",
    "echo ${a:-${b:-$(python3 -c 1)}}",
    "echo $(( $(python3 -c 1) + 1 ))",
    "repeat 2 python3 -c 1",
    "time { python3 -c 1; }",
]
JUDGED_AS_BEFORE = [
    "names=(a $(python3 -c 1))",
    "repeat 2; do python3 -c 1; done",
    "names=(a b); python3 -c 1",
]
ONLY_WORDS = [
    "names=(sleep python3 for); ls",
    "declare -a names=(sleep 1)",
    "names+=(sleep\n1)\nls",
]
ALLOWED_AS_BEFORE = [
    "names=((a|b) sleep)",
    "echo repeat foreach",
    "'repeat' 3",
    "time ls",
    "echo ${a:-\\$(sleep 1)}",
    "echo ${#a} ${a%\\}} $(( (1 + 2) * 3 ))",
]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize(("command", "reason"), LOOPS)
def test_a_loop_is_known_by_every_word_the_shell_has_for_one(command, reason):
    assert judge(command, "non-code") == reason


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("command", INSIDE)
def test_what_runs_inside_is_judged(command):
    assert judge(command, "code") == "an inline program (python3 -c)"


@pytest.mark.parametrize("command", JUDGED_AS_BEFORE)
def test_what_was_judged_still_is(command):
    assert judge(command, "code") == "an inline program (python3 -c)"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("command", ONLY_WORDS)
def test_the_words_of_an_array_are_not_judged(command):
    assert judge(command, "non-code") is None


@pytest.mark.parametrize("command", ALLOWED_AS_BEFORE)
def test_what_is_only_text_is_still_allowed(command):
    assert judge(command, "non-code") is None


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_words_a_loop_goes_over_in_brackets_are_not_judged():
    assert judge("for f (python3 -c); ls $f", "code") is None
    assert judge("foreach f (sh -c x); python3 -c 1; end", "code") == "an inline program (python3 -c)"
