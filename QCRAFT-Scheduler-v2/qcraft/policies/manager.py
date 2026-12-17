"""Thread-safe policy queue and timer manager across registered providers."""

from __future__ import annotations

from collections import defaultdict
from threading import Lock, Thread
from typing import Optional

from ..core.composer import CircuitComposer
from ..core.models import CircuitJob
from ..core.timer import ResettableTimer
from ..core.unscheduler import divide_results
from ..providers.registry import ProviderRegistry
from ..storage.repository import ResultRepository
from .base import SchedulingPolicy
from .implementations import default_policies


class PolicyManager:
    """Manages per-(policy, provider) queues, resettable timers, composition, and execution."""

    def __init__(
        self,
        registry: ProviderRegistry,
        repository: ResultRepository,
        time_limit_seconds: float = 900,
        policies: Optional[list[SchedulingPolicy]] = None,
    ):
        self.registry = registry
        self.repository = repository
        self.time_limit_seconds = time_limit_seconds

        policy_list = policies or default_policies()
        self.policies: dict[str, SchedulingPolicy] = {p.name: p for p in policy_list}

        self._queues: dict[str, dict[str, list[CircuitJob]]] = {}
        self._locks: dict[str, dict[str, Lock]] = {}
        self._timers: dict[str, dict[str, ResettableTimer]] = {}

        for policy_name in self.policies:
            self._queues[policy_name] = {}
            self._locks[policy_name] = {}
            self._timers[policy_name] = {}
            for provider_name in self.registry.names():
                self._init_slot(policy_name, provider_name)

    def _init_slot(self, policy_name: str, provider_name: str) -> None:
        self._queues[policy_name][provider_name] = []
        self._locks[policy_name][provider_name] = Lock()
        self._timers[policy_name][provider_name] = ResettableTimer(
            self.time_limit_seconds,
            lambda p=policy_name, prov=provider_name: self.flush(p, prov, sync=False),
        )

    def policy_names(self) -> list[str]:
        return list(self.policies.keys())

    def has_policy(self, policy_name: str) -> bool:
        return policy_name in self.policies

    def enqueue(self, policy_name: str, job: CircuitJob) -> None:
        """Add a circuit job to the queue for its policy and provider."""
        if policy_name not in self.policies:
            raise KeyError(f"Unknown scheduling policy: {policy_name}")

        provider_name = job.provider.lower()
        provider = self.registry.get(provider_name)
        if provider_name not in self._queues[policy_name]:
            self._init_slot(policy_name, provider_name)

        lock = self._locks[policy_name][provider_name]
        timer = self._timers[policy_name][provider_name]

        with lock:
            queue = self._queues[policy_name][provider_name]
            queue.append(job)
            total_qubits = sum(item.num_qubits for item in queue)

        if not timer.is_alive():
            timer.start()

        if total_qubits >= provider.max_qubits or abs(total_qubits - provider.max_qubits) <= 5:
            timer.execute_and_reset()

    def _execute_and_store(
        self,
        provider_name: str,
        target_machine: str,
        batch_jobs: list[CircuitJob],
        batch_shots: list[int],
    ) -> None:
        provider = self.registry.get(provider_name)
        combined, qubit_counts = CircuitComposer.compose_from_qasm3([j.qasm3 for j in batch_jobs])
        exec_shots = max(batch_shots)
        users = [j.user_id for j in batch_jobs]
        circuit_names = [j.circuit_name for j in batch_jobs]
        metadata = {
            "users": users,
            "qubits": qubit_counts,
            "circuit_names": circuit_names,
            "shots": batch_shots,
        }

        counts = provider.execute(
            combined,
            shots=exec_shots,
            machine=target_machine,
            metadata=metadata,
        )
        divided = divide_results(
            counts=counts,
            shots=batch_shots,
            bit_order=provider.bit_order,
            qb=qubit_counts,
            users=users,
            circuit_names=circuit_names,
        )
        for item in divided:
            for (user_id, circuit_name), user_counts in item.items():
                self.repository.add_counts(user_id, circuit_name, user_counts)

    def flush(self, policy_name: str, provider_name: str, sync: bool = False) -> None:
        """Select a batch from the queue and execute it (synchronously or in a worker thread)."""
        provider_key = provider_name.lower()
        if policy_name not in self.policies or provider_key not in self._queues[policy_name]:
            return

        provider = self.registry.get(provider_key)
        policy = self.policies[policy_name]
        lock = self._locks[policy_name][provider_key]
        timer = self._timers[policy_name][provider_key]

        with lock:
            queue = self._queues[policy_name][provider_key]
            if not queue:
                return
            selected, shots_per_job = policy.select_batch(queue, provider.max_qubits)

        if not selected:
            return

        timer.reset()

        # Group by target machine in case callers specified custom targets
        by_machine: dict[str, tuple[list[CircuitJob], list[int]]] = defaultdict(lambda: ([], []))
        for job, s in zip(selected, shots_per_job):
            machine = job.machine or provider.default_machine
            by_machine[machine][0].append(job)
            by_machine[machine][1].append(s)

        for target_machine, (batch_jobs, batch_shots) in by_machine.items():
            if sync:
                self._execute_and_store(provider_key, target_machine, batch_jobs, batch_shots)
            else:
                Thread(
                    target=self._execute_and_store,
                    args=(provider_key, target_machine, batch_jobs, batch_shots),
                    daemon=True,
                ).start()

    def flush_all(self, sync: bool = True) -> None:
        """Flush all non-empty queues across all policies and providers."""
        for policy_name in list(self.policies.keys()):
            for provider_name in list(self._queues[policy_name].keys()):
                while True:
                    with self._locks[policy_name][provider_name]:
                        has_items = len(self._queues[policy_name][provider_name]) > 0
                    if not has_items:
                        break
                    self.flush(policy_name, provider_name, sync=sync)

    def stop_all(self) -> None:
        """Stop all background timers."""
        for provider_map in self._timers.values():
            for timer in provider_map.values():
                timer.stop()
