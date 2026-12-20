"""Command line of src/generate_instances.py: --validate without the database, and the arguments."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import generate_instances
from denethor.instance_generator import write

from test_instance_generator import Generator
from test_instance_validation import consistent_database

PUBLISHED = Path(__file__).resolve().parents[2] / "resources" / "data" / "instance_files" / "phylotreeminer"


@pytest.fixture
def no_database(monkeypatch):
    """Any attempt to open a database connection fails the test."""
    def refuse(*args, **kwargs):
        raise AssertionError("the database was touched")

    import psycopg2
    import sqlalchemy

    monkeypatch.setattr(sqlalchemy, "create_engine", refuse)
    monkeypatch.setattr(generate_instances, "create_engine", refuse)
    monkeypatch.setattr(psycopg2, "connect", refuse)
    monkeypatch.setattr(generate_instances, "connect", refuse)


@pytest.fixture
def written(tmp_path):
    generator = Generator(consistent_database())
    (group,) = generator.groups([1, 2, 3])
    return write(generator.generate(group), tmp_path)


def test_validate_a_folder_without_the_database(no_database, capsys):
    assert generate_instances.main(["--validate", str(PUBLISHED)]) == 0
    out = capsys.readouterr().out
    assert "Finished without errors: 0 warning(s) in 38 file(s)." in out


def test_validate_without_paths_takes_the_published_instances(no_database, capsys):
    assert generate_instances.main(["--validate"]) == 0
    assert "in 38 file(s)." in capsys.readouterr().out


def test_validate_a_file_with_errors_exits_with_2(no_database, written, capsys):
    written.write_text(written.read_text(encoding="utf-8").replace("3\t2\t5\t1", "4\t2\t5\t1", 1), encoding="utf-8")
    assert generate_instances.main(["--validate", str(written)]) == 2
    out = capsys.readouterr().out
    assert "V1.1" in out and "Finished with errors" in out


def test_warnings_do_not_fail_the_validation(no_database, written, capsys):
    short = written.rename(written.with_name("I002_T3_C2_D5_VM1.txt"))
    assert generate_instances.main(["--validate", str(short)]) == 0
    assert "WARNING V7.2" in capsys.readouterr().out


def test_validate_with_no_instance_file_exits_with_1(no_database, tmp_path, capsys):
    assert generate_instances.main(["--validate", str(tmp_path)]) == 1
    assert "No instance file found" in capsys.readouterr().out


def test_json_report_to_a_file_and_to_stdout(no_database, written, tmp_path, capsys):
    report = tmp_path / "out" / "report.json"
    assert generate_instances.main(["--validate", str(written), "--output-json", str(report)]) == 0
    assert json.loads(report.read_text())["summary"]["file_count"] == 1
    capsys.readouterr()
    assert generate_instances.main(["--validate", str(written), "--output-json"]) == 0
    out = capsys.readouterr().out
    assert json.loads(out[out.index("{"): out.rindex("}") + 1])["status"] == "ok"
    assert '"total_error_count": 0' in out


def test_the_tolerance_is_given_to_the_rules(no_database, written, capsys):
    text = written.read_text(encoding="utf-8")
    written.write_text(text.replace("\t0.53\t", "\t0.54\t", 1), encoding="utf-8")  # duration != cpu + read + write
    assert generate_instances.main(["--validate", str(written)]) == 2
    assert generate_instances.main(["--validate", str(written), "--sum-tolerance-percent", "0.1"]) == 0


def test_executions_and_paths_together_are_an_argument_error(capsys):
    with pytest.raises(SystemExit) as stop:
        generate_instances.main(["68-72", "124", "--validate", "somewhere"])
    assert stop.value.code == 2
    assert "--validate takes paths only without WE_IDs" in capsys.readouterr().err


def test_neither_executions_nor_validate_is_an_argument_error(capsys):
    with pytest.raises(SystemExit) as stop:
        generate_instances.main([])
    assert stop.value.code == 2
    assert "give WE_IDs, or --validate" in capsys.readouterr().err


def test_output_json_needs_validate(capsys):
    with pytest.raises(SystemExit) as stop:
        generate_instances.main(["68", "--output-json"])
    assert stop.value.code == 2


def test_the_executions_written_are_validated(monkeypatch, tmp_path, capsys):
    """With WE_IDs, --validate checks each file just written (the database is replaced by the rows of the test)."""
    generator = Generator(consistent_database())

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(generate_instances, "connect", lambda dsn: Connection())
    monkeypatch.setattr(generate_instances, "InstanceGenerator", lambda conn, pricing: generator)
    assert generate_instances.main(["1-3", "--validate", "-o", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "I002_T3_C2_D5_VM1__fx1-2__vm3.txt" in out and "Finished without errors" in out

    # a failed execution in the range is left out and reported on stderr
    generator.tables["executions"][1] = generator.tables["executions"][1]._replace(info="FAILED: x: E: boom")
    assert generate_instances.main(["1-3", "-o", str(tmp_path)]) == 0
    assert "left out: we_id 2: FAILED: x: E: boom" in capsys.readouterr().err
    with pytest.raises(SystemExit) as stop:
        generate_instances.main(["2", "-o", str(tmp_path)])
    assert "FAILED: x: E: boom" in str(stop.value.code)
