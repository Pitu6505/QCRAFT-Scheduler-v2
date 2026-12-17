"""Result persistence repositories (MongoDB and thread-safe in-memory)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from threading import Lock
from typing import Any


class ResultRepository(ABC):
    """Abstract storage interface for circuit tasks and measurement counts."""

    @abstractmethod
    def create_task(self, task_id: str, circuit: str) -> None:
        """Register a newly submitted task."""

    @abstractmethod
    def add_counts(self, task_id: str, circuit_name: str, counts: dict[str, int]) -> None:
        """Increment stored measurement counts for a task and circuit."""

    @abstractmethod
    def get_results(self, task_id: str) -> list[dict[str, Any]]:
        """Retrieve all stored result documents for a task ID."""


class MongoResultRepository(ResultRepository):
    """MongoDB-backed result repository preserving the legacy document schema."""

    def __init__(self, mongo_uri: str, db_name: str, collection_name: str):
        from pymongo import MongoClient

        self._client = MongoClient(mongo_uri)
        self._db = self._client[db_name]
        self._collection = self._db[collection_name]
        self._lock = Lock()

    def create_task(self, task_id: str, circuit: str) -> None:
        with self._lock:
            self._collection.insert_one({"_id": str(task_id), "circuit": circuit})

    def add_counts(self, task_id: str, circuit_name: str, counts: dict[str, int]) -> None:
        if not counts:
            return
        update = {"$inc": {f"value.{k}": int(v) for k, v in counts.items()}}
        with self._lock:
            self._collection.update_one(
                {"_id": str(task_id), "circuit": circuit_name},
                update,
                upsert=True,
            )

    def get_results(self, task_id: str) -> list[dict[str, Any]]:
        cursor = self._collection.find({"_id": str(task_id)}, {"_id": 0})
        return list(cursor)


class InMemoryResultRepository(ResultRepository):
    """Thread-safe in-memory repository for testing and standalone execution without MongoDB."""

    def __init__(self):
        self._docs: dict[tuple[str, str], dict[str, Any]] = {}
        self._lock = Lock()

    def create_task(self, task_id: str, circuit: str) -> None:
        with self._lock:
            key = (str(task_id), circuit)
            if key not in self._docs:
                self._docs[key] = {"circuit": circuit}

    def add_counts(self, task_id: str, circuit_name: str, counts: dict[str, int]) -> None:
        with self._lock:
            key = (str(task_id), circuit_name)
            doc = self._docs.setdefault(key, {"circuit": circuit_name})
            values = doc.setdefault("value", {})
            for bitstring, count in counts.items():
                values[bitstring] = int(values.get(bitstring, 0)) + int(count)

    def get_results(self, task_id: str) -> list[dict[str, Any]]:
        prefix = str(task_id)
        with self._lock:
            return [
                {
                    "circuit": doc["circuit"],
                    **({"value": dict(doc["value"])} if "value" in doc else {}),
                }
                for (tid, _), doc in self._docs.items()
                if tid == prefix
            ]
