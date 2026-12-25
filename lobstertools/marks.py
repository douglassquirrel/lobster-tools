"""commit-green's marks: a test file's text read, its waiting tests marked, and the marks taken off again. On text alone: no file is
opened here."""
import ast
import platform

WAITING = "waiting for the code"
MARK = '@pytest.mark.xfail(strict=True, reason="%s")' % WAITING
IMPORT = "import pytest  # noqa: I001  (commit-green: for the marks)"
BOM = "\ufeff"


class Unreadable(Exception):
    """A test file's text that this Python cannot read."""


def tree_of(path, text):
    """TEXT, of the test file PATH, as `ast` reads it."""
    try:
        return ast.parse(text.removeprefix(BOM))
    except (SyntaxError, ValueError) as error:          # ValueError: bytes that are no UTF-8
        raise Unreadable("%s cannot be read by the Python that runs commit-green (%s), so no mark can be put in or taken off: %s" % (
            path, platform.python_version(), error)) from None


def functions(node, prefix=""):
    """(name as pytest has it after the file, node) of each function and class in NODE."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            yield prefix + child.name, child
            if isinstance(child, ast.ClassDef):
                yield from functions(child, prefix + child.name + "::")
        elif isinstance(child, (ast.stmt, ast.ExceptHandler)):
            yield from functions(child, prefix)


def first_line(node):
    """The line NODE begins on, its decorators with it, counted from 0."""
    return min([decorator.lineno for decorator in node.decorator_list] + [node.lineno]) - 1


def written(text, node):
    """The lines of TEXT that NODE is, with its decorators."""
    return "\n".join(text.split("\n")[first_line(node):node.end_lineno])


def uses_pytest(tree):
    return any(isinstance(node, ast.Name) and node.id == "pytest" for node in ast.walk(tree))


def marked(path, text, lines):
    """TEXT with the mark above each of LINES (counted from 0), and pytest brought in when its name is not there."""
    body = tree_of(path, text).body
    start_, split = (BOM, text[len(BOM):].split("\n")) if text.startswith(BOM) else ("", text.split("\n"))
    for number in sorted(lines, reverse=True):
        line = split[number]
        indent, end = line[:len(line) - len(line.lstrip())], "\r" if line.endswith("\r") else ""
        split.insert(number, indent + MARK + end)
    if not any(isinstance(node, ast.Import) and any(a.name == "pytest" and not a.asname for a in node.names) for node in body):
        first = 0
        for node in body:       # after the docstring and what must come first of all
            words = isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and node is body[0]
            if not words and not (isinstance(node, ast.ImportFrom) and node.module == "__future__"):
                break
            first = node.end_lineno
        split.insert(first, IMPORT + ("\r" if split[0].endswith("\r") else ""))
    return start_ + "\n".join(split)


def ours(path, text, only=("",)):
    """{line, counted from 1: name of the test or class} of each of our marks in TEXT, on what ONLY names ("": all of it)."""
    if MARK not in text:        # then it need not be read
        return {}
    split = text.split("\n")
    return {decorator.lineno: name for name, node in functions(tree_of(path, text)) for decorator in node.decorator_list
            if split[decorator.lineno - 1].strip() == MARK and any(one in ("", name) or name.startswith(one + "::") for one in only)}


def unmarked(path, text, only=("",)):
    """TEXT without our marks on what ONLY names ("": all of it), and, once nothing uses pytest, without the line that brought it
    in for them."""
    if MARK not in text and IMPORT not in text:
        return text
    above = ours(path, text, only)
    left = [line for number, line in enumerate(text.split("\n"), 1) if number not in above]
    if not uses_pytest(tree_of(path, "\n".join(left))):
        left = [line for line in left if line.lstrip(BOM).rstrip("\r") != IMPORT]
    return "\n".join(left)


def tests_in(path, text):
    """{name: its lines, word for word} of each function and class in TEXT, of the test file PATH."""
    return {name: written(text, node) for name, node in functions(tree_of(path, text))}
