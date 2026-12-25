"""The scratch project of the near-tests tests: an invented package, `pond`, with commands and tests of its own, and the
stand-in git on PATH, which lists the files that are there and says what the test calls changed."""
import contextlib
import io
import json
import os
import pathlib
import sys

import pytest
from git_in_process import answer_in_process

STUB = pathlib.Path(__file__).resolve().parents[1] / "stubs" / "gitstub"
COMMAND = "#!/usr/bin/env python3\nfrom pond.%s import main\n\nmain()\n"


@pytest.fixture
def pond(tmp_path, monkeypatch, request):
    project, bin_ = tmp_path / "pond-code", tmp_path / "bin"
    (project / ".git").mkdir(parents=True)
    bin_.mkdir()
    os.symlink(str(STUB), str(bin_ / "git"))
    monkeypatch.setenv("PATH", os.pathsep.join([str(bin_), os.path.dirname(sys.executable), os.environ.get("PATH", "")]))
    monkeypatch.setenv("GIT_STUB_LOG", str(tmp_path / "git-calls.jsonl"))
    monkeypatch.setenv("GIT_STUB_SPEC", str(tmp_path / "git-spec.json"))
    answer_in_process(request, monkeypatch)
    monkeypatch.chdir(project)

    class Pond:
        path, spec, gone = project, {}, []

        def write(self, name, text="", command=False):
            file = project / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
            if command:
                file.chmod(0o755)

        def changed(self, *names, code=" M"):
            self.spec["status"] = "".join("%s %s\0" % (code, name) for name in names)

        def since(self, *names):
            self.spec["log"] = "".join(name + "\0" for name in names)

        def files(self):
            return sorted(str(p.relative_to(project)) for p in project.rglob("*")
                          if p.is_file() and ".git" not in p.relative_to(project).parts)

        def run(self, *argv):
            from lobstertools import neartests
            told = dict({"status": "", "ls_files": "".join(name + "\0" for name in self.files() + self.gone)}, **self.spec)
            (tmp_path / "git-spec.json").write_text(json.dumps({"repos": {str(project): told}}), encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = neartests.main(list(argv))
                except SystemExit as exit_:
                    code = exit_.code if isinstance(exit_.code, int) else 1
            return code, out.getvalue(), err.getvalue()

        def near(self, *argv):
            """The files printed, when all went well."""
            code, out, err = self.run(*argv)
            assert code == 0, err
            return out.splitlines()

        def asked(self):
            log = tmp_path / "git-calls.jsonl"
            return [json.loads(line)["args"] for line in log.read_text("utf-8").splitlines()]

    made = Pond()
    made.write("pond/__init__.py")
    made.write("pond/fish.py", "def count():\n    return 2\n")
    made.write("pond/net.py", "from pond import fish\n\n\ndef main():\n    return fish.count()\n")
    made.write("pond/reeds.py", "import json\n\n\ndef main():\n    return json.dumps(1)\n")
    made.write("tests/test_net.py", "from pond import net\n\n\ndef test_net():\n    assert net.main() == 2\n")
    made.write("tests/test_reeds.py", "import pond.reeds\n\n\ndef test_reeds():\n    assert pond.reeds.main()\n")
    return made
