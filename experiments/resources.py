"""Measure the cost of uncapped PTF generation on the three historical inputs."""

import argparse
import csv
import json
import os
import platform
import shutil
from itertools import product
from pathlib import Path

from benchmarks.check import digest, verified_inputs
from benchmarks.prepare import REFERENCE

from . import archive_seeds
from .measure import Log, execute, outcome, ptf_ids
from .runner import machine_field

STRATEGIES = ("GREEDY_STATEMENT_SEARCH", "RANDOM_BACKTRACK", "DEPTH_FIRST")
HEADERS = ("core.p4", "v1model.p4", "pna.p4")


def schedule():
    seed = archive_seeds()[0]
    inputs = ("reference/" + suffix for suffix in REFERENCE)
    return [
        {"trial": i, "file": name, "strategy": strategy, "seed": seed}
        for i, (name, strategy) in enumerate(product(inputs, STRATEGIES), 1)
    ]


def command(binary, row, job, headers, folder, memory_mib):
    # Match the artifact's Table 6 flags. Zero removes the generator's test counter limit.
    return [
        "prlimit",
        "--core=0",
        f"--as={memory_mib * 2**20}",
        "--",
        binary,
        "--target",
        row["target"],
        "--arch",
        row["arch"],
        f"-I{headers}",
        "--test-backend",
        "PTF",
        "--seed",
        str(job["seed"]),
        "--print-performance-report",
        "--max-tests",
        "0",
        "--out-dir",
        folder,
        "--path-selection",
        job["strategy"],
        "--stop-metric",
        "MAX_NODE_COVERAGE",
        "--track-coverage",
        "STATEMENTS",
        row["file"],
    ]


def check_output(log, ids, seed, interrupted):
    """Both zero-based and one-based generators can skip test numbers."""
    if log.seeds != [seed % 2**32]:
        return "seed_mismatch" if log.seeds else "missing_seed"
    previous, covered = -1, 0
    for event in log.reports:
        if event.test_id <= previous:
            return "invalid_id"
        if event.total != log.reports[0].total or not covered <= event.covered <= event.total:
            return "invalid_counts"
        previous, covered = event.test_id, event.covered
    numbers = [event.test_id for event in log.reports]
    if numbers == ids:
        return ""
    if interrupted and numbers and numbers[:-1] == ids:
        return "partial_last_test"
    return "ptf_mismatch"


def run_trial(corpus, folder, job, cmd, seconds):
    folder.mkdir()
    log = Log()
    path = folder / "generator.log"
    with path.open("xb") as stream:
        code, timeout, elapsed, usage = execute(cmd, corpus, seconds, log, stream)
    try:
        ids = ptf_ids(folder)
        issue = check_output(log, ids, job["seed"], timeout or code != 0)
    except ValueError as exc:
        ids, issue = [], str(exc)
    events = log.reports[: len(ids)] if issue in ("", "partial_last_test") else []
    files = [f for f in folder.iterdir() if f.is_file()]
    row = {
        **job,
        "effective_seed": log.seeds[0] if len(log.seeds) == 1 else None,
        "status": outcome(log, code, timeout, issue, None),
        "issue": issue,
        "exit_code": code,
        "elapsed_ns": elapsed,
        "user_s": usage.ru_utime,
        "system_s": usage.ru_stime,
        "peak_rss_kib": usage.ru_maxrss,
        "ptf_bytes": sum(f.stat().st_size for f in files if f.suffix == ".py"),
        "log_bytes": path.stat().st_size,
        "trial_bytes": sum(f.stat().st_size for f in files),
        "warnings": log.warnings,
        "support_diagnostic": int(log.unsupported),
        "reports": len(log.reports),
        "ptf_tests": len(ids),
        "matched": len(events),
        "first_report_ns": events[0].observed_ns if events else None,
        "covered": events[-1].covered if events else None,
        "total": events[-1].total if events else None,
    }
    if "profile" in job:
        row["allocation_diagnostic"] = int(log.memory_error)
    return row, events


def disposable_ptf(folder, row):
    """Keep incomplete or unexpected output for inspection."""
    if row["issue"] or not row["matched"]:
        return None
    if row["status"] not in ("full", "stopped", "timeout", "memory_error"):
        return None
    path = folder / Path(row["file"]).with_suffix(".py").name
    if path.is_file() and not path.is_symlink() and path.stat().st_size == row["ptf_bytes"]:
        return path
    return None


def environment(corpus, binary, headers):
    return {
        "p4testgen_sha256": digest(binary),
        "header_sha256": {name: digest(headers / name) for name in HEADERS},
        "manifest_sha256": digest(corpus / "manifest.csv"),
        "kernel": platform.release(),
        "python": platform.python_version(),
        "cpu": machine_field("/proc/cpuinfo", "model name"),
        "memory": machine_field("/proc/meminfo", "MemTotal"),
    }


def run(corpus, binary, headers, output, seconds, memory_mib, discard_ptf=False):
    inputs = {row["file"]: row for row in verified_inputs(corpus)}
    settings = {
        "study": "resource-pilot",
        "max_tests": 0,
        "seconds": seconds,
        "address_space_mib": memory_mib,
        "discard_ptf": discard_ptf,
        **environment(corpus, binary, headers),
    }
    return run_series(corpus, binary, headers, output, inputs, schedule(), settings)


def run_series(corpus, binary, headers, output, inputs, jobs, settings):
    """Write the assignment first and retain the matched trace of every process."""
    seconds = settings["seconds"]
    discard_ptf = settings["discard_ptf"]
    output.mkdir(parents=True)
    (output / "settings.json").write_text(json.dumps(settings, indent=2) + "\n")
    with (output / "schedule.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=jobs[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(jobs)

    failed = False
    totals = {}
    with (
        (output / "runs.csv").open("w", newline="") as runs,
        (output / "coverage.csv").open("w", newline="") as coverage,
    ):
        curves = csv.writer(coverage, lineterminator="\n")
        curves.writerow(["trial", "test_id", "observed_ns", "covered", "total"])
        for job in jobs:
            number, name = job["trial"], job["file"]
            folder = output / str(number)
            memory_mib = job.get("address_space_mib") or settings["address_space_mib"]
            cmd = command(binary, inputs[name], job, headers, folder, memory_mib)
            row, events = run_trial(corpus, folder, job, cmd, seconds)
            early = row["status"] == "timeout" and row["elapsed_ns"] < seconds * 10**9
            row["timeout_before_limit"] = int(early)
            valid_total = bool(events) and totals.setdefault(name, row["total"]) == row["total"]
            disposable = (
                disposable_ptf(folder, row) if discard_ptf and valid_total and not early else None
            )
            row["ptf_sha256"] = digest(disposable) if disposable else ""
            if number == 1:
                writer = csv.DictWriter(runs, fieldnames=row, lineterminator="\n")
                writer.writeheader()
            curves.writerows((number, *event) for event in events)
            coverage.flush()
            writer.writerow(row)
            runs.flush()
            if disposable:
                os.fsync(coverage.fileno())
                os.fsync(runs.fileno())
                disposable.unlink()
            if row["status"] not in ("full", "stopped", "timeout") or row["issue"] not in (
                "",
                "partial_last_test",
            ):
                failed = True
            if not valid_total or early:
                failed = True
            print(number, name, job["strategy"], row["status"], row["issue"], flush=True)
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=Path("build/corpus"))
    parser.add_argument("--headers", type=Path, help="Include directory for this binary")
    parser.add_argument("--binary", default="p4testgen")
    parser.add_argument("--output", type=Path, default=Path("build/resources"))
    parser.add_argument("--seconds", type=int, default=3600)
    parser.add_argument("--memory-mib", type=int, default=4096)
    parser.add_argument(
        "--discard-ptf",
        action="store_true",
        help="Remove verified PTF files after saving their digests and trial records",
    )
    args = parser.parse_args()
    if args.memory_mib < 1 or not 1 <= args.seconds <= 3600:
        parser.error("Use a positive address space limit and 1 to 3600 seconds")
    binary = shutil.which(args.binary)
    if not binary or not shutil.which("prlimit"):
        parser.error("P4Testgen and prlimit are required")
    if args.output.exists():
        parser.error("Use a new output directory")
    if os.getenv("GC_INITIAL_HEAP_SIZE") or os.getenv("GC_MAXIMUM_HEAP_SIZE"):
        parser.error("Unset the optional garbage collector heap overrides")
    try:
        return run(
            args.corpus.resolve(),
            Path(binary).absolute(),
            (args.headers or args.corpus / "p4include").resolve(),
            args.output.resolve(),
            args.seconds,
            args.memory_mib,
            args.discard_ptf,
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
