"""Run one fixed-budget batch on the verified corpus."""

import argparse
import shutil
import sys
from collections import defaultdict
from pathlib import Path

from benchmarks import families
from benchmarks.check import digest, verified_inputs

from . import archive_seeds
from .runner import blocked_order, run_batch

PROTOCOL = Path(__file__).with_name("protocol.md")
TEST_LIMIT = 1000
TIME_LIMIT = 60
MEMORY_MIB = 3072
TEST_COUNTS = (10, 100, TEST_LIMIT)
SECONDS = (1, 10, TIME_LIMIT)
COMPILER_BATCHES = tuple(f"compiler-{i:02d}" for i in range(1, 13))


def batches(rows):
    """Keep a compiler family in one batch, irrespective of its size or outcomes."""
    groups = defaultdict(list)
    by_batch = {key: [] for key in ("tutorial", "versions", "linked", *COMPILER_BATCHES)}
    for row in rows:
        name, family = row["file"], row["family"]
        cohort = name.split("/", 1)[0]
        if cohort == "tutorial":
            by_batch["tutorial"].append(name)
        elif cohort in ("reference", "revision"):
            by_batch["versions"].append(name)
        elif family in families.PROJECTS:
            by_batch["linked"].append(name)
        else:
            groups[family].append(name)
    for key in sorted(groups, key=lambda name: (-len(groups[name]), name)):
        batch = min(COMPILER_BATCHES, key=lambda name: len(by_batch[name]))
        by_batch[batch].extend(groups[key])
    return by_batch


def design(batch, programs):
    order_seed = f"budget-v1/{batch}"
    settings = {
        "study": "budget-v1",
        "batch": batch,
        "order_seed": order_seed,
        "max_tests": TEST_LIMIT,
        "seconds": TIME_LIMIT,
        "address_space_mib": MEMORY_MIB,
        "protocol_sha256": digest(PROTOCOL),
        "families_sha256": digest(families.CATALOG),
    }
    jobs = blocked_order(archive_seeds(), sorted(programs), order_seed)
    return settings, jobs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    catalog = families.frozen()
    groups = batches(catalog)
    parser.add_argument("--batch", choices=groups, required=True)
    parser.add_argument("--corpus", type=Path, default=Path("build/corpus"))
    parser.add_argument("--binary", default="p4testgen")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = args.output or Path("build/study") / args.batch
    if output.exists():
        parser.error("Use a new output directory")
    binary = shutil.which(args.binary)
    if not binary or not shutil.which("prlimit"):
        parser.error("Both P4Testgen and prlimit are required")
    try:
        inputs = {row["file"]: row for row in verified_inputs(args.corpus)}
        if families.classify(args.corpus, inputs) != catalog:
            parser.error("Family assignments differ from the pinned table")
        settings, jobs = design(args.batch, groups[args.batch])
        return run_batch(args.corpus, output, inputs, Path(binary).absolute(), jobs, settings)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
