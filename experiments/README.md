# Path selection measurements

Run the commands from the study root with Python 3.11 or newer. Each command
writes to a new directory. Use `--output` to keep separate runs.

## Recompute the archived results

Download `p4testgen_aec_sigcomm23.zip` from the
[archived artifact](https://zenodo.org/records/10014918) into `build/`.
The embedded `coverage_data.zip` also works as a standalone input. The script
checks its SHA-256 digest before reading any measurements. This step needs
neither a compiler nor access to Tofino.

```sh
python3 -m experiments.archive build/p4testgen_aec_sigcomm23.zip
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
