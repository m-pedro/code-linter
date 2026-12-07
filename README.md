# code-linter

[![CI](https://github.com/m-pedro/code-linter/actions/workflows/ci.yml/badge.svg)](https://github.com/m-pedro/code-linter/actions/workflows/ci.yml)

A lightweight, zero-dependency Python static code linter built on the Python standard library (`ast`, `tomllib`, `tokenize`, `difflib`). It scans Python files and directories for common bugs, code smells, and complexity issues, supports safe auto-fixing with diff previews, and returns standard CI exit codes (`0` clean, `1` issues found).

## Features

* **10 Built-in AST Rules (`L001`–`L010`):** Catches mutable defaults, bare `except:`, unused imports/variables, long functions, high cyclomatic complexity, unreachable code, singleton comparisons, duplicate dict keys, and built-in shadowing.
* **Auto-Fixing (`--fix` & `--diff`):** Automatically removes unused imports (`L003`) and rewrites `== None` / `!= None` to `is None` / `is not None` (`L008`), with unified diff previews before modifying files.
* **`pyproject.toml` Configuration:** Configure `max-func-lines`, `max-complexity`, `ignore`, and `exclude` under `[tool.code-linter]`.
* **Inline `# noqa` Suppression:** Supports blanket `# noqa` and targeted `# noqa: L001, L004` comments on any line (respected by both linting and `--fix`).
* **Zero Runtime Dependencies:** Uses only the Python 3.11+ standard library.

## Diagnostic Rules

| Code | Rule | Auto-Fix | Description |
| :--- | :--- | :---: | :--- |
| `L001` | Mutable default argument | — | Flags `[]`, `{}`, `set()`, `list()`, `dict()` used as function defaults |
| `L002` | Bare `except:` clause | — | Flags `except:` without a specific exception type |
| `L003` | Unused import | Yes | Flags imported modules or names never referenced |
| `L004` | Unused local variable | — | Flags local variables assigned inside a function but never read |
| `L005` | Function too long | — | Flags functions exceeding `max-func-lines` (default: `40`) |
| `L006` | Cyclomatic complexity | — | Flags functions exceeding `max-complexity` (default: `10`) |
| `L007` | Unreachable code | — | Flags statements after `return`, `raise`, `break`, or `continue` |
| `L008` | Singleton comparison | Yes (`None`) | Flags `== None`, `!= None`, `== True`, or `== False` |
| `L009` | Duplicate dictionary keys | — | Flags repeated constant keys in dict literals (`{"a": 1, "a": 2}`) |
| `L010` | Built-in shadowing | — | Flags variables or parameters shadowing built-ins (`list`, `dict`, `id`, etc.) |

## Installation

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
Usage
Bash
# Lint the current directory
code-linter .

# Lint specific files or folders
code-linter src/ tests/app.py

# Preview auto-fixes as a unified diff without modifying files
code-linter path/to/file.py --diff

# Apply auto-fixes in place (and optionally print the diff)
code-linter path/to/file.py --fix --diff

# Override thresholds or ignore specific rules via CLI
code-linter . --max-func-lines 50 --max-complexity 12 --ignore L005,L010

# Point to a custom pyproject.toml
code-linter . --config path/to/pyproject.toml
Configuration (pyproject.toml)
Ini, TOML
[tool.code-linter]
max-func-lines = 45
max-complexity = 10
ignore = []
exclude = [".venv", "venv", ".git", "__pycache__", "build", "dist"]
Inline Suppression (# noqa)
Python
import os  # noqa: L003
import sys  # noqa

def example(items=[]):  # noqa: L001
    return items == None  # noqa: L008
Running Tests
Bash
python -m pip install pytest
python -m pytest -v
Project Structure
Plaintext
code-linter/
├── .github/workflows/ci.yml   # GitHub Actions CI (pytest + self-lint on Python 3.11–3.13)
├── pyproject.toml             # Package metadata & [tool.code-linter] defaults
├── linter/
│   ├── __init__.py            # Public API exports
│   ├── config.py              # pyproject.toml loader (tomllib)
│   ├── rules.py               # AST visitor, L001–L010 rules & # noqa parser
│   ├── fixer.py               # Auto-fixer (L003, L008) & unified diff generator
│   └── cli.py                 # CLI argument parser & directory walker
└── tests/
    └── test_linter.py         # Unit tests for rules, fixer, config & suppression


