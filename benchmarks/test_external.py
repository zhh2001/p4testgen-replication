import csv
import hashlib
import io
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import external
from .families import tokens

MAIN = b"#include <v1model.p4>\nV1Switch(p, c) main;"


class SourceTests(unittest.TestCase):
    def test_runtime_path_does_not_change_the_input_id(self):
        logical = "project/p09/CG setup/int.p4"
        self.assertEqual(external.disk_path(logical), "project/p09/CG_setup/int.p4")
        paths = [r["file"] for r in external.catalog()]
        self.assertEqual([n for n in paths if external.disk_path(n) != n], [logical])
        self.assertEqual(len(set(map(external.disk_path, paths))), len(paths))

    def test_nested_includes_use_the_including_directory(self):
        files = {
            "my demo/main.p4": b'#include "sub/parser.p4"\nV1Switch(p, c) main;',
            "my demo/sub/parser.p4": b'#include "../headers.p4"\nparser p {}',
            "my demo/headers.p4": b'/* #include "missing.p4" */\n#include <v1model.p4>\n',
        }
        original = files.copy()
        target, used, expanded = external.inspect(files, "my demo/main.p4")
        self.assertEqual(target, ("bmv2", "v1model"))
        self.assertEqual(used, set(files))
        self.assertEqual(files, original)
        expected = b"#include <v1model.p4>\nparser p {}\nV1Switch(p, c) main;"
        self.assertEqual(tokens(expanded), tokens(expected))

    def test_exclusion_reasons(self):
        for prefix, reason in [
            (b'#include "../file.p4"', "outside_project"),
            (b'#include "/file.p4"', "outside_project"),
            (b'#include "top.p4"', "include_cycle"),
            (b'#include "missing.p4"', "unresolved_include"),
            (b"#include HEADER", "nonliteral_include"),
            (b'#include "core.p4"', "shadow_header"),
            (b"#include <pna.p4>\nPNA_NIC(c) main;", "architecture"),
        ]:
            files = {"top.p4": prefix + b"\n" + MAIN, "core.p4": b""}
            with self.subTest(prefix=prefix), self.assertRaisesRegex(external.Exclusion, reason):
                external.inspect(files, "top.p4")
        with self.assertRaisesRegex(external.Exclusion, "no_main"):
            external.inspect({"part.p4": b"// main;\n"}, "part.p4")
        with self.assertRaisesRegex(external.Exclusion, "build_output"):
            external.inspect({"_pp.p4": MAIN}, "_pp.p4")

    def test_archive_checks_license_and_rejects_links(self):
        project = {
            "revision": "a" * 40,
            "license_file": "LICENSE",
            "license_sha256": hashlib.sha256(b"terms").hexdigest(),
        }
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("LICENSE", b"terms")
            link = zipfile.ZipInfo("source.p4")
            link.external_attr = 0o120777 << 16
            archive.writestr(link, "file.p4")
        with patch.object(external.subprocess, "check_output", return_value=data.getvalue()):
            with self.assertRaisesRegex(ValueError, "source path"):
                external.sources(project, Path("test"))
            with self.assertRaisesRegex(ValueError, "License"):
                external.sources(project | {"license_sha256": "0" * 64}, Path("test"))

    def test_corpus_verification_includes_dependencies(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            header = root / "header.p4"
            header.write_bytes(b"// header")
            with (root / "sources.csv").open("w") as stream:
                csv.writer(stream).writerows(
                    [("file", "sha256"), (header.name, external.digest(header))]
                )
            checks = {"sources.csv": external.digest(root / "sources.csv")}
            with (
                patch.object(external, "CHECKS", checks),
                patch.object(external, "catalog", return_value=[]),
            ):
                self.assertEqual(external.verify(root), [])
                extra = root / "unexpected.p4"
                extra.touch()
                with self.assertRaisesRegex(ValueError, "Unexpected"):
                    external.verify(root)
                extra.unlink()
                header.write_bytes(b"modified")
                with self.assertRaisesRegex(ValueError, "source mismatch"):
                    external.verify(root)


class FamilyTests(unittest.TestCase):
    def test_transitive_prior_match_does_not_remove_unrelated_sibling(self):
        names = ["project/p01/a", "project/p02/b", "project/p03/c", "project/p03/d"]
        inputs = {name: (i,) for i, name in enumerate(names, 1)}
        owners = {f"p0{i}": str(i) for i in range(1, 4)}

        def neighbors(a, b):
            return abs(a[0] - b[0]) == 1 and 4 not in (a[0], b[0])

        with (
            patch.object(external, "fingerprints", side_effect=lambda sequences: sequences),
            patch.object(external, "linked", side_effect=neighbors),
        ):
            family, rejected = external.group(inputs, {"prior": (0,)}, owners, [])
        self.assertEqual(family, {names[-1]: "p03"})
        self.assertEqual(rejected, dict.fromkeys(names[:3], "prior"))

    def test_common_owner_and_duplicate_connect_repositories(self):
        names = ["project/p01/a", "project/p02/b", "project/p03/c", "project/p04/d"]
        owners = {"p01": "a", "p02": "a", "p03": "b", "p04": "c"}
        family, rejected = external.group(
            {n: (n,) for n in names}, {}, owners, [("project/p03/duplicate", names[1])]
        )
        self.assertEqual(family, dict.fromkeys(names[:3], "p01") | {names[-1]: "p04"})
        self.assertFalse(rejected)
