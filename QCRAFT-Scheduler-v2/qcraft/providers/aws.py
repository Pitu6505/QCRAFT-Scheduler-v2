"""Amazon Braket (AWS) provider adapter."""

from __future__ import annotations

import time
from typing import Any, Optional

from qiskit import QuantumCircuit

from ..config import Settings
from ..storage.pending_jobs import PendingJobsStore
from ..translator.engine import TranslationEngine
from .base import BaseProvider


class AWSProviderAdapter(BaseProvider):
    """Execution adapter for Amazon Braket cloud devices and LocalSimulator."""

    name = "aws"
    bit_order = "big"

    def __init__(
        self,
        settings: Settings,
        pending_store: Optional[PendingJobsStore] = None,
        translator_engine: Optional[TranslationEngine] = None,
        poll_interval_seconds: float = 2.0,
        poll_timeout_seconds: float = 5 * 24 * 60 * 60,
    ):
        self.settings = settings
        self.default_machine = settings.aws_machine
        self.max_qubits = settings.aws_max_qubits
        self.pending_store = pending_store
        self.translator_engine = translator_engine or TranslationEngine()
        self.poll_interval_seconds = poll_interval_seconds
        self.poll_timeout_seconds = poll_timeout_seconds

    def get_depth(self, circuit: QuantumCircuit, machine: Optional[str] = None) -> int:
        braket_circ = self.translator_engine.to_braket_circuit(circuit)
        return int(braket_circ.depth)

    def _wait_for_task(self, task: Any) -> dict[str, int]:
        deadline = time.monotonic() + self.poll_timeout_seconds
        while time.monotonic() < deadline:
            status = task.state()
            if status == "COMPLETED":
                counts = task.result().measurement_counts
                return {str(k): int(v) for k, v in counts.items()}
            if status in {"FAILED", "CANCELLED"}:
                raise RuntimeError(f"AWS Braket task {getattr(task, 'id', '')} ended with status {status}.")
            time.sleep(self.poll_interval_seconds)
        raise TimeoutError(f"AWS Braket task {getattr(task, 'id', '')} timed out.")

    def execute(
        self,
        circuit: QuantumCircuit,
        shots: int,
        machine: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> dict[str, int]:
        target = machine or self.default_machine
        braket_circ = self.translator_engine.to_braket_circuit(circuit)

        if target == "local":
            from braket.devices import LocalSimulator

            device = LocalSimulator()
            result = device.run(braket_circ, shots=int(shots)).result()
            return {str(k): int(v) for k, v in result.measurement_counts.items()}

        from braket.aws import AwsDevice

        device = AwsDevice(target)
        s3_bucket = self.settings.aws_s3_bucket
        s3_prefix = self.settings.aws_s3_prefix or "qcraft/"
        if s3_bucket:
            task = device.run(braket_circ, (s3_bucket, s3_prefix), shots=int(shots))
        else:
            task = device.run(braket_circ, shots=int(shots))

        task_id = str(task.id)
        if self.pending_store and metadata:
            users = metadata.get("users", [])
            qubits = metadata.get("qubits", [])
            circuit_names = metadata.get("circuit_names", [])
            user_shots = metadata.get("shots", [int(shots)] * len(circuit_names))
            self.pending_store.add(task_id, [users, qubits, user_shots, self.name, circuit_names, target])

        try:
            return self._wait_for_task(task)
        finally:
            if self.pending_store:
                self.pending_store.remove(task_id)

    def retrieve_result(self, job_id: str, machine: Optional[str] = None) -> dict[str, int]:
        from braket.aws import AwsQuantumTask

        task = AwsQuantumTask(arn=job_id)
        return self._wait_for_task(task)
