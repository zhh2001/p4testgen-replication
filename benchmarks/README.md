# Benchmark inputs and checks

## Build P4Testgen

Use a fresh P4C clone with the [upstream build dependencies](https://github.com/p4lang/p4c/blob/8b6de3c579e717ee278c38041b868e9ef2345f5f/README.md#dependencies).
From the study root, after cloning as described in the [quick start](../README.md#check-the-setup), run

```sh
git -C build/sources/p4c checkout --detach 8b6de3c579e717ee278c38041b868e9ef2345f5f
cmake -S build/sources/p4c -B build/compiler -DCMAKE_BUILD_TYPE=Release \
  -DENABLE_TEST_TOOLS=ON -DENABLE_TOFINO=OFF
cmake --build build/compiler --target p4testgen --parallel 2
export PATH="$PWD/build/compiler:$PATH"
```

The reference build uses P4C 1.2.5.10 and its bundled Z3 4.13.3. Use
`check.py --binary PATH` to select a different executable. Each run records
the executable's SHA-256 digest in `binary.sha256`.

## Input selection

| Group | Inputs | Source |
| --- | ---: | --- |
| Reference | 3 | [P4C 44bf90f](https://github.com/p4lang/p4c/tree/44bf90f32553f59a0e22144023638fcdab51116d/testdata/p4_16_samples) versions of Middleblock, UP4 and DASH from the [archived study](https://doi.org/10.5281/zenodo.10014918) |
| Revision | 2 | Updated Middleblock and DASH at [P4C 8b6de3c](https://github.com/p4lang/p4c/tree/8b6de3c579e717ee278c38041b868e9ef2345f5f/testdata/p4_16_samples) |
| Sample | 529 | Other eligible programs under `testdata/p4_16_samples` at the same revision |
| Tutorial | 12 | [P4 tutorials 134fcfa](https://github.com/p4lang/tutorials/tree/134fcfa1c9e40eccdc6ae8f835084273902e29de/exercises) under `exercises/*/solution/*.p4` |

The selector looks for a direct architecture include, the corresponding
package name (`V1Switch` or `PNA_NIC`) and a `main` instance after stripping
comments. It accepts only the core and architecture headers listed in
`headers.csv`. All groups use the same headers from P4C 8b6de3c. The first
copy of each distinct byte sequence is retained in table order. UP4 is
identical across the two revisions. Related variants can still share code.

`prepare.py` writes `manifest.csv` with source paths, revisions and SHA-256
digests. `excluded.csv` records each rejected candidate and any duplicate's
retained path. The check verifies all three catalogs and every selected file.
If a digest differs, recreate the corpus in a fresh directory with `--output`
and pass that directory to the check with `--corpus`.

## Check all inputs

```sh
python3 benchmarks/check.py --all --jobs 3 --output build/compatibility
```

Each input gets three separate P4Testgen invocations with seed 1, a 30-second
timeout and a limit of one Packet Test Framework (PTF) test. The check reads
the integer counts from the generator log. It does not run the PTF tests.

`checks.csv` records the strategy, status, covered and total statement nodes,
and process exit code. A `generated` row requires PTF output and valid counts.
`no_nodes` records a zero denominator. `no_test` marks a successful process
that emitted no test. Inspect `logs/` for these cases, tool errors, timeouts
and unexpected output. Exit code 1 means at least one check did not yield
`generated`. All rows remain available. Use a fresh output directory to rerun.
