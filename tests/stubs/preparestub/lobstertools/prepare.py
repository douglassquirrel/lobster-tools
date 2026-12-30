"""Stand-in for what the program on the other Mac uses of prepare.py: the files a requirements file names by `-r`."""
import os


class Failure(Exception):
    pass


def vet_requirements(path, seen=None):
    seen = set() if seen is None else seen
    seen.add(os.path.realpath(path))
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("-r "):
                vet_requirements(os.path.join(os.path.dirname(path), line[3:].strip()), seen)
