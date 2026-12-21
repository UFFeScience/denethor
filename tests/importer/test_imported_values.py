"""The values that the import writes, compared with literals read from the lines of the example logs.

The other tests of the import compare one import with another, so a change of unit, of column or of type that
affects every import alike passes them. These check, in one execution of the Lambda fixture
(``wetag_1745600458735``, run 4, 512 MB), the value of each kind of column against the line it comes from: the
duration of the execution (run metadata), the times of an activation (``REPORT``), its transfers (``FILE_TRANSFER``,
``CONSUMED_FILES_INFO`` and ``PRODUCED_FILES_INFO``) and one custom statistic of each type (integer, float and
string).
"""
import pytest

from import_helpers import FIXTURES, query, run_import

pytestmark = pytest.mark.pg

EXECUTION = "wetag_1745600458735"
TREE = "30fcf388-9f39-4f8b-b600-7e1a1af684c0"        # first activation of tree_constructor (ORTHOMCL1)
CREATOR = "d9278104-1e58-4440-b2dc-268d8bf4ca22"     # first activation of maf_database_creator
AGGREGATOR = "9ec92d51-adc0-42a9-b419-c204fbec8d1b"  # the activation of maf_database_aggregator


@pytest.fixture(scope="module")
def imported(pg_server, repo_root, tmp_path_factory):
    """A database with the Lambda fixture imported once, shared by the tests of this file, which only read it."""
    dsn = pg_server.new_database()
    result = run_import(dsn, FIXTURES / "lambda", repo_root=repo_root, cwd=tmp_path_factory.mktemp("import"))
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr
    yield dsn
    pg_server.drop_database(dsn)


def test_the_duration_of_an_execution_is_its_end_minus_its_start_in_milliseconds(imported):
    # run metadata: "workflow_start_time_ms": 1745600458735, "workflow_end_time_ms": 1745601349871
    assert query(imported, "SELECT duration FROM workflow_execution WHERE execution_tag = %s", (EXECUTION,)) \
        == [(1745601349871 - 1745600458735,)]


def test_an_activation_has_the_times_and_the_memory_of_its_report_line(imported):
    # REPORT RequestId: 30fcf388-...  Duration: 322.68 ms  Billed Duration: 323 ms  Memory Size: 512 MB
    #   Max Memory Used: 112 MB  Init Duration: 825.26 ms
    assert query(imported, """
        SELECT duration, billed_duration, init_duration, memory_size, max_memory_used
        FROM service_execution WHERE request_id = %s""", (TREE,)) == [(322.68, 323, 825.26, 512, 112)]


def test_a_consumed_and_a_produced_transfer_have_the_type_duration_and_size_of_their_lines(imported):
    # FILE_TRANSFER ... TransferType: consumed  FileName: ORTHOMCL1  FileSize: 1662 bytes
    #   TransferDuration: 130.92710899999815 ms
    # FILE_TRANSFER ... TransferType: produced  FileName: tree_ORTHOMCL1.nexus  FileSize: 339 bytes
    #   TransferDuration: 43.21041299999706 ms
    assert query(imported, """
        SELECT ef.transfer_type, f.file_name, ef.transfer_duration, f.file_size
        FROM execution_file ef JOIN file f USING (file_id) JOIN service_execution se USING (se_id)
        WHERE se.request_id = %s ORDER BY ef.transfer_type""", (TREE,)) == [
        ("consumed", "ORTHOMCL1", 130.92710899999815, 1662),
        ("produced", "tree_ORTHOMCL1.nexus", 43.21041299999706, 339),
    ]
    # CONSUMED_FILES_INFO ... FilesCount: 1 files  FilesSize: 1662 bytes  TransferDuration: 130.92710899999815 ms
    # PRODUCED_FILES_INFO ... FilesCount: 1 files  FilesSize: 339 bytes  TransferDuration: 43.21041299999706 ms
    assert query(imported, """
        SELECT consumed_files_count, consumed_files_size, consumed_files_transfer_duration,
               produced_files_count, produced_files_size, produced_files_transfer_duration
        FROM service_execution WHERE request_id = %s""", (TREE,)) \
        == [(1, 1662, 130.92710899999815, 1, 339, 43.21041299999706)]


@pytest.mark.parametrize("request_id, statistic, values", [
    # MAF_DATABASE_AGGREGATOR ... MaxMaf: 8 (type "integer" in conf/workflow_spec.json)
    (AGGREGATOR, "max_maf", (8, None, None)),
    # TREE_CONSTRUCTOR ... Duration: 44.6321130000058 ms (type "float")
    (TREE, "tree_duration", (None, 44.6321130000058, None)),
    # MAF_DATABASE_CREATOR ... InputSubtrees: [...] (type "string")
    (CREATOR, "input_subtrees",
     (None, None, "['tree_ORTHOMCL1_Inner1.nexus', 'tree_ORTHOMCL1_Inner2.nexus', 'tree_ORTHOMCL1_Inner3.nexus']")),
], ids=["integer", "float", "string"])
def test_a_statistic_is_written_in_the_column_of_its_type(imported, request_id, statistic, values):
    assert query(imported, """
        SELECT es.value_integer, es.value_float, es.value_string
        FROM execution_statistics es JOIN statistics s USING (statistics_id) JOIN service_execution se USING (se_id)
        WHERE se.request_id = %s AND s.statistics_name = %s""", (request_id, statistic)) == [values]
