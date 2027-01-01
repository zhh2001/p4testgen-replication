import csv
import io
import signal
import sys
import unittest
from argparse import Namespace
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from benchmarks.check import STRATEGIES
from experiments import archive_seeds, measure, pilot, runner


class MeasurementTests(unittest.TestCase):
    def setUp(self):
        self.log = measure.Log()
        self.log.read(b"============ Program seed 3626764237 =============", 100)
        self.seed = archive_seeds()[0]

    def test_schedule_blocks_and_effective_seeds(self):
        seeds = archive_seeds()[:3]
        jobs = pilot.schedule(seeds)
        self.assertEqual(len(jobs), 72)
        self.assertEqual(jobs, pilot.schedule(seeds))
        self.assertEqual(len({s % 2**32 for s in archive_seeds()}), 10)
        blocks = set()
        for start in range(0, len(jobs), 3):
            end = start + 3
            block = jobs[start:end]
            self.assertEqual({j["strategy"] for j in block}, set(STRATEGIES))
            pairs = {(j["file"], j["seed"]) for j in block}
            self.assertEqual(len(pairs), 1)
            blocks.update(pairs)
        self.assertEqual(len(blocks), 24)

    def test_effective_seed_and_exact_counts(self):
        self.log.read(b"============ Test 1: Nodes covered: 1 (299/300) ============", 200)
        self.log.read(b"============ Test 3: Nodes covered: 1 (300/300) ============", 300)
        self.assertEqual(measure.validate(self.log, [1, 3], self.seed, 3, False), "")
        self.assertEqual(measure.validate(self.log, [1, 3], 1, 3, False), "seed_mismatch")
        self.assertEqual(measure.outcome(self.log, 0, False, "", 3), "full")
        self.log.reports.pop()
        self.assertEqual(measure.outcome(self.log, 0, False, "", 3), "stopped")
        self.assertEqual(measure.outcome(self.log, 0, False, "", 1), "test_limit")

    def test_invalid_counts_and_ids(self):
        first = measure.Report(1, 1000, 2, 4)
        for number, covered, total in [(1, 3, 4), (3, 3, 4), (2, 1, 4), (2, 3, 5), (2, 5, 4)]:
            self.log.reports = [first, measure.Report(number, 2000, covered, total)]
            self.assertTrue(measure.validate(self.log, [1, number], self.seed, 2, False))

    def test_partial_output_after_interruption(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "case.py").write_text(
                "class Test1(AbstractTest):\n        self.runTestImpl()\n"
                "class Test2(AbstractTest):\n"
            )
            ids = measure.ptf_ids(root)
        self.assertEqual(ids, [1])
        self.log.reports = [measure.Report(1, 5, 1, 2), measure.Report(2, 8, 2, 2)]
        self.assertEqual(measure.validate(self.log, ids, self.seed, 2, True), "partial_last_test")
        self.assertEqual(measure.validate(self.log, ids, self.seed, 2, False), "ptf_mismatch")
        self.assertEqual(measure.outcome(self.log, -9, True, "partial_last_test", 2), "timeout")

    def test_no_test_and_no_coverable_nodes(self):
        self.assertEqual(measure.outcome(self.log, 0, False, "", 1), "no_test")
        self.log.read(b"============ Test 1: No coverable nodes ============", 200)
        self.assertEqual(self.log.reports[0].total, 0)
        self.assertEqual(measure.outcome(self.log, 0, False, "", 1), "no_nodes")

    def test_warning_does_not_diagnose_failure(self):
        self.log.read(b"warning: Ingress parser exception handler not fully implemented", 200)
        self.assertEqual(measure.outcome(self.log, -9, False, "", 1), "tool_error")
        self.log.read(b"Unimplemented P4Testgen support: extern", 300)
        self.assertEqual(measure.outcome(self.log, 1, False, "", 1), "unsupported")
        self.log.read(b"std::bad_alloc", 400)
        self.assertEqual(measure.outcome(self.log, 1, False, "", 1), "memory_error")

    def test_process_deadline(self):
        command = [sys.executable, "-c", "import time; time.sleep(15)"]
        code, timed_out, elapsed, usage = measure.execute(
            command, Path.cwd(), 0.1, self.log, io.BytesIO()
        )
        self.assertTrue(timed_out)
        self.assertEqual(code, -signal.SIGKILL)
        self.assertGreater(elapsed, 0)
        self.assertGreater(usage.ru_maxrss, 0)

    def test_inconsistent_denominators_preserve_all_trials(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            program = pilot.PROGRAMS[0]
            binary = root / "manifest.csv"
            binary.write_text("fixture")
            args = Namespace(
                corpus=root,
                program=program,
                seeds=1,
                seconds=15,
                max_tests=1,
                memory_mib=2048,
                output=root / "results",
            )
            results = [
                (
                    {"status": "test_limit", "issue": "", "total": total},
                    [measure.Report(1, 200, 1, total)],
                )
                for total in (4, 5, 4)
            ]
            with (
                patch.object(runner, "measure", side_effect=results),
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(pilot.run(args, binary, {program: {}}), 1)
            for name in ("schedule.csv", "runs.csv", "coverage.csv"):
                with (args.output / name).open() as stream:
                    self.assertEqual([r["trial"] for r in csv.DictReader(stream)], ["1", "2", "3"])
