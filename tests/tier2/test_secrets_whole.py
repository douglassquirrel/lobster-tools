"""`secrets set` writes env.sh whole (gardener's reading of Request 145's first piece): a link stays a link, a stop leaves no
copy of the keys, and the line that says how to set a value can be typed as it stands."""
import os
import pathlib
import shlex
import signal

import pytest
from secrets_helpers import vault  # noqa: F401  (the fixture)
from test_secrets_set import asker

from lobstertools import secrets

pytestmark = pytest.mark.xfail(strict=True, reason="waiting for the code")
SET = "export G_ID='old-one'\n"


def test_a_link_stays_a_link_and_the_file_it_leads_to_is_written(vault):  # noqa: F811
    folder = vault.make("google", SET)
    kept = vault.tmp / "kept"
    kept.mkdir(mode=0o700)
    (folder / "env.sh").rename(kept / "env.sh")
    (folder / "env.sh").symlink_to(kept / "env.sh")
    code, _, err = vault.run("set", "google", "G_ID", *vault.r, tty=True, ask=asker("new-value", []))
    assert (code, err) == (0, "")
    assert (folder / "env.sh").is_symlink() and "new-value" in (kept / "env.sh").read_text()


def test_a_stop_in_the_midst_of_the_write_leaves_no_copy_of_the_keys(vault, monkeypatch):  # noqa: F811
    folder = vault.make("google", SET)
    real = os.replace

    def stop_before(src, dst):
        signal.raise_signal(signal.SIGINT)
        real(src, dst)

    monkeypatch.setattr(os, "replace", stop_before)
    with pytest.raises(KeyboardInterrupt):
        vault.run("set", "google", "G_ID", *vault.r, tty=True, ask=asker("new-value", []))
    assert sorted(path.name for path in folder.iterdir()) == ["env.sh"]
    assert "new-value" in (folder / "env.sh").read_text()


def test_the_line_that_says_how_to_put_a_value_in_can_be_typed_as_it_stands(vault):  # noqa: F811
    folder = vault.make("google", "export G_ID=''\n")
    code, _, err = vault.run("run", "google", "--need", "G_ID", *vault.r, "--", "true")
    command = str(pathlib.Path(secrets.__file__).resolve().parents[1] / "secrets")
    assert code == 125
    assert err.endswith("put a value in with: %s set --set-dir %s G_ID\n" % (shlex.quote(command), shlex.quote(str(folder))))
