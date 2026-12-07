import ast
from dataclasses import dataclass
import io
from pathlib import Path
import re
import tokenize
from typing import Dict, List, Set, Tuple

from linter.config import LinterConfig

_NOQA_RE = re.compile(r"#\s*noqa(?::\s*([A-Za-z0-9_,\s]+))?", re.IGNORECASE)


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
    """Map 1-based line numbers to suppressed codes (`None` means suppress all)."""
    noqa_map: Dict[int, Set[str] | None] = {}
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    for tok in tokens:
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
            if line_no in noqa_map and noqa_map[line_no] is None:
                continue
            existing = noqa_map.get(line_no)
            noqa_map[line_no] = (existing or set()) | codes
    return noqa_map


def _is_suppressed(diag: Diagnostic, ignore: Set[str], noqa_map: Dict[int, Set[str] | None]) -> bool:
    code = diag.code.upper()
    if code in ignore:
        return True
    if diag.line in noqa_map:
        line_codes = noqa_map[diag.line]
        if line_codes is None or code in line_codes:
            return True
    return False


def _is_mutable_default(node: ast.AST) -> bool:
    if isinstance(node, (ast.List, ast.Dict, ast.Set)):
        return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return node.func.id in {"list", "dict", "set"}
    return False


class _LinterVisitor(ast.NodeVisitor):
    def __init__(self, path: str, max_func_lines: int = 40) -> None:
        self.path = path
        self.max_func_lines = max_func_lines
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

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            bound = alias.asname or alias.name.split(".")[0]
            self.imports[bound] = (node.lineno, node.col_offset + 1)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            if alias.name == "*":
                continue
            bound = alias.asname or alias.name
            self.imports[bound] = (node.lineno, node.col_offset + 1)
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            self.used_names.add(node.id)
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.type is None:
            self._add(node, "L002", "Bare `except:` clause; catch a specific exception type.")
        self.generic_visit(node)

    def _check_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        all_defaults = list(node.args.defaults) + [
            d for d in node.args.kw_defaults if d is not None
        ]
        for default in all_defaults:
            if _is_mutable_default(default):
                self._add(
                    default,
                    "L001",
                    f"Mutable default argument in `{node.name}`; use `None` instead.",
                )

        if node.end_lineno is not None:
            length = node.end_lineno - node.lineno + 1
            if length > self.max_func_lines:
                self._add(
                    node,
                    "L005",
                    f"Function `{node.name}` is {length} lines long (max {self.max_func_lines}).",
                )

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
                self._add(
                    assign_node,
                    "L004",
                    f"Local variable `{name}` is assigned to but never used.",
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
    ignore: Set[str] | None = None,
    config: LinterConfig | None = None,
) -> List[Diagnostic]:
    effective_max = config.max_func_lines if config is not None else max_func_lines
    effective_ignore = {c.upper() for c in (config.ignore if config is not None else (ignore or set()))}

    tree = ast.parse(source, filename=path)
    visitor = _LinterVisitor(path=path, max_func_lines=effective_max)
    visitor.visit(tree)

    noqa_map = _extract_noqa_map(source)
    return [
        d for d in visitor.finalize()
        if not _is_suppressed(d, effective_ignore, noqa_map)
    ]


def lint_file(
    file_path: Path,
    max_func_lines: int = 40,
    ignore: Set[str] | None = None,
    config: LinterConfig | None = None,
) -> List[Diagnostic]:
    source = file_path.read_text(encoding="utf-8")
    return lint_source(
        source,
        path=str(file_path),
        max_func_lines=max_func_lines,
        ignore=ignore,
        config=config,
    )
