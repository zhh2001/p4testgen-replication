"""Check P4Testgen compatibility. No generated test is executed."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
from itertools import product
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


STRATEGIES = ("DEPTH_FIRST", "RANDOM_BACKTRACK", "GREEDY_STATEMENT_SEARCH")
SEED = 1
TIMEOUT = 30


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def verified_inputs(root):
    # Verify the catalogs before using their paths or invoking the compiler.
    with Path(__file__).with_name("checksums.sha256").open() as lines:
        for line in lines:
            expected, name = line.split()
            if digest(root / name) != expected:
                raise ValueError(f"Catalog checksum mismatch: {name}")
    for name, column in [("headers.csv", "path"), ("manifest.csv", "file")]:
        with (root / name).open(encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream):
                if digest(root / row[column]) != row["sha256"]:
                    raise ValueError(f"Input checksum mismatch: {row[column]}")
                if column == "file":
                    yield row


def inspect_output(log, output):
    # The PTF comment rounds fractions to two significant digits.
    if f"Program seed {SEED} " not in log:
        return "seed_mismatch", "", ""
    files = list(output.glob("*.py"))
    if not files:
        return "no_test", "", ""
    if len(files) != 1:
        return "unexpected_ptf", "", ""
    classes = re.findall(rb"^class Test(\d+)\(AbstractTest\):", files[0].read_bytes(), re.M)
    if classes != [b"1"]:
        return "unexpected_ptf", "", ""
    if "Test 1: No coverable nodes" in log:
        return "no_nodes", 0, 0
    match = re.search(r"Test 1: Nodes covered: \S+ \((\d+)/(\d+)\)", log)
    if not match:
        return "missing_counts", "", ""
    covered, total = map(int, match.groups())
    if not 0 <= covered <= total or total == 0:
        return "invalid_counts", covered, total
    return "generated", covered, total


def generation_command(binary, row, strategy, seed, max_tests, output):
    return [
        binary, "--target", row["target"], "--arch", row["arch"],
        "--test-backend", "PTF", "--max-tests", str(max_tests), "--seed", str(seed),
        "--track-coverage", "STATEMENTS", "--stop-metric", "MAX_NODE_COVERAGE",
        "--path-selection", strategy, "--out-dir", output, "-Ip4include", row["file"],
    ]


def generation_env():
    env = dict(os.environ, LC_ALL="C")
    env.pop("P4C_16_INCLUDE_PATH", None)
    return env


def probe(binary, root, row, strategy):
    with TemporaryDirectory() as tmp:
        command = generation_command(binary, row, strategy, SEED, 1, tmp)
        try:
            run = subprocess.run(
                command, cwd=root, env=generation_env(), timeout=TIMEOUT,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            )
        except subprocess.TimeoutExpired as exc:
            return "timeout", "", "", "", exc.stdout or b""
        if run.returncode:
            return "tool_error", "", "", run.returncode, run.stdout
        result = inspect_output(run.stdout.decode(errors="replace"), Path(tmp))
        return *result, run.returncode, run.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=Path("build/corpus"))
    parser.add_argument("--output", type=Path, default=Path("build/check"))
    parser.add_argument("--binary", default="p4testgen")
    parser.add_argument("--all", action="store_true", help="Check every distinct input")
    parser.add_argument("--jobs", type=int, default=1, help="Concurrent checks")
    args = parser.parse_args()
    binary = shutil.which(args.binary)
    if not binary:
        parser.error(f"Cannot find executable: {args.binary}")
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    binary = Path(binary).absolute()
    try:
        programs = list(verified_inputs(args.corpus))
    except (ValueError, OSError) as exc:
        parser.error(f"{exc}. Prepare the corpus again in an empty directory.")
    if not args.all:
        programs = [p for p in programs if p["cohort"] == "reference"]
    if args.output.exists() and (not args.output.is_dir() or any(args.output.iterdir())):
        parser.error("Use a new or empty output directory")
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "binary.sha256").write_text(digest(binary) + "  p4testgen\n")
    cases = list(product(programs, STRATEGIES))
    counts = Counter()

    def check(case):
        return probe(binary, args.corpus, *case)

    with (args.output / "checks.csv").open("w", newline="", encoding="utf-8", buffering=1) as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["file", "strategy", "seed", "status", "covered", "total", "exit_code"])
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            for (row, strategy), result in zip(cases, pool.map(check, cases), strict=True):
                status, covered, total, code, log = result
                counts[status] += 1
                writer.writerow([row["file"], strategy, SEED, status, covered, total, code])
                if status != "generated":
                    path = args.output / "logs" / strategy / (row["file"] + ".log")
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(log)
    print(f"{len(cases)} checks: {dict(counts)}. See {args.output / 'checks.csv'}")
    return 0 if counts["generated"] == len(cases) else 1


if __name__ == "__main__":
    sys.exit(main())
