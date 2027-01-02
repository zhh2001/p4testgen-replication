# Run the one-hour series

Use the [frozen Table 6 protocol](hour.md) for the assignment, stopping
rules and comparisons. The runner creates one container per trial and
measures only the generator inside it. The 90 trials run in sequence.
Allow up to 90 hours of generator time plus setup, output checks and
any pauses. No switch or controller is needed.

## Requirements and preflight

Use a Linux x86-64 host with Python 3.11 or newer, a local Docker daemon
with cgroup v2 memory and swap controls, and access to the Docker CLI
as a regular user. Prepare the [input corpus](../benchmarks/README.md#input-selection)
and the full [archived artifact](https://zenodo.org/records/10014918).
Follow the [archived executable setup](resources.md#archived-executable)
through image loading and installation of Python 3.14.4 with `uv`.
Skip the pilot. The trial containers use the image ID in the plan.

From the study root in Bash, run the following commands. The ZIP is
`build/p4testgen_aec_sigcomm23.zip` and the corpus is `build/corpus`.
Use `--archive` and `--corpus` to override those paths. Set `BACKING` to
a directory on the actual backing disk. The default below applies to
native Linux with the output on the study filesystem. For WSL, first
set `BACKING` to the mounted Windows drive holding the virtual disk.

```bash
runtime=$(dirname "$(dirname "$(uv python find --managed-python 3.14.4)")")
opts=(--runtime "$runtime" --backing "${BACKING:-$PWD}" --output build/hour-raw)
python3 -m experiments.hour_run check "${opts[@]}"
```

The check reads the archive and runs a disposable container without
starting P4Testgen. Expect confirmation of the image, executable, inputs,
headers and limits. A failure calls for checking the image ID, mount
permissions, Python installation and cgroup settings. The runner checks
each trial container again before launching the generator.

## Start and monitor

Keep the source tree, corpus, runtime and output paths stable until the
series finishes. Use a new output directory and a persistent terminal.

```bash
python3 -m experiments.hour_run run "${opts[@]}"
```

From another terminal, inspect the latest assignment or recheck all
finalized records, including their compressed logs and coverage traces.

```sh
python3 -m experiments.hour_run status --output build/hour-raw
python3 -m experiments.hour_results verify build/hour-raw
```

The initial order check reports that it started no generator. A
`Starting` line then identifies each new process. The dispatcher
returns zero after recording the whole schedule, even with generator
failures. Use `outcome` to interpret each run.

The dispatcher checks both filesystems before a fresh launch. It pauses
with exit code 2 below 10 GiB free on either one, allowing 8 GiB for
a file and 2 GiB for other output. To request a pause at the next
boundary, create `build/hour-raw/PAUSE`. The journal distinguishes
a pause from an execution error. Check disk space again after a pause.
Remove the marker if present, then use the same Bash options to resume.

```bash
rm -f build/hour-raw/PAUSE
python3 -m experiments.hour_run resume "${opts[@]}"
```

If the dispatcher stops, a launched container may still be running.
Resume checks the environment and previous records, waits for an
existing container or collects its exit state, and never relaunches an
attempted slot. Preserve container IDs and trial folders. If the worker
itself stops after the launch checkpoint, the dispatcher records
`worker_interrupted` and stops for inspection. If a checksum or
assignment check fails, preserve the evidence and investigate the
recording fault before continuing.

## Records

* `plan/` contains the frozen schedule and settings. `environment.json`
  records the mounted inputs, runtime, CPU, kernel and effective limits.
  `journal.jsonl` records launches, pauses, finalization and cleanup.
* For trial 1, `001.cid.json` identifies the container. `001/start.json`
  records the assignment, command, available memory and initial control
  group counters. `001/record.json` records the process, file digests,
  counts and final counters. `001.done.json` records the host's check
  of the worker exit, Docker memory flag and generator outcome.
* Each trial folder includes `generator.log.gz`, `coverage.csv.gz` and
  any performance report. Trace times are observed nanoseconds from
  process launch. Test position counts complete PTF classes in order.
  The host rechecks the log, trace and PTF digest before removing the
  verified test file. Keep files retained for inspection. Raw logs and
  container IDs are local diagnostics.

## Recompute the analysis

After all 90 slots have a final record, run

```sh
python3 -m experiments.hour_results analyze build/hour-raw --output build/hour-analysis
```

The command refuses a partial schedule. The five CSV tables keep
completion and cost separate. Read seeds as exact integers or text.

| Table | Interpretation |
| --- | --- |
| `trials.csv` | One row per slot. `status` is the generator log category. `outcome` also uses the timer, exit signal and control group events. `reason` explains an indeterminate result. |
| `cells.csv` | Counts and completion-conditional medians for each strategy. `best_case_full` adds only indeterminate slots. Time per test uses each completed run's elapsed time divided by its matched count. |
| `stops.csv` | Counts by outcome and reason, including completions. |
| `pairs.csv` | One row per seed and baseline. Deltas subtract the baseline from greedy search. A blank delta means the costs cannot be compared. |
| `comparisons.csv` | Counts for the five pair outcomes and signed cost differences. Order agreement requires numeric paper values and ten joint completions with consistent denominators. |

`all` includes ten seeds. `without_pilot` omits the seed used in the
one-hour pilots. The two groups overlap. The pair table lists each
seed once per comparison and identifies the pilot seed. The
`matched` metric counts verified tests. `elapsed_ns` measures time
in nanoseconds and `peak_rss_kib` measures peak resident memory in KiB.
A memory kill in these containers describes the 5 GiB experiment.
It cannot establish what would happen with an unrestricted budget.
