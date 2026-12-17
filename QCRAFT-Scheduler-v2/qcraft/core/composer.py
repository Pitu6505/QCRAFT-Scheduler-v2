"""Object-based quantum circuit composition using Qiskit and OpenQASM 3."""

from __future__ import annotations

from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister
import qiskit.qasm3 as qasm3


class CircuitComposer:
    """Composes multiple independent quantum circuits onto disjoint qubit/clbit slices."""

    @staticmethod
    def ensure_measured(circuit: QuantumCircuit) -> QuantumCircuit:
        """
        Return a circuit guaranteed to have num_clbits == num_qubits and measurements.

        If the input circuit has no measurement operations, all qubits are measured
        into a single classical register of size num_qubits.
        """
        n_qubits = circuit.num_qubits
        if n_qubits == 0:
            return circuit.copy()

        has_measure = "measure" in circuit.count_ops()
        if has_measure and circuit.num_clbits == n_qubits:
            return circuit.copy()

        # Rebuild onto a clean (n_qubits, n_qubits) register layout so slices match 1:1
        qreg = QuantumRegister(n_qubits, "q")
        creg = ClassicalRegister(n_qubits, "c")
        normalized = QuantumCircuit(qreg, creg)

        qubit_map = {q: qreg[idx] for idx, q in enumerate(circuit.qubits)}
        clbit_map = {
            c: creg[idx]
            for idx, c in enumerate(circuit.clbits)
            if idx < n_qubits
        }

        for inst in circuit.data:
            if inst.operation.name == "measure" and any(c not in clbit_map for c in inst.clbits):
                continue
            mapped_qubits = [qubit_map[q] for q in inst.qubits]
            mapped_clbits = [clbit_map[c] for c in inst.clbits]
            normalized.append(inst.operation, mapped_qubits, mapped_clbits)

        if not has_measure or "measure" not in normalized.count_ops():
            normalized.measure(qreg, creg)

        return normalized

    @classmethod
    def compose(cls, circuits: list[QuantumCircuit]) -> tuple[QuantumCircuit, list[int]]:
        """
        Compose multiple circuits side-by-side onto disjoint qubit and classical bit ranges.

        Returns:
            A tuple of (combined_circuit, list_of_qubit_counts).
        """
        if not circuits:
            raise ValueError("Cannot compose an empty list of circuits.")

        normalized = [cls.ensure_measured(circ) for circ in circuits]
        qubit_counts = [circ.num_qubits for circ in normalized]
        total_qubits = sum(qubit_counts)

        qreg = QuantumRegister(total_qubits, "q")
        creg = ClassicalRegister(total_qubits, "c")
        combined = QuantumCircuit(qreg, creg)

        offset = 0
        for circ in normalized:
            n_q = circ.num_qubits
            if n_q > 0:
                q_slice = list(range(offset, offset + n_q))
                c_slice = list(range(offset, offset + n_q))
                combined.compose(circ, qubits=q_slice, clbits=c_slice, inplace=True)
                offset += n_q

        return combined, qubit_counts

    @classmethod
    def compose_from_qasm3(cls, qasm3_list: list[str]) -> tuple[QuantumCircuit, list[int]]:
        """Load OpenQASM 3 strings into Qiskit circuits and compose them."""
        circuits = [qasm3.loads(src) for src in qasm3_list]
        return cls.compose(circuits)
