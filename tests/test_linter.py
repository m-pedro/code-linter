from pathlib import Path

from linter.cli import _collect_python_files
from linter.config import LinterConfig, load_config
from linter.rules import lint_source


def test_detects_mutable_default_and_bare_except():
    code = """
def bad(items=[]):
    try:
        return items
    except:
        return []
"""
    codes = [d.code for d in lint_source(code)]
    assert "L001" in codes
    assert "L002" in codes


def test_detects_unused_import_and_local_var():
    code = """
import os
import math

def compute(x):
    temp = x * 2
    return math.sqrt(x)
"""
    codes = [d.code for d in lint_source(code)]
    assert "L003" in codes
    assert "L004" in codes


def test_detects_long_function():
    body = "\n".join(f"    x += {i}" for i in range(10))
    code = f"def long_fn(x):\n{body}\n    return x\n"
    codes = [d.code for d in lint_source(code, max_func_lines=5)]
    assert "L005" in codes


def test_clean_code_passes():
    code = """
import math

def hyp(a, b):
    return math.hypot(a, b)
"""
    assert lint_source(code) == []


def test_noqa_blanket_and_specific_suppression():
    code = """
import os  # noqa: L003
import sys  # noqa

def f(items=[]):  # noqa: L001
    unused = 1  # noqa: L002
    return items
"""
    diags = lint_source(code)
    # L003 (os, sys) and L001 (items=[]) are suppressed; L004 (unused) is NOT suppressed by L002
    assert [d.code for d in diags] == ["L004"]


def test_config_ignore_suppresses_rule():
    code = """
import os

def f(items=[]):
    return items
"""
    cfg = LinterConfig(max_func_lines=40, ignore={"L001", "L003"})
    assert lint_source(code, config=cfg) == []


def test_load_config_from_pyproject(tmp_path: Path):
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(
        '[tool.code-linter]\n'
        'max-func-lines = 25\n'
        'ignore = ["l002", "L005"]\n'
        'exclude = [".venv", "generated"]\n',
        encoding="utf-8",
    )
    cfg = load_config(pyproject)
    assert cfg.max_func_lines == 25
    assert cfg.ignore == {"L002", "L005"}
    assert cfg.exclude == {".venv", "generated"}


def test_collect_python_files_respects_exclude(tmp_path: Path):
    keep = tmp_path / "src" / "app.py"
    skip = tmp_path / "generated" / "auto.py"
    keep.parent.mkdir(parents=True)
    skip.parent.mkdir(parents=True)
    keep.write_text("x = 1\n", encoding="utf-8")
    skip.write_text("x = 2\n", encoding="utf-8")

    found = _collect_python_files([str(tmp_path)], exclude={"generated"})
    assert found == [keep]


def test_detects_cyclomatic_complexity():
    code = """
def branchy(a, b, c):
    if a and b:
        return 1
    if c:
        return 2
    return 3
"""
    codes = [d.code for d in lint_source(code, max_complexity=3)]
    assert "L006" in codes


def test_detects_unreachable_code():
    code = """
def early(x):
    return x + 1
    y = x + 2
    return y
"""
    codes = [d.code for d in lint_source(code)]
    assert "L007" in codes


def test_detects_singleton_comparison():
    code = """
def check(x):
    if x == None:
        return False
    return x == True
"""
    codes = [d.code for d in lint_source(code)]
    assert codes.count("L008") == 2


def test_detects_duplicate_dict_keys():
    code = """
data = {"a": 1, "b": 2, "a": 3}
"""
    codes = [d.code for d in lint_source(code)]
    assert "L009" in codes


def test_detects_builtin_shadowing():
    code = """
def process(list):
    id = 42
    return (list, id)
"""
    codes = [d.code for d in lint_source(code)]
    assert codes.count("L010") == 2


def test_fix_removes_unused_imports_and_rewrites_none():
    from linter.fixer import fix_source, format_diff

    code = (
        "import os\n"
        "import sys, math\n"
        "from pathlib import Path, PurePath\n\n"
        "def check(x):\n"
        "    if x == None:\n"
        "        return math.sqrt(4)\n"
        "    if x != None:\n"
        "        return Path('.')\n"
        "    return None\n"
    )
    fixed, count = fix_source(code)
    assert count == 5
    assert "import os" not in fixed
    assert "import math\n" in fixed
    assert "from pathlib import Path\n" in fixed
    assert "if x is None:" in fixed
    assert "if x is not None:" in fixed

    diff_text = format_diff(code, fixed, "sample.py")
    assert "--- a/sample.py" in diff_text
    assert "-    if x == None:" in diff_text
    assert "+    if x is None:" in diff_text


def test_fix_respects_noqa_comments():
    from linter.fixer import fix_source

    code = (
        "import os  # noqa: L003\n\n"
        "def check(x):\n"
        "    return x == None  # noqa: L008\n"
    )
    fixed, count = fix_source(code)
    assert count == 0
    assert fixed == code


def test_cli_diff_does_not_modify_and_fix_updates_file(tmp_path: Path, capsys):
    from linter.cli import main

    target = tmp_path / "dirty.py"
    original = "import os\n\ndef f(x):\n    return x == None\n"
    target.write_text(original, encoding="utf-8")

    # --diff previews without modifying the file
    main([str(target), "--diff"])
    captured = capsys.readouterr().out
    assert "-import os" in captured
    assert "+    return x is None" in captured
    assert target.read_text(encoding="utf-8") == original

    # --fix modifies the file in place and leaves zero diagnostics
    exit_code = main([str(target), "--fix"])
    assert exit_code == 0
    assert target.read_text(encoding="utf-8") == "\ndef f(x):\n    return x is None\n"
