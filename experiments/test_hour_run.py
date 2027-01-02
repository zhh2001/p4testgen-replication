import gzip
import io
import signal
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from . import hour
from . import hour_run as host
from . import hour_trial as trial
from . import hour_verify as verify


def fixture(**changes):
    return {
        "timer_ns": None,
        "exit_code": 0,
        "elapsed_ns": 100,
        "issue": "",
        "status": "full",
        "allocation_error": False,
        "file_error": False,
        "after": {"oom_kill": 0},
        "first_full": 2,
        "matched": 2,
    } | changes


class Outcomes(unittest.TestCase):
    def test_assignments_keep_driver_flags(self):
        for job in hour.schedule():
            args = trial.command(job, trial.OUTPUT)
            self.assertEqual(args[-1], job["file"])
            for name, value in [
                ("seed", str(job["seed"])),
                ("max-tests", "0"),
                ("path-selection", job["strategy"]),
                ("test-backend", "PTF"),
                ("stop-metric", "MAX_NODE_COVERAGE"),
                ("track-coverage", "STATEMENTS"),
            ]:
                self.assertEqual(args[args.index("--" + name) + 1], value)
            self.assertNotIn("prlimit", args)
        opts = host.options(Path("/data"), Path("/python"))
        for flag in (
            "--memory=5120m",
            "--memory-swap=5120m",
            "--network=none",
            "fsize=8589934592:8589934592",
            "core=0:0",
        ):
            self.assertIn(flag, opts)

    def test_competing_causes(self):
        failed = fixture(first_full=None, status="tool_error", exit_code=-9)
        self.assertEqual(verify.classify(failed), ("indeterminate", "signal"))
        for change, kind in [
            ({"after": {"oom_kill": 1}}, "oom_kill"),
            ({"allocation_error": True, "exit_code": 255}, "allocation_error"),
            ({"exit_code": -signal.SIGXFSZ}, "file_limit"),
            ({"exit_code": 1, "file_error": True}, "file_limit"),
            ({"exit_code": 1, "status": "unsupported"}, "unsupported"),
        ]:
            self.assertEqual(verify.classify(failed | change), (kind, ""))
        self.assertEqual(verify.classify(fixture()), ("full", ""))
        self.assertEqual(verify.classify(fixture(first_full=1)), ("indeterminate", "stop_rule"))
        self.assertEqual(
            verify.classify(fixture(issue="seed_mismatch")), ("indeterminate", "seed_mismatch")
        )

    def test_timeout_boundaries(self):
        t = verify.DEADLINE
        timed = fixture(
            first_full=None, status="timeout", timer_ns=t, elapsed_ns=t + 5, exit_code=-9
        )
        self.assertEqual(verify.classify(timed), ("timeout", ""))
        for change in [
            {"timer_ns": t - 1},
            {"elapsed_ns": t - 1},
            {"exit_code": 0},
            {"allocation_error": True},
            {"after": {"oom_kill": 1}},
        ]:
            self.assertEqual(verify.classify(timed | change)[0], "indeterminate")
        self.assertEqual(verify.classify(fixture(elapsed_ns=t)), ("full", ""))
        self.assertEqual(verify.classify(fixture(elapsed_ns=t + 1))[1], "late_exit")

    def test_deadline_kills_sleeping_process(self):
        with TemporaryDirectory() as temp:
            row = trial.execute(
                [sys.executable, "-c", "import time; time.sleep(4)"],
                temp,
                0.04,
                trial.TrialLog(),
                io.BytesIO(),
            )
        self.assertEqual(row["exit_code"], -signal.SIGKILL)
        self.assertGreaterEqual(row["timer_ns"], 40_000_000)
        self.assertGreaterEqual(row["elapsed_ns"], row["timer_ns"])


class Series(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.job = hour.schedule()[0]
        self.out = self.root / "001"
        self.out.mkdir()
        self.env = {"limits": trial.expected_limits(hour.settings())}
        self.ptf = self.out / Path(self.job["file"]).with_suffix(".py").name
        self.seed = self.job["seed"] % 2**32

    def generate(self):
        # Use two complete classes with a gap in the archived generator's IDs.
        with (
            patch.object(trial, "OUTPUT", self.out),
            patch.object(verify, "OUTPUT", self.out),
            patch.object(trial, "events", return_value={"oom": 0, "oom_kill": 0}),
            patch.object(trial, "limits", return_value=self.env["limits"]),
            patch.object(trial, "execute", self.process),
        ):
            trial.run(self.job, self.env, self.out)
            with redirect_stdout(io.StringIO()):
                return host.collect(
                    self.root, self.job, self.env, self.out, {"ExitCode": 0, "OOMKilled": False}
                )

    def process(self, cmd, cwd, seconds, log, stream):
        data = [
            f"=== Program seed {self.seed} ===\n",
            "=== Test 0: Nodes covered: 0.5 (1/2) ===\n",
            "=== Test 3: Nodes covered: 1 (2/2) ===\n",
        ]
        for i, line in enumerate(data, 1):
            stream.write(line.encode())
            log.read(line.encode(), i)
        self.ptf.write_text(
            "".join(
                f"class Test{i}(AbstractTest):\n    # Date generated: 0\n    self.runTestImpl()\n"
                for i in [0, 3]
            )
        )
        return {"elapsed_ns": 100, "peak_rss_kib": 1, "exit_code": 0, "timer_ns": None}

    def test_saved_trace_is_required_for_deletion(self):
        row = self.generate()
        self.assertEqual(
            (row["ptf_tests"], row["matched"], row["timestamps"], row["first_full"]), (2, 2, 2, 2)
        )
        self.assertEqual(verify.disposable(self.out, self.job, row), self.ptf)
        with gzip.open(self.out / "coverage.csv.gz", "at") as stream:
            stream.write("4,7,2,2\n")
        with self.assertRaisesRegex(ValueError, "checksum"):
            verify.verified_record(self.root, self.job, self.env)
        self.assertTrue(self.ptf.exists())
        self.ptf.write_bytes(b"x" * self.ptf.stat().st_size)
        with self.assertRaisesRegex(ValueError, "changed"):
            verify.disposable(self.out, self.job, row)

    def test_partial_and_invalid_classes(self):
        log = trial.TrialLog()
        self.process(None, None, None, log, io.BytesIO())
        data = self.ptf.read_text()
        self.ptf.write_text(data[: data.rindex("self.runTestImpl")])
        row, events = trial.trial_output(
            self.out, self.job, log, fixture(exit_code=-9, timer_ns=verify.DEADLINE)
        )
        self.assertEqual(row["issue"], "partial_last_test")
        self.assertEqual((len(events), row["timestamps"], row["ptf_tests"]), (1, 2, 1))
        self.ptf.write_text(data.replace("Test3", "Test4"))
        invalid, events = trial.trial_output(self.out, self.job, log, fixture())
        self.assertEqual(invalid["issue"], "ptf_mismatch")
        self.assertEqual(events, [])
        self.assertIsNone(verify.disposable(self.out, self.job, invalid))

    def test_resume_revalidates_and_never_relaunches(self):
        self.generate()
        with patch.object(verify, "OUTPUT", self.out), patch.object(host, "run_slot") as run:
            self.assertEqual(host.run_series(self.root, self.root, [], self.env, [self.job]), 0)
            run.assert_not_called()
            self.assertFalse(self.ptf.exists())
            (self.out / "record.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "changed"):
                host.run_series(self.root, self.root, [], self.env, [self.job])

    def test_interrupted_worker_remains_unknown(self):
        trial.save(self.out / "start.json", {"job": self.job, "environment": self.env})
        self.assertIsNone(
            host.collect(
                self.root, self.job, self.env, self.out, {"ExitCode": 137, "OOMKilled": True}
            )
        )
        self.assertIsNone(verify.verified_record(self.root, self.job, self.env))
        self.assertEqual(verify.read(self.root / "001.done.json")["reason"], "worker_interrupted")

    def test_recover_existing_container_without_starting_it(self):
        trial.save(self.root / "001.cid.json", {"id": "0" * 64})
        with (
            patch.object(
                host,
                "container_state",
                side_effect=[{"Status": "running"}, {"Status": "exited", "ExitCode": 0}],
            ),
            patch.object(host, "docker") as docker,
            patch.object(host, "collect", return_value=fixture()),
        ):
            host.run_slot(self.root, self.job, self.env, [])
        self.assertEqual([call.args[0] for call in docker.call_args_list], ["wait", "rm"])

    def test_refuse_gaps_and_existing_measurements(self):
        (self.root / "002.done.json").touch()
        with self.assertRaisesRegex(ValueError, "Out-of-order"):
            verify.finalized(self.root, hour.schedule())
        (self.out / "start.json").touch()
        with self.assertRaisesRegex(ValueError, "Refusing"):
            host.run_slot(self.root, self.job, self.env, [])
        with self.assertRaises(FileExistsError):
            trial.save(self.out / "start.json", {})

    def test_pause_when_either_filesystem_is_low(self):
        for free in [(1, 100), (100, 1)]:
            with (
                patch.object(
                    host.shutil,
                    "disk_usage",
                    side_effect=[SimpleNamespace(free=f * 2**30) for f in free],
                ),
                patch.object(host, "run_slot") as run,
            ):
                self.assertEqual(host.run_series(self.root, self.root, [], self.env, [self.job]), 2)
                run.assert_not_called()
        self.assertFalse((self.out / "start.json").exists())
