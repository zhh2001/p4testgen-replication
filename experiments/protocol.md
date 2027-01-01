# Fixed-budget path selection protocol

This experiment estimates how much statement coverage each search strategy
can obtain within the same resource limits. The measurement is the generator's
integer node count for a completed Packet Test Framework (PTF) test. It does
not verify execution on a switch. This is an independent measurement on the
[pinned build and headers](../benchmarks/README.md). A one-hour comparison
with the original setup would require a separate experiment.

## Population and units

Use the entire [input catalog](../benchmarks/README.md#input-selection)
after exact byte deduplication. Keep compatibility failures in the schedule.
[Family assignments](../benchmarks/families.csv) combine suite names, bug IDs,
numbered variants and token overlap. A family is a conservative grouping for
weighting related inputs. It can miss shared origins or join unrelated programs.

| Batch | Inputs | Use |
| --- | ---: | --- |
| compiler-01 through compiler-12 | 518 | Primary comparison across 240 compiler sample families |
| tutorial | 12 | Describe each exercise and the average within this one suite |
| versions | 5 | Three historical inputs and two revisions, compared by project |
| linked | 11 | Samples grouped with a tutorial or historical project, reported separately |

Partition compiler families in decreasing size, breaking ties by family name.
Assign each whole family to the batch with the fewest inputs, breaking ties by
batch number. Do not pool the other three batches with the compiler samples.
The eight-input resource pilot is excluded. Every scheduled run starts fresh.

## Assignment and stopping

Run all ten [archived seeds](https://zenodo.org/records/10014918) on each
input. Verify their distinct low 32 bits against the logged seeds. For each
batch, start with lexicographically sorted input paths in the outer loop and
seeds in archive order in the inner loop. Shuffle these blocks, then shuffle
depth-first, random backtracking and greedy statement search within each
block. Use Python's random generator seeded once with `budget-v1/` followed
by the batch name. Save the complete order before the first invocation.

Use one process at a time, 3,072 MiB of address space, 60 seconds from
launch and a generator counter limit of 1,000. Stop early on full coverage
or tool termination. Attempts can consume IDs without writing tests.
Keep all statuses, including errors, resource exhaustion and timeouts.
Do not replace failed trials or stop based on observed differences.

## Outcomes

The primary contrast is greedy statement search minus random backtracking
in percentage points at **10 completed tests**, subject to both resource
limits. A positive value favors greedy search. Compare greedy search with
depth-first search as a secondary contrast.

Use the most recent matched report up to each checkpoint. The test
checkpoints use the first 10, 100 or 1,000 completed tests observed within
60 seconds. The time checkpoints use all completed tests observed within
1, 10 or 60 seconds and the same counter limit. The two final checkpoints
coincide. Report how many tests were available. A run ending earlier retains
its achieved coverage within that budget, including partial progress at a
timeout. No later coverage is imputed. The clock includes startup and uses
log receipt time, which precedes test file completion.

Use a trial only if its seed and output checks pass, it has a positive
denominator and at least one matched report, and it ended with `full`,
`test_limit`, `stopped` or `timeout`. A timeout may omit a single final
unwritten test. A checkpoint before the first report has zero covered nodes
in an otherwise usable trial. Require identical denominators within an input.
Flag programs with inconsistent denominators and exclude them from coverage
comparisons. Report missing measurements, no tests, no coverable nodes,
unsupported features, tool failures and memory errors separately. Count full
coverage only when the exact positive numerator and denominator agree.

## Paired estimates

For each input and seed subtract the baseline fraction from the greedy
fraction. Average over the ten seeds per program, then equally over programs
within each family and equally over represented families. The primary analysis
requires all 30 usable trials per program. Report counts of scheduled and
retained inputs and families. As sensitivity checks, also show estimates
using all usable three-strategy blocks and weighting complete programs equally.
These are conditional comparisons. Missing runs may depend on the strategy.

For the full compiler cohort, describe sensitivity to family composition
using the 2.5th and 97.5th percentiles of 10,000 equal-size resamples of
complete-case family means with replacement. Sort by family name and reset
Python's random generator to 20270101 for each contrast. Use linear
interpolation between adjacent sorted values. Hold the ten seeds fixed.
Omit intervals for fewer than 20 represented families or constant contrasts.
Report other batches descriptively. These fixed public corpora do not define
a random sample of deployed programs. No significance tests are planned.
