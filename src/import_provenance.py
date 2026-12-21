"""Import the provenance of workflow executions from their run metadata files and logs.

Both layouts of run metadata are read (one file per run, as the Monitor writes it, and one file per execution, as
in runs 1 to 3 of the archive): see :mod:`denethor.provenance.run_metadata`. Executions recorded with errors are
imported too, with the error message in ``workflow_execution.info``.

Importing an execution that is already recorded writes nothing: see
:func:`denethor.provenance.provenance_importer.import_provenance_from_aws`.
"""
import os, sys, timeit, json, argparse, traceback
from pathlib import Path
from denethor.utils import utils as du
from denethor.provenance.file_hashes import FileHashError
from denethor.provenance.run_metadata import (  # noqa: F401  (also the API of the tests)
    MetadataError,
    collect_executions,
    import_execution,
    is_run_metadata,
    read_executions,
)

SPEC_FILE = Path(__file__).resolve().parents[1] / "conf" / "workflow_spec.json"


def main(argv=None):

    import_start_time = timeit.default_timer()
    print(">>> Main program started at: ", du.now_str())

    parser = argparse.ArgumentParser(
        description="Import provenance from run metadata files and the logs of their executions. "
                    "What is already recorded is kept: importing the same execution again writes nothing.")
    parser.add_argument("paths", nargs="+", metavar="PATH",
                        help="run metadata file, or folder whose run metadata files are all imported")
    parser.add_argument("--logs-dir", default=None,
                        help="directory with the saved log files (replaces log.path; "
                             "may contain [provider_tag])")
    parser.add_argument("--offline", action="store_true",
                        help="never call AWS: use only saved log files "
                             "(logs-dir defaults to the folder of each metadata file)")
    args = parser.parse_args(argv)

    if args.offline:
        os.environ["DENETHOR_OFFLINE"] = "1"

    try:
        executions = collect_executions(args.paths, args.logs_dir, args.offline, SPEC_FILE)
    except (MetadataError, json.JSONDecodeError) as exc:
        sys.exit(f"error: {exc}")
    print(f">>> {len(executions)} executions in {len(set(e['source'] for e in executions))} metadata files")

    reports = []
    failure = None
    for execution in executions:
        execution_tag = execution["execution_tag"]
        start_ms, end_ms = execution["start_time_ms"], execution["end_time_ms"]

        print(f"\nImporting {execution_tag} from {execution['source']}")
        print(f"\n>>> Workflow {execution_tag} start time is: {start_ms} ms | {du.convert_ms_to_str(start_ms)}")
        print(f">>> Workflow {execution_tag} end time is: {end_ms} ms | {du.convert_ms_to_str(end_ms)}")
        print(f">>> Workflow {execution_tag} duration: {end_ms - start_ms} ms")

        if execution["errors"]:
            print(f">>> Recorded as failed: {'; '.join(execution['errors'])}")

        try:
            report = import_execution(execution)
        except Exception as exc:
            if not isinstance(exc, (FileNotFoundError, FileHashError)):
                traceback.print_exc()
            failure = (execution_tag, exc)
            break
        reports.append(report)

    import_duration = timeit.default_timer() - import_start_time

    print("\n>>> Import report")
    for report in reports:
        print(f"    {report.summary()}")
    new_executions = sum(1 for r in reports if r.execution_created)
    print(f"    executions: {len(reports)} done ({new_executions} new, {len(reports) - new_executions} "
          f"already recorded); activations: {sum(r.total_imported for r in reports)} imported, "
          f"{sum(r.total_present for r in reports)} already recorded")

    for report in reports:
        if report.incomplete:
            print(f"warning: {report.execution_tag}: activations already recorded whose consumed_files_count + "
                  f"produced_files_count differs from their rows of execution_file: {report.incomplete} (recorded "
                  "in part by an earlier release, or with duplicated rows); the import does not complete them. "
                  f"To import the execution again: CALL delete_execution_data('{report.execution_tag}'); then "
                  "run this command again.", file=sys.stderr)

    print("\n>>> Main program finished at: ", du.now_str())
    print(f">>> Total execution time: {int(import_duration // 60)} minutes and {int(import_duration % 60)} seconds")

    if failure:
        tag, exc = failure
        not_started = len(executions) - len(reports) - 1
        print(f"\nerror: execution {tag} failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        if isinstance(exc, FileHashError):
            next_step = "Running the same command again stops at the same point: resolve the hash problem above first."
        else:
            next_step = "Run the same command again to import what is missing."
        print(f"The activations committed before the error are kept and {not_started} later executions were not "
              f"started. {next_step}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
