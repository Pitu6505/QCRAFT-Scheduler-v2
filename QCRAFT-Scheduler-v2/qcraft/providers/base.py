"""Abstract base class for quantum execution providers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Literal, Optional

from qiskit import QuantumCircuit


class BaseProvider(ABC):
    """Unified interface for quantum execution backends (IBM, AWS, Azure, ...)."""

    name: str
    bit_order: Literal["little", "big"]
    default_machine: str
    max_qubits: int

    @abstractmethod
    def get_depth(self, circuit: QuantumCircuit, machine: Optional[str] = None) -> int:
        """Return circuit depth (transpiled for target machine when running in cloud mode)."""

    @abstractmethod
    def execute(
        self,
        circuit: QuantumCircuit,
        shots: int,
        machine: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> dict[str, int]:
        """Execute a composed circuit and return normalized bitstring counts."""

    @abstractmethod
    def retrieve_result(self, job_id: str, machine: Optional[str] = None) -> dict[str, int]:
        """Retrieve measurement counts for a previously submitted cloud job ID."""

    def info(self) -> dict[str, Any]:
        """Return metadata describing this provider."""
        return {
            "name": self.name,
            "bit_order": self.bit_order,
            "default_machine": self.default_machine,
            "max_qubits": self.max_qubits,
        }
