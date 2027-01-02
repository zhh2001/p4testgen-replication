"""Validate the frozen assignments and per-process records before releasing test files."""

import csv
import gzip
import json
import signal
from pathlib import Path

from benchmarks.check import digest

from . import hour
from .hour_trial import OUTPUT, TrialLog, command, expected_limits
from .measure import Report, outcome

DEADLINE = hour.SECONDS * 10**9
VALID = {"", "partial_last_test"}


def read(path):
    return json.loads(path.read_text())


def verify_plan(root):
    plan = root / "plan"
    sums = hour.PROTOCOL.with_suffix(".sha256").read_text()
    if (plan / "SHA256SUMS").read_text() != sums:
        raise ValueError("Unexpected plan manifest")
    for entry in sums.splitlines():
        expected, name = entry.split()
        if digest(plan / name) != expected:
            raise ValueError(f"Altered plan: {name}")
    if read(plan / "settings.json") != hour.settings():
        raise ValueError("Incorrect protocol or settings")
    jobs = hour.schedule()
    with (plan / "schedule.csv").open(newline="") as stream:
        for row, job in zip(csv.DictReader(stream), jobs, strict=True):
            if row != {key: str(v) for key, v in job.items()}:
                raise ValueError("Schedule differs from the assignment")
    return jobs


def verify_environment(env):
    settings = hour.settings()
    if env["settings"] != settings or env["limits"] != expected_limits(settings):
        raise ValueError("Unexpected measurement environment")
    if set(env["programs"]) != set(hour.PROGRAMS):
        raise ValueError("Missing program digests")


def classify(row):
    """Separate a verified completion, competing stops and unknown outcomes."""
    if row["issue"] not in VALID:
        return "indeterminate", row["issue"]
    if row["first_full"] is not None and row["first_full"] != row["matched"]:
        return "indeterminate", "stop_rule"
    code, elapsed, timer = row["exit_code"], row["elapsed_ns"], row["timer_ns"]
    killed = row["after"]["oom_kill"] > 0
    if timer is not None:
        if not DEADLINE <= timer <= elapsed or code != -signal.SIGKILL:
            return "indeterminate", "timer_mismatch"
        if killed or row["allocation_error"] or row["file_error"]:
            return "indeterminate", "competing_stops"
        return "timeout", ""
    if elapsed > DEADLINE:
        return "indeterminate", "late_exit"
    if killed:
        if code == -signal.SIGKILL:
            return "oom_kill", ""
        return "indeterminate", "unexpected_oom"
    if code == -signal.SIGXFSZ or (code and row["file_error"]):
        return "file_limit", ""
    if code and row["allocation_error"]:
        return "allocation_error", ""
    if code < 0:
        return "indeterminate", "signal"
    return row["status"], ""


def verify_trace(folder, row, job):
    log = TrialLog()
    with gzip.open(folder / "generator.log.gz", "rb") as stream:
        for line in stream:
            log.read(line, 0)
    seed = log.seeds[0] if len(log.seeds) == 1 else None
    fields = {
        "effective_seed": seed,
        "warnings": log.warnings,
        "reports": len(log.reports),
        "allocation_error": log.memory_error,
        "file_error": log.file_error,
        "status": outcome(log, row["exit_code"], row["timer_ns"] is not None, row["issue"], None),
    }
    if any(row[k] != v for k, v in fields.items()):
        raise ValueError("Process record disagrees with the generator log")
    n = row["matched"]
    if not 0 <= n <= len(log.reports):
        raise ValueError("Invalid matched count")
    if row["issue"] in VALID:
        partial = bool(row["issue"])
        if seed != job["seed"] % 2**32 or n != row["ptf_tests"] or row["reports"] != n + partial:
            raise ValueError("Unexpected seed or number of reports")
        if not n <= row["timestamps"] <= row["reports"] or (partial and not row["exit_code"]):
            raise ValueError("Unexplained partial test")
        if n and (not row["ptf_sha256"] or row["ptf_bytes"] <= 0):
            raise ValueError("Missing PTF digest or size")
    elif n:
        raise ValueError("Unverified trace used as evidence")
    previous = -1
    time = covered = 0
    total = row["total"]
    first = None
    with gzip.open(folder / "coverage.csv.gz", "rt", newline="") as stream:
        records = csv.reader(stream)
        if next(records, None) != list(Report._fields):
            raise ValueError("Unexpected coverage header")
        for i, (record, raw) in enumerate(zip(log.reports[:n], records, strict=True), 1):
            ident, ns, k, den = map(int, raw)
            if (ident, k, den) != (record.test_id, record.covered, record.total):
                raise ValueError(f"Disagreement with report {i}")
            if ident <= previous or not time <= ns <= row["elapsed_ns"]:
                raise ValueError(f"Invalid test order or timestamp at position {i}")
            if total != den or not covered <= k <= den:
                raise ValueError(f"Invalid node counts at position {i}")
            previous, time, covered = ident, ns, k
            if k == den > 0 and first is None:
                first = i
    if (
        first != row["first_full"]
        or (covered if n else None) != row["covered"]
        or (not n and total is not None)
    ):
        raise ValueError("Inconsistent coverage summary")


def verify_trial(folder, job, env):
    row = read(folder / "record.json")
    files = row["files"]
    if not {"start.json", "generator.log.gz", "coverage.csv.gz"} <= files.keys():
        raise ValueError("Missing trial files")
    for name, expected in files.items():
        p = folder / name
        if (
            Path(name).name != name
            or p.is_symlink()
            or p.stat().st_size != expected["bytes"]
            or digest(p) != expected["sha256"]
        ):
            raise ValueError(f"Incorrect file or checksum: {name}")
    start = read(folder / "start.json")
    if (
        start["environment"] != env
        or start["job"] != job
        or start["command"] != list(map(str, command(job, OUTPUT)))
    ):
        raise ValueError("Trial differs from the assignment")
    if start["before"]["oom_kill"] or start["before"]["oom"]:
        raise ValueError("Control group not fresh")
    if any(row["after"][k] < v for k, v in start["before"].items()):
        raise ValueError("Control group counter decreased")
    if row["elapsed_ns"] <= 0 or row["peak_rss_kib"] < 0:
        raise ValueError("Invalid process measurement")
    verify_trace(folder, row, job)
    return row


def disposable(folder, job, row):
    """Check the whole output again before removing this trial's PTF only."""
    path = folder / Path(job["file"]).with_suffix(".py").name
    if (
        classify(row)[0]
        not in {"full", "timeout", "stopped", "allocation_error", "oom_kill", "file_limit"}
        or not row["matched"]
    ):
        return None
    if path.is_symlink() or not path.is_file() or path.stat().st_size != row["ptf_bytes"]:
        raise ValueError("Missing or unexpected test file")
    if digest(path) != row["ptf_sha256"]:
        raise ValueError("PTF changed after validation")
    return path


def verified_record(root, job, env):
    """Read one finalized slot, allowing a recorded interruption without a trace."""
    index = job["trial"]
    folder = root / f"{index:03}"
    sealed = read(root / f"{index:03}.done.json")
    if sealed["trial"] != index:
        raise ValueError("Mismatched trial record")
    if not sealed["record_sha256"]:
        start = read(folder / "start.json")
        if (
            sealed["reason"] != "worker_interrupted"
            or sealed["outcome"] != "indeterminate"
            or start["job"] != job
            or start["environment"] != env
        ):
            raise ValueError("Unexpected missing measurement")
        return None
    if sealed["record_sha256"] != digest(folder / "record.json") or sealed["worker_exit"] != 0:
        raise ValueError("Trial record changed after verification")
    row = verify_trial(folder, job, env)
    if classify(row) != (sealed["outcome"], sealed["reason"]):
        raise ValueError("Trial result changed after verification")
    return row


def finalized(root, jobs):
    """Only the first unfinished assignment may have any partial output."""
    count = 0
    for job in jobs:
        number = job["trial"]
        done = (root / f"{number:03}.done.json").is_file()
        if done and number == count + 1:
            count += 1
        elif done or (
            number > count + 1
            and ((root / f"{number:03}.cid.json").exists() or (root / f"{number:03}").exists())
        ):
            raise ValueError("Out-of-order trial records")
    return count
