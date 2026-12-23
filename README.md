# seedleak

Catch guessable shuffle seeds in your code, and shuffle CSV files safely before you publish them.

[![tests](https://github.com/Flotrpy/seedleak/actions/workflows/tests.yml/badge.svg)](https://github.com/Flotrpy/seedleak/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen.svg)](pyproject.toml)
[![Status: alpha](https://img.shields.io/badge/status-alpha-orange.svg)](#limits)
[![Last commit](https://img.shields.io/github/last-commit/Flotrpy/seedleak)](https://github.com/Flotrpy/seedleak/commits/main)
[![Stars](https://img.shields.io/github/stars/Flotrpy/seedleak?style=flat)](https://github.com/Flotrpy/seedleak/stargazers)

## The problem

People shuffle rows before sharing a dataset so the order gives nothing away, such as who signed up first. With `random_state=42` the shuffle produces the same order on every run, so anyone who guesses the seed can reproduce it.

```python
# the same order on every run
df.sample(frac=1, random_state=42).to_csv("public.csv")

# no fixed seed
df.sample(frac=1).to_csv("public.csv")
```

Sweeney described an attack based on row order in 2002 ([section 4.1](https://www.cs.ubc.ca/~laks/cpsc504/kanonymity.pdf)), and Singapore's PDPC guide advises reshuffling data that was collected in serial order ([guide](https://www.pdpc.gov.sg/-/media/files/pdpc/pdf-files/advisory-guidelines/guide-to-basic-anonymisation-(updated-24-july-2024).pdf)). seedleak helps you catch the mistake before you publish.

seedleak reads only your own code and writes new shuffled files. It does not try to reverse a shuffle or recover a seed.

It has three commands:

- `seedleak check` reads `.py` files and notebooks without running them, and flags shuffles that use a guessable seed.
- `seedleak shuffle` shuffles a CSV or TSV using operating-system randomness. There is no seed option, so the order can't be reproduced.
- `seedleak verify` confirms the shuffled file has the same rows as the original, in a different order.

It needs nothing beyond the Python standard library, and its exit codes let a CI pipeline fail when it finds a risky shuffle.

## Install

```bash
pip install git+https://github.com/Flotrpy/seedleak.git
```

Or from a clone:

```bash
git clone https://github.com/Flotrpy/seedleak.git
cd seedleak
pip install .
```

Python 3.9 or newer is required.

## Usage

### Check your code

```console
$ seedleak check release.py
release.py (line 3): HIGH sample() uses random_state=42

1 high, 0 low, 0 not checked.
HIGH: the same file writes data out, so the shuffled order may be published.
To hide row order, use `seedleak shuffle` or secrets.SystemRandom().shuffle(rows).
If the seed is intentional, add the comment: # seedleak: ignore
```

`HIGH` means the same file also writes data out. `LOW` means it doesn't. To scan a whole project, point it at a folder: `seedleak check my_project/`.

### Shuffle a CSV

Keep your original file, because the order can't be reproduced:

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

### Verify the result

Check that nothing was lost or changed:

```console
$ seedleak verify data.csv public.csv
OK: same rows, different order.
```

## How it works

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

### What check looks for

It recognises pandas `sample`, NumPy `shuffle`, `permutation` and `default_rng` / `RandomState` objects, Python `random.shuffle`, `random.sample` and `random.Random`, scikit-learn `shuffle` and `train_test_split`, PyTorch `randperm`, and Hugging Face `shuffle(seed=...)`.

A seed counts as guessable when it is a number or text written in the code, a named constant, an argument default such as `seed=42`, a global call such as `np.random.seed(0)`, or the current time. It stays quiet when there is no seed, when the seed is passed in from outside, and when `shuffle=False`. To silence one line, add `# seedleak: ignore`.

### How shuffle works

`seedleak shuffle` uses `secrets.SystemRandom`, which draws on the operating system's randomness. It refuses to overwrite your input file, and refuses to replace an existing output without `--force`. It writes to a temporary file and swaps it in only when finished, so a failed run leaves nothing half-written. It warns about columns that count strictly up or down, and about date columns in order.

`.tsv` files are handled automatically. Use `--delimiter` for other separators and `--no-header` when the first row is data.

## Use it in CI

To fail a pull request when a risky shuffle is added:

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

## Limits

A clean result is not proof of safety. seedleak is an early version.

- `check` reads one file at a time. It does not follow seeds from config files, command-line options or other modules.
- It knows common NumPy, pandas, scikit-learn, `random`, PyTorch and Hugging Face calls, not every library.
- `HIGH` and `LOW` are a rough guess based on whether the file writes output.
- The order warning only spots number columns that count strictly up or down, and date columns in order. Text IDs such as `A001` are missed.
- `shuffle` keeps every value but may change quoting and line endings. It drops blank lines and loads the whole file into memory.
- Shuffling hides row order only. It does not anonymise the values in the rows.

## FAQ

### I need a repeatable train/test split for my experiments. Is a seed wrong?

No. A seed is fine for work you never publish. The risk is publishing data whose order came from a guessable seed, which is why a finding is `HIGH` only when the same file also writes data out. Add `# seedleak: ignore` to a seed you chose on purpose.

### Why not just use a bigger seed?

A long, random, secret seed is much better than `42`, as long as you never share it. `seedleak shuffle` has no seed at all, so there is nothing to lose or leak.

### Does it work on Parquet, JSON or databases?

`shuffle` and `verify` handle CSV and TSV only. `check` looks at Python code, so it flags risky shuffles whatever file format you write.

## Develop

```bash
python -m unittest discover -s tests
```

## License

[MIT](LICENSE)
