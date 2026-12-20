"""Static check: no Python file runs a side effect just by being imported.

In the V1.0 release a test module ended with a call to one of its own functions at module level, so collecting
the suite listed objects in S3. This test reads every ``.py`` file of ``src/``, ``tests/``, ``scripts/`` and
``database/`` with :mod:`ast`, without importing it, and fails when a statement that runs at import time (module
level, a class body, a decorator or a default argument, outside ``if __name__ == "__main__":``) calls

* a function of a network library (AWS, HTTP, sockets, SSH, ``psycopg2.connect``, ``sqlalchemy.create_engine``),
* a subprocess,
* the removal of a file or folder, or
* a function defined in the same file.

Only a direct call is recognized, by its name in the file itself (after resolving the imports). A call that
reaches the network through a function of the project passes: ``aws_utils.list_files_in_s3(...)`` at module
level, or ``conn.Connection().get_session()`` in ``src/denethor/core/repository/__init__.py``, which opens the
database session on import. ``test_import_runtime_effects.py`` imports the modules and catches what they do.

Legitimate cases go in ``ALLOWED``, one reason each. An entry that no longer matches anything also fails the
test, so the list cannot grow stale.
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCANNED_DIRS = ("src", "tests", "scripts", "database")

# Dotted names (after resolving imports) that reach the network.
NETWORK = re.compile(
    r"^(boto3|botocore|requests|urllib3|httpx|aiohttp|paramiko|socket|ssl|smtplib|ftplib|poplib|imaplib"
    r"|telnetlib|webbrowser|urllib\.request|http\.client|xmlrpc\.client|psycopg2\.connect"
    r"|sqlalchemy\.create_engine)(\.|$)"
)
SUBPROCESS = re.compile(
    r"^(subprocess|pty\.spawn|os\.(system|popen|fork|forkpty|posix_spawnp?|exec[lv]p?e?|spawn[lv]p?e?))(\.|$)"
)
REMOVAL = re.compile(r"^(os\.(remove|unlink|rmdir|removedirs)|shutil\.rmtree)$")
# Methods that remove a file or folder whatever their receiver is (pathlib.Path.unlink, Path.rmdir, ...).
REMOVAL_METHODS = {"unlink", "rmdir", "rmtree"}

# (file relative to the repository root, dotted name of the call) -> reason.
ALLOWED: dict[tuple[str, str], str] = {
    ("src/denethor/utils/aws_utils.py", "boto3.client"):
        "builds the S3 client of the Lambda handlers once per container; it sends no request",
}


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    kind: str
    call: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.kind} at import time: {self.call}(...)"


def _is_main_guard(node: ast.AST) -> bool:
    if not isinstance(node, ast.If) or not isinstance(node.test, ast.Compare):
        return False
    test = node.test
    if len(test.ops) != 1 or not isinstance(test.ops[0], ast.Eq):
        return False
    sides = [test.left, test.comparators[0]]
    has_name = any(isinstance(s, ast.Name) and s.id == "__name__" for s in sides)
    has_main = any(isinstance(s, ast.Constant) and s.value == "__main__" for s in sides)
    return has_name and has_main


def _import_time_nodes(node: ast.AST):
    """Every node evaluated when the module is imported (function bodies and the main block left out)."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        yield node
        for child in (*node.decorator_list, *node.args.defaults, *node.args.kw_defaults):
            if child is not None:
                yield from _import_time_nodes(child)
        return
    if isinstance(node, ast.Lambda):
        for child in (*node.args.defaults, *node.args.kw_defaults):
            if child is not None:
                yield from _import_time_nodes(child)
        return
    if _is_main_guard(node):
        yield from _import_time_nodes(node.test)
        for child in node.orelse:
            yield from _import_time_nodes(child)
        return
    yield node
    for child in ast.iter_child_nodes(node):
        yield from _import_time_nodes(child)


def _dotted(node: ast.AST) -> str | None:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    if isinstance(node, ast.Call):  # e.g. boto3.client("s3").list_objects_v2(...)
        inner = _dotted(node.func)
        if inner is not None:
            parts.append(inner + "()")
            return ".".join(reversed(parts))
    return None


class _Module:
    def __init__(self, tree: ast.Module):
        self.nodes = list(_import_time_nodes(tree))
        self.aliases: dict[str, str] = {}
        self.local_functions: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname:
                        self.aliases[alias.asname] = alias.name
                    else:
                        root = alias.name.split(".")[0]
                        self.aliases[root] = root
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                for alias in node.names:
                    self.aliases[alias.asname or alias.name] = f"{node.module}.{alias.name}"
        for node in self.nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and self._at_module_scope(node, tree):
                self.local_functions.add(node.name)
        # Names bound at import time to the result of a network call (``s3 = boto3.client("s3")``):
        # a method called on them is a network call too.
        for node in self.nodes:
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Call):
                origin = self.resolve(node.value.func)
                if origin and NETWORK.match(origin):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    for target in targets:
                        if isinstance(target, ast.Name):
                            self.aliases[target.id] = origin + "()"

    @staticmethod
    def _at_module_scope(func: ast.AST, tree: ast.Module) -> bool:
        """True unless ``func`` is a method (a function inside a class body)."""
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and any(child is func for child in ast.walk(node)):
                return False
        return True

    def resolve(self, func: ast.AST) -> str | None:
        name = _dotted(func)
        if name is None:
            return None
        head, _, rest = name.partition(".")
        head = self.aliases.get(head, head)
        return f"{head}.{rest}" if rest else head


def _decorator_calls(node: ast.AST):
    """A bare decorator (``@name``) is a call too."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call):
                yield decorator


def find_import_time_side_effects(path: Path, root: Path = REPO_ROOT) -> list[Finding]:
    relative = path.relative_to(root).as_posix()
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
    module = _Module(tree)
    findings = []
    for node in module.nodes:
        calls = [(node, node.func)] if isinstance(node, ast.Call) else []
        calls += [(decorator, decorator) for decorator in _decorator_calls(node)]
        for anchor, func in calls:
            name = module.resolve(func)
            if name is None:
                continue
            if NETWORK.match(name):
                kind = "network call"
            elif SUBPROCESS.match(name):
                kind = "subprocess"
            elif REMOVAL.match(name) or (isinstance(func, ast.Attribute) and func.attr in REMOVAL_METHODS):
                kind = "file removal"
            elif isinstance(func, ast.Name) and func.id in module.local_functions:
                kind = "call to a function of this file"
            else:
                continue
            findings.append(Finding(relative, anchor.lineno, kind, name))
    return findings


def python_files(root: Path = REPO_ROOT) -> list[Path]:
    return sorted(p for d in SCANNED_DIRS if (root / d).is_dir() for p in (root / d).rglob("*.py"))


def _scan(root: Path = REPO_ROOT):
    allowed_used = set()
    offending = []
    for path in python_files(root):
        for finding in find_import_time_side_effects(path, root):
            key = (finding.path, finding.call)
            if key in ALLOWED:
                allowed_used.add(key)
            else:
                offending.append(finding)
    return offending, allowed_used


def test_no_side_effect_at_import_time():
    offending, _ = _scan()
    assert not offending, (
        "statements that run at import time call the network, a subprocess, a file removal or a function of "
        "their own file; move them into main() behind `if __name__ == \"__main__\":` (or, if legitimate, add "
        "them to ALLOWED with a reason):\n" + "\n".join(map(str, offending))
    )


def test_every_allowed_entry_has_a_reason_and_is_still_needed():
    _, allowed_used = _scan()
    assert all(reason.strip() for reason in ALLOWED.values())
    assert set(ALLOWED) == allowed_used, f"stale entries in ALLOWED: {sorted(set(ALLOWED) - allowed_used)}"


@pytest.mark.parametrize("source, kind", [
    ("def test_list_files():\n    pass\n\ntest_list_files()\n", "call to a function of this file"),
    ("import boto3\ns3 = boto3.client('s3')\n\nif True:\n    s3.list_objects_v2(Bucket='b')\n", "network call"),
    ("from boto3 import client\nclient('logs').start_query()\n", "network call"),
    ("import subprocess\nsubprocess.run(['ls'])\n", "subprocess"),
    ("import os\nos.system('ls')\n", "subprocess"),
    ("import shutil\nshutil.rmtree('x')\n", "file removal"),
    ("from pathlib import Path\nPath('x').unlink()\n", "file removal"),
    ("import os\nfor f in os.listdir('.'):\n    os.unlink(f)\n", "file removal"),
    ("class C:\n    import os\n    os.remove('x')\n", "file removal"),
    ("def f():\n    pass\n\n@f\ndef g():\n    pass\n", "call to a function of this file"),
    ("import os\nif __name__ == '__main__':\n    pass\nelse:\n    os.remove('x')\n", "file removal"),
])
def test_the_check_catches(tmp_path, source, kind):
    (tmp_path / "tests").mkdir()
    module = tmp_path / "tests" / "test_sample.py"
    module.write_text(source, encoding="utf-8")
    findings = find_import_time_side_effects(module, tmp_path)
    assert findings and {f.kind for f in findings} == {kind}, findings


@pytest.mark.parametrize("source", [
    "import boto3\n\ndef main():\n    boto3.client('s3').list_objects_v2(Bucket='b')\n\n"
    "if __name__ == '__main__':\n    main()\n",
    "import os\n\ndef clean(path):\n    os.remove(path)\n",
    "import os\n\nclass C:\n    def run(self):\n        os.system('ls')\n",
    "items = [1, 2]\nitems.remove(1)\n",
    "import pytest\n\n@pytest.fixture\ndef f():\n    pass\n",
])
def test_the_check_leaves_alone(tmp_path, source):
    (tmp_path / "tests").mkdir()
    module = tmp_path / "tests" / "test_sample.py"
    module.write_text(source, encoding="utf-8")
    assert find_import_time_side_effects(module, tmp_path) == []
