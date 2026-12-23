"""Command line: seedleak check | shuffle | verify.

Exit codes: 0 passed, 1 problem found, 2 could not finish the job.
"""
import argparse
import csv
import sys
from pathlib import Path

from .check import check_paths
from .shuffle import shuffle_csv, verify


def _parser():
    parser = argparse.ArgumentParser(prog="seedleak", description="Keep shuffle seeds from leaking row order.")
    commands = parser.add_subparsers(dest="command", required=True)

    check = commands.add_parser("check", help="find guessable shuffle seeds in your code")
    check.add_argument("paths", nargs="+", help=".py or .ipynb files, or folders")

    shuffle = commands.add_parser("shuffle", help="shuffle a CSV so the order cannot be reproduced")
    shuffle.add_argument("input")
    shuffle.add_argument("-o", "--output", required=True)
    shuffle.add_argument("--drop", action="append", default=[], metavar="COLUMN",
                         help="leave this column out (repeatable)")
    shuffle.add_argument("--force", action="store_true", help="replace the output if it exists")

    compare = commands.add_parser("verify", help="confirm a shuffled file has the same rows as the original")
    compare.add_argument("original")
    compare.add_argument("shuffled")

    for command in (shuffle, compare):
        command.add_argument("--no-header", action="store_true", help="the first row is data")
        command.add_argument("--delimiter", help="default: tab for .tsv files, otherwise comma")
    return parser


def _delimiter(args, path):
    if args.delimiter:
        return "\t" if args.delimiter == "\\t" else args.delimiter
    return "\t" if Path(path).suffix.lower() in (".tsv", ".tab") else ","


def _check(args):
    findings, skipped = check_paths(args.paths)
    for item in findings:
        print(f"{item.path} ({item.where}): {item.level} {item.message}")
    for item in skipped:
        print(f"NOT CHECKED {item}")
    high = sum(item.level == "HIGH" for item in findings)
    print(f"\n{high} high, {len(findings) - high} low, {len(skipped)} not checked.")
    if findings:
        print("HIGH: the same file writes data out, so the shuffled order may be published.\n"
              "To hide row order, use `seedleak shuffle` or secrets.SystemRandom().shuffle(rows).\n"
              "If the seed is intentional, add the comment: # seedleak: ignore")
    return 1 if high else 2 if skipped else 0


def _shuffle(args):
    rows, columns = shuffle_csv(args.input, args.output, header=not args.no_header, drop=args.drop,
                                delimiter=_delimiter(args, args.input), force=args.force)
    print(f"Shuffled {rows} rows into {args.output}")
    for name in columns:
        print(f"WARNING: column '{name}' still shows the old order: sorting by it restores it.")
    if columns and not args.no_header:
        print("Remove such a column with --drop, then run again with --force.")
    return 1 if columns else 0


def _verify(args):
    problems = verify(args.original, args.shuffled, header=not args.no_header,
                      delimiter=_delimiter(args, args.original))
    for problem in problems:
        print(f"FAIL: {problem}")
    if not problems:
        print("OK: same rows, different order.")
    return 1 if problems else 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = _parser().parse_args(argv)
    try:
        return {"check": _check, "shuffle": _shuffle, "verify": _verify}[args.command](args)
    except (OSError, ValueError, TypeError, csv.Error) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
