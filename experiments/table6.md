# Reading Table 6 across measurement sources

[Table 6](https://jedliu.net/papers/p4testgen-sigcomm2023.pdf#page=15)
asks how many tests and how much time three search strategies need to
reach full statement coverage. The archived rows give generated counts
and rounded coverage. A count at interruption measures progress. It
cannot establish the cost of completing the program.

## Recompute the comparison

From the study root, follow the [two archive commands](README.md#recompute-the-archived-results).
If you already have `runs.csv` and `medians.csv` in `build/archive/`,
only the second command is needed.

```sh
python3 -m experiments.table6
```

Use `--archive DIR` if the recomputed tables are elsewhere. The command
checks the two input table digests and verifies the recorded
[`versions` batch](README.md#compare-input-versions). It writes three tables
to `build/table6/`. Preserve full seed IDs as integers or text.

| Output | Rows | What a row represents |
| --- | ---: | --- |
| `cells.csv` | 12 | One program and strategy in Table 6 |
| `comparisons.csv` | 8 | Coverage-optimized search against one baseline on one program |
| `short_runs.csv` | 90 | One local trial on a historical input at 60 seconds or 1,000 attempts |

The [one-hour protocol](hour.md) covers the three public programs. In
`cells.csv`, `planned_trials` counts assignments in that schedule. A zero
for the Tofino simple switch means that only the historical data are
available. The one-seed pilots and the separate [DASH memory study](memory.md)
cannot fill these cells.

## Which numerical results agree?

The prefixes `paper_`, `archive_` and `runs_` refer to the
[transcribed paper values](published.csv), the archived median row and
the median of ten individual runs. Compute each metric separately.
The archived driver adds a mean row before taking the median. Including
that row reproduces all 36 archived medians to floating-point precision.
Removing it changes all 12 test-count medians. Check `including_mean`
and `runs_only` in `build/archive/medians.csv`.

The two `_display` columns compare each archived median with the
printed paper value. The checks in order are numerical equality, rounding
to the last printed place with halves up, then truncation. `neither`
means neither formatting convention explains the difference. `star`
preserves a paper entry for failure to reach the goal within an hour.
Do not apply this precision check to approximate times per test.

Seven of eight numeric test counts agree exactly. UP4 random backtracking
rounds from 2,463.3 to 2,463. Two of the eight numerical total times
remain unexplained by either display rule. Both are for random backtracking.

| Program | Paper (s) | Archived median (s) | Ten-run median (s) |
| --- | ---: | ---: | ---: |
| Middleblock | 80.92 | 81.493898 | 72.546051 |
| UP4 | 169.3 | 163.6805499 | 148.242107 |

## Does the ordering change?

Report directions when both paper entries are numeric, all ten runs
per strategy lasted at most 3,600 seconds and each ended with rounded
coverage of one. These are descriptive comparisons of observed output
and time. The archive lacks exit codes and exact coverage counts.
For other comparisons the direction fields stay blank. A star cannot
supply ten seed-level outcomes.

In `comparisons.csv`, `lower` means the coverage-optimized (greedy)
strategy generated fewer tests or used less time. For each metric the
three source columns compare medians. The `lower`, `equal` and `higher`
counts compare individual runs paired by seed in `build/archive/runs.csv`.

| Program | Baseline | Greedy tests, median | Baseline tests, median | Greedy generated fewer | Greedy took less time |
| --- | --- | ---: | ---: | ---: | ---: |
| Middleblock | DFS | 63.5 | 25,101.5 | 10/10 | 10/10 |
| Middleblock | Random | 63.5 | 912 | 9/10 | 9/10 |
| UP4 | DFS | 3,554 | 11,977.5 | 10/10 | 9/10 |
| UP4 | Random | 3,554 | 2,206.5 | 3/10 | 3/10 |

These ten-run medians preserve all four reported test-count orderings.
On UP4 the test count favors random backtracking. The paper gives no
numerical margin for treating costs as equivalent.

## When does a displayed one differ from full coverage?

In the archive, 38 durations exceed 3,600 seconds and nine traces first
show one before the final test. These groups can overlap. For DASH random
backtracking, eight durations exceed the limit, four traces end at one
and three first show one before the end. Inspect `over_3600s`,
`final_rounded_one` and `one_before_last` separately. The historical
data cannot identify which individual runs reached exact coverage in time.

The local PTF writers for [PNA](https://github.com/p4lang/p4c/blob/8b6de3c579e717ee278c38041b868e9ef2345f5f/backends/p4tools/modules/testgen/targets/pna/backend/ptf/ptf.cpp#L396)
and [BMv2](https://github.com/p4lang/p4c/blob/8b6de3c579e717ee278c38041b868e9ef2345f5f/backends/p4tools/modules/testgen/targets/bmv2/test_backend/ptf.cpp#L281)
print two significant digits. For `short_runs.csv`, reconstruct that
display from the local exact counts using a single-precision fraction.
Compare `first_display_one` with `first_exact_full` by complete test
position, starting at one. A blank means the event was unobserved.
`display_one_below_full` counts tests that display one with nodes still missing.

In the local DASH greedy trials, eight seeds would display one and seven
reached exact full coverage. Trial 43 timed out at 257/258. In trial 87
the first displayed one occurs at test 34 and exact coverage at test 70.
Trial numbers refer to [the short-budget batch](../results/versions/runs.csv).
This is a diagnostic of measurement precision on a different build and
budget. It cannot repair missing historical measurements.
