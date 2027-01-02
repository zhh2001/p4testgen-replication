"""Describe how paired coverage differences change as more tests become available."""

import argparse
import csv
from collections import Counter, defaultdict
from fractions import Fraction
from itertools import product
from pathlib import Path

from . import archive_seeds
from .analyze import LABELS, analyze
from .study import COMPILER_BATCHES, TEST_COUNTS

DIRECTIONS = ("lower", "equal", "higher")
FIRST, SECOND = (f"tests_{n}" for n in TEST_COUNTS[:-1])


def direction(delta):
    if delta == 0:
        return "equal"
    return "higher" if delta > 0 else "lower"


def transitions(rows, unit):
    """Compare the same complete cases at both checkpoints, before rounding."""
    name = {"program": "file", "family": "family"}[unit]
    seeds = len(archive_seeds())
    by_point = defaultdict(dict)
    for row in rows:
        point = row["checkpoint"]
        if point not in (FIRST, SECOND, "cap") or row["random_delta_pp"] is None:
            continue
        if unit == "program" and row["paired_seeds"] != seeds:
            continue
        if row[name] in by_point[point]:
            raise ValueError(f"Duplicate {unit} at {point}")
        by_point[point][row[name]] = row

    start = by_point[FIRST]
    for point in (SECOND, "cap"):
        end = by_point[point]
        if not start or start.keys() != end.keys():
            raise ValueError(f"Missing or inconsistent {unit} set at {point}")
        for baseline in ("random", "dfs"):
            key = baseline + "_delta_pp"
            changes = defaultdict(list)
            for item, row in start.items():
                a, b = row[key], end[item][key]
                changes[direction(a), direction(b)].append(b - a)
            for before, after in product(DIRECTIONS, repeat=2):
                deltas = changes[before, after]
                yield {
                    "unit": unit,
                    "baseline": baseline,
                    "from_checkpoint": FIRST,
                    "to_checkpoint": point,
                    "from_direction": before,
                    "to_direction": after,
                    "count": len(deltas),
                    "total": len(start),
                    "contribution_pp": sum(deltas, Fraction()) / len(start),
                }


def availability(pairs):
    """Count actual matched tests, including early full coverage and shortfalls."""
    seeds = len(archive_seeds())
    for limit in TEST_COUNTS[:-1]:
        point = f"tests_{limit}"
        blocks = [p for p in pairs if p["checkpoint"] == point and p["paired_seeds"] == seeds]
        for label in LABELS.values():
            counts = Counter()
            for row in blocks:
                n = row[label + "_tests"]
                full = row[label + "_covered"] == row["total"]
                counts[n == limit, full] += 1
            yield {
                "checkpoint": point,
                "strategy": label,
                "runs": len(blocks),
                "at_limit_full": counts[True, True],
                "at_limit_partial": counts[True, False],
                "below_limit_full": counts[False, True],
                "below_limit_partial": counts[False, False],
            }


def summarize(root):
    output = {"transitions": [], "availability": []}
    for cohort, names in (("compiler", COMPILER_BATCHES), ("projects", ("projects",))):
        tables = analyze([root / name for name in names])
        for unit, table in (("family", "family_effects"), ("program", "programs")):
            for row in transitions(tables[table], unit):
                output["transitions"].append({"cohort": cohort, **row})
        for row in availability(tables["pairs"]):
            output["availability"].append({"cohort": cohort, **row})
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=Path("results"))
    parser.add_argument("--output", type=Path, default=Path("build/budget-changes"))
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new output directory")
    try:
        tables = summarize(args.results)
        args.output.mkdir(parents=True)
        for name, rows in tables.items():
            with (args.output / f"{name}.csv").open("x", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
                writer.writeheader()
                for row in rows:
                    if "contribution_pp" in row:
                        row = row | {"contribution_pp": f"{float(row['contribution_pp']):.8f}"}
                    writer.writerow(row)
    except (OSError, KeyError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Verified compiler and project measurements separately. See {args.output}")


if __name__ == "__main__":
    main()
