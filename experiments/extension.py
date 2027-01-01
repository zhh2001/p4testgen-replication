"""Export fixed schedules and check the external inputs on a local P4Testgen build."""

import argparse
import csv
import json
import os
import random
import shutil
from pathlib import Path

from benchmarks import external
from benchmarks.check import digest

from . import archive_seeds
from .runner import blocked_order, run_batch
from .study import MEMORY_MIB, TEST_LIMIT, TIME_LIMIT

PROTOCOL = Path(__file__).with_name("extension.md")
DASH = "reference/dash/dash-pipeline-pna-dpdk.p4"
PROFILES = ("current", "artifact")
LIMITS = (4096, 5120)
MEMORY_SECONDS = 600


def project_design(probe=False):
    files = sorted(row["file"] for row in external.catalog())
    name = "project-probe" if probe else "projects"
    settings = {
        "study": "extension-v1",
        "batch": name,
        "order_seed": "extension-v1/" + name,
        "max_tests": 1 if probe else TEST_LIMIT,
        "seconds": 30 if probe else TIME_LIMIT,
        "address_space_mib": MEMORY_MIB,
        "protocol_sha256": digest(PROTOCOL),
        "projects_sha256": digest(external.ROSTER),
        "sources_sha256": external.CHECKS["sources.csv"],
    }
    seeds = (1,) if probe else archive_seeds()
    return settings, blocked_order(seeds, files, settings["order_seed"])


def memory_design(profile):
    if profile not in PROFILES:
        raise ValueError("Unknown build profile")
    seeds = list(archive_seeds())
    rng = random.Random("extension-v1/memory/" + profile)
    rng.shuffle(seeds)
    # Balance which limit comes first within each build.
    orders = [LIMITS, LIMITS[::-1]] * (len(seeds) // 2)
    rng.shuffle(orders)
    jobs = []
    for seed, limits in zip(seeds, orders, strict=True):
        for limit in limits:
            jobs.append(
                {
                    "trial": len(jobs) + 1,
                    "profile": profile,
                    "file": DASH,
                    "seed": seed,
                    "strategy": "RANDOM_BACKTRACK",
                    "address_space_mib": limit,
                    "seconds": MEMORY_SECONDS,
                    "max_tests": 0,
                }
            )
    return jobs


def export(output):
    output.mkdir(parents=True)
    schedules = {}
    for probe in (True, False):
        settings, jobs = project_design(probe)
        batch = settings["batch"]
        (output / f"{batch}.json").write_text(json.dumps(settings, indent=2) + "\n")
        schedules[batch] = jobs
    for profile in PROFILES:
        schedules["memory-" + profile] = memory_design(profile)
    for name, jobs in schedules.items():
        with (output / f"{name}.csv").open("x", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=jobs[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(jobs)
        print(f"{name}: {len(jobs)} trials")
    sums = [f"{digest(p)}  {p.name}\n" for p in sorted(output.iterdir())]
    (output / "SHA256SUMS").write_text("".join(sums))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "project-probe", "projects"))
    parser.add_argument("--corpus", type=Path, default=Path("build/external"))
    parser.add_argument("--binary", default="p4testgen")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = args.output or Path("build") / args.action
    if output.exists():
        parser.error("Use a new output directory")
    try:
        if args.action == "plan":
            export(output)
            return 0
        binary = shutil.which(args.binary)
        if not binary or not shutil.which("prlimit"):
            parser.error("P4Testgen and prlimit are required")
        if os.getenv("GC_INITIAL_HEAP_SIZE") or os.getenv("GC_MAXIMUM_HEAP_SIZE"):
            parser.error("Unset garbage collector heap overrides")
        corpus = args.corpus.resolve()
        inputs = {
            row["file"]: row | {"file": external.disk_path(row["file"])}
            for row in external.verify(corpus)
        }
        settings, jobs = project_design(args.action == "project-probe")
        return run_batch(corpus, output, inputs, Path(binary).absolute(), jobs, settings)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
