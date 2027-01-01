"""Package verified measurements and warning counts without diagnostic text."""

import argparse
import csv
import gzip
import re
import shutil
from collections import Counter
from pathlib import Path

from benchmarks.check import digest

from .records import FAILURE_LABELS, checked_design, trials


def warnings(path, *, batch=None):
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
            elif (
                batch == "projects"
                and b"Concolic constraints for this path are unsatisfiable" in line
            ):
                kind = "unsatisfiable_concolic_constraints"
            elif batch == "projects" and b"Key TaintedExpression(" in line:
                kind = "tainted_key"
            elif batch == "projects" and b"Path encountered unimplemented feature" in line:
                kind = "unimplemented_path"
            else:
                kind = "other"
            counts[kind] += 1
    return counts


def failure_diagnostic(path, status):
    """Keep fixed categories only. Messages can include paths or source excerpts."""
    if status == "memory_error":
        return "allocation_error"
    with path.open("rb") as lines:
        for line in lines:
            if status == "unsupported":
                match = re.search(rb"Unknown or unimplemented extern method: (\w+)", line)
                if match:
                    label = "extern_" + match[1].decode("ascii")
                    return label if label in FAILURE_LABELS[status] else "other_extern"
            elif b"error:" in line:
                if b"[--Werror=type-error]" in line:
                    return "type_error"
                if b"[--Werror=not-found]" in line:
                    return "not_found"
                if b"Internal error:" in line:
                    return "internal_error"
                break
    return "other_" + status


def pack(source, target):
    settings, jobs = checked_design(source)
    diagnostics, failures = [], []
    for row, _, _ in trials(source, jobs, batch=settings["batch"]):
        trial = row["trial"]
        path = source / "logs" / f"{trial}.log"
        counts = warnings(path, batch=settings["batch"])
        if counts.total() != int(row["warnings"]):
            raise ValueError(f"Warning count mismatch at trial {trial}")
        diagnostics.extend((trial, name, counts[name]) for name in sorted(counts))
        if settings["batch"] == "projects" and row["status"] in FAILURE_LABELS:
            failures.append((trial, failure_diagnostic(path, row["status"])))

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
    if settings["batch"] == "projects":
        with (target / "failures.csv").open("w", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(["trial", "diagnostic"])
            writer.writerows(failures)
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
