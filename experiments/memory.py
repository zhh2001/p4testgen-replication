"""Run one frozen series of paired DASH address space limits."""

import argparse
import json
import os
import platform
import shutil
from pathlib import Path

from benchmarks.check import digest, verified_inputs

from . import resources
from .extension import DASH, MEMORY_SECONDS, PROFILES, PROTOCOL, memory_design
from .runner import machine_field

ARTIFACT_BINARY = "a6f41d3e5135170ecf8019522cd6b951d29fb4aa969d82a26e77ea1cb2f6560e"


def memory_controller():
    """Read the process's own cgroup, including a private container namespace."""
    root = Path("/sys/fs/cgroup")
    for line in Path("/proc/self/cgroup").read_text().splitlines():
        _, controllers, relative = line.split(":", 2)
        if ".." in Path(relative).parts:
            continue
        if not controllers:
            group = root / relative.lstrip("/")
            limit = group / "memory.max"
            if limit.is_file():
                values = {"limit_bytes": limit.read_text().strip()}
                if (group / "memory.events").is_file():
                    for row in (group / "memory.events").read_text().splitlines():
                        key, value = row.split()
                        if key in ("oom", "oom_kill"):
                            values[key] = int(value)
                return values
        elif "memory" in controllers.split(","):
            limit = root / "memory" / relative.lstrip("/") / "memory.limit_in_bytes"
            if limit.is_file():
                return {"limit_bytes": limit.read_text().strip()}
    return {"limit_bytes": None}


def run(profile, corpus, binary, headers, output, discard_ptf):
    if os.getenv("GC_INITIAL_HEAP_SIZE") or os.getenv("GC_MAXIMUM_HEAP_SIZE"):
        raise ValueError("Unset the optional garbage collector heap overrides")
    jobs = memory_design(profile)
    inputs = {row["file"]: row for row in verified_inputs(corpus)}
    env = resources.environment(corpus, binary, headers)
    if (env["p4testgen_sha256"] == ARTIFACT_BINARY) != (profile == "artifact"):
        raise ValueError("Executable does not match the requested profile")
    for name, checksum in env["header_sha256"].items():
        if checksum != digest(corpus / "p4include" / name):
            raise ValueError(f"Header mismatch: {name}")
    settings = {
        "study": "extension-v1",
        "profile": profile,
        "order_seed": "extension-v1/memory/" + profile,
        "protocol_sha256": digest(PROTOCOL),
        "program_sha256": inputs[DASH]["sha256"],
        "max_tests": 0,
        "seconds": MEMORY_SECONDS,
        "discard_ptf": discard_ptf,
        "system": platform.system(),
        "machine": platform.machine(),
        "swap": machine_field("/proc/meminfo", "SwapTotal"),
        "cgroup_before": memory_controller(),
        **env,
    }
    result = resources.run_series(corpus, binary, headers, output, inputs, jobs, settings)
    (output / "cgroup_after.json").write_text(json.dumps(memory_controller(), indent=2) + "\n")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=PROFILES)
    parser.add_argument("--corpus", type=Path, default=Path("build/corpus"))
    parser.add_argument("--binary", default="p4testgen")
    parser.add_argument("--headers", type=Path)
    parser.add_argument("--discard-ptf", action="store_true", help="Delete verified test files")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    binary = shutil.which(args.binary)
    if not binary or not shutil.which("prlimit"):
        parser.error("P4Testgen and prlimit are required")
    if args.output.exists():
        parser.error("Use a new output directory")
    try:
        return run(
            args.profile,
            args.corpus.resolve(),
            Path(binary).absolute(),
            (args.headers or args.corpus / "p4include").resolve(),
            args.output.resolve(),
            args.discard_ptf,
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
