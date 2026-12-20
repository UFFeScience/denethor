"""Run metadata files: the executions they describe, as the arguments of the provenance import.

Two layouts are read, with no conversion:

* one file per run (``run_metadata_<date>.json``, written by the Monitor): ``executions[<tag>]`` with the times,
  ``workflow_runtime_data``, ``workflow_steps`` and ``errors``, and ``provider_info``, ``workflow_info``,
  ``statistics_info`` and ``env_properties`` at the top level;
* one file per execution (``wetag_<ms>_<n>_files__<memory>_memory.json``, runs 1 to 3 of the archive):
  ``execution_tag``, the times, ``workflow_steps``, ``env_properties`` and the input list in ``runtime_data`` or
  ``workflow_runtime_data`` at the top level.

A block that a file does not carry (``provider_info``, ``workflow_info`` or ``statistics_info``; the files of runs 1
and 2 carry none of them) comes from ``conf/workflow_spec.json``. An execution recorded with errors is imported as
well, with its error message (see :func:`denethor.provenance.provenance_importer.import_provenance_from_aws`).

Reading a file needs no database; :func:`import_execution` loads the importer, which opens the connection.
"""
import copy
import json
from pathlib import Path

from denethor.utils.workflow_spec import load_workflow_spec

SPEC_FILE = Path(__file__).resolve().parents[3] / "conf" / "workflow_spec.json"

IMPORT_ARGUMENTS = (
    "execution_tag", "start_time_ms", "end_time_ms", "runtime_data", "provider_info", "workflow_info",
    "workflow_steps", "statistics_info", "env_properties", "errors", "failed_activity",
)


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
            "errors": [str(error) for error in entry.get("errors") or []],
            "failed_activity": entry.get("failed_activity"),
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


def import_execution(execution: dict):
    """Import one execution of :func:`read_executions`; returns the ``ImportReport``."""
    # Imported here: importing the importer opens the database connection.
    from denethor.provenance import provenance_importer as dprov

    return dprov.import_provenance_from_aws(**{name: execution[name] for name in IMPORT_ARGUMENTS})


def import_recorded_execution(path: str, document: dict, execution_tag: str):
    """Import the execution ``execution_tag`` of a run metadata document (the Monitor's ``--import``)."""
    (execution,) = [e for e in read_executions(Path(path), document, {}) if e["execution_tag"] == execution_tag]
    return import_execution(execution)
