# Cross-project replication and address space sensitivity

These are separate studies. One checks whether the coverage contrast
extends to programs from other repositories. The other measures how a
process limit affects generation on one historical input. Neither
experiment verifies a test on a switch.

## Reconstruct the assignment

From the study root, using Python 3.11 or later, run

```sh
python3 -m experiments.extension plan
(cd build/plan && sha256sum --check ../../experiments/extension.sha256)
```

The export uses the [frozen program list](../benchmarks/external.csv).
The two JSON files record the project settings. Read seed columns as
integers or text. Trial numbers are local to each schedule.

| Schedule | Trials | Unit kept together |
| --- | ---: | --- |
| `project-probe.csv` | 294 | One program, seed 1, three strategies |
| `projects.csv` | 2,940 | One program, one archived seed, three strategies |
| `memory-current.csv` | 20 | One seed, two limits on the local build |
| `memory-artifact.csv` | 20 | One seed, two limits on the archived binary |

Execute one process at a time in schedule order with a fresh output
directory per trial. Preserve failed trials without substitution. An
interrupted series must identify unstarted rows. Keep all resource pilots
and one-test probes out of the two studies.

## Programs from other repositories

Use all 98 [selected inputs](../benchmarks/external.md) in 19 families.
They come from 21 repositories, include teaching examples and all target
BMv2/v1model. The sampling and similarity rules constrain generalization.
Repository boundaries do not establish independent authorship.

Use the [local build](../benchmarks/README.md#build-p4testgen), headers,
three strategies, ten archived seeds and [fixed-budget definitions](protocol.md).
Shuffle program and seed blocks, then the three strategies within each
block, with Python's random generator seeded by `extension-v1/projects`.
Allow 3,072 MiB of address space, 60 seconds and 1,000 attempts per trial.
Stop early at full statement coverage or tool termination.

After [preparing the external corpus](../benchmarks/external.md), run
the compatibility check separately from the measurements.

```sh
python3 -m experiments.extension project-probe
python3 -m experiments.extension projects
```

The probe uses `extension-v1/project-probe`, seed 1, one attempt and
30 seconds. All inputs remain scheduled regardless of the outcome.
Both commands use the [run and coverage tables](README.md#reading-the-pilot-output).
A nonzero exit can reflect a tool failure on a particular input. Check
the recorded rows against the full schedule before summarizing outcomes.

The primary endpoint is the percentage point difference in generator
statement coverage between greedy search and random backtracking at
10 completed tests, subject to the limits above. Apply the prior
[paired estimates](protocol.md#paired-estimates) separately to this
cohort. Require all ten usable three-strategy blocks per program. Give
each represented family equal weight after averaging seeds and then
programs. Also report the depth-first contrast, all other checkpoints,
all usable blocks and equal program weighting. Show family counts before
and after exclusions. If the timer fired before the measured elapsed
time reached the limit, flag that trial and exclude its block.

Report the estimate after dropping each family in turn, including the
largest family, `p37` (35 programs). Report directions and magnitudes
descriptively. There are fewer than 20 families even before attrition.
Do not combine these observations with the compiler or tutorial estimates.

## Address space sensitivity

On the historical DASH program, random backtracking reported memory
allocation errors in both [one-hour pilots](resources.md). This motivates
a targeted follow-up. The first archived seed was used in the pilots.
Mark it as exploratory and report the other nine seeds separately.
Start all trials afresh.

Within each build, run each archived seed at 4,096 and 5,120 MiB of
virtual address space using Linux `prlimit --as`. Disable core dumps.
Hold the program, header bytes, binary, random backtracking, PTF backend,
statement tracking, performance report, full coverage stop and unlimited
test count fixed within a pair. Use the pilot's generator command with
the scheduled seed and limit. Allow **600 seconds** per invocation to
cover both pilot failures within a common observation window. A trial
that survives this window gives no assurance of completion in one hour.

For each build shuffle the ten seeds, then shuffle five copies of each
limit order using the same random stream. The order seeds are
`extension-v1/memory/current` and `extension-v1/memory/artifact`.
Run the two series separately. Record the executable, headers, host
memory, environment and any container memory limit for each series.

The primary outcome is a failed process with a memory allocation
diagnostic before the deadline. Report the paired counts of failure at
both limits, only the lower, only the higher or neither for each build.
Full coverage, normal early stops and timeouts without a memory error
are non-events within their observed runs. Report them separately.
Treat unidentified signals, other errors, invalid output and timing
discrepancies as indeterminate. Keep their seed pairs outside the four
counts and report why. No limit comparison pools builds.

Report elapsed time, peak resident memory, complete tests and the final
matched node counts by trial. Compare the exact node-count sequence over
each pair's shared prefix. Report a first disagreement by test position.
A matching prefix cannot establish that the same paths were explored.
Do not infer host memory exhaustion from a process allocation failure.
