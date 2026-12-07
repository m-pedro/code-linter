from dataclasses import dataclass, field
from pathlib import Path
import tomllib
from typing import Iterable, Set


DEFAULT_EXCLUDES: Set[str] = {".venv", "venv", ".git", "__pycache__", "build", "dist"}


@dataclass
class LinterConfig:
    max_func_lines: int = 40
    max_complexity: int = 10
    ignore: Set[str] = field(default_factory=set)
    exclude: Set[str] = field(default_factory=lambda: set(DEFAULT_EXCLUDES))


def load_config(config_path: Path | None = None) -> LinterConfig:
    path = config_path or Path("pyproject.toml")
    if not path.is_file():
        return LinterConfig()

    with path.open("rb") as f:
        data = tomllib.load(f)

    section = data.get("tool", {}).get("code-linter", {})
    if not isinstance(section, dict):
        return LinterConfig()

    max_lines = int(section.get("max-func-lines", section.get("max_func_lines", 40)))
    max_comp = int(section.get("max-complexity", section.get("max_complexity", 10)))
    raw_ignore: Iterable[str] = section.get("ignore", [])
    raw_exclude: Iterable[str] = section.get("exclude", DEFAULT_EXCLUDES)

    return LinterConfig(
        max_func_lines=max_lines,
        max_complexity=max_comp,
        ignore={str(code).upper() for code in raw_ignore},
        exclude={str(item) for item in raw_exclude},
    )
