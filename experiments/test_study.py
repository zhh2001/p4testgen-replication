import csv
import gzip
import json
import unittest
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from benchmarks.check import STRATEGIES, digest
from benchmarks.families import frozen

from . import analyze, archive_seeds, extension, pack, records, study
from .measure import Report


class AssignmentTests(unittest.TestCase):
    def test_disjoint_batches_with_whole_compiler_families(self):
        catalog = frozen()
        assignments = study.batches(catalog)
        paths = [file for files in assignments.values() for file in files]
        self.assertEqual(sorted(paths), sorted(r["file"] for r in catalog))
        self.assertEqual(len(assignments["tutorial"]), 12)
        self.assertEqual(len(assignments["versions"]), 5)
        self.assertEqual(len(assignments["linked"]), 11)
        families = {r["file"]: r["family"] for r in catalog}
        seen = set()
        for batch in study.COMPILER_BATCHES:
            group = {families[f] for f in assignments[batch]}
            self.assertFalse(seen & group)
            seen.update(group)
        self.assertEqual(len(seen), 240)

    def test_exact_block_grid(self):
        files = study.batches(frozen())["tutorial"]
        _, jobs = study.design("tutorial", files)
        self.assertEqual(len(jobs), 360)
        self.assertEqual(jobs, study.design("tutorial", reversed(files))[1])
        blocks = set()
        for start in range(0, len(jobs), 3):
            end = start + 3
            group = jobs[start:end]
            self.assertEqual({j["strategy"] for j in group}, set(STRATEGIES))
            self.assertEqual(len({(j["file"], j["seed"]) for j in group}), 1)
            blocks.add((group[0]["file"], group[0]["seed"]))
        self.assertEqual(blocks, {(f, seed) for f in files for seed in archive_seeds()})

    def test_reject_changed_measurement_settings(self):
        settings, _ = study.design("tutorial", [])
        settings["seconds"] = 15
        with TemporaryDirectory() as name:
            folder = Path(name)
            (folder / "settings.json").write_text(json.dumps(settings))
            with self.assertRaisesRegex(ValueError, "seconds"):
                records.checked_design(folder)

    def test_package_integrity(self):
        with TemporaryDirectory() as name:
            folder = Path(name)
            sums = folder / "SHA256SUMS"
            entries = []
            for filename in records.PACKAGE_FILES:
                file = folder / filename
                file.write_bytes(b"measurement")
                entries.append(f"{digest(file)}  {filename}\n")
            with self.assertRaisesRegex(ValueError, "missing SHA256SUMS"):
                records.verify_package(folder)
            sums.write_text("".join(entries))
            records.verify_package(folder)
            sums.write_text("".join(entries[:-1]))
            with self.assertRaisesRegex(ValueError, "checksum"):
                records.verify_package(folder)
            sums.write_text("".join(entries + entries[:1]))
            with self.assertRaisesRegex(ValueError, "Unexpected checksum entry"):
                records.verify_package(folder)
            sums.write_text("".join(entries))
            (folder / "diagnostics.csv").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "diagnostics.csv"):
                records.verify_package(folder)


class RecordTests(unittest.TestCase):
    def setUp(self):
        self.row = {
            "trial": "1",
            "seed": str(archive_seeds()[0]),
            "effective_seed": "3626764237",
            "status": "stopped",
            "exit_code": "0",
            "elapsed_ns": "200",
            "peak_rss_kib": "9",
            "first_report_ns": "50",
            "issue": "",
            "matched": "2",
            "ptf_tests": "2",
            "reports": "2",
            "covered": "3",
            "total": "4",
        }
        self.events = [Report(1, 50, 1, 4), Report(3, 130, 3, 4)]

    def test_nonterminal_run_and_interrupted_report(self):
        self.assertTrue(records.check_trial(self.row, self.events))
        self.row.update(
            status="timeout",
            issue="partial_last_test",
            exit_code="-9",
            elapsed_ns="60000000001",
            reports="3",
        )
        self.assertTrue(records.check_trial(self.row, self.events))
        self.row.update(status="memory_error", exit_code="1")
        self.assertFalse(records.check_trial(self.row, self.events))

    def test_reject_altered_summary_or_timing(self):
        for key, value in [
            ("total", "2"),
            ("covered", "2"),
            ("elapsed_ns", "110"),
            ("effective_seed", "7"),
            ("ptf_tests", "3"),
            ("status", "full"),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                records.check_trial(self.row | {key: value}, self.events)
        with self.assertRaisesRegex(ValueError, "trajectory"):
            records.check_trial(self.row, [Report(1, 50, 4, 4), self.events[1]])

    def test_early_timeout_excludes_the_project_seed_block(self):
        early = self.row | {
            "status": "timeout",
            "issue": "partial_last_test",
            "reports": "3",
            "exit_code": "-9",
            "elapsed_ns": "59999999999",
        }
        with self.assertRaisesRegex(ValueError, "deadline"):
            records.check_trial(early, self.events, batch="tutorial")
        self.assertFalse(records.check_trial(early, self.events, batch="projects"))
        on_time = early | {"elapsed_ns": "60000000000"}
        self.assertTrue(records.check_trial(on_time, self.events, batch="projects"))

        settings, order = extension.project_design()
        settings["p4testgen_sha256"] = "test"
        jobs = [job for job in order if job["file"] == order[0]["file"]][:6]
        with (
            TemporaryDirectory() as name,
            patch.object(analyze, "checked_design", return_value=(settings, jobs)),
        ):
            root = Path(name)
            with (
                (root / "runs.csv").open("w", newline="") as runs,
                (root / "coverage.csv").open("w", newline="") as trace,
            ):
                writer = csv.DictWriter(runs, fieldnames=self.row | jobs[0])
                writer.writeheader()
                curves = csv.writer(trace)
                curves.writerow(["trial", *Report._fields])
                for i, job in enumerate(jobs):
                    row = early if i == 0 else on_time
                    writer.writerow(row | job | {"effective_seed": job["seed"] % 2**32})
                    curves.writerows((job["trial"], *event) for event in self.events)
            tables = analyze.analyze([root])
            self.assertEqual(sum(r["runs"] for r in tables["statuses"]), 6)
            self.assertEqual(len(tables["timing_flags"]), 1)
            self.assertEqual(tables["timing_flags"][0]["trial"], str(jobs[0]["trial"]))
            self.assertEqual({r["seed"] for r in tables["pairs"]}, {jobs[3]["seed"]})
            self.assertEqual(tables["contrasts"][0]["complete_inputs"], 0)
            self.assertEqual(tables["contrasts"][0]["available_families"], 1)

    def test_compressed_trace_and_incomplete_grid(self):
        jobs = [{"trial": 1, "seed": archive_seeds()[0]}]
        with TemporaryDirectory() as name:
            root = Path(name)
            with (root / "runs.csv").open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=self.row)
                writer.writeheader()
                writer.writerow(self.row)
            with gzip.open(root / "coverage.csv.gz", "wt", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(["trial", *Report._fields])
                writer.writerows((1, *r) for r in self.events)
            self.assertEqual(list(records.trials(root, jobs)), [(self.row, self.events, True)])
            with self.assertRaises(ValueError):
                list(records.trials(root, jobs * 2))
            with self.assertRaisesRegex(ValueError, "assignment"):
                list(records.trials(root, [{"trial": 2}]))

    def test_warning_categories_omit_raw_text(self):
        with TemporaryDirectory() as name:
            log = Path(name) / "trial.log"
            log.write_text(
                "warning: Ingress parser exception handler not fully implemented\n"
                "warning: Table x: Overriding default actions not supported for test back end PTF\n"
                "program(5): [--Wwarn=unused] warning: unused name\n"
                "warning: other message\nwarning: other message\n"
                "============ Program seed 23 =============\n"
            )
            self.assertEqual(
                pack.warnings(log),
                {
                    "partial_parser_exception_handler": 1,
                    "default_action_override": 1,
                    "unused": 1,
                    "other": 2,
                },
            )

    def test_project_diagnostics_use_fixed_labels(self):
        with TemporaryDirectory() as name:
            log = Path(name) / "trial.log"
            log.write_text(
                "warning: Concolic constraints for this path are unsatisfiable.\n"
                "warning: Key TaintedExpression(bit<1>) of table t is tainted.\n"
                "warning: Path encountered unimplemented feature. Message: local details\n"
            )
            self.assertEqual(pack.warnings(log), {"other": 3})
            self.assertEqual(
                pack.warnings(log, batch="projects"),
                {
                    "unsatisfiable_concolic_constraints": 1,
                    "tainted_key": 1,
                    "unimplemented_path": 1,
                },
            )
            for status, message, expected in [
                ("unsupported", "Unknown or unimplemented extern method: clone3", "extern_clone3"),
                (
                    "unsupported",
                    "Unknown or unimplemented extern method: local_name",
                    "other_extern",
                ),
                ("unsupported", "Unimplemented P4Testgen support: feature", "other_unsupported"),
                ("tool_error", "[--Werror=type-error] error: bad type", "type_error"),
                ("tool_error", "[--Werror=not-found] error: missing", "not_found"),
                ("tool_error", "Internal error: In file: name.cpp", "internal_error"),
                ("tool_error", "error: local_name", "other_tool_error"),
                ("memory_error", "bad_alloc", "allocation_error"),
            ]:
                with self.subTest(message=message):
                    log.write_text("warning: unused\n" + message + "\n")
                    self.assertEqual(pack.failure_diagnostic(log, status), expected)
                    self.assertIn(expected, records.FAILURE_LABELS[status])

    def test_project_diagnostics_must_match_failure_status_and_order(self):
        with TemporaryDirectory() as name:
            root = Path(name)
            (root / "runs.csv").write_text("trial,status\n1,full\n2,unsupported\n3,tool_error\n")
            labels = root / "failures.csv"
            header = "trial,diagnostic\n"
            labels.write_text(header + "2,extern_clone3\n3,type_error\n")
            records.verify_failures(root)
            for rows in [
                "2,extern_clone3\n",
                "2,type_error\n3,type_error\n",
                "1,extern_clone3\n3,type_error\n",
                "2,extern_clone3\n2,extern_clone3\n3,type_error\n",
                "2,extern_local_name\n3,type_error\n",
            ]:
                labels.write_text(header + rows)
                with self.subTest(rows=rows), self.assertRaises(ValueError):
                    records.verify_failures(root)


class ContrastTests(unittest.TestCase):
    def test_time_and_emitted_count_boundaries(self):
        events = [Report(i * 2, i * 10**9, i, 100) for i in range(1, 62)]
        result = analyze.checkpoints(events)
        self.assertEqual(result["tests_10"], (10, 10))
        self.assertEqual(result["tests_100"], (60, 60))
        self.assertEqual(result["seconds_1"], (1, 1))
        self.assertEqual(result["seconds_10"], (10, 10))
        self.assertEqual(result["cap"], (60, 60))
        self.assertEqual(analyze.checkpoints(events[1:])["seconds_1"], (0, 0))

    def test_only_complete_triplets_contribute(self):
        arms = {
            name: analyze.checkpoints([Report(1, 15, n, 3)])
            for name, n in zip(STRATEGIES, (1, 3, 2), strict=True)
        }
        data = {1: arms, 2: {analyze.GREEDY: arms[analyze.GREEDY]}}
        pairs, rows = analyze.program_rows("file", "family", data, {3})
        self.assertEqual(len(pairs), len(analyze.CHECKPOINTS))
        self.assertEqual(rows[0]["paired_seeds"], 1)
        self.assertEqual(rows[0]["random_delta_pp"], Fraction(-100, 3))
        self.assertEqual(rows[0]["dfs_delta_pp"], Fraction(100, 3))
        self.assertEqual(rows[0]["random_full"], 1)
        pairs, rows = analyze.program_rows("file", "family", data, {2, 3})
        self.assertFalse(pairs)
        self.assertIsNone(rows[0]["random_delta_pp"])
        self.assertEqual(rows[0]["denominator_mismatch"], 1)

    def test_weighting_and_missing_programs(self):
        programs = [
            {
                "family": family,
                "checkpoint": "tests_10",
                "paired_seeds": n,
                "random_delta_pp": delta,
            }
            for family, n, delta in [("a", 10, 20), ("a", 10, 40), ("b", 10, -10), ("c", 9, 70)]
        ]
        primary = next(analyze.contrasts(programs))
        self.assertEqual(primary["greedy_minus_baseline_pp"], 10)
        self.assertAlmostEqual(primary["equal_programs_pp"], 50 / 3)
        self.assertEqual(primary["available_blocks_pp"], 30)
        self.assertIsNone(primary["lower_pp"])

    def test_family_effects_keep_incomplete_and_empty_families(self):
        rows = []
        for family, n, delta in [("a", 10, 20), ("a", 10, -10), ("a", 1, 40), ("b", 0, None)]:
            rows.append(
                {
                    "family": family,
                    "checkpoint": "tests_10",
                    "paired_seeds": n,
                    "dfs_pct": 50 if n else None,
                    "random_pct": 50 if n else None,
                    "greedy_pct": 50 + delta if n else None,
                    "random_delta_pp": delta,
                    "dfs_delta_pp": delta,
                }
            )
        a, b = analyze.family_effects(rows)
        self.assertEqual(a["complete_inputs"], 2)
        self.assertEqual(a["available_inputs"], 3)
        self.assertEqual(a["paired_blocks"], 21)
        self.assertEqual(a["greedy_pct"], 55)
        self.assertEqual(a["random_delta_pp"], 5)
        self.assertAlmostEqual(a["available_random_delta_pp"], 50 / 3)
        self.assertEqual(b["scheduled_inputs"], 1)
        self.assertIsNone(b["random_delta_pp"])
        self.assertIsNone(b["available_random_delta_pp"])

    def test_leave_one_out_weights_families_and_preserves_empty_groups(self):
        rows = [
            {
                "family": family,
                "checkpoint": "tests_10",
                "scheduled_inputs": n + 1,
                "complete_inputs": n,
                "random_delta_pp": delta,
                "dfs_delta_pp": Fraction(1, 3) if n else None,
            }
            for family, n, delta in [("a", 7, 12), ("b", 1, -2), ("c", 0, None)]
        ]
        a, b, c, *dfs = analyze.leave_one_out(rows)
        self.assertEqual(a["remaining_complete_inputs"], 1)
        self.assertEqual(a["greedy_minus_baseline_pp"], -2)
        self.assertEqual(a["shift_pp"], -7)
        self.assertEqual(b["shift_pp"], 7)
        self.assertEqual(c["remaining_complete_families"], 2)
        self.assertEqual(c["greedy_minus_baseline_pp"], 5)
        self.assertEqual(c["shift_pp"], 0)
        self.assertEqual([r["greedy_minus_baseline_pp"] for r in dfs], [Fraction(1, 3)] * 3)
        for subset in (rows[:1], rows[-1:]):
            empty = next(analyze.leave_one_out(subset))
            self.assertIsNone(empty["greedy_minus_baseline_pp"])
            self.assertIsNone(empty["shift_pp"])

    def test_version_changes_match_seeds_and_scale_by_each_denominator(self):
        old = {"file": "reference/a.p4", "family": "a", "checkpoint": "tests_10", "total": 3}
        new = old | {"file": "revision/a.p4", "total": 7}
        single = old | {"file": "reference/b.p4", "family": "b"}
        pairs = [
            old | {"seed": 1, "greedy_covered": 2, "random_covered": 1, "dfs_covered": 2},
            old | {"seed": 2, "greedy_covered": 3, "random_covered": 0, "dfs_covered": 1},
            new | {"seed": 3, "greedy_covered": 7, "random_covered": 0, "dfs_covered": 1},
            new | {"seed": 1, "greedy_covered": 4, "random_covered": 5, "dfs_covered": 2},
        ]
        random, dfs = analyze.version_changes([old, new, single], pairs)
        self.assertEqual(random["common_seeds"], 1)
        self.assertEqual(random["reference_delta_pp"], Fraction(100, 3))
        self.assertEqual(random["revision_delta_pp"], Fraction(-100, 7))
        self.assertEqual(random["change_pp"], Fraction(-1000, 21))
        self.assertEqual(dfs["change_pp"], Fraction(200, 7))

        for row in analyze.version_changes([old, new], pairs[:-1]):
            self.assertEqual(row["common_seeds"], 0)
            self.assertIsNone(row["reference_delta_pp"])
            self.assertIsNone(row["revision_delta_pp"])
            self.assertIsNone(row["change_pp"])

    def test_version_changes_reject_unrelated_programs(self):
        old = {"file": "reference/a.p4", "family": "a", "checkpoint": "cap", "total": 5}
        new = old | {"file": "revision/a.p4", "family": "b"}
        with self.assertRaisesRegex(ValueError, "distinct families"):
            list(analyze.version_changes([old, new], []))

    def test_reproducible_family_resampling(self):
        self.assertEqual(analyze.interval([2] * 21), (None, None))
        bounds = analyze.interval(range(20))
        self.assertEqual(bounds, analyze.interval(range(20)))
        self.assertLess(bounds[0], 9.5)
        self.assertGreater(bounds[1], 9.5)
