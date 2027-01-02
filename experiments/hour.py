"""Freeze the Table 6 one-hour assignments and check the three public inputs."""

import argparse
import csv
import hashlib
import json
import random
import zipfile
from itertools import permutations
from pathlib import Path

from benchmarks.check import STRATEGIES, digest, verified_inputs
from benchmarks.prepare import HISTORICAL, REFERENCE, SAMPLES

from . import archive_seeds
from .memory import ARTIFACT_BINARY
from .memory_results import HEADERS
from .overlap import PREFIX

PROTOCOL = Path(__file__).with_suffix(".md")
ORDER_SEED = "table6-v1/artifact"
SECONDS = 3600
ARCHIVE_SHA256 = "89b30ccc217c2b9b8e585aea5fb4cd97c977369f4927d2923d690ea2864f520a"
IMAGE = "sha256:1718e60dd3b96b9e742550e56feed6f352028e6e59ce47142eac562e98e2ce20"
PROGRAMS = {
    "pins_middleblock": "reference/pins/pins_middleblock.p4",
    "up4": "reference/omec/up4.p4",
    "dash-pipeline-pna": "reference/dash/dash-pipeline-pna-dpdk.p4",
}
INCLUDES = HEADERS | {
    "dpdk/pna.p4": "aa8c27b08fc9ed2c5ef4b6cf330450b7d340c90127a133b3505aa5384b91ce51"
}


def target(program):
    return ("dpdk", "pna") if program == "dash-pipeline-pna" else ("bmv2", "v1model")


def check_sources(archive, corpus):
    """Check input identity independently of the name used in the archived results."""
    if digest(archive) != ARCHIVE_SHA256:
        raise ValueError("Expected the full Zenodo 10014918 ZIP")
    inputs = {r["file"]: r for r in verified_inputs(corpus)}
    with zipfile.ZipFile(archive) as source:
        for program, file in PROGRAMS.items():
            row = inputs[file]
            relative = file.removeprefix("reference/")
            if (
                relative not in REFERENCE
                or row["revision"] != HISTORICAL
                or row["path"] != SAMPLES + relative
            ):
                raise ValueError(f"Unexpected historical input: {file}")
            if (row["target"], row["arch"]) != target(program):
                raise ValueError(f"Target mismatch: {file}")
            data = source.read(PREFIX + SAMPLES + relative)
            if data != (corpus / file).read_bytes():
                raise ValueError(f"Source mismatch: {file}")
        for name, expected in INCLUDES.items():
            file = "p4include/" + name
            data = source.read(PREFIX + file)
            if hashlib.sha256(data).hexdigest() != expected or data != (corpus / file).read_bytes():
                raise ValueError(f"Header mismatch: {name}")


def rotations(items):
    return [items[i:] + items[:i] for i in range(len(items))]


def schedule():
    """Balance strategies by position within programs and by order across programs."""
    rng = random.Random(ORDER_SEED)
    seeds = list(archive_seeds())
    rng.shuffle(seeds)
    programs = tuple(PROGRAMS)
    program_orders = list(permutations(programs))
    program_orders += rotations(rng.choice(program_orders)) + [rng.choice(program_orders)]
    rng.shuffle(program_orders)

    # Each program gets all six orders, three cyclic shifts and one extra order.
    # The extras complete the less frequent cycle across the three programs.
    first = rng.choice(list(permutations(STRATEGIES)))
    left, right = rotations(first), rotations(first[::-1])
    extras = right.copy()
    rng.shuffle(extras)
    cycles = [left, left, right]
    rng.shuffle(cycles)
    orders = {}
    for program, cycle, extra in zip(programs, cycles, extras, strict=True):
        orders[program] = list(permutations(STRATEGIES)) + cycle + [extra]
        rng.shuffle(orders[program])

    jobs = []
    for i, (seed, order) in enumerate(zip(seeds, program_orders, strict=True)):
        for j, program in enumerate(order):
            backend, arch = target(program)
            for strategy in orders[program][i]:
                jobs.append(
                    {
                        "trial": len(jobs) + 1,
                        "round": i + 1,
                        "block": 3 * i + j + 1,
                        "program": program,
                        "file": PROGRAMS[program],
                        "target": backend,
                        "arch": arch,
                        "seed": seed,
                        "strategy": strategy,
                    }
                )
    return jobs


def settings():
    return {
        "study": "table6-v1",
        "profile": "artifact",
        "order_seed": ORDER_SEED,
        "protocol_sha256": digest(PROTOCOL),
        "archive_sha256": ARCHIVE_SHA256,
        "image_id": IMAGE,
        "p4testgen_sha256": ARTIFACT_BINARY,
        "header_sha256": INCLUDES,
        "input_revision": HISTORICAL,
        "backend": "PTF",
        "track_coverage": "STATEMENTS",
        "stop_metric": "MAX_NODE_COVERAGE",
        "print_performance_report": True,
        "max_tests": 0,
        "seconds": SECONDS,
        "address_space_mib": None,
        "container_memory_mib": 5120,
        "container_swap_mib": 0,
        "file_limit_mib": 8192,
    }


def export(output):
    jobs = schedule()
    output.mkdir(parents=True)
    with (output / "schedule.csv").open("x", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=jobs[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(jobs)
    (output / "settings.json").write_text(json.dumps(settings(), indent=2) + "\n")
    sums = "".join(f"{digest(output / f)}  {f}\n" for f in ("schedule.csv", "settings.json"))
    (output / "SHA256SUMS").write_text(sums)
    if sums != PROTOCOL.with_suffix(".sha256").read_text():
        raise ValueError("Generated plan differs from the frozen schedule or settings")
    print(f"Verified {len(jobs)} assignments in {jobs[-1]['block']} blocks. No generator started.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Full study ZIP for the source check")
    parser.add_argument(
        "--corpus", type=Path, help="Prepared inputs for --archive (default: build/corpus)"
    )
    parser.add_argument("--output", type=Path, default=Path("build/hour-plan"))
    args = parser.parse_args()
    if args.corpus and not args.archive:
        parser.error("--corpus requires --archive for input verification")
    if args.output.exists():
        parser.error("Use a new output directory")
    try:
        if args.archive:
            check_sources(args.archive, args.corpus or Path("build/corpus"))
            print("Verified three historical programs and four headers against the archive.")
        export(args.output)
    except (KeyError, OSError, ValueError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
