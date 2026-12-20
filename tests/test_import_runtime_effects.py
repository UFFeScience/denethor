"""Second barrier to side effects at import time (``test_import_side_effects.py`` reads the code; this test runs it).

Every module of the ``denethor`` package and every entry point ``src/*.py`` is imported again, under the guards of
``conftest.py``, and none may open a database connection, try the network or change the current directory. The one
exception is the session that ``denethor.core.repository`` builds on import (``KNOWN_SESSION``).
"""
import importlib.util, os, socket, sys
from pathlib import Path
from types import SimpleNamespace

import psycopg2
from sqlalchemy.orm import Session

SRC = Path(__file__).resolve().parents[1] / "src"
# repository/__init__.py:15 builds the database session on import, which connects (left for 2.0). The test hands it a
# session without a database and requires that it be the only module to build one.
KNOWN_SESSION = "denethor.core.repository"
GUARDED = [(psycopg2, "connect"), (socket, "getaddrinfo"), (socket, "gethostbyname"), (socket, "gethostbyname_ex"),
           (socket.socket, "connect"), (socket.socket, "connect_ex"), (socket.socket, "sendto"), (os, "chdir")]


def test_importing_the_code_opens_no_connection_and_keeps_the_directory(monkeypatch):
    attempts = []
    for owner, name in GUARDED:
        def refuse(*args, _call=f"{owner.__name__}.{name}", **kwargs):
            attempts.append(_call)
            raise OSError(f"{_call} refused by the test")
        monkeypatch.setattr(owner, name, refuse)
    names = sorted(".".join(p.relative_to(SRC).with_suffix("").parts).removesuffix(".__init__")
                   for p in (SRC / "denethor").rglob("*.py"))
    cwd, saved = os.getcwd(), {n: sys.modules.pop(n) for n in list(sys.modules) if n.split(".")[0] == "denethor"}
    found, sessions = [], []
    known = SimpleNamespace(get_session=lambda: sessions.append(target) or Session())  # a session without a database
    try:
        for target in names + sorted(SRC.glob("*.py")):
            try:
                if isinstance(target, Path):
                    spec = importlib.util.spec_from_file_location(f"_entry_point_{target.stem}", target)
                    spec.loader.exec_module(importlib.util.module_from_spec(spec))
                else:
                    importlib.import_module(target)
                if target == "denethor.core.database.conn":  # see KNOWN_SESSION
                    monkeypatch.setattr(sys.modules[target], "Connection", lambda: known)
            except Exception as error:  # reported with what the import tried
                attempts.append(repr(error))
            if attempts or os.getcwd() != cwd:
                found.append(f"{target}: {attempts} {os.getcwd()}")
                attempts.clear()
    finally:
        for n in [n for n in sys.modules if n.split(".")[0] == "denethor"]:
            del sys.modules[n]
        sys.modules.update(saved)
    assert not found, "importing these modules opened a connection or changed the directory:\n" + "\n".join(found)
    assert sessions == [KNOWN_SESSION], f"modules that built a database session on import: {sessions}"
