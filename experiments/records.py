"""Verify trial identities and coverage traces before computing any contrasts."""

import csv
import gzip
import json

from benchmarks import external, families
from benchmarks.check import digest

from .extension import project_design
from .measure import Report
from .study import TEST_LIMIT, TIME_LIMIT, batches, design

USABLE = {"full", "test_limit", "stopped", "timeout"}
OTHER = {"no_nodes", "no_test", "invalid_output", "tool_error", "memory_error", "unsupported"}
PACKAGE_FILES = ("coverage.csv.gz", "diagnostics.csv", "runs.csv", "settings.json")
FAILURE_LABELS = {
    "unsupported": {
        "extern_clone3",
        "extern_mark_to_drop",
        "extern_recirculate",
        "extern_truncate",
        "other_extern",
        "other_unsupported",
    },
    "tool_error": {"type_error", "not_found", "internal_error", "other_tool_error"},
    "memory_error": {"allocation_error"},
}


def verify_failures(folder):
    """Require one diagnostic label per failed generator process in trial order."""
    with (
        (folder / "runs.csv").open(newline="") as runs,
        (folder / "failures.csv").open(newline="") as labels,
    ):
        failed = (r for r in csv.DictReader(runs) if r["status"] in FAILURE_LABELS)
        reader = csv.reader(labels)
        if next(reader, None) != ["trial", "diagnostic"]:
            raise ValueError("Unexpected failure header")
        for run, (trial, label) in zip(failed, reader, strict=True):
            if trial != run["trial"] or label not in FAILURE_LABELS[run["status"]]:
                raise ValueError(f"Unexpected failure diagnostic at trial {trial}")


def verify_package(folder, *, batch=None):
    """Check the exported files. Local runs have no checksum manifest."""
    sums = folder / "SHA256SUMS"
    if not sums.exists():
        if (folder / "coverage.csv.gz").exists():
            raise ValueError(f"{folder}: missing SHA256SUMS for compressed measurements")
        return
    files = (*PACKAGE_FILES, "failures.csv") if batch == "projects" else PACKAGE_FILES
    expected = {}
    for line in sums.read_text().splitlines():
        checksum, name = line.split()
        if name not in files or name in expected:
            raise ValueError(f"Unexpected checksum entry: {name}")
        expected[name] = checksum
    for name in files:
        if name not in expected or digest(folder / name) != expected[name]:
            raise ValueError(f"{folder}: missing or incorrect checksum for {name}")
    if batch == "projects":
        verify_failures(folder)


def checked_design(folder):
    settings = json.loads((folder / "settings.json").read_text())
    batch = settings["batch"]
    verify_package(folder, batch=batch)
    if batch == "projects":
        expected, jobs = project_design()
        if expected["projects_sha256"] != external.ROSTER_SHA256:
            raise ValueError("Project roster checksum mismatch")
        expected["manifest_sha256"] = external.CHECKS["manifest.csv"]
    else:
        groups = batches(families.frozen())
        if batch not in groups:
            raise ValueError(f"Not a fixed-budget measurement batch: {batch}")
        expected, jobs = design(batch, groups[batch])
        checksums = families.CATALOG.with_name("checksums.sha256")
        pinned = {
            name: sha for sha, name in (line.split() for line in checksums.read_text().splitlines())
        }
        expected["manifest_sha256"] = pinned["manifest.csv"]
    for key, value in expected.items():
        if settings.get(key) != value:
            raise ValueError(f"{folder}: unexpected {key}")
    if not (folder / "coverage.csv.gz").exists():
        with (folder / "schedule.csv").open(newline="") as stream:
            for job, row in zip(jobs, csv.DictReader(stream), strict=True):
                if row != {key: str(value) for key, value in job.items()}:
                    raise ValueError(f"{folder}: schedule mismatch at trial {job['trial']}")
    return settings, jobs


def early_timeout(row):
    return row["status"] == "timeout" and int(row["elapsed_ns"]) < TIME_LIMIT * 10**9


def check_trial(row, events, *, batch=None):
    """Distinguish measured failures from inconsistencies introduced after recording."""
    status, issue = row["status"], row["issue"]
    code = int(row["exit_code"])
    elapsed = int(row["elapsed_ns"])
    if status not in USABLE | OTHER or elapsed <= 0 or int(row["peak_rss_kib"]) < 0:
        raise ValueError("Invalid status or process measurement")
    if status == "timeout" and (code != -9 or (batch != "projects" and early_timeout(row))):
        raise ValueError("Inconsistent deadline or exit code")
    if status in {"full", "stopped", "test_limit", "no_nodes", "no_test"} and code:
        raise ValueError("Unexpected nonzero exit")
    if status in {"memory_error", "tool_error", "unsupported"} and not code:
        raise ValueError("Missing error exit")
    if issue not in ("", "partial_last_test"):
        if events or status in {"full", "test_limit", "stopped"}:
            raise ValueError("Unverified output treated as valid")
        return False
    if int(row["effective_seed"]) != int(row["seed"]) % 2**32:
        raise ValueError("Seed mismatch")
    if issue and not code:
        raise ValueError("Partial output without interruption")
    if len(events) != int(row["ptf_tests"]) or len(events) + bool(issue) != int(row["reports"]):
        raise ValueError("PTF and report counts disagree")
    if not events:
        if status in {"full", "test_limit", "stopped", "no_nodes"} or row["total"]:
            raise ValueError("Missing coverage events")
        return False

    previous_id = previous_ns = covered = 0
    for event in events:
        if not previous_id < event.test_id <= TEST_LIMIT:
            raise ValueError("Invalid test order")
        if not previous_ns <= event.observed_ns <= elapsed:
            raise ValueError("Invalid observation time")
        if event.total != events[0].total or not covered <= event.covered <= event.total:
            raise ValueError("Invalid coverage trajectory")
        previous_id, previous_ns, covered = event.test_id, event.observed_ns, event.covered
    total = events[0].total
    if (events[0].observed_ns, covered, total) != (
        int(row["first_report_ns"]),
        int(row["covered"]),
        int(row["total"]),
    ):
        raise ValueError("Trace disagrees with run summary")
    if not code:
        expected = "test_limit" if previous_id == TEST_LIMIT else "stopped"
        if covered == total:
            expected = "full" if total else "no_nodes"
        if status != expected:
            raise ValueError("Inconsistent terminal status")
    return status in USABLE and total > 0 and not early_timeout(row)


def trials(folder, jobs, *, batch=None):
    """Stream one trace at a time, in the order fixed before execution."""
    plain = folder / "coverage.csv"
    packed = folder / "coverage.csv.gz"
    if plain.exists() == packed.exists():
        raise ValueError("Expected one plain or compressed coverage table")
    with (
        (folder / "runs.csv").open(newline="") as runs,
        plain.open(newline="") if plain.exists() else gzip.open(packed, "rt", newline="") as data,
    ):
        trace = csv.reader(data)
        if next(trace, None) != ["trial", *Report._fields]:
            raise ValueError("Unexpected coverage header")
        for job, row in zip(jobs, csv.DictReader(runs), strict=True):
            if any(row[key] != str(value) for key, value in job.items()):
                raise ValueError(f"Unexpected assignment at trial {job['trial']}")
            events = []
            size = int(row["matched"])
            if not 0 <= size <= TEST_LIMIT:
                raise ValueError("Invalid matched count")
            for _ in range(size):
                raw = next(trace, None)
                if not raw or raw[0] != row["trial"] or len(raw) != 5:
                    raise ValueError(f"Missing or misassigned event at trial {row['trial']}")
                events.append(Report(*map(int, raw[1:])))
            try:
                usable = check_trial(row, events, batch=batch)
            except ValueError as exc:
                raise ValueError(f"Trial {job['trial']}: {exc}") from exc
            yield row, events, usable
        if next(trace, None) is not None:
            raise ValueError("Unexpected extra events")
