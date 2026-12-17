# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# This source code is licensed under the MIT license found in the
# LICENSE file in the root directory of this source tree.

"""Test the portable replay from a clean snapshot."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar, TYPE_CHECKING

if TYPE_CHECKING or __package__:
    from .. import replay
else:
    import replay


class ReplayTest(unittest.TestCase):
    packaged_root: ClassVar[Path | None] = None

    def setUp(self) -> None:
        home = self.packaged_root or Path(__file__).absolute().parents[1]
        manifest = (home / replay.MANIFEST).read_bytes()
        self.pin = replay.digest(manifest)
        self.payload = replay.snapshot(home, self.pin)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root.chmod(0o755)
        for name, blob in {**self.payload, replay.MANIFEST: manifest}.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(blob)
            path.chmod(0o644)
        for name in replay.DIRECTORIES:
            (self.root / name).chmod(0o755)

    def repin(self, name: str, blob: bytes) -> str:
        (self.root / name).write_bytes(blob)
        manifest_path = self.root / replay.MANIFEST
        manifest = json.loads(manifest_path.read_bytes())
        manifest["files"][name].update(sha256=replay.digest(blob), size=len(blob))
        return self.replace_manifest(replay.canonical(manifest))

    def replace_manifest(self, blob: bytes) -> str:
        (self.root / replay.MANIFEST).write_bytes(blob)
        return replay.digest(blob)

    def test_repeat_and_exact_counts(self) -> None:
        result = replay.replay(self.root, self.pin)
        self.assertEqual(result, replay.replay(self.root, self.pin))
        self.assertEqual(
            result["pooled"],
            {
                "requested": [94, 46, 263, 240, 29],
                "current": [91, 52, 261, 126, 142],
                "no_date": [43, 23, 131, 121, 18],
                "changed": [336, 279, 165],
            },
        )
        for group in replay.GROUPS:
            req, cur = (result[group]["requested"], result[group]["current"])
            self.assertEqual(sum(req), 168)
            self.assertGreater(cur[4] * sum(req[3:]), req[4] * sum(cur[3:]))
        self.assertEqual(replay.snapshot(self.root, self.pin), self.payload)

    def test_community_documents_are_manifest_bound(self) -> None:
        for name in ("CODE_OF_CONDUCT.md", "CONTRIBUTING.md"):
            with self.subTest(name=name):
                member = self.root / name
                original = member.read_bytes()
                member.write_bytes(b"changed\n")
                with self.assertRaisesRegex(replay.ReplayError, "member metadata mismatch"):
                    replay.snapshot(self.root, self.pin)
                member.write_bytes(original)

    def test_unpinned_edit(self) -> None:
        (self.root / "cells.json").write_bytes(b"{}\n")
        with self.assertRaisesRegex(replay.ReplayError, "member metadata mismatch"):
            replay.snapshot(self.root, self.pin)
        with self.assertRaisesRegex(
            replay.ReplayError, "external manifest pin mismatch"
        ):
            replay.snapshot(self.root, "0" * 64)

    def test_repinned_scientific_change(self) -> None:
        cells = json.loads(self.payload["cells.json"])
        band = cells["1"]["override_pair"][3]
        band[3] -= 1
        band[4] += 1
        pin = self.repin("cells.json", replay.canonical(cells))
        replay.snapshot(self.root, pin)
        with self.assertRaisesRegex(replay.ReplayError, "group 1 current"):
            replay.replay(self.root, pin)

    def test_repinned_accuracy_change(self) -> None:
        cells = json.loads(self.payload["cells.json"])
        band = cells["2"]["changed_correct_pair"][1]
        band[0] -= 1
        band[1] += 1
        pin = self.repin("cells.json", replay.canonical(cells))
        replay.snapshot(self.root, pin)
        with self.assertRaisesRegex(replay.ReplayError, "group 2 changed"):
            replay.replay(self.root, pin)

    def test_repinned_wrong_comparator(self) -> None:
        expected = json.loads(self.payload["reference.json"])
        expected["2"]["no_date"][1] += 1
        pin = self.repin("reference.json", replay.canonical(expected))
        replay.snapshot(self.root, pin)
        with self.assertRaisesRegex(replay.ReplayError, "group 2 no_date"):
            replay.replay(self.root, pin)

    def test_malformed_typed_cells(self) -> None:
        for bad in (True, -1, 1.0, "1", 65537):
            with self.subTest(bad=bad):
                cells = json.loads(self.payload["cells.json"])
                cells["1"]["override_pair"][0][0] = bad
                with self.assertRaisesRegex(replay.ReplayError, "integer count"):
                    replay.produce(replay.canonical(cells))
        cells = json.loads(self.payload["cells.json"])
        cells["1"]["no_date"] = [84, 0, 0, 0, 0]
        with self.assertRaisesRegex(replay.ReplayError, "empty disagreement"):
            replay.produce(replay.canonical(cells))
        cells["1"]["no_date"].pop()
        with self.assertRaisesRegex(replay.ReplayError, "count dimensions"):
            replay.produce(replay.canonical(cells))
        del cells["1"]
        with self.assertRaisesRegex(replay.ReplayError, "cell groups"):
            replay.produce(replay.canonical(cells))

    def test_manifest_structure(self) -> None:
        for blob, message in (
            (b'{"files":{},"files":{}}\n', "duplicate JSON key"),
            (b" { }\n", "noncanonical"),
            (
                replay.canonical(
                    {"directories": list(replay.DIRECTORIES), "files": {}}
                ),
                "manifest files",
            ),
            (
                replay.canonical(
                    {
                        "directories": list(replay.DIRECTORIES),
                        "files": {"../cells.json": {}},
                    }
                ),
                "manifest files",
            ),
        ):
            with self.subTest(message=message):
                pin = self.replace_manifest(blob)
                with self.assertRaisesRegex(replay.ReplayError, message):
                    replay.snapshot(self.root, pin)

    def test_inventory_extra_and_missing(self) -> None:
        for leaf in ("extra", ".git", "__pycache__"):
            entry = self.root / leaf
            entry.mkdir()
            with self.assertRaisesRegex(
                replay.ReplayError, "unexpected tree inventory"
            ):
                replay.snapshot(self.root, self.pin)
            entry.rmdir()
        (self.root / "cells.json").unlink()
        with self.assertRaisesRegex(replay.ReplayError, "unexpected tree inventory"):
            replay.snapshot(self.root, self.pin)

    def test_file_mode_and_non_regular_types(self) -> None:
        path = self.root / "cells.json"
        path.chmod(0o600)
        with self.assertRaisesRegex(replay.ReplayError, "invalid file mode or size"):
            replay.snapshot(self.root, self.pin)
        path.unlink()
        source = self.root / "reference.json"
        for link in (os.symlink, os.link):
            link(source, path)
            with self.assertRaisesRegex(replay.ReplayError, "single-link regular file"):
                replay.snapshot(self.root, self.pin)
            path.unlink()
        os.mkfifo(path)
        with self.assertRaisesRegex(replay.ReplayError, "single-link regular file"):
            replay.snapshot(self.root, self.pin)

    def test_producer_gets_only_cells(self) -> None:
        result = replay.produce(self.payload["cells.json"])
        self.assertEqual(result["1"]["changed"], [84, 79, 35])
        with self.assertRaisesRegex(replay.ReplayError, "unexpected fields: cells"):
            replay.produce(self.payload["reference.json"])
