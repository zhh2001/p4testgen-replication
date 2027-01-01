import io
import json
import shutil
import unittest
from collections import Counter
from contextlib import redirect_stdout
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from benchmarks import external
from benchmarks.check import STRATEGIES

from . import archive_seeds, extension, records


class ExtensionTests(unittest.TestCase):
    def test_roster_and_assignments(self):
        projects = external.projects()
        self.assertEqual(len({p["repository"] for p in projects}), 74)
        self.assertEqual(sum(int(p["size_kb"]) > 5000 for p in projects), 1)
        rows = external.catalog()
        self.assertEqual(len({r["file"] for r in rows}), 98)
        self.assertEqual(len({r["file"].split("/")[1] for r in rows}), 21)
        counts = Counter(r["family"] for r in rows)
        self.assertEqual(len(counts), 19)
        self.assertEqual(counts.most_common(1), [("p37", 35)])
        self.assertEqual({(r["target"], r["arch"]) for r in rows}, {("bmv2", "v1model")})

    def test_probe_and_measurements_cover_identical_programs(self):
        files = {row["file"] for row in external.catalog()}
        for probe, seeds, seconds, count in [
            (True, [1], 30, 1),
            (False, archive_seeds(), 60, 1000),
        ]:
            settings, jobs = extension.project_design(probe)
            self.assertEqual((settings["seconds"], settings["max_tests"]), (seconds, count))
            self.assertEqual(settings["address_space_mib"], 3072)
            combos = [(j["file"], j["seed"], j["strategy"]) for j in jobs]
            self.assertCountEqual(combos, product(files, seeds, STRATEGIES))
            for i in range(0, len(jobs), 3):
                self.assertEqual(len({r[:2] for r in combos[i : i + 3]}), 1)
        self.assertNotIn(1, {seed % 2**32 for seed in archive_seeds()})

    def test_limit_order_is_balanced_within_each_build(self):
        for profile in ("current", "artifact"):
            jobs = extension.memory_design(profile)
            self.assertEqual([r["trial"] for r in jobs], list(range(1, 21)))
            self.assertCountEqual([r["seed"] for r in jobs[::2]], archive_seeds())
            first = Counter(j["address_space_mib"] for j in jobs[::2])
            self.assertEqual(first, {4096: 5, 5120: 5})
            for a, b in zip(jobs[::2], jobs[1::2], strict=True):
                self.assertEqual({a["address_space_mib"], b["address_space_mib"]}, {4096, 5120})
                self.assertEqual(a["profile"], profile)
                self.assertEqual(a["strategy"], "RANDOM_BACKTRACK")
                self.assertEqual((a["seconds"], a["max_tests"]), (600, 0))
                for key in a.keys() - {"trial", "address_space_mib"}:
                    self.assertEqual(a[key], b[key])
        with self.assertRaises(ValueError):
            extension.memory_design("unknown")

    def test_export_matches_frozen_files_and_rejects_reuse(self):
        with TemporaryDirectory() as name, redirect_stdout(io.StringIO()):
            output = Path(name) / "plan"
            extension.export(output)
            expected = extension.PROTOCOL.with_suffix(".sha256")
            self.assertEqual((output / "SHA256SUMS").read_bytes(), expected.read_bytes())
            with self.assertRaises(FileExistsError):
                extension.export(output)

    def test_project_measurements_require_the_frozen_design(self):
        with TemporaryDirectory() as name, redirect_stdout(io.StringIO()):
            root = Path(name)
            extension.export(root / "plan")
            schedule = root / "schedule.csv"
            shutil.copyfile(root / "plan/projects.csv", schedule)
            settings = root / "settings.json"
            expected = json.loads((root / "plan/projects.json").read_text())
            expected["manifest_sha256"] = external.CHECKS["manifest.csv"]
            settings.write_text(json.dumps(expected))
            actual, jobs = records.checked_design(root)
            self.assertEqual(actual, expected)
            self.assertEqual(len(jobs), 2940)
            schedule.write_text(schedule.read_text().replace("project/", "other/", 1))
            with self.assertRaisesRegex(ValueError, "schedule mismatch"):
                records.checked_design(root)
            for key in (
                "study",
                "protocol_sha256",
                "manifest_sha256",
                "projects_sha256",
                "sources_sha256",
            ):
                settings.write_text(json.dumps(expected | {key: "changed"}))
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                    records.checked_design(root)
            shutil.copyfile(root / "plan/project-probe.json", settings)
            with self.assertRaisesRegex(ValueError, "project-probe"):
                records.checked_design(root)
