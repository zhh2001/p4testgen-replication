import csv
import io
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from experiments import archive, archive_seeds


class ArchiveTests(unittest.TestCase):
    def test_complete_seed_grid_without_float_conversion(self):
        content = io.StringIO()
        writer = csv.writer(content)
        writer.writerow(["", "Generated tests"])
        for seed in archive_seeds():
            writer.writerow([str(("p", seed)), 1])
        for name in ["Mean", "Median", "Min", "Max"]:
            writer.writerow([name, 1])
        data = content.getvalue()
        runs, _ = archive.summary_rows(io.StringIO(data), "p")
        self.assertIn(7106521602475165645, runs)
        duplicate = data.replace("7106521602475165645", "746805015404516437")
        with self.assertRaisesRegex(ValueError, "repeated"):
            archive.summary_rows(io.StringIO(duplicate), "p")

    def test_median_excludes_summary_rows(self):
        counts = [17, 20, 27, 36, 41, 86, 121, 193, 299, 385]
        rows = [{"tests": n, "over_3600s": 0} for n in counts]
        stats = {"Mean": {"Generated tests": "122.5"}, "Median": {"Generated tests": "86"}}
        row = next(archive.median_rows(rows, stats, {"tests": "86"}))
        self.assertEqual(row["runs_only"], 63.5)
        self.assertEqual(row["including_mean"], 86)

    def test_count_and_time_checks_keep_rounded_ones(self):
        row = {
            "Generated tests": "2.0",
            "Total time (s)": "3601",
            "Coverage": "100",
            "Time per test (s)": "1800.5",
        }
        run = archive.run_row(1, row, [(0, 1.0), (800, 1.0)])
        self.assertEqual(run["over_3600s"], 1)
        self.assertEqual(run["first_rounded_one_test"], 1)
        with self.assertRaisesRegex(ValueError, "count"):
            archive.run_row(1, row, [(0, 1.0)])
        with self.assertRaisesRegex(ValueError, "coverage"):
            archive.run_row(1, row, [(0, 0.9), (800, 0.9)])

    def test_nonmonotone_trace_rejected(self):
        header = "Seed,Time,Coverage\n1,0,0.2\n1,3,0.3\n"
        for bad in ("1,2,0.3", "1,4,0.1", "1,4,1.01"):
            with self.assertRaises(ValueError):
                archive.read_traces(io.StringIO(header + bad), {1: {}})

    def test_event_weights_and_right_closed_bins(self):
        data = {1: [(0, 0.1), (2, 0.4), (6, 1.0)], 2: [(0, 0.7)]}
        first, empty, last = archive.coverage_bins(data, bins=3)
        self.assertEqual(first["events"], 3)
        self.assertAlmostEqual(first["event_mean"], 0.4)
        self.assertAlmostEqual(first["last_per_seed_mean"], 0.55)
        self.assertIsNone(empty["event_mean"])
        self.assertEqual(last["contributing_seeds"], 1)
        self.assertEqual(last["seeds_past_last_event"], 1)
        self.assertAlmostEqual(last["last_per_seed_mean"], 0.85)

    def test_reject_unexpected_archive(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "artifact.zip"
            with zipfile.ZipFile(path, "w") as data:
                data.writestr(archive.MEMBER, bytes(archive.SIZE), zipfile.ZIP_DEFLATED)
            with self.assertRaisesRegex(ValueError, "digest"):
                archive.coverage_data(path)
