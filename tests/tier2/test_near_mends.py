"""Regression coverage for the nine near-tests mends."""
import pytest

from lobstertools import green, neartests, order


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize(("argv", "status"), [(("--mistyped",), 2), (("--help",), 0), ((), 3)])
def test_pytest_gets_one_missing_path_even_when_near_tests_cannot_answer(pond, monkeypatch, argv, status):
    monkeypatch.setattr(neartests.check, "run_git", lambda *_: (128, b"", "git refused"))
    code, out, err = pond.run("--for-pytest", *argv)
    assert (code, out) == (status, "no-test-is-concerned\n")
    assert err
    assert not (pond.path / out.strip()).exists()


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("error", [OSError("could not open"), RuntimeError("unexpected"), KeyboardInterrupt()])
def test_pytest_gets_the_missing_path_when_reading_is_interrupted(pond, monkeypatch, capsys, error):
    def cannot_read(_project, _path):
        raise error

    pond.changed("pond/fish.py")
    monkeypatch.setattr(neartests.Project, "tree", cannot_read)
    if isinstance(error, OSError):
        code, out, err = pond.run("--for-pytest")
        assert (code, out) == (3, "no-test-is-concerned\n")
        assert "could not open" in err
    else:
        assert pond.run("--help")[0] == 0     # prepare git's answers before calling main directly
        with pytest.raises(type(error)):
            neartests.main(["--for-pytest", "pond/fish.py"])
        assert capsys.readouterr().out == "no-test-is-concerned\n"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_no_tests_sentinel_also_works_if_that_file_exists(pond):
    pond.write("no-test-is-concerned")
    code, out, _ = pond.run("--for-pytest")
    assert code == 0
    assert len(out.split()) == 1
    assert not (pond.path / out.strip()).exists()


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_the_server_distinguishes_names_from_imports(pond):
    pond.write("runner/go.py", "from pond import fish\nFLOWS = HERE / 'flows.json'\n")
    pond.write("config/flows.json", "{}\n")
    pond.changed("config/flows.json", "pond/fish.py")
    code, out, err = pond.run("--commands", "--server", "runner")
    assert code == 0
    assert out.splitlines() == ["server   pond/fish.py", "server names config/flows.json"]
    assert "need not follow" not in err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize(("name", "content"), [("runner/go.sh", "#!/bin/sh\n"), ("runner/go.py", "def broken(:\n")])
def test_the_server_names_what_it_cannot_follow_even_in_a_clean_tree(pond, name, content):
    pond.write(name, content)
    code, _, err = pond.run("--commands", "--server", "runner")
    assert code == 0
    assert name in err
    assert "need not follow" not in err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_an_unread_transitive_server_dependency_blocks_reassurance(pond):
    pond.write("runner/go.py", "from pond import fish\n")
    pond.write("pond/fish.py", "from pond import broken\n")
    pond.write("pond/broken.py", "def broken(:\n")
    code, out, err = pond.run("--commands", "--server", "runner")
    assert code == 0
    assert "server   pond/broken.py\n" in out
    assert "pond/broken.py" in err
    assert "need not follow" not in err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("registration", [
    "from pond.wet import wet as everywhere\n",
    "from pond.wet import hook as pytest_runtest_setup\n",
    "pytest_plugins = ['helpers.wet']\n",
    "pytest_plugins = 'wet'\n",
])
def test_imported_pytest_registration_concerns_all_tests_beneath_it(pond, registration):
    helper = ("import pytest\nfrom pond import fish\n"
              "@pytest.fixture(autouse=True, name='water')\ndef wet():\n    pass\n"
              "def hook():\n    pass\n")
    pond.write("pond/wet.py", helper)
    if "helpers.wet" in registration:
        pond.write("src/helpers/wet.py", helper)
    pond.write("checks/conftest.py", registration)
    pond.write("checks/test_dry.py", "def test_dry():\n    pass\n")
    assert pond.near("pond/fish.py") == ["checks/test_dry.py", "tests/test_net.py"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("assignment", ["settings.CLOCK = fish", "settings['X'] = fish",
                                        "(a, settings.CLOCK) = None, fish"])
def test_assignments_with_a_non_name_target_are_always_used(pond, assignment):
    pond.write("checks/conftest.py", "from pond import fish\n" + assignment + "\n")
    pond.write("checks/test_dry.py", "def test_dry():\n    pass\n")
    assert pond.near("pond/fish.py") == ["checks/test_dry.py", "tests/test_net.py"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_unused_annotated_name_assignment_stays_selective(pond):
    pond.write("checks/conftest.py", "from pond import fish\nunused: object = fish\n")
    pond.write("checks/test_dry.py", "def test_dry():\n    pass\n")
    assert pond.near("pond/fish.py") == ["tests/test_net.py"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("through_conftest", [False, True])
def test_a_conftest_from_another_folder_is_followed_as_a_module(pond, through_conftest):
    pond.write("foreign/conftest.py", "from pond import fish\nworld = fish\n")
    if through_conftest:
        pond.write("checks/conftest.py", "from foreign.conftest import world\n")
        pond.write("checks/test_world.py", "def test_world(world):\n    pass\n")
    else:
        pond.write("checks/test_world.py", "from foreign.conftest import world\n")
    assert pond.near("foreign/conftest.py") == ["checks/test_world.py"]
    assert pond.near("pond/fish.py") == ["checks/test_world.py", "tests/test_net.py"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize(("entry", "command"), [
    ("pond/__main__.py", "subprocess.run([sys.executable, '-m', 'pond'])"),
    ("src/lake/deep.py", "subprocess.run(('python3', '-m', 'lake.deep'))"),
    ("pond/deep/__main__.py", "subprocess.run(['python', '-m', 'pond.deep'])"),
    ("pond/deep/__main__.py", "os.system('python3 -m pond.deep')"),
])
def test_literal_python_module_commands_follow_the_entry_point(pond, entry, command):
    if entry.startswith("src/"):
        pond.write("src/lake/__init__.py")
    if entry.endswith("/deep/__main__.py"):
        pond.write("pond/deep/__init__.py")
    pond.write(entry, "from pond import fish\n")
    pond.write("tests/test_cli.py", command + "\n")
    assert pond.near("pond/fish.py") == ["tests/test_cli.py", "tests/test_net.py"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_both_default_pytest_names_share_the_same_rule(pond):
    pond.write("fish_test.py", "from pond import fish\n")
    assert pond.near("pond/fish.py") == ["fish_test.py", "tests/test_net.py"]
    assert green.is_test("fish_test.py")
    assert order.path_kind("fish_test.py", "100644") == "test"


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("settings", ["pyproject.toml", "pytest.ini", "tox.ini", "setup.cfg"])
def test_settings_that_may_concern_all_tests_are_reported_with_or_without_a_selection(pond, settings):
    pond.write(settings)
    for changed in [(settings,), (settings, "pond/fish.py")]:
        code, out, err = pond.run(*changed)
        assert code == 0
        assert out == ("tests/test_net.py\n" if len(changed) > 1 else "")
        assert settings + " may concern every test" in err
        assert "not seen:" in err
        assert "The whole suite still has to run." in err


@pytest.mark.xfail(strict=True, reason="waiting for the code")
@pytest.mark.parametrize("root_package", [False, True])
def test_nested_namespace_packages_can_have_several_locations(pond, root_package):
    if root_package:
        pond.write("src/__init__.py")
    for root in ("src", "vendor"):
        pond.write(root + "/lake/deep.py")
    pond.write("tests/test_lake.py", "from lake.deep import fish\n")
    for root in ("src", "vendor"):
        assert pond.near(root + "/lake/deep.py") == ["tests/test_lake.py"]
