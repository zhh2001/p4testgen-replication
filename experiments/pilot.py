"""Run a serial, blocked resource pilot on eight pinned inputs."""

import argparse
import shutil
import sys
from pathlib import Path

from benchmarks.check import verified_inputs

from . import archive_seeds
from .runner import blocked_order, run_batch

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
    return blocked_order(seeds, programs, ORDER_SEED)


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
    }
    return run_batch(args.corpus, output, inputs, binary, jobs, settings)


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
