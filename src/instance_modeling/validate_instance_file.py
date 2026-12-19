"""Validates scheduling-instance files against the instance file format (docs/instance_file_format.md).

Every rule reported as an ERROR is a property that the format and the generator
(src/denethor/instance_generator/) guarantee, so an error means the file is damaged or was not written by the
generator. The rules reported as a WARNING (V5.2/V5.3) compare the data section with the time x cost matrix:
they hold for the instances generated from the database, but the format does not require them.

    python src/instance_modeling/validate_instance_file.py                      # the published instances
    python src/instance_modeling/validate_instance_file.py path/to/instance.txt
    python src/instance_modeling/validate_instance_file.py path/to/dir --output-json report.json

Exit code: 0 (no errors; warnings allowed), 1 (no instance file found), 2 (errors found).
"""
import argparse
import json
import math
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from denethor.instance_generator.instance_io import (  # noqa: E402
    DataRow,
    InstanceParser,
    ParsedInstance,
    TaskRow,
)

REPOSITORY = Path(__file__).resolve().parents[2]
DEFAULT_PATH = REPOSITORY / "resources" / "data" / "instance_files" / "phylotreeminer"


@dataclass
class ValidationIssue:
    severity: str
    code: str
    message: str


class CountConsistencyValidator:
    """V1: the counters of the header agree with the rows of each section."""

    def validate(self, instance: ParsedInstance) -> List[ValidationIssue]:
        issues: List[ValidationIssue] = []
        header = instance.header

        counts = [
            ("V1.1", "#tasks", header.num_tasks, "task rows", len(instance.tasks)),
            ("V1.2", "#data", header.num_data, "data rows", len(instance.data)),
            ("V1.3", "#vms", header.num_vms, "VM rows", len(instance.vms)),
            ("V1.4", "#bucket_ranges", header.num_bucket_ranges, "bucket range rows", len(instance.bucket_ranges)),
            ("V1.5", "#config", header.num_configs, "distinct conf_id", len({c.conf_id for c in instance.configs})),
            ("V1.6", "#tasks x #config", header.num_tasks * header.num_configs, "matrix rows", len(instance.configs)),
        ]
        for code, header_name, header_value, rows_name, rows_value in counts:
            if header_value != rows_value:
                issues.append(ValidationIssue("ERROR", code, f"{header_name}={header_value} but {rows_name}={rows_value}"))

        return issues


class ReferentialIntegrityValidator:
    """V2: identifiers are unique and every reference between sections resolves."""

    def validate(self, instance: ParsedInstance) -> List[ValidationIssue]:
        issues: List[ValidationIssue] = []

        data_ids = [d.data_id for d in instance.data]
        task_ids = [t.task_id for t in instance.tasks]
        vm_ids = [v.vm_id for v in instance.vms]

        duplicates = self._find_duplicates(data_ids)
        if duplicates:
            issues.append(ValidationIssue("ERROR", "V2.3", f"duplicate data_id: {duplicates}"))

        duplicates = self._find_duplicates(task_ids)
        if duplicates:
            issues.append(ValidationIssue("ERROR", "V2.4", f"duplicate task_id: {duplicates}"))

        duplicates = self._find_duplicates(vm_ids)
        if duplicates:
            issues.append(ValidationIssue("ERROR", "V2.5", f"duplicate vm_id: {duplicates}"))

        pair_list = [f"{c.task_id}::{c.conf_id}" for c in instance.configs]
        duplicates = self._find_duplicates(pair_list)
        if duplicates:
            issues.append(ValidationIssue("ERROR", "V2.6", f"duplicate (task_id, conf_id): {duplicates}"))

        defined_data = set(data_ids)
        used_data = set()
        for t in instance.tasks:
            used_data.update(t.input_ids)
            used_data.update(t.output_ids)

        missing_data = sorted(used_data - defined_data)
        if missing_data:
            issues.append(ValidationIssue("ERROR", "V2.1", f"data_id used by a task but missing from the data section: {missing_data}"))

        orphan_data = sorted(defined_data - used_data)
        if orphan_data:
            issues.append(ValidationIssue("ERROR", "V2.2", f"data_id that no task reads or writes: {orphan_data}"))

        activity_of = {t.task_id: t.activity_id for t in instance.tasks}
        conf_ids = {c.conf_id for c in instance.configs}
        confs_of_task: Dict[str, Set[int]] = {}
        for c in instance.configs:
            confs_of_task.setdefault(c.task_id, set()).add(c.conf_id)
            if c.task_id not in activity_of:
                issues.append(ValidationIssue("ERROR", "V2.7", f"matrix row for task {c.task_id}, which is not in the task section"))
            elif c.activity_id != activity_of[c.task_id]:
                issues.append(
                    ValidationIssue(
                        "ERROR",
                        "V2.7",
                        f"{c.task_id}/conf={c.conf_id} activity_id={c.activity_id} but the task has activity_id={activity_of[c.task_id]}",
                    )
                )
        for task_id in activity_of:
            missing_confs = sorted(conf_ids - confs_of_task.get(task_id, set()))
            if missing_confs:
                issues.append(ValidationIssue("ERROR", "V2.7", f"task {task_id} has no matrix row for conf_id {missing_confs}"))

        return issues

    @staticmethod
    def _find_duplicates(items: List[str]) -> List[str]:
        seen: Set[str] = set()
        dup: Set[str] = set()
        for item in items:
            if item in seen:
                dup.add(item)
            seen.add(item)
        return sorted(dup)


class StaticDynamicConsistencyValidator:
    """V3: static and dynamic files, as the task section reads and writes them."""

    def validate(self, instance: ParsedInstance) -> List[ValidationIssue]:
        issues: List[ValidationIssue] = []

        output_count: Dict[str, int] = {}
        input_count: Dict[str, int] = {}
        for t in instance.tasks:
            for d in t.output_ids:
                output_count[d] = output_count.get(d, 0) + 1
            for d in t.input_ids:
                input_count[d] = input_count.get(d, 0) + 1

        for d in instance.data:
            produced_times = output_count.get(d.data_id, 0)

            if produced_times == 0:
                if d.is_static != 1:
                    issues.append(ValidationIssue("ERROR", "V3.1", f"{d.data_id} is never written but is_static={d.is_static}"))
                if d.write_time_avg is not None:
                    issues.append(ValidationIssue("ERROR", "V3.1", f"{d.data_id} is static but write_time_avg={d.write_time_avg} (expected None)"))
                if d.n_source_devices < 1:
                    issues.append(ValidationIssue("ERROR", "V3.1", f"{d.data_id} is static but n_source_devices={d.n_source_devices} (expected >= 1)"))
            else:
                if d.is_static != 0:
                    issues.append(ValidationIssue("ERROR", "V3.2", f"{d.data_id} is written by a task but is_static={d.is_static}"))
                if d.write_time_avg is None:
                    issues.append(ValidationIssue("ERROR", "V3.2", f"{d.data_id} is written by a task but write_time_avg=None"))
                if d.n_source_devices != 0:
                    issues.append(ValidationIssue("ERROR", "V3.2", f"{d.data_id} is dynamic but n_source_devices={d.n_source_devices} (expected 0)"))

            if produced_times > 1:
                issues.append(ValidationIssue("ERROR", "V3.3", f"{d.data_id} is written by {produced_times} tasks"))

            read = input_count.get(d.data_id, 0) > 0
            if read and d.read_time_avg is None:
                issues.append(ValidationIssue("ERROR", "V3.5", f"{d.data_id} is read by a task but read_time_avg=None"))
            if not read and d.read_time_avg is not None:
                issues.append(ValidationIssue("ERROR", "V3.5", f"{d.data_id} is read by no task but read_time_avg={d.read_time_avg} (expected None)"))

        return issues


class NumericDomainValidator:
    """V4 and V5.4: value domains. Measured times and sizes may be zero, never negative; prices and capacities are positive."""

    def validate(self, instance: ParsedInstance) -> List[ValidationIssue]:
        issues: List[ValidationIssue] = []

        for t in instance.tasks:
            if t.task_type not in {0, 1}:
                issues.append(ValidationIssue("ERROR", "V4.1", f"{t.task_id} task_type={t.task_type} (expected 0 or 1)"))
            if t.vm_cpu_time < 0:
                issues.append(ValidationIssue("ERROR", "V4.2", f"{t.task_id} vm_cpu_time={t.vm_cpu_time} is negative"))
            if t.n_input != len(t.input_ids):
                issues.append(ValidationIssue("ERROR", "V4.4", f"{t.task_id} n_input={t.n_input} but the list has {len(t.input_ids)}"))
            if t.n_output != len(t.output_ids):
                issues.append(ValidationIssue("ERROR", "V4.4", f"{t.task_id} n_output={t.n_output} but the list has {len(t.output_ids)}"))

        for d in instance.data:
            if d.data_size_bytes < 0:
                issues.append(ValidationIssue("ERROR", "V4.5", f"{d.data_id} data_size={d.data_size_bytes} is negative"))
            for name in ("read_time_avg", "write_time_avg"):
                value = getattr(d, name)
                if value is not None and value < 0:
                    issues.append(ValidationIssue("ERROR", "V4.6", f"{d.data_id} {name}={value} is negative"))
            if d.is_static not in {0, 1}:
                issues.append(ValidationIssue("ERROR", "V4.7", f"{d.data_id} is_static={d.is_static} (expected 0 or 1)"))

        for v in instance.vms:
            if v.cpu_slowdown <= 0:
                issues.append(ValidationIssue("ERROR", "V4.8", f"vm_id={v.vm_id} cpu_slowdown={v.cpu_slowdown} must be > 0"))
            for name in ("cost_per_second", "storage_bytes", "bandwidth_mbps"):
                if getattr(v, name) <= 0:
                    issues.append(ValidationIssue("ERROR", "V4.9", f"vm_id={v.vm_id} {name}={getattr(v, name)} must be > 0"))

        for c in instance.configs:
            for name in ("task_cost", "task_time_duration", "task_time_init", "task_time_cpu", "task_time_read", "task_time_write"):
                if getattr(c, name) < 0:
                    issues.append(ValidationIssue("ERROR", "V4.10", f"{c.task_id}/conf={c.conf_id} {name}={getattr(c, name)} is negative"))
            if c.task_count <= 0:
                issues.append(ValidationIssue("ERROR", "V5.4", f"{c.task_id}/conf={c.conf_id} task_count={c.task_count} must be > 0"))

        return issues


class MatrixTimeCoherenceValidator:
    """V5.1 to V5.3: the times of the time x cost matrix.

    V5.1 (error)   each row: task_time_duration = task_time_cpu + task_time_read + task_time_write.
                   task_time_init is not part of the duration. Holds by construction (sql/time_cost.sql).
    V5.2 (warning) each task: the mean of task_time_read over its rows, weighted by task_count, equals the
                   sum of read_time_avg of its input files.
    V5.3 (warning) the same for task_time_write and write_time_avg of its output files.

    The data section averages each file over every configuration and every task that reads it
    (sql/data.sql), while the matrix has one row per configuration (sql/time_cost.sql); so the comparison is
    made per task, over all its rows, never per configuration. V5.2 and V5.3 hold when an activation's read
    (write) time is the sum of the transfer times of its files and the tasks that read the same file take,
    on average over the configurations, the same time to read it. The published instances satisfy both, but
    the format does not require them, hence warnings.
    """

    DEFAULT_SUM_TOLERANCE_PERCENT = 1e-6

    def validate(self, instance: ParsedInstance, sum_tolerance_percent: Optional[float] = None) -> List[ValidationIssue]:
        issues: List[ValidationIssue] = []
        tolerance = self.DEFAULT_SUM_TOLERANCE_PERCENT if sum_tolerance_percent is None else sum_tolerance_percent

        data_by_id: Dict[str, DataRow] = {d.data_id: d for d in instance.data}
        task_by_id: Dict[str, TaskRow] = {t.task_id: t for t in instance.tasks}

        rows_of_task: Dict[str, list] = {}
        for c in instance.configs:
            rows_of_task.setdefault(c.task_id, []).append(c)
            parts_sum = c.task_time_cpu + c.task_time_read + c.task_time_write
            if not self._within_tolerance(c.task_time_duration, parts_sum, tolerance):
                issues.append(
                    ValidationIssue(
                        "ERROR",
                        "V5.1",
                        (
                            f"{c.task_id}/conf={c.conf_id} task_time_duration={c.task_time_duration:.10f} "
                            f"differs from cpu + read + write={parts_sum:.10f} (tolerance {tolerance:.4%})"
                        ),
                    )
                )

        for task_id, rows in rows_of_task.items():
            task = task_by_id.get(task_id)
            count = sum(c.task_count for c in rows)
            if not task or count <= 0:
                continue  # reported by V2.7 / V5.4

            mean_read = sum(c.task_time_read * c.task_count for c in rows) / count
            mean_write = sum(c.task_time_write * c.task_count for c in rows) / count
            expected_read = sum(self._time(data_by_id, did, "read_time_avg") for did in task.input_ids)
            expected_write = sum(self._time(data_by_id, did, "write_time_avg") for did in task.output_ids)

            for code, name, actual, field, expected in (
                ("V5.2", "task_time_read", mean_read, "read_time_avg of the inputs", expected_read),
                ("V5.3", "task_time_write", mean_write, "write_time_avg of the outputs", expected_write),
            ):
                if not self._within_tolerance(actual, expected, tolerance):
                    issues.append(
                        ValidationIssue(
                            "WARNING",
                            code,
                            (
                                f"task {task_id}: mean {name} over the configurations={actual:.10f} "
                                f"differs from the sum of {field}={expected:.10f} (tolerance {tolerance:.4%})"
                            ),
                        )
                    )

        return issues

    @staticmethod
    def _time(data_by_id: Dict[str, DataRow], data_id: str, name: str) -> float:
        row = data_by_id.get(data_id)
        value = getattr(row, name) if row else None
        return 0.0 if value is None else value

    @staticmethod
    def _within_tolerance(actual: float, expected: float, tolerance_percent: float) -> bool:
        if math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-9):
            return True

        base = abs(expected)
        # When the expected value is about zero, compare with a small absolute tolerance.
        if base < 1e-9:
            return abs(actual - expected) <= 1e-6

        allowed = base * tolerance_percent
        return abs(actual - expected) <= allowed


class BucketRangeValidator:
    """V6: the storage price ranges form a tiered price table that starts at 0 bytes."""

    def validate(self, instance: ParsedInstance) -> List[ValidationIssue]:
        issues: List[ValidationIssue] = []
        buckets = instance.bucket_ranges

        if not buckets:
            issues.append(ValidationIssue("ERROR", "V6.0", "no bucket range found"))
            return issues

        if buckets[0].size1_bytes != 0:
            issues.append(ValidationIssue("ERROR", "V6.1", f"the first bucket range starts at {buckets[0].size1_bytes} bytes (expected 0)"))

        for idx, b in enumerate(buckets):
            if b.size2_bytes <= b.size1_bytes:
                issues.append(ValidationIssue("ERROR", "V6.3", f"bucket range {b.bucket_range_id} has size2_bytes <= size1_bytes"))
            if b.cost_per_byte <= 0:
                issues.append(ValidationIssue("ERROR", "V6.4", f"bucket range {b.bucket_range_id} has cost_per_byte <= 0"))
            if idx > 0 and buckets[idx - 1].size2_bytes != b.size1_bytes:
                issues.append(
                    ValidationIssue(
                        "ERROR",
                        "V6.2",
                        f"bucket ranges {buckets[idx - 1].bucket_range_id} and {b.bucket_range_id} are not contiguous",
                    )
                )

        return issues


class FileNameConsistencyValidator:
    """V7.1: the counts in the file name (_T<n>_C<n>_D<n>_VM<n>) agree with the header."""

    FILENAME_PATTERN = re.compile(r"_T(?P<tasks>\d+)_C(?P<configs>\d+)_D(?P<data>\d+)(?:_VM(?P<vms>\d+))?(?=[_.])")

    def validate(self, instance: ParsedInstance) -> List[ValidationIssue]:
        issues: List[ValidationIssue] = []
        m = self.FILENAME_PATTERN.search(instance.file_path.name)
        if not m:
            return issues

        header = instance.header
        checks = [("T", "tasks", "#tasks", header.num_tasks), ("C", "configs", "#config", header.num_configs),
                  ("D", "data", "#data", header.num_data), ("VM", "vms", "#vms", header.num_vms)]
        for letter, group, header_name, header_value in checks:
            if m.group(group) is not None and int(m.group(group)) != header_value:
                issues.append(
                    ValidationIssue("ERROR", "V7.1", f"file name has {letter}{m.group(group)} but the header has {header_name}={header_value}")
                )

        return issues


class InstanceValidator:
    def __init__(self) -> None:
        self.count_validator = CountConsistencyValidator()
        self.ref_integrity_validator = ReferentialIntegrityValidator()
        self.static_dynamic_validator = StaticDynamicConsistencyValidator()
        self.numeric_domain_validator = NumericDomainValidator()
        self.matrix_time_validator = MatrixTimeCoherenceValidator()
        self.bucket_validator = BucketRangeValidator()
        self.filename_validator = FileNameConsistencyValidator()

    def validate(self, instance: ParsedInstance, sum_tolerance_percent: Optional[float] = None) -> List[ValidationIssue]:
        issues: List[ValidationIssue] = []
        issues.extend(self.count_validator.validate(instance))
        issues.extend(self.ref_integrity_validator.validate(instance))
        issues.extend(self.static_dynamic_validator.validate(instance))
        issues.extend(self.numeric_domain_validator.validate(instance))
        issues.extend(self.matrix_time_validator.validate(instance, sum_tolerance_percent=sum_tolerance_percent))
        issues.extend(self.bucket_validator.validate(instance))
        issues.extend(self.filename_validator.validate(instance))
        return issues


def _collect_files(path: Path) -> List[Path]:
    if path.is_file():
        return [path]

    candidates = sorted(path.glob("*.txt"))
    return [p for p in candidates if _looks_like_instance_file(p)]


def _looks_like_instance_file(path: Path) -> bool:
    try:
        with path.open("r", encoding="utf-8") as f:
            first_non_empty = next((line.strip() for line in f if line.strip()), "")
        return first_non_empty.startswith("#<#tasks>")
    except (OSError, UnicodeDecodeError):
        return False


def _print_issues(file_path: Path, issues: List[ValidationIssue]) -> int:
    errors = [i for i in issues if i.severity == "ERROR"]
    warnings = [i for i in issues if i.severity == "WARNING"]

    print(f"\n[{file_path}]")
    if not issues:
        print("OK - no inconsistencies")
        return 0

    for i in issues:
        print(f"{i.severity:<7} {i.code:<5} {i.message}")

    print(f"Summary: {len(errors)} error(s), {len(warnings)} warning(s)")
    return len(errors)


def _build_file_result(file_path: Path, issues: List[ValidationIssue], parse_error: Optional[str] = None) -> Dict[str, Any]:
    if parse_error is not None:
        return {
            "file": str(file_path),
            "status": "parse_error",
            "error_count": 1,
            "warning_count": 0,
            "issues": [
                {
                    "severity": "ERROR",
                    "code": "PARSE",
                    "message": parse_error,
                }
            ],
        }

    errors = [i for i in issues if i.severity == "ERROR"]
    warnings = [i for i in issues if i.severity == "WARNING"]
    return {
        "file": str(file_path),
        "status": "invalid" if errors else ("warning" if warnings else "ok"),
        "error_count": len(errors),
        "warning_count": len(warnings),
        "issues": [asdict(i) for i in issues],
    }


def _write_json_output(json_target: str, payload: Dict[str, Any]) -> None:
    content = json.dumps(payload, indent=2, ensure_ascii=True)
    if json_target == "-":
        print(content)
        return

    out_path = Path(json_target)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(content + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validates Denethor scheduling-instance files (format: docs/instance_file_format.md).",
        epilog="Exit code: 0 = no errors (warnings allowed), 1 = no instance file found, 2 = errors found.",
    )
    parser.add_argument(
        "path",
        nargs="?",
        default=str(DEFAULT_PATH),
        help="instance file (.txt) or directory with instance files (default: the published instances, resources/data/instance_files/phylotreeminer/)",
    )
    parser.add_argument(
        "--sum-tolerance-percent",
        type=float,
        default=MatrixTimeCoherenceValidator.DEFAULT_SUM_TOLERANCE_PERCENT,
        help="relative tolerance of the time sums of rules V5.1 to V5.3, as a fraction (0.10 = 10%%; default: %(default)s)",
    )
    parser.add_argument(
        "--output-json",
        nargs="?",
        const="-",
        default=None,
        help="also writes a JSON report: to stdout when given without a value, or to the file given",
    )

    args = parser.parse_args()
    target = Path(args.path)
    files = _collect_files(target)
    if not files:
        print(f"No instance file found in: {target}")
        return 1

    validator = InstanceValidator()

    total_errors = 0
    file_results: List[Dict[str, Any]] = []
    for file_path in files:
        try:
            parsed = InstanceParser.parse_file(file_path)
            issues = validator.validate(parsed, sum_tolerance_percent=args.sum_tolerance_percent)
            file_results.append(_build_file_result(file_path, issues))
            total_errors += _print_issues(file_path, issues)
        except Exception as exc:
            total_errors += 1
            file_results.append(_build_file_result(file_path, [], parse_error=f"Could not read the file: {exc}"))
            print(f"\n[{file_path}]\nERROR   PARSE Could not read the file: {exc}")

    if args.output_json is not None:
        payload = {
            "path": str(target),
            "sum_tolerance_percent": args.sum_tolerance_percent,
            "files": file_results,
            "summary": {
                "file_count": len(file_results),
                "invalid_file_count": sum(1 for x in file_results if x["error_count"] > 0),
                "total_error_count": sum(int(x["error_count"]) for x in file_results),
                "total_warning_count": sum(int(x["warning_count"]) for x in file_results),
            },
            "status": "ok" if total_errors == 0 else "invalid",
        }
        _write_json_output(args.output_json, payload)

    total_warnings = sum(int(x["warning_count"]) for x in file_results)
    if total_errors > 0:
        print(f"\nFinished with errors: {total_errors} error(s), {total_warnings} warning(s) in {len(files)} file(s).")
        return 2

    print(f"\nFinished without errors: {total_warnings} warning(s) in {len(files)} file(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
