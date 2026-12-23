<div align="center">

# 🔀 seedleak

**Catch guessable shuffle seeds in your code, and shuffle CSV files safely before you publish them.**

[![tests](https://github.com/Flotrpy/seedleak/actions/workflows/tests.yml/badge.svg)](https://github.com/Flotrpy/seedleak/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen.svg)](pyproject.toml)
[![Status: alpha](https://img.shields.io/badge/status-alpha-orange.svg)](#-limits)
[![Last commit](https://img.shields.io/github/last-commit/Flotrpy/seedleak)](https://github.com/Flotrpy/seedleak/commits/main)
[![Stars](https://img.shields.io/github/stars/Flotrpy/seedleak?style=flat)](https://github.com/Flotrpy/seedleak/stargazers)

[Install](#-install) · [Quick start](#-quick-start) · [How it works](#-how-it-works) · [Use in CI](#-use-it-in-ci) · [Limits](#-limits) · [FAQ](#-faq)

</div>

---

## 🧐 The problem

You shuffle your rows before sharing a dataset so the order gives nothing away, such as who signed up first. But `random_state=42` gives **the same "random" order every single time**. A shuffle with a guessable seed is a recipe, not a secret.

```python
# ❌ the same order on every run: the seed is the recipe
df.sample(frac=1, random_state=42).to_csv("public.csv")

# ✅ no fixed seed, so there is nothing to guess
df.sample(frac=1).to_csv("public.csv")
```

Row order has been known to leak information since at least 2002 ([Sweeney, section 4.1](https://www.cs.ubc.ca/~laks/cpsc504/kanonymity.pdf)), and Singapore's privacy regulator advises reshuffling data that was collected in serial order ([PDPC guide](https://www.pdpc.gov.sg/-/media/files/pdpc/pdf-files/advisory-guidelines/guide-to-basic-anonymisation-(updated-24-july-2024).pdf)). seedleak helps you catch the mistake **before** you publish.

> [!NOTE]
> seedleak is a defensive tool. It reads only your own code, and it writes new shuffled files. It never tries to reverse a shuffle or recover anyone's seed.

## ✨ What you get

| | |
|---|---|
| 🔍 **`check`** | Reads your `.py` files and notebooks without running them, and flags shuffles that use a guessable seed |
| 🎲 **`shuffle`** | Shuffles a CSV or TSV with operating-system randomness. There is no seed option, so the order can't be reproduced |
| ✅ **`verify`** | Confirms the shuffled file has exactly the same rows as the original, in a different order |
| 🚦 **CI-friendly** | Clear exit codes, so a pipeline can fail when a risky shuffle is found |
| 🪶 **Zero dependencies** | Pure Python standard library |

## 📦 Install

```bash
pip install git+https://github.com/Flotrpy/seedleak.git
```

Or from a clone:

```bash
git clone https://github.com/Flotrpy/seedleak.git
cd seedleak
pip install .
```

Needs Python 3.9 or newer.

## 🚀 Quick start

**1. Check your code** for guessable seeds:

```console
$ seedleak check release.py
release.py (line 3): HIGH sample() uses random_state=42

1 high, 0 low, 0 not checked.
HIGH: the same file writes data out, so the shuffled order may be published.
To hide row order, use `seedleak shuffle` or secrets.SystemRandom().shuffle(rows).
If the seed is intentional, add the comment: # seedleak: ignore
```

`HIGH` means the same file also writes data out. `LOW` means it doesn't. Point it at a folder to scan a whole project: `seedleak check my_project/`.

**2. Shuffle your CSV.** Keep your original file, because the order can't be reproduced:

```console
$ seedleak shuffle data.csv -o public.csv
Shuffled 200000 rows into public.csv
WARNING: column 'id' still shows the old order: sorting by it restores it.
WARNING: column 'admitted' still shows the old order: sorting by it restores it.
Remove such a column with --drop, then run again with --force.
```

A column such as an ID or a date can give the old order straight back. Drop it:

```console
$ seedleak shuffle data.csv -o public.csv --drop id --drop admitted --force
Shuffled 200000 rows into public.csv
```

**3. Verify** nothing was lost or changed:

```console
$ seedleak verify data.csv public.csv
OK: same rows, different order.
```

## ⚙️ How it works

```mermaid
flowchart LR
    code["Your code"] -->|"seedleak check"| q1{"Guessable<br/>seed?"}
    q1 -->|"yes"| fix["Remove the<br/>fixed seed"]
    fix --> code
    q1 -->|"no"| data["data.csv"]
    data -->|"seedleak shuffle"| out["public.csv"]
    out -->|"seedleak verify"| q2{"Same rows,<br/>new order?"}
    q2 -->|"yes"| ship(["Publish"])
    q2 -->|"no"| data
```

<details>
<summary><b>What <code>check</code> recognises</b></summary>

<br>

- **Shuffles:** pandas `sample`, NumPy `shuffle`, `permutation` and `default_rng` / `RandomState` objects, Python `random.shuffle`, `random.sample` and `random.Random`, scikit-learn `shuffle` and `train_test_split`, PyTorch `randperm`, and Hugging Face `shuffle(seed=...)`
- **Guessable seeds:** a number or text written in the code, a named constant, an argument default such as `seed=42`, a global call such as `np.random.seed(0)`, and the current time
- **Quiet on:** no seed, a seed passed in from outside, and `shuffle=False`
- **Silence one line:** add `# seedleak: ignore`

</details>

<details>
<summary><b>How <code>shuffle</code> keeps your data safe</b></summary>

<br>

- Uses `secrets.SystemRandom`, which draws on the operating system's randomness
- Refuses to overwrite your input file, and refuses to replace an existing output without `--force`
- Writes to a temporary file and swaps it in only when finished, so a failed run leaves nothing half-written
- Warns about columns that count strictly up or down, and date columns in order
- Handles `.tsv` files automatically. Use `--delimiter` for other separators and `--no-header` when the first row is data

</details>

## 🤖 Use it in CI

Fail a pull request when a risky shuffle is added:

```yaml
name: seedleak
on: [push, pull_request]
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: actions/setup-python@v7
        with:
          python-version: "3.12"
      - run: pip install git+https://github.com/Flotrpy/seedleak.git
      - run: seedleak check .
```

| Exit code | Meaning |
|:---:|---|
| `0` | Passed |
| `1` | A problem was found (`check`: a `HIGH` finding. `shuffle`: the file was written, but a column still shows the old order) |
| `2` | Something could not be read or checked |

## ⚠️ Limits

> [!WARNING]
> A clean result is not proof of safety. seedleak is an early version and a helper, not a guarantee.

<details>
<summary><b>Full list of limits</b></summary>

<br>

- `check` reads one file at a time. It does not follow seeds from config files, command-line options or other modules.
- It knows common NumPy, pandas, scikit-learn, `random`, PyTorch and Hugging Face calls, not every library.
- `HIGH` and `LOW` are a rough guess based on whether the file writes output.
- The order warning only spots number columns that count strictly up or down, and date columns in order. Text IDs such as `A001` are missed.
- `shuffle` keeps every value but may change quoting and line endings. It drops blank lines and loads the whole file into memory.
- Shuffling hides row order only. It does not anonymise the values in the rows.

</details>

## ❓ FAQ

<details>
<summary><b>I need a repeatable train/test split for my experiments. Is a seed wrong?</b></summary>

<br>

No. A seed is fine for work you never publish. The risk is **publishing** data whose order came from a guessable seed. That is why a finding is `HIGH` only when the same file also writes data out. Add `# seedleak: ignore` to a seed you chose on purpose.

</details>

<details>
<summary><b>Why not just use a bigger seed?</b></summary>

<br>

A long, random, secret seed is much better than `42`, as long as you never share it. `seedleak shuffle` goes one step further: it has no seed at all, so there is nothing to lose or leak.

</details>

<details>
<summary><b>Does it work on Parquet, JSON or databases?</b></summary>

<br>

`shuffle` and `verify` handle CSV and TSV only. `check` looks at Python code, so it flags risky shuffles whatever file format you write.

</details>

## 🛠️ Develop

```bash
python -m unittest discover -s tests
```

## 📄 License

[MIT](LICENSE)
