"""Resolve a workflow by name whether it is active or parked.

The paid, voting and social lanes are kept in ``_disabled_workflows`` so they
can be inspected and restored, but GitHub Actions only sees the five active
workflows in ``.github/workflows``. Selftests that verify the parked lanes must
look in both places instead of assuming every file is active.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent
ACTIVE = ROOT / ".github" / "workflows"
DISABLED = ROOT / "_disabled_workflows"


def path(name: str) -> Path:
    """Return the real location of ``name``, preferring the active directory."""
    for base in (ACTIVE, DISABLED):
        candidate = base / name
        if candidate.exists():
            return candidate
    # A missing file still gets a useful path in an assertion message.
    return ACTIVE / name


def source(name: str) -> str:
    """Read a workflow from wherever it is parked."""
    return path(name).read_text(encoding="utf-8")


def names() -> set[str]:
    """Every workflow preserved in the repository, active or parked."""
    out: set[str] = set()
    for base in (ACTIVE, DISABLED):
        if base.is_dir():
            out.update(p.name for p in base.glob("*.yml"))
    return out
