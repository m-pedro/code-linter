import ast
import difflib
from pathlib import Path
import re
from typing import Dict, List, Set, Tuple

from linter.config import LinterConfig
from linter.rules import _extract_noqa_map

_EQ_NONE_RE = re.compile(r"==\s*None\b")
_NE_NONE_RE = re.compile(r"!=\s*None\b")


def _line_suppressed(line_no: int, code: str, ignore: Set[str], noqa_map: Dict[int, Set[str] | None]) -> bool:
    if code in ignore:
        return True
    if line_no in noqa_map:
        suppressed = noqa_map[line_no]
        return suppressed is None or code in suppressed
    return False


def _format_alias(alias: ast.alias) -> str:
    return f"{alias.name} as {alias.asname}" if alias.asname else alias.name


def _rebuild_import(node: ast.Import | ast.ImportFrom, unused: Set[str], indent: str) -> str | None:
    kept: List[str] = []
    for alias in node.names:
        bound = alias.asname or (alias.name.split(".")[0] if isinstance(node, ast.Import) else alias.name)
        if alias.name == "*" or bound not in unused:
            kept.append(_format_alias(alias))
    if not kept:
        return None
    joined = ", ".join(kept)
    if isinstance(node, ast.Import):
        return f"{indent}import {joined}\n"
    dots = "." * node.level
    mod = node.module or ""
    return f"{indent}from {dots}{mod} import {joined}\n"


def _find_unused_imports(tree: ast.AST) -> Set[str]:
    imported: Set[str] = set()
    used: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name != "*":
                    imported.add(alias.asname or alias.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            used.add(node.id)
    return {name for name in imported if name not in used and not name.startswith("_")}


def _collect_import_edits(
    tree: ast.AST,
    lines: List[str],
    unused: Set[str],
    ignore: Set[str],
    noqa_map: Dict[int, Set[str] | None],
) -> Dict[int, Tuple[int, str | None]]:
    edits: Dict[int, Tuple[int, str | None]] = {}
    if "L003" in ignore or not unused:
        return edits
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        if _line_suppressed(node.lineno, "L003", ignore, noqa_map):
            continue
        names = [
            a.asname or (a.name.split(".")[0] if isinstance(node, ast.Import) else a.name)
            for a in node.names
            if a.name != "*"
        ]
        if any(name in unused for name in names):
            raw_line = lines[node.lineno - 1]
            indent = raw_line[: len(raw_line) - len(raw_line.lstrip())]
            end_line = node.end_lineno or node.lineno
            edits[node.lineno] = (end_line, _rebuild_import(node, unused, indent))
    return edits


def _collect_none_lines(
    tree: ast.AST,
    ignore: Set[str],
    noqa_map: Dict[int, Set[str] | None],
) -> Set[int]:
    target_lines: Set[int] = set()
    if "L008" in ignore:
        return target_lines
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare):
            continue
        for op, comp in zip(node.ops, node.comparators):
            is_eq = isinstance(op, (ast.Eq, ast.NotEq))
            if is_eq and isinstance(comp, ast.Constant) and comp.value is None:
                if not _line_suppressed(comp.lineno, "L008", ignore, noqa_map):
                    target_lines.add(comp.lineno)
    return target_lines


def fix_source(
    source: str,
    path: str = "<string>",
    config: LinterConfig | None = None,
) -> Tuple[str, int]:
    ignore = {c.upper() for c in (config.ignore if config is not None else set())}
    tree = ast.parse(source, filename=path)
    noqa_map = _extract_noqa_map(source)
    lines = source.splitlines(keepends=True)

    unused = _find_unused_imports(tree)
    import_edits = _collect_import_edits(tree, lines, unused, ignore, noqa_map)
    none_lines = _collect_none_lines(tree, ignore, noqa_map)

    output: List[str] = []
    fix_count = 0
    idx = 0
    while idx < len(lines):
        line_no = idx + 1
        if line_no in import_edits:
            end_line, replacement = import_edits[line_no]
            if replacement is not None:
                output.append(replacement)
            fix_count += 1
            idx = end_line
            continue

        line = lines[idx]
        if line_no in none_lines:
            updated = _EQ_NONE_RE.sub("is None", line)
            updated = _NE_NONE_RE.sub("is not None", updated)
            if updated != line:
                fix_count += 1
                line = updated
        output.append(line)
        idx += 1

    return "".join(output), fix_count


def format_diff(original: str, fixed: str, path: str) -> str:
    diff_lines = difflib.unified_diff(
        original.splitlines(keepends=True),
        fixed.splitlines(keepends=True),
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
    )
    return "".join(diff_lines)


def fix_file(
    file_path: Path,
    config: LinterConfig | None = None,
    write: bool = False,
) -> Tuple[str, str, int]:
    original = file_path.read_text(encoding="utf-8")
    fixed, count = fix_source(original, path=str(file_path), config=config)
    if write and count > 0 and fixed != original:
        file_path.write_text(fixed, encoding="utf-8")
    return original, fixed, count
