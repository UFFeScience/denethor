"""Time and cost limits of an instance (max_running_time and max_financial_cost of the header).

Two rules are available:

sequential
    What was measured: the longest sequential running time among the executions and the highest function
    cost among the configurations. Computed in SQL (sql/limits.sql).

rational
    Limits tied to the two extremes a scheduler can aim at. The scheduling model splits time in whole
    periods of one second, and reading, computing and writing take separate blocks of periods, so each
    component of a duration is rounded up before the sum:

        VM (reads and writes one file at a time)   sum(ceil(read)) + ceil(cpu x slowdown) + sum(ceil(write))
        function (reads and writes in parallel)    ceil(max(read)) + ceil(init + cpu) + ceil(max(write))

    The time limit is the makespan of the plan aimed at cost: every task on its slowest function
    configuration, with no limit of parallel functions. The cost limit is the cost of the plan aimed at
    time: each task pays the cheapest resource among the ones that take it to its shortest duration, which
    is the most expensive resource that no other beats in both duration and cost. Both limits are widened
    by a margin (25% by default).

    The rule covers the instances this generator builds, in which every task can run on a function.
"""
from __future__ import annotations

import math

EPSILON = 1e-9
DEFAULT_MARGIN = 0.25

Option = tuple[float, float]  # duration, cost


def _periods(seconds: float) -> float:
    """Whole periods taken by a component; noise next to an integer does not add a period."""
    return float(math.ceil(seconds - EPSILON)) if seconds > EPSILON else 0.0


def _time(value) -> float:
    return 0.0 if value is None else float(value)


def _options(task, data, vms, configs) -> list[Option]:
    """(duration, cost) of the task on each function configuration and on each VM type."""
    read = [_time(data[d].read_time_avg) for d in task.input_ids]
    write = [_time(data[d].write_time_avg) for d in task.output_ids]

    function_io = _periods(max(read, default=0.0)), _periods(max(write, default=0.0))
    options = [
        (
            function_io[0] + _periods(float(config.task_time_init) + float(config.task_time_cpu)) + function_io[1],
            float(config.task_cost),
        )
        for config in configs
    ]
    vm_read, vm_write = sum(_periods(t) for t in read), sum(_periods(t) for t in write)
    for vm in vms:
        duration = vm_read + _periods(float(task.vm_cpu_time) * float(vm.cpu_slowdown)) + vm_write
        options.append((duration, duration * float(vm.cost_per_second)))
    return options


def _not_dominated(options: list[Option]) -> list[Option]:
    """Leaves out the resources that another one beats: not slower, not dearer, and better in one of the two."""
    return [
        option
        for i, option in enumerate(options)
        if not any(
            j != i and other[0] <= option[0] and other[1] <= option[1] and (other[0] < option[0] or other[1] < option[1])
            for j, other in enumerate(options)
        )
    ]


def _makespan(tasks, duration: dict[str, float]) -> float:
    """End of the last task when each one starts as soon as the tasks that produce its inputs end."""
    producer = {output: task.task_id for task in tasks for output in task.output_ids}
    inputs_from = {task.task_id: {producer[i] for i in task.input_ids if i in producer} for task in tasks}
    finish: dict[str, float] = {}
    pending = [task.task_id for task in tasks]
    while pending:
        ready = [task_id for task_id in pending if inputs_from[task_id] <= finish.keys()]
        if not ready:
            raise ValueError("the tasks do not form an acyclic graph")
        for task_id in ready:
            finish[task_id] = max((finish[p] for p in inputs_from[task_id]), default=0.0) + duration[task_id]
        pending = [task_id for task_id in pending if task_id not in finish]
    return max(finish.values())


def rational(instance, margin: float = DEFAULT_MARGIN) -> tuple[float, float]:
    """(max_running_time, max_financial_cost) of the instance by the rational rule."""
    vm_only = [task.task_id for task in instance.tasks if task.task_type != 1]
    if vm_only:
        raise ValueError(f"the rational rule expects tasks that can run on a function; VM-only: {vm_only[:5]}")

    data = {d.data_id: d for d in instance.data}
    configs: dict[str, list] = {}
    for config in instance.configs:
        configs.setdefault(config.task_id, []).append(config)

    slowest_function, dearest_rational = {}, 0.0
    for task in instance.tasks:
        on_functions = len(configs.get(task.task_id, []))
        options = _options(task, data, instance.vms, configs.get(task.task_id, []))
        slowest_function[task.task_id] = max((duration for duration, _ in options[:on_functions]), default=0.0)
        dearest_rational += max(cost for _, cost in _not_dominated(options))

    return _makespan(instance.tasks, slowest_function) * (1.0 + margin), dearest_rational * (1.0 + margin)
