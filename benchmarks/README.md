# Benchmark inputs and checks

The [external project corpus](external.md) uses this input catalog to
check for overlap before testing programs from other repositories.

## Build P4Testgen

Use a fresh P4C clone with the [upstream build dependencies](https://github.com/p4lang/p4c/blob/8b6de3c579e717ee278c38041b868e9ef2345f5f/README.md#dependencies).
From the study root, after cloning as described in the [quick start](../README.md#check-the-generator), run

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

With existing P4C and tutorial clones, skip the downloads in the
[setup](../README.md#check-the-generator) and pass their parent directory
to `python3 benchmarks/prepare.py --sources`. Preparation reads pinned Git
objects without changing either working tree. The upstream repositories
provide [P4C](https://github.com/p4lang/p4c/blob/8b6de3c579e717ee278c38041b868e9ef2345f5f/LICENSE)
and [tutorial](https://github.com/p4lang/tutorials/blob/134fcfa1c9e40eccdc6ae8f835084273902e29de/LICENSE)
license files. Both use Apache 2.0 at the pinned revisions. Retain any
file-specific notices when redistributing inputs.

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

## Verify program families

```sh
python3 -m benchmarks.families
```

This recomputes [families.csv](families.csv) from the verified corpus.
Expect 546 inputs in 244 groups. Each file has a distinct token sequence
after stripping comments and whitespace. Near matches remain in the study.

1. Group by project, named suite, issue ID or normalized variant name.
   The [name rules](families.py) combine numbered variants and account for
   architecture suffixes. The tutorial exercises share one suite.
2. Form sets of consecutive seven-token windows. Preserve quoted strings
   and remove windows occurring in more than 10% of inputs. For each pair
   with at least 20 windows per input, link the names when the intersection
   covers at least 80% of the union. Also link pairs with at least 100
   windows per input when the intersection covers at least 80% of the
   smaller set.
3. Take connected components, including links across repositories.
   Each component carries a project name when available, otherwise its
   lexicographically first name. These labels indicate potential dependence,
   without claiming a verified derivation history.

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
