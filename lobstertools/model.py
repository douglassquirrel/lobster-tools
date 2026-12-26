"""session-check model: which model and effort this session is running (Request 44). Reads only.

It reads this session's transcript (found by CLAUDE_CODE_SESSION_ID) and the project's lobster.conf,
and prints one line. The transcript's form is Claude Code's own and not documented, so anything in it
that is not understood is "cannot tell", never a pass. It prints nothing of the transcript but the
model and the effort, and those only when they are plain words.
"""
import json
import os
import re

from lobstertools import config

MODELS = ("haiku", "sonnet", "opus", "fable")             # from lowest
EFFORTS = ("low", "medium", "high", "xhigh", "max")       # from lowest

PLAIN = re.compile(r"[A-Za-z0-9.\[\]-]{1,64}\Z")
SESSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,127}\Z")

NO_FORM = "the newest reply in the transcript is in a form this command does not know (no %s)"


class CannotTell(Exception):
    """Why the model or the effort cannot be told."""


def model_rank(text):
    """The rank of the one word of MODELS in a model's id, or None."""
    if not PLAIN.match(text):
        return None
    found = [w for w in re.split(r"[^a-z]+", text.lower()) if w in MODELS]
    return MODELS.index(found[0]) if len(found) == 1 else None


def effort_rank(text):
    return EFFORTS.index(text.lower()) if text.lower() in EFFORTS else None


def verdict(shown, wanted):
    """"passes" or "lower", for two (model, effort) pairs whose ranks are known."""
    enough = (model_rank(shown[0]) >= model_rank(wanted[0])
              and effort_rank(shown[1]) >= effort_rank(wanted[1]))
    return "passes" if enough else "lower"


def read_line(number, raw):
    try:
        line = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise CannotTell("line %d of the transcript is not JSON" % number) from None
    if not isinstance(line, dict):
        raise CannotTell("line %d of the transcript is not a JSON object" % number)
    return line


def made_up(line):
    """A reply of no real model, such as <synthetic>."""
    body = line.get("message")
    name = body.get("model") if isinstance(body, dict) else None
    return isinstance(name, str) and name.startswith("<") and name.endswith(">")


def newest_reply(data, session):
    """(model, effort) of the newest reply of the main conversation in a transcript's bytes."""
    if not data:
        raise CannotTell("the transcript is empty")
    newest, raws = None, data.split(b"\n")
    if raws[-1] == b"":
        raws.pop()
    for number, raw in enumerate(raws, 1):
        line = read_line(number, raw)
        if (line.get("type") == "assistant" and line.get("isSidechain") is not True
                and not made_up(line)):
            newest = line
    if newest is None:
        raise CannotTell("the transcript has no reply of the main conversation yet")
    if newest.get("isSidechain") is not False:
        raise CannotTell(NO_FORM % "isSidechain")
    if newest.get("sessionId") != session:
        raise CannotTell("the newest reply is of another session")
    body = newest.get("message")
    name = body.get("model") if isinstance(body, dict) else None
    if not isinstance(name, str):
        raise CannotTell(NO_FORM % "message.model")
    if not isinstance(newest.get("effort"), str):
        raise CannotTell(NO_FORM % "effort")
    return name, newest["effort"]


def transcript_path(env, home):
    """The one transcript of this session, and its id. Never the newest of a folder: two sessions in
    one folder would be confused."""
    session = env.get("CLAUDE_CODE_SESSION_ID")
    if not session:
        raise CannotTell("CLAUDE_CODE_SESSION_ID is not set, so this session's transcript cannot "
                         "be found")
    if not SESSION.match(session):
        raise CannotTell("CLAUDE_CODE_SESSION_ID is not of the form this command knows")
    try:
        projects = os.path.join(config.claude_folder(env, home), "projects")
    except config.ConfigError as problem:
        raise CannotTell(str(problem)) from None
    try:
        folders = sorted(os.listdir(projects))
    except OSError:
        folders = []
    paths = [os.path.join(projects, folder, session + ".jsonl") for folder in folders]
    found = [path for path in paths if os.path.isfile(path)]
    if not found:
        raise CannotTell("no transcript of this session was found in %s" % projects)
    if len(found) > 1:
        raise CannotTell("%d transcripts of this session were found in %s" % (len(found), projects))
    return found[0], session


def known(what, text, rank):
    if rank(text) is None:
        named = ", %s," % text if PLAIN.match(text) else ""
        raise CannotTell("%s%s is not one this command can rank" % (what, named))


def shown(env, home):
    """(model, effort) of this session's newest reply, both of known rank."""
    path, session = transcript_path(env, home)
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError as problem:
        raise CannotTell("the transcript could not be read (%s)" % problem.strerror) from None
    name, effort = newest_reply(data, session)
    known("the transcript's model", name, model_rank)
    known("the transcript's effort", effort, effort_rank)
    return name, effort


def wanted(path, home):
    """(MODEL, EFFORT) of lobster.conf, both of known rank."""
    if not os.path.isfile(path):
        raise CannotTell("there is no %s" % path)
    try:
        with open(path, encoding="utf-8") as handle:
            conf = config.parse_conf(handle.read(), home)
    except (OSError, UnicodeDecodeError, config.ConfigError) as problem:
        raise CannotTell("%s could not be read (%s)" % (path, problem)) from None
    for key, rank in (("MODEL", model_rank), ("EFFORT", effort_rank)):
        if not conf.get(key):
            raise CannotTell("%s has no %s line" % (path, key))
        known("%s: %s" % (path, key), conf[key], rank)
    return conf["MODEL"], conf["EFFORT"]


def judge(project, conf_path):
    """The one line to print, and "passes", "lower" or "cannot tell"."""
    home = os.path.expanduser("~")
    try:
        have = shown(os.environ, home)
        ask = wanted(conf_path or os.path.join(project, "lobster.conf"), home)
    except CannotTell as reason:
        return "Cannot tell: %s." % reason, "cannot tell"
    result = verdict(have, ask)
    return "The transcript shows %s at %s; lobster.conf asks for %s at %s: %s." % (
        have + ask + (result,)), result
