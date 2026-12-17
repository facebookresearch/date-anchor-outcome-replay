# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# This source code is licensed under the MIT license found in the
# LICENSE file in the root directory of this source tree.

"""Recount a recorded date-anchor contrast from anonymous outcome cells."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import TypedDict

MANIFEST = "TREE.json"
FILES = (
    ".github/workflows/reader.yml",
    "CODE_OF_CONDUCT.md",
    "CONTRIBUTING.md",
    "LICENSE",
    "README.md",
    "cells.json",
    "reference.json",
    "replay.py",
    "tests/test_replay.py",
)
DIRECTORIES = (".github", ".github/workflows", "tests")
ARMS = ("requested", "current", "no_date")
GROUPS = ("1", "2", "3", "4")
MAX_BYTES = 65536


class ReplayError(ValueError):
    pass


class Counts(TypedDict):
    requested: list[int]
    current: list[int]
    no_date: list[int]
    changed: list[int]


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ReplayError("duplicate JSON key")
    return result


def parse(data: bytes) -> object:
    result: object = json.loads(data, object_pairs_hook=unique_keys)
    if canonical(result) != data:
        raise ReplayError("noncanonical JSON")
    return result


def fields(value: object, names: Iterable[str], label: str) -> dict[str, object]:
    if not isinstance(value, dict) or set(value) != set(names):
        raise ReplayError(f"unexpected fields: {label}")
    return value


def file_stat(info: os.stat_result, name: str) -> None:
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ReplayError(f"not a single-link regular file: {name}")
    if stat.S_IMODE(info.st_mode) != 0o644 or not 0 < info.st_size <= MAX_BYTES:
        raise ReplayError(f"invalid file mode or size: {name}")


def read_member(path: Path) -> bytes:
    file_stat(path.lstat(), path.name)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        file_stat(before, path.name)
        blob = stream.read(MAX_BYTES + 1)
        after = os.fstat(stream.fileno())
        if len(blob) != before.st_size or after.st_ctime_ns != before.st_ctime_ns:
            raise ReplayError(f"file changed while reading: {path.name}")
    return blob


def verify_inventory(root: Path) -> None:
    files = set(FILES) | {MANIFEST}
    dirs = set(DIRECTORIES)
    for name in ("", *DIRECTORIES):
        path = root / name
        if path.lstat().st_mode != stat.S_IFDIR | 0o755:
            raise ReplayError(f"invalid directory type or mode: {name or '.'}")
        expected = {Path(p).name for p in files | dirs if Path(p).parent == Path(name)}
        if {entry.name for entry in path.iterdir()} != expected:
            raise ReplayError(f"unexpected tree inventory: {name or '.'}")


def snapshot(root: Path, pin: str) -> dict[str, bytes]:
    verify_inventory(root)
    manifest_bytes = read_member(root / MANIFEST)
    if re.fullmatch(r"[0-9a-f]{64}", pin) is None or digest(manifest_bytes) != pin:
        raise ReplayError("external manifest pin mismatch")
    records = fields(parse(manifest_bytes), ("directories", "files"), "manifest")
    if records["directories"] != list(DIRECTORIES):
        raise ReplayError("unexpected manifest directories")
    metadata = fields(records["files"], FILES, "manifest files")
    payload = {name: read_member(root / name) for name in FILES}
    observed = {
        name: {"mode": "0644", "sha256": digest(blob), "size": len(blob)}
        for name, blob in payload.items()
    }
    if canonical(observed) != canonical(metadata):
        raise ReplayError("manifest member metadata mismatch")
    return payload


def count(value: object) -> int:
    if type(value) is not int or not 0 <= value <= MAX_BYTES:
        raise ReplayError("expected a bounded nonnegative integer count")
    return value


def items(value: object, size: int) -> list[object]:
    if not isinstance(value, list) or len(value) != size:
        raise ReplayError("invalid count dimensions")
    return value


def vector(value: object, size: int) -> list[int]:
    return [count(v) for v in items(value, size)]


def matrix(value: object, size: int) -> list[list[int]]:
    return [vector(row, size) for row in items(value, size)]


def summarize_group(value: object) -> Counts:
    record = fields(
        value, ("override_pair", "changed_correct_pair", "no_date"), "cells"
    )
    override = matrix(record["override_pair"], 5)
    requested = [sum(row) for row in override]
    current = [sum(column) for column in zip(*override, strict=True)]
    no_date = vector(record["no_date"], 5)
    accuracy = matrix(record["changed_correct_pair"], 2)
    pairs = sum(map(sum, accuracy))
    if not 0 < pairs <= sum(requested) or not 0 < sum(no_date) <= sum(requested):
        raise ReplayError("invalid cohort size")
    if any(sum(arm[3:]) == 0 for arm in (requested, current, no_date)):
        raise ReplayError("empty disagreement denominator")
    return {
        "requested": requested,
        "current": current,
        "no_date": no_date,
        "changed": [pairs, sum(accuracy[1]), accuracy[0][1] + accuracy[1][1]],
    }


def produce(data: bytes) -> dict[str, Counts]:
    groups = fields(parse(data), GROUPS, "cell groups")
    return {group: summarize_group(value) for group, value in groups.items()}


def compare(fresh: dict[str, Counts], comparator: bytes) -> None:
    expected = fields(parse(comparator), GROUPS, "comparator groups")
    for group, actual in fresh.items():
        ref = fields(expected[group], (*ARMS, "changed"), "comparator")
        for key in ARMS:
            if actual[key] != vector(ref[key], 5):
                raise ReplayError(f"scientific mismatch: group {group} {key}")
        if actual["changed"] != vector(ref["changed"], 3):
            raise ReplayError(f"scientific mismatch: group {group} changed")


def pooled(groups: dict[str, Counts]) -> Counts:
    def add(vectors: Iterable[list[int]]) -> list[int]:
        return [sum(column) for column in zip(*vectors, strict=True)]

    return {
        "requested": add(item["requested"] for item in groups.values()),
        "current": add(item["current"] for item in groups.values()),
        "no_date": add(item["no_date"] for item in groups.values()),
        "changed": add(item["changed"] for item in groups.values()),
    }


def replay(root: Path, pin: str) -> dict[str, Counts]:
    data = snapshot(root, pin)
    result = produce(data["cells.json"])
    compare(result, data["reference.json"])
    return {"pooled": pooled(result), **result}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("verify", "replay"))
    parser.add_argument("--manifest-sha256", required=True)
    args = parser.parse_args()
    root = Path(__file__).absolute().parent
    try:
        if args.operation == "verify":
            snapshot(root, args.manifest_sha256)
            sys.stdout.write("verified\n")
        else:
            sys.stdout.write(canonical(replay(root, args.manifest_sha256)).decode())
    except (ReplayError, OSError, UnicodeError, json.JSONDecodeError) as error:
        sys.stderr.write(f"BLOCKED: {error}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
