"""Reads conf/workflow_spec.json, the single file with the capture metadata of a workflow.

The file has four sections:

* ``workflow``: name and description of the workflow;
* ``activities``: the activities to monitor, in execution order, each with its provider, memory size, invocation
  strategy, input and output parameters (``data_params``) and, in ``statistics``, the domain statistics that the
  activity writes to its log;
* ``statistics``: the provider metrics to capture from the ``REPORT`` log line;
* ``providers``: the providers and the resource configurations under which the functions are deployed.

A statistic maps the key of a log line (``log_key``) to the attribute that stores its value (``attribute``) and
to the type of the value (``type``: ``string``, ``integer`` or ``float``).

The executor, the importer and the run metadata files archived with the logs use four separate structures (the
workflow steps, the statistics by log record, the workflow description and the provider configurations).
``load_workflow_spec`` returns the specification in those structures, so the run metadata files written from it
keep the layout of the archived ones.
"""
import json

REQUEST_ID = {"searchKey": "RequestId", "fieldName": "request_id", "dataType": "string"}

# Log records written by the instrumentation library and by the provider. They are the same for every workflow,
# so they are not part of the specification. The fields of REPORT come from the "statistics" section.
PROTOCOL_STATISTICS = {
    "START": [
        {**REQUEST_ID, "separator": " "},
        {"searchKey": "Version", "fieldName": "version", "dataType": "string"},
    ],
    "END": [REQUEST_ID],
    "REPORT": [],
    "FILE_TRANSFER": [
        REQUEST_ID,
        {"searchKey": "FileName", "fieldName": "file_name", "dataType": "string"},
        {"searchKey": "Bucket", "fieldName": "file_bucket", "dataType": "string"},
        {"searchKey": "FilePath", "fieldName": "file_path", "dataType": "string"},
        {"searchKey": "FileSize", "fieldName": "file_size", "dataType": "integer"},
        {"searchKey": "TransferType", "fieldName": "transfer_type", "dataType": "string"},
        {"searchKey": "TransferDuration", "fieldName": "transfer_duration", "dataType": "float"},
    ],
    "CONSUMED_FILES_INFO": [
        REQUEST_ID,
        {"searchKey": "FilesCount", "fieldName": "consumed_files_count", "dataType": "integer"},
        {"searchKey": "FilesSize", "fieldName": "consumed_files_size", "dataType": "integer"},
        {"searchKey": "TransferDuration", "fieldName": "consumed_files_transfer_duration", "dataType": "float"},
    ],
    "PRODUCED_FILES_INFO": [
        REQUEST_ID,
        {"searchKey": "FilesCount", "fieldName": "produced_files_count", "dataType": "integer"},
        {"searchKey": "FilesSize", "fieldName": "produced_files_size", "dataType": "integer"},
        {"searchKey": "TransferDuration", "fieldName": "produced_files_transfer_duration", "dataType": "float"},
    ],
}

DEFAULT_SEPARATOR = "\t"
STATISTIC_TYPES = ("string", "integer", "float")


def load_workflow_spec(file_path: str) -> tuple[dict, list, dict, list]:
    """Read the specification and return (workflow_info, workflow_steps, statistics_info, provider_info)."""
    with open(file_path, "r", encoding="utf-8") as f:
        spec = json.load(f)

    activities = spec.get("activities") if isinstance(spec, dict) else None
    if not isinstance(activities, list) or not activities:
        raise ValueError(f"{file_path}: expected an object with a non-empty \"activities\" list")

    workflow = spec.get("workflow", {})
    workflow_info = {
        "workflow_name": workflow.get("name"),
        "workflow_description": workflow.get("description"),
        "activities": [
            {"activity_name": a["activity"], "activity_description": a.get("description", "")}
            for a in activities
        ],
    }

    workflow_steps = [
        {
            "activity": a["activity"],
            "provider": a["provider"],
            "memory": a["memory"],
            "strategy": a["strategy"],
            "data_params": dict(a["data_params"]),
            "active": a.get("active", True),
        }
        for a in activities
    ]

    default_statistics = {marker: [dict(field) for field in fields] for marker, fields in PROTOCOL_STATISTICS.items()}
    default_statistics["REPORT"] = [dict(REQUEST_ID)] + [
        _statistic(s, f"{file_path}: statistics") for s in spec.get("statistics", [])
    ]
    # The log record with the domain statistics of an activity is tagged with the activity name in upper case
    custom_statistics = {
        a["activity"].upper(): [dict(REQUEST_ID)]
        + [_statistic(s, f"{file_path}: activity {a['activity']}", described=True) for s in a["statistics"]]
        for a in activities
        if a.get("statistics")
    }
    statistics_info = {
        "default_separator": spec.get("default_separator", DEFAULT_SEPARATOR),
        "default_statistics": default_statistics,
        "custom_statistics": custom_statistics,
    }

    provider_info = spec.get("providers", [])

    return workflow_info, workflow_steps, statistics_info, provider_info


def _statistic(statistic: dict, where: str, described: bool = False) -> dict:
    """A statistic of the specification in the structure that the log parser reads.

    Domain statistics are registered in the database with a description, so they always carry one.
    """
    for key in ("log_key", "attribute", "type"):
        if key not in statistic:
            raise ValueError(f"{where}: statistic {statistic} has no \"{key}\"")
    if statistic["type"] not in STATISTIC_TYPES:
        raise ValueError(f"{where}: type of {statistic['log_key']} must be one of {', '.join(STATISTIC_TYPES)}")

    field = {"searchKey": statistic["log_key"], "fieldName": statistic["attribute"], "dataType": statistic["type"]}
    if "separator" in statistic:
        field["separator"] = statistic["separator"]
    if described or "description" in statistic:
        field["description"] = statistic.get("description", "")
    return field
