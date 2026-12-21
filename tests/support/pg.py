"""A scratch PostgreSQL server for the tests that write.

The server lives in a temporary folder, listens only on a Unix socket inside it and is deleted when the test
session ends. Nothing here connects to any other server.
"""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
USER = "denethor_test"
TEMPLATE = "denethor_template"


def find_binaries() -> Path | None:
    """Folder with ``initdb`` and ``pg_ctl``, or ``None`` when PostgreSQL server binaries are not installed."""
    explicit = os.environ.get("DENETHOR_TEST_PG_BIN")
    candidates = [explicit] if explicit else []
    on_path = shutil.which("initdb")
    if on_path:
        candidates.append(str(Path(on_path).parent))
    versioned = glob.glob("/usr/lib/postgresql/*/bin") + glob.glob("/usr/pgsql-*/bin")
    candidates += sorted(versioned, key=lambda p: [int(x) for x in Path(p).parent.name.split("-")[-1].split(".")
                                                   if x.isdigit()], reverse=True)
    for candidate in candidates:
        folder = Path(candidate)
        if (folder / "initdb").is_file() and (folder / "pg_ctl").is_file():
            return folder
    return None


class ScratchServer:
    def __init__(self, binaries: Path):
        self.binaries = binaries
        # The socket path has a small size limit, so the folder is created directly under the system temp dir.
        self.root = Path(tempfile.mkdtemp(prefix="dnt-pg-", dir=os.environ.get("DENETHOR_TEST_TMP") or "/tmp"))
        self.data = self.root / "data"
        self._counter = 0
        self._started = False

    @property
    def socket_dir(self) -> str:
        return str(self.root)

    def dsn(self, database: str) -> str:
        return f"host={self.socket_dir} user={USER} dbname={database}"

    def start(self) -> None:
        env = {**os.environ, "LC_ALL": "C"}
        for name in ("PGHOST", "PGPORT", "PGUSER", "PGDATABASE", "PGOPTIONS", "PGPASSWORD", "PGSERVICE"):
            env.pop(name, None)
        self._run([self.binaries / "initdb", "-D", self.data, "-A", "trust", "-U", USER, "-E", "UTF8", "--no-sync"],
                  env)
        options = (f"-c listen_addresses='' -c unix_socket_directories='{self.socket_dir}' -c fsync=off "
                   f"-c synchronous_commit=off -c full_page_writes=off -c timezone=America/Sao_Paulo")
        self._run([self.binaries / "pg_ctl", "-D", self.data, "-l", self.root / "server.log", "-w", "-o", options,
                   "start"], env)
        self._started = True
        self._create_template()

    def stop(self) -> None:
        if self._started:
            subprocess.run([self.binaries / "pg_ctl", "-D", self.data, "-m", "immediate", "stop"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            self._started = False
        shutil.rmtree(self.root, ignore_errors=True)

    def new_database(self) -> str:
        """Create a database with the provenance schema (empty) and return its DSN."""
        return self._create_database(TEMPLATE)

    def new_empty_database(self) -> str:
        """Create a database without any table (for ``pg_restore``) and return its DSN."""
        return self._create_database("template0")

    def copy_database(self, dsn: str) -> str:
        """Create a copy of the database ``dsn``, to which no session may be connected, and return its DSN."""
        return self._create_database(dict(part.split("=", 1) for part in dsn.split())["dbname"])

    def drop_database(self, dsn: str) -> None:
        name = dict(part.split("=", 1) for part in dsn.split())["dbname"]
        self._admin(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')

    # ---- internals ---------------------------------------------------------------------------------------------
    def _create_database(self, template: str) -> str:
        self._counter += 1
        name = f"dnt_{self._counter:04d}"
        self._admin(f'CREATE DATABASE "{name}" TEMPLATE "{template}"')
        return self.dsn(name)

    def _create_template(self) -> None:
        import psycopg2

        self._admin(f'CREATE DATABASE "{TEMPLATE}"')
        connection = psycopg2.connect(self.dsn(TEMPLATE))
        try:
            with connection.cursor() as cursor:
                for relative in ("database/maintenance/database_creation.sql",
                                 "database/maintenance/database_views.sql",
                                 "database/maintenance/database_procs.sql"):
                    cursor.execute((REPO_ROOT / relative).read_text(encoding="utf-8"))
            connection.commit()
        finally:
            connection.close()

    def _admin(self, statement: str) -> None:
        import psycopg2

        connection = psycopg2.connect(self.dsn("postgres"))
        try:
            connection.autocommit = True
            with connection.cursor() as cursor:
                cursor.execute(statement)
        finally:
            connection.close()

    @staticmethod
    def _run(command: list, env: dict) -> None:
        result = subprocess.run([str(c) for c in command], env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, check=False)
        if result.returncode != 0:
            raise RuntimeError(f"{Path(str(command[0])).name} failed:\n{result.stdout}")
