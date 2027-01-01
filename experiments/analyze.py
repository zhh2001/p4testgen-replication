"""Verify a fixed-budget batch and compute paired coverage differences."""

import argparse
import csv
import math
import random
import sys
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path
from statistics import mean, quantiles

from benchmarks.check import STRATEGIES
from benchmarks.families import frozen

from . import archive_seeds
from .records import checked_design, trials
from .study import COMPILER_BATCHES, SECONDS, TEST_COUNTS, TIME_LIMIT

DFS, RANDOM, GREEDY = STRATEGIES
LABELS = {DFS: "dfs", RANDOM: "random", GREEDY: "greedy"}
CHECKPOINTS = (
    *(f"tests_{n}" for n in TEST_COUNTS[:-1]),
    *(f"seconds_{n}" for n in SECONDS[:-1]),
    "cap",
)


def checkpoints(events):
    """Number of matched tests and covered nodes within the joint limits."""
    observed = [r for r in events if r.observed_ns <= TIME_LIMIT * 10**9]
    sizes = [min(n, len(observed)) for n in TEST_COUNTS[:-1]]
    sizes += [sum(r.observed_ns <= t * 10**9 for r in observed) for t in SECONDS[:-1]]
    sizes.append(len(observed))
    return {
        key: (n, observed[n - 1].covered if n else 0)
        for key, n in zip(CHECKPOINTS, sizes, strict=True)
    }


def program_rows(file, family, by_seed, totals):
    """Give each matched seed one vote, independent of the number of tests."""
    total = next(iter(totals)) if len(totals) == 1 else None
    matched = [s for s, arms in by_seed.items() if total and len(arms) == len(STRATEGIES)]
    base = {
        "file": file,
        "family": family,
        "denominator_mismatch": int(len(totals) > 1),
        "total": total,
        "paired_seeds": len(matched),
    }
    pairs, estimates = [], []
    for checkpoint in CHECKPOINTS:
        key = base | {"checkpoint": checkpoint}
        nodes = defaultdict(list)
        for seed in sorted(matched):
            pair = key | {"seed": seed}
            for strategy, label in LABELS.items():
                size, covered = by_seed[seed][strategy][checkpoint]
                nodes[label].append(covered)
                pair[label + "_tests"] = size
                pair[label + "_covered"] = covered
            pairs.append(pair)
        estimates_at_budget = dict(key)
        for label in LABELS.values():
            counts = nodes[label]
            estimates_at_budget[label + "_full"] = counts.count(total) if matched else None
            estimates_at_budget[label + "_pct"] = (
                Fraction(100 * sum(counts), total * len(matched)) if matched else None
            )
        for baseline in ("random", "dfs"):
            estimates_at_budget[baseline + "_delta_pp"] = (
                estimates_at_budget["greedy_pct"] - estimates_at_budget[baseline + "_pct"]
                if matched
                else None
            )
        estimates.append(estimates_at_budget)
    return pairs, estimates


def family_means(rows, key):
    groups = defaultdict(list)
    for row in rows:
        if row[key] is not None:
            groups[row["family"]].append(row[key])
    return [mean(groups[name]) for name in sorted(groups)]


def family_effects(programs):
    """Expose the program sets and family means behind the compiler contrasts."""
    groups = defaultdict(list)
    for program in programs:
        groups[program["family"], program["checkpoint"]].append(program)
    seeds = len(archive_seeds())
    for (family, checkpoint), rows in sorted(groups.items()):
        complete = [p for p in rows if p["paired_seeds"] == seeds]
        available = [p for p in rows if p["paired_seeds"]]
        result = {
            "family": family,
            "checkpoint": checkpoint,
            "scheduled_inputs": len(rows),
            "complete_inputs": len(complete),
            "available_inputs": len(available),
            "paired_blocks": sum(p["paired_seeds"] for p in rows),
        }
        for label in LABELS.values():
            key = label + "_pct"
            result[key] = mean(p[key] for p in complete) if complete else None
        for baseline in ("random", "dfs"):
            key = baseline + "_delta_pp"
            result[key] = mean(p[key] for p in complete) if complete else None
            result["available_" + key] = mean(p[key] for p in available) if available else None
        yield result


def interval(values):
    if len(values) < 20 or len(set(values)) < 2:
        return None, None
    rng = random.Random(20270101)
    population = [float(x) for x in values]
    n = len(population)
    samples = [math.fsum(rng.choices(population, k=n)) / n for _ in range(10000)]
    cuts = quantiles(samples, n=40, method="inclusive")
    return cuts[0], cuts[-1]


def contrasts(programs):
    for checkpoint in CHECKPOINTS:
        rows = [p for p in programs if p["checkpoint"] == checkpoint]
        complete = [p for p in rows if p["paired_seeds"] == len(archive_seeds())]
        for baseline in ("random", "dfs"):
            key = baseline + "_delta_pp"
            primary = family_means(complete, key)
            available = family_means(rows, key)
            lower, upper = interval(primary)
            yield {
                "checkpoint": checkpoint,
                "baseline": baseline,
                "scheduled_inputs": len(rows),
                "complete_inputs": len(complete),
                "complete_families": len(primary),
                "greedy_minus_baseline_pp": mean(primary) if primary else None,
                "lower_pp": lower,
                "upper_pp": upper,
                "equal_programs_pp": mean(p[key] for p in complete) if complete else None,
                "available_families": len(available),
                "available_blocks_pp": mean(available) if available else None,
            }


def analyze(folders):
    catalog = {r["file"]: r["family"] for r in frozen()}
    batches, binaries = set(), set()
    profiles = defaultdict(lambda: defaultdict(dict))
    totals = defaultdict(set)
    statuses = Counter()
    for folder in folders:
        settings, jobs = checked_design(folder)
        batch = settings["batch"]
        if batch in batches:
            raise ValueError(f"Repeated batch: {batch}")
        batches.add(batch)
        binaries.add(settings["p4testgen_sha256"])
        for row, events, usable in trials(folder, jobs):
            name, strategy = row["file"], row["strategy"]
            arms = profiles[name][int(row["seed"])]
            statuses[name, strategy, row["status"], row["issue"]] += 1
            if events:
                totals[name].add(events[0].total)
            if usable:
                arms[strategy] = checkpoints(events)
    if len(binaries) != 1:
        raise ValueError("Use one generator build")
    if len(batches) > 1 and not batches.issubset(COMPILER_BATCHES):
        raise ValueError("Report each study population separately")

    pairs, programs = [], []
    for name in sorted(profiles):
        p, e = program_rows(name, catalog[name], profiles[name], totals[name])
        pairs.extend(p)
        programs.extend(e)
    results = {
        "statuses": [
            {"file": f, "strategy": s, "status": t, "issue": i, "runs": n}
            for (f, s, t, i), n in sorted(statuses.items())
        ],
        "programs": programs,
        "pairs": pairs,
    }
    if batches == {"tutorial"} or batches == set(COMPILER_BATCHES):
        results["contrasts"] = list(contrasts(programs))
    if batches == set(COMPILER_BATCHES):
        results["family_effects"] = list(family_effects(programs))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new output directory")
    try:
        tables = analyze(args.folders)
        args.output.mkdir(parents=True)
        for table, rows in tables.items():
            if not rows:
                continue
            with (args.output / f"{table}.csv").open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
                writer.writeheader()
                for row in rows:
                    writer.writerow(
                        {
                            k: f"{float(v):.8f}" if isinstance(v, (Fraction, float)) else v
                            for k, v in row.items()
                        }
                    )
    except (KeyError, OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Verified {sum(r['runs'] for r in tables['statuses'])} runs. See {args.output}")


if __name__ == "__main__":
    sys.exit(main())
