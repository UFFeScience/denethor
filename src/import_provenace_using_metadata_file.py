"""Import the provenance of workflow executions from their run metadata files and logs.

Two layouts of run metadata are read, with no conversion:

* one file per group of executions (``run_metadata_<date>.json``): ``executions[<tag>]`` with the times,
  ``workflow_runtime_data`` and ``workflow_steps``, and ``provider_info``, ``workflow_info``, ``statistics_info``
  and ``env_properties`` at the top level;
* one file per execution (``wetag_<ms>_<n>_files__<memory>_memory.json``, runs 1 to 3): ``execution_tag``, the
  times, ``workflow_steps``, ``env_properties`` and the input list in ``runtime_data`` or
  ``workflow_runtime_data`` at the top level.

A block that a file does not carry (``provider_info``, ``workflow_info`` or ``statistics_info``; the files of runs 1
and 2 carry none of them) comes from ``conf/workflow_spec.json``.

Importing an execution that is already recorded writes nothing: see
:func:`denethor.provenance.provenance_importer.import_provenance_from_aws`.
"""
import os, sys, timeit, json, argparse, copy, traceback
from pathlib import Path
from denethor.utils import utils as du
from denethor.utils.workflow_spec import load_workflow_spec

SPEC_FILE = Path(__file__).resolve().parents[1] / "conf" / "workflow_spec.json"


class MetadataError(ValueError):
    pass


def is_run_metadata(data) -> bool:
    """True for a run metadata file that describes executions (either layout)."""
    return isinstance(data, dict) and ("executions" in data or bool(data.get("execution_tag")))


def read_executions(path: Path, data: dict, spec_blocks: dict, logs_dir: str = None) -> list:
    """The executions of one run metadata file, each with the arguments of ``import_provenance_from_aws``."""
    blocks = {name: data[name] if name in data else spec_blocks[name]
              for name in ("provider_info", "workflow_info", "statistics_info")}
    if "env_properties" not in data:
        raise MetadataError(f"{path}: no \"env_properties\"")
    env_properties = copy.deepcopy(data["env_properties"])
    if logs_dir:
        env_properties["denethor"]["log.path"] = logs_dir

    if "executions" in data:
        entries = [(tag, entry, entry.get("workflow_runtime_data", entry.get("runtime_data")))
                   for tag, entry in data["executions"].items()]
    else:
        entries = [(data["execution_tag"], data, data.get("runtime_data", data.get("workflow_runtime_data")))]

    executions = []
    for tag, entry, runtime_data in entries:
        missing = [key for key in ("workflow_start_time_ms", "workflow_end_time_ms", "workflow_steps")
                   if key not in entry]
        if missing:
            raise MetadataError(f"{path}: execution {tag} has no {', '.join(missing)}")
        executions.append({
            "execution_tag": tag,
            "start_time_ms": entry["workflow_start_time_ms"],
            "end_time_ms": entry["workflow_end_time_ms"],
            "runtime_data": runtime_data,
            "provider_info": blocks["provider_info"],
            "workflow_info": blocks["workflow_info"],
            "workflow_steps": entry["workflow_steps"],
            "statistics_info": blocks["statistics_info"],
            "env_properties": env_properties,
            "source": str(path),
        })
    return executions


def collect_executions(paths: list, logs_dir: str, offline: bool, spec_file: Path = SPEC_FILE) -> list:
    """Read every metadata file named, or found in the folders named, before anything is imported.

    In a folder, the ``*.json`` files that are not run metadata of executions (logs converted to JSON, summaries
    of a run) are skipped. A file named explicitly must be run metadata.
    """
    workflow_info, _, statistics_info, provider_info = load_workflow_spec(str(spec_file))
    spec_blocks = {"provider_info": provider_info, "workflow_info": workflow_info,
                   "statistics_info": statistics_info}

    executions = []
    for name in paths:
        target = Path(name)
        if target.is_dir():
            files, explicit = sorted(target.glob("*.json")), False
        elif target.is_file():
            files, explicit = [target], True
        else:
            raise MetadataError(f"{name}: no such file or folder")
        skipped = 0
        for path in files:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not is_run_metadata(data):
                if explicit:
                    raise MetadataError(f"{path}: not a run metadata file of executions "
                                        f"(no \"executions\" and no \"execution_tag\")")
                skipped += 1
                continue
            folder_logs = logs_dir or (str(path.resolve().parent) if offline else None)
            executions += read_executions(path, data, spec_blocks, folder_logs)
        if skipped:
            print(f"{name}: skipped {skipped} JSON files that are not run metadata of executions")
    return executions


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
        executions = collect_executions(args.paths, args.logs_dir, args.offline)
    except (MetadataError, json.JSONDecodeError) as exc:
        sys.exit(f"error: {exc}")
    print(f">>> {len(executions)} executions in {len(set(e['source'] for e in executions))} metadata files")

    # Imported here: importing the package opens the database connection.
    from denethor.provenance import provenance_importer as dprov

    reports = []
    failure = None
    for execution in executions:
        execution_tag = execution["execution_tag"]
        start_ms, end_ms = execution["start_time_ms"], execution["end_time_ms"]

        print(f"\nImporting {execution_tag} from {execution['source']}")
        print(f"\n>>> Workflow {execution_tag} start time is: {start_ms} ms | {du.convert_ms_to_str(start_ms)}")
        print(f">>> Workflow {execution_tag} end time is: {end_ms} ms | {du.convert_ms_to_str(end_ms)}")
        print(f">>> Workflow {execution_tag} duration: {end_ms - start_ms} ms")

        try:
            report = dprov.import_provenance_from_aws(
                execution_tag,
                start_ms,
                end_ms,
                execution["runtime_data"],
                execution["provider_info"],
                execution["workflow_info"],
                execution["workflow_steps"],
                execution["statistics_info"],
                execution["env_properties"],
            )
        except Exception as exc:
            if not isinstance(exc, FileNotFoundError):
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

    print("\n>>> Main program finished at: ", du.now_str())
    print(f">>> Total execution time: {int(import_duration // 60)} minutes and {int(import_duration % 60)} seconds")

    if failure:
        tag, exc = failure
        not_started = len(executions) - len(reports) - 1
        print(f"\nerror: execution {tag} failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        print(f"The activations committed before the error are kept and {not_started} later executions were not "
              f"started. Run the same command again to import what is missing.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
