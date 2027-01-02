import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from . import archive_seeds, hour, hour_trial, hour_verify
from . import hour_results as results


def example():
    costs = {"GREEDY_STATEMENT_SEARCH": 10, "RANDOM_BACKTRACK": 15, "DEPTH_FIRST": 20}
    return [
        j
        | {
            "outcome": "full",
            "reason": "",
            "total": 5,
            "matched": costs[j["strategy"]],
            "elapsed_ns": costs[j["strategy"]] * 10**9,
        }
        for j in hour.schedule()
    ]


def one(data, **keys):
    [selected] = [r for r in data if all(r[name] == v for name, v in keys.items())]
    return selected


class HourResultsTests(unittest.TestCase):
    def test_plan_changes_and_interim_analysis(self):
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            root = Path(tmp)
            hour.export(root / "plan")
            with self.assertRaisesRegex(ValueError, "0/90"):
                list(results.records(root, require_all=True))
            with (root / "plan" / "schedule.csv").open("a") as stream:
                stream.write("extra")
            with self.assertRaisesRegex(ValueError, "Altered"):
                hour_verify.verify_plan(root)

    def test_observed_limits_must_match(self):
        settings = hour.settings()
        env = {
            "settings": settings,
            "limits": hour_trial.expected_limits(settings),
            "programs": dict.fromkeys(hour.PROGRAMS, "example"),
        }
        hour_verify.verify_environment(env)
        env["limits"]["address_bytes"] = [2**32] * 2
        with self.assertRaisesRegex(ValueError, "environment"):
            hour_verify.verify_environment(env)

    def test_sensitivity_and_median_ratio(self):
        data = example()
        seeds = archive_seeds()
        arm = {"program": "up4", "strategy": results.GREEDY}
        for i, s in enumerate(seeds):
            row = one(data, seed=s, **arm)
            row.update(matched=i + 1, elapsed_ns=10**9 * (i + 1) ** 2)
        tables = results.analyze(data)
        self.assertEqual(
            [len(tables[k]) for k in ("trials", "cells", "pairs", "comparisons")], [90, 18, 60, 12]
        )
        all_seeds = one(tables["cells"], group="all", **arm)
        self.assertEqual(all_seeds["seconds_per_test_median"], 5.5)
        nine = one(tables["cells"], group="without_pilot", **arm)
        self.assertEqual(nine["scheduled"], 9)
        self.assertEqual(nine["seconds_per_test_median"], 6)
        vs = {"program": "up4", "baseline": "RANDOM_BACKTRACK"}
        primary = one(tables["comparisons"], group="all", **vs)
        self.assertEqual(
            (primary["paper_order"], primary["measured_order"], primary["order_agrees"]),
            ("higher", "lower", 0),
        )
        self.assertEqual(primary["matched_delta_median"], -9.5)
        self.assertEqual(primary["matched_lower"], 10)
        self.assertIsNone(one(tables["comparisons"], group="without_pilot", **vs)["order_agrees"])
        self.assertIsNone(
            one(
                tables["comparisons"],
                group="all",
                program="dash-pipeline-pna",
                baseline="DEPTH_FIRST",
            )["paper_order"]
        )

    def test_interruption_is_not_a_cheap_completion(self):
        rows = example()
        for r in rows:
            if r["strategy"] == "RANDOM_BACKTRACK":
                r.update(outcome="oom_kill", matched=1)
        g = one(rows, program="up4", strategy=results.GREEDY, seed=archive_seeds()[0])
        g.update(outcome="indeterminate", reason="worker_interrupted", matched=None, total=None)
        out = results.analyze(rows)
        contrast = one(out["comparisons"], group="all", program="up4", baseline="RANDOM_BACKTRACK")
        self.assertEqual(
            (contrast["both"], contrast["greedy_only"], contrast["indeterminate"]), (0, 9, 1)
        )
        self.assertIsNone(contrast["matched_delta_median"])
        self.assertIsNone(contrast["order_agrees"])
        self.assertTrue(
            all(
                r["matched_delta"] is None
                for r in out["pairs"]
                if r["baseline"] == "RANDOM_BACKTRACK"
            )
        )
        arm = one(out["cells"], group="all", program="up4", strategy=results.GREEDY)
        self.assertEqual((arm["full"], arm["best_case_full"]), (9, 10))

    def test_denominator_inconsistency_and_invalid_grids(self):
        rows = example()
        rows[0]["total"] = 9
        out = results.analyze(rows)
        self.assertTrue(
            all(
                r["matched_delta"] is None
                for r in out["pairs"]
                if r["program"] == rows[0]["program"]
            )
        )
        self.assertTrue(
            all(
                r["matched_delta"] is not None
                for r in out["pairs"]
                if r["program"] != rows[0]["program"]
            )
        )
        for bad in (rows[1:], rows + [rows[0]]):
            with self.assertRaisesRegex(ValueError, "one result"):
                results.analyze(bad)
