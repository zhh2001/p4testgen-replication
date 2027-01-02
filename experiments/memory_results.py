"""Verify and summarize paired DASH measurements without pooling generator builds."""

import argparse
import csv
import gzip
import json
import re
import shutil
from collections import Counter
from pathlib import Path

from benchmarks.check import digest

from . import archive_seeds
from .extension import LIMITS, MEMORY_SECONDS, PROTOCOL, memory_design
from .measure import MEMORY_ERROR, Log, Report, outcome
from .memory import ARTIFACT_BINARY

DEADLINE_NS = MEMORY_SECONDS * 10**9
FILES = (
    "cgroup_after.json",
    "coverage.csv.gz",
    "diagnostics.csv",
    "runs.csv",
    "schedule.csv",
    "settings.json",
)
MESSAGES = ("bad_alloc", "out_of_memory", "cannot_allocate_memory", "memory_exhausted")
PAIR_RESULTS = ("both", "lower_only", "higher_only", "neither", "indeterminate")
HEADERS = {
    "core.p4": "018966c13f0d09bb50cba850c793d1e2add1413e623fbdf61d435b616513ee4b",
    "v1model.p4": "2a368745b075c6abb94b5307773c8ef0cc51be79dceb99e3c939de6b599c7630",
    "pna.p4": "d902fbda8dbcfac094ae98853b6268f1d8d81c2f05637668ad1413343a65ae41",
}


def checksums(folder):
    return "".join(f"{digest(folder / name)}  {name}\n" for name in FILES)


def check_design(folder):
    packed = (folder / "coverage.csv.gz").exists()
    if packed == (folder / "coverage.csv").exists():
        raise ValueError("Expected one plain or compressed coverage file")
    sums = folder / "SHA256SUMS"
    if packed and (not sums.is_file() or sums.read_text() != checksums(folder)):
        raise ValueError("Missing or incorrect memory package checksums")
    settings = json.loads((folder / "settings.json").read_text())
    profile = settings["profile"]
    jobs = memory_design(profile)
    expected = {
        "study": "extension-v1",
        "order_seed": "extension-v1/memory/" + profile,
        "protocol_sha256": digest(PROTOCOL),
        "program_sha256": "88362b34fb592972f87b842fb87dabf65416ea680ef5779866020dc1bafc3db3",
        "manifest_sha256": "e4e626fe14dd291078e97689b3c9244c4d9750ed8858b6b0642f9a0514a04768",
        "header_sha256": HEADERS,
        "max_tests": 0,
        "seconds": MEMORY_SECONDS,
    }
    for key, value in expected.items():
        if settings.get(key) != value:
            raise ValueError(f"{profile}: unexpected {key}")
    binary = settings["p4testgen_sha256"]
    if not re.fullmatch("[a-f0-9]{64}", binary) or (binary == ARTIFACT_BINARY) != (
        profile == "artifact"
    ):
        raise ValueError("Incorrect generator profile")
    after = json.loads((folder / "cgroup_after.json").read_text())
    if settings["cgroup_before"]["limit_bytes"] != after["limit_bytes"]:
        raise ValueError("Control group memory limit changed")
    frozen = {
        name: sha
        for sha, name in (
            line.split() for line in PROTOCOL.with_suffix(".sha256").read_text().splitlines()
        )
    }
    if digest(folder / "schedule.csv") != frozen[f"memory-{profile}.csv"]:
        raise ValueError("Unexpected memory schedule")
    return jobs, packed


def classify(row):
    """Count only documented allocation failures within the observation window."""
    status = row["status"]
    elapsed = int(row["elapsed_ns"])
    code = int(row["exit_code"])
    if row["issue"] not in ("", "partial_last_test"):
        return "indeterminate", row["issue"]
    if status == "timeout":
        if elapsed < DEADLINE_NS or code != -9:
            return "indeterminate", "deadline_mismatch"
        if int(row["allocation_diagnostic"]):
            return "indeterminate", "timeout_with_diagnostic"
        return "non_event", ""
    if elapsed >= DEADLINE_NS:
        return "indeterminate", "exit_at_or_after_deadline"
    if code < 0:
        return "indeterminate", "signal"
    if status == "memory_error" and code and int(row["allocation_diagnostic"]):
        return "failure", ""
    if status in ("full", "stopped") and not code:
        return "non_event", ""
    return "indeterminate", status


def read_trace(row, data):
    """Validate completed test positions, including zero-based and skipped test IDs."""
    n = int(row["matched"])
    reports = int(row["reports"])
    tests = int(row["ptf_tests"])
    issue, status = row["issue"], row["status"]
    code, elapsed = int(row["exit_code"]), int(row["elapsed_ns"])
    if not 0 <= n <= min(tests, reports) or elapsed <= 0 or int(row["peak_rss_kib"]) < 0:
        raise ValueError("Invalid counts or process measurements")
    if int(row["timeout_before_limit"]) != (status == "timeout" and elapsed < DEADLINE_NS):
        raise ValueError("Incorrect deadline flag")
    if issue in ("", "partial_last_test"):
        if int(row["effective_seed"]) != int(row["seed"]) % 2**32:
            raise ValueError("Unexpected logged seed")
        if n != tests or reports != n + bool(issue) or (issue and not code):
            raise ValueError("Inconsistent report and PTF counts")
    elif n or status in ("full", "stopped"):
        raise ValueError("Invalid output treated as verified")
    previous = Report(-1, 0, 0, int(row["total"] or 0))
    events = []
    for pos in range(n):
        record = next(data, None)
        if not record or len(record) != 5 or record[0] != row["trial"]:
            raise ValueError("Missing or misassigned report")
        event = Report(*map(int, record[1:]))
        if (
            event.test_id <= previous.test_id
            or not previous.observed_ns <= event.observed_ns <= elapsed
        ):
            raise ValueError("Invalid report order or time")
        if previous.total != event.total or not previous.covered <= event.covered <= event.total:
            raise ValueError("Invalid node counts")
        if not pos and event.observed_ns != int(row["first_report_ns"]):
            raise ValueError("Incorrect first report time")
        previous = event
        events.append(event)
    if n and previous.covered != int(row["covered"]):
        raise ValueError("Incorrect final coverage")
    if not n and any(row[k] for k in ("first_report_ns", "covered", "total")):
        raise ValueError("Unexpected summary without a trace")
    if status in ("full", "stopped") and (
        code
        or not n
        or not previous.total
        or (status == "full") != (previous.covered == previous.total)
    ):
        raise ValueError("Inconsistent successful exit")
    if status in ("unsupported", "tool_error") and not code:
        raise ValueError("Missing error exit")
    if status in ("invalid_output", "no_nodes", "no_test") and code:
        raise ValueError("Unexpected error exit")
    if status not in (
        "timeout",
        "full",
        "stopped",
        "no_nodes",
        "no_test",
        "unsupported",
        "tool_error",
        "invalid_output",
        "memory_error",
    ):
        raise ValueError("Unknown status")
    diagnostic = int(row["allocation_diagnostic"])
    if diagnostic not in (0, 1) or (
        status != "timeout" and (status == "memory_error") != bool(code and diagnostic)
    ):
        raise ValueError("Inconsistent allocation diagnostic")
    return events


def log_counts(folder, row, events):
    """Validate raw logs and retain counts of diagnostic phrases without local paths."""
    log = Log()
    messages = Counter()
    sigsegv_after_allocation = False
    path = folder / row["trial"] / "generator.log"
    with path.open("rb") as stream:
        for line in stream:
            log.read(line, 0)
            if match := MEMORY_ERROR.search(line):
                messages[match[0].decode("ascii").lower().replace(" ", "_")] += 1
            elif messages and b"Compiler Bug: Exiting with SIGSEGV" in line:
                sigsegv_after_allocation = True
    if log.warnings != int(row["warnings"]) or len(log.reports) != int(row["reports"]):
        raise ValueError("Log counts differ from the recorded totals")
    if any(r._replace(observed_ns=0) != log.reports[i] for i, r in enumerate(events)):
        raise ValueError("Log and trace disagree")
    if row["issue"] in ("", "partial_last_test") and log.seeds != [int(row["effective_seed"])]:
        raise ValueError("Log and run seeds disagree")
    status = outcome(log, int(row["exit_code"]), row["status"] == "timeout", row["issue"], None)
    if status != row["status"]:
        raise ValueError("Log and outcome disagree")
    return {
        "trial": row["trial"],
        **{key: messages[key] for key in MESSAGES},
        "sigsegv_after_allocation": int(sigsegv_after_allocation),
    }


def trials(folder):
    jobs, packed = check_design(folder)
    if packed:
        with (folder / "diagnostics.csv").open(newline="") as stream:
            diagnostics = list(csv.DictReader(stream))
        if len(diagnostics) != len(jobs):
            raise ValueError("Expected one diagnostic record per trial")
    with (
        (folder / "runs.csv").open(newline="") as runs,
        gzip.open(folder / "coverage.csv.gz", "rt", newline="")
        if packed
        else (folder / "coverage.csv").open(newline="") as trace,
    ):
        data = csv.reader(trace)
        if next(data, None) != ["trial", *Report._fields]:
            raise ValueError("Unexpected coverage header")
        for job, row in zip(jobs, csv.DictReader(runs), strict=True):
            if any(row[k] != str(v) for k, v in job.items()):
                raise ValueError(f"Unexpected assignment at trial {job['trial']}")
            events = read_trace(row, data)
            diag = diagnostics[job["trial"] - 1] if packed else log_counts(folder, row, events)
            values = [int(diag[k]) for k in MESSAGES]
            if (
                diag["trial"] != row["trial"]
                or min(values) < 0
                or any(values) != int(row["allocation_diagnostic"])
                or not 0
                <= int(diag["sigsegv_after_allocation"])
                <= int(row["allocation_diagnostic"])
            ):
                raise ValueError(f"Incorrect diagnostics at trial {job['trial']}")
            yield row, [(r.covered, r.total) for r in events], diag
        if next(data, None) is not None:
            raise ValueError("Unexpected extra reports")


def compare_pair(first, second):
    """Align by completed-test position, independently of the generator's numeric IDs."""
    (low, left), (high, right) = sorted(
        (first, second), key=lambda item: int(item[0]["address_space_mib"])
    )
    if low["profile"] != high["profile"] or low["seed"] != high["seed"]:
        raise ValueError("Pair spans builds or seeds")
    if (int(low["address_space_mib"]), int(high["address_space_mib"])) != LIMITS:
        raise ValueError("Pair must contain both address space limits")
    a, b = low["outcome"], high["outcome"]
    if "indeterminate" in (a, b):
        result = "indeterminate"
    elif a == b:
        result = "both" if a == "failure" else "neither"
    else:
        result = "lower_only" if a == "failure" else "higher_only"
    shared = min(len(left), len(right))
    mismatch = next((i for i in range(shared) if left[i] != right[i]), None)
    comparable = result != "indeterminate"
    covered_delta = None
    if comparable and shared and left[-1][1] == right[-1][1] > 0:
        covered_delta = right[-1][0] - left[-1][0]
    return {
        "profile": low["profile"],
        "group": low["group"],
        "seed": low["seed"],
        "first_mib": first[0]["address_space_mib"],
        "lower_trial": low["trial"],
        "higher_trial": high["trial"],
        "lower_outcome": a,
        "higher_outcome": b,
        "pair_result": result,
        "matched_delta": len(right) - len(left) if comparable else None,
        "covered_delta": covered_delta,
        "shared_tests": shared,
        "equal_prefix_tests": shared if mismatch is None else mismatch,
        "first_difference": None if mismatch is None else mismatch + 1,
    }


def analyze(folders):
    trial_rows, pairs, summary = [], [], []
    seen = set()
    for folder in folders:
        previous = None
        for row, counts, _ in trials(folder):
            profile = row["profile"]
            if profile in seen:
                raise ValueError(f"Repeated series: {profile}")
            group = "exploratory" if int(row["seed"]) == archive_seeds()[0] else "primary"
            event, reason = classify(row)
            record = {"profile": profile, "group": group}
            for key in (
                "trial",
                "seed",
                "address_space_mib",
                "status",
                "issue",
                "exit_code",
                "allocation_diagnostic",
                "elapsed_ns",
                "peak_rss_kib",
                "ptf_tests",
                "matched",
                "covered",
                "total",
            ):
                record[key] = row[key]
            record.update(outcome=event, reason=reason)
            trial_rows.append(record)
            if previous is None:
                previous = record, counts
            else:
                pairs.append(compare_pair(previous, (record, counts)))
                previous = None
        seen.add(profile)
        for group in ("primary", "exploratory"):
            tally = Counter(
                p["pair_result"] for p in pairs if p["profile"] == profile and p["group"] == group
            )
            summary.append(
                {
                    "profile": profile,
                    "group": group,
                    "pairs": tally.total(),
                    "determinate": tally.total() - tally["indeterminate"],
                    **{name: tally[name] for name in PAIR_RESULTS},
                }
            )
    return {"trials": trial_rows, "pairs": pairs, "summary": summary}


def write_csv(path, rows):
    with path.open("x", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def pack(folder, output):
    if not (folder / "coverage.csv").is_file():
        raise ValueError("Pack a raw series with its generator logs")
    diagnostics = [diag for _, _, diag in trials(folder)]
    output.mkdir(parents=True)
    for name in ("settings.json", "cgroup_after.json", "schedule.csv", "runs.csv"):
        shutil.copyfile(folder / name, output / name)
    with (
        (folder / "coverage.csv").open("rb") as stream,
        (output / "coverage.csv.gz").open("xb") as target,
        gzip.GzipFile(filename="", mode="wb", fileobj=target, mtime=0) as archive,
    ):
        shutil.copyfileobj(stream, archive)
    write_csv(output / "diagnostics.csv", diagnostics)
    (output / "SHA256SUMS").write_text(checksums(output))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("analyze", "pack"))
    parser.add_argument("folders", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new output directory")
    try:
        if args.action == "pack":
            if len(args.folders) != 1:
                parser.error("Package one build at a time")
            pack(args.folders[0], args.output)
            return
        tables = analyze(args.folders)
        args.output.mkdir(parents=True)
        for name, rows in tables.items():
            write_csv(args.output / f"{name}.csv", rows)
        print(
            f"Verified {len(tables['trials'])} trials in {len(tables['pairs'])} pairs. See {args.output}"
        )
    except (KeyError, OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
