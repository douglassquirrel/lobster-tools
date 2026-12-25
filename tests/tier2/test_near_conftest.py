"""near-tests: a conftest.py gives a test what the test uses of it, not all that any of its fixtures touches."""
import pytest

CONFTEST = '''import pytest

from pond import reeds


@pytest.fixture
def water():
    from pond import fish
    return fish


@pytest.fixture
def reed_bed():
    return reeds.main()
'''


@pytest.fixture
def den(pond):
    """The pond with a conftest of two fixtures, and one test that uses neither."""
    pond.write("tests/tier2/conftest.py", CONFTEST)
    pond.write("tests/tier2/test_dry.py", "def test_dry():\n    pass\n")
    return pond


def near(den, changed="pond/fish.py"):
    return [path for path in den.near(changed) if path.startswith("tests/tier2/")]


@pytest.mark.parametrize("text", [
    "def test_wet(water):\n    pass\n",
    "import pytest\n\n\n@pytest.mark.usefixtures('water')\ndef test_wet():\n    pass\n",
    "def test_wet(request):\n    request.getfixturevalue('water')\n"])
@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_fixture_concerns_the_tests_that_name_it(den, text):
    den.write("tests/tier2/test_wet.py", text)
    assert near(den) == ["tests/tier2/test_wet.py"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_module_the_conftest_imports_at_its_top_goes_with_the_fixture_that_uses_it(den):
    den.write("tests/tier2/test_bed.py", "def test_bed(reed_bed):\n    pass\n")
    assert near(den, "pond/reeds.py") == ["tests/tier2/test_bed.py"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_fixture_that_uses_another_brings_what_that_one_loads(den):
    den.write("tests/tier2/conftest.py", CONFTEST + "\n\n@pytest.fixture\ndef pool(water):\n    return water\n")
    den.write("tests/tier2/test_pool.py", "def test_pool(pool):\n    pass\n")
    assert near(den) == ["tests/tier2/test_pool.py"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_fixture_of_a_conftest_further_up_is_found(den):
    den.write("tests/tier2/deep/conftest.py", "import pytest\n\n\n@pytest.fixture\ndef well(water):\n    return water\n")
    den.write("tests/tier2/deep/test_well.py", "def test_well(well):\n    pass\n")
    assert near(den) == ["tests/tier2/deep/test_well.py"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_fixture_kept_in_a_helper_is_followed_there_and_back(den):
    den.write("tests/tier2/wet_helpers.py", "import pytest\n\n\n@pytest.fixture\ndef bath(water):\n    return water\n")
    den.write("tests/tier2/conftest.py", CONFTEST + "\n\nfrom wet_helpers import bath  # noqa\n")
    den.write("tests/tier2/test_bath.py", "def test_bath(bath):\n    pass\n")
    assert near(den) == ["tests/tier2/test_bath.py"]
    assert near(den, "tests/tier2/wet_helpers.py") == ["tests/tier2/test_bath.py"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_fixture_with_a_name_of_its_own_is_known_by_it(den):
    den.write("tests/tier2/conftest.py", CONFTEST.replace("fixture\ndef water", "fixture(name='lake')\ndef water"))
    den.write("tests/tier2/test_lake.py", "def test_lake(lake):\n    pass\n")
    assert near(den) == ["tests/tier2/test_lake.py"]


@pytest.mark.parametrize("more", ["@pytest.fixture(autouse=True)\ndef always(water):\n    pass\n",
                                  "def pytest_runtest_setup(item):\n    from pond import fish\n",
                                  "if True:\n    from pond import fish\n"])
def test_what_runs_for_every_test_concerns_every_test(den, more):
    den.write("tests/tier2/conftest.py", CONFTEST + "\n\n" + more)
    assert near(den) == ["tests/tier2/test_dry.py"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_helper_that_is_no_test_and_imports_the_conftest_loads_all_of_it(den):
    den.write("tests/tier2/tools.py", "import conftest\n")
    den.write("tests/tier2/test_tools.py", "import tools\n")
    assert near(den) == ["tests/tier2/test_tools.py"]


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_test_that_imports_the_conftest_is_told_by_what_it_names_of_it(den):
    den.write("tests/tier2/test_names.py", "import conftest\n\n\ndef test_n():\n    conftest.water\n")
    den.write("tests/tier2/test_other.py", "import conftest\n\n\ndef test_o():\n    conftest.CONSTANT\n")
    assert near(den) == ["tests/tier2/test_names.py"]


def test_the_conftest_itself_still_concerns_every_test_beneath_it(den):
    den.write("tests/tier2/test_wet.py", "def test_wet(water):\n    pass\n")
    assert near(den, "tests/tier2/conftest.py") == ["tests/tier2/test_dry.py", "tests/tier2/test_wet.py"]
    den.write("tests/tier2/conftest.py", "def broken(:\n")
    assert near(den, "pond/reeds.py") == ["tests/tier2/test_dry.py", "tests/tier2/test_wet.py"]
