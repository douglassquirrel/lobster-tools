"""A command-line parser whose options that take one value refuse a second (Request 26 from qiang; PLAN.md
"An option given twice is refused"). argparse keeps the last value of an option given twice, so
`lobster-mail send --to A --to B` sent to B alone and said nothing. Here such an option is refused with
exit 2 and the verb's usage, before the command reads or writes anything. Options meant to be repeated
(action "append") and flags (store_true and the like) are as argparse makes them. Shortened flags are
refused too (allow_abbrev=False, shared rule 7).
"""
import argparse

GIVEN = "_once_given"   # kept on the namespace while parsing, taken off before the command sees it
TO_TWICE = "--to is given twice; one send goes to one mailbox: send once to each"


class StoreOnce(argparse.Action):
    """argparse's "store", refusing a second value for the same option."""

    def __call__(self, parser, namespace, values, option_string=None):
        given = getattr(namespace, GIVEN, None)
        if given is None:
            given = set()
            setattr(namespace, GIVEN, given)
        if option_string is not None and self.dest in given:
            name = max(self.option_strings, key=len)
            parser.error(TO_TWICE if name == "--to" else "%s is given twice; give it once" % name)
        given.add(self.dest)
        setattr(namespace, self.dest, values)


class Parser(argparse.ArgumentParser):
    """ArgumentParser with StoreOnce for every option that takes one value, its verbs' parsers too."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)
        self.register("action", None, StoreOnce)
        self.register("action", "store", StoreOnce)

    def parse_known_args(self, args=None, namespace=None):
        parsed, rest = super().parse_known_args(args, namespace)
        if hasattr(parsed, GIVEN):
            delattr(parsed, GIVEN)
        return parsed, rest
