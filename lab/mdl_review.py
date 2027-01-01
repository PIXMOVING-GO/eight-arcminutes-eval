"""Read-only T12 Python complexity diagnostics. Never import or execute the inputs."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import math
from pathlib import Path
import sys
import zlib


def _reference(expr):
    while isinstance(expr, ast.Attribute):
        expr = expr.value
    return isinstance(expr, ast.Name)


def _call(expr, name, arity):
    return (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name)
            and expr.func.id == name and len(expr.args) == arity and not expr.keywords)


def _target(expr):
    return _reference(expr) or (_call(expr, "len", 1) and _reference(expr.args[0]))


def _bound(expr):
    if _target(expr):
        return True
    if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.USub):
        expr = expr.operand
    if not isinstance(expr, ast.Constant):
        return False
    # Other literal thresholds may encode a learned decision surface.
    return type(expr.value) in (int, float) and expr.value in (0, 1)


def _invalid(test):
    """Recognize narrow invalid-input predicates. Leave value dispatch in the core."""
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or):
        return all(_invalid(v) for v in test.values)
    negated = isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not)
    if negated:
        test = test.operand
        if _call(test, "isinstance", 2):
            value, target = test.args
            types = target.elts if isinstance(target, ast.Tuple) else [target]
            return _reference(value) and bool(types) and all(_reference(t) for t in types)
    if isinstance(test, ast.Call) and isinstance(test.func, ast.Attribute):
        fn = test.func
        return (isinstance(fn.value, ast.Name) and fn.value.id == "math"
                and fn.attr in (("isfinite",) if negated else ("isnan", "isinf"))
                and len(test.args) == 1 and _reference(test.args[0]) and not test.keywords)
    if not isinstance(test, ast.Compare):
        return False
    left, right = test.left, test.comparators[0]
    if len(test.ops) == 1 and not negated:
        op = test.ops[0]
        if isinstance(op, ast.Is):
            return _reference(left) and isinstance(right, ast.Constant) and right.value is None
        if isinstance(op, ast.Eq):
            return (_target(left) and isinstance(right, ast.Constant)
                    and type(right.value) in (int, float) and right.value == 0)
        return (isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE))
                and (_target(left) or _target(right)) and _bound(left) and _bound(right))
    return (negated and len(test.ops) == 2 and _reference(right)
            and all(isinstance(op, (ast.Lt, ast.LtE)) for op in test.ops)
            and _bound(left) and _bound(test.comparators[-1]))


def _reject(stmt):
    if isinstance(stmt, ast.Return):
        v = stmt.value
        return v is None or (isinstance(v, ast.Constant) and (v.value is None or v.value is False))
    if not isinstance(stmt, ast.Raise) or stmt.cause is not None:
        return False
    exc = stmt.exc
    if isinstance(exc, ast.Call):
        if exc.keywords or len(exc.args) > 1 or any(
                not isinstance(a, ast.Constant) or type(a.value) is not str for a in exc.args):
            return False
        exc = exc.func
    return isinstance(exc, ast.Name) and exc.id in {
        "ValueError", "TypeError", "IndexError", "KeyError", "OverflowError", "ArithmeticError"
    }


class _SeparateGuards(ast.NodeTransformer):
    def __init__(self):
        self.guards = []

    def visit_If(self, node):
        if (not node.orelse and len(node.body) == 1 and _reject(node.body[0])
                and _invalid(node.test)):
            self.guards.append(node)
            return None
        return self.generic_visit(node)


def _mdl(tree):
    payload = ast.dump(tree, include_attributes=False).encode("utf-8")
    return len(zlib.compress(payload, level=9))


def measure_mdl(source: str) -> dict:
    if type(source) is not str:
        raise ValueError("expected Python source text")
    try:
        tree = ast.parse(source)
        # Parsing alone permits invalid constructs such as a top-level return.
        compile(tree, "<mdl>", "exec", dont_inherit=True)
        splitter = _SeparateGuards()
        core = splitter.visit(tree)
        branches = vocabulary = 0
        for node in ast.walk(core):
            if isinstance(node, (ast.If, ast.IfExp, ast.match_case)):
                branches += 1
            if isinstance(node, (ast.List, ast.Set, ast.Tuple, ast.Dict)):
                values = node.keys if isinstance(node, ast.Dict) else node.elts
                vocabulary += sum(isinstance(v, ast.Constant) for v in values)
        guards = ast.Module(body=splitter.guards, type_ignores=[])
        return {
            "source_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
            "guard_count": len(splitter.guards),
            "branch_count": branches,
            "literal_entries": vocabulary,
            "defensive_mdl_bytes": _mdl(guards) if splitter.guards else 0,
            "nondefensive_mdl_bytes": _mdl(core),
        }
    except (SyntaxError, ValueError, OverflowError, RecursionError) as exc:
        raise ValueError("invalid or excessively nested Python input") from exc


def review_mdl(before: str, after: str, *, file_churn: int, before_gap: float, after_gap: float) -> dict:
    """Review two versions of one file with paired, nonnegative generalization gaps."""
    if type(file_churn) is not int or file_churn < 0:
        raise ValueError("file_churn must be a nonnegative integer")
    for gap in (before_gap, after_gap):
        if type(gap) not in (float, int) or not 0 <= gap <= 1 or not math.isfinite(gap):
            raise ValueError("expected finite gaps in [0, 1]")
    base, candidate = measure_mdl(before), measure_mdl(after)
    growth = candidate["nondefensive_mdl_bytes"] - base["nondefensive_mdl_bytes"]
    review = growth > 0 and (file_churn >= 2 or after_gap > before_gap)
    return {
        "verdict": "REVIEW" if review else "NO_ALERT",
        "before": base, "after": candidate,
        "nondefensive_delta_bytes": growth,
        "file_churn": file_churn, "before_gap": before_gap, "after_gap": after_gap,
        "python": sys.version.split()[0], "zlib": zlib.ZLIB_RUNTIME_VERSION,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--file-churn", required=True, type=int)
    parser.add_argument("--before-gap", required=True, type=float)
    parser.add_argument("--after-gap", required=True, type=float)
    args = parser.parse_args(argv)
    try:
        report = review_mdl(args.before.read_bytes().decode("utf-8"), args.after.read_bytes().decode("utf-8"),
                            file_churn=args.file_churn, before_gap=args.before_gap, after_gap=args.after_gap)
    except (OSError, ValueError):
        parser.error("invalid source files or review measurements")
    print(json.dumps(report, allow_nan=False, sort_keys=True))


if __name__ == "__main__":
    main()
