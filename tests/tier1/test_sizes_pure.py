"""The pure parts of session-check's sizes (Requests 86 and 82; PLAN.md "`session-check` warns of a
large file in git and a large history"; "Settled" 98): the memory folder's name, the limits, reading
git's listings, grouping the history's blobs by path, and adding up CLAUDE.md and the memory. On
invented bytes and invented folders only.

The module is imported inside each test, so that these tests could be committed, marked as waiting,
before it existed."""
import importlib

import pytest


def sizes():
    return importlib.import_module("lobstertools.sizes")


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_memory_folder_is_the_path_with_every_character_but_letters_and_digits_made_a_dash():
    s = sizes()
    assert s.memory_folder_name("/Users/a/projects/code/x-code") == "-Users-a-projects-code-x-code"
    assert s.memory_folder_name("/private/tmp/.claude/a_b c") == "-private-tmp--claude-a-b-c"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("text, number", [("20000000", 20000000), ("20,000,000", 20000000),
                                          ("20_000_000", 20000000), (" 7 ", 7)])
def test_a_limit_is_a_whole_number_of_bytes_with_commas_or_underscores_allowed(text, number):
    assert sizes().parse_limit(text) == number


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("text", ["", "abc", "0", "-5", "1.5", "20MB", ",5", "1,,0"])
def test_anything_else_is_not_a_limit(text):
    assert sizes().parse_limit(text) is None


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_limits_default_to_the_requests_figures_and_a_setting_changes_one():
    s = sizes()
    assert s.limits({}) == {"GIT_FILE_WARN": 20000000, "GIT_BLOB_WARN": 50000000,
                            "GIT_HISTORY_WARN": 500000000, "CLAUDE_MD_WARN": 40000,
                            "MEMORY_WARN": 20000}
    assert s.limits({"MEMORY_WARN": "5,000", "OTHER": "x"})["MEMORY_WARN"] == 5000


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_bad_limit_is_refused_naming_the_setting_and_its_value():
    s = sizes()
    with pytest.raises(s.BadLimit) as caught:
        s.limits({"GIT_FILE_WARN": "lots"})
    assert str(caught.value) == ('GIT_FILE_WARN in ~/.lobster-tools.conf is "lots": give a whole '
                                 'number of bytes, such as 20000000')


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_object_listing_gives_the_size_of_each_blob_and_nothing_else():
    data = b"aaa blob 10\nbbb tree 5\nccc blob 30\nddd commit 200\n\n"
    assert sizes().parse_objects(data) == {"aaa": 10, "ccc": 30}


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_index_listing_gives_each_path_its_blob_whatever_its_name():
    data = ("100644 aaa 0\tlogs/day one.log\0100755 bbb 0\tcafé/\"$x\".sh\0").encode()
    assert sizes().parse_index(data) == {"logs/day one.log": "aaa", 'café/"$x".sh': "bbb"}


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_history_listing_gives_each_blob_its_path_and_passes_over_commits():
    data = "c1\nt1 \nt2 logs\naaa logs/day one.log\nbbb café.txt\n".encode()
    assert sizes().parse_paths(data) == {"t1": "", "t2": "logs", "aaa": "logs/day one.log",
                                         "bbb": "café.txt"}


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_blobs_over_the_limit_are_grouped_by_path_with_the_largest_and_the_count_of_versions():
    s = sizes()
    blobs = {"a1": 10, "a2": 60000000, "a3": 120000000, "b1": 55000000, "c1": 70000000,
             "d1": 99}
    paths = {"a1": "logs/day.log", "a2": "logs/day.log", "a3": "logs/day.log", "b1": "data.bin",
             "d1": "small.txt"}
    # c1 is in no listing of the history: dangling, so a push would not send it
    assert s.history_blobs(blobs, paths, 50000000) == [
        s.Blob("logs/day.log", "a3", 120000000, 3),
        s.Blob("data.bin", "b1", 55000000, 1),
    ]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_history_is_every_file_under_objects_added_up(tmp_path):
    objects = tmp_path / ".git" / "objects"
    (objects / "pack").mkdir(parents=True)
    (objects / "ab").mkdir()
    (objects / "pack" / "pack-1.pack").write_bytes(b"x" * 300)
    (objects / "pack" / "pack-1.idx").write_bytes(b"x" * 20)
    (objects / "ab" / "cdef").write_bytes(b"x" * 7)
    assert sizes().history_bytes(str(tmp_path / ".git")) == 327
    assert sizes().history_bytes(str(tmp_path / "nothing")) == 0


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_claude_md_counts_the_files_it_names_on_a_line_of_their_own_but_lobster_rules(tmp_path):
    home, project = tmp_path / "home", tmp_path / "project"
    home.mkdir()
    project.mkdir()
    (project / "CLAUDE.md").write_text("# Rules\n\n@LOBSTER-RULES.md\n@notes/more.md\n"
                                       "  @~/shared.md  \nsee @inline.md here\n@missing.md\n",
                                       encoding="utf-8")
    (project / "LOBSTER-RULES.md").write_bytes(b"r" * 1000)
    (project / "notes").mkdir()
    (project / "notes" / "more.md").write_bytes(b"m" * 100)
    (project / "inline.md").write_bytes(b"i" * 5)
    (home / "shared.md").write_bytes(b"s" * 10)
    found = sizes().claude_md(str(project), str(home))
    own = len((project / "CLAUDE.md").read_bytes())
    assert found == own + 100 + 10
    assert sizes().rules_md(str(project)) == 1000


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_no_claude_md_and_no_lobster_rules_are_none(tmp_path):
    assert sizes().claude_md(str(tmp_path), str(tmp_path)) is None
    assert sizes().rules_md(str(tmp_path)) is None


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_memory_is_every_file_in_its_folder_added_up_and_no_folder_is_none(tmp_path):
    home, project = tmp_path / "home", tmp_path / "my project"
    project.mkdir()
    assert sizes().memory(str(home), str(project)) is None
    folder = home / ".claude" / "projects" / sizes().memory_folder_name(str(project)) / "memory"
    (folder / "old").mkdir(parents=True)
    (folder / "MEMORY.md").write_bytes(b"x" * 100)
    (folder / "a.md").write_bytes(b"x" * 20)
    (folder / "old" / "b.md").write_bytes(b"x" * 3)
    assert sizes().memory(str(home), str(project)) == sizes().Memory(str(folder), 123, 3)


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_byte_count_is_written_with_commas():
    assert [sizes().thousands(n) for n in (0, 999, 1000, 61234, 1234567)] == [
        "0", "999", "1,000", "61,234", "1,234,567"]


