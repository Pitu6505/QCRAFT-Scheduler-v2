"""Thread-safe persistence for in-flight cloud quantum jobs (ids.txt)."""

from __future__ import annotations

import json
from pathlib import Path
from threading import Lock
from typing import Any


class PendingJobsStore:
    """Persists active cloud job IDs in JSON-lines format for crash recovery."""

    def __init__(self, file_path: str | Path):
        self.file_path = Path(file_path)
        self._lock = Lock()

    def add(self, job_id: str, payload: list[Any]) -> None:
        """Append a pending job record safely."""
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        record = json.dumps({str(job_id): payload})
        with self._lock:
            with self.file_path.open("a", encoding="utf-8") as fh:
                fh.write(record + "\n")

    def remove(self, job_id: str) -> None:
        """Remove a completed/recovered job record by ID."""
        target = str(job_id)
        with self._lock:
            if not self.file_path.exists():
                return
            lines = self.file_path.read_text(encoding="utf-8").splitlines()
            kept: list[str] = []
            for line in lines:
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    entry = json.loads(stripped)
                except json.JSONDecodeError:
                    continue
                if isinstance(entry, dict) and list(entry.keys())[0] != target:
                    kept.append(stripped)
            self.file_path.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")

    def list_all(self) -> list[tuple[str, list[Any]]]:
        """Return all persisted pending jobs as (job_id, payload) tuples."""
        with self._lock:
            if not self.file_path.exists():
                return []
            items: list[tuple[str, list[Any]]] = []
            for line in self.file_path.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    entry = json.loads(stripped)
                except json.JSONDecodeError:
                    continue
                if isinstance(entry, dict) and entry:
                    job_id = next(iter(entry.keys()))
                    items.append((str(job_id), entry[job_id]))
            return items
