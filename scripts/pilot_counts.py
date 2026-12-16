"""Summarize anonymous pilot counts. No database or network access."""
import argparse
import csv
from pathlib import Path

STEPS = ("login", "project", "task", "assignment", "comment", "completion", "logout")
FIELDS = ("attempts", "completed", *STEPS)


def summarize(rows):
    totals = dict.fromkeys(FIELDS, 0)
    for index, row in enumerate(rows, 2):
        if set(row) != set(FIELDS) or any(
            not value or not value.isascii() or not value.isdecimal() for value in row.values()
        ):
            raise ValueError(f"Row {index} requires nonnegative integer counts")
        counts = {key: int(value) for key, value in row.items()}
        if counts["attempts"] != counts["completed"] + sum(counts[key] for key in STEPS):
            raise ValueError(f"Row {index} must account for each attempt exactly once")
        for key, count in counts.items():
            totals[key] += count

    attempts = totals["attempts"]
    if not attempts:
        return "No attempts recorded. Completion rate unavailable."
    done = totals["completed"]
    lines = [f"Completed {done}/{attempts} ({done / attempts:.1%}). Failed {attempts - done}."]
    lines.extend(f"Stopped at {key} {totals[key]}" for key in STEPS if totals[key])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("counts", type=Path)
    args = parser.parse_args()
    try:
        with args.counts.open(encoding="utf-8-sig", newline="") as source:
            rows = csv.DictReader(source, strict=True)
            if rows.fieldnames != list(FIELDS):
                raise ValueError("Expected header " + ",".join(FIELDS))
            print(summarize(rows))
    except (OSError, ValueError, csv.Error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
