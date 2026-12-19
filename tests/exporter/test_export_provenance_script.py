"""``src/export_provenance.py`` as the user runs it, over the hand-made database of ``support.seed``.

The script runs in a subprocess with ``--dsn`` (the scratch database) and the database variables removed from the
environment, so it never falls back to the connection of the ``.env`` file.
"""
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import pytest
from prov.model import ProvDocument

from support import seed

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def run(url, repo_root, tmp_path):
    script = repo_root / "src" / "export_provenance.py"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DENETHOR_DB_", "PG"))}

    def _run(*arguments, dsn=True):
        command = [sys.executable, "-B", str(script), *(["--dsn", url] if dsn else []), *map(str, arguments)]
        return subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)

    return _run


def _lines(text):
    return [line.strip() for line in text.splitlines() if line.strip()]


def test_file_lens_writes_the_expected_prov_n(seeded, run):
    result = run("--file", "ORTHOMCL1", "--execution", seeded.complete)
    assert result.returncode == 0, result.stderr
    assert _lines(result.stdout) == _lines((FIXTURES / "ORTHOMCL1.provn").read_text("utf-8"))


def test_file_alone_takes_the_latest_execution_that_used_it(seeded, run):
    result = run("--file", "ORTHOMCL1")
    assert result.returncode == 0, result.stderr
    assert seeded.running in result.stderr               # we_id 3 is the most recent one
    assert result.stdout.startswith("document")


def test_activation_lens_to_a_file(seeded, run, tmp_path):
    result = run("--activation", seeded.se_ids[(1, "maf0")], "--format", "json", "-o", "out.json")
    assert result.returncode == 0, result.stderr
    document = ProvDocument.deserialize(content=(tmp_path / "out.json").read_text("utf-8"), format="json")
    assert len(json.loads((tmp_path / "out.json").read_text("utf-8"))["used"]) == 3
    assert len(list(document.get_records())) == 4 + 1 + 1 + 3 + 1 + 3 + 1


def test_detailed_writes_one_activity_per_activation(seeded, run):
    summary = run("--execution", 1, "--format", "json")
    detailed = run("--execution", 1, "--format", "json", "--detailed")
    assert summary.returncode == 0 and detailed.returncode == 0, summary.stderr + detailed.stderr
    activities = [len(json.loads(result.stdout)["activity"]) for result in (summary, detailed)]
    assert activities[0] < activities[1]


@pytest.mark.parametrize("fmt", ["xml", "dot", "svg"])
def test_execution_lens_in_each_format(seeded, run, fmt):
    result = run("--execution", 1, "--format", fmt)
    assert result.returncode == 0, result.stderr
    if fmt == "dot":
        assert result.stdout.startswith("digraph prov {")
    else:
        ElementTree.fromstring(result.stdout)


@pytest.mark.parametrize("arguments", [
    (), ("--file", "ORTHOMCL1", "--activation", 1), ("--execution", 1, "--activation", 1),
    ("--execution", 1, "--format", "png"), ("--execution", 1, "--profile", "detailed"),
    ("--file", "ORTHOMCL1", "--execution", 1, "--levels", 0), ("--file", "ORTHOMCL1", "--direction", "up"),
    ("--file", "ORTHOMCL1", "--scope", "all")])
def test_bad_arguments_are_refused_by_the_parser(seeded, run, arguments):
    assert run(*arguments).returncode == 2


@pytest.mark.parametrize("arguments, message", [
    (("--execution", 1, "--file", "nothing"), "is not used in execution"),
    (("--execution", "wetag_0"), "not found"), (("--activation", 10 ** 6), "not found"),
    (("--file", "nothing"), "is not used in any execution")])
def test_unknown_references_end_with_a_message(seeded, run, arguments, message):
    result = run(*arguments)
    assert result.returncode == 1 and message in result.stderr


def test_notes_of_the_lens_go_to_stderr_and_leave_the_document_unchanged(seeded, run):
    # the final output does not belong to a single input: the main scope falls back to the full one
    fallback = run("--file", seed.FINAL, "--execution", seeded.complete, "--direction", "backward")
    full = run("--file", seed.FINAL, "--execution", seeded.complete, "--direction", "backward", "--scope", "full")
    assert fallback.returncode == 0 and full.returncode == 0, fallback.stderr + full.stderr
    assert fallback.stdout == full.stdout
    assert fallback.stderr.splitlines() == [
        "note: The file does not belong to a single input; showing every activation of the path."]
    assert full.stderr == ""


def test_omitted_derivations_are_reported_on_stderr(seeded, url, monkeypatch, capsys):
    import importlib.util

    from denethor.exporter import provdoc

    spec = importlib.util.spec_from_file_location(
        "export_provenance_script", Path(__file__).resolve().parents[2] / "src" / "export_provenance.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    def export(*arguments):
        monkeypatch.setattr(sys, "argv", ["export_provenance.py", "--dsn", url, "--execution", "1", *arguments])
        script.main()
        return capsys.readouterr()

    without = export()
    monkeypatch.setattr(provdoc, "MAX_DERIVATIONS", 0)
    omitted = export("--derivations")
    assert "wasDerivedFrom" not in omitted.out and omitted.out == without.out
    assert without.err == ""
    assert len(omitted.err.splitlines()) == 1 and omitted.err.startswith("note: wasDerivedFrom omitted: there would be ")
