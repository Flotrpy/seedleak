import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from seedleak.__main__ import main
from seedleak.shuffle import order_columns, read_rows, shuffle_csv, verify


class Shuffle(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / "in.csv"
        self.target = self.root / "out.csv"
        lines = ["id,name,note"]
        lines += [f'{i},"Zoë, {i % 7}","line one\nline ""{i}"""' for i in range(500)]
        self.source.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def run_cli(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = main([str(a) for a in args])
        return code, output.getvalue()

    def test_keeps_every_row_and_changes_order(self):
        count, warnings = shuffle_csv(self.source, self.target)
        self.assertEqual((count, warnings), (500, ["id"]))
        self.assertEqual(verify(self.source, self.target), [])
        self.assertNotEqual(read_rows(self.source), read_rows(self.target))

    def test_two_runs_differ(self):
        shuffle_csv(self.source, self.target)
        first = self.target.read_bytes()
        shuffle_csv(self.source, self.target, force=True)
        self.assertNotEqual(first, self.target.read_bytes())

    def test_drop_removes_the_giveaway_column(self):
        _, warnings = shuffle_csv(self.source, self.target, drop=["id"])
        self.assertEqual(warnings, [])
        self.assertEqual(read_rows(self.target)[0], ["name", "note"])
        self.assertEqual(verify(self.source, self.target), [])

    def test_never_overwrites_by_accident(self):
        original = self.source.read_bytes()
        with self.assertRaises(ValueError):
            shuffle_csv(self.source, self.source, force=True)
        self.target.write_text("keep me", encoding="utf-8")
        with self.assertRaises(ValueError):
            shuffle_csv(self.source, self.target)
        self.assertEqual(self.target.read_text(encoding="utf-8"), "keep me")
        self.assertEqual(self.source.read_bytes(), original)

    def test_bad_input_writes_nothing(self):
        self.source.write_text('a,b\n"unclosed,1\n', encoding="utf-8")
        code, text = self.run_cli("shuffle", self.source, "-o", self.target)
        self.assertEqual(code, 2, text)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["in.csv"])

    def test_unknown_column(self):
        with self.assertRaises(ValueError):
            shuffle_csv(self.source, self.target, drop=["nope"])
        self.assertFalse(self.target.exists())

    def test_verify_catches_problems(self):
        self.assertIn("still in the original order", verify(self.source, self.source)[0])
        shuffle_csv(self.source, self.target)
        text = self.target.read_text(encoding="utf-8")
        self.target.write_text(text.replace("Zoë, 3", "Zoë, 9", 1), encoding="utf-8")
        self.assertEqual(len(verify(self.source, self.target)), 2)

    def test_spots_ordering_columns(self):
        rows = [[f"2026-01-{i // 3 + 1:02d}", str(100 - i), str((i * 7) % 11)] for i in range(30)]
        self.assertEqual(order_columns(["day", "countdown", "mixed"], rows), ["day", "countdown"])

    def test_cli_exit_codes(self):
        code, text = self.run_cli("shuffle", self.source, "-o", self.target)
        self.assertEqual(code, 1, text)
        self.assertIn("column 'id'", text)
        code, text = self.run_cli("shuffle", self.source, "-o", self.target, "--drop", "id", "--force")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.run_cli("verify", self.source, self.target)[0], 0)
        self.assertEqual(self.run_cli("verify", self.source, self.source)[0], 1)
        self.assertEqual(self.run_cli("verify", self.source, self.root / "gone.csv")[0], 2)


if __name__ == "__main__":
    unittest.main()
