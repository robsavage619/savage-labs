"""STRIDE: manager Today dashboard logic (milestone 1, offline and fixture-only)."""

from __future__ import annotations

from .derive import derive_today
from .models import LocalOverrides, Records, TodayState
from .store import SyncBatch, apply_sync

__all__ = ["LocalOverrides", "Records", "SyncBatch", "TodayState", "apply_sync", "derive_today"]
