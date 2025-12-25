import os
import tarfile
from dataclasses import dataclass
from typing import Iterable


CAND_EXT = (".csv", ".tsv", ".json")


def score(name: str) -> int:
    nl = name.lower()
    s = 0
    if nl.endswith(".json"):
        s += 3
    if nl.endswith(".csv"):
        s += 3
    if nl.endswith(".tsv"):
        s += 2
    if "crisismmd" in nl:
        s += 2
    if "tweet" in nl:
        s += 2
    if "annotation" in nl:
        s += 1
    if any(x in nl for x in ("readme", "license", ".md")):
        s -= 5
    return s


@dataclass(frozen=True)
class Candidate:
    name: str
    size: int

    @property
    def size_kb(self) -> float:
        return self.size / 1024.0

    @property
    def score(self) -> int:
        return score(self.name)


def iter_members(tf: tarfile.TarFile) -> Iterable[tarfile.TarInfo]:
    for m in tf.getmembers():
        if m.isfile():
            yield m


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="List CrisisMMD tar members and candidate data files")
    parser.add_argument("path", help="Path to CrisisMMD_v2.0.tar.gz")
    parser.add_argument("--max-members", type=int, default=200)
    parser.add_argument("--max-candidates", type=int, default=40)
    args = parser.parse_args()

    path = args.path
    print("path:", path)
    print("exists:", os.path.exists(path))
    if not os.path.exists(path):
        return 2

    with tarfile.open(path, "r:*") as tf:
        members = list(iter_members(tf))

    print("total files:", len(members))

    candidates = [Candidate(m.name, m.size) for m in members if m.name.lower().endswith(CAND_EXT)]
    candidates.sort(key=lambda c: (c.score, c.size), reverse=True)

    print("\nTop candidate data files (use one of these for CRISIS_MMD_MEMBER if needed):")
    for c in candidates[: args.max_candidates]:
        print(f"- {c.name} ({c.size_kb:.1f} KB) score={c.score}")

    print(f"\nAll members (first {args.max_members}):")
    for m in members[: args.max_members]:
        print(m.name)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
