# Estimate the cost of one-hour generation

Use this pilot to plan time, memory and disk space. It runs nine processes
in sequence with a 3,600-second limit **per process**. Allow up to nine
hours per build plus file processing and several gigabytes for individual
PTF files. Run one build at a time on Linux with a [prepared corpus](../benchmarks/README.md#input-selection).

The pilot takes the first of the ten archived seeds. For each public input
in the Table 6 instructions, it runs greedy statement search, random
backtracking and depth-first search. Middleblock and UP4 use BMv2/v1model.
The archived driver's DPDK mode selects DPDK/PNA for DASH. All runs use
PTF, statement coverage, the performance report and `MAX_NODE_COVERAGE`.
`--max-tests 0` removes the test counter limit. No tests are replayed.

The measurement script adds a 4,096 MiB address space limit per process,
disables core dumps and checks the generated classes. The original driver
counts timestamps. Keep the pilot separate from ten-seed comparisons.
Use a fresh output directory if changing `--seconds` or `--memory-mib`.

Both commands use `--discard-ptf` to limit disk use. After matching
complete tests to the log, the script saves the PTF file's SHA-256 in
`runs.csv`, flushes the trial and coverage records to disk, then removes
that file. It keeps logs, performance reports and files with validation
issues for inspection. Omit the option to retain every file for a
separate check or replay.

## Local build

From the study root with [P4Testgen](../benchmarks/README.md#build-p4testgen)
and util-linux `prlimit` on `PATH`, run

```sh
python3 -m experiments.resources --discard-ptf --output build/resources
```

## Archived executable

Use the full [Zenodo archive](https://zenodo.org/records/10014918) on
Linux x86-64 with Docker, `unzip` and `uv`. The image's Python 3.8 cannot
run the measurement script. The command mounts a separate interpreter
read-only and uses the image's P4Testgen and installed P4 headers. The
original driver's include path `/p4/p4c/build/p4include` is absent from
the image.

Run the following from the study root. Loading the image sets the local
tag `p4lang/p4c:p4testgen_aec_sigcomm23`. Check for a conflicting tag first.

```bash
(
  set -euo pipefail
  archive=build/p4testgen_aec_sigcomm23.zip
  digest=89b30ccc217c2b9b8e585aea5fb4cd97c977369f4927d2923d690ea2864f520a
  echo "$digest  $archive" | sha256sum --check
  member=p4testgen_aec_sigcomm23/p4testgen_docker_image_aec_sigcomm23.tar.gz
  unzip -p "$archive" "$member" | docker image load
  image=$(docker image inspect --format '{{.Id}}' p4lang/p4c:p4testgen_aec_sigcomm23)
  uv python install --no-bin 3.14.4
  runtime=$(dirname "$(dirname "$(uv python find --managed-python 3.14.4)")")
  mkdir -m 700 build/archived-resources
  docker run --rm --pull=never --network=none --read-only \
    --user "$(id -u):$(id -g)" --cap-drop ALL --security-opt no-new-privileges \
    --pids-limit 128 --tmpfs /tmp:rw,nosuid,nodev,size=256m \
    -v "$PWD/benchmarks:/study/benchmarks:ro" -v "$PWD/experiments:/study/experiments:ro" \
    -v "$PWD/build/corpus:/corpus:ro" -v "$runtime:/runtime:ro" \
    -v "$PWD/build/archived-resources:/out:rw" -w /study \
    --entrypoint /runtime/bin/python3 "$image" -B -u -m experiments.resources \
    --corpus /corpus --headers /usr/local/share/p4c/p4include --discard-ptf --output /out/artifact
)
```

## Check the measurements

Open `build/resources` or `build/archived-resources/artifact`.
`settings.json` records the budget and SHA-256 digests of the binary,
headers and manifest. For the archived binary, expect
`a6f41d3e5135170ecf8019522cd6b951d29fb4aa969d82a26e77ea1cb2f6560e`.

Match the nine rows of `runs.csv` to `schedule.csv` by `trial`. Each trial
has a numbered directory with `generator.log` and any retained files.
`trial_bytes` sums logical sizes **before cleanup**, including `ptf_bytes` and
`log_bytes`. It excludes shared tables and filesystem overhead.
`peak_rss_kib` measures resident memory, which can differ from the address
space limit. A blank `ptf_sha256` means the script did not select a
file for removal.

The pilot returns 1 after recording all trials if a run failed, lacked
usable output, had inconsistent counts or failed the timing check.
Inspect [status and issue](README.md#reading-the-pilot-output).
If the deadline timer fired but `elapsed_ns` is shorter than the configured
limit, `timeout_before_limit` is 1. The script keeps the PTF file for
inspection. Exclude that run from exact time comparisons.

The archived generator starts numbering at zero. Use `matched` for the
number of complete tests paired with reports. For a timeout or a memory
failure this measures progress up to interruption. Each build can expose
a different number of coverable nodes, even for byte-identical inputs.
