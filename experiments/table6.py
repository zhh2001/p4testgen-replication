"""Compare Table 6 with its archived runs and the independent short-budget measurements."""

import argparse
import csv
import struct
from collections import Counter, defaultdict
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from itertools import product
from pathlib import Path
from statistics import median

from benchmarks.check import STRATEGIES, digest

from . import archive_seeds, hour, records
from .archive import METRICS, PROGRAMS

# These two tables are deterministic outputs of experiments.archive for Zenodo 10014918.
ARCHIVE_TABLES = {
    "runs.csv": "71445dff780f4ced0ee2436d3c904f09ee362b676488b3c269668d89253e4fda",
    "medians.csv": "55c25557b2a1d86a3c44e19db9c0afb59b129c4bb474705817ab69c39c6c7b10",
}
VERSIONS_MANIFEST = "e1f6cca04d846cacc3feb7ddd7c946f234cbfcce88c4c9177dd74f1bf341b3ee"
GREEDY = "GREEDY_STATEMENT_SEARCH"


def archived(folder):
    tables = {}
    for name, expected in ARCHIVE_TABLES.items():
        path = folder / name
        if digest(path) != expected:
            raise ValueError(f"Unexpected {name}. Regenerate with experiments.archive")
        with path.open(newline="") as stream:
            tables[name] = list(csv.DictReader(stream))
    runs, medians = defaultdict(dict), defaultdict(dict)
    for row in tables["runs.csv"]:
        runs[row["program"], row["strategy"]][int(row["seed"])] = row
    for row in tables["medians.csv"]:
        medians[row["program"], row["strategy"]][row["metric"]] = row
    return runs, medians


def precision_check(paper, archived_value):
    """Try two display conventions at the paper's precision without assuming either."""
    if paper == "*":
        return "star"
    reference, value = Decimal(paper), Decimal(archived_value)
    if reference == value:
        return "equal"
    if value.quantize(reference, rounding=ROUND_HALF_UP) == reference:
        return "rounds"
    if value.quantize(reference, rounding=ROUND_DOWN) == reference:
        return "truncates"
    return "neither"


def display_one(event):
    # P4Testgen writes a single-precision fraction with two significant digits.
    (value,) = struct.unpack("f", struct.pack("f", event.covered / event.total))
    return format(value, ".2g") == "1"


def short_run(program, row, events):
    exact = next((i for i, e in enumerate(events, 1) if e.covered == e.total), None)
    displayed = [i for i, e in enumerate(events, 1) if display_one(e)]
    return {
        "program": program,
        "strategy": row["strategy"],
        "seed": row["seed"],
        "trial": row["trial"],
        "status": row["status"],
        "matched": len(events),
        "covered": events[-1].covered,
        "total": events[-1].total,
        "first_display_one": displayed[0] if displayed else None,
        "first_exact_full": exact,
        "display_one_below_full": sum(exact is None or pos < exact for pos in displayed),
    }


def short_budget(folder):
    if digest(folder / "SHA256SUMS") != VERSIONS_MANIFEST:
        raise ValueError("Use the recorded versions batch")
    settings, jobs = records.checked_design(folder)
    if settings["batch"] != "versions":
        raise ValueError("Expected the versions batch")
    names = {file: program for program, file in hour.PROGRAMS.items()}
    data = defaultdict(list)
    for row, events, usable in records.trials(folder, jobs, batch="versions"):
        program = names.get(row["file"])
        if program is None:
            continue
        if not usable:
            raise ValueError(f"Unverified short-budget trial {row['trial']}")
        data[program, row["strategy"]].append(short_run(program, row, events))
    return data


def cell(program, strategy, runs, medians, short):
    rows = list(runs.values())
    result = {"program": program, "strategy": strategy}
    for metric in METRICS:
        entry = medians[metric]
        value = median(Decimal(row[metric]) for row in rows)
        result[f"paper_{metric}"] = entry["paper"]
        result[f"archive_{metric}"] = entry["archived"]
        result[f"runs_{metric}"] = value
        if metric != "seconds_per_test":
            result[f"{metric}_display"] = precision_check(entry["paper"], entry["archived"])
    result.update(
        {
            "over_3600s": sum(int(r["over_3600s"]) for r in rows),
            "final_rounded_one": sum(Decimal(r["final_rounded_coverage"]) == 1 for r in rows),
            "one_before_last": sum(
                bool(r["first_rounded_one_test"])
                and int(r["first_rounded_one_test"]) < int(r["tests"])
                for r in rows
            ),
        }
    )
    for name, field in (
        ("short_exact_full", "first_exact_full"),
        ("short_display_one", "first_display_one"),
    ):
        result[name] = sum(r[field] is not None for r in short) if short else None
    return result


def direction(left, right):
    if "*" in (left, right):
        return None
    a, b = Decimal(left), Decimal(right)
    return "lower" if a < b else "higher" if a > b else "equal"


def compare(greedy, baseline, left, right):
    """Compare observed output and duration only for two unstarred, in-window cells."""
    if set(left) != set(right) or set(left) != set(archive_seeds()):
        raise ValueError("Expected the same ten archived seeds")
    status = "reported"
    if any(r["paper_tests"] == "*" for r in (greedy, baseline)):
        status = "star"
    elif any(r["over_3600s"] or r["final_rounded_one"] != len(left) for r in (greedy, baseline)):
        status = "incomplete"
    result = {"program": greedy["program"], "baseline": baseline["strategy"], "status": status}
    for metric in ("tests", "elapsed_s"):
        for source in ("paper", "archive", "runs"):
            key = f"{source}_{metric}"
            result[key] = direction(greedy[key], baseline[key]) if status == "reported" else None
        paired = [direction(left[s][metric], right[s][metric]) for s in archive_seeds()]
        for relation in ("lower", "equal", "higher"):
            result[f"{metric}_{relation}"] = (
                paired.count(relation) if status == "reported" else None
            )
    return result


def analyze(folder, versions):
    runs, medians = archived(folder)
    short = short_budget(versions)
    planned = Counter((job["program"], job["strategy"]) for job in hour.schedule())
    cells, comparisons = {}, []
    for key in product(PROGRAMS, STRATEGIES):
        group = short.get(key, [])
        if key[0] in hour.PROGRAMS and sorted(int(r["seed"]) for r in group) != sorted(
            archive_seeds()
        ):
            raise ValueError(f"Missing short-budget seeds: {key}")
        cells[key] = cell(*key, runs[key], medians[key], group)
        cells[key]["planned_trials"] = planned[key]
    for program in PROGRAMS:
        key = program, GREEDY
        for strategy in STRATEGIES:
            if strategy != GREEDY:
                other = program, strategy
                comparisons.append(compare(cells[key], cells[other], runs[key], runs[other]))
    return {
        "cells": list(cells.values()),
        "comparisons": comparisons,
        "short_runs": sorted(
            (r for group in short.values() for r in group), key=lambda r: int(r["trial"])
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--archive",
        type=Path,
        default=Path("build/archive"),
        help="Output directory of experiments.archive",
    )
    parser.add_argument("--versions", type=Path, default=Path("results/versions"))
    parser.add_argument("--output", type=Path, default=Path("build/table6"))
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new output directory")
    try:
        tables = analyze(args.archive, args.versions)
        args.output.mkdir(parents=True)
        for name, rows in tables.items():
            with (args.output / f"{name}.csv").open("x", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
                writer.writeheader()
                writer.writerows(rows)
            print(f"{name}: {len(rows)} rows")
    except (KeyError, ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
