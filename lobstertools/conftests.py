"""What a conftest.py gives a test, for near-tests: not all that its fixtures load between them, but what the test uses of it.

A conftest is read statement by statement. One that does something for every test (an autouse fixture, a hook of pytest's, an `if`) is
always in use; any other, a fixture say or an import, once a name it binds is mentioned by something in use: the test, a helper of the
tests it leads to, or another statement in use, in this conftest or one further up."""
import ast
import collections

Statement = collections.namedtuple("Statement", "always binds mentions links")


def mentions(tree):
    """Every name TREE uses, takes or imports, and every string in it that could be one (`usefixtures("water")`)."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Constant):
            found.add(node.value if isinstance(node.value, str) else None)
        else:
            found.update(getattr(node, field, None) for field in ("id", "attr", "arg"))
    return found - {None}


def decorator_options(node):
    return {option.arg: option.value for call in node.decorator_list for option in getattr(call, "keywords", ())}


def is_autouse(options):
    return "autouse" in options and getattr(options["autouse"], "value", True) is not False


def autouse_fixtures(tree):
    return {node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and is_autouse(decorator_options(node))}


def plain_targets(node):
    if isinstance(node, ast.Name):
        return {node.id}
    if isinstance(node, ast.Tuple):
        names = [plain_targets(item) for item in node.elts]
        if all(item is not None for item in names):
            return set().union(*names)
    return None


def plugins(tree):
    """Literal module registrations in pytest_plugins."""
    for node in ast.walk(tree):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else ()
        if any(isinstance(target, ast.Name) and target.id == "pytest_plugins" for target in targets):
            values = node.value.elts if isinstance(node.value, (ast.List, ast.Tuple)) else [node.value]
            for value in values:
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    yield value.value


def bound(node):
    """(the names NODE, a statement, binds; whether it does something for every test)."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        options = decorator_options(node)
        names = {node.name, getattr(options.get("name"), "value", None)} - {None}
        return names, is_autouse(options) or node.name.startswith("pytest_")
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        names = {alias.asname or alias.name.split(".")[0] for alias in node.names}
        return names, "*" in names or any(name.startswith("pytest_") for name in names)
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        simple = [plain_targets(target) for target in targets]
        if any(names is None for names in simple):
            return set(), True
        names = set().union(*simple)
        return names, any(name.startswith("pytest_") for name in names)
    return set(), True


def statements(tree, links, imported_autouse):
    """The Statements of a conftest whose text is TREE; LINKS(node): the files a part of it leads to."""
    found = []
    for node in tree.body:
        binds, always = bound(node)
        if isinstance(node, ast.ImportFrom):
            always = always or imported_autouse(node)
        if isinstance(node, ast.Import) and not always:   # an unused `import x` may be there for what loading x does
            always = not binds & set().union(*(mentions(other) for other in tree.body if other is not node))
        found.append(Statement(always, binds, mentions(node), links(node)))
    return found


def given(test, conftests, mentioned, links):
    """The files that CONFTESTS, the Statements of those above TEST, give it. MENTIONED: {file: names} of the tests and their helpers;
    LINKS: {file: files}."""
    unused = [statement for conftest in conftests for statement in conftest]
    names, found, read, waiting = set(), set(), set(), [test]
    while waiting:
        file = waiting.pop()
        if file not in read and file in mentioned:
            read.add(file)
            names |= mentioned[file]
            waiting += links[file]
        more = [statement for statement in unused if statement.always or statement.binds & names]
        if more:
            unused = [statement for statement in unused if statement not in more]
            names = names.union(*(statement.mentions for statement in more))
            files = set().union(*(statement.links for statement in more))
            found |= files
            waiting += [*files, test]       # TEST again: these names may put others in use
    return found
