"""Abstract base class for quantum circuit scheduling policies."""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..core.models import CircuitJob


class SchedulingPolicy(ABC):
    """Interface for batch-selection policies over a provider's waiting queue."""

    name: str

    @abstractmethod
    def select_batch(
        self,
        queue: list[CircuitJob],
        max_qubits: int,
    ) -> tuple[list[CircuitJob], list[int]]:
        """
        Select a batch of jobs to compose and execute, mutating `queue` in place.

        Returns:
            Tuple of (selected_jobs, target_shots_per_selected_job).
        """
