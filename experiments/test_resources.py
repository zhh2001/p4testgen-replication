import csv
import hashlib
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import archive_seeds, resources
from .measure import Log


class ResourceTests(unittest.TestCase):
    def test_table_six_pilot(self):
        inputs = ["reference/" + name for name in resources.REFERENCE]
        jobs = resources.schedule()
        self.assertEqual(len(jobs), 9)
        self.assertEqual([r["trial"] for r in jobs], list(range(1, 10)))
        self.assertEqual({r["seed"] for r in jobs}, {archive_seeds()[0]})
        for i, name in enumerate(inputs):
            block = jobs[3 * i : 3 * i + 3]
            self.assertEqual({r["file"] for r in block}, {name})
            self.assertEqual([r["strategy"] for r in block], list(resources.STRATEGIES))
        row = {"target": "dpdk", "arch": "pna", "file": inputs[-1]}
        args = resources.command("p4testgen", row, jobs[-1], "inc", "out", 4096)
        self.assertIn("--print-performance-report", args)
        self.assertIn("--as=4294967296", args)
        for key, expected in [
            ("--test-backend", "PTF"),
            ("--max-tests", "0"),
            ("--stop-metric", "MAX_NODE_COVERAGE"),
            ("--track-coverage", "STATEMENTS"),
            ("--target", "dpdk"),
            ("--arch", "pna"),
        ]:
            self.assertEqual(args[args.index(key) + 1], expected)

    def test_identifiers_and_interruption(self):
        log = Log()
        log.read(b"============ Program seed 7 =============", 1)
        for number in (0, 3, 1010):
            log.read(f"=== Test {number}: Nodes covered: 1 (299/300) ===".encode(), 10)
        check = resources.check_output
        self.assertEqual(check(log, [0, 3, 1010], 7 + 2**32, False), "")
        self.assertEqual(check(log, [0, 3], 7, True), "partial_last_test")
        self.assertEqual(check(log, [0, 3], 7, False), "ptf_mismatch")
        self.assertEqual(check(log, [0, 1010], 7, True), "ptf_mismatch")
        self.assertEqual(check(log, [0], 7, True), "ptf_mismatch")
        self.assertEqual(check(log, [0, 3, 1010], 8, False), "seed_mismatch")
        log.read(b"=== Test 1010: Nodes covered: 1 (299/300) ===", 12)
        self.assertEqual(check(log, [], 7, False), "invalid_id")

    def test_invalid_coverage_cannot_be_paired(self):
        for counts in ("2/4", "4/6", "5/4"):
            with self.subTest(counts=counts):
                log = Log()
                log.read(b"=== Program seed 1 ===", 1)
                log.read(b"=== Test 1: Nodes covered: 0.75 (3/4) ===", 2)
                log.read(f"=== Test 2: Nodes covered: 1 ({counts}) ===".encode(), 3)
                self.assertEqual(resources.check_output(log, [1, 2], 1, False), "invalid_counts")

    def test_run_measures_files_and_integer_counts(self):
        script = r"""
import sys
from pathlib import Path
folder = Path(sys.argv[1])
print("=== Program seed 7 ===")
print("=== Test 0: Nodes covered: 1 (299/300) ===")
(folder / "input.py").write_text("class Test0(AbstractTest):\n    self.runTestImpl()\n")
(folder / "input_perf.csv").write_bytes(b"performance")
"""
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "1"
            cmd = [sys.executable, "-c", script, str(out)]
            row, events = resources.run_trial(root, out, {"seed": 7}, cmd, 5)
            self.assertEqual(len(events), 1)
            self.assertEqual(row["status"], "stopped")
            self.assertEqual(row["covered"], 299)
            self.assertEqual(row["total"], 300)
            self.assertEqual(row["ptf_bytes"], (out / "input.py").stat().st_size)
            self.assertEqual(row["trial_bytes"], row["ptf_bytes"] + row["log_bytes"] + 11)

    def test_cleanup_requires_verified_regular_output(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            row = {"file": "reference/example.p4", "matched": 1, "issue": "", "ptf_bytes": 1}
            ptf = folder / "example.py"
            ptf.write_bytes(b"x")
            for status in ("full", "stopped", "timeout", "memory_error"):
                self.assertEqual(resources.disposable_ptf(folder, row | {"status": status}), ptf)
            row["status"] = "full"
            for change in (
                {"issue": "ptf_mismatch"},
                {"matched": 0},
                {"status": "tool_error"},
                {"ptf_bytes": 2},
                {"file": "different.p4"},
            ):
                self.assertIsNone(resources.disposable_ptf(folder, row | change))
            target = ptf.rename(folder / "target")
            ptf.symlink_to(target)
            self.assertIsNone(resources.disposable_ptf(folder, row))

    def test_only_short_timeout_fails_the_duration_check(self):
        def timed_out(corpus, folder, job, cmd, seconds):
            folder.mkdir()
            (folder / "pins_middleblock.py").write_bytes(b"x")
            row = {
                **job,
                "status": "timeout",
                "issue": "",
                "matched": 1,
                "total": 2,
                "elapsed_ns": seconds * 10**9 + job["trial"] - 2,
                "ptf_bytes": 1,
            }
            return row, [(1, 100, 1, 2)]

        jobs = resources.schedule()[:2]
        inputs = [{"file": jobs[0]["file"], "target": "bmv2", "arch": "v1model"}]
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("manifest.csv", *resources.HEADERS):
                (root / name).touch()
            out = root / "run"
            with (
                patch.object(resources, "verified_inputs", return_value=inputs),
                patch.object(resources, "schedule", return_value=jobs),
                patch.object(resources, "run_trial", side_effect=timed_out),
                redirect_stdout(StringIO()),
            ):
                code = resources.run(
                    root, Path(sys.executable), root, out, 5, 4096, discard_ptf=True
                )
            self.assertEqual(code, 1)
            with (out / "runs.csv").open() as stream:
                self.assertEqual(
                    [r["timeout_before_limit"] for r in csv.DictReader(stream)], ["1", "0"]
                )
            self.assertEqual(list(out.glob("*/*.py")), [out / "1" / "pins_middleblock.py"])

    def test_failure_keeps_completed_tests_and_later_trials(self):
        script = r"""
import sys
from pathlib import Path
folder = Path(sys.argv[sys.argv.index("--out-dir") + 1])
seed = int(sys.argv[sys.argv.index("--seed") + 1])
print(f"=== Program seed {seed % 2**32} ===")
if folder.name == "3":
    print("=== Test 0: Nodes covered: 0.25 (1/4) ===")
else:
    print("=== Test 0: Nodes covered: 0.5 (1/2) ===")
ptf = folder / Path(sys.argv[-1]).with_suffix(".py").name
ptf.write_text("class Test0(AbstractTest):\n    self.runTestImpl()\n")
if folder.name == "1":
    print("=== Test 1: Nodes covered: 1 (2/2) ===")
    print("std::bad_alloc")
    sys.exit(1)
"""
        inputs = [
            {"file": "reference/" + name, "target": "bmv2", "arch": "v1model"}
            for name in resources.REFERENCE
        ]
        command = resources.command

        def substitute(*args):
            return [sys.executable, "-c", script, *command(*args)]

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("manifest.csv", *resources.HEADERS):
                (root / name).touch()
            out = root / "run"
            with (
                patch.object(resources, "verified_inputs", return_value=inputs),
                patch.object(resources, "command", side_effect=substitute),
                redirect_stdout(StringIO()),
            ):
                code = resources.run(
                    root, Path(sys.executable), root, out, 5, 4096, discard_ptf=True
                )
            self.assertEqual(code, 1)
            with (out / "runs.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 9)
            self.assertEqual(rows[0]["status"], "memory_error")
            self.assertEqual(rows[0]["issue"], "partial_last_test")
            self.assertEqual(rows[0]["covered"], "1")
            self.assertTrue(all(r["status"] == "stopped" for r in rows[1:]))
            retained = out / "1" / "pins_middleblock.py"
            self.assertEqual(set(out.glob("*/*.py")), {retained, out / "3" / retained.name})
            self.assertEqual(len(list(out.glob("*/generator.log"))), 9)
            self.assertFalse(rows[0]["ptf_sha256"])
            expected = hashlib.sha256(retained.read_bytes()).hexdigest()
            self.assertFalse(rows[2]["ptf_sha256"])
            self.assertTrue(all(r["ptf_sha256"] == expected for r in [rows[1], *rows[3:]]))
            with (out / "coverage.csv").open() as stream:
                self.assertEqual(
                    [r["trial"] for r in csv.DictReader(stream)], [r["trial"] for r in rows]
                )
