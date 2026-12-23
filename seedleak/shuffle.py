"""Shuffle a CSV with operating-system randomness, and check the result."""
import csv
import os
import re
import secrets
import tempfile
from collections import Counter
from pathlib import Path

csv.field_size_limit(2**31 - 1)
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def read_rows(path, delimiter=","):
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return [row for row in csv.reader(handle, delimiter=delimiter, strict=True) if row]


def _label(index, name):
    return name or f"column{index + 1}"


def order_columns(header, rows):
    """Columns anyone could sort by to get the old row order back."""
    found = []
    if len(rows) < 10:
        return found
    for index, name in enumerate(header):
        if any(len(row) <= index for row in rows):
            continue
        values = [row[index] for row in rows]
        if all(DATE.match(value) for value in values):
            # Dates often repeat, so ties are allowed.
            ordered = values[0] != values[-1] and any(
                all(a <= b for a, b in zip(v, v[1:])) for v in (values, values[::-1]))
        else:
            try:
                numbers = [float(value) for value in values]
            except ValueError:
                continue
            ordered = any(all(a < b for a, b in zip(v, v[1:])) for v in (numbers, numbers[::-1]))
        if ordered:
            found.append(_label(index, name))
    return found


def shuffle_csv(source, target, *, header=True, drop=(), delimiter=",", force=False):
    """Write a shuffled copy of source to target. Returns (row_count, order_columns).

    There is deliberately no seed option: the order cannot be reproduced.
    """
    source, target = Path(source), Path(target)
    if target.exists():
        if os.path.samefile(source, target):
            raise ValueError("the output is the input file; keep your original")
        if not force:
            raise ValueError(f"{target} already exists (use --force to replace it)")

    rows = read_rows(source, delimiter)
    if not rows:
        raise ValueError("the input has no rows")
    head = rows.pop(0) if header else None

    if drop:
        if head is None:
            raise ValueError("--drop needs a header row")
        labels = [_label(i, name) for i, name in enumerate(head)]
        unknown = [name for name in drop if name not in labels]
        if unknown:
            raise ValueError(f"no such column: {', '.join(unknown)}")
        if any(len(row) != len(head) for row in rows):
            raise ValueError("rows have different lengths, so columns cannot be dropped safely")
        keep = [i for i, label in enumerate(labels) if label not in drop]
        if not keep:
            raise ValueError("that would drop every column")
        head = [head[i] for i in keep]
        rows = [[row[i] for i in keep] for row in rows]

    names = head if head is not None else [""] * max(map(len, rows), default=0)
    warnings = order_columns(names, rows)
    secrets.SystemRandom().shuffle(rows)

    handle, temporary = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", newline="", encoding="utf-8") as output:
            writer = csv.writer(output, delimiter=delimiter)
            if head is not None:
                writer.writerow(head)
            writer.writerows(rows)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return len(rows), warnings


def verify(original, shuffled, *, header=True, delimiter=","):
    """List what is wrong with a shuffled copy. An empty list means it passed."""
    before, after = read_rows(original, delimiter), read_rows(shuffled, delimiter)
    if not before or not after:
        return ["a file is empty"]
    if header:
        old, new = before.pop(0), after.pop(0)
        if old != new:  # columns may have been dropped
            if len(set(old)) != len(old) or len(set(new)) != len(new) or not set(new) <= set(old):
                return ["the column names do not match"]
            if any(len(row) != len(old) for row in before):
                return ["the original has rows of different lengths"]
            keep = [old.index(name) for name in new]
            before = [[row[i] for i in keep] for row in before]

    problems = []
    expected, actual = Counter(map(tuple, before)), Counter(map(tuple, after))
    missing = sum((expected - actual).values())
    extra = sum((actual - expected).values())
    if missing:
        problems.append(f"{missing} original row(s) are missing or changed")
    if extra:
        problems.append(f"{extra} row(s) are not in the original")
    if not problems and before == after and len(expected) > 1:
        problems.append("the rows are still in the original order")
    return problems
