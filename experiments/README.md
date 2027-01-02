# Path selection measurements

Run the commands from the study root with Python 3.11 or newer. Use a fresh
output directory for each run.

For the original path selection results, see the [Table 6 comparison](table6.md)
and the [one-hour protocol for the three public programs](hour.md).
The [execution guide](hour_run.md) covers preflight, recovery and analysis.

The [extension protocol](extension.md) gives separate schedules for
external projects and the [DASH address space comparison](memory.md).
Use the latter guide to verify the 40 runs with no test count limit.

## Verify the recorded measurements

Read the [fixed-budget protocol](protocol.md) for the population, stopping
rules and contrasts. From the study root, without installing P4Testgen, run

```sh
python3 -m experiments.analyze results/compiler-* --output build/analysis
for batch in tutorial versions linked; do
  python3 -m experiments.analyze "results/$batch" --output "build/$batch"
done
python3 -m experiments.analyze results/projects --output build/project-analysis
```

| Population | Inputs | Runs | Output directory |
| --- | ---: | ---: | --- |
| Compiler samples | 518 | 15,540 | `build/analysis` |
| Tutorial exercises | 12 | 360 | `build/tutorial` |
| Historical inputs and revisions | 5 | 150 | `build/versions` |
| Related samples | 11 | 330 | `build/linked` |
| External projects | 98 | 2,940 | `build/project-analysis` |

The verifier checks each package against `SHA256SUMS` and reconstructs
the assignments. It checks the protocol and catalog digests, effective
seeds, exit states, trace ordering, exact node counts and agreement
with the run summaries. Each package contains run
records, a compressed coverage trace, settings and warning counts by trial.
The trial number is local to a batch. The categories in `diagnostics.csv`
distinguish incomplete parser exception handling, unsupported default action
overrides, unused declarations and other warnings.

| Output | Contents |
| --- | --- |
| `statuses.csv` | Counts of all outcomes by program, strategy and validation issue |
| `pairs.csv` | Test and node counts for each usable three-strategy block at each checkpoint |
| `programs.csv` | Matched seed counts, full coverage counts, mean percentages and paired differences |
| `family_effects.csv` | Program counts, coverage percentages and differences by family for compiler samples or external projects |
| `contrasts.csv` | Greedy minus baseline in percentage points, including sensitivity estimates |
| `leave_one_out.csv` | External project estimates after omitting each scheduled family in turn |
| `timing_flags.csv` | External project timeouts before the measured deadline, written only if present |
| `version_changes.csv` | Within-program strategy differences at both revisions and the change between them |

The labels `random_delta_pp` and `dfs_delta_pp` name the subtracted strategy.
`cap` is the joint endpoint at 1,000 attempts or 60 seconds. Each block
contributes to five checkpoints. Filter to one checkpoint before counting
programs, seeds or families.

For the primary estimate, average `random_delta_pp` over families with at
least one complete program at `tests_10`. Empty cells denote unavailable
estimates. The `available_` columns also use programs with fewer than ten
usable seed blocks. Programs still receive equal weight within a family.
The calculations use exact fractions before rounding for export.

All twelve compiler directories are needed for the compiler family table
and pooled contrasts. The tutorial suite contributes one family, so its
interval columns are blank. Versions, linked inputs and partial compiler
cohorts receive no pooled contrasts.

### Expected compiler results

In `contrasts.csv`, the `tests_10` row for `random` retains 470 of 518
programs from 213 of 240 families. The mean difference is +0.536 percentage
points. The 2.5th and 97.5th percentiles under family resampling are +0.259
and +0.865. In `family_effects.csv`, 23 of these families have a positive
difference, 186 have zero and four have a negative difference.

Each of the 48 excluded programs had the same outcome in all 30 runs.
There were 21 programs with no coverable nodes, 18 with unsupported
features, six without a generated test and three with tool errors.
Even a successful exit can carry warnings. Of the 14,100 retained runs,
12,390 warned about incomplete parser exception handling. Coverage refers
to the generator's node counts. The tests were not replayed on a switch.

### Compare input versions

The `versions` batch uses the same generator and headers for both
[input revisions](../benchmarks/README.md#input-selection). DASH and
Middleblock each have a historical and a revised program. UP4 is identical
at the two revisions and appears once per checkpoint in `programs.csv`.

In `version_changes.csv`, select a checkpoint and a baseline. For each
project, `common_seeds` counts seeds with usable runs for all three
strategies in both versions. Each version uses its own coverable node
count. The two `delta_pp` columns give the mean greedy-minus-baseline
differences over these shared seeds. Subtract the historical difference
from the revised one to obtain `change_pp`. An empty estimate indicates
no shared seed. These comparisons describe two specific changes to the
inputs. The tool build and the time limit differ from the archived study.

At `tests_10` against `random`, expect ten common seeds for both projects.
DASH goes from +28.798 to +31.078 percentage points. Middleblock goes
from +11.200 to −0.035. At `tests_100`, the revised Middleblock difference
is +19.792. Use `pairs.csv` to check the actual test counts. At `seconds_1`,
90 of the 150 runs had yet to report a test, so their coverage at that
checkpoint is zero. All 35 timeouts produced usable tests before the deadline.

### Inspect related samples

The `linked` batch contains eight samples grouped with the tutorials, two
with PINS and one with DASH. Inspect each file in `programs.csv` alongside
its outcomes in `statuses.csv`. Family membership alone does not identify
a pair of revisions. Keep these samples separate from the compiler estimate.

Ten programs have all ten paired seeds. All 30 runs of
`sample/metrics/metrics_test_4.p4` stopped with an unsupported enum width
before producing a test. Its coverage cells are blank. The 36 timeouts on
the DASH and PINS Fabric samples retain their completed tests.

Across `versions` and `linked`, 390 of the 450 usable runs reported
incomplete parser exception handling. Count the trials marked
`partial_parser_exception_handler` in each package's `diagnostics.csv`.

### Inspect external projects

The [external corpus](../benchmarks/external.md) spans 21 repositories
in 19 families. Analyze it separately under the [extension protocol](extension.md).
The interval columns remain blank because fewer than 20 families were
scheduled. In `family_effects.csv`, families with positive `complete_inputs`
contribute to the primary estimate. A complete program has ten usable
three-strategy blocks.

Of 98 programs, 48 from 13 families have all ten blocks. The other 50
have none, so using all available blocks gives the same means. Across
all 30 runs per excluded program, 42 programs encountered unsupported
features, six produced tool errors, one had no coverable nodes and one
timed out without a test. The largest family, `p37`, contributes none
of its 35 programs. Of its 1,050 runs, 998 report an unsupported `clone3`
method, 22 report `recirculate` and 30 report a missing declaration.

Join `results/projects/failures.csv` to `runs.csv` by `trial` to inspect
the failures. Each `unsupported` row identifies the first named unknown
or unimplemented external method when available. The four named labels
cover `clone3`, `mark_to_drop`, `recirculate` and `truncate`. Other methods
map to `other_extern`. Tool errors use the first error message to distinguish
type, lookup and internal errors. Unclassified messages retain the broader
category. Memory errors carry `allocation_error`. These descriptive labels
are assigned during packaging and have no effect on eligibility.
The project package also distinguishes warnings about unsatisfiable
concolic constraints, tainted table keys and unimplemented features on
individual paths in `diagnostics.csv`. Counts refer to warning messages.

In `leave_one_out.csv`, filter by `checkpoint` and `baseline`. Each row
gives the equally weighted mean of the remaining family differences.
`shift_pp` subtracts the original mean from this estimate. Omitting a
family with no complete programs leaves the mean unchanged. If a timeout
occurs before 60 measured seconds, its trial appears in `timing_flags.csv`.
The entire seed block is then excluded at all checkpoints. The original
outcome and any matched reports remain in the package.

At `tests_10`, greedy search exceeds random backtracking by 3.182 percentage
points with equal family weights and 6.580 with equal program weights.
Nine families favor greedy search, three tie and one favors random
backtracking. Dropping one of the 13 represented families gives estimates
from +0.530 to +9.419 points.

At `cap`, the family mean is −4.798 points. Omitting `p55` changes it
to +0.774. Inspect the ten `cap` rows for `project/p55/basic.p4` in
`pairs.csv` alongside `statuses.csv`. Both strategies timed out on every seed. Greedy search
produced one complete test covering 16 of 265 nodes each time. Random
backtracking reached 252 or more nodes on eight seeds and 17 on two.
The test checkpoints limit how many completed tests count. The number
actually available can be smaller, even at `tests_10`.

### Trace differences across test budgets

To see how often a change in the mean reflects a change of direction
within a family, run this descriptive follow-up on the recorded packages.

```sh
python3 -m experiments.budget_changes
```

The command verifies the compiler and external project runs separately.
Both tables under `build/budget-changes/` use the same complete programs as
the primary analysis. They summarize existing traces at several cutoffs.

* `availability.csv` splits runs by whether they supplied 10 or 100 tests
  and whether coverage at that checkpoint was full. A run can finish
  with full coverage before reaching the requested number of tests.
* `transitions.csv` compares the first ten tests with the first hundred
  and with the joint cap. Directions refer to greedy coverage relative
  to each baseline, before rounding. For each cohort, unit, baseline and
  destination, the nine counts sum to the number of units. Each cell's
  `contribution_pp` sums its units' changes in the coverage difference
  and divides by the total number of units across all nine cells.
  Their sum gives the change in the mean, up to display precision.

Of 13 represented external families, nine favor greedy over random
at ten tests. By the joint cap, four of those nine still favor greedy,
four tie and one favors random. Among compiler families, 22 of the
23 initial advantages become ties.

## Rerun a measured batch

Use the [generator setup](../benchmarks/README.md) and Linux `prlimit`.
After preparing the corpus, run

```sh
python3 -m benchmarks.families
python3 -m experiments.study --batch tutorial
python3 -m experiments.analyze build/study/tutorial --output build/reanalysis
```

Replace `tutorial` with a [batch name](protocol.md#population-and-units) to
select another group. Keep timings from different builds separate. The
runner stores the complete order first and flushes each trial to disk.
Exit code 1 after the outcome summary signals failures or inconsistent
coverage measurements. Retain the failing rows in the analysis. The
verifier rejects interrupted batches with missing rows.

To create a compact copy of a completed batch, run
`python3 -m experiments.pack build/study/tutorial --output build/package`.
This checks the trial records and warning counts and omits raw diagnostic
text. The [pilot output guide](#reading-the-pilot-output) describes the
shared measurements and clock.

### Rerun all compiler batches

Use a fresh directory for the series. The following Bash loop runs each
batch once and verifies that all scheduled rows were recorded before
continuing. An outcome summary can return 1 when a program is unsupported.

```bash
(
  set -e
  for batch in compiler-{01..12}; do
    python3 -m experiments.study --batch "$batch" --output "build/raw/$batch" \
      || test "$?" -eq 1
    python3 -m experiments.pack "build/raw/$batch" --output "build/verified/$batch"
  done
  python3 -m experiments.analyze build/verified/compiler-* --output build/compiler-reanalysis
)
```

If a process fails after emitting one or more tests, the matched prefix
remains in the trace. A failed process contributes to `statuses.csv` even
when its prefix is excluded from the coverage estimates.

### Rerun the external projects

Prepare the [external inputs](../benchmarks/external.md) and check the
[assignment](extension.md#reconstruct-the-assignment) first. The following
commands use separate directories for the raw runs, package and analysis.

```sh
python3 -m experiments.extension projects --output build/raw/projects
python3 -m experiments.pack build/raw/projects --output build/verified/projects
python3 -m experiments.analyze build/verified/projects --output build/project-reanalysis
```

After a nonzero runner exit, check for the outcome summary and all 2,940
rows before packaging. Keep the 294 compatibility probes separate. The
verifier rejects probe output and mixed populations.

## Recompute the archived results

Download `p4testgen_aec_sigcomm23.zip` from the
[archived artifact](https://zenodo.org/records/10014918) into `build/`.
The embedded `coverage_data.zip` also works as a standalone input. The script
checks its SHA-256 digest before reading any measurements. This step needs
neither a compiler nor access to Tofino.

```sh
python3 -m experiments.archive build/p4testgen_aec_sigcomm23.zip
python3 -m experiments.table6
```

Expect 120 runs and 2,617,051 trace rows in four programs, three strategies
and ten seeds. Keep the seed columns as integers or text when importing CSVs.

* `build/archive/runs.csv` counts tests in each trace and checks the count and
  final coverage against the matching summary row. Total time comes from that
  row. Trace times start at each run's first test. The first rounded value of
  one can precede the last test. Elapsed times over 3,600 seconds are flagged
  separately. These data lack exact node counts and process exit codes.
* `medians.csv` compares the [paper's appendix on path selection](https://jedliu.net/papers/p4testgen-sigcomm2023.pdf#page=15)
  with the archived summaries and two calculations. [published.csv](published.csv)
  transcribes the table's numeric entries in seconds and test counts.
  A star marks a paper result that did not reach full coverage within an
  hour. A tilde marks an approximation. The archived driver inserts the
  mean before computing the median. `including_mean` repeats this step.
  `runs_only` uses the ten runs alone. All 12 test-count medians change.
  Counts from interrupted runs measure output produced up to interruption.
* `bins.csv` uses 1,000 equal intervals per program and strategy, ending at the
  maximum recorded offset and capped at one hour, following the archived
  plotting script. Each interval includes its right edge. The first includes
  zero. `event_mean` weights every test equally and stays blank for empty bins.
  `last_per_seed_mean` weights all ten seeds equally using each seed's latest
  value at the right edge. It holds the final observation constant after a
  trace ends. `seeds_past_last_event` counts such traces. Check `right_ms`
  before comparing strategies because their time grids differ.

The second command produces 12 cells, eight comparisons and 90 local
short-budget records in `build/table6/`. See the [field guide](table6.md)
for how to distinguish the reported numbers from the new measurements.

## Check which inputs shipped with the original study

Use the full [Zenodo archive](https://zenodo.org/records/10014918) and
the [prepared corpus](../benchmarks/README.md#input-selection).

```sh
python3 -m experiments.overlap build/p4testgen_aec_sigcomm23.zip
```

`build/overlap.csv` compares every input to all `.p4` files under the
archived `p4c/testdata/`. The script verifies the sorted list of paths and
file digests. It checks for identical bytes anywhere in that tree, then for
an identical [token sequence](../benchmarks/README.md#verify-program-families)
after removing comments and whitespace. The first matching path is selected
in lexical order. `same_path` separately records whether the original P4C
path exists, even when the contents differ.

Expect 7,673 archived files. Of the 518 compiler samples, 439 match by
bytes and 79 have no match by bytes or tokens. Of these 79, 61 have an
archived file at the same path and 18 have a new path. None of the 12
tutorial exercises match. An input can be absent from the path selection
comparison in Table 6 and still ship with the tool. A match does not
establish which experiments were run. A changed file can still belong to
the same program family.

To check how this relates to the fixed-budget analysis, join `overlap.csv`
to `build/analysis/programs.csv` by `file`. Select `match=absent`,
`checkpoint=tests_10` and `paired_seeds=10`. This leaves 69 compiler
inputs in 22 families. Seven of these families also contain usable inputs
that match the archive. Keep the original family assignments when
interpreting these counts.

## Measure the pilot workload

Prepare the [pinned inputs and P4Testgen](../benchmarks/README.md) first.
Linux `prlimit` from util-linux enforces the address space limit.

```sh
python3 -m experiments.pilot
```

The default run uses the three reference inputs, both revisions, PINS Fabric
and the basic and flowcache tutorials. It uses the first three archived seeds.
For each program and seed, all three strategies run consecutively in random
order. A separate random stream seeded with 2027 orders the blocks and the
strategies within them. All 72 processes run serially. Each has a 15-second
deadline, a 2,048 MiB address space limit and a 64-test counter limit.
The generator can stop earlier at full statement coverage. This pilot
measures resource use on the local build. It generates Packet Test
Framework (PTF) tests without replay.

To repeat one input with a larger budget, run

```sh
python3 -m experiments.pilot --program revision/dash/dash-pipeline-pna-dpdk.p4 \
  --seeds 1 --max-tests 1000 --seconds 60 --output build/dash
```

This input can exhaust the default address space limit. To check sensitivity
to that limit, repeat the command with `--memory-mib 3072` and a different
output directory. Keep both outcomes.

### Estimate the one-hour workload

The [one-hour pilot](resources.md) runs nine serial processes per build,
each with a deadline of 3,600 seconds and no test count limit. Allow up
to nine hours plus setup and file processing. A single PTF file can take
several gigabytes. To release verified files between trials, run

```sh
python3 -m experiments.resources --discard-ptf --output build/resources
```

### Reading the pilot output

* `build/pilot/settings.json` records budgets, the host configuration and
  digests for the executable and manifest. Join `schedule.csv`, `runs.csv` and
  `coverage.csv` by `trial`. Each run checks the logged seed against the low
  32 bits of the supplied seed. Tool IDs can skip aborted attempts.
* `coverage.csv` pairs generator reports with complete PTF classes in order.
  `observed_ns` is the monotonic time from launch to receipt of a report.
  A report precedes the corresponding file write. A final unmatched report
  after interruption is marked `partial_last_test` and omitted from the curve.
  Test files are discarded after the check. Raw diagnostics under `logs/`
  may contain local paths.
* In `runs.csv`, `elapsed_ns` includes launch and shutdown. `peak_rss_kib`
  is peak resident memory from Linux `wait4`. Negative exit codes identify
  signals. `support_diagnostic` flags messages about incomplete support,
  including warnings on successful runs. Inspect the corresponding log.
* `full` requires matching positive integer counts and a successful exit.
  `test_limit`, `timeout` and `stopped` distinguish a test counter limit, the
  enforced deadline and an earlier successful exit below full coverage.
  `memory_error` requires a failed process and a memory diagnostic.
  A signal alone does not establish memory exhaustion. The pilot exits
  nonzero for invalid measurements, inconsistent denominators, no tests,
  no coverable nodes and tool failures. Completed rows remain available.

Run `python3 -m unittest discover` to check the parsers, schedule, process
deadline and benchmark selection without downloading any inputs.
