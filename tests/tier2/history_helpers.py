"""The scratch project of the move-history tests: an invented diary and plan, and the stand-in git of
the session-check tests on PATH, which says a file is committed unless the test says otherwise."""
import contextlib
import io
import json
import os
import pathlib
import sys

import pytest
from git_in_process import answer_in_process

NOW = "2026-12-19T03:10:00+00:00"
STUB = pathlib.Path(__file__).resolve().parents[1] / "stubs" / "gitstub"
DIARY = ("# Diary\n\n## Where things stand\n\nAll well: café.\n\n## Log\n\n"
         "### 1 March 2026 — Seeds\n\nSown $(rm -rf /) `x` \"q\".\n\n"
         "### 2 March 2026 — Rain\n\n```\n### 9 March 2026 in a block\n```\n\n"
         "### 5 March 2026 — Sun\n\nOut.\n").encode()
PLAN = (b"# Plan\n\n## Where things stand\n\nFine.\n\n## Beds\n\nDug.\n\n### Deep\n\nDeeper.\n\n"
        b"## Paths\n\nGravel.\n\n## Settled\n\n1. Dig.\n2. No dig.\n3. Gravel.")


@pytest.fixture
def shed(tmp_path, monkeypatch, request):
    project = tmp_path / "garden-code"
    (project / "old").mkdir(parents=True)
    (project / "DIARY.md").write_bytes(DIARY)
    (project / "PLAN.md").write_bytes(PLAN)
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    os.symlink(str(STUB), str(bin_ / "git"))
    monkeypatch.setenv("PATH", os.pathsep.join([str(bin_), os.path.dirname(sys.executable),
                                                os.environ.get("PATH", "")]))
    monkeypatch.setenv("GIT_STUB_LOG", str(tmp_path / "git-calls.jsonl"))
    monkeypatch.setenv("GIT_STUB_SPEC", str(tmp_path / "git-spec.json"))
    answer_in_process(request, monkeypatch)
    monkeypatch.setenv("LOBSTER_MAIL_NOW", NOW)
    monkeypatch.chdir(project)

    class Shed:
        pass

    s = Shed()
    s.tmp, s.project, s.bin = tmp_path, project, bin_
    s.diary, s.plan, s.old = project / "DIARY.md", project / "PLAN.md", project / "old" / "D.md"
    s.spec = {"repos": {str(project): {}, str(project / "old"): {}}}

    def run(*argv):
        from lobstertools import move
        (tmp_path / "git-spec.json").write_text(json.dumps(s.spec), encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = move.main(list(argv))
            except SystemExit as exit_:
                code = exit_.code if isinstance(exit_.code, int) else 1
        return code, out.getvalue(), err.getvalue()

    def files():
        return {str(p.relative_to(project)): p.read_bytes()
                for p in sorted(project.rglob("*")) if p.is_file()}

    s.run, s.files = run, files
    return s
