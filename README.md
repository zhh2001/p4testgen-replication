# P4Testgen path selection

How do depth-first search, random backtracking and coverage-guided search
compare under a fixed budget? This study builds on
[P4Testgen (SIGCOMM 2023)](https://doi.org/10.1145/3603269.3604834).

## Recompute the results with Python 3.11+

```sh
python3 -m experiments.analyze results/compiler-* --output build/analysis
python3 -m experiments.analyze results/tutorial --output build/tutorial
```

Expect 15,540 compiler runs and 360 tutorial runs. See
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
