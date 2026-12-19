"""session-check's sizes of PLAN.md and DIARY.md (Request 91; PLAN.md "`session-check` measures PLAN.md
and DIARY.md"; "Settled" 101), on the invented project of test_session_check."""
# ruff: noqa: F811  (every test takes the fixture env by the name it is imported under)
import json

import pytest
from test_session_check import env, facts, tell  # noqa: F401  (env: fixture)

ADVICE = (" bytes, over %s: move its oldest entries to a file in old/ with move-history before you hand "
          'over (LOBSTER-RULES.md, "Keep your context small")')


def over(name, size, limit="100,000"):
    advice = ADVICE.replace("oldest entries", "finished sections") if name == "PLAN.md" else ADVICE
    return "%s is %s%s" % (name, size, advice % limit)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("when", ["start", "end"])
def test_a_file_at_the_limit_is_a_fact_and_one_byte_over_is_told(env, when):
    (env.project / "PLAN.md").write_bytes(b"p" * 100000)
    (env.project / "DIARY.md").write_bytes(b"d" * 100001)
    _code, out, _ = env.run(when)
    assert tell(out) == [over("DIARY.md", "100,001")]
    assert "PLAN.md: 100,000 bytes" in facts(out)
    assert "DIARY.md: 100,001 bytes" in facts(out)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_both_over_at_once_are_both_told_and_the_exit_code_is_1(env):
    (env.project / "PLAN.md").write_bytes(b"p" * 234953)
    (env.project / "DIARY.md").write_bytes(b"d" * 310808)
    code, out, err = env.run("start")
    assert (code, err) == (1, "")
    assert tell(out) == [over("PLAN.md", "234,953"), over("DIARY.md", "310,808")]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_project_with_no_plan_has_no_line_for_it(env):
    code, out, _ = env.run("start")
    assert (code, tell(out)) == (0, [])
    assert "DIARY.md: 50 bytes" in facts(out)
    assert "PLAN.md" not in out


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_conductors_diary_counts_too(env):
    (env.project / "lobster.conf").write_text("KIND=conductor\nSELF=garden-tools\n", encoding="utf-8")
    (env.project / "DIARY.md").write_bytes(b"d" * 100001)
    assert over("DIARY.md", "100,001") in tell(env.run("start")[1])


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_each_limit_is_a_setting_of_its_own(env):
    (env.home / ".lobster-tools.conf").write_text("PLAN_MD_WARN=1,000\nDIARY_MD_WARN=20\n",
                                                  encoding="utf-8")
    (env.project / "PLAN.md").write_bytes(b"p" * 1000)
    assert tell(env.run("start")[1]) == [over("DIARY.md", "50", "20")]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("name", ["PLAN_MD_WARN", "DIARY_MD_WARN"])
def test_a_setting_that_is_not_a_number_is_refused_as_the_others_are(env, name):
    (env.home / ".lobster-tools.conf").write_text(name + "=lots\n", encoding="utf-8")
    code, out, err = env.run("end")
    assert (code, out) == (2, "")
    assert err == ('session-check: %s in ~/.lobster-tools.conf is "lots": give a whole number of bytes, '
                   "such as 20000000\n" % name)
    assert env.calls() == []


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_json_has_both_sizes_and_the_limits_and_null_for_no_plan(env):
    sizes = json.loads(env.run("start", "--json")[1])["sizes"]
    assert (sizes["plan_md"], sizes["diary_md"]) == (None, {"bytes": 50})
    assert (sizes["limits"]["PLAN_MD_WARN"], sizes["limits"]["DIARY_MD_WARN"]) == (100000, 100000)
    (env.project / "PLAN.md").write_bytes(b"secret plan")
    out = env.run("end", "--json")[1]
    assert json.loads(out)["sizes"]["plan_md"] == {"bytes": 11}
    assert "secret" not in out
