"""Build the external P4 corpus without running code from source repositories."""

import argparse
import csv
import hashlib
import io
import posixpath
import re
import stat
import subprocess
import zipfile
from collections import Counter
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory

from experiments.overlap import PREFIX, index_sources, token_digest

from .check import digest, verified_inputs
from .families import fingerprints, linked, tokens
from .prepare import HEADERS, save, write_csv

ROSTER = Path(__file__).with_name("projects.csv")
ROSTER_SHA256 = "f711cebe5ad9c3483d1b8d8a9b9b6d27819c00298484ef81855158d204b61069"
CATALOG = Path(__file__).with_name("external.csv")
CHECKS = {
    "manifest.csv": "0d48bcb5da18567f17c997862ae47cd82ac74e3a71a6e6b0e0443a6b7badb9b9",
    "sources.csv": "1f8d934d060f7da5b74fb2f850b0d3b4783fd74f72cdbc8c28ed13b3ce87d7f9",
    "excluded.csv": "092f1a2651e7c40618f8578b938e9c5b1dcb586ab9e52a3c37dbbdf12f9e8526",
}
INCLUDE = re.compile(rb"^[ \t]*#[ \t]*include\b([^\n]*)", re.MULTILINE)
MAIN = re.compile(rb"\bmain\s*;")
COMMENT = re.compile(rb'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"', re.DOTALL)
STANDARD = {h.encode() for h in HEADERS}


def projects():
    if digest(ROSTER) != ROSTER_SHA256:
        raise ValueError("Project roster checksum mismatch")
    with ROSTER.open(newline="") as stream:
        return list(csv.DictReader(stream))


def catalog():
    if digest(CATALOG) != CHECKS["manifest.csv"]:
        raise ValueError("External assignment checksum mismatch")
    with CATALOG.open(newline="") as stream:
        return list(csv.DictReader(stream))


def disk_path(name):
    # The generator's preprocessor splits input paths at spaces.
    return name.replace(" ", "_")


def verify(root):
    for name, sha in CHECKS.items():
        if digest(root / name) != sha:
            raise ValueError(f"External catalog mismatch for {name}")
    with (root / "sources.csv").open(newline="") as stream:
        expected = {r["file"]: r["sha256"] for r in csv.DictReader(stream)}
    # Extra files can change how the preprocessor resolves quoted includes.
    allowed = {disk_path(name) for name in expected} | CHECKS.keys()
    for path in root.rglob("*"):
        if path.is_symlink() or (
            not path.is_dir() and path.relative_to(root).as_posix() not in allowed
        ):
            raise ValueError(f"Unexpected external corpus entry: {path}")
    for name, sha in expected.items():
        if digest(root / disk_path(name)) != sha:
            raise ValueError(f"External source mismatch for {name}")
    return catalog()


def fetch(project, target):
    """Publish a bare cache entry only after a successful fetch."""
    target.parent.mkdir(parents=True, exist_ok=True)
    url = "https://github.com/" + project["repository"] + ".git"
    with TemporaryDirectory(dir=target.parent) as temp:
        repo = Path(temp) / "repo"
        subprocess.run(["git", "init", "-q", "--bare", repo], check=True)
        subprocess.run(
            ["git", "-C", repo, "fetch", "-q", "--no-tags", "--depth=1", url, project["revision"]],
            check=True,
        )
        repo.rename(target)


def sources(project, repo):
    data = subprocess.check_output(
        ["git", "-C", repo, "archive", "--format=zip", "-0", project["revision"]]
    )
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        license_data = archive.read(project["license_file"])
        if hashlib.sha256(license_data).hexdigest() != project["license_sha256"]:
            raise ValueError(f"License checksum mismatch for {repo.name}")
        files = {}
        for entry in archive.infolist():
            name = entry.filename
            if not name.endswith(".p4") or entry.is_dir():
                continue
            if (
                not re.fullmatch(r"[A-Za-z0-9 .+_/-]+", name)
                or name.startswith("/")
                or ".." in name.split("/")
                or stat.S_ISLNK(entry.external_attr >> 16)
            ):
                raise ValueError(f"Unexpected source path in {repo.name}: {name}")
            files[name] = archive.read(entry)
    return files


def clean(source):
    """Preserve strings when removing comments for the static include scan."""
    return COMMENT.sub(lambda m: m[0] if m[0].startswith(b'"') else b" ", source)


class Exclusion(Exception):
    pass


def inspect(files, path):
    """Follow literal includes for similarity checks. Never compile rewritten text."""
    used, headers = set(), set()

    def expand(name, stack):
        if name in stack:
            raise Exclusion("include_cycle")
        used.add(name)

        def resolve(match):
            expr = match[1].strip()
            if expr[:1] + expr[-1:] not in (b'""', b"<>"):
                raise Exclusion("nonliteral_include")
            ref = expr[1:-1]
            if not re.fullmatch(rb"[A-Za-z0-9_.+ /-]+\.p4", ref):
                raise Exclusion("other_include")
            local = posixpath.normpath(posixpath.join(posixpath.dirname(name), ref.decode()))
            if local.startswith(("/", "../")):
                raise Exclusion("outside_project")
            if ref in STANDARD:
                if expr.startswith(b'"') and local in files:
                    raise Exclusion("shadow_header")
                headers.add(ref)
                return match[0]
            if not expr.startswith(b'"') or local not in files:
                raise Exclusion("unresolved_include")
            return b"\n" + expand(local, stack | {name}) + b"\n"

        return INCLUDE.sub(resolve, clean(files[name]))

    if Path(path).name == "_pp.p4":
        raise Exclusion("build_output")
    if not MAIN.search(clean(files[path])):
        raise Exclusion("no_main")
    source = expand(path, set())
    v1 = b"v1model.p4" in headers and re.search(rb"\bV1Switch\b", source)
    pna = headers.intersection({b"pna.p4", b"dpdk/pna.p4"}) and re.search(rb"\bPNA_NIC\b", source)
    if bool(v1) == bool(pna):
        raise Exclusion("architecture")
    target = ("bmv2", "v1model") if v1 else ("dpdk", "pna")
    return target, used, source


def controls(corpus, archive):
    """Match exact tokens throughout the archive and near matches against entry points."""
    _, _, exact = index_sources(archive)
    sequences = {}
    for r in verified_inputs(corpus):
        source = (corpus / r["file"]).read_bytes()
        exact.setdefault(token_digest(source), r["file"])
        sequences[r["file"]] = tokens(source)
    known = set(sequences.values())
    for name in sorted(archive.namelist()):
        if not name.startswith(PREFIX + "testdata/") or not name.endswith(".p4"):
            continue
        source = archive.read(name)
        if MAIN.search(clean(source)):
            seq = tokens(source)
            if seq not in known:
                sequences[name.removeprefix(PREFIX)] = seq
                known.add(seq)
    return exact, sequences


def components(names, edges):
    neighbors = {name: set() for name in names}
    for a, b in edges:
        neighbors[a].add(b)
        neighbors[b].add(a)
    labels = {}
    for root in sorted(names):
        if root in labels:
            continue
        todo = [root]
        while todo:
            name = todo.pop()
            if name not in labels:
                labels[name] = root
                todo.extend(neighbors[name])
    return labels


def group(candidates, controls, owners, duplicates):
    """Separate code similarity to prior inputs from dependence within the new sample."""
    features = fingerprints(controls | candidates)
    edges = [(a, b) for a, b in combinations(candidates, 2) if linked(features[a], features[b])]
    clusters = components(candidates, edges)
    matches = {}
    for name in candidates:
        if clusters[name] in matches:
            continue
        for ref in controls:
            if linked(features[name], features[ref]):
                matches[clusters[name]] = ref
                break
    rejected = {n: matches[g] for n, g in clusters.items() if g in matches}

    def project(name):
        return name.split("/")[1]

    active = {n: project(n) for n in candidates if n not in rejected}
    ids = set(active.values())
    relations = [(a, b) for a, b in combinations(ids, 2) if owners[a] == owners[b]]
    for a, b in edges + duplicates:
        if project(a) in ids and project(b) in ids:
            relations.append((project(a), project(b)))
    families = components(ids, relations)
    return {n: families[key] for n, key in active.items()}, rejected


def prepare(sources_dir, corpus, archive_path, output, download):
    if output.exists():
        raise ValueError("Use a new output directory")
    with zipfile.ZipFile(archive_path) as archive:
        exact, previous = controls(corpus, archive)
    candidates, targets, dependencies, files, excluded, seen = {}, {}, {}, {}, [], {}
    roster = projects()
    owners = {r["id"]: r["repository"].split("/")[0].lower() for r in roster}
    for project in roster:
        key = project["id"]
        repo = sources_dir / key
        if not repo.exists() and download:
            fetch(project, repo)
        tree = sources(project, repo)
        for path, data in sorted(tree.items()):
            name = f"project/{key}/{path}"
            try:
                if int(project["size_kb"]) > 5000:
                    raise Exclusion("repository_size")
                target, used, expanded = inspect(tree, path)
            except Exclusion as exc:
                excluded.append((name, str(exc), ""))
                continue
            signature = token_digest(expanded)
            reference = exact.get(token_digest(data)) or exact.get(signature)
            if reference:
                excluded.append((name, "prior_tokens", reference))
                continue
            if signature in seen:
                excluded.append((name, "duplicate", seen[signature]))
                continue
            seen[signature] = name
            candidates[name] = tokens(expanded)
            targets[name] = target
            dependencies[name] = [f"project/{key}/{p}" for p in sorted(used)]
            files.update({f"project/{key}/{p}": tree[p] for p in used})
    duplicates = [(a, b) for a, reason, b in excluded if reason == "duplicate"]
    family, rejected = group(candidates, previous, owners, duplicates)
    excluded.extend((name, "prior_similarity", ref) for name, ref in rejected.items())
    manifest = [(name, family[name], *targets[name]) for name in sorted(family)]
    copies = {p: files[p] for name in family for p in dependencies[name]}
    for header in HEADERS:
        name = "p4include/" + header
        copies[name] = (corpus / name).read_bytes()
    if len({disk_path(p) for p in copies}) != len(copies):
        raise ValueError("Colliding external source paths")
    output.mkdir(parents=True)
    for name, data in copies.items():
        save(output / disk_path(name), data)
    write_csv(output / "manifest.csv", ["file", "family", "target", "arch"], manifest)
    write_csv(output / "excluded.csv", ["file", "reason", "match"], sorted(excluded))
    write_csv(
        output / "sources.csv",
        ["file", "sha256"],
        [(p, hashlib.sha256(data).hexdigest()) for p, data in sorted(copies.items())],
    )
    verify(output)
    print(f"{len(manifest)} programs in {len(set(family.values()))} families")
    print(dict(Counter(row[1] for row in excluded)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--corpus", type=Path, default=Path("build/corpus"))
    parser.add_argument("--sources", type=Path, default=Path("build/projects"))
    parser.add_argument("--fetch", action="store_true", help="Download missing pinned Git objects")
    parser.add_argument("--output", type=Path, default=Path("build/external"))
    args = parser.parse_args()
    try:
        prepare(args.sources, args.corpus, args.archive, args.output, args.fetch)
    except (
        OSError,
        ValueError,
        KeyError,
        subprocess.CalledProcessError,
        zipfile.BadZipFile,
    ) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
