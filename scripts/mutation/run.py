#!/usr/bin/env python3
"""Do the tests notice when the fertilizer calculation is wrong?

A test suite can be green and still prove little: it only shows that the tests agree with the code as it is.
This script turns the question round. It changes the calculation on purpose, one small fault at a time
(`<` becomes `<=`, `*` becomes `/`, 0.52 becomes 0.53, a line is left out ...), and runs the tests against each
changed copy. A fault that no test notices is printed. Either a test is missing, or the change makes no
difference to anybody; the second kind is listed with its reason in accepted.json.

    python scripts/mutation/run.py                      # everything, about two minutes on 4 cores
    python scripts/mutation/run.py --only dose.py       # one file
    python scripts/mutation/run.py --list               # what would be tried

It exits with 1 for a fault that is neither noticed nor listed, and for a line in accepted.json that no longer
fits. Nothing in the repository is changed: the faulty copy only exists in the memory of a child process.
Standard library and pytest only, Linux and macOS (it needs os.fork).
"""
from __future__ import annotations

import argparse
import ast
import copy
import importlib.abc
import importlib.machinery
import json
import os
import signal
import sys
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ML = ROOT / "ml"
SOIL = ML / "app" / "soil"
ACCEPTED = Path(__file__).with_name("accepted.json")

# From the printed number to the bags: every line a number of the plan passes through.
# With each file the tests that are asked first; the others only judge what those let through.
TARGETS = {"dose.py": "test_dose.py", "normalize.py": "test_normalize.py", "profiles.py": "test_dose.py",
           "service.py": "test_service.py"}
TESTS = ("test_dose.py", "test_normalize.py", "test_service.py", "test_rating.py")
TIMEOUT_S = 60      # a fault can make a loop endless; that counts as noticed

COMPARE = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq,
           ast.NotEq: ast.Eq, ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is}
ARITHMETIC = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Div, ast.Div: ast.Mult}
SWAP_CALL = {"max": "min", "min": "max", "any": "all", "all": "any"}


@dataclass(frozen=True)
class Mutant:
    file: str
    line: int
    where: str      # function, or "module"
    before: str
    after: str
    nth: int        # the same change can be possible twice in one function
    path: tuple     # way from the module node to the changed node
    replacement: object

    @property
    def key(self) -> str:
        again = f" #{self.nth}" if self.nth > 1 else ""
        return f"{self.file}: {self.where}: {self.before} -> {self.after}{again}"


def _step(number, sign: int):
    """One step in the last printed digit, the size of a typing mistake: 0.52 -> 0.53, 180 -> 181."""
    if isinstance(number, int):
        return number + sign
    digits = len(repr(number).partition(".")[2]) if "e" not in repr(number) else 6
    return round(number + sign * 10 ** -digits, digits)


def _changes(node: ast.AST):
    """Every small fault that can be put in the place of this one node."""
    if isinstance(node, ast.Compare) and len(node.ops) >= 1:
        for i, op in enumerate(node.ops):
            new = copy.deepcopy(node)
            new.ops[i] = COMPARE[type(op)]()
            yield new
    elif isinstance(node, ast.BinOp) and type(node.op) in ARITHMETIC:
        new = copy.deepcopy(node)
        new.op = ARITHMETIC[type(node.op)]()
        yield new
    elif isinstance(node, ast.BoolOp):
        new = copy.deepcopy(node)
        new.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
        yield new
        for i in range(len(node.values)):       # one part of the condition left out
            rest = [copy.deepcopy(v) for j, v in enumerate(node.values) if j != i]
            yield rest[0] if len(rest) == 1 else ast.BoolOp(op=copy.deepcopy(node.op), values=rest)
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.Not, ast.USub)):
        yield copy.deepcopy(node.operand)
    elif isinstance(node, ast.IfExp):
        yield copy.deepcopy(node.body)
        yield copy.deepcopy(node.orelse)
    elif isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, bool):
            yield ast.Constant(not value)
        elif isinstance(value, (int, float)):
            yield ast.Constant(_step(value, +1))
            yield ast.Constant(_step(value, -1))
        elif isinstance(value, str):
            yield ast.Constant("" if value else "x")
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        if node.func.id in SWAP_CALL:
            new = copy.deepcopy(node)
            new.func.id = SWAP_CALL[node.func.id]
            yield new
        elif node.func.id == "round":
            yield copy.deepcopy(node.args[0])
    elif isinstance(node, (ast.If, ast.While)):
        for verdict in (True, False):
            new = copy.copy(node)
            new.test = ast.Constant(verdict)
            yield new
    elif isinstance(node, (ast.AugAssign, ast.Continue, ast.Raise)) or (
            isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)):
        yield ast.Pass()
    elif isinstance(node, ast.Return) and node.value is not None and not (
            isinstance(node.value, ast.Constant) and node.value.value is None):
        yield ast.Return(ast.Constant(None))


def _text(node: ast.AST) -> str:
    if isinstance(node, (ast.If, ast.While)):
        return f"{type(node).__name__.lower()} {ast.unparse(node.test)}"
    text = " ".join(ast.unparse(node).split())
    return text if len(text) <= 160 else text[:157] + "..."


def _skip(parent: ast.AST, field: str, node: ast.AST) -> bool:
    if isinstance(parent, (ast.Module, ast.FunctionDef, ast.ClassDef)) and isinstance(node, ast.Expr) \
            and isinstance(node.value, ast.Constant):
        return True                                             # documentation
    if field in ("annotation", "returns"):
        return True                                             # types are not used when the code runs
    if isinstance(parent, ast.Module) and isinstance(node, (ast.Import, ast.ImportFrom)):
        return True
    return isinstance(node, ast.JoinedStr) and field == "format_spec"


def mutants_of(file: str) -> list[Mutant]:
    tree = ast.parse((SOIL / file).read_text(encoding="utf-8"))
    found: list[Mutant] = []
    seen: dict[tuple, int] = {}

    def walk(node, path, where):
        for field, value in ast.iter_fields(node):
            children = [(field, None, value)] if isinstance(value, ast.AST) else \
                [(field, i, v) for i, v in enumerate(value) if isinstance(v, ast.AST)] if isinstance(value, list) else []
            for name, index, child in children:
                if _skip(node, name, child):
                    continue
                here = path + ((name, index),)
                inside = child.name if isinstance(child, (ast.FunctionDef, ast.ClassDef)) else where
                for new in _changes(child):
                    before, after = _text(child), _text(new)
                    if before == after:
                        continue
                    n = seen[(where, before, after)] = seen.get((where, before, after), 0) + 1
                    found.append(Mutant(file, getattr(child, "lineno", 0), where, before, after, n, here, new))
                walk(child, here, inside)

    walk(tree, (), "module")
    return found


def _mutated_code(mutant: Mutant):
    source = SOIL / mutant.file
    tree = ast.parse(source.read_text(encoding="utf-8"))
    node = tree
    for name, index in mutant.path[:-1]:
        node = getattr(node, name) if index is None else getattr(node, name)[index]
    name, index = mutant.path[-1]
    if index is None:
        setattr(node, name, mutant.replacement)
    else:
        getattr(node, name)[index] = mutant.replacement
    return compile(ast.fix_missing_locations(tree), str(source), "exec")


class _Faulty(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Hands out the changed module when the tests import it."""

    def __init__(self, mutant: Mutant):
        self.name = "app.soil." + mutant.file.removesuffix(".py")
        self.code = _mutated_code(mutant)

    def find_spec(self, fullname, path, target=None):
        return importlib.machinery.ModuleSpec(fullname, self) if fullname == self.name else None

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        exec(self.code, module.__dict__)


def _child(mutant: Mutant | None) -> int:
    import pytest
    first = []
    if mutant is not None:
        sys.meta_path.insert(0, _Faulty(mutant))
        first = [TARGETS[mutant.file]]
    quiet = ["-q", "-x", "--no-header", "--tb=no", "-p", "no:cacheprovider", "-W", "ignore"]
    for names in (first, [t for t in TESTS if t not in first]):
        code = int(pytest.main([*quiet, *(f"tests/{t}" for t in names)])) if names else 0
        if code:
            return code
    return 0


def _start(mutant: Mutant | None) -> int:
    pid = os.fork()
    if pid:
        return pid
    try:
        signal.alarm(TIMEOUT_S)
        if mutant is not None:
            null = os.open(os.devnull, os.O_WRONLY)
            os.dup2(null, 1)
            os.dup2(null, 2)
        code = _child(mutant)
    except BaseException:       # the faulty module cannot even be imported: every test fails
        code = 1
    os._exit(code)


def run(mutants: list[Mutant], jobs: int) -> list[Mutant]:
    """The mutants for which every test still passed."""
    survivors, running, done = [], {}, 0
    waiting = list(reversed(mutants))
    while waiting or running:
        while waiting and len(running) < jobs:
            mutant = waiting.pop()
            running[_start(mutant)] = mutant
        pid, status = os.wait()
        mutant = running.pop(pid)
        done += 1
        if os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0:
            survivors.append(mutant)
        elif os.WIFEXITED(status) and os.WEXITSTATUS(status) not in (1, 2):
            raise SystemExit(f"pytest ended with {os.WEXITSTATUS(status)} for {mutant.key}: that is no verdict")
        if done % 100 == 0:
            print(f"  {done} of {len(mutants)} tried, {len(survivors)} not noticed so far", flush=True)
    return sorted(survivors, key=lambda m: (m.file, m.line, m.key))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", choices=list(TARGETS), action="append", help="only this file (can be repeated)")
    parser.add_argument("--jobs", type=int, default=len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else 4)
    parser.add_argument("--list", action="store_true", help="print the faults, try none")
    args = parser.parse_args(argv)

    mutants = [m for f in (args.only or TARGETS) for m in mutants_of(f)]
    if args.list:
        for m in mutants:
            print(f"{m.line:4} {m.key}")
        return 0

    sys.dont_write_bytecode = True
    os.chdir(ML)
    sys.path.insert(0, str(ML))
    import pydantic, pytest  # noqa: E401, F401  loaded once here, so that each child starts at once
    pid = _start(None)
    if os.waitpid(pid, 0)[1] != 0:
        print("FAIL: the tests do not pass on the unchanged code, so they cannot judge a changed one")
        return 1

    began = time.monotonic()
    survivors = run(mutants, max(1, args.jobs))
    accepted = {e["fault"]: e["reason"] for e in json.loads(ACCEPTED.read_text(encoding="utf-8"))} \
        if ACCEPTED.exists() else {}
    files = tuple(args.only or TARGETS)
    open_ = [m for m in survivors if m.key not in accepted]
    stale = [k for k in accepted if k.startswith(files) and k not in {m.key for m in survivors}]
    print(f"\n{len(mutants)} faults tried in {time.monotonic() - began:.0f} s: "
          f"{len(mutants) - len(survivors)} noticed, {len(survivors) - len(open_)} accepted with a reason, "
          f"{len(open_)} not noticed")
    for m in open_:
        print(f"  ml/app/soil/{m.file}:{m.line}  {m.key.split(': ', 1)[1]}")
    for k in stale:
        print(f"  accepted.json: noticed by a test now, or no longer possible: {k}")
    return 1 if open_ or stale else 0


if __name__ == "__main__":
    sys.exit(main())
