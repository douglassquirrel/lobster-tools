"""session-check's sizes of README.md and the two question files (Request 103 from bernstein; PLAN.md
"`session-check` measures README.md and the two question files"; open question 158), on the invented
project of test_session_check: an outer folder with a checkout, garden-tools, inside it."""
# ruff: noqa: F811  (every test takes the fixture env by the name it is imported under)
import json
import os

import pytest
from test_session_check import env, facts, tell  # noqa: F401  (env: fixture)

QUESTIONS = ("answered-questions.md", "open-questions.md")
SETTING = {"README.md": "README_MD_WARN", "garden-tools/README.md": "README_MD_WARN",
           "answered-questions.md": "ANSWERED_QUESTIONS_MD_WARN",
           "open-questions.md": "OPEN_QUESTIONS_MD_WARN"}
CONTEXT = '(LOBSTER-RULES.md, "Keep your context small")'


def over(name, size, limit):
    if name.endswith("README.md"):
        return ("%s is %s bytes, over %s: split it, or move parts out to other files, before you hand "
                "over (it is a reference, not a log, so move-history is not for it; %s)"
                % (name, size, limit, CONTEXT))
    return ("%s is %s bytes, over %s: move its oldest questions to a file in old/ with move-history "
            "before you hand over %s" % (name, size, limit, CONTEXT))


def put(env, name, size):
    (env.project / name).write_bytes(b"x" * size)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("when", ["start", "end"])
@pytest.mark.parametrize("name,limit", [("README.md", 250000), ("garden-tools/README.md", 250000),
                                        ("answered-questions.md", 200000),
                                        ("open-questions.md", 200000)])
def test_a_file_at_its_limit_is_a_fact_and_one_byte_over_is_told(env, when, name, limit):
    put(env, name, limit)
    _code, out, _ = env.run(when)
    assert tell(out) == []
    assert "%s: %s bytes" % (name, format(limit, ",")) in facts(out)
    put(env, name, limit + 1)
    _code, out, _ = env.run(when)
    assert tell(out) == [over(name, format(limit + 1, ","), format(limit, ","))]
    assert "%s: %s bytes" % (name, format(limit + 1, ",")) in facts(out)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_all_four_over_at_once_are_told_in_order_with_exit_1_and_after_plan_and_diary(env):
    put(env, "PLAN.md", 100001)
    put(env, "open-questions.md", 200002)
    put(env, "garden-tools/README.md", 250003)
    put(env, "README.md", 250004)
    put(env, "answered-questions.md", 200005)
    code, out, err = env.run("start")
    assert (code, err) == (1, "")
    told = tell(out)
    assert [line.split(" ")[0] for line in told] == [
        "PLAN.md", "README.md", "garden-tools/README.md", "answered-questions.md", "open-questions.md"]
    assert told[1] == over("README.md", "250,004", "250,000")
    assert told[4] == over("open-questions.md", "200,002", "200,000")


def test_a_project_with_none_of_the_three_says_nothing_of_them(env):
    code, out, _ = env.run("start")
    assert (code, tell(out)) == (0, [])
    assert "README" not in out.replace("inbox/README.md", "") and "questions" not in out


def test_only_the_projects_own_folder_and_a_checkout_directly_in_it_are_looked_at(env):
    (env.project / "garden-tools" / "docs").mkdir()
    (env.project / "garden-tools" / "docs" / "README.md").write_bytes(b"x" * 300000)
    (env.project / "dreams" / "README.md").write_bytes(b"x" * 300000)
    (env.project / "notes").mkdir()                                # a folder that is not a repository
    (env.project / "notes" / "README.md").write_bytes(b"x" * 300000)
    (env.project / "garden-tools" / "answered-questions.md").write_bytes(b"x" * 300000)
    code, out, _ = env.run("start")
    assert (code, tell(out)) == (0, [])
    assert "300,000" not in out


def test_a_readme_that_is_not_a_file_gives_nothing(env):
    (env.project / "README.md").mkdir()
    code, out, _ = env.run("start")
    assert (code, tell(out)) == (0, [])
    assert "README.md:" not in "\n".join(facts(out))


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
def test_a_file_that_cannot_be_opened_is_still_measured_by_its_size(env):
    put(env, "README.md", 250001)
    (env.project / "README.md").chmod(0)
    assert tell(env.run("start")[1]) == [over("README.md", "250,001", "250,000")]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_each_limit_is_a_setting_of_its_own(env):
    (env.home / ".lobster-tools.conf").write_text(
        "README_MD_WARN=100\nANSWERED_QUESTIONS_MD_WARN=1,000\nOPEN_QUESTIONS_MD_WARN=7\n", encoding="utf-8")
    put(env, "README.md", 101)
    put(env, "garden-tools/README.md", 100)
    put(env, "answered-questions.md", 1000)
    put(env, "open-questions.md", 8)
    assert tell(env.run("end")[1]) == [over("README.md", "101", "100"),
                                       over("open-questions.md", "8", "7")]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("name", ["README_MD_WARN", "ANSWERED_QUESTIONS_MD_WARN", "OPEN_QUESTIONS_MD_WARN"])
@pytest.mark.parametrize("value", ["lots", "0", "-5", "1.5", ""])
def test_a_setting_that_is_not_a_number_is_refused_as_the_others_are(env, name, value):
    (env.home / ".lobster-tools.conf").write_text("%s=%s\n" % (name, value), encoding="utf-8")
    code, out, err = env.run("end")
    assert (code, out) == (2, "")
    assert err == ('session-check: %s in ~/.lobster-tools.conf is "%s": give a whole number of bytes, '
                   "such as 20000000\n" % (name, value))
    assert env.calls() == []


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_json_has_the_sizes_and_the_limits_and_nothing_of_the_text(env):
    sizes = json.loads(env.run("start", "--json")[1])["sizes"]
    assert (sizes["readme_md"], sizes["answered_questions_md"], sizes["open_questions_md"]) == ([], None, None)
    assert [sizes["limits"][k] for k in ("README_MD_WARN", "ANSWERED_QUESTIONS_MD_WARN",
                                         "OPEN_QUESTIONS_MD_WARN")] == [250000, 200000, 200000]
    (env.project / "README.md").write_bytes(b"secret readme")
    (env.project / "garden-tools" / "README.md").write_bytes(b"secret checkout readme")
    (env.project / "answered-questions.md").write_bytes(b"secret answers")
    (env.project / "open-questions.md").write_bytes(b"secret ones")
    out = env.run("end", "--json")[1]
    sizes = json.loads(out)["sizes"]
    assert sizes["readme_md"] == [{"path": "README.md", "bytes": 13},
                                  {"path": "garden-tools/README.md", "bytes": 22}]
    assert (sizes["answered_questions_md"], sizes["open_questions_md"]) == ({"bytes": 14}, {"bytes": 11})
    assert "secret" not in out


def test_nothing_is_written_and_no_git_is_asked_for_these_files(env):
    before = sorted(str(p) for p in env.project.rglob("*"))
    put(env, "README.md", 250001)
    env.run("start")
    assert sorted(str(p) for p in env.project.rglob("*") if p.name != "claws-seen") == sorted(
        before + [str(env.project / "README.md")])
    assert (env.project / "README.md").read_bytes() == b"x" * 250001
