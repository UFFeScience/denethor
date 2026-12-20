"""Instance Generator: writes scheduling instances from workflow executions recorded in the database.

The executions are given by their identifiers (we_id), alone or in ranges. They are split by input set, and
each set that has function executions and at least one VM execution becomes one instance file. An identifier
given alone must exist; the gaps of a range are skipped:

    # one instance: five function executions and one VM execution of the same two input files
    python src/generate_instances.py 68-72 124

    # every input set found in the executions 269 to 302
    python src/generate_instances.py 269-302 --output-dir instances/

    # only list the input sets and their executions
    python src/generate_instances.py 68-134 --list

The time and cost limits of the header follow the rational rule with a margin of 25% (--limits, --margin);
--max-time and --max-cost replace them by a deadline and a budget. The database is the one of the
DENETHOR_DB_* variables of the .env file, or the SQLAlchemy URL given in --dsn.

An execution marked in workflow_execution.info (a failed workflow, an import that did not complete) is not
used: given alone it stops the generation; in a range it is left out, and listed on stderr.

--validate checks instance files against the instance file format (docs/instance_file_format.md):

    # validate each file just written (the WE_IDs come before --validate)
    python src/generate_instances.py 68-72 124 --validate

    # validate files or folders, without connecting to the database (default: the published instances)
    python src/generate_instances.py --validate
    python src/generate_instances.py --validate path/to/instance.txt path/to/folder --output-json report.json

Exit code of the validation: 0 no errors (warnings allowed), 1 no instance file found, 2 errors found.
"""
import argparse
import sys
from pathlib import Path

from sqlalchemy import create_engine

sys.path.insert(0, str(Path(__file__).resolve().parent))

from denethor.instance_generator import InstanceGenerator, InstanceGeneratorError, LambdaPricing, write
from denethor.instance_generator import validation
from denethor.instance_generator.limits import DEFAULT_MARGIN
from denethor.instance_generator.writer import LAYOUTS

DEFAULT_VALIDATE_PATH = Path(__file__).resolve().parents[1] / "resources" / "data" / "instance_files" / "phylotreeminer"


def we_ids(value: str) -> list[int]:
    """'68' -> [68]; '68-72' -> [68, 69, 70, 71, 72]"""
    try:
        first, _, last = value.partition("-")
        first, last = int(first), int(last or first)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a we_id or a range of them: {value!r}")
    if last < first:
        raise argparse.ArgumentTypeError(f"range in descending order: {value!r}")
    return list(range(first, last + 1))


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Write scheduling instances from workflow executions recorded in the provenance database, "
        "and validate instance files.",
        epilog="Exit code of --validate: 0 = no errors (warnings allowed), 1 = no instance file found, "
        "2 = errors found.",
    )
    parser.add_argument(
        "executions",
        nargs="*",
        type=we_ids,
        metavar="WE_ID",
        help="workflow executions: 68, or a range as 68-72 (required, unless --validate is given with paths; "
        "they come before --validate, which takes the rest of the command line as paths)",
    )
    parser.add_argument("--output-dir", "-o", default=".", metavar="DIR", help="where the files go (default: .)")
    parser.add_argument("--list", action="store_true", help="list the input sets and their executions, write nothing")
    parser.add_argument(
        "--layout",
        choices=LAYOUTS,
        default="full",
        help="full (default): every digit of the measured values; fixed: 10 decimal places in times, 14 in costs",
    )
    parser.add_argument(
        "--limits",
        choices=("rational", "sequential"),
        default="rational",
        help="rule of the limits of the header: rational (default), the makespan with every task on its slowest "
        "function configuration and the cost with each task on the cheapest resource that gives its shortest "
        "duration; sequential, the longest execution and the dearest configuration measured",
    )
    parser.add_argument(
        "--margin", type=float, default=DEFAULT_MARGIN, metavar="FRACTION",
        help=f"slack added to the rational limits (default: {DEFAULT_MARGIN})",
    )
    parser.add_argument("--max-time", type=float, metavar="SECONDS", help="deadline to write in the header")
    parser.add_argument("--max-cost", type=float, metavar="USD", help="budget to write in the header")
    pricing = LambdaPricing()
    parser.add_argument(
        "--gb-second-price",
        type=float,
        default=pricing.gb_second,
        metavar="USD",
        help=f"function price per GB-second (default: {pricing.gb_second:.10f})",
    )
    parser.add_argument(
        "--request-price",
        type=float,
        default=pricing.request,
        metavar="USD",
        help=f"function price per request (default: {pricing.request:.7f})",
    )
    parser.add_argument("--dsn", metavar="URL", help="SQLAlchemy URL of the database (default: the .env file)")
    parser.add_argument(
        "--validate",
        nargs="*",
        metavar="PATH",
        help="validate instance files. With WE_IDs: each file just written. Without: the files or folders given "
        "(default: resources/data/instance_files/phylotreeminer/), without "
        "connecting to the database. Put it after the WE_IDs",
    )
    parser.add_argument(
        "--sum-tolerance-percent",
        type=float,
        default=validation.MatrixTimeCoherenceValidator.DEFAULT_SUM_TOLERANCE_PERCENT,
        help="with --validate: relative tolerance of the time sums of rules V5.1 to V5.3, as a fraction "
        "(0.10 = 10%%; default: %(default)s)",
    )
    parser.add_argument(
        "--output-json",
        nargs="?",
        const="-",
        default=None,
        help="with --validate: also write a JSON report, to stdout when given without a value, or to the file given",
    )
    args = parser.parse_args(argv)
    if args.validate is None:
        if not args.executions:
            parser.error("give WE_IDs, or --validate to check instance files")
        if args.output_json is not None:
            parser.error("--output-json needs --validate")
    elif args.executions and args.validate:
        parser.error("--validate takes paths only without WE_IDs; with WE_IDs it validates the files written")
    elif args.executions and args.list:
        parser.error("--list writes nothing, so there is nothing to validate")
    if args.validate is not None and not args.executions:
        args.validate = args.validate or [str(DEFAULT_VALIDATE_PATH)]
    return args


def connect(dsn):
    if dsn:
        return create_engine(dsn).connect()
    from denethor.core.database.conn import Connection

    return Connection().engine.connect()


def validate_files(paths, args):
    """Validates the files, prints the issues and the summary, writes the report; returns the exit code."""
    files = validation.collect_files(paths)
    if not files:
        print(f"No instance file found in: {', '.join(map(str, paths)) or 'the files written'}")
        return 1

    checker = validation.InstanceValidator()
    results = []
    for path in files:
        result = validation.validate_file(path, checker, args.sum_tolerance_percent)
        validation.print_result(result)
        results.append(result)
    if args.output_json is not None:
        validation.write_report(args.output_json, validation.build_report(paths, results, args.sum_tolerance_percent))
    return validation.print_summary(results)


def main(argv=None):
    """Runs the command line; returns the exit code."""
    args = parse_args(argv)
    if args.validate is not None and not args.executions:
        return validate_files(args.validate, args)

    requested = [we_id for item in args.executions for we_id in item]
    alone = {we_id for item in args.executions if len(item) == 1 for we_id in item}
    in_ranges = [we_id for item in args.executions if len(item) > 1 for we_id in item if we_id not in alone]
    written = []

    try:
        with connect(args.dsn) as conn:
            generator = InstanceGenerator(conn, LambdaPricing(args.gb_second_price, args.request_price))
            groups = generator.groups(requested, optional=in_ranges)
            for we_id, info in generator.left_out:
                print(f"left out: we_id {we_id}: {info}", file=sys.stderr)

            if args.list:
                for group in groups:
                    print(f"{group.input_count}\tfx {list(group.we_ids_fx)}\tvm {list(group.we_ids_vm)}")
                return 0

            for group in groups:
                instance = generator.generate(group, args.limits, args.margin, args.max_time, args.max_cost)
                path = write(instance, args.output_dir, args.layout)
                written.append(path)
                print(path)
                for warning in instance.warnings:
                    print(f"  warning: {warning}", file=sys.stderr)
    except InstanceGeneratorError as error:
        sys.exit(f"error: {error}")

    if args.validate is not None:
        return validate_files(written, args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
