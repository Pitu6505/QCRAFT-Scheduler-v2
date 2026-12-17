"""Domain models for QCRAFT Scheduler."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class CircuitJob:
    """Represents a single queued quantum circuit execution request."""

    user_id: str
    circuit_name: str
    qasm3: str
    num_qubits: int
    shots: int
    depth: int
    provider: str
    machine: Optional[str] = None
    source_format: str = "openqasm3"
    raw_source: Optional[str] = None

    def with_shots(self, shots: int) -> "CircuitJob":
        """Return a copy of the job with an updated shot count."""
        return CircuitJob(
            user_id=self.user_id,
            circuit_name=self.circuit_name,
            qasm3=self.qasm3,
            num_qubits=self.num_qubits,
            shots=shots,
            depth=self.depth,
            provider=self.provider,
            machine=self.machine,
            source_format=self.source_format,
            raw_source=self.raw_source,
        )


@dataclass
class ComposedBatch:
    """Represents a composed multi-user circuit batch ready for execution."""

    provider: str
    machine: str
    jobs: list[CircuitJob] = field(default_factory=list)
    shots_per_job: list[int] = field(default_factory=list)
    qubits_per_job: list[int] = field(default_factory=list)
    combined_qasm3: str = ""
