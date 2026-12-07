import argparse
from pathlib import Path
import sys
from typing import List, Set

from linter.config import LinterConfig, load_config
from linter.fixer import fix_file, format_diff
from linter.rules import Diagnostic, lint_file


def _is_excluded(path: Path, exclude: Set[str]) -> bool:
    return any(part in exclude for part in path.parts)


def _collect_python_files(targets: List[str], exclude: Set[str]) -> List[Path]:
    files: List[Path] = []
    for raw in targets:
        p = Path(raw)
        if p.is_file() and p.suffix == ".py":
            if not _is_excluded(p, exclude):
                files.append(p)
        elif p.is_dir():
            for candidate in sorted(p.rglob("*.py")):
                if not _is_excluded(candidate, exclude):
                    files.append(candidate)
    return files


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Lint Python files for common code smells.")
    parser.add_argument("paths", nargs="+", help="Python files or directories to lint.")
    parser.add_argument("--config", type=Path, default=None, help="Path to a pyproject.toml file.")
    parser.add_argument("--max-func-lines", type=int, default=None, help="Override max lines per function.")
    parser.add_argument("--max-complexity", type=int, default=None, help="Override max cyclomatic complexity.")
    parser.add_argument("--ignore", type=str, default=None, help="Comma-separated rule codes to ignore.")
    parser.add_argument("--fix", action="store_true", help="Auto-fix supported issues (L003, L008) in place.")
    parser.add_argument("--diff", action="store_true", help="Preview auto-fixes as a unified diff.")
    return parser


def _apply_fixes(files: List[Path], config: LinterConfig, write: bool, show_diff: bool) -> int:
    total_fixes = 0
    for file_path in files:
        original, fixed, count = fix_file(file_path, config=config, write=write)
        total_fixes += count
        if show_diff and fixed != original:
            print(format_diff(original, fixed, str(file_path)), end="")
    return total_fixes


def main(argv: List[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    config = load_config(args.config)
    if args.max_func_lines is not None:
        config.max_func_lines = args.max_func_lines
    if args.max_complexity is not None:
        config.max_complexity = args.max_complexity
    if args.ignore is not None:
        config.ignore |= {c.strip().upper() for c in args.ignore.split(",") if c.strip()}

    files = _collect_python_files(args.paths, config.exclude)
    if args.fix or args.diff:
        total_fixes = _apply_fixes(files, config, write=args.fix, show_diff=args.diff)
        if args.fix and total_fixes > 0:
            print(f"Fixed {total_fixes} issue(s).")

    all_diags: List[Diagnostic] = []
    for file_path in files:
        all_diags.extend(lint_file(file_path, config=config))

    for diag in all_diags:
        print(diag.format())

    if not all_diags:
        print("OK: No issues found.")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
