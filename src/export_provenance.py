"""Provenance Exporter: writes captured provenance as a W3C PROV document.

Three lenses select what is exported:

    # derivation path of a file in one workflow execution
    python src/export_provenance.py --file ORTHOMCL625 --execution wetag_1745267033712

    # one activation, with the files it consumed and produced
    python src/export_provenance.py --activation 9204

    # a whole workflow execution
    python src/export_provenance.py --execution wetag_1745267033712 --format svg -o execution.svg

The document is written in PROV-N (default), PROV-JSON, PROV-XML, DOT or SVG. The database is the one of the
DENETHOR_DB_* variables of the .env file, or the SQLAlchemy URL given in --dsn.
"""
import argparse
import sys
from pathlib import Path

from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parent))

from denethor.exporter import graph, lineage, provdoc

FORMATS = ("provn", "json", "xml", "dot", "svg")
MAX_LEVELS = 20


def parse_args():
    parser = argparse.ArgumentParser(
        description="Write the provenance of a file, an activation or a workflow execution as a W3C PROV document."
    )
    lens = parser.add_argument_group("lens (choose one)")
    lens.add_argument("--file", metavar="NAME", help="derivation path of a file, e.g. ORTHOMCL625")
    lens.add_argument("--activation", type=int, metavar="SE_ID", help="one activation with what it used and produced")
    lens.add_argument(
        "--execution", metavar="REF", help="we_id or execution tag: the whole execution, or the execution of --file"
    )
    parser.add_argument("--format", choices=FORMATS, default="provn", help="document format (default: provn)")
    parser.add_argument(
        "--detailed",
        action="store_true",
        help="one PROV activity per activation, with times, sizes and hashes (default: one per activity of the "
        "workflow, no attributes)",
    )
    parser.add_argument(
        "--direction",
        choices=("forward", "backward"),
        default="forward",
        help="--file: what derives from the file (forward, default) or where it comes from (backward)",
    )
    parser.add_argument(
        "--levels", type=int, default=10, metavar="N", help=f"--file: steps to follow (1 to {MAX_LEVELS}, default 10)"
    )
    parser.add_argument(
        "--scope",
        choices=("main", "full"),
        default="main",
        help="--file: main (default), the activations that handle the same input as the file; full, "
        "every activation that consumed a file of the path",
    )
    parser.add_argument(
        "--derivations", action="store_true", help="--execution alone: also list wasDerivedFrom file by file"
    )
    parser.add_argument("--dsn", metavar="URL", help="database URL (default: the DENETHOR_DB_* variables)")
    parser.add_argument("--output", "-o", metavar="FILE", help="write the document to FILE instead of the terminal")
    args = parser.parse_args()

    if args.activation is not None and (args.file or args.execution):
        parser.error("--activation selects the lens on its own: do not combine it with --file or --execution")
    if args.activation is None and not args.file and not args.execution:
        parser.error("choose a lens: --file NAME, --activation SE_ID or --execution REF")
    if not 1 <= args.levels <= MAX_LEVELS:
        parser.error(f"--levels must be from 1 to {MAX_LEVELS}")
    return args


def connect(dsn: str | None):
    if dsn:
        return create_engine(dsn).connect()
    from denethor.core.database.conn import Connection

    return Connection().engine.connect()


def latest_execution_of(conn, file_name: str) -> str:
    """Tag of the most recent workflow execution that consumed or produced the file."""
    tag = conn.execute(
        text(
            """
            SELECT we.execution_tag
            FROM file f
            JOIN execution_file ef ON ef.file_id = f.file_id
            JOIN service_execution se ON se.se_id = ef.se_id
            JOIN workflow_execution we ON we.we_id = se.we_id
            WHERE f.file_name = :name
            ORDER BY we.start_time DESC, we.we_id DESC
            LIMIT 1"""
        ),
        {"name": file_name},
    ).scalar()
    if tag is None:
        sys.exit(f"file {file_name!r} is not used in any execution")
    print(f"exporting the latest execution that used {file_name}: {tag}", file=sys.stderr)
    return tag


def select(conn, args) -> tuple[lineage.Selection, str]:
    """The files and activations of the chosen lens, and the profile of the document."""
    if args.activation is not None:
        we_id = conn.execute(
            text("SELECT we_id FROM service_execution WHERE se_id = :id"), {"id": args.activation}
        ).scalar()
        if we_id is None:
            sys.exit(f"activation {args.activation} not found")
        return lineage.activation(lineage.load_execution(conn, str(we_id)), args.activation), "detailed"

    execution = args.execution or latest_execution_of(conn, args.file)
    data = lineage.load_execution(conn, execution)
    if data is None:
        sys.exit(f"execution {execution!r} not found or without activations")
    if args.file:
        selection = lineage.derivation(
            data, args.file, direction=args.direction, levels=args.levels, scope=args.scope
        )
        if selection is None:
            sys.exit(f"file {args.file!r} is not used in execution {execution!r}")
        return selection, profile_of(args)
    return lineage.execution(data), profile_of(args)


def profile_of(args) -> str:
    return "detailed" if args.detailed else "summary"


def render(selection: lineage.Selection, profile: str, args) -> tuple[str, list[str]]:
    """The document, and the notes on what the lens or the format changed or left out of it."""
    if args.format == "svg":
        try:
            drawing = graph.build(selection, profile)
        except graph.TooLarge as exc:
            sys.exit(f"graph too large to draw ({exc}); narrow the lens or export the document (provn, json, xml, dot)")
        return graph.to_svg(graph.layout(drawing), title=selection.title), list(drawing.notes)
    # the lens of a file always lists the derivations; for a whole execution they are optional
    derivations = args.derivations or selection.lens != "execution"
    model = provdoc.build(selection, profile, derivations=derivations)
    return provdoc.serialize(model, args.format), list(selection.notes) + model.notes


def main():
    args = parse_args()
    with connect(args.dsn) as conn:
        selection, profile = select(conn, args)
    document, notes = render(selection, profile, args)

    if args.output and args.output != "-":
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(document)
        print(f"written to {args.output}", file=sys.stderr)
    else:
        sys.stdout.write(document)
    for note in notes:
        print(f"note: {note}", file=sys.stderr)


if __name__ == "__main__":
    main()
