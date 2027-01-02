# One-hour protocol for the public programs in Table 6

The question is whether coverage-optimized search still needs fewer
generated tests than depth-first search (DFS) and random backtracking
when the goal is full statement coverage within an hour. Compare each
baseline separately, within each program. An unfinished run can produce
very few tests. Count completions before comparing costs.

This protocol specifies a new measurement using the archived executable. The
[paper](https://jedliu.net/papers/p4testgen-sigcomm2023.pdf#page=15)
reports ten seeds per strategy. The [artifact](https://zenodo.org/records/10014918)
supplies the driver, coverage records and a Docker image. Its Table 6
instructions identify three runnable inputs. The Tofino executable
and corresponding modified simple switch are unavailable in this setup.
Keep its 30 historical records in the [archive comparison](table6.md).

## Reconstruct the assignment

From the study root with Python 3.11 or later, run

```sh
python3 -m experiments.hour
```

This verifies a schedule of **90 fresh processes in 30 blocks** against
[the frozen digests](hour.sha256). It writes `schedule.csv`, `settings.json`
and `SHA256SUMS` under `build/hour-plan/`. It does not launch P4Testgen.
For a source check, use the full ZIP and the
[prepared corpus](../benchmarks/README.md#input-selection) in a separate invocation.

```sh
python3 -m experiments.hour --archive build/p4testgen_aec_sigcomm23.zip \
  --corpus build/corpus --output build/checked-hour-plan
```

The second command checks the full ZIP digest, the input catalog,
all three programs and all four headers. The program paths below are
relative to `p4c/testdata/p4_16_samples/` in the ZIP. Use the historical
sources only, even when a revised program has the same file name.

| Archive label | Input | Target and architecture |
| --- | --- | --- |
| `pins_middleblock` | `pins/pins_middleblock.p4` | BMv2 / v1model |
| `up4` | `omec/up4.p4` | BMv2 / v1model |
| `dash-pipeline-pna` | `dash/dash-pipeline-pna-dpdk.p4` | DPDK / PNA |

Use the ten seeds returned by `archive_seeds()` for the 64-bit driver. Keep
the full decimal seed on the command line and verify its low 32 bits
in the log. Each round uses one seed on all three programs. Each block
contains one program and three consecutive strategies. Use the complete
order in `schedule.csv`. Python's `random.Random("table6-v1/artifact")`
shuffles the seeds and balances program and strategy positions. Each
strategy occupies each position three or four times per program. Each
of the six strategy orders occurs five times across the study.

The original driver grouped runs by strategy. Interleaving reduces
confounding with machine load over time. Run serially on one host.
Keep the order across pauses. No measurements from the
[resource pilots](resources.md), [address space study](memory.md) or
[short budgets](protocol.md) enter these blocks. Include all ten seeds
for comparability. Also report the nine-seed results omitting the pilot
seed `7106521602475165645`. All DASH random seeds have appeared in the
address space study. The repeated seeds do not form a holdout sample.

## Measurement and resource limits

Verify the image ID, executable and installed header digests against
`settings.json`. Use the image's installed include directory because
the driver's build directory is missing. Keep the driver's PTF back end,
statement tracking, performance report, `MAX_NODE_COVERAGE` stop and
`--max-tests 0` for unlimited attempts. Leave the optional garbage
collector heap settings unset. Run without network access or switch replay.

Use a fresh Linux container per trial. Leave process virtual address
space unlimited. Limit the **whole container** to 5 GiB with no swap
and each file to 8 GiB. Disable core dumps. These are additional
resource controls. The 5 GiB control includes the harness and charged
file cache. It differs from the earlier per-process address space limit.
Verify the effective limits, including `memory.max` and `memory.swap.max`,
before starting. Record the host CPU, kernel, available memory, runtime,
limits and control group memory events. Check free space on the backing
disk as well as the guest filesystem. Pause between trials if a file of
the maximum size plus logs cannot fit.

Allow 3,600 seconds per generator, at most 90 hours of nominal generator
budget plus setup and validation. Start the monotonic clock immediately
before process creation inside the container. Stop at process collection,
excluding container setup and file checking. Terminate the process group at
the deadline. Record the timer outcome, actual elapsed nanoseconds, peak
resident memory, exit code or signal, diagnostics and observed report times.
Record the original driver's timestamp count separately from the number of
complete Packet Test Framework (PTF) classes. Match classes to log reports by
test ID and order. IDs may start at zero or skip numbers. Retain the exact
covered and total node counts, output sizes and digests. Flush verified
records before removing generated tests. Retain ambiguous output for review.

Keep each attempted assignment, including failures. Do not rerun an
interrupted process to replace a measurement. Resume at the first unstarted
trial, recording interruptions and pauses. Stop the series for incorrect
inputs, limits, executable or recording faults. Report any unstarted rows
and the cause if the series cannot be completed.

## Outcomes and analysis

For each program require consistent positive denominators across strategies,
nondecreasing coverage, the expected seed, and agreement between complete
classes and reports. An interruption can leave a single trailing report
without a complete class. Exclude that report. Flag other mismatches,
missing records, ambiguous termination, a timer firing before 3,600
measured seconds or a normal exit first observed after the deadline.
Withhold a program's cost ranking if its denominators disagree.

* A completion requires a verified, normal exit by the deadline and a
  final matched count with covered equal to total. Record the first such
  matched position, counting from one. Treat additional matched tests after
  that position as a stop-rule discrepancy and mark the outcome indeterminate.
* Report timeouts, normal early stops below full coverage, zero coverable
  nodes, no tests, unsupported features, other errors, and memory or file
  limit failures separately. Use diagnostics, exit status and per-trial
  control group events to distinguish allocation errors and out-of-memory
  kills. An unexplained signal alone cannot establish a memory failure.
* Count verified completions out of ten scheduled seeds per cell.
  For each baseline tabulate both complete, greedy only, baseline only,
  neither and indeterminate. A pair is indeterminate if either observation
  is missing or invalid. Also give the best-case per-strategy count if all unknown
  outcomes had completed. Resource failures are observed noncompletions
  under these controls. List them explicitly when interpreting the one-hour
  stars. They cannot establish an unconstrained one-hour failure.

For pairs where both complete, subtract the baseline's complete-test count
from greedy's, and likewise subtract elapsed times. Report each difference,
the paired median, counts below, at and above zero, and the number of pairs.
Leave costs blank without joint completions. Compare the direction of the
two ten-run test-count medians with the paper only when both strategies have
ten valid completions and numeric entries. Report lower, tied or higher
without imposing an equivalence margin for UP4. Check whether a median
advantage holds on every seed by listing any completed pair with equal
or higher greedy cost. Report elapsed time separately because hardware
and timing differ.

Give a median cost per strategy over completed runs with its denominator.
For time per test, first divide each elapsed time by its complete test count.
Never include aggregate rows as runs. Preserve output counts at interruption
as progress only. For a paper star, show the number of verified completions
and the stop causes for the remaining seeds. Do not assign the star to
individual historical seeds. The three programs are case studies.
Make no pooled significance or cross-build speed claims.
