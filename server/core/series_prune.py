"""Clean-up of series files that no longer hold any book.

New empties are prevented at the removal paths (series_registry.prune_if_empty); this module only
clears what accumulated before that rule existed.
"""
from __future__ import annotations

import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from core import series_registry as reg
from core.settings import BACKUP_DIR


@dataclass
class PrunePlan:
    delete: list[dict] = field(default_factory=list)  # derived series with no sources
    keep_user: list[dict] = field(default_factory=list)  # hand-made series with no sources (kept, reported)


def plan_prune() -> PrunePlan:
    plan = PrunePlan()
    for sid, entry in sorted(reg.all_series().items()):
        if reg._get_sources(entry):
            continue
        row = {"id": sid, "title": entry.get("title", ""), "author": entry.get("author", ""),
               "updated_at": entry.get("updated_at", "")}
        (plan.delete if reg.is_auto_series(sid) else plan.keep_user).append(row)
    return plan


def apply_prune(plan: PrunePlan, backup: Path | None = None) -> int:
    """Back up each series file, then delete it. Returns how many were deleted."""
    backup = backup or BACKUP_DIR / f"series_prune_{time.strftime('%Y%m%d_%H%M%S')}"
    backup.mkdir(parents=True, exist_ok=True)
    deleted = 0
    for row in plan.delete:
        path = reg._series_path(row["id"])
        if path.exists():
            shutil.copy2(path, backup / path.name)
        if reg.prune_if_empty(row["id"]):
            deleted += 1
    return deleted
