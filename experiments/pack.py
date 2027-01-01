"""Package verified measurements and warning counts without diagnostic text."""

import argparse
import csv
import gzip
import shutil
from collections import Counter
from pathlib import Path

from benchmarks.check import digest

from .records import checked_design, trials


def warnings(path):
    counts = Counter()
    with path.open("rb") as lines:
        for line in lines:
            if b"warning:" not in line:
                continue
            if b"Ingress parser exception handler not fully implemented" in line:
                kind = "partial_parser_exception_handler"
            elif b"Overriding default actions not supported for test back end PTF" in line:
                kind = "default_action_override"
            elif b"[--Wwarn=unused]" in line:
                kind = "unused"
            else:
                kind = "other"
            counts[kind] += 1
    return counts


def pack(source, target):
    _, jobs = checked_design(source)
    diagnostics = []
    for row, _, _ in trials(source, jobs):
        trial = row["trial"]
        counts = warnings(source / "logs" / f"{trial}.log")
        if counts.total() != int(row["warnings"]):
            raise ValueError(f"Warning count mismatch at trial {trial}")
        diagnostics.extend((trial, name, counts[name]) for name in sorted(counts))

    target.mkdir(parents=True)
    for name in ("settings.json", "runs.csv"):
        shutil.copyfile(source / name, target / name)
    with (
        (source / "coverage.csv").open("rb") as stream,
        (target / "coverage.csv.gz").open("wb") as output,
        gzip.GzipFile(filename="", mode="wb", fileobj=output, mtime=0) as archive,
    ):
        shutil.copyfileobj(stream, archive)
    with (target / "diagnostics.csv").open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["trial", "warning", "count"])
        writer.writerows(diagnostics)
    hashes = [f"{digest(p)}  {p.name}\n" for p in sorted(target.iterdir())]
    (target / "SHA256SUMS").write_text("".join(hashes))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new output directory")
    try:
        pack(args.source, args.output)
    except (KeyError, OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
