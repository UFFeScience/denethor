#!/usr/bin/env python3
"""Runs the queries of sql/ against the provenance database and compares each result with the output saved in outputs/.

The database is only read: the session is opened with default_transaction_read_only=on. psql does the work; the
connection follows the libpq variables (PGHOST, PGPORT, PGUSER, PGDATABASE) and, without PGDATABASE, goes to the
`denethor` database.

    python3 validate.py                 # the queries of this folder
    python3 validate.py <folder> ...    # the queries of other folders with the same sql/ and outputs/ layout

Exits with 0 when every query matches its saved output and with 1 when any of them differs.
"""
import csv
import io
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV = dict(os.environ, LC_ALL="C", PGTZ="America/Sao_Paulo")           # instants in the time zone of the saved outputs
ENV.setdefault("PGDATABASE", "denethor")
ENV["PGOPTIONS"] = (ENV.get("PGOPTIONS", "") + " -c default_transaction_read_only=on").strip()
TOLERANCE = 1e-9                                                        # relative difference accepted between numbers


def run(sql_file: Path) -> list[list[str]]:
    """The result of the query: the first row holds the column names."""
    out = subprocess.run(["psql", "-X", "--csv", "-v", "ON_ERROR_STOP=1", "-f", str(sql_file)],
                         capture_output=True, text=True, env=ENV)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip())
    return list(csv.reader(io.StringIO(out.stdout)))


def saved_csv(path: Path) -> list[list[str]]:
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.reader(handle, delimiter=";"))


def saved_text(path: Path) -> list[list[str]]:
    """Table in the aligned format of psql: header, rule, one line per row and "(N rows)"."""
    lines = path.read_text(encoding="utf-8").splitlines()
    rule = next(i for i, line in enumerate(lines) if re.fullmatch(r"-+(\+-+)*", line.strip()))
    rows = [lines[rule - 1]] + [line for line in lines[rule + 1:] if "|" in line]
    return [[cell.strip() for cell in row.split("|")] for row in rows]


def number(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def same(a: str, b: str) -> bool:
    if a == b or {"t": "True", "f": "False"}.get(a, a) == b:
        return True
    x, y = number(a), number(b)
    return x is not None and y is not None and abs(x - y) <= TOLERANCE * max(1.0, abs(x), abs(y))


def same_rows(a: list[list[str]], b: list[list[str]]) -> bool:
    return len(a) == len(b) and all(len(r) == len(s) and all(same(x, y) for x, y in zip(r, s)) for r, s in zip(a, b))


def compare(found: list[list[str]], saved: list[list[str]]) -> str:
    """'' when the result is the saved one; otherwise, what differs."""
    if found[0] != saved[0]:
        return f"different columns: {found[0]} x {saved[0]}"
    if len(found) != len(saved):
        return f"{len(found) - 1} rows in the database and {len(saved) - 1} in the saved output"
    if same_rows(found[1:], saved[1:]):
        return ""
    if same_rows(sorted(found[1:]), sorted(saved[1:])):
        return "same rows in another order (text ordering depends on the collation of the database)"
    for index, (r, s) in enumerate(zip(found[1:], saved[1:]), start=1):
        for column, x, y in zip(found[0], r, s):
            if not same(x, y):
                return f"row {index}, column {column}: {x!r} in the database and {y!r} in the saved output"
    return "different rows"


def main() -> int:
    folders = [Path(arg).resolve() for arg in sys.argv[1:]] or [HERE]
    total = failures = 0
    for folder in folders:
        for sql_file in sorted((folder / "sql").glob("*.sql")):
            name = sql_file.stem
            text, table = folder / "outputs" / f"{name}.txt", folder / "outputs" / f"{name}.csv"
            try:
                saved = saved_text(text) if text.exists() else saved_csv(table)
                found = run(sql_file)
                problem = compare(found, saved)
            except (OSError, RuntimeError, StopIteration) as error:
                found, problem = [[]], f"could not compare: {error}"
            order_only = problem.startswith("same rows")
            total += 1
            failures += bool(problem) and not order_only
            status = "ok" if not problem else "ok*" if order_only else "DIFFERS"
            print(f"{status:8} {name:46} {len(found) - 1:4} rows" + (f"   {problem}" if problem else ""))
    if not total:
        print("no query found")
        return 1
    print(f"the {total} queries match the saved outputs" if not failures else f"{failures} of {total} queries differ")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
