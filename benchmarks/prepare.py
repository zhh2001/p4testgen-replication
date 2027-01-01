"""Materialize the study inputs from pinned Git objects, without checking out branches."""

import argparse
import csv
import hashlib
import io
from pathlib import Path
import re
import subprocess
import zipfile


P4C = "8b6de3c579e717ee278c38041b868e9ef2345f5f"
HISTORICAL = "44bf90f32553f59a0e22144023638fcdab51116d"
TUTORIALS = "134fcfa1c9e40eccdc6ae8f835084273902e29de"
SAMPLES = "testdata/p4_16_samples/"
REFERENCE = (
    "pins/pins_middleblock.p4",
    "omec/up4.p4",
    "dash/dash-pipeline-pna-dpdk.p4",
)
HEADERS = ("core.p4", "v1model.p4", "pna.p4", "dpdk/pna.p4")


def snapshot(repo, revision, *paths):
    """Read only the requested trees. Local edits must not change the input set."""
    command = ["git", "-C", str(repo), "archive", "--format=zip", "-0", revision, *paths]
    try:
        data = subprocess.check_output(command, stderr=subprocess.PIPE)
    except subprocess.CalledProcessError as exc:
        raise SystemExit(
            f"Cannot read {revision} from {repo}. Check the clone and its history.\n"
            + exc.stderr.decode(errors="replace")
        ) from exc
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {p: archive.read(p) for p in sorted(archive.namelist()) if p.endswith(".p4")}


def classify(source):
    """Return (target, architecture) or (None, exclusion reason) before generation."""
    code = re.sub(rb"//[^\n]*|/\*.*?\*/", b" ", source, flags=re.S)
    includes = re.findall(rb"^[ \t]*#[ \t]*include[ \t]*([^\n]*)", code, flags=re.M)
    names = {line.strip(b' \t\r<>"') for line in includes}
    v1 = b"v1model.p4" in names
    pna = bool(names & {b"pna.p4", b"dpdk/pna.p4"})
    if v1 == pna:
        return None, "ambiguous_architecture" if v1 else "other_architecture"
    if names - {name.encode() for name in HEADERS}:
        return None, "extra_includes"
    package = rb"\bV1Switch\b" if v1 else rb"\bPNA_NIC\b"
    if not re.search(package, code) or not re.search(rb"\bmain\s*;", code):
        return None, "no_entry_point"
    return ("bmv2", "v1model") if v1 else ("dpdk", "pna")


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def write_csv(path, fields, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(fields)
        writer.writerows(rows)


def prepare(sources, output):
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise SystemExit(f"Choose a new or empty output directory: {output}")
    p4c = sources / "p4c"
    historical = snapshot(p4c, HISTORICAL, *(SAMPLES + p for p in REFERENCE))
    samples = snapshot(p4c, P4C, SAMPLES)
    tutorials = snapshot(sources / "tutorials", TUTORIALS, "exercises")
    solutions = {
        p: data for p, data in tutorials.items()
        if re.fullmatch(r"exercises/[^/]+/solution/[^/]+\.p4", p)
    }
    headers = snapshot(p4c, P4C, *("p4include/" + p for p in HEADERS))

    header_rows = []
    for path, data in headers.items():
        save(output / path, data)
        header_rows.append((path, P4C, hashlib.sha256(data).hexdigest()))
    write_csv(output / "headers.csv", ["path", "revision", "sha256"], header_rows)

    programs, excluded, seen = [], [], {}
    for group, repo, revision, files in [
        ("reference", "p4c", HISTORICAL, historical),
        ("sample", "p4c", P4C, samples),
        ("tutorial", "tutorials", TUTORIALS, solutions),
    ]:
        for path, data in files.items():
            target, arch = classify(data)
            digest = hashlib.sha256(data).hexdigest()
            if not target or digest in seen:
                reason = "duplicate" if target else arch
                excluded.append((repo, revision, path, digest, reason, seen.get(digest, "")))
                continue
            cohort = "revision" if group == "sample" and path in historical else group
            relative = f"{cohort}/{path.removeprefix(SAMPLES)}"
            save(output / relative, data)
            seen[digest] = relative
            programs.append((relative, cohort, target, arch, repo, revision, path, digest))

    write_csv(
        output / "excluded.csv",
        ["repo", "revision", "path", "sha256", "reason", "duplicate_of"],
        excluded,
    )
    manifest = output / "manifest.csv"
    write_csv(
        manifest,
        ["file", "cohort", "target", "arch", "repo", "revision", "path", "sha256"],
        programs,
    )
    print(f"{len(programs)} unique inputs, {len(excluded)} exclusions: {manifest}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sources", type=Path, default=Path("build/sources"),
        help="Directory containing the p4c and tutorials Git clones",
    )
    parser.add_argument("--output", type=Path, default=Path("build/corpus"))
    args = parser.parse_args()
    prepare(args.sources, args.output)
