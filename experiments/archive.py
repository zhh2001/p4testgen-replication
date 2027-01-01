"""Recompute the path selection measurements from the SIGCOMM 2023 archive."""

import argparse
import csv
import hashlib
import io
import math
import re
import zipfile
from itertools import product
from pathlib import Path
from statistics import mean, median

from benchmarks.check import STRATEGIES

from . import archive_seeds

MEMBER = "coverage_data.zip"
SIZE = 9_129_097
SHA256 = "3c83d6ca128a376dc8e7db5aff2f5dea3cf9ea55f95859bda506451970cc6dbe"
PROGRAMS = ("pins_middleblock", "up4", "tna_simple_switch", "dash-pipeline-pna")
METRICS = {
    "tests": "Generated tests",
    "elapsed_s": "Total time (s)",
    "seconds_per_test": "Time per test (s)",
}


def coverage_data(path):
    with zipfile.ZipFile(path) as source:
        nested = [f for f in source.infolist() if Path(f.filename).name == MEMBER]
        if len(nested) == 1 and nested[0].file_size == SIZE:
            data = source.read(nested[0])
        elif not nested and path.stat().st_size == SIZE:
            data = path.read_bytes()
        else:
            raise ValueError("Expected the artifact or its coverage_data.zip from Zenodo 10014918")
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("Unexpected coverage_data.zip digest. Use Zenodo record 10014918.")
    return zipfile.ZipFile(io.BytesIO(data))


def summary_rows(stream, program):
    runs, aggregates = {}, {}
    for row in csv.DictReader(stream):
        label = row[""]
        if label in ("Mean", "Median", "Min", "Max") and label not in aggregates:
            aggregates[label] = row
            continue
        match = re.fullmatch(rf"\('{re.escape(program)}', (\d+)\)", label)
        if not match or int(match[1]) in runs:
            raise ValueError(f"Unexpected or repeated row: {label}")
        # These seed IDs exceed the exact integer range of a double.
        runs[int(match[1])] = row
    if runs.keys() != set(archive_seeds()) or len(aggregates) != 4:
        raise ValueError(f"Missing seeds or aggregates in {program}")
    return runs, aggregates


def read_traces(stream, runs):
    series = {seed: [] for seed in runs}
    rows = csv.reader(stream)
    if next(rows, None) != ["Seed", "Time", "Coverage"]:
        raise ValueError("Unexpected trace header")
    for raw_seed, offset, fraction in rows:
        seed, ms, value = int(raw_seed), float(offset), float(fraction)
        times = series[seed]
        last_ms, last_value = times[-1] if times else (0, 0)
        if not ms.is_integer() or ms < last_ms or (not times and ms != 0):
            raise ValueError(f"Invalid time offset for {seed}: {ms}")
        if not last_value <= value <= 1:
            raise ValueError(f"Invalid coverage for {seed}: {value}")
        times.append((int(ms), value))
    return series


def run_row(seed, row, trace):
    tests = len(trace)
    elapsed = float(row["Total time (s)"])
    if not tests or tests != float(row["Generated tests"]):
        raise ValueError(f"Test count mismatch for {seed}")
    if not math.isclose(100 * trace[-1][1], float(row["Coverage"])):
        raise ValueError(f"Final coverage mismatch for {seed}")
    if not math.isclose(elapsed / tests, float(row["Time per test (s)"])):
        raise ValueError(f"Time per test mismatch for {seed}")
    return {
        "seed": seed,
        "tests": tests,
        "elapsed_s": elapsed,
        "seconds_per_test": elapsed / tests,
        "over_3600s": int(elapsed > 3600),
        "last_offset_ms": trace[-1][0],
        "final_rounded_coverage": trace[-1][1],
        "first_rounded_one_test": next((i for i, (_, c) in enumerate(trace, 1) if c == 1), None),
    }


def median_rows(runs, aggregates, paper):
    for metric, column in METRICS.items():
        values = [row[metric] for row in runs]
        if not math.isclose(mean(values), float(aggregates["Mean"][column])):
            raise ValueError(f"Mean mismatch for {metric}")
        yield {
            "metric": metric,
            "paper": paper[metric],
            "archived": aggregates["Median"][column],
            "including_mean": median([*values, mean(values)]),
            "runs_only": median(values),
            "over_3600s": sum(row["over_3600s"] for row in runs),
        }


def coverage_bins(series, bins=1000):
    """Compare event weighting with one observation per seed at the same right edge."""
    end_ms = max(trace[-1][0] for trace in series.values())
    cursors = dict.fromkeys(series, 0)
    for index in range(1, bins + 1):
        right = index * end_ms
        if right > 3_600_000 * bins:
            break
        events, latest = [], []
        contributing = carried = 0
        for seed, trace in series.items():
            pos = cursors[seed]
            # First interval includes t=0. Later intervals exclude the left edge.
            while pos < len(trace) and trace[pos][0] * bins <= right:
                events.append(trace[pos][1])
                pos += 1
            contributing += pos > cursors[seed]
            carried += trace[-1][0] * bins < right
            latest.append(trace[pos - 1][1])
            cursors[seed] = pos
        yield {
            "right_ms": right / bins,
            "events": len(events),
            "contributing_seeds": contributing,
            "event_mean": math.fsum(events) / len(events) if events else None,
            "seeds_past_last_event": carried,
            "last_per_seed_mean": math.fsum(latest) / len(latest),
        }


def audit(data):
    with Path(__file__).with_name("published.csv").open(newline="") as stream:
        paper = list(csv.DictReader(stream))
    pairs = [(row["program"], row["strategy"]) for row in paper]
    if pairs != list(product(PROGRAMS, STRATEGIES)):
        raise ValueError("Unexpected paper comparison grid")

    results = {"runs": [], "medians": [], "bins": []}
    for (program, strategy), reference in zip(pairs, paper, strict=True):
        key = {"program": program, "strategy": strategy}
        folder = program.removeprefix("pins_")
        base = f"coverage_data/{folder}/{program}_{strategy.lower()}"
        with data.open(base + "_summary_results.csv") as stream:
            rows, aggregates = summary_rows(io.TextIOWrapper(stream, encoding="utf-8"), program)
        with data.open(base + "_coverage_over_time.csv") as stream:
            traces = read_traces(io.TextIOWrapper(stream, encoding="utf-8"), rows)
        runs = [run_row(seed, rows[seed], traces[seed]) for seed in archive_seeds()]
        results["runs"].extend(key | row for row in runs)
        results["medians"].extend(key | row for row in median_rows(runs, aggregates, reference))
        results["bins"].extend(key | row for row in coverage_bins(traces))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Full artifact or its coverage_data.zip")
    parser.add_argument("--output", type=Path, default=Path("build/archive"))
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new output directory")
    try:
        with coverage_data(args.archive) as data:
            results = audit(data)
        args.output.mkdir(parents=True)
        for table, rows in results.items():
            with (args.output / f"{table}.csv").open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
                writer.writeheader()
                writer.writerows(rows)
    except (KeyError, OSError, ValueError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))
    runs = results["runs"]
    counts = [row for row in results["medians"] if row["metric"] == "tests"]
    changed = sum(not math.isclose(float(r["archived"]), r["runs_only"]) for r in counts)
    print(
        f"{len(runs)} runs, {sum(r['tests'] for r in runs)} trace rows. "
        f"{changed}/{len(counts)} test-count medians differ from the archived values."
    )


if __name__ == "__main__":
    main()
