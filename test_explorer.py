"""Exercise the CSV explorer from outside the repository without site packages."""

import csv
import io
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

SCRIPT = Path(__file__).resolve().with_name("main.py")


class ExplorerTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.source = Path(temp.name) / "sample data.csv"

    def run_cli(self, *args, stdin="", code=0):
        result = subprocess.run(
            [sys.executable, "-B", "-S", "-X", "utf8", str(SCRIPT), *args],
            cwd=self.source.parent,
            input=stdin,
            capture_output=True,
            encoding="utf-8",
            check=False,
            timeout=10,
        )
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        if code:
            self.assertTrue(result.stderr.strip())
        return result.stdout

    def search(self, query):
        output = self.run_cli(self.source.name, "--search", query)
        return list(csv.reader(io.StringIO(output)))

    def test_default_file_resolves_from_script_directory(self):
        output = self.run_cli("--search", "eNGINEer")
        rows = list(csv.reader(io.StringIO(output)))
        self.assertEqual(rows[0], ["Name", "Age", "Occupation"])
        self.assertEqual([row[-1] for row in rows[1:]], ["Engineer"])

    def test_literal_matches_preserve_csv_fields_and_emit_each_row_once(self):
        self.source.write_text(
            'id,note,region,flag\n001,"[Café, north\nlevel 2",NA,[café\n002,Beta,,ok\n',
            encoding="utf-8-sig",
            newline="",
        )
        header = ["id", "note", "region", "flag"]
        self.assertEqual(
            self.search("[CAFÉ"),
            [header, ["001", "[Café, north\nlevel 2", "NA", "[café"]],
        )
        self.assertEqual(self.search("beta"), [header, ["002", "Beta", "", "ok"]])
        self.assertEqual(self.search("."), [header])

    def test_where_matches_only_the_named_field_and_exact_text(self):
        self.source.write_text(
            "order_id,note\nA100,yes\nA1000,no\nB200,A100\na100,no\n A100 ,no\n",
            encoding="utf-8",
        )
        output = self.run_cli(self.source.name, "--where", "order_id", "A100")
        self.assertEqual(output, "order_id,note\nA100,yes\n")

    def test_where_preserves_empty_values_spaces_and_punctuation(self):
        self.source.write_text("id,tag\n1,\n2, \n3,[.]\n4,.\n", encoding="utf-8")
        for value, expected in [("", "1,"), (" ", "2, "), ("[.]", "3,[.]")]:
            with self.subTest(value=value):
                output = self.run_cli(self.source.name, "--where", "tag", value)
                self.assertEqual(output, f"id,tag\n{expected}\n")

    def test_composite_key_and_search_must_all_match(self):
        self.source.write_text(
            "order_id,line_id,note\nA100,01,Boxed\nA100,1,Box\nB200,01,Box\n",
            encoding="utf-8",
        )
        args = (
            self.source.name,
            "--where",
            "order_id",
            "A100",
            "--where",
            "line_id",
            "01",
        )
        header = "order_id,line_id,note\n"
        expected = header + "A100,01,Boxed\n"
        self.assertEqual(self.run_cli(*args), expected)
        self.assertEqual(self.run_cli(*args, "--search", "bOx"), expected)
        self.assertEqual(self.run_cli(*args, "--search", "absent"), header)

    def test_unknown_filter_column_fails_before_any_csv_output(self):
        for contents in ("id,item\n", "id,item\n1,Box\n"):
            with self.subTest(contents=contents):
                self.source.write_text(contents, encoding="utf-8")
                output = self.run_cli(
                    self.source.name, "--where", "missing", "1", code=2
                )
                self.assertEqual(output, "")

    def test_export_preserves_utf8_and_quoted_newlines(self):
        self.source.write_text(
            'id,note\n001,"Café, north\nlevel 2"\n001,South\n002,Café\n',
            encoding="utf-8-sig",
            newline="",
        )
        target = self.source.parent / "filtered rows.csv"
        stdout = self.run_cli(
            self.source.name,
            "--where",
            "id",
            "001",
            "--search",
            "CAFÉ",
            "--output",
            target.name,
        )
        self.assertEqual(stdout, "")
        self.assertEqual(
            target.read_bytes(), 'id,note\r\n001,"Café, north\nlevel 2"\r\n'.encode()
        )
        self.assertCountEqual(self.source.parent.iterdir(), [self.source, target])

    def test_late_error_discards_staged_matches(self):
        self.source.write_text("id,note\n001,valid\n002,too,many\n", encoding="utf-8")
        args = (self.source.name, "--where", "id", "001")
        self.assertEqual(self.run_cli(*args, code=2), "id,note\n001,valid\n")
        self.assertEqual(self.run_cli(*args, "--output", "rows.csv", code=2), "")
        self.assertEqual(list(self.source.parent.iterdir()), [self.source])

    def test_export_never_replaces_an_existing_file_or_the_input(self):
        self.source.write_bytes(b"id,note\n001,valid\n002,other\n")
        existing = self.source.parent / "previous.csv"
        existing.write_bytes(b"previous export")
        for path in (existing, self.source):
            with self.subTest(path=path):
                before = path.read_bytes()
                stdout = self.run_cli(
                    self.source.name, "--search", "valid", "--output", path.name, code=2
                )
                self.assertEqual(stdout, "")
                self.assertEqual(path.read_bytes(), before)
        self.assertCountEqual(self.source.parent.iterdir(), [self.source, existing])

    def test_output_requires_a_filter(self):
        self.source.write_text("id,note\n001,valid\n", encoding="utf-8")
        self.assertEqual(
            self.run_cli(self.source.name, "--output", "rows.csv", code=2), ""
        )
        self.assertEqual(list(self.source.parent.iterdir()), [self.source])

    def test_bad_input_returns_a_cli_error(self):
        for contents in (
            "",
            "id,\n",
            "id,id\n",
            "a,b\n1\n",
            "a,b\n1,2,3\n",
            'a,b\n1,"unfinished\n',
        ):
            with self.subTest(contents=contents):
                self.source.write_text(contents, encoding="utf-8")
                self.run_cli(self.source.name, "--search", "1", code=2)
        self.run_cli("missing.csv", "--search", "1", code=2)
        self.run_cli("--search", "", code=2)

    def test_unknown_chart_column_returns_to_search_without_plotting(self):
        self.source.write_text("id,item\n042,Widget\n", encoding="utf-8")
        output = self.run_cli(self.source.name, stdin="2\nunknown\n1\nwidget\n3\n")
        self.assertIn("Widget", output)
        self.assertIn("042", output)

    def test_search_still_works_without_chart_dependencies(self):
        self.source.write_text("id,item\n008,Box\n", encoding="utf-8")
        output = self.run_cli(self.source.name, stdin="2\nitem\n1\n008\n3\n")
        self.assertIn("008,Box", output)
