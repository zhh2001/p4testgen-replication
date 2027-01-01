"""Measure one local P4Testgen process and check its PTF output on Linux."""

import os
import re
import signal
import subprocess
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Timer
from time import monotonic_ns
from typing import NamedTuple

from benchmarks.check import generation_command, generation_env

SEED = re.compile(rb"^=+ Program seed (\d+) =+")
COUNT = re.compile(rb"^=+ Test (\d+): (?:Nodes covered: \S+ \((\d+)/(\d+)\)|No coverable nodes) =+")
CLASS = re.compile(rb"^class Test(\d+)\(AbstractTest\):")
MEMORY_ERROR = re.compile(
    rb"bad_alloc|out of memory|cannot allocate memory|memory exhausted", re.IGNORECASE
)
UNSUPPORTED = re.compile(
    rb"unsupported|unimplemented|not (?:fully )?implemented|not supported", re.IGNORECASE
)


class Report(NamedTuple):
    test_id: int
    observed_ns: int
    covered: int
    total: int


class Log:
    def __init__(self):
        self.seeds = []
        self.reports = []
        self.warnings = 0
        self.unsupported = False
        self.unsupported_error = False
        self.memory_error = False

    def read(self, line, elapsed_ns):
        if match := COUNT.match(line):
            number, covered, total = map(int, match.groups(b"0"))
            self.reports.append(Report(number, elapsed_ns, covered, total))
        elif match := SEED.match(line):
            self.seeds.append(int(match[1]))
        else:
            self.warnings += b"warning:" in line
            if UNSUPPORTED.search(line):
                self.unsupported = True
                if b"error:" in line or line.startswith(b"Unimplemented P4Testgen support:"):
                    self.unsupported_error = True
            self.memory_error |= bool(MEMORY_ERROR.search(line))


def ptf_ids(folder):
    """Read only completed test classes. A timeout can leave a partial class."""
    files = list(folder.glob("*.py"))
    if len(files) > 1:
        raise ValueError("multiple_ptf_files")
    ids = []
    current = None
    if files:
        with files[0].open("rb") as stream:
            for line in stream:
                if match := CLASS.match(line):
                    if current is not None:
                        raise ValueError("incomplete_class")
                    current = int(match[1])
                elif line.strip() == b"self.runTestImpl()" and current is not None:
                    ids.append(current)
                    current = None
    return ids


def validate(log, ids, seed, limit, interrupted):
    if log.seeds != [seed % 2**32]:
        return "seed_mismatch" if log.seeds else "missing_seed"
    previous = 0
    covered = 0
    for event in log.reports:
        # Aborted test attempts can consume an ID without producing a test.
        if not previous < event.test_id <= limit:
            return "invalid_id"
        if event.total != log.reports[0].total or not covered <= event.covered <= event.total:
            return "invalid_counts"
        previous, covered = event.test_id, event.covered
    expected = [r.test_id for r in log.reports]
    if ids != expected:
        if interrupted and ids == expected[:-1]:
            return "partial_last_test"
        return "ptf_mismatch"
    return ""


def outcome(log, code, timeout, issue, limit):
    if timeout:
        return "timeout"
    if code:
        if log.memory_error:
            return "memory_error"
        if log.unsupported_error:
            return "unsupported"
        return "tool_error"
    if issue:
        return "invalid_output"
    if not log.reports:
        return "no_test"
    last = log.reports[-1]
    if not last.total:
        return "no_nodes"
    if last.covered == last.total:
        return "full"
    return "test_limit" if last.test_id == limit else "stopped"


def execute(command, root, seconds, log, stream):
    """Drain both output streams while a timer enforces the process group deadline."""
    timed_out = False

    def kill_group():
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)

    def expire():
        nonlocal timed_out
        timed_out = True
        kill_group()

    start = monotonic_ns()
    with subprocess.Popen(
        command,
        cwd=root,
        env=generation_env(),
        start_new_session=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    ) as process:
        timer = Timer(max(0, seconds - (monotonic_ns() - start) / 1e9), expire)
        timer.start()
        try:
            for line in process.stdout:
                log.read(line, monotonic_ns() - start)
                stream.write(line)
            # wait4 returns this child's peak RSS, independent of earlier trials.
            _, status, usage = os.wait4(process.pid, 0)
            elapsed = monotonic_ns() - start
            process.returncode = os.waitstatus_to_exitcode(status)
        finally:
            timer.cancel()
            timer.join()
            if process.returncode is None:
                kill_group()
    return process.returncode, timed_out, elapsed, usage


def measure(binary, root, row, strategy, seed, limit, seconds, memory_mib, log_path):
    log = Log()
    with TemporaryDirectory() as folder, log_path.open("xb") as stream:
        command = ["prlimit", "--core=0", f"--as={memory_mib * 2**20}", "--"]
        command += generation_command(binary, row, strategy, seed, limit, folder)
        code, timeout, elapsed, usage = execute(command, root, seconds, log, stream)
        try:
            ids = ptf_ids(Path(folder))
            issue = validate(log, ids, seed, limit, timeout or code != 0)
        except ValueError as exc:
            ids, issue = [], str(exc)

    events = log.reports[: len(ids)] if issue in ("", "partial_last_test") else []
    result = {
        "effective_seed": log.seeds[0] if len(log.seeds) == 1 else None,
        "status": outcome(log, code, timeout, issue, limit),
        "issue": issue,
        "exit_code": code,
        "elapsed_ns": elapsed,
        "user_s": usage.ru_utime,
        "system_s": usage.ru_stime,
        "peak_rss_kib": usage.ru_maxrss,
        "warnings": log.warnings,
        "support_diagnostic": int(log.unsupported),
        "reports": len(log.reports),
        "ptf_tests": len(ids),
        "matched": len(events),
        "first_report_ns": events[0].observed_ns if events else None,
        "covered": events[-1].covered if events else None,
        "total": events[-1].total if events else None,
    }
    return result, events
