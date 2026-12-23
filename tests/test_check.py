import json
import tempfile
import unittest
from pathlib import Path

from seedleak.check import check_paths, check_source


def messages(code):
    return [(f.level, f.message) for f in check_source(code)]


class Flags(unittest.TestCase):
    def assertOne(self, code, level, text):
        found = messages(code)
        self.assertEqual(len(found), 1, found)
        self.assertEqual(found[0][0], level, found)
        self.assertIn(text, found[0][1])

    def test_pandas_sample_written_out(self):
        self.assertOne("df.sample(frac=1, random_state=42).to_csv('out.csv')", "HIGH", "random_state=42")

    def test_low_when_nothing_is_written(self):
        self.assertOne("x = df.sample(frac=1, random_state=42)", "LOW", "42")

    def test_generator_built_from_named_constant(self):
        self.assertOne("import numpy as np\nSEED = 7\nrng = np.random.default_rng(SEED)\n"
                       "rng.shuffle(x)\nnp.savetxt('a', x)", "HIGH", "SEED = 7")

    def test_inline_generator(self):
        self.assertOne("import numpy as np\np = np.random.RandomState(3).permutation(10)", "LOW", "3")

    def test_instance_generator(self):
        self.assertOne("import random\nclass A:\n    def go(self):\n        self.r = random.Random(5)\n"
                       "        self.r.shuffle(self.rows)", "LOW", "5")

    def test_global_numpy_seed(self):
        self.assertOne("import numpy as np\nnp.random.seed(0)\nnp.random.shuffle(a)", "LOW", "seed(0)")

    def test_global_seed_reaches_pandas(self):
        self.assertOne("import numpy\nnumpy.random.seed(9)\ndf.sample(frac=1)", "LOW", "9")

    def test_clock_seed(self):
        self.assertOne("import random, time\nrandom.seed(int(time.time()))\nrandom.shuffle(a)",
                       "LOW", "current time")

    def test_sklearn_shuffle(self):
        self.assertOne("from sklearn.utils import shuffle\nshuffle(x, random_state=1)", "LOW", "1")

    def test_huggingface(self):
        self.assertOne("ds.shuffle(seed=42).push_to_hub('me/data')", "HIGH", "seed=42")

    def test_choice_without_replacement(self):
        self.assertOne("import numpy as np\nnp.random.default_rng(4).choice(9, 9, replace=False)", "LOW", "4")
        self.assertEqual(messages("import numpy as np\nnp.random.default_rng(4).choice(['a', 'b'])"), [])

    def test_generator_shared_between_methods(self):
        self.assertOne("import random\nclass A:\n    def __init__(self):\n        self.r = random.Random(5)\n"
                       "    def go(self):\n        self.r.shuffle(self.rows)", "LOW", "5")

    def test_argument_default(self):
        self.assertOne("def f(df, seed=42):\n    return df.sample(frac=1, random_state=seed)", "LOW", "42")


class StaysQuiet(unittest.TestCase):
    def test_safe_code(self):
        for code in (
            "import numpy as np\nrng = np.random.default_rng()\nrng.shuffle(x)",
            "import random\nrandom.seed()\nrandom.shuffle(x)",
            "import secrets\nsecrets.SystemRandom().shuffle(x)",
            "train_test_split(x, shuffle=False, random_state=42)",
            "df.sample(frac=1)",
            "model = Forest(random_state=42)",
            "import numpy as np\nnp.random.seed(1)\nnp.random.seed()\nnp.random.permutation(3)",
            "def f(df, seed):\n    return df.sample(frac=1, random_state=seed)",
        ):
            with self.subTest(code=code):
                self.assertEqual(messages(code), [])

    def test_names_do_not_leak_between_functions(self):
        for code in (
            "def a(df, seed=42):\n    pass\ndef b(df, seed):\n    df.sample(frac=1, random_state=seed)",
            "import random\ndef a():\n    r = random.Random(5)\ndef b(r):\n    r.shuffle(x)",
            "SEED = 1\ndef a(df, SEED):\n    df.sample(frac=1, random_state=SEED)",
            "seed = 1\nfor seed in seeds:\n    df.sample(frac=1, random_state=seed)",
        ):
            with self.subTest(code=code):
                self.assertEqual(messages(code), [])

    def test_ignore_comment(self):
        self.assertEqual(messages("df.sample(frac=1, random_state=42)  # seedleak: ignore"), [])


class Files(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_notebook_with_magics(self):
        cells = [{"cell_type": "markdown", "source": "# hi"},
                 {"cell_type": "code", "source": ["%matplotlib inline\n", "!pip list\n", "SEED = 1"]},
                 {"cell_type": "code", "source": "%%bash\necho (("},
                 {"cell_type": "code", "source": "df.sample(frac=1, random_state=SEED).to_csv('o')"}]
        (self.root / "n.ipynb").write_text(json.dumps({"cells": cells}), encoding="utf-8")
        findings, skipped = check_paths([self.root])
        self.assertEqual(skipped, [])
        self.assertEqual([(f.where, f.level) for f in findings], [("cell 4 line 1", "HIGH")])

    def test_broken_file_is_reported(self):
        (self.root / "bad.py").write_text("def (:", encoding="utf-8")
        findings, skipped = check_paths([self.root])
        self.assertEqual(findings, [])
        self.assertIn("SyntaxError", skipped[0])

    def test_virtualenv_is_not_scanned(self):
        (self.root / ".venv").mkdir()
        (self.root / ".venv" / "lib.py").write_text("df.sample(frac=1, random_state=1)", encoding="utf-8")
        (self.root / "ok.py").write_text("x = 1", encoding="utf-8")
        self.assertEqual(check_paths([self.root]), ([], []))

    def test_missing_path(self):
        self.assertIn("does not exist", check_paths([self.root / "nope"])[1][0])


if __name__ == "__main__":
    unittest.main()
