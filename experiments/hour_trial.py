"""Measure one assigned generator inside the archived container."""

import argparse
import csv
import gzip
import hashlib
import json
import os
import platform
import resource
import signal
import subprocess
from contextlib import suppress
from pathlib import Path
from threading import Event, Thread
from time import monotonic_ns

from benchmarks.check import digest, generation_env, verified_inputs

from . import hour, resources
from .measure import CLASS, Log, Report, outcome
from .runner import machine_field

BINARY = Path("/usr/local/bin/p4testgen")
HEADERS = Path("/usr/local/share/p4c/p4include")
CORPUS = Path("/corpus")
OUTPUT = Path("/out")
CGROUP = Path("/sys/fs/cgroup")


def flush(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def save(path, data):
    """Publish one immutable checkpoint, including its directory entry."""
    tmp = path.with_suffix(".tmp")
    with tmp.open("w") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.link(tmp, path)
    tmp.unlink()
    flush(path.parent)


def limits():
    return {
        "memory_bytes": int((CGROUP / "memory.max").read_text()),
        "swap_bytes": int((CGROUP / "memory.swap.max").read_text()),
        "file_bytes": list(resource.getrlimit(resource.RLIMIT_FSIZE)),
        "core_bytes": list(resource.getrlimit(resource.RLIMIT_CORE)),
        "address_bytes": list(resource.getrlimit(resource.RLIMIT_AS)),
    }


def expected_limits(settings):
    return {
        "memory_bytes": settings["container_memory_mib"] * 2**20,
        "swap_bytes": settings["container_swap_mib"] * 2**20,
        "file_bytes": [settings["file_limit_mib"] * 2**20] * 2,
        "core_bytes": [0, 0],
        "address_bytes": [resource.RLIM_INFINITY] * 2,
    }


def events():
    return {
        k: int(v)
        for k, v in (line.split() for line in (CGROUP / "memory.events").read_text().splitlines())
    }


def environment():
    settings = hour.settings()
    actual = limits()
    if actual != expected_limits(settings):
        raise ValueError(f"Unexpected container limits: {actual}")
    if os.getenv("GC_INITIAL_HEAP_SIZE") or os.getenv("GC_MAXIMUM_HEAP_SIZE"):
        raise ValueError("Unexpected garbage collector override")
    if digest(BINARY) != settings["p4testgen_sha256"]:
        raise ValueError("Unexpected executable")
    for name, expected in settings["header_sha256"].items():
        if digest(HEADERS / name) != expected:
            raise ValueError(f"Unexpected header: {name}")
    inputs = {r["file"]: r["sha256"] for r in verified_inputs(CORPUS)}
    return {
        "limits": actual,
        "settings": settings,
        "programs": {p: inputs[file] for p, file in hour.PROGRAMS.items()},
        "cpu": machine_field("/proc/cpuinfo", "model name"),
        "kernel": platform.release(),
        "python": platform.python_version(),
        "machine": platform.machine(),
        "memory": machine_field("/proc/meminfo", "MemTotal"),
    }


def command(job, output):
    return [
        BINARY,
        "--target",
        job["target"],
        "--arch",
        job["arch"],
        f"-I{HEADERS}",
        "--test-backend",
        "PTF",
        "--seed",
        str(job["seed"]),
        "--print-performance-report",
        "--max-tests",
        "0",
        "--out-dir",
        output,
        "--path-selection",
        job["strategy"],
        "--stop-metric",
        "MAX_NODE_COVERAGE",
        "--track-coverage",
        "STATEMENTS",
        job["file"],
    ]


class TrialLog(Log):
    def __init__(self):
        super().__init__()
        self.file_error = False

    def read(self, line, elapsed_ns):
        super().read(line, elapsed_ns)
        if b"file too large" in line.lower():
            self.file_error = True


def execute(cmd, cwd, seconds, log, stream):
    """Enforce and measure the deadline with the same monotonic clock."""
    done = Event()
    fired = None

    def kill():
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)

    def watch():
        nonlocal fired
        while not done.is_set():
            elapsed = monotonic_ns() - start
            remaining = budget - elapsed
            if remaining <= 0:
                fired = elapsed
                kill()
                return
            done.wait(min(5, remaining / 1e9))

    env = generation_env()
    budget = seconds * 10**9
    start = monotonic_ns()
    with subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env,
        start_new_session=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    ) as process:
        watchdog = Thread(target=watch)
        watchdog.start()
        try:
            for line in process.stdout:
                log.read(line, monotonic_ns() - start)
                stream.write(line)
            _, status, usage = os.wait4(process.pid, 0)
            elapsed = monotonic_ns() - start
            process.returncode = os.waitstatus_to_exitcode(status)
        finally:
            done.set()
            watchdog.join()
            if process.returncode is None:
                kill()
    return {
        "exit_code": process.returncode,
        "timer_ns": fired,
        "elapsed_ns": elapsed,
        "peak_rss_kib": usage.ru_maxrss,
        "user_s": usage.ru_utime,
        "system_s": usage.ru_stime,
    }


def scan_ptf(path):
    """Keep the driver's timestamp count separate from complete PTF classes."""
    ids = []
    timestamps = 0
    current = None
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for line in stream:
            checksum.update(line)
            if b"Date generated" in line or b"date:" in line:
                timestamps += 1
            if match := CLASS.match(line):
                if current is not None:
                    raise ValueError("incomplete_class")
                current = int(match[1])
            elif current is not None and line.strip() == b"self.runTestImpl()":
                ids.append(current)
                current = None
    return ids, timestamps, checksum.hexdigest()


def trial_output(folder, job, log, run):
    files = list(folder.glob("*.py"))
    expected = folder / Path(job["file"]).with_suffix(".py").name
    ids, timestamps, checksum = [], 0, None
    issue = ""
    if files:
        if files != [expected] or expected.is_symlink() or not expected.is_file():
            issue = "unexpected_ptf"
        else:
            try:
                ids, timestamps, checksum = scan_ptf(expected)
            except ValueError as exc:
                issue = str(exc)
    issue = issue or resources.check_output(log, ids, job["seed"], bool(run["exit_code"]))
    if not issue and timestamps != len(ids):
        issue = "timestamp_mismatch"
    valid = issue in ("", "partial_last_test")
    matched = log.reports[: len(ids)] if valid else []
    record = {
        "issue": issue,
        "status": outcome(log, run["exit_code"], run["timer_ns"] is not None, issue, None),
        "effective_seed": log.seeds[0] if len(log.seeds) == 1 else None,
        "warnings": log.warnings,
        "allocation_error": log.memory_error,
        "file_error": log.file_error,
        "reports": len(log.reports),
        "ptf_tests": len(ids),
        "timestamps": timestamps,
        "ptf_sha256": checksum,
        "ptf_bytes": expected.stat().st_size if checksum else None,
        "matched": len(matched),
        "covered": matched[-1].covered if matched else None,
        "total": matched[-1].total if matched else None,
        "first_full": next((i for i, e in enumerate(matched, 1) if e.covered == e.total > 0), None),
    }
    return record, matched


def run(job, env, folder):
    cmd = command(job, folder)
    before = events()
    if before["oom_kill"] or before["oom"]:
        raise ValueError("Expected a fresh control group")
    save(
        folder / "start.json",
        {
            "job": job,
            "environment": env,
            "before": before,
            "available": machine_field("/proc/meminfo", "MemAvailable"),
            "command": list(map(str, cmd)),
        },
    )
    log = TrialLog()
    with gzip.open(folder / "generator.log.gz", "xb", compresslevel=1) as stream:
        result = execute(cmd, CORPUS, hour.SECONDS, log, stream)
    result["after"] = events()
    if limits() != env["limits"]:
        raise ValueError("Limits changed during execution")
    counts, matched = trial_output(folder, job, log, result)
    with gzip.open(folder / "coverage.csv.gz", "xt", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(Report._fields)
        writer.writerows(matched)
    files = {}
    for path in sorted(folder.iterdir()):
        if path.suffix == ".py":
            continue
        if not path.is_file() or path.is_symlink():
            raise ValueError("Unexpected output entry")
        flush(path)
        files[path.name] = {"bytes": path.stat().st_size, "sha256": digest(path)}
    save(folder / "record.json", result | counts | {"files": files})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trial", type=int)
    args = parser.parse_args()
    env = environment()
    if args.trial is None:
        print(json.dumps(env))
        return
    jobs = hour.schedule()
    if not 1 <= args.trial <= len(jobs):
        parser.error("Invalid trial number")
    if any(OUTPUT.iterdir()):
        parser.error("Expected a fresh container output directory")
    run(jobs[args.trial - 1], env, OUTPUT)


if __name__ == "__main__":
    main()
