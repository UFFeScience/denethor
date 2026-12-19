"""Instance Generator: builds scheduling instances from the provenance of workflow executions.

An instance describes one workflow input set to a scheduler: the tasks and the files they read and write,
the VM types, the time and cost of each task in each function configuration, and the storage price ranges.
It is built from executions of the same input set, some on functions and at least one on a VM.
"""
from denethor.instance_generator.generator import (
    ExecutionGroup,
    Instance,
    InstanceGenerator,
    InstanceGeneratorError,
    LambdaPricing,
)
from denethor.instance_generator.writer import file_name, render, write

__all__ = [
    "ExecutionGroup",
    "Instance",
    "InstanceGenerator",
    "InstanceGeneratorError",
    "LambdaPricing",
    "file_name",
    "render",
    "write",
]
