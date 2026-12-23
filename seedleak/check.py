"""Find shuffles in your own code that use a guessable seed.

This reads source code only. It never looks at, or tries to reorder, any data.
"""
import ast
import json
import os
from dataclasses import dataclass
from pathlib import Path

SKIP_DIRS = {".git", ".hg", ".venv", "venv", "env", "node_modules", "__pycache__",
             "site-packages", ".tox", "build", "dist", ".ipynb_checkpoints"}
# Calls that write data to disk or publish it. Model savers are left out on purpose.
WRITER_METHODS = {"to_csv", "to_parquet", "to_json", "to_excel", "to_feather", "to_pickle",
                  "to_hdf", "to_sql", "push_to_hub", "save_to_disk", "writerow", "writerows"}
WRITER_NAMES = {"numpy.save", "numpy.savetxt", "numpy.savez", "numpy.savez_compressed", "json.dump"}
MAKERS = {"numpy.random.default_rng", "numpy.random.RandomState", "random.Random"}
SEEDERS = {"numpy.random.seed", "random.seed", "torch.manual_seed"}
CLOCKS = {"time.time", "time.time_ns", "datetime.datetime.now", "datetime.datetime.today",
          "datetime.date.today"}
NOT_PYTHON_MAGICS = ("%%bash", "%%sh", "%%html", "%%javascript", "%%latex", "%%markdown",
                     "%%svg", "%%writefile", "%%sql")
IGNORE = "seedleak: ignore"


@dataclass(frozen=True)
class Finding:
    path: str
    where: str
    level: str  # "HIGH" if the file also writes data out, otherwise "LOW"
    message: str


def _aliases(tree):
    names = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                if item.asname:
                    names[item.asname] = item.name
                else:
                    top = item.name.split(".")[0]
                    names[top] = top
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for item in node.names:
                names[item.asname or item.name] = f"{node.module}.{item.name}"
    return names


def _dotted(node, aliases):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ""
    parts.append(aliases.get(node.id, node.id))
    return ".".join(reversed(parts))


FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _own_nodes(scope):
    """Nodes belonging to this module or function, not to a function nested inside it."""
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, FUNCTIONS):
            stack.extend(ast.iter_child_nodes(node))


def _bindings(scope, own):
    """Every name this scope defines, with each value node it is given (None if unknown)."""
    bound = {}
    if isinstance(scope, FUNCTIONS):
        args = scope.args
        positional = args.posonlyargs + args.args
        defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
        for arg, default in [*zip(positional, defaults), *zip(args.kwonlyargs, args.kw_defaults)]:
            bound.setdefault(arg.arg, []).append(default)
        for arg in (args.vararg, args.kwarg):
            if arg:
                bound.setdefault(arg.arg, []).append(None)
    plain = set()
    for node in own:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign) and node.value:
            targets = [node.target]
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                bound.setdefault(target.id, []).append(node.value)
                plain.add(target)
    for node in own:  # loop variables, unpacking, "with ... as x" and so on
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node not in plain:
            bound.setdefault(node.id, []).append(None)
    return bound


def _constants(bound, inherited):
    """Names visible here that only ever hold one literal value."""
    result = dict(inherited)
    for name, values in bound.items():
        result.pop(name, None)  # a local name hides the outer one
        literals = [v.value if isinstance(v, ast.Constant) else None for v in values]
        distinct = {(type(x).__name__, repr(x)) for x in literals}
        if len(distinct) == 1:
            kind, text = distinct.pop()
            if kind in ("int", "str", "float"):
                result[name] = text
    return result


class _Scan:
    def __init__(self, tree):
        self.aliases = _aliases(tree)
        self.constants = {}
        self.generators = {}   # variable name -> guessable seed it was built with
        self.global_seeds = {}  # seeding function -> guessable seed currently in force

    def literal_seed(self, node):
        """Describe the seed if it can be guessed, else None."""
        if isinstance(node, ast.Constant):
            if node.value is None or isinstance(node.value, bool):
                return None
            return repr(node.value)
        if isinstance(node, ast.Name) and node.id in self.constants:
            return f"{node.id} = {self.constants[node.id]}"
        if node is not None:
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call) and _dotted(sub.func, self.aliases) in CLOCKS:
                    return "the current time"
        return None

    def generator_seed(self, node):
        """Seed behind a random generator object, if it can be guessed."""
        if isinstance(node, ast.Call) and _dotted(node.func, self.aliases) in MAKERS:
            first = node.args[0] if node.args else next(
                (k.value for k in node.keywords if k.arg in ("seed", "x")), None)
            return self.literal_seed(first)
        return self.generators.get(_dotted(node, self.aliases))

    def assign(self, node):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            name = _dotted(target, self.aliases)
            if not name or node.value is None:
                continue
            seed = self.generator_seed(node.value)
            if seed:
                self.generators[name] = seed
            else:
                self.generators.pop(name, None)

    def call(self, node):
        """Return a message if this call shuffles with a guessable seed."""
        name = _dotted(node.func, self.aliases)
        attribute = isinstance(node.func, ast.Attribute)
        method = node.func.attr if attribute else name.rsplit(".", 1)[-1]
        keywords = {k.arg: k.value for k in node.keywords if k.arg}

        if name in SEEDERS:
            first = node.args[0] if node.args else keywords.get("seed", keywords.get("a"))
            self.global_seeds[name] = self.literal_seed(first)
            return None

        switch = keywords.get("shuffle")
        if isinstance(switch, ast.Constant) and switch.value is False:
            return None

        if method == "choice":  # only a shuffle or a draw of rows when nothing repeats
            replace = keywords.get("replace")
            if not (isinstance(replace, ast.Constant) and replace.value is False):
                return None

        if method in ("sample", "shuffle", "train_test_split") and "random_state" in keywords:
            value = keywords["random_state"]
            seed = self.literal_seed(value) or self.generator_seed(value)
            return f"{method}() uses random_state={seed}" if seed else None

        if method == "shuffle" and "seed" in keywords:
            seed = self.literal_seed(keywords["seed"])
            return f"shuffle() uses seed={seed}" if seed else None

        if attribute and method in ("shuffle", "permutation", "permuted", "sample", "choice"):
            seed = self.generator_seed(node.func.value)
            if seed:
                return f"{method}() draws from a generator seeded with {seed}"

        source = None
        if name in ("numpy.random.shuffle", "numpy.random.permutation", "numpy.random.choice"):
            source = "numpy.random.seed"
        elif name in ("random.shuffle", "random.sample"):
            source = "random.seed"
        elif name == "torch.randperm" and "generator" not in keywords:
            source = "torch.manual_seed"
        elif (name in ("sklearn.utils.shuffle", "sklearn.model_selection.train_test_split")
              or (method == "sample" and "frac" in keywords)):
            source = "numpy.random.seed"
        seed = self.global_seeds.get(source)
        return f"{method}() follows {source}({seed})" if seed else None


def check_source(source, path="<code>", places=None):
    """Check one piece of Python source. Raises SyntaxError if it cannot be parsed."""
    tree = ast.parse(source)
    scan = _Scan(tree)
    lines = source.split("\n")
    writes = False
    hits = []

    def position(node):
        return node.lineno, node.col_offset

    def visit(scope, inherited):
        nonlocal writes
        own = list(_own_nodes(scope))
        bound = _bindings(scope, own)
        constants = _constants(bound, inherited)
        outer = dict(scan.generators)
        for name in bound:
            scan.generators.pop(name, None)
        scan.constants = constants
        for node in sorted((n for n in own if isinstance(n, (ast.Assign, ast.AnnAssign, ast.Call))),
                           key=position):
            if not isinstance(node, ast.Call):
                scan.assign(node)
                continue
            if ((isinstance(node.func, ast.Attribute) and node.func.attr in WRITER_METHODS)
                    or _dotted(node.func, scan.aliases) in WRITER_NAMES):
                writes = True
            message = scan.call(node)
            if message and not any(IGNORE in line for line in lines[node.lineno - 1:node.end_lineno]):
                hits.append((node.lineno, message))
        for child in sorted((n for n in own if isinstance(n, FUNCTIONS)), key=position):
            visit(child, constants)
        if isinstance(scope, FUNCTIONS):  # keep attributes like self.rng, forget local names
            attributes = {k: v for k, v in scan.generators.items() if "." in k}
            scan.generators = {**outer, **attributes}

    visit(tree, {})
    level = "HIGH" if writes else "LOW"
    return [Finding(str(path), places[line - 1] if places else f"line {line}", level, message)
            for line, message in sorted(set(hits))]


def _notebook(text):
    """Join a notebook's code cells, keeping track of where each line came from."""
    lines, places, broken = [], [], []
    for number, cell in enumerate(json.loads(text)["cells"], 1):
        if cell.get("cell_type") != "code":
            continue
        source = cell.get("source", "")
        source = "".join(source) if isinstance(source, list) else source
        if source.lstrip().startswith(NOT_PYTHON_MAGICS):
            continue
        cleaned = []
        for line in source.replace("\r\n", "\n").split("\n"):
            body = line.lstrip()
            if body.startswith(("%", "!")):
                line = line[:len(line) - len(body)] + "pass"
            cleaned.append(line)
        try:
            ast.parse("\n".join(cleaned))
        except (SyntaxError, ValueError):
            broken.append(number)
            continue
        lines += cleaned
        places += [f"cell {number} line {i}" for i in range(1, len(cleaned) + 1)]
    return "\n".join(lines), places, broken


def _files(root):
    if root.is_file():
        yield root
        return
    for folder, folders, names in os.walk(root):
        folders[:] = sorted(d for d in folders if d not in SKIP_DIRS
                            and not os.path.exists(os.path.join(folder, d, "pyvenv.cfg")))
        for name in sorted(names):
            if name.endswith((".py", ".ipynb")):
                yield Path(folder) / name


def check_paths(paths):
    """Return (findings, skipped). Anything that could not be read is listed in skipped."""
    findings, skipped, checked = [], [], 0
    for root in map(Path, paths):
        if not root.exists():
            skipped.append(f"{root}: does not exist")
            continue
        for path in _files(root):
            try:
                text = path.read_text(encoding="utf-8-sig")
                if path.suffix == ".ipynb":
                    source, places, broken = _notebook(text)
                    skipped += [f"{path}: cell {n} could not be parsed" for n in broken]
                else:
                    source, places = text, None
                findings += check_source(source, path, places)
                checked += 1
            except (OSError, SyntaxError, ValueError, KeyError, TypeError,
                    AttributeError, RecursionError) as error:
                skipped.append(f"{path}: {type(error).__name__}")
    if not checked and not skipped:
        skipped.append("no .py or .ipynb files found")
    return findings, skipped
