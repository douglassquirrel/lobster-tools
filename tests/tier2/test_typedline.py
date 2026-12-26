"""typedline.py, for another project's tests (gardener's Request 89): a printed line is typed as it
stands, to see that the shell finds the program and the program understands the words; nothing
runs unless the caller chose how it is made safe. The claw here is invented (tests/stubs/typedclaw)."""
import argparse
import importlib
import os
import pathlib

import pytest

STUBS = pathlib.Path(__file__).resolve().parents[1] / "stubs"


def typed():
    return importlib.import_module("lobstertools.typedline")


@pytest.fixture
def claw(tmp_path, monkeypatch):
    """The command in a folder with a blank in its name; `folder` is where lines are typed."""
    home = tmp_path / "a claw"
    home.mkdir()
    os.symlink(str(STUBS / "typedclaw"), str(home / "typedclaw"))
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for name in ("sudo", "ssh", "typedclaw"):     # first on the test's own PATH: never to be reached
        os.symlink(str(STUBS / "typedsudo"), str(bin_ / name))
    monkeypatch.setenv("PATH", "%s:%s" % (bin_, os.environ["PATH"]))
    folder = tmp_path / "elsewhere"
    folder.mkdir()

    class Claw:
        path = str(home / "typedclaw")
        line = '"%s" ' % (home / "typedclaw")

        def type(self, line, check=None, **more):
            return typed().type_line(line, str(folder), check, **more)

        def left(self):     # macOS's python3 makes a Library in the HOME it is given: not the line's
            return sorted(p.name for p in folder.iterdir() if p.name != "Library")

    Claw.folder = folder
    return Claw()


def parse(words):
    parser = argparse.ArgumentParser(prog="typedclaw", allow_abbrev=False)
    verbs = parser.add_subparsers(dest="verb", required=True)
    verbs.add_parser("stop").add_argument("--name", required=True)
    parser.parse_args(words)


def test_a_whole_path_with_a_blank_passes_by_the_parser_and_starts_nothing(claw):
    claw.type(claw.line + "stop --name 'a drive'", typed().Parser(parse))
    assert claw.left() == []


def test_a_dry_run_types_the_line_with_the_flag_and_acts_on_nothing(claw):
    done = claw.type(claw.line + "stop --name x", vouched(claw, "dry"))
    assert (done.code, done.out) == (0, "done stop\n")
    assert claw.left() == ["started"]
    assert (claw.folder / "started").read_text() == "stop --name x --dry-run\n"


def test_a_line_said_to_be_harmless_is_typed_as_it_stands(claw):
    claw.type(claw.line + "stop --name x", vouched(claw, "harmless"))
    assert claw.left() == ["acted", "started"]


@pytest.mark.parametrize("check", ["parser", "dry"])
def test_the_bare_name_is_not_found_though_the_test_has_it_on_its_path(claw, check):
    chosen = typed().Parser(parse) if check == "parser" else vouched(claw, "dry")
    with pytest.raises(typed().Failed, match=r"not found: typedclaw stop --name x"):
        claw.type("typedclaw stop --name x", chosen)
    assert claw.left() == []


def test_a_path_that_is_there_but_may_not_be_run_is_not_found_with_that_reason(claw, tmp_path):
    plain = tmp_path / "plain"
    os.symlink(__file__, str(plain))
    with pytest.raises(typed().Failed, match="may not be run"):
        claw.type("%s stop" % plain, vouched(claw, "harmless"))


@pytest.mark.parametrize("check", ["parser", "dry"])
@pytest.mark.parametrize("words", ["stop --name x --force", "stop"])
def test_words_the_command_does_not_understand_fail_with_what_it_said(claw, check, words):
    chosen = typed().Parser(parse) if check == "parser" else vouched(claw, "dry")
    with pytest.raises(typed().Failed, match=r"not understood: (.|\n)*(--force|--name)"):
        claw.type(claw.line + words, chosen)


@pytest.mark.parametrize("verb,code", [("close", 3)])   # exit 2 with no usage line: see below
def test_another_code_for_a_good_reason_passes(claw, verb, code):
    assert claw.type(claw.line + verb, vouched(claw, "dry")).code == code


def test_the_claws_variables_in_the_test_do_not_reach_the_line(claw, monkeypatch):
    monkeypatch.setenv("CLAW_HOME", "/invented")
    done = claw.type(claw.line + "needs", vouched(claw, "dry"))
    assert done.code == 5 and "needs CLAW_HOME" in done.err


def test_a_line_for_which_nothing_was_chosen_is_refused_and_not_started(claw):
    with pytest.raises(typed().Refused, match="nothing was chosen"):
        claw.type(claw.line + "stop --name x")
    assert claw.left() == []


@pytest.mark.parametrize(
    "tail",
    ["stop --name x; touch reached", "stop --name x && touch reached", "stop --name x | cat",
     "stop --name x > reached", "stop --name $(touch reached)", "stop --name `touch reached`",
     "stop --name $HOME", "stop --name x\ntouch reached", "stop --name <file>", "stop --name NAME",
     "stop --name x # a note", "stop --name 'x", "stop --name x &"],
)
def test_a_line_that_cannot_be_typed_safely_is_refused_whole(claw, tail):
    with pytest.raises(typed().Refused):
        claw.type(claw.line + tail, vouched(claw, "harmless"))
    assert claw.left() == []


def test_an_empty_line_is_refused(claw):
    with pytest.raises(typed().Refused):
        claw.type("   ", vouched(claw, "harmless"))


def test_a_word_in_capitals_that_is_meant_as_it_stands_is_allowed_when_named(claw):
    claw.type(claw.line + "stop --name TERM", typed().Parser(parse), literal=("TERM",))


def test_under_sudo_the_words_are_looked_at_and_nothing_is_run(claw):
    claw.type("sudo -n " + claw.line + "stop --name x", typed().Parser(parse))
    assert claw.left() == []
    with pytest.raises(typed().Failed, match="not understood"):
        claw.type("sudo -u nobody " + claw.line + "stop --force", typed().Parser(parse))
    with pytest.raises(typed().Failed, match="not found"):
        claw.type("sudo typedclaw stop --name x", typed().Parser(parse))
    assert claw.left() == []


def test_over_ssh_the_parser_is_given_the_words_and_nothing_is_run(claw):
    seen = []
    claw.type("ssh box 'typedclaw stop --name x'", typed().Parser(seen.append))
    assert seen == [["box", "typedclaw stop --name x"]] and claw.left() == []


@pytest.mark.parametrize("line", ["sudo x", "ssh box x", "env sudo x", "sh -c x", "xargs rm"])
@pytest.mark.parametrize("check", ["dry", "harmless"])
def test_what_runs_something_else_is_never_run(claw, line, check):
    chosen = vouched(claw, check)
    with pytest.raises(typed().Refused):
        claw.type(line, chosen)
    assert claw.left() == []


def test_a_name_the_claw_gives_is_never_run_either(claw):
    with pytest.raises(typed().Refused):
        claw.type(claw.line + "stop --name x", vouched(claw, "harmless"), never=("typedclaw",))
    assert claw.left() == []


def test_a_program_name_under_sudo_inside_the_line_is_refused(claw):
    with pytest.raises(typed().Refused):
        claw.type(claw.line + "stop --name sudo", vouched(claw, "harmless"))


def test_a_tilde_is_the_home_the_caller_names(claw, tmp_path):
    os.symlink(str(STUBS / "typedclaw"), str(tmp_path / "typedclaw"))
    claw.type("~/typedclaw stop --name x", typed().Parser(parse), home=str(tmp_path))
    with pytest.raises(typed().Failed, match="not found"):
        claw.type("~/typedclaw stop --name x", typed().Parser(parse))


def test_a_line_that_does_not_end_is_given_up_on(claw):
    with pytest.raises(typed().Failed, match="did not end"):
        claw.type("/bin/sleep 5", typed().Harmless(of=("/bin/sleep",)), timeout=0.2)


def test_a_parser_that_raises_is_not_understood(claw):
    def refuse(words):
        raise ValueError("no such thing")

    with pytest.raises(typed().Failed, match="not understood: (.|\n)*no such thing"):
        claw.type(claw.line + "stop --name x", typed().Parser(refuse))


def test_sudo_given_no_program_is_not_understood(claw):
    with pytest.raises(typed().Failed, match="given no program"):
        claw.type("sudo -n", typed().Parser(parse))


def test_a_script_whose_interpreter_is_gone_is_not_found(claw, tmp_path):
    lost = tmp_path / "lost"
    os.symlink(str(STUBS / "typedlost"), str(lost))
    with pytest.raises(typed().Failed, match="not found"):
        claw.type("%s" % lost, typed().Harmless(of=(str(tmp_path),)))


def test_a_parser_that_leaves_with_0_is_understood(claw):
    claw.type(claw.line + "stop --help", typed().Parser(parse))


@pytest.mark.parametrize("line", ["if true", "exit 0", "! /bin/ls", "cd /tmp", "for x in a"])
@pytest.mark.parametrize("check", ["dry", "harmless"])
def test_a_word_of_the_shell_itself_is_no_program(claw, line, check):
    chosen = vouched(claw, check)
    with pytest.raises(typed().Refused, match="of the shell itself"):
        claw.type(line, chosen)
    assert claw.left() == []


# gardener's reading of the first build: a dry run that acts, and what cannot be told.
def vouched(claw, kind):
    where = (os.path.dirname(claw.path),)
    return typed().DryRun(of=where) if kind == "dry" else typed().Harmless(of=where)


def test_a_dry_run_refuses_a_line_where_its_flag_would_be_only_a_word(claw):
    with pytest.raises(typed().Refused, match="--"):
        claw.type(claw.line + "close -- x", vouched(claw, "dry"))
    assert claw.left() == []


@pytest.mark.parametrize("kind", ["dry", "harmless"])
def test_a_program_that_was_not_vouched_for_is_refused_and_not_run(claw, tmp_path, kind):
    other = tmp_path / "other"
    other.mkdir()
    os.symlink(str(STUBS / "typedrm"), str(other / "rm"))
    with pytest.raises(typed().Refused, match="vouched"):
        claw.type("%s -rf folder" % (other / "rm"), vouched(claw, kind))
    with pytest.raises(typed().Refused, match="vouched"):
        claw.type("rm -rf folder", vouched(claw, kind))
    assert claw.left() == []


@pytest.mark.parametrize("kind", ["DryRun", "Harmless"])
def test_without_saying_what_is_vouched_for_nothing_runs(claw, kind):
    with pytest.raises(typed().Refused, match="of="):
        claw.type(claw.line + "stop --name x", getattr(typed(), kind)())
    assert claw.left() == []


def test_a_path_that_climbs_out_of_what_was_vouched_for_is_refused(claw, tmp_path):
    os.symlink(str(STUBS / "typedrm"), str(tmp_path / "rm"))
    with pytest.raises(typed().Refused, match="vouched"):
        claw.type('"%s/../rm" x' % os.path.dirname(claw.path), vouched(claw, "harmless"))
    assert claw.left() == []


def test_a_crash_is_a_failure(claw):
    with pytest.raises(typed().Failed, match="crashed(.|\n)*Traceback"):
        claw.type(claw.line + "crash", vouched(claw, "dry"))


def test_exit_2_without_a_usage_line_cannot_be_told_and_is_refused(claw):
    with pytest.raises(typed().Refused, match="misread="):
        claw.type(claw.line + "refuse", vouched(claw, "dry"))
    done = claw.type(claw.line + "refuse", vouched(claw, "dry"), misread=lambda *_: False)
    assert done.code == 2


def test_a_claws_own_verb_may_be_a_word_such_as_open(claw):
    claw.type(claw.line + "open", vouched(claw, "dry"))
    claw.type(claw.line + "open", typed().Parser(lambda words: None))


def test_after_two_dashes_the_whole_list_is_never_run(claw):
    with pytest.raises(typed().Refused, match="never run"):
        claw.type(claw.line + "stop --name x -- open y", vouched(claw, "harmless"))
    assert claw.left() == []


def test_what_the_callers_misread_calls_misread_is_not_understood(claw):
    with pytest.raises(typed().Failed, match="not understood"):
        claw.type(claw.line + "close", vouched(claw, "dry"), misread=lambda code, out, err: code == 3)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("given", ["string", "path"])
def test_one_path_given_without_its_comma_is_one_path(claw, tmp_path, given):
    of = claw.path if given == "string" else pathlib.Path(claw.path)
    claw.type(claw.line + "stop --name x", typed().DryRun(of=of))
    os.symlink(str(STUBS / "typedrm"), str(tmp_path / "rm"))
    with pytest.raises(typed().Refused, match="vouched"):
        claw.type("%s x" % (tmp_path / "rm"), typed().DryRun(of=of))
    assert claw.left() == ["started"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("root", ["/", "//", "a claw", ".", "", "~/claw"])
def test_the_whole_disk_or_no_whole_path_cannot_be_vouched_for(claw, root):
    with pytest.raises(typed().Refused, match="whole path"):
        claw.type(claw.line + "stop --name x", typed().Harmless(of=(root,)))
    assert claw.left() == []
