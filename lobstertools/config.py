"""~/.lobster-tools.conf: KEY=value lines, # comments, optional quotes, ~ for home."""
import os


class ConfigError(Exception):
    pass


def parse_conf(text, home):
    settings = {}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ConfigError("line %d of the config file is not KEY=value: %r" % (number, raw))
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if value == "~" or value.startswith("~/"):
            value = home + value[1:]
        settings[key.strip()] = value
    return settings


def read_conf(home):
    """The settings, {} when there is no file. Raises ConfigError, saying why, when it cannot be read."""
    path = os.path.join(home, ".lobster-tools.conf")
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(getattr(error, "strerror", None) or str(error)) from None
    return parse_conf(text, home)


def setting(name, home, *given):
    """The first value given (a flag, a variable), else NAME in the settings file, which is read only then:
    one wrong line in it must not stop those who do not need it. None when nothing names it."""
    return next(filter(None, given), None) or read_conf(home).get(name) or None
