import csv
import json
import os
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from . import archive_seeds, memory, resources
from . import memory_results as results
from .extension import DASH, LIMITS, MEMORY_SECONDS, PROFILES


class OutcomeTests(unittest.TestCase):
    def test_failure_requires_a_diagnostic_and_a_failed_process_before_the_limit(self):
        failed = {
            "status": "memory_error",
            "issue": "",
            "elapsed_ns": results.DEADLINE_NS - 1,
            "exit_code": 255,
            "allocation_diagnostic": 1,
        }
        self.assertEqual(results.classify(failed), ("failure", ""))
        self.assertEqual(results.classify(failed | {"issue": "partial_last_test"})[0], "failure")
        for change in [
            {"elapsed_ns": results.DEADLINE_NS},
            {"exit_code": 0},
            {"exit_code": -9},
            {"issue": "ptf_mismatch"},
            {"allocation_diagnostic": 0},
            {"status": "tool_error", "allocation_diagnostic": 0},
        ]:
            with self.subTest(change=change):
                self.assertEqual(results.classify(failed | change)[0], "indeterminate")
        for status in ("full", "stopped"):
            normal = failed | {"status": status, "exit_code": 0, "allocation_diagnostic": 0}
            self.assertEqual(results.classify(normal), ("non_event", ""))

    def test_early_or_ambiguous_timeout_is_indeterminate(self):
        row = {
            "status": "timeout",
            "elapsed_ns": results.DEADLINE_NS,
            "issue": "",
            "exit_code": -9,
            "allocation_diagnostic": 0,
        }
        self.assertEqual(results.classify(row), ("non_event", ""))
        for change in [
            {"elapsed_ns": results.DEADLINE_NS - 1},
            {"allocation_diagnostic": 1},
            {"exit_code": 1},
        ]:
            self.assertEqual(results.classify(row | change)[0], "indeterminate")

    def test_prefix_uses_exact_counts_and_completed_test_order(self):
        low = {
            "trial": 2,
            "seed": "3",
            "profile": "current",
            "group": "primary",
            "address_space_mib": 4096,
            "outcome": "failure",
        }
        high = low | {"trial": 1, "address_space_mib": 5120, "outcome": "non_event"}
        a = [(1, 2000), (1000, 2000)]
        b = [(1, 2000), (1001, 2000), (1001, 2000)]
        pair = results.compare_pair((high, b), (low, a))
        self.assertEqual(pair["first_mib"], 5120)
        self.assertEqual(pair["pair_result"], "lower_only")
        self.assertEqual((pair["matched_delta"], pair["covered_delta"]), (1, 1))
        self.assertEqual((pair["shared_tests"], pair["first_difference"]), (2, 2))
        self.assertEqual(pair["equal_prefix_tests"], 1)
        same = results.compare_pair((low, a[:1]), (high, b))
        self.assertEqual(same["equal_prefix_tests"], 1)
        self.assertIsNone(same["first_difference"])
        empty = results.compare_pair((low, []), (high, b))
        self.assertEqual(empty["shared_tests"], 0)
        self.assertIsNone(empty["first_difference"])
        self.assertIsNone(empty["covered_delta"])
        unknown = results.compare_pair((low, a), (high | {"outcome": "indeterminate"}, b))
        self.assertIsNone(unknown["matched_delta"])
        self.assertIsNone(unknown["covered_delta"])
        changed = results.compare_pair((low, a), (high, [(1, 1000)]))
        self.assertIsNone(changed["covered_delta"])
        self.assertEqual(changed["first_difference"], 1)
        for change in [{"seed": "1"}, {"profile": "artifact"}, {"address_space_mib": 4096}]:
            with self.assertRaises(ValueError):
                results.compare_pair((low, a), (high | change, b))


class SeriesTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def execute(self, cmd, corpus, seconds, log, stream):
        self.assertEqual(seconds, MEMORY_SECONDS)
        self.assertEqual(cmd[:2], ["prlimit", "--core=0"])
        self.assertIn(cmd[2], [f"--as={m * 2**20}" for m in LIMITS])
        self.assertEqual(cmd[cmd.index("--max-tests") + 1], "0")
        folder = cmd[cmd.index("--out-dir") + 1]
        seed = int(cmd[cmd.index("--seed") + 1])
        messages = [
            f"=== Program seed {seed % 2**32} ===",
            "=== Test 0: Nodes covered: 0.5 (1/2) ===",
        ]
        failed = cmd[2] == f"--as={4096 * 2**20}"
        if failed:
            messages.append("GC Warning: Out of Memory!")
            messages.append("Compiler Bug: Exiting with SIGSEGV")
        for message in messages:
            line = (message + "\n").encode()
            stream.write(line)
            log.read(line, 50)
        name = Path(DASH).with_suffix(".py").name
        (folder / name).write_text("class Test0(AbstractTest):\n    self.runTestImpl()\n")
        return int(failed), False, 200, SimpleNamespace(ru_utime=0, ru_stime=0, ru_maxrss=22)

    def generate(self, profile):
        root = self.root / profile
        env = {
            "p4testgen_sha256": memory.ARTIFACT_BINARY if profile == "artifact" else "0" * 64,
            "header_sha256": results.HEADERS,
            "manifest_sha256": "e4e626fe14dd291078e97689b3c9244c4d9750ed8858b6b0642f9a0514a04768",
        }
        inputs = [
            {
                "file": DASH,
                "arch": "pna",
                "target": "dpdk",
                "sha256": "88362b34fb592972f87b842fb87dabf65416ea680ef5779866020dc1bafc3db3",
            }
        ]
        with (
            patch.dict(os.environ, GC_INITIAL_HEAP_SIZE="", GC_MAXIMUM_HEAP_SIZE=""),
            patch.object(memory, "verified_inputs", return_value=inputs),
            patch.object(memory, "memory_controller", return_value={"limit_bytes": "max"}),
            patch.object(
                memory,
                "digest",
                side_effect=lambda p: (
                    results.HEADERS[p.name] if p.name in results.HEADERS else resources.digest(p)
                ),
            ),
            patch.object(resources, "environment", return_value=env),
            patch.object(resources, "execute", side_effect=self.execute),
            redirect_stdout(StringIO()),
        ):
            self.assertEqual(memory.run(profile, self.root, "generator", self.root, root, True), 1)
        self.assertFalse(list(root.glob("*/*.py")))
        return root

    def test_raw_and_compact_series_keep_builds_and_first_seed_separate(self):
        raw = [self.generate(profile) for profile in PROFILES]
        packed = [self.root / ("package-" + profile) for profile in PROFILES]
        for folder, target in zip(raw, packed, strict=True):
            results.pack(folder, target)
            with (target / "diagnostics.csv").open(newline="") as stream:
                for row in csv.DictReader(stream):
                    self.assertEqual(row["out_of_memory"], row["sigsegv_after_allocation"])
        tables = results.analyze(raw)
        self.assertEqual(tables, results.analyze(packed))
        self.assertEqual(len(tables["trials"]), 40)
        self.assertEqual(len(tables["pairs"]), 20)
        self.assertEqual([s["lower_only"] for s in tables["summary"]], [9, 1, 9, 1])
        exploratory = [p for p in tables["pairs"] if p["group"] == "exploratory"]
        self.assertEqual([int(p["seed"]) for p in exploratory], [archive_seeds()[0]] * 2)
        with self.assertRaisesRegex(ValueError, "Repeated series"):
            results.analyze([raw[0], packed[0]])
        (packed[0] / "diagnostics.csv").write_text("")
        with self.assertRaisesRegex(ValueError, "checksums"):
            results.analyze(packed)

    def test_invalid_timing_keeps_the_pair_out_of_the_four_counts(self):
        folder = self.generate("current")
        path = folder / "runs.csv"
        with path.open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        rows[0]["elapsed_ns"] = str(results.DEADLINE_NS)
        path.unlink()
        results.write_csv(path, rows)
        summary = results.analyze([folder])["summary"][0]
        self.assertEqual((summary["determinate"], summary["indeterminate"]), (8, 1))
        self.assertEqual(summary["lower_only"], 8)

    def test_raw_trace_must_match_the_log_even_with_identical_counts(self):
        folder = self.generate("current")
        path = folder / "coverage.csv"
        path.write_text(path.read_text().replace("1,0,50,1,2", "1,3,50,1,2", 1))
        with self.assertRaisesRegex(ValueError, "Log and trace"):
            results.analyze([folder])

    def test_reject_altered_design_or_incomplete_run(self):
        folder = self.generate("artifact")
        config = folder / "settings.json"
        original = json.loads(config.read_text())
        for change in [
            {"seconds": 3600},
            {"program_sha256": ""},
            {"header_sha256": {}},
            {"p4testgen_sha256": "0" * 64},
            {"study": "resource-pilot"},
        ]:
            config.write_text(json.dumps(original | change))
            with self.subTest(change=change), self.assertRaises(ValueError):
                results.analyze([folder])
        config.write_text(json.dumps(original))
        path = folder / "runs.csv"
        path.write_text("".join(path.read_text().splitlines(keepends=True)[:-1]))
        with self.assertRaises(ValueError):
            results.analyze([folder])
