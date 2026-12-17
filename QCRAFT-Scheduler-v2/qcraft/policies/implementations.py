"""Scheduling policy implementations: time, shots, depth, shots_depth, shots_optimized."""

from __future__ import annotations

from collections import Counter

from ..core.models import CircuitJob
from .base import SchedulingPolicy


def _remove_by_identity(queue: list[CircuitJob], target: CircuitJob) -> None:
    for idx, item in enumerate(queue):
        if item is target:
            queue.pop(idx)
            return


def _decrement_or_remove(queue: list[CircuitJob], target: CircuitJob, delta_shots: int) -> None:
    for idx, item in enumerate(queue):
        if item is target:
            remaining = item.shots - delta_shots
            if remaining <= 0:
                queue.pop(idx)
            else:
                queue[idx] = item.with_shots(remaining)
            return


class TimePolicy(SchedulingPolicy):
    """Greedy FIFO packing up to max_qubits using each job's requested shots."""

    name = "time"

    def select_batch(
        self,
        queue: list[CircuitJob],
        max_qubits: int,
    ) -> tuple[list[CircuitJob], list[int]]:
        selected: list[CircuitJob] = []
        shots_per_job: list[int] = []
        used_qubits = 0

        for job in list(queue):
            if used_qubits + job.num_qubits <= max_qubits:
                selected.append(job)
                shots_per_job.append(job.shots)
                used_qubits += job.num_qubits
                _remove_by_identity(queue, job)

        return selected, shots_per_job


class ShotsPolicy(SchedulingPolicy):
    """Selects jobs sorted by ascending shots, executing the minimum shot count per round."""

    name = "shots"

    def select_batch(
        self,
        queue: list[CircuitJob],
        max_qubits: int,
    ) -> tuple[list[CircuitJob], list[int]]:
        if not queue:
            return [], []

        ordered = sorted(queue, key=lambda j: j.shots)
        min_shots = ordered[0].shots
        selected: list[CircuitJob] = []
        used_qubits = 0

        for job in ordered:
            if used_qubits + job.num_qubits <= max_qubits:
                selected.append(job)
                used_qubits += job.num_qubits
                _decrement_or_remove(queue, job, min_shots)

        return selected, [min_shots] * len(selected)


class DepthPolicy(SchedulingPolicy):
    """Groups circuits with similar depth (+-10% of the oldest queued circuit)."""

    name = "depth"

    def select_batch(
        self,
        queue: list[CircuitJob],
        max_qubits: int,
    ) -> tuple[list[CircuitJob], list[int]]:
        if not queue:
            return [], []

        ref_depth = queue[0].depth
        ordered = [queue[0]] + sorted(queue[1:], key=lambda j: abs(j.depth - ref_depth))
        min_depth, max_depth = ref_depth * 0.9, ref_depth * 1.1

        selected: list[CircuitJob] = []
        shots_per_job: list[int] = []
        used_qubits = 0

        for job in ordered:
            if used_qubits + job.num_qubits <= max_qubits and min_depth <= job.depth <= max_depth:
                selected.append(job)
                shots_per_job.append(job.shots)
                used_qubits += job.num_qubits
                _remove_by_identity(queue, job)

        return selected, shots_per_job


class ShotsDepthPolicy(SchedulingPolicy):
    """Combines minimum-shot batching with +-10% depth similarity filtering."""

    name = "shots_depth"

    def select_batch(
        self,
        queue: list[CircuitJob],
        max_qubits: int,
    ) -> tuple[list[CircuitJob], list[int]]:
        if not queue:
            return [], []

        ordered = sorted(queue, key=lambda j: j.shots)
        min_shots = ordered[0].shots
        ref_depth = ordered[0].depth
        min_depth, max_depth = ref_depth * 0.9, ref_depth * 1.1

        selected: list[CircuitJob] = []
        used_qubits = 0

        for job in ordered:
            if used_qubits + job.num_qubits <= max_qubits and min_depth <= job.depth <= max_depth:
                selected.append(job)
                used_qubits += job.num_qubits
                _decrement_or_remove(queue, job, min_shots)

        return selected, [min_shots] * len(selected)


class ShotsOptimizedPolicy(SchedulingPolicy):
    """Batches jobs sharing at least the most frequent shot count (smallest on ties)."""

    name = "shots_optimized"

    def select_batch(
        self,
        queue: list[CircuitJob],
        max_qubits: int,
    ) -> tuple[list[CircuitJob], list[int]]:
        if not queue:
            return [], []

        counts = Counter(j.shots for j in queue)
        target_shots = min(counts.keys(), key=lambda s: (-counts[s], s))
        ordered = sorted(queue, key=lambda j: j.shots)

        selected: list[CircuitJob] = []
        used_qubits = 0

        for job in ordered:
            if used_qubits + job.num_qubits <= max_qubits and job.shots >= target_shots:
                selected.append(job)
                used_qubits += job.num_qubits
                _decrement_or_remove(queue, job, target_shots)

        return selected, [target_shots] * len(selected)


def default_policies() -> list[SchedulingPolicy]:
    """Instantiate the standard QCRAFT scheduling policies."""
    return [
        TimePolicy(),
        ShotsPolicy(),
        DepthPolicy(),
        ShotsDepthPolicy(),
        ShotsOptimizedPolicy(),
    ]
