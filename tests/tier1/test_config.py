import pytest

from lobstertools import config


def test_reads_key_value_lines_with_comments_quotes_blank_lines_and_home():
    text = '# the mail root\n\nMAIL_ROOT = "~/projects/mail"\nOTHER=\'plain\'  \n'
    assert config.parse_conf(text, home="/Users/s") == {
        "MAIL_ROOT": "/Users/s/projects/mail",
        "OTHER": "plain",
    }


def test_a_line_without_an_equals_sign_is_reported_with_its_number():
    with pytest.raises(config.ConfigError) as caught:
        config.parse_conf("MAIL_ROOT=~/m\nthis is not a setting\n", home="/h")
    assert "line 2" in str(caught.value)


def test_root_comes_from_the_flag_then_the_variable_then_the_file(tmp_path):
    home = str(tmp_path)
    assert config.setting("MAIL_ROOT", home, None, "") is None
    (tmp_path / ".lobster-tools.conf").write_text("MAIL_ROOT=/file\n", "utf-8")
    assert config.setting("MAIL_ROOT", home, "/flag", "/env") == "/flag"
    assert config.setting("MAIL_ROOT", home, None, "/env") == "/env"
    assert config.setting("MAIL_ROOT", home, None, None) == "/file"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("odd", ["\x0c", "\x0b", "\x85", "\u2028"])
def test_a_line_ends_at_a_newline_alone(odd):
    assert config.parse_conf("A=x%sy\nB=2\n" % odd, "/h") == {"A": "x%sy" % odd, "B": "2"}
