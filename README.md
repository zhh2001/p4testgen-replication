# P4Testgen path selection

How do depth-first search, random backtracking and coverage-guided search
compare when generating tests for P4 programs under a fixed budget?
This study builds on [P4Testgen (SIGCOMM 2023)](https://doi.org/10.1145/3603269.3604834).

## Check the setup

Use Linux with Git, Python 3.11 or newer and
[P4Testgen](benchmarks/README.md#build-p4testgen) on `PATH`.

```sh
git clone --no-checkout https://github.com/p4lang/p4c.git build/sources/p4c
git clone --no-checkout https://github.com/p4lang/tutorials.git build/sources/tutorials
python3 benchmarks/prepare.py
python3 benchmarks/check.py
```

With existing clones, skip both downloads and pass their parent directory
to `prepare.py --sources`. The scripts read pinned commits without changing
either working tree.

Expect 546 distinct inputs and nine successful generation checks in
`build/check/checks.csv`. This check generates one test per program and
strategy on the three reference inputs. It requires no switch or controller.

See [Benchmark inputs and checks](benchmarks/README.md) for selection rules,
the full compatibility check and how to interpret its output.
