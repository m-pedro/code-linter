import ast
from dataclasses import dataclass
import io
from pathlib import Path
import re
import tokenize
from typing import Any, Dict, List, Set, Tuple

from linter.config import LinterConfig

_NOQA_RE = re.compile(r"#\s*noqa(?::\s*([A-Za-z0-9_,\s]+))?", re.IGNORECASE)
_TERMINATORS = (ast.Return, ast.Raise, ast.Break, ast.Continue)
_SHADOWED_BUILTINS: Set[str] = {
    "dict", "filter", "id", "input", "int", "len", "list",
    "map", "max", "min", "object", "open", "range", "set", "str", "sum", "type",
}


@dataclass(frozen=True)
class Diagnostic:
    path: str
    line: int
    col: int
    code: str
    message: str

    def format(self) -> str:
        return f"{self.path}:{self.line}:{self.col} [{self.code}] {self.message}"


def _extract_noqa_map(source: str) -> Dict[int, Set[str] | None]:
    noqa_map: Dict[int, Set[str] | None] = {}
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type != tokenize.COMMENT:
            continue
        match = _NOQA_RE.search(tok.string)
        if not match:
            continue
        line_no = tok.start[0]
        codes_group = match.group(1)
        if codes_group is None:
            noqa_map[line_no] = None
        else:
            codes = {c.strip().upper() for c in codes_group.split(",") if c.strip()}
            if noqa_map.get(line_no) is None and line_no in noqa_map:
                continue
            noqa_map[line_no] = (noqa_map.get(line_no) or set()) | codes
    return noqa_map


def _is_suppressed(diag: Diagnostic, ignore: Set[str], noqa_map: Dict[int, Set[str] | None]) -> bool:
    code = diag.code.upper()
    if code in ignore:
        return True
    if diag.line in noqa_map:
        line_codes = noqa_map[diag.line]
        return line_codes is None or code in line_codes
    return False


def _is_mutable_default(node: ast.AST) -> bool:
    if isinstance(node, (ast.List, ast.Dict, ast.Set)):
        return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return node.func.id in {"list", "dict", "set"}
    return False


def _cyclomatic_complexity(node: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    score = 1
    branch_nodes = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp)
    for child in ast.walk(node):
        if isinstance(child, branch_nodes):
            score += 1
        elif isinstance(child, ast.BoolOp):
            score += len(child.values) - 1
        elif isinstance(child, ast.comprehension):
            score += len(child.ifs)
    return score


class _LinterVisitor(ast.NodeVisitor):
    def __init__(self, path: str, max_func_lines: int = 40, max_complexity: int = 10) -> None:
        self.path = path
        self.max_func_lines = max_func_lines
        self.max_complexity = max_complexity
        self.diagnostics: List[Diagnostic] = []
        self.imports: Dict[str, Tuple[int, int]] = {}
        self.used_names: Set[str] = set()

    def _add(self, node: ast.AST, code: str, message: str) -> None:
        self.diagnostics.append(
            Diagnostic(
                path=self.path,
                line=getattr(node, "lineno", 1),
                col=getattr(node, "col_offset", 0) + 1,
                code=code,
                message=message,
            )
        )

    def _check_unreachable(self, stmts: List[ast.stmt]) -> None:
        for idx, stmt in enumerate(stmts[:-1]):
            if isinstance(stmt, _TERMINATORS):
                self._add(stmts[idx + 1], "L007", "Unreachable code after control-flow terminator.")
                break

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            bound = alias.asname or alias.name.split(".")[0]
            self.imports[bound] = (node.lineno, node.col_offset + 1)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            if alias.name != "*":
                bound = alias.asname or alias.name
                self.imports[bound] = (node.lineno, node.col_offset + 1)
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            self.used_names.add(node.id)
        elif isinstance(node.ctx, ast.Store) and node.id in _SHADOWED_BUILTINS:
            self._add(node, "L010", f"Variable `{node.id}` shadows a Python built-in.")
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.type is None:
            self._add(node, "L002", "Bare `except:` clause; catch a specific exception type.")
        self._check_unreachable(node.body)
        self.generic_visit(node)

    def visit_Compare(self, node: ast.Compare) -> None:
        for op, comparator in zip(node.ops, node.comparators):
            is_eq_op = isinstance(op, (ast.Eq, ast.NotEq))
            is_singleton = isinstance(comparator, ast.Constant) and (
                comparator.value is None or isinstance(comparator.value, bool)
            )
            if is_eq_op and is_singleton:
                self._add(
                    comparator,
                    "L008",
                    f"Comparison to `{comparator.value}` using `==`/`!=`; use `is`/`is not` or truthiness.",
                )
        self.generic_visit(node)

    def visit_Dict(self, node: ast.Dict) -> None:
        seen: Set[Tuple[type, Any]] = set()
        for key in node.keys:
            if isinstance(key, ast.Constant):
                marker = (type(key.value), key.value)
                if marker in seen:
                    self._add(key, "L009", f"Duplicate dictionary key `{key.value!r}`.")
                seen.add(marker)
        self.generic_visit(node)

    def visit_If(self, node: ast.If) -> None:
        self._check_unreachable(node.body)
        self._check_unreachable(node.orelse)
        self.generic_visit(node)

    def visit_For(self, node: ast.For) -> None:
        self._check_unreachable(node.body)
        self._check_unreachable(node.orelse)
        self.generic_visit(node)

    def visit_While(self, node: ast.While) -> None:
        self._check_unreachable(node.body)
        self._check_unreachable(node.orelse)
        self.generic_visit(node)

    def _check_function_args(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        defaults = list(node.args.defaults) + [d for d in node.args.kw_defaults if d is not None]
        for default in defaults:
            if _is_mutable_default(default):
                self._add(default, "L001", f"Mutable default argument in `{node.name}`; use `None` instead.")

        all_args = list(node.args.posonlyargs) + list(node.args.args) + list(node.args.kwonlyargs)
        for arg in all_args:
            if arg.arg in _SHADOWED_BUILTINS:
                self._add(arg, "L010", f"Parameter `{arg.arg}` shadows a Python built-in.")

    def _check_unused_locals(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        assigned: Dict[str, ast.AST] = {}
        loaded: Set[str] = set()
        for child in ast.walk(node):
            if isinstance(child, ast.Name):
                if isinstance(child.ctx, ast.Store) and not child.id.startswith("_"):
                    assigned.setdefault(child.id, child)
                elif isinstance(child.ctx, ast.Load):
                    loaded.add(child.id)
        for name, assign_node in assigned.items():
            if name not in loaded:
                self._add(assign_node, "L004", f"Local variable `{name}` is assigned to but never used.")

    def _check_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self._check_function_args(node)
        self._check_unused_locals(node)
        self._check_unreachable(node.body)

        if node.end_lineno is not None:
            length = node.end_lineno - node.lineno + 1
            if length > self.max_func_lines:
                self._add(node, "L005", f"Function `{node.name}` is {length} lines long (max {self.max_func_lines}).")

        complexity = _cyclomatic_complexity(node)
        if complexity > self.max_complexity:
            self._add(
                node,
                "L006",
                f"Function `{node.name}` has cyclomatic complexity {complexity} (max {self.max_complexity}).",
            )
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._check_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._check_function(node)

    def finalize(self) -> List[Diagnostic]:
        for name, (line, col) in self.imports.items():
            if name not in self.used_names and not name.startswith("_"):
                self.diagnostics.append(
                    Diagnostic(
                        path=self.path,
                        line=line,
                        col=col,
                        code="L003",
                        message=f"Imported name `{name}` is unused.",
                    )
                )
        return sorted(self.diagnostics, key=lambda d: (d.line, d.col, d.code))


def lint_source(
    source: str,
    path: str = "<string>",
    max_func_lines: int = 40,
    max_complexity: int = 10,
    ignore: Set[str] | None = None,
    config: LinterConfig | None = None,
) -> List[Diagnostic]:
    effective_max = config.max_func_lines if config is not None else max_func_lines
    effective_comp = config.max_complexity if config is not None else max_complexity
    effective_ignore = {c.upper() for c in (config.ignore if config is not None else (ignore or set()))}

    tree = ast.parse(source, filename=path)
    visitor = _LinterVisitor(
        path=path,
        max_func_lines=effective_max,
        max_complexity=effective_comp,
    )
    visitor.visit(tree)

    noqa_map = _extract_noqa_map(source)
    return [d for d in visitor.finalize() if not _is_suppressed(d, effective_ignore, noqa_map)]


def lint_file(
    file_path: Path,
    max_func_lines: int = 40,
    max_complexity: int = 10,
    ignore: Set[str] | None = None,
    config: LinterConfig | None = None,
) -> List[Diagnostic]:
    source = file_path.read_text(encoding="utf-8")
    return lint_source(
        source,
        path=str(file_path),
        max_func_lines=max_func_lines,
        max_complexity=max_complexity,
        ignore=ignore,
        config=config,
    )
