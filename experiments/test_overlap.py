import hashlib
import unittest
import zipfile
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import overlap


class OverlapTests(unittest.TestCase):
    def test_input_path_content_and_tokens_are_distinct(self):
        src = b"header H { bit<8> x; }"
        sha = hashlib.sha256(src).hexdigest()
        path = "testdata/example.p4"
        index = hashlib.sha256(f"{sha}  {path}\n".encode()).hexdigest()
        with zipfile.ZipFile(BytesIO(), mode="w") as archive:
            archive.writestr(overlap.PREFIX + path, src)
            archive.writestr(overlap.PREFIX + "p4include/extra.p4", b"unrelated")
            archive.writestr(overlap.PREFIX + "testdata/extra.txt", b"unrelated")
            with self.assertRaisesRegex(ValueError, "full artifact"):
                overlap.index_sources(archive)
            with patch.object(overlap, "SOURCE_INDEX", index):
                sources = overlap.index_sources(archive)
        self.assertEqual(sources[0], {path})
        name = "reference/omec/up4.p4"
        item = {"file": name, "repo": "p4c", "path": "testdata/moved.p4", "sha256": sha}
        with TemporaryDirectory() as folder:
            root = Path(folder)
            result = next(overlap.compare(root, [item], sources))
            self.assertEqual((result["match"], result["same_path"]), ("bytes", 0))
            self.assertEqual(result["first_matching_path"], path)
            (root / name).parent.mkdir(parents=True)
            for data, outcome in [(src + b" // note", "tokens"), (b"unrelated", "absent")]:
                (root / name).write_bytes(data)
                row = item | {"path": path, "sha256": hashlib.sha256(data).hexdigest()}
                result = next(overlap.compare(root, [row], sources))
                self.assertEqual((result["match"], result["same_path"]), (outcome, 1))
