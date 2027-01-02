# DASH address space sensitivity

Does random backtracking encounter a memory allocation failure within
600 seconds under a 4 GiB or 5 GiB per-process address space limit?
The [protocol](extension.md#address-space-sensitivity) pairs two fresh
runs of the same seed on one historical DASH input. It keeps the local
and archived P4Testgen builds separate. This experiment generates tests
offline without replay.

## Recompute the comparison

From the study root with Python 3.11 or later, run

```sh
python3 -m experiments.memory_results analyze results/memory-* --output build/memory
```

Expect 40 trials in 20 pairs. Each build contributes nine primary pairs
and one exploratory pair. The exploratory seed, `7106521602475165645`,
also appeared in the [one-hour pilots](resources.md). Read seeds as
integers or text. Preserve the build label when joining tables.

* `summary.csv` counts pairs with failures at both limits, only 4 GiB
  (`lower_only`), only 5 GiB (`higher_only`) or neither. A pair with an
  indeterminate outcome is counted separately.
* `trials.csv` gives the status, exit code, elapsed nanoseconds, peak
  resident memory in KiB, complete tests and final matched node counts.
  A failure requires an error exit and a memory diagnostic before the
  deadline. Full coverage, normal early stops and timeouts without a
  memory error count as non-events in the observed window. The `reason`
  field identifies indeterminate outcomes, including an unexpected
  signal, an invalid output or a timing discrepancy.
* `pairs.csv` reports the first limit used and the trial numbers at
  both limits. For determinate pairs, `matched_delta` subtracts the
  matched test count at 4 GiB from that at 5 GiB. `covered_delta` gives
  the same difference in final covered nodes when both traces have
  the same positive denominator. `shared_tests` is the shorter matched length.
  `equal_prefix_tests` counts consecutive identical (covered, total)
  node counts from the start. `first_difference` is the first differing
  position, starting at one. It is blank if none differs or if the
  shared length is zero. Matching counts do not establish path identity.

In each `results/memory-*` directory, `schedule.csv` and `runs.csv`
identify the assignments and processes by `trial`. The analyzer checks
the package digests, frozen schedule, program, headers, effective seeds,
diagnostics and trace summaries. `coverage.csv.gz` contains one row per
matched test. Test IDs can skip numbers and the archived build starts
at zero. The measured position counts complete Packet Test Framework
(PTF) classes in order. An interrupted last write can leave one unmatched
report, marked `partial_last_test`.

`diagnostics.csv` counts lines matching the four allocation error
phrases in [the log reader](measure.py). Ordinary heap expansion warnings
alone do not establish failure. The descriptive flag
`sigsegv_after_allocation` records whether the compiler reported exiting
with SIGSEGV after an allocation diagnostic. The operating system exit
code stays in `runs.csv`. The flag does not affect the paired counts.

The process limit covers virtual address space. Peak resident memory
measures physical pages in use.
`settings.json` records the executable digest, Linux environment and
initial control group readings. Compare these with `cgroup_after.json`.
`max` denotes no explicit memory ceiling in that control group, and
`null` means the reading was unavailable.

## Check the recorded outcomes

For each build, select `group=primary` in `summary.csv`. All nine pairs
have allocation failures at both limits. In `pairs.csv`, all nine
`matched_delta` values are positive for each build. The final node count
increases in four local pairs and eight archived pairs. The other pairs
have no increase. The local build reports 258 coverable nodes and the
archived build reports 256.

The exploratory seed has a different outcome on the local build. The
4 GiB process fails after 443.87 seconds. The 5 GiB process reaches the
600-second deadline without a recorded allocation failure or full
coverage. On the archived build, both limits lead to allocation failures.
All ten pairs per build have identical counts over their shared tests.

Of 20 archived processes, 15 report SIGSEGV after an allocation
diagnostic and exit with code 255. For both series, the control group
`oom` and `oom_kill` counters remain at zero. The observations concern
one program, one strategy and a bounded time window. They cannot
establish host memory exhaustion or predict one-hour completion.

## Run the two series

Use Linux with util-linux `prlimit`, the [prepared corpus and local
build](../benchmarks/README.md) and the [verified schedules](extension.md#reconstruct-the-assignment).
Unset `GC_INITIAL_HEAP_SIZE` and `GC_MAXIMUM_HEAP_SIZE`. Allow up to
3 hours 20 minutes of generator time per build plus file processing.
Run one series at a time. Use new output directories.

```sh
python3 -m experiments.memory current --discard-ptf --output build/memory-current
```

For the archived series use the [archived executable setup](resources.md#archived-executable)
to verify the ZIP, load its Docker image and install Python 3.14.4 with
`uv`. The pilot itself is unnecessary. The following Bash command uses
the image's generator and installed headers with the same prepared input.

```bash
(
  set -euo pipefail
  image=$(docker image inspect --format '{{.Id}}' p4lang/p4c:p4testgen_aec_sigcomm23)
  runtime=$(dirname "$(dirname "$(uv python find --managed-python 3.14.4)")")
  mkdir -m 700 build/archived-memory
  docker run --rm --pull=never --network=none --read-only \
    --user "$(id -u):$(id -g)" --cap-drop ALL --security-opt no-new-privileges \
    --pids-limit 128 --tmpfs /tmp:rw,nosuid,nodev,size=256m \
    -v "$PWD/benchmarks:/study/benchmarks:ro" -v "$PWD/experiments:/study/experiments:ro" \
    -v "$PWD/build/corpus:/corpus:ro" -v "$runtime:/runtime:ro" \
    -v "$PWD/build/archived-memory:/out:rw" -w /study \
    --entrypoint /runtime/bin/python3 "$image" -B -u -m experiments.memory artifact \
    --corpus /corpus --headers /usr/local/share/p4c/p4include \
    --discard-ptf --output /out/artifact
)
```

Each series can exit with code 1 after recording all 20 trials, including
allocation failures. Verify that `runs.csv` has 20 data rows and
`cgroup_after.json` exists. Preserve the failed trials. The runner
removes verified PTF files after saving their digests and flushing the
measurements. Files requiring inspection remain in the trial directory.

To verify a rerun and create compact packages without local log text, run

```sh
python3 -m experiments.memory_results pack build/memory-current --output build/verified/memory-current
python3 -m experiments.memory_results pack build/archived-memory/artifact --output build/verified/memory-artifact
python3 -m experiments.memory_results analyze build/verified/memory-* --output build/memory-reanalysis
```
