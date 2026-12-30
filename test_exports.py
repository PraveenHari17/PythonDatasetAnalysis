"""Exercise two overlapping exports without relying on thread timing."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from exports import staged_export


class ExportTests(unittest.TestCase):
    def test_first_completed_export_wins(self):
        with TemporaryDirectory() as folder:
            target = Path(folder) / "orders.csv"
            with (
                self.assertRaisesRegex(ValueError, "already exists"),
                staged_export(target) as slow,
            ):
                slow.write_bytes(b"slow")
                self.assertFalse(target.exists())
                with staged_export(target) as fast:
                    fast.write_bytes(b"fast")
                self.assertEqual(target.read_bytes(), b"fast")

            self.assertEqual(target.read_bytes(), b"fast")
            self.assertEqual(list(target.parent.iterdir()), [target])
