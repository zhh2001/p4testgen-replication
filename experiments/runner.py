"""Serial execution and recording for blocked generation experiments."""

import csv
import json
import platform
import random
from collections import Counter, defaultdict
from itertools import product

from benchmarks.check import STRATEGIES, digest

from .measure import Report, measure


def blocked_order(seeds, programs, order_seed):
    rng = random.Random(order_seed)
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


def run_batch(corpus, output, inputs, binary, jobs, settings):
    settings = settings | {
        "manifest_sha256": digest(corpus / "manifest.csv"),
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
                corpus,
                inputs[file],
                job["strategy"],
                job["seed"],
                settings["max_tests"],
                settings["seconds"],
                settings["address_space_mib"],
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
