import io
import unittest
from collections import Counter
from contextlib import redirect_stdout
from itertools import permutations, product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from benchmarks.check import STRATEGIES, digest
from benchmarks.prepare import REFERENCE

from . import archive_seeds, hour, table6
from .measure import Report


class AssignmentTests(unittest.TestCase):
    def test_complete_hour_design(self):
        jobs = hour.schedule()
        self.assertEqual([r["trial"] for r in jobs], list(range(1, 91)))
        self.assertCountEqual(hour.PROGRAMS.values(), ["reference/" + x for x in REFERENCE])
        self.assertCountEqual(
            [(r["file"], r["seed"], r["strategy"]) for r in jobs],
            product(hour.PROGRAMS.values(), archive_seeds(), STRATEGIES),
        )
        self.assertEqual(len({r["seed"] % 2**32 for r in jobs}), 10)
        for r in jobs:
            self.assertEqual(r["file"], hour.PROGRAMS[r["program"]])
            target = ("dpdk", "pna") if "/dash/" in r["file"] else ("bmv2", "v1model")
            self.assertEqual((r["target"], r["arch"]), target)
        for i in range(10):
            group = jobs[9 * i : 9 * i + 9]
            self.assertEqual({r["round"] for r in group}, {i + 1})
            self.assertEqual(len({r["seed"] for r in group}), 1)
            self.assertCountEqual([r["program"] for r in group[::3]], hour.PROGRAMS.keys())

    def test_block_integrity_and_position_balance(self):
        jobs = hour.schedule()
        orders = Counter()
        for i in range(30):
            group = jobs[3 * i : 3 * i + 3]
            self.assertEqual({r["block"] for r in group}, {i + 1})
            self.assertEqual(len({(r["file"], r["seed"]) for r in group}), 1)
            orders[tuple(r["strategy"] for r in group)] += 1
        self.assertEqual(orders, {order: 5 for order in permutations(STRATEGIES)})
        for i in range(3):
            programs = Counter(r["program"] for r in jobs[3 * i :: 9])
            self.assertEqual(sorted(programs.values()), [3, 3, 4])
            for program in hour.PROGRAMS:
                positions = Counter(r["strategy"] for r in jobs[i::3] if r["program"] == program)
                self.assertEqual(sorted(positions.values()), [3, 3, 4])

    def test_frozen_settings_and_order(self):
        settings = hour.settings()
        self.assertEqual((settings["seconds"], settings["max_tests"]), (3600, 0))
        self.assertEqual(settings["profile"], "artifact")
        self.assertIsNone(settings["address_space_mib"])
        self.assertEqual(settings["container_memory_mib"], 5120)
        self.assertEqual(settings["container_swap_mib"], 0)
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            root = Path(tmp)
            hour.export(root / "plan")
            for entry in hour.PROTOCOL.with_suffix(".sha256").read_text().splitlines():
                expected, file = entry.split()
                self.assertEqual(digest(root / "plan" / file), expected)
            with self.assertRaises(FileExistsError):
                hour.export(root / "plan")
            with (
                patch.object(hour, "schedule", return_value=hour.schedule()[::-1]),
                self.assertRaisesRegex(ValueError, "frozen"),
            ):
                hour.export(root / "changed")

    def test_unverified_inputs(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "runs.csv").write_bytes(b"invalid")
            with self.assertRaisesRegex(ValueError, "runs.csv"):
                table6.archived(root)
            with self.assertRaisesRegex(ValueError, "full Zenodo"):
                hour.check_sources(root / "runs.csv", root)
            (root / "SHA256SUMS").write_bytes(b"invalid")
            with self.assertRaisesRegex(ValueError, "versions"):
                table6.short_budget(root)


class TableTests(unittest.TestCase):
    def test_paper_display_precision(self):
        for paper, archive, expected in (
            ("*", "3000", "star"),
            ("42", "42.0", "equal"),
            ("2463", "2463.3", "rounds"),
            ("12.4", "12.35", "rounds"),
            ("11.41", "11.415563", "truncates"),
            ("169.3", "163.6805499", "neither"),
        ):
            self.assertEqual(table6.precision_check(paper, archive), expected)

    def test_rounded_one_can_precede_or_survive_without_completion(self):
        row = {"strategy": "random", "seed": "15", "trial": "8", "status": "timeout"}
        events = [Report(i, i, k, 258) for i, k in [(0, 256), (2, 257), (4, 257)]]
        result = table6.short_run("example", row, events)
        self.assertIsNone(result["first_exact_full"])
        self.assertEqual(result["first_display_one"], 2)
        self.assertEqual(result["display_one_below_full"], 2)
        events.append(Report(7, 9, 258, 258))
        result = table6.short_run("example", row | {"status": "full"}, events)
        self.assertEqual(result["first_exact_full"], 4)
        self.assertEqual(result["first_display_one"], 2)

    def test_seed_alignment_and_incomplete_comparisons(self):
        base = {"program": "a", "strategy": "dfs", "final_rounded_one": 10, "over_3600s": 0}
        base.update(
            {f"{s}_{k}": "9" for s in ("paper", "archive", "runs") for k in ("tests", "elapsed_s")}
        )
        greedy = base | {"strategy": "greedy", "runs_tests": "11"}
        rows = {
            s: {"tests": str(i + 1), "elapsed_s": "2.45"} for i, s in enumerate(archive_seeds())
        }
        other = dict(reversed(rows.items()))
        other[archive_seeds()[0]] = {"tests": "2", "elapsed_s": "1.1"}
        result = table6.compare(greedy, base, rows, other)
        self.assertEqual(result["runs_tests"], "higher")
        self.assertEqual(
            (result["tests_lower"], result["tests_equal"], result["elapsed_s_higher"]), (1, 9, 1)
        )
        for change, flag in [
            ({"paper_tests": "*"}, "star"),
            ({"over_3600s": 1}, "incomplete"),
            ({"final_rounded_one": 9}, "incomplete"),
        ]:
            result = table6.compare(greedy, base | change, rows, other)
            self.assertEqual(result["status"], flag)
            self.assertIsNone(result["runs_tests"])
            self.assertIsNone(result["tests_lower"])
        other.pop(archive_seeds()[0])
        with self.assertRaisesRegex(ValueError, "same ten"):
            table6.compare(greedy, base, rows, other)

    def test_historical_rows_only(self):
        data = table6.short_budget(Path(__file__).resolve().parents[1] / "results/versions")
        self.assertEqual(set(data), set(product(hour.PROGRAMS, STRATEGIES)))
        self.assertTrue(all(len(rows) == 10 for rows in data.values()))
        rows = data["dash-pipeline-pna", table6.GREEDY]
        self.assertEqual(sum(r["first_display_one"] is not None for r in rows), 8)
        self.assertEqual(sum(r["first_exact_full"] is not None for r in rows), 7)
        self.assertEqual(sum(r["display_one_below_full"] for r in rows), 264)
