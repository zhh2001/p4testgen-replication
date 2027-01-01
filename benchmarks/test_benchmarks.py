"""Run with python3 -m unittest discover -s benchmarks."""

import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from benchmarks import check, prepare


class SelectionTests(unittest.TestCase):
    def test_architecture_and_entry_point(self):
        v1 = b'#include "v1model.p4"\nV1Switch() main;'
        pna = b"#include <dpdk/pna.p4>\nPNA_NIC() main;"
        self.assertEqual(prepare.classify(v1), ("bmv2", "v1model"))
        self.assertEqual(prepare.classify(pna), ("dpdk", "pna"))
        self.assertEqual(prepare.classify(v1 + b"\n" + pna), (None, "ambiguous_architecture"))
        self.assertEqual(prepare.classify(b'#include "local.p4"\n' + v1), (None, "extra_includes"))
        commented = b"#include <v1model.p4>\n/* V1Switch() main; */"
        self.assertEqual(prepare.classify(commented), (None, "no_entry_point"))

    def test_revisions_and_duplicates(self):
        source = b"#include <v1model.p4>\nV1Switch() main;"
        old = {"a.p4": source, "b.p4": source + b"\n"}
        new = {"a.p4": source, "b.p4": source + b"\n\n"}
        snapshots = [old, new, {}, {"p4include/core.p4": b""}]
        with TemporaryDirectory() as directory, patch.object(prepare, "snapshot", side_effect=snapshots):
            root = Path(directory)
            prepare.prepare(root, root)
            with (root / "manifest.csv").open() as stream:
                self.assertEqual([r["cohort"] for r in csv.DictReader(stream)],
                                 ["reference", "reference", "revision"])
            with (root / "excluded.csv").open() as stream:
                self.assertEqual(next(csv.DictReader(stream))["duplicate_of"], "reference/a.p4")
            with self.assertRaises(SystemExit):
                prepare.prepare(root, root)


class OutputTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ptf = self.root / "example.py"
        self.ptf.write_text("class Test1(AbstractTest):\n    pass\n")
        self.seed = "============ Program seed 1 =============\n"

    def test_integer_counts_take_precedence(self):
        log = self.seed + "Test 1: Nodes covered: 0.996667 (299/300)"
        self.assertEqual(check.inspect_output(log, self.root), ("generated", 299, 300))
        log = self.seed + "Test 1: No coverable nodes"
        self.assertEqual(check.inspect_output(log, self.root), ("no_nodes", 0, 0))

    def test_reject_unverified_generation(self):
        for log, status in [
            ("Program seed 11 ", "seed_mismatch"),
            (self.seed, "missing_counts"),
            (self.seed + "Test 1: Nodes covered: 1 (2/1)", "invalid_counts"),
        ]:
            self.assertEqual(check.inspect_output(log, self.root)[0], status)
        self.ptf.write_text("# incomplete\n")
        self.assertEqual(check.inspect_output(self.seed, self.root)[0], "unexpected_ptf")
        self.ptf.unlink()
        self.assertEqual(check.inspect_output(self.seed, self.root)[0], "no_test")
