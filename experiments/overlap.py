"""Compare the pinned inputs with P4 source files shipped in the SIGCOMM artifact."""

import argparse
import csv
import hashlib
import zipfile
from pathlib import Path

from benchmarks.check import verified_inputs
from benchmarks.families import frozen, tokens

from .study import COMPILER_BATCHES, batches

PREFIX = "p4testgen_aec_sigcomm23/p4c/"
SOURCE_INDEX = "9fde87867f7bfed6396acae090e06046a977297da911a25fcf47c6799e3ec535"


def token_digest(source):
    return hashlib.sha256(b"\0".join(tokens(source))).digest()


def index_sources(archive):
    """Pin the path and content of every .p4 member under p4c/testdata."""
    paths, exact, lexical = set(), {}, {}
    index = hashlib.sha256()
    for member in sorted(archive.namelist()):
        if not member.startswith(PREFIX + "testdata/") or not member.endswith(".p4"):
            continue
        path = member.removeprefix(PREFIX)
        source = archive.read(member)
        digest = hashlib.sha256(source).hexdigest()
        index.update(f"{digest}  {path}\n".encode())
        paths.add(path)
        exact.setdefault(digest, path)
        lexical.setdefault(token_digest(source), path)
    if index.hexdigest() != SOURCE_INDEX:
        raise ValueError("Expected the full artifact from Zenodo record 10014918")
    return paths, exact, lexical


def compare(corpus, catalog, sources):
    paths, exact, lexical = sources
    assignments = frozen()
    family = {r["file"]: r["family"] for r in assignments}
    groups = {f: b for b, files in batches(assignments).items() for f in files}
    for row in catalog:
        name = row["file"]
        match = exact.get(row["sha256"])
        kind = "bytes"
        if not match:
            match = lexical.get(token_digest((corpus / name).read_bytes()))
            kind = "tokens" if match else "absent"
        yield {
            "file": name,
            "batch": groups[name],
            "family": family[name],
            "same_path": int(row["repo"] == "p4c" and row["path"] in paths),
            "match": kind,
            "first_matching_path": match,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--corpus", type=Path, default=Path("build/corpus"))
    parser.add_argument("--output", type=Path, default=Path("build/overlap.csv"))
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new output path")
    try:
        with zipfile.ZipFile(args.archive) as archive:
            sources = index_sources(archive)
        rows = list(compare(args.corpus, verified_inputs(args.corpus), sources))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))
    compiler = [r for r in rows if r["batch"] in COMPILER_BATCHES]
    absent = sum(r["match"] == "absent" for r in compiler)
    print(
        f"{len(sources[0])} archived files. {absent} of {len(compiler)} compiler inputs unmatched."
    )


if __name__ == "__main__":
    main()
