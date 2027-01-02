import unittest
from fractions import Fraction

from . import budget_changes as changes
from .analyze import LABELS


def example(name, a, b, seeds=10):
    return [
        {
            "family": name,
            "file": name + ".p4",
            "paired_seeds": seeds,
            "checkpoint": point,
            "random_delta_pp": delta,
            "dfs_delta_pp": -delta if delta is not None else None,
        }
        for point, delta in ((changes.FIRST, a), (changes.SECOND, a), ("cap", b))
    ]


class BudgetChangeTests(unittest.TestCase):
    def test_exact_sign_and_contribution_to_whole_cohort(self):
        small = Fraction(1, 10**10)
        data = example("a", small, -1) + example("b", 8, 1) + example("c", None, None, 0)
        rows = list(changes.transitions(data, "family"))
        self.assertEqual(len(rows), 36)
        for baseline, sign in (("random", 1), ("dfs", -1)):
            for target in (changes.SECOND, "cap"):
                block = [
                    r for r in rows if r["baseline"] == baseline and r["to_checkpoint"] == target
                ]
                self.assertTrue(all(r["total"] == 2 for r in block))
                self.assertEqual(sum(r["count"] for r in block), 2)
                expected = 0 if target == changes.SECOND else sign * (-8 - small) / 2
                self.assertEqual(sum(r["contribution_pp"] for r in block), expected)
        first = [r for r in rows if r["baseline"] == "random" and r["to_checkpoint"] == "cap"]
        nonempty = {(r["from_direction"], r["to_direction"]) for r in first if r["count"]}
        self.assertEqual(nonempty, {("higher", "lower"), ("higher", "higher")})

    def test_ties_and_incomplete_programs(self):
        data = example("a", 0, 5) + example("b", 5, 0) + example("c", 10, 10, 9)
        rows = changes.transitions(data, "program")
        cells = {
            (r["from_direction"], r["to_direction"]): r["count"]
            for r in rows
            if r["baseline"] == "random" and r["to_checkpoint"] == "cap" and r["count"]
        }
        self.assertEqual(cells, {("higher", "equal"): 1, ("equal", "higher"): 1})

    def test_incompatible_or_duplicate_groups(self):
        data = example("a", 0, 0)
        for bad in ([], data[:-1], data + data, data[:-1] + example("b", 0, 0)[-1:]):
            with self.assertRaises(ValueError):
                list(changes.transitions(bad, "family"))

    def test_short_prefixes_do_not_imply_missing_coverage(self):
        pairs = []
        for n, covered in ((9, 3), (1, 2), (10, 2), (10, 3), (10, 3)):
            p = {"checkpoint": changes.FIRST, "total": 3, "paired_seeds": 10}
            for label in LABELS.values():
                p[label + "_tests"] = n
                p[label + "_covered"] = covered
            pairs.append(p)
        pairs.append(p | {"paired_seeds": 9})
        pairs[0]["greedy_covered"] = 2
        counts = {(r["strategy"], r["checkpoint"]): r for r in changes.availability(pairs)}
        row = counts["random", changes.FIRST]
        self.assertEqual(row["runs"], 5)
        self.assertEqual(row["at_limit_full"], 2)
        self.assertEqual(row["below_limit_partial"], 1)
        self.assertEqual(row["below_limit_full"], 1)
        self.assertEqual(counts["greedy", changes.FIRST]["below_limit_partial"], 2)
        self.assertEqual(counts["dfs", changes.SECOND]["runs"], 0)
