"""Azure Quantum provider adapter (qdk / azure-quantum[qiskit] + local simulator)."""

from __future__ import annotations

from threading import Lock
from typing import Any, Optional

from qiskit import QuantumCircuit, transpile
from qiskit_aer import AerSimulator

from ..config import Settings
from ..core.composer import CircuitComposer
from ..storage.pending_jobs import PendingJobsStore
from .base import BaseProvider


class AzureProviderAdapter(BaseProvider):
    """Execution adapter for Azure Quantum workspaces and local Qiskit simulation."""

    name = "azure"
    bit_order = "little"

    def __init__(
        self,
        settings: Settings,
        pending_store: Optional[PendingJobsStore] = None,
    ):
        self.settings = settings
        self.default_machine = settings.azure_machine
        self.max_qubits = settings.azure_max_qubits
        self.pending_store = pending_store

        self._provider: Any = None
        self._provider_lock = Lock()
        self._transpile_lock = Lock()

    def _get_provider(self) -> Any:
        with self._provider_lock:
            if self._provider is not None:
                return self._provider

            from azure.quantum.qiskit import AzureQuantumProvider

            if self.settings.azure_connection_string:
                self._provider = AzureQuantumProvider(connection_string=self.settings.azure_connection_string)
            elif self.settings.azure_resource_id:
                kwargs: dict[str, Any] = {"resource_id": self.settings.azure_resource_id}
                if self.settings.azure_location:
                    kwargs["location"] = self.settings.azure_location
                self._provider = AzureQuantumProvider(**kwargs)
            else:
                raise RuntimeError(
                    "Azure Quantum credentials are not configured. "
                    "Set AZURE_QUANTUM_CONNECTION_STRING or AZURE_QUANTUM_RESOURCE_ID (and AZURE_QUANTUM_LOCATION)."
                )
            return self._provider

    @staticmethod
    def _normalize_counts(raw_counts: dict[Any, Any], shots: int) -> dict[str, int]:
        if not raw_counts:
            return {}
        # Some Azure simulator backends return probabilities (floats summing to ~1.0)
        values = list(raw_counts.values())
        is_prob = any(isinstance(v, float) for v in values) and sum(float(v) for v in values) <= 1.05
        normalized: dict[str, int] = {}
        for key, val in raw_counts.items():
            clean_key = str(key).replace(" ", "")
            count = int(round(float(val) * shots)) if is_prob else int(val)
            if count > 0:
                normalized[clean_key] = normalized.get(clean_key, 0) + count
        return normalized

    def get_depth(self, circuit: QuantumCircuit, machine: Optional[str] = None) -> int:
        target = machine or self.default_machine
        if target == "local":
            return int(circuit.depth() or 0)
        try:
            provider = self._get_provider()
            backend = provider.get_backend(target)
            with self._transpile_lock:
                compiled = transpile(circuit, backend=backend)
            return int(compiled.depth() or 0)
        except Exception:
            return int(circuit.depth() or 0)

    def execute(
        self,
        circuit: QuantumCircuit,
        shots: int,
        machine: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> dict[str, int]:
        target = machine or self.default_machine
        measured = CircuitComposer.ensure_measured(circuit)

        if target == "local":
            simulator = AerSimulator()
            with self._transpile_lock:
                compiled = transpile(measured, backend=simulator)
            result = simulator.run(compiled, shots=int(shots)).result()
            return self._normalize_counts(result.get_counts(), int(shots))

        provider = self._get_provider()
        backend = provider.get_backend(target)

        try:
            with self._transpile_lock:
                to_run = transpile(measured, backend=backend)
        except Exception:
            to_run = measured

        job = backend.run(to_run, shots=int(shots))
        job_id = str(job.id())

        if self.pending_store and metadata:
            users = metadata.get("users", [])
            qubits = metadata.get("qubits", [])
            circuit_names = metadata.get("circuit_names", [])
            user_shots = metadata.get("shots", [int(shots)] * len(circuit_names))
            self.pending_store.add(job_id, [users, qubits, user_shots, self.name, circuit_names, target])

        try:
            result = job.result()
            return self._normalize_counts(result.get_counts(), int(shots))
        finally:
            if self.pending_store:
                self.pending_store.remove(job_id)

    def retrieve_result(self, job_id: str, machine: Optional[str] = None) -> dict[str, int]:
        provider = self._get_provider()
        target = machine or self.default_machine
        if target and target != "local":
            backend = provider.get_backend(target)
            if hasattr(backend, "retrieve_job"):
                job = backend.retrieve_job(job_id)
                result = job.result()
                return self._normalize_counts(result.get_counts(), shots=getattr(result, "shots", 1024))

        workspace = getattr(provider, "_workspace", None) or getattr(provider, "workspace", None)
        if workspace is not None and hasattr(workspace, "get_job"):
            azure_job = workspace.get_job(job_id)
            azure_job.wait_until_completed()
            raw = azure_job.get_results()
            if isinstance(raw, dict):
                return self._normalize_counts(raw, shots=1024)
        raise RuntimeError(f"Unable to retrieve Azure Quantum job '{job_id}' (specify target machine).")
