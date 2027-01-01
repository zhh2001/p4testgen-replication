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

from benchmarks import external
from benchmarks.check import STRATEGIES
from benchmarks.families import frozen

from . import archive_seeds
from .records import checked_design, early_timeout, trials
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
    """Expose the program sets and family means behind the contrasts."""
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


def leave_one_out(effects):
    """Remove each scheduled family from the complete-program estimate in turn."""
    for checkpoint in CHECKPOINTS:
        rows = [r for r in effects if r["checkpoint"] == checkpoint]
        complete = [r for r in rows if r["complete_inputs"]]
        for baseline in ("random", "dfs"):
            key = baseline + "_delta_pp"
            full = mean(r[key] for r in complete) if complete else None
            for omitted in rows:
                kept = [r for r in complete if r["family"] != omitted["family"]]
                estimate = mean(r[key] for r in kept) if kept else None
                yield {
                    "checkpoint": checkpoint,
                    "baseline": baseline,
                    "omitted_family": omitted["family"],
                    "omitted_scheduled_inputs": omitted["scheduled_inputs"],
                    "omitted_complete_inputs": omitted["complete_inputs"],
                    "remaining_complete_inputs": sum(r["complete_inputs"] for r in kept),
                    "remaining_complete_families": len(kept),
                    "greedy_minus_baseline_pp": estimate,
                    "shift_pp": estimate - full if kept else None,
                }


def version_changes(programs, pairs):
    """Compare strategy differences on the seeds usable in both input versions."""
    index = {(p["file"], p["checkpoint"]): p for p in programs}
    blocks = defaultdict(dict)
    for row in pairs:
        blocks[row["file"], row["checkpoint"]][row["seed"]] = row

    for (file, point), revision in index.items():
        if not file.startswith("revision/"):
            continue
        original = "reference/" + file.removeprefix("revision/")
        reference = index[original, point]
        if reference["family"] != revision["family"]:
            raise ValueError(f"Version pair spans distinct families: {file}")
        before, after = blocks[original, point], blocks[file, point]
        common = before.keys() & after.keys()
        for baseline in ("random", "dfs"):
            old = paired_difference(before, common, baseline)
            new = paired_difference(after, common, baseline)
            yield {
                "family": revision["family"],
                "reference": original,
                "revision": file,
                "checkpoint": point,
                "baseline": baseline,
                "reference_total": reference["total"],
                "revision_total": revision["total"],
                "common_seeds": len(common),
                "reference_delta_pp": old,
                "revision_delta_pp": new,
                "change_pp": new - old if common else None,
            }


def paired_difference(blocks, seeds, baseline):
    if not seeds:
        return None
    rows = (blocks[seed] for seed in seeds)
    return mean(
        Fraction(100 * (row["greedy_covered"] - row[baseline + "_covered"]), row["total"])
        for row in rows
    )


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
    batches, binaries = set(), set()
    profiles = defaultdict(lambda: defaultdict(dict))
    totals = defaultdict(set)
    statuses = Counter()
    timing_flags = []
    for folder in folders:
        settings, jobs = checked_design(folder)
        batch = settings["batch"]
        if batch in batches:
            raise ValueError(f"Repeated batch: {batch}")
        batches.add(batch)
        binaries.add(settings["p4testgen_sha256"])
        for row, events, usable in trials(folder, jobs, batch=batch):
            name, strategy = row["file"], row["strategy"]
            arms = profiles[name][int(row["seed"])]
            statuses[name, strategy, row["status"], row["issue"]] += 1
            if early_timeout(row):
                timing_flags.append(
                    {key: row[key] for key in ("trial", "file", "seed", "strategy", "elapsed_ns")}
                    | {"flag": "timeout_before_limit"}
                )
            if events:
                totals[name].add(events[0].total)
            if usable:
                arms[strategy] = checkpoints(events)
    if len(binaries) != 1:
        raise ValueError("Use one generator build")
    if len(batches) > 1 and not batches.issubset(COMPILER_BATCHES):
        raise ValueError("Report each study population separately")

    projects = batches == {"projects"}
    all_compilers = batches == set(COMPILER_BATCHES)
    inputs = external.catalog() if projects else frozen()
    catalog = {r["file"]: r["family"] for r in inputs}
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
    if projects or all_compilers or batches == {"tutorial"}:
        results["contrasts"] = list(contrasts(programs))
    if projects or all_compilers:
        results["family_effects"] = list(family_effects(programs))
    if projects:
        results["leave_one_out"] = list(leave_one_out(results["family_effects"]))
        if timing_flags:
            results["timing_flags"] = timing_flags
    if batches == {"versions"}:
        results["version_changes"] = list(version_changes(programs, pairs))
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
