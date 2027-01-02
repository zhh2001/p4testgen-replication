"""Verify a recorded prefix or analyze a finalized one-hour series."""

import argparse
import csv
from collections import Counter
from fractions import Fraction
from pathlib import Path
from statistics import median

from benchmarks.check import STRATEGIES

from . import archive_seeds, hour
from .hour_verify import (
    finalized,
    read,
    verified_record,
    verify_environment,
    verify_plan,
)
from .table6 import GREEDY, direction

PAIR_OUTCOMES = ("both", "greedy_only", "baseline_only", "neither", "indeterminate")
METRICS = ("matched", "elapsed_ns")
MEASUREMENTS = (
    "effective_seed",
    "status",
    "issue",
    "exit_code",
    "elapsed_ns",
    "timer_ns",
    "peak_rss_kib",
    "user_s",
    "system_s",
    "warnings",
    "allocation_error",
    "file_error",
    "ptf_tests",
    "timestamps",
    "reports",
    "matched",
    "first_full",
    "covered",
    "total",
    "ptf_bytes",
    "ptf_sha256",
)


def records(root, *, require_all):
    jobs = verify_plan(root)
    count = finalized(root, jobs)
    if require_all and count != len(jobs):
        raise ValueError(f"Only {count}/{len(jobs)} trials finalized")
    env = read(root / "environment.json")
    verify_environment(env)
    for job in jobs[:count]:
        row = verified_record(root, job, env)
        index = job["trial"]
        sealed = read(root / f"{index:03}.done.json")
        start = read(root / f"{index:03}" / "start.json")
        record = job | {k: sealed[k] for k in ("outcome", "reason", "docker_oom", "worker_exit")}
        record["available"] = start["available"]
        record.update({k: row[k] if row else None for k in MEASUREMENTS})
        for k in ("oom", "oom_kill"):
            record[k] = row["after"][k] - start["before"][k] if row else None
        yield record


def pair(greedy, baseline, consistent):
    if (greedy["program"], greedy["seed"]) != (baseline["program"], baseline["seed"]):
        raise ValueError("Pair crosses programs or seeds")
    a, b = greedy["outcome"], baseline["outcome"]
    if "indeterminate" in (a, b):
        result = "indeterminate"
    elif a == b == "full":
        result = "both"
    elif a == "full":
        result = "greedy_only"
    elif b == "full":
        result = "baseline_only"
    else:
        result = "neither"
    row = {
        "program": greedy["program"],
        "seed": greedy["seed"],
        "pilot_seed": int(greedy["seed"] == archive_seeds()[0]),
        "baseline": baseline["strategy"],
        "greedy_trial": greedy["trial"],
        "baseline_trial": baseline["trial"],
        "greedy_outcome": a,
        "baseline_outcome": b,
        "pair_result": result,
        "denominator_mismatch": int(not consistent),
    }
    for k in METRICS:
        row[k + "_delta"] = greedy[k] - baseline[k] if result == "both" and consistent else None
    return row


def cell(key, rows, reference):
    counts = Counter(r["outcome"] for r in rows)
    complete = [r for r in rows if r["outcome"] == "full"]
    summary = key | {
        "strategy": rows[0]["strategy"],
        "paper_tests": reference["tests"],
        "paper_elapsed_s": reference["elapsed_s"],
        "scheduled": len(rows),
        "full": len(complete),
        "noncompletion": len(rows) - counts["indeterminate"] - len(complete),
        "indeterminate": counts["indeterminate"],
        "best_case_full": len(complete) + counts["indeterminate"],
    }
    for k in METRICS:
        summary[k + "_median"] = median(r[k] for r in complete) if complete else None
    summary["seconds_per_test_median"] = None
    if complete:
        per_test = median(Fraction(r["elapsed_ns"], r["matched"]) for r in complete)
        summary["seconds_per_test_median"] = float(per_test / 10**9)
    return summary


def contrast(key, greedy, base, paired):
    counts = Counter(p["pair_result"] for p in paired)
    info = key | {"baseline": base["strategy"], "scheduled": len(paired)}
    info.update({name: counts[name] for name in PAIR_OUTCOMES})
    for k in METRICS:
        values = [p[k + "_delta"] for p in paired if p[k + "_delta"] is not None]
        info[k + "_delta_median"] = median(values) if values else None
        for name, sign in (("lower", -1), ("equal", 0), ("higher", 1)):
            info[k + "_" + name] = (
                sum(((v > 0) - (v < 0)) == sign for v in values) if values else None
            )
    info.update(paper_order=None, measured_order=None, order_agrees=None)
    if not key["denominator_mismatch"] and counts["both"] == 10:
        paper = direction(greedy["paper_tests"], base["paper_tests"])
        if paper is not None:
            observed = direction(greedy["matched_median"], base["matched_median"])
            info.update(
                paper_order=paper, measured_order=observed, order_agrees=int(paper == observed)
            )
    return info


def analyze(rows):
    """All costs are conditional on completion. Each comparison stays within a program."""
    grid = {(r["program"], r["strategy"], r["seed"]): r for r in rows}
    expected = {(j["program"], j["strategy"], j["seed"]) for j in hour.schedule()}
    if len(grid) != len(rows) or grid.keys() != expected:
        raise ValueError("Expected one result per scheduled program, strategy and seed")
    with Path(__file__).with_name("published.csv").open(newline="") as f:
        paper = {(r["program"], r["strategy"]): r for r in csv.DictReader(f)}
    cells, pairs, contrasts, stops = [], [], [], []
    seeds = archive_seeds()
    for program in hour.PROGRAMS:
        totals = {r["total"] for r in rows if r["program"] == program and r["total"]}
        consistent = len(totals) == 1
        comparisons = {}
        for strategy in STRATEGIES:
            if strategy == GREEDY:
                continue
            comparisons[strategy] = [
                pair(grid[program, GREEDY, s], grid[program, strategy, s], consistent)
                for s in seeds
            ]
            pairs.extend(comparisons[strategy])
        for name, selected in (("all", seeds), ("without_pilot", seeds[1:])):
            key = {
                "program": program,
                "group": name,
                "denominator_mismatch": int(not consistent),
                "total": next(iter(totals)) if consistent else None,
            }
            summaries = {}
            for strategy in STRATEGIES:
                runs = [grid[program, strategy, s] for s in selected]
                summary = cell(key, runs, paper[program, strategy])
                summaries[strategy] = summary
                cells.append(summary)
                counts = Counter((r["outcome"], r["reason"]) for r in runs)
                for (status, reason), n in sorted(counts.items()):
                    stops.append(
                        key | {"strategy": strategy, "outcome": status, "reason": reason, "runs": n}
                    )
            for strategy, group in comparisons.items():
                matched = [r for r in group if r["seed"] in selected]
                contrasts.append(contrast(key, summaries[GREEDY], summaries[strategy], matched))
    return {
        "trials": rows,
        "cells": cells,
        "stops": stops,
        "pairs": pairs,
        "comparisons": contrasts,
    }


def export(tables, output):
    output.mkdir(parents=True)
    for name, rows in tables.items():
        with (output / (name + ".csv")).open("x", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("verify", "analyze"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.action == "verify" and args.output:
        parser.error("verify only reads finalized records")
    output = args.output or Path("build/hour-analysis")
    try:
        rows = list(records(args.root, require_all=args.action == "analyze"))
        print(f"Verified {len(rows)}/{len(hour.schedule())} finalized assignments.")
        if args.action == "analyze":
            export(analyze(rows), output)
            print(f"See {output}")
    except (KeyError, OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
