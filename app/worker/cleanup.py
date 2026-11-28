from __future__ import annotations

import logging
import shutil
from pathlib import Path

logger = logging.getLogger("tamil_studio.cleanup")


def calculate_dir_size_mb(path: Path) -> float:
    if not path.exists():
        return 0.0
    total_bytes = 0
    for item in path.rglob("*"):
        if item.is_file():
            try:
                total_bytes += item.stat().st_size
            except OSError:
                continue
    return round(total_bytes / (1024 * 1024), 2)


def delete_job_workspace(work_dir: Path) -> tuple[bool, float]:
    """Delete all generated source media, temp clips, and final videos to save server space."""
    if not work_dir.exists():
        return True, 0.0
    freed_mb = calculate_dir_size_mb(work_dir)
    try:
        shutil.rmtree(work_dir, ignore_errors=False)
        logger.info("Deleted job workspace %s (freed %.2f MB).", work_dir, freed_mb)
        return True, freed_mb
    except Exception as exc:
        logger.error("Cleanup error on %s: %s", work_dir, exc)
        shutil.rmtree(work_dir, ignore_errors=True)
        return not work_dir.exists(), freed_mb
