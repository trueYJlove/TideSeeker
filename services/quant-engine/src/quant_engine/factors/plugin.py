"""Validate the supported Python subset before building any plug-in expression."""

import ast
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from typing import cast

import polars as pl

from quant_engine.factors.base import BaseFactor, FactorMeta

_CONSTRUCTORS = {
    "col",
    "lit",
    "when",
    "coalesce",
    "min_horizontal",
    "max_horizontal",
    "sum_horizontal",
}
_DTYPES = {"Float64", "Float32", "Int64", "Int32", "Boolean", "String"}
_METHODS = {
    "abs",
    "alias",
    "cast",
    "clip",
    "cum_max",
    "cum_min",
    "cum_prod",
    "cum_sum",
    "diff",
    "exp",
    "fill_nan",
    "fill_null",
    "first",
    "is_finite",
    "is_in",
    "is_nan",
    "is_not_null",
    "is_null",
    "last",
    "log",
    "log1p",
    "max",
    "mean",
    "median",
    "min",
    "otherwise",
    "over",
    "pct_change",
    "pow",
    "rank",
    "rolling_max",
    "rolling_mean",
    "rolling_median",
    "rolling_min",
    "rolling_std",
    "rolling_sum",
    "rolling_var",
    "shift",
    "sign",
    "sqrt",
    "std",
    "sum",
    "then",
    "var",
}
_BINARY = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod, ast.Pow, ast.BitAnd, ast.BitOr)
_COMPARE = (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE)


class PluginValidationError(ValueError):
    """The file or its expression failed the factor plug-in checks."""


def _error(node: ast.AST, message: str) -> PluginValidationError:
    return PluginValidationError(f"Line {getattr(node, 'lineno', '?')}: {message}")


def _check_call(node: ast.Call, locals_: set[str]) -> None:
    target = node.func
    if not isinstance(target, ast.Attribute):
        raise _error(node, "call a supported Polars constructor or expression method")
    method = target.attr
    if isinstance(target.value, ast.Name) and target.value.id == "pl":
        if method not in _CONSTRUCTORS:
            raise _error(node, f"unsupported Polars constructor {method}")
    else:
        if method not in _METHODS:
            raise _error(node, f"unsupported expression method {method}")
        _check_expr(target.value, locals_)

    keywords = {keyword.arg: keyword.value for keyword in node.keywords}
    if None in keywords:
        raise _error(node, "keyword expansion is unsupported")
    if method in {"shift", "diff", "pct_change"}:
        offset = node.args[0] if node.args else keywords.get("n", ast.Constant(value=1))
        if (
            not isinstance(offset, ast.Constant)
            or type(offset.value) is not int
            or offset.value < 0
        ):
            raise _error(
                node, f"{method} requires a nonnegative integer literal offset"
            )
    for keyword in ("center", "reverse"):
        option = keywords.get(keyword)
        if option is not None and not (
            isinstance(option, ast.Constant) and option.value is False
        ):
            raise _error(node, f"{keyword}=True may read future observations")
    if method == "fill_null":
        if len(node.args) >= 2 and "strategy" in keywords:
            raise _error(node, "fill_null strategy specified multiple times")
        strategy = node.args[1] if len(node.args) >= 2 else keywords.get("strategy")
        if strategy is not None and (
            not isinstance(strategy, ast.Constant)
            or strategy.value not in ("forward", "zero", "one")
        ):
            raise _error(node, "fill_null strategy must be forward, zero or one")
    for arg in node.args:
        _check_expr(arg, locals_)
    for value in keywords.values():
        _check_expr(value, locals_)


def _check_expr(node: ast.AST, locals_: set[str]) -> None:
    if isinstance(node, ast.Constant) and isinstance(
        node.value, (str, int, float, bool, type(None))
    ):
        return
    if isinstance(node, ast.Name) and node.id in locals_:
        return
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        if node.value.id == "pl" and node.attr in _DTYPES:
            return
    if isinstance(node, (ast.List, ast.Tuple)):
        for item in node.elts:
            _check_expr(item, locals_)
        return
    if isinstance(node, ast.BinOp) and isinstance(node.op, _BINARY):
        _check_expr(node.left, locals_)
        _check_expr(node.right, locals_)
        return
    if isinstance(node, ast.UnaryOp) and isinstance(
        node.op, (ast.UAdd, ast.USub, ast.Invert)
    ):
        _check_expr(node.operand, locals_)
        return
    if (
        isinstance(node, ast.Compare)
        and len(node.ops) == 1
        and isinstance(node.ops[0], _COMPARE)
    ):
        _check_expr(node.left, locals_)
        _check_expr(node.comparators[0], locals_)
        return
    if isinstance(node, ast.Call):
        _check_call(node, locals_)
        return
    raise _error(node, f"unsupported expression {type(node).__name__}")


def _is_docstring(statement: ast.stmt) -> bool:
    return (
        isinstance(statement, ast.Expr)
        and isinstance(statement.value, ast.Constant)
        and isinstance(statement.value.value, str)
    )


def _check_function(function: ast.FunctionDef) -> None:
    args = function.args
    if (
        function.name != "compute"
        or function.decorator_list
        or getattr(function, "type_params", [])
        or function.type_comment
        or args.args
        or args.posonlyargs
        or args.kwonlyargs
        or args.vararg
        or args.kwarg
    ):
        raise _error(function, "declare a single undecorated compute() function")
    annotation = function.returns
    if annotation is not None and not (
        isinstance(annotation, ast.Attribute)
        and isinstance(annotation.value, ast.Name)
        and annotation.value.id == "pl"
        and annotation.attr == "Expr"
    ):
        raise _error(annotation, "the return annotation must be pl.Expr")
    statements = function.body[1:] if _is_docstring(function.body[0]) else function.body
    if (
        not statements
        or not isinstance(statements[-1], ast.Return)
        or statements[-1].value is None
    ):
        raise _error(function, "compute() must return a Polars expression")
    known: set[str] = set()
    for statement in statements[:-1]:
        if not isinstance(statement, ast.Assign) or len(statement.targets) != 1:
            raise _error(statement, "only local expression assignments are supported")
        target = statement.targets[0]
        if (
            not isinstance(target, ast.Name)
            or target.id == "pl"
            or target.id.startswith("_")
        ):
            raise _error(statement, "invalid local expression name")
        _check_expr(statement.value, known)
        known.add(target.id)
    _check_expr(statements[-1].value, known)


def read_plugin(path: Path, *, expected_sha256: str | None = None) -> BaseFactor:
    """Parse a local Python plug-in, compiling only the checked expression builder."""
    try:
        content = path.read_bytes()
        if (
            expected_sha256 is not None
            and sha256(content).hexdigest() != expected_sha256
        ):
            raise PluginValidationError("Trusted plugin SHA-256 mismatch")
        tree = ast.parse(content.decode("utf-8-sig"), filename=str(path))
    except (OSError, UnicodeError, SyntaxError) as error:
        raise PluginValidationError(f"Cannot parse {path.name}: {error}") from error

    metadata = None
    function = None
    has_import = False
    for index, statement in enumerate(tree.body):
        if index == 0 and _is_docstring(statement):
            continue
        if (
            isinstance(statement, ast.Import)
            and not has_import
            and len(statement.names) == 1
        ):
            imported = statement.names[0]
            if imported.name == "polars" and imported.asname == "pl":
                has_import = True
                continue
        if (
            isinstance(statement, ast.Assign)
            and len(statement.targets) == 1
            and metadata is None
        ):
            target = statement.targets[0]
            if isinstance(target, ast.Name) and target.id == "FACTOR":
                if not isinstance(statement.value, ast.Dict):
                    raise _error(statement, "FACTOR metadata must be a literal mapping")
                try:
                    fields = ast.literal_eval(statement.value)
                    if len(fields) != len(statement.value.keys):
                        raise ValueError("duplicate keys in FACTOR metadata")
                    metadata = FactorMeta(**fields)
                except (TypeError, ValueError) as error:
                    raise _error(
                        statement, f"invalid FACTOR metadata: {error}"
                    ) from error
                continue
        if isinstance(statement, ast.FunctionDef) and function is None:
            _check_function(statement)
            function = statement
            continue
        raise _error(statement, "unsupported top-level statement")
    if metadata is None or function is None:
        raise PluginValidationError(
            "A plugin must define FACTOR metadata and compute()"
        )
    scope: dict[str, object] = {"__builtins__": {}, "pl": pl}
    try:
        program = compile(
            ast.Module(body=[function], type_ignores=[]), str(path), "exec"
        )
        exec(program, scope)
        expression = cast(Callable[[], object], scope["compute"])()
    except Exception as error:
        raise PluginValidationError(f"Cannot build {metadata.id}: {error}") from error
    if not isinstance(expression, pl.Expr):
        raise PluginValidationError("compute() must return a single polars.Expr")
    return BaseFactor(metadata, expression)
