"""Command line of the run entry points (``src/run_on_aws_lambda.py``, ``src/run_on_aws_ec2.py``,
``src/run_locally.py``): one implementation, the provider fixed by the entry point.

A run goes through four stages:

1. the input selection of the example workflow (:mod:`denethor.executor.input_selection`): ``--inputs``,
   ``--inputs-from`` and ``--seed`` give the input sets, lists of file names; from here on they are taken as
   they are;
2. ``build_execution_plan`` (:mod:`denethor.executor.execution_plan`): the executions, each input set once per
   memory size; with ``--dry-run`` the plan is printed and nothing else happens (no provider, no database, no
   file);
3. ``ExecutionMonitor`` (:mod:`denethor.monitor.execution_monitor`): the run metadata file, written at the start
   and after each execution, with the input selection in its run details;
4. ``run_execution_plan`` (:mod:`denethor.executor.plan_runner`): the executions, one after the other.

Nothing here touches the database unless ``--import`` is given.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from denethor import constants as const
from denethor.executor.execution_plan import (
    DEFAULT_MEMORIES,
    PlanError,
    available_inputs,
    build_execution_plan,
    format_plan,
)
from denethor.executor.input_selection import DEFAULT_INPUTS, SelectionError, inputs_of_run, select_inputs
from denethor.utils import utils as du
from denethor.utils.workflow_spec import load_workflow_spec

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SPEC = "conf/workflow_spec.json"
DEFAULT_ENV = "conf/env.properties"

DESCRIPTIONS = {
    const.AWS_LAMBDA: "Run the example workflow on AWS Lambda: each activity invokes its function, once for each "
                      "input set and memory size.",
    const.AWS_EC2: "Run the example workflow on this machine as the AWS EC2 provider (run it on the instance): "
                   "the activities run in this process and write their logs to resources/logs/aws_ec2/.",
    const.LOCAL: "Run the example workflow locally, with no cloud provider: the activities run in this process.",
}


def parser(provider: str) -> argparse.ArgumentParser:
    memories = " ".join(map(str, DEFAULT_MEMORIES[provider]))
    p = argparse.ArgumentParser(
        description=DESCRIPTIONS[provider],
        epilog="Inputs: first:N (the first N files of the input folder), random:N (N files drawn with --seed; "
               "without it a seed is drawn and recorded) or NAME,NAME. Repeat --inputs for several input sets; "
               "each set runs once per memory size.",
    )
    p.add_argument("--spec", default=DEFAULT_SPEC, help=f"workflow specification (default: {DEFAULT_SPEC})")
    p.add_argument("--env", default=DEFAULT_ENV, help=f"environment properties (default: {DEFAULT_ENV})")
    p.add_argument("--memory", type=int, nargs="+", action="extend", metavar="MB",
                   help=f"memory sizes, in MB (default: {memories})")
    p.add_argument("--inputs", action="append", metavar="SELECTION",
                   help=f"an input set: first:N, random:N or NAME,NAME (default: {' '.join(DEFAULT_INPUTS)})")
    p.add_argument("--inputs-from", metavar="RUN_METADATA",
                   help="repeat the input sets (and the active activities) of an earlier run")
    p.add_argument("--seed", type=int, help="seed of the random:N draws")
    p.add_argument("--activities", metavar="A,B",
                   help="the activities to run; the others are set inactive (default: as in the specification)")
    p.add_argument("--import", dest="import_each", action="store_true",
                   help="import the provenance of each execution right after it (needs the database of .env)")
    p.add_argument("--dry-run", action="store_true",
                   help="print the plan and stop: no provider, no database, no file written")
    return p


def main(argv=None, *, provider: str, execute=None, importer=None) -> int:
    """Entry point; ``execute`` and ``importer`` replace the executor and the import (tests)."""
    args = parser(provider).parse_args(argv)
    os.chdir(PROJECT_ROOT)

    if args.import_each and provider == const.LOCAL:
        print("error: --import is not available for local executions in this release", file=sys.stderr)
        return 2

    spec = load_workflow_spec(args.spec)
    env_properties = du.load_properties(args.env)

    print(f">>> Options: provider={provider} spec={args.spec} env={args.env} "
          f"memory={args.memory or list(DEFAULT_MEMORIES[provider])} "
          f"inputs={args.inputs_from and 'from ' + args.inputs_from or args.inputs or list(DEFAULT_INPUTS)} "
          f"seed={args.seed} activities={args.activities or 'as in the specification'} "
          f"import={args.import_each}")
    try:
        selection, activities = choose_inputs(args, spec)
        plan = build_execution_plan(
            spec, env_properties, provider=provider, input_sets=selection.sets, memories=args.memory,
            activities=activities, project_root=str(PROJECT_ROOT),
        )
    except (SelectionError, PlanError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    print(selection.describe())
    print(format_plan(plan))
    if args.dry_run:
        return 0

    # Imported here: the executor reaches the providers, and the importer opens the database connection.
    from denethor.executor.plan_runner import run_execution_plan
    from denethor.monitor.execution_monitor import ExecutionMonitor

    if args.import_each and importer is None:
        from denethor.provenance.run_metadata import import_recorded_execution as importer

    monitor = ExecutionMonitor(plan, importer=importer if args.import_each else None,
                               run_details=selection.run_details())
    path = monitor.start()
    print(f"\n>>> Run started at {monitor.document['run_details']['run_start_time']}; run metadata: {path}")
    try:
        outcomes = run_execution_plan(plan, monitor, execute=execute)
    finally:
        monitor.finish()

    failed = [o for o in outcomes if not o.ok]
    duration = monitor.document["run_details"]["run_duration"]
    print(f"\n>>> Run finished: {len(outcomes) - len(failed)} executions completed, {len(failed)} failed, "
          f"in {int(duration // 60)} minutes and {int(duration % 60)} seconds")
    for outcome in failed:
        print(f"    {outcome.execution_tag}: {outcome.errors[0]}")
    if args.import_each:
        print(f">>> Imported: {len(monitor.imported)}; import failed: {len(monitor.import_failures)}")
        for tag, error in monitor.import_failures:
            print(f"    {tag}: {error}")
    print(f">>> Run metadata saved to {path}")
    return 1 if failed or monitor.import_failures else 0


def choose_inputs(args, spec):
    """The input sets of ``--inputs`` or ``--inputs-from`` and the activities to run (``--activities``, or those of
    the earlier run)."""
    if args.inputs_from is None:
        available = available_inputs(spec, str(PROJECT_ROOT))
        return select_inputs(args.inputs, available, args.seed), args.activities
    if args.inputs:
        raise SelectionError("give either --inputs or --inputs-from, not both")
    if args.seed is not None:
        raise SelectionError("--seed applies to random:N selections, not to --inputs-from")
    selection, previous_activities = inputs_of_run(args.inputs_from)
    return selection, args.activities if args.activities is not None else previous_activities
