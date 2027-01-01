"""Group the verified corpus using names and shared P4 token sequences."""

import argparse
import csv
import re
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

from .check import verified_inputs

CATALOG = Path(__file__).with_name("families.csv")
TOKENS = re.compile(
    rb'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\w+|&&&|\+\+|\|[+\-]\||\.\.|==|!=|<=|>=|&&|\|\||<<|>>|\S',
    re.DOTALL,
)
PROJECTS = ("dash", "pins", "up4", "tutorials")


def origin(file):
    """Use explicit suites and bug IDs before stripping variant suffixes."""
    path = Path(file)
    if path.parts[0] == "tutorial":
        return "tutorials"
    if path.parent.name in ("pins", "dash", "metrics", "parser-inline"):
        return path.parent.name
    stem = path.stem.lower().replace("_", "-")
    for suite in (
        "gauntlet",
        "parser-unroll",
        "pna-example",
        "table-entries",
        "action-profile",
        "action-selector",
        "nested-if",
        "pvs",
        "v1model-p4runtime",
        "v1model-digest",
    ):
        if stem.startswith(suite + "-"):
            return suite
    if match := re.match(r"(?:pna-)?issue-?(\d+)", stem):
        return "issue-" + match[1]
    stem = re.sub(r"^pna-(?:dpdk-)?|-(?:bmv2|dpdk)$", "", stem)
    if stem in {"up4", "crc32"}:
        return stem
    return re.sub(r"-?\d+$", "", stem)


def tokens(data):
    return tuple(t for t in TOKENS.findall(data) if not t.startswith((b"//", b"/*")))


def fingerprints(sequences):
    # Discard common boilerplate before comparing the programs.
    windows = {name: set(zip(*(seq[i:] for i in range(7)))) for name, seq in sequences.items()}
    counts = Counter(w for group in windows.values() for w in group)
    return {
        name: {w for w in group if counts[w] * 10 <= len(windows)}
        for name, group in windows.items()
    }


def linked(a, b):
    small = min(len(a), len(b))
    if small < 20:
        return False
    common = len(a & b)
    union = len(a) + len(b) - common
    # Jaccard similarity, or containment when a large fragment is reused.
    return 5 * common >= 4 * union or (small >= 100 and 5 * common >= 4 * small)


def group(sequences):
    origins = {name: origin(name) for name in sequences}
    features = fingerprints(sequences)
    neighbors = defaultdict(set)
    for a, b in combinations(sequences, 2):
        x, y = origins[a], origins[b]
        if x != y and (sequences[a] == sequences[b] or linked(features[a], features[b])):
            neighbors[x].add(y)
            neighbors[y].add(x)

    families = {}
    for start in sorted(set(origins.values())):
        if start in families:
            continue
        component = {start}
        pending = [start]
        while pending:
            for other in neighbors[pending.pop()] - component:
                component.add(other)
                pending.append(other)
        projects = component.intersection(PROJECTS)
        if len(projects) > 1:
            raise ValueError(f"Overlapping project groups: {sorted(projects)}")
        label = min(projects or component)
        families.update(dict.fromkeys(component, label))
    return [{"file": name, "origin": key, "family": families[key]} for name, key in origins.items()]


def classify(root, inputs):
    sequences = {name: tokens((root / name).read_bytes()) for name in inputs}
    if len(set(sequences.values())) != len(sequences):
        raise ValueError("Repeated token sequence in the pinned corpus")
    return group(sequences)


def frozen():
    with CATALOG.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=Path("build/corpus"))
    args = parser.parse_args()
    try:
        inputs = [row["file"] for row in verified_inputs(args.corpus)]
        rows = classify(args.corpus, inputs)
        if rows != frozen():
            parser.error("Family assignments differ from the pinned table")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    counts = Counter(r["family"] for r in rows)
    print(f"{len(rows)} inputs in {len(counts)} families")


if __name__ == "__main__":
    main()
