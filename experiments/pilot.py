"""Run a serial, blocked resource pilot on eight pinned inputs."""

import argparse
import csv
import json
import platform
import random
import shutil
import sys
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path

from benchmarks.check import STRATEGIES, digest, verified_inputs

from . import archive_seeds
from .measure import Report, measure

ORDER_SEED = 2027
PROGRAMS = (
    "reference/dash/dash-pipeline-pna-dpdk.p4",
    "reference/omec/up4.p4",
    "reference/pins/pins_middleblock.p4",
    "revision/dash/dash-pipeline-pna-dpdk.p4",
    "revision/pins/pins_middleblock.p4",
    "sample/pins/pins_fabric.p4",
    "tutorial/exercises/basic/solution/basic.p4",
    "tutorial/exercises/flowcache/solution/flowcache.p4",
)


def schedule(seeds, programs=PROGRAMS):
    rng = random.Random(ORDER_SEED)
    blocks = list(product(programs, seeds))
    rng.shuffle(blocks)
    jobs = []
    for file, seed in blocks:
        strategies = list(STRATEGIES)
        rng.shuffle(strategies)
        for strategy in strategies:
            jobs.append({"trial": len(jobs) + 1, "file": file, "seed": seed, "strategy": strategy})
    return jobs


def machine_field(path, key):
    with open(path) as stream:
        for line in stream:
            name, _, value = line.partition(":")
            if name.strip() == key:
                return value.strip()


def run(args, binary, inputs):
    output = args.output
    programs = [args.program] if args.program else PROGRAMS
    jobs = schedule(archive_seeds()[: args.seeds], programs)
    settings = {
        "study": "pilot",
        "order_seed": ORDER_SEED,
        "max_tests": args.max_tests,
        "seconds": args.seconds,
        "address_space_mib": args.memory_mib,
        "manifest_sha256": digest(args.corpus / "manifest.csv"),
        "p4testgen_sha256": digest(binary),
        "python": platform.python_version(),
        "kernel": platform.release(),
        "cpu": machine_field("/proc/cpuinfo", "model name"),
        "memory": machine_field("/proc/meminfo", "MemTotal"),
    }
    output.mkdir(parents=True)
    (output / "logs").mkdir()
    (output / "settings.json").write_text(json.dumps(settings, indent=2) + "\n")
    with (output / "schedule.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=jobs[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(jobs)

    counts = Counter()
    totals = defaultdict(set)
    invalid = 0
    with (
        (output / "runs.csv").open("w", newline="") as runs,
        (output / "coverage.csv").open("w", newline="") as coverage,
    ):
        curves = csv.writer(coverage, lineterminator="\n")
        curves.writerow(["trial", *Report._fields])
        for job in jobs:
            trial = job["trial"]
            file = job["file"]
            result, events = measure(
                binary,
                args.corpus,
                inputs[file],
                job["strategy"],
                job["seed"],
                args.max_tests,
                args.seconds,
                args.memory_mib,
                output / "logs" / f"{trial}.log",
            )
            row = job | result
            if trial == 1:
                writer = csv.DictWriter(runs, fieldnames=row, lineterminator="\n")
                writer.writeheader()
            curves.writerows((trial, *event) for event in events)
            coverage.flush()
            writer.writerow(row)
            runs.flush()
            counts[row["status"]] += 1
            if events:
                totals[file].add(row["total"])
            if row["issue"] not in ("", "partial_last_test"):
                invalid += 1
            print(f"{trial}/{len(jobs)} {file} {job['strategy']} {row['status']}", flush=True)

    inconsistent = [file for file, values in totals.items() if len(values) != 1]
    print(f"Outcomes: {dict(counts)}. Inconsistent denominators: {inconsistent}")
    expected = {"full", "test_limit", "timeout", "stopped"}
    return int(bool(invalid or inconsistent or counts.keys() - expected))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=Path("build/corpus"))
    parser.add_argument("--output", type=Path, default=Path("build/pilot"))
    parser.add_argument("--binary", default="p4testgen")
    parser.add_argument("--program", choices=PROGRAMS, help="Limit the pilot to one input")
    parser.add_argument("--seeds", type=int, choices=range(1, 11), default=3)
    parser.add_argument("--max-tests", type=int, default=64)
    parser.add_argument("--seconds", type=int, default=15)
    parser.add_argument("--memory-mib", type=int, default=2048)
    args = parser.parse_args()
    if min(args.max_tests, args.seconds, args.memory_mib) < 1:
        parser.error("All budgets must be positive")
    if args.output.exists():
        parser.error("Use a new output directory")
    binary = shutil.which(args.binary)
    if not binary or not shutil.which("prlimit"):
        parser.error("Both P4Testgen and prlimit are required")
    try:
        inputs = {r["file"]: r for r in verified_inputs(args.corpus)}
        if not inputs.keys() >= set(PROGRAMS):
            parser.error("Missing pilot inputs")
        return run(args, Path(binary).absolute(), inputs)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
