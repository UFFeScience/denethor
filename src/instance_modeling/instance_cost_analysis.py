"""Cost analysis of scheduling instances: the cheapest all-function and all-VM assignment of each task.

For each task, the cheapest function configuration (task_cost in the time x cost matrix) and the cheapest
VM type, where the cost on a VM is its time of use, transfers included, times cost_per_second
(docs/instance_file_format.md, sections 2 and 4):

    VM cost = (vm_cpu_time x cpu_slowdown + sum of read_time_avg of the inputs
               + sum of write_time_avg of the outputs) x cost_per_second

Times are taken in continuous seconds, without the rounding to whole periods of the scheduling model
(src/denethor/instance_generator/limits.py), and storage is not charged. The totals are sums over the tasks,
not schedules. For the consistency of the files, use src/instance_modeling/validate_instance_file.py.

    python src/instance_modeling/instance_cost_analysis.py                      # the published instances
    python src/instance_modeling/instance_cost_analysis.py path/to/instance.txt [more files or directories]
"""
import argparse
import sys
from pathlib import Path
from typing import Dict, List, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from denethor.instance_generator.instance_io import (  # noqa: E402
    ConfigRow,
    DataRow,
    TaskRow,
    VmRow,
    get_read_time,
    get_write_time,
    load_workflow_instance,
)

REPOSITORY = Path(__file__).resolve().parents[2]
DEFAULT_PATH = REPOSITORY / "resources" / "data" / "instance_files" / "phylotreeminer"


def calculate_best_fx_cost(tasks: List[TaskRow], configs: List[ConfigRow]) -> Tuple[float, Dict[str, ConfigRow]]:
    """Total cost when each task runs on its cheapest function configuration."""
    total_cost = 0.0
    best_configs: Dict[str, ConfigRow] = {}

    for task in tasks:
        task_configs = [c for c in configs if c.task_id == task.task_id and c.activity_id == task.activity_id]
        if not task_configs:
            continue

        min_config = min(task_configs, key=lambda c: c.task_cost)
        best_configs[task.task_id] = min_config
        total_cost += min_config.task_cost

    return total_cost, best_configs


def calculate_best_vm_cost(tasks: List[TaskRow], datas: List[DataRow], vms: List[VmRow]) -> Tuple[float, Dict[str, Tuple[str, float, VmRow]]]:
    """Total cost when each task runs on its cheapest VM type."""
    total_cost = 0.0
    best_vms: Dict[str, Tuple[str, float, VmRow]] = {}

    for task in tasks:
        read_duration = sum(get_read_time(datas, did) for did in task.input_ids)
        write_duration = sum(get_write_time(datas, did) for did in task.output_ids)
        vm_costs: List[Tuple[str, float, VmRow]] = []

        for vm in vms:
            total_duration = task.vm_cpu_time * vm.cpu_slowdown + read_duration + write_duration
            cost = total_duration * vm.cost_per_second
            vm_costs.append((vm.vm_id, cost, vm))

        if not vm_costs:
            continue

        vm_id, min_cost, vm_obj = min(vm_costs, key=lambda x: x[1])
        best_vms[task.task_id] = (vm_id, min_cost, vm_obj)
        total_cost += min_cost

    return total_cost, best_vms


def _instance_files(paths: List[str]) -> List[Path]:
    files: List[Path] = []
    for raw in paths:
        path = Path(raw)
        files.extend(sorted(path.glob("I*.txt")) if path.is_dir() else [path])
    return files


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Prints the cheapest all-function and all-VM assignment of each task of scheduling instances."
    )
    parser.add_argument(
        "paths",
        nargs="*",
        default=[str(DEFAULT_PATH)],
        help="instance files (.txt) or directories with them (I*.txt); default: the published instances, resources/data/instance_files/phylotreeminer/",
    )
    args = parser.parse_args()

    files = _instance_files(args.paths)
    if not files:
        print(f"No instance file found in: {', '.join(args.paths)}")
        return 1

    for file_path in files:
        print("\n" + "*" * 65)
        print(f"Instance: {file_path}")

        header, tasks, datas, vms, configs, _bucket_ranges = load_workflow_instance(str(file_path))
        print(header)

        fx_total_cost, best_fx_configs = calculate_best_fx_cost(tasks, configs)
        print(f"\nCheapest all-function cost: {fx_total_cost:.10f} USD")
        for task_id, conf in best_fx_configs.items():
            print(f"Task {task_id}: conf_id={conf.conf_id}, cost={conf.task_cost:.10f}")

        vm_total_cost, best_vm_choices = calculate_best_vm_cost(tasks, datas, vms)
        print(f"\nCheapest all-VM cost: {vm_total_cost:.10f} USD")
        for task_id, (vm_id, vm_cost, _vm_obj) in best_vm_choices.items():
            print(f"Task {task_id}: vm_id={vm_id}, cost={vm_cost:.10f}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
