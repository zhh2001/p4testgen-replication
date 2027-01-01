# External project inputs

The [program list](external.csv) contains 98 BMv2/v1model inputs from
21 repositories in 19 families. To reconstruct the [experiment
schedules](../experiments/extension.md) alone, no source download is needed.

## Rebuild the corpus

Start from the study root with Git, Python 3.11 or later, the
[prepared input corpus](README.md#input-selection) in `build/corpus` and
the full [SIGCOMM artifact](https://zenodo.org/records/10014918) in `build/`.

```sh
python3 -m benchmarks.external build/p4testgen_aec_sigcomm23.zip --fetch \
  --sources build/project-sources
cmp benchmarks/external.csv build/external/manifest.csv
```

`--fetch` downloads missing commits to bare Git repositories without
checking out files or running project scripts. The command above uses
`build/project-sources/<id>` to keep the cache separate from the default
measurement directory `build/projects`.
If a transfer fails, rerun the command to use completed downloads.
Omit `--fetch` and keep the same `--sources` path to work offline.
Use `--output` to create another corpus. The output directory
must be new. Once the corpus passes verification, the Git cache is needed
only for offline reconstruction.

Expect 98 rows in `manifest.csv`, 912 in `excluded.csv` and 171 in
`sources.csv`. The last table covers the selected files, their local
dependencies and four pinned P4C headers. The script verifies these
tables and every copied file with SHA-256. A source path of the form
`project/<id>/<path>` identifies the repository in [projects.csv](projects.csv)
and the original path at its pinned revision. The roster records the
license file and digest at that revision. Keep any file-specific notices
when reusing an input.

The tables preserve upstream paths. When writing the corpus, the script
replaces spaces with underscores to avoid preprocessor argument splitting.
Only `project/p09/CG setup/int.p4` needs this mapping. The file contents,
program identifier and schedule remain unchanged. A collision stops
preparation.

## Sampling frame

The roster freezes three [GitHub repository searches](https://docs.github.com/en/search-github/searching-on-github/searching-for-repositories)
on 2027-01-02. Each used the following query with one of `apache-2.0`,
`mit` and `bsd-3-clause` in place of `LICENSE`.

```text
language:P4 stars:>=1 size:<=5000 created:<2025-01-01 fork:false license:LICENSE
```

The searches returned 44, 28 and 2 repositories, respectively. All
74 distinct repositories are listed in case-insensitive name order.
One result (`p59`) reported 5,443 KB in the returned metadata. Its 24
files are marked `repository_size`. Rankings, classifications and
repository metadata can change. Use the recorded commits for replication.

These filters target small, publicly accessible projects with a named
license and at least two full calendar years since creation. They omit
newer, larger and unstarred repositories, other licenses, forks and
projects classified under another language. Star counts serve only as
a sampling filter.

## Program selection

Inspect regular, case-sensitive `.p4` files in each Git archive. Ignore
submodule contents. Process repositories in roster order and paths in
lexical order. Each file receives one decision before invoking P4Testgen.

1. Exclude `_pp.p4` build outputs and require a `main;` declaration in the
   entry file after comment removal. Follow literal quoted local P4
   includes relative to each including file. Exclude unresolved paths,
   cycles, references outside the project and local shadows of standard
   headers. Scan all branches of conditional compilation. The scan can
   reject programs that require specific build options.
2. Require one supported header and package combination from the
   [original selection](README.md#input-selection). Expand local includes
   for token comparison only. The executable receives the original files
   and the standard headers pinned for the fixed-budget corpus.
3. Compare both the entry file and expanded text against the 546 prior
   inputs and all 7,673 archived P4C test files. Remove identical token
   sequences and retain the first new occurrence of each distinct expanded
   sequence. Whitespace and comments are ignored.
4. Recompute [seven-token fingerprints](README.md#verify-program-families)
   jointly over remaining candidates, prior inputs and distinct archived
   files containing `main;` after comment removal. Drop a connected
   component of similar candidates if any member links to a prior input
   or archived entry. The `match` column names one prior witness, which
   may be linked through another candidate.
5. Group retained programs by repository. Join represented repositories
   that share an owner, duplicate or similar code, including transitive
   links. The smallest project ID labels each component. The similarity
   checks can miss common ancestry or join distinct programs.

| First exclusion reason | Files |
| --- | ---: |
| Repository over the size limit | 24 |
| Preprocessed build output | 2 |
| No direct entry point | 708 |
| Unresolved include, including other target headers | 155 |
| No unique supported architecture | 1 |
| Existing token sequence in the prior inputs or archive | 2 |
| Duplicate within the new collection | 1 |
| Similarity to a prior program | 19 |

These counts describe files. Some excluded entry candidates still serve
as dependencies of selected programs. Test generation outcomes do not
change the list.
