# P4Testgen path selection

How do depth-first search, random backtracking and coverage-guided search
compare under a fixed budget? This study builds on
[P4Testgen (SIGCOMM 2023)](https://doi.org/10.1145/3603269.3604834).

## Recompute the results with Python 3.11+

```sh
python3 -m experiments.analyze results/compiler-* --output build/analysis
for batch in tutorial versions linked; do
  python3 -m experiments.analyze "results/$batch" --output "build/$batch"
done
python3 -m experiments.analyze results/projects --output build/project-analysis
python3 -m experiments.memory_results analyze results/memory-* --output build/memory
```

Expect 15,540 compiler runs, 360 tutorial runs, 150 version runs,
330 related sample runs and 2,940 external project runs. The separate
[DASH address space study](experiments/memory.md) has 20 pairs. See
[measurements and analysis](experiments/README.md) for outputs and reruns.

## Check the generator

Use Linux with Git and [P4Testgen](benchmarks/README.md#build-p4testgen) on `PATH`.

```sh
git clone --no-checkout https://github.com/p4lang/p4c.git build/sources/p4c
git clone --no-checkout https://github.com/p4lang/tutorials.git build/sources/tutorials
python3 benchmarks/prepare.py
python3 benchmarks/check.py
```

Expect 546 inputs and nine successful checks in `build/check/checks.csv`.
