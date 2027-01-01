import unittest
from collections import Counter

from benchmarks import families


class FamilyTests(unittest.TestCase):
    def test_comments_and_strings(self):
        source = b'@name("a//b") /* a comment */ x // a second comment\n = 123;'
        self.assertEqual(families.tokens(source), families.tokens(b'@name("a//b") x = 123;'))
        self.assertNotEqual(families.tokens(b"x++"), families.tokens(b"x+ +"))

    def test_project_ids_and_variant_numbers(self):
        self.assertEqual(families.origin("reference/omec/up4.p4"), "up4")
        self.assertEqual(families.origin("sample/issue-2123-3-bmv2.p4"), "issue-2123")
        self.assertEqual(families.origin("sample/issue2123.p4"), "issue-2123")
        self.assertEqual(families.origin("sample/pna-dpdk-union-bmv2.p4"), "union")
        self.assertEqual(families.origin("sample/gauntlet_action_return-bmv2.p4"), "gauntlet")

    def test_thresholds_and_boilerplate(self):
        self.assertFalse(families.linked(set(range(19)), set(range(19))))
        self.assertTrue(families.linked(set(range(20)), set(range(25))))
        self.assertFalse(families.linked(set(range(20)), set(range(26))))
        self.assertTrue(families.linked(set(range(100)), set(range(20, 220))))
        self.assertFalse(families.linked(set(range(100)), set(range(21, 220))))
        seqs = {i: tuple(range(7)) + (7 + i,) for i in range(10)}
        self.assertEqual(families.fingerprints(seqs)[0], {tuple(range(1, 8))})

    def test_transitive_links_across_origins(self):
        sequences = {
            "sample/issue10-1.p4": tuple(range(140)),
            "sample/issue10-2.p4": tuple(range(200, 340)),
            "sample/other.p4": tuple(range(130)),
            "tutorial/exercises/x/solution/x.p4": tuple(range(215, 340)),
        }
        sequences.update({f"sample/{chr(97 + i)}.p4": (i,) for i in range(16)})
        rows = families.group(sequences)
        self.assertEqual({row["family"] for row in rows[:4]}, {"tutorials"})

    def test_frozen_assignments(self):
        rows = families.frozen()
        self.assertEqual(len({row["file"] for row in rows}), 546)
        counts = Counter(row["family"] for row in rows)
        self.assertEqual(len(counts), 244)
        self.assertEqual(counts["tutorials"], 20)
        self.assertEqual(counts["pins"], 4)
        self.assertEqual(counts["dash"], 3)
        self.assertEqual(counts["up4"], 1)
