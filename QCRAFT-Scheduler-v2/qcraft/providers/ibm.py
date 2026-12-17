"""IBM Quantum provider adapter (Qiskit 2.x + SamplerV2 + AerSimulator)."""

from __future__ import annotations

from threading import Condition, Lock
from typing import Any, Optional

from qiskit import QuantumCircuit, transpile
from qiskit_aer import AerSimulator

from ..config import Settings
from ..core.composer import CircuitComposer
from ..storage.pending_jobs import PendingJobsStore
from .base import BaseProvider


class IBMProviderAdapter(BaseProvider):
    """Execution adapter for IBM Quantum cloud and local AerSimulator."""

    name = "ibm"
    bit_order = "little"

    def __init__(
        self,
        settings: Settings,
        pending_store: Optional[PendingJobsStore] = None,
    ):
        self.settings = settings
        self.default_machine = settings.ibm_machine
        self.max_qubits = settings.ibm_max_qubits
        self.max_queued_jobs = settings.ibm_max_queued_jobs
        self.pending_store = pending_store

        self._service: Any = None
        self._service_lock = Lock()
        self._transpile_lock = Lock()
        self._queue_condition = Condition()
        self._queued_jobs = 0

    def _get_service(self) -> Any:
        with self._service_lock:
            if self._service is None:
                from qiskit_ibm_runtime import QiskitRuntimeService

                self._service = QiskitRuntimeService()
            return self._service

    def _resolve_backend(self, service: Any, machine: str, min_qubits: int = 1) -> Any:
        if machine == "least_busy":
            return service.least_busy(min_num_qubits=min_qubits, operational=True, simulator=False)
        return service.backend(machine)

    @staticmethod
    def _extract_sampler_counts(pub_result: Any) -> dict[str, int]:
        data = pub_result.data
        if hasattr(pub_result, "join_data"):
            counts = pub_result.join_data().get_counts()
            return {str(k).replace(" ", ""): int(v) for k, v in counts.items()}
        for attr in ("creg_c", "c", "meas"):
            if hasattr(data, attr):
                counts = getattr(data, attr).get_counts()
                return {str(k).replace(" ", ""): int(v) for k, v in counts.items()}
        # Fallback: inspect first DataBin field supporting get_counts
        for field_name in dir(data):
            if field_name.startswith("_"):
                continue
            field_val = getattr(data, field_name)
            if hasattr(field_val, "get_counts"):
                counts = field_val.get_counts()
                return {str(k).replace(" ", ""): int(v) for k, v in counts.items()}
        raise RuntimeError("Unable to extract counts from IBM SamplerV2 result.")

    def get_depth(self, circuit: QuantumCircuit, machine: Optional[str] = None) -> int:
        target = machine or self.default_machine
        if target == "local":
            return int(circuit.depth() or 0)
        service = self._get_service()
        backend = self._resolve_backend(service, target, min_qubits=max(1, circuit.num_qubits))
        with self._transpile_lock:
            transpiled = transpile(circuit, backend=backend)
        return int(transpiled.depth() or 0)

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
            raw_counts = result.get_counts()
            return {str(k).replace(" ", ""): int(v) for k, v in raw_counts.items()}

        from qiskit_ibm_runtime import SamplerV2 as Sampler

        service = self._get_service()
        backend = self._resolve_backend(service, target, min_qubits=max(1, measured.num_qubits))
        sampler = Sampler(mode=backend)

        with self._transpile_lock:
            qc_basis = transpile(measured, backend=backend)

        with self._queue_condition:
            while self._queued_jobs >= self.max_queued_jobs:
                self._queue_condition.wait()
            self._queued_jobs += 1
            job = sampler.run([qc_basis], shots=int(shots))

        job_id = str(job.job_id())
        if self.pending_store and metadata:
            users = metadata.get("users", [])
            qubits = metadata.get("qubits", [])
            circuit_names = metadata.get("circuit_names", [])
            user_shots = metadata.get("shots", [int(shots)] * len(circuit_names))
            self.pending_store.add(job_id, [users, qubits, user_shots, self.name, circuit_names, target])

        try:
            result = job.result()
            return self._extract_sampler_counts(result[0])
        finally:
            with self._queue_condition:
                self._queued_jobs = max(0, self._queued_jobs - 1)
                self._queue_condition.notify_all()
            if self.pending_store:
                self.pending_store.remove(job_id)

    def retrieve_result(self, job_id: str, machine: Optional[str] = None) -> dict[str, int]:
        service = self._get_service()
        job = service.job(job_id)
        result = job.result()
        return self._extract_sampler_counts(result[0])
