"""Unified quantum circuit translation engine backed by qBraid and OpenQASM 3."""

from __future__ import annotations

import math
from typing import Any

from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister, transpile as qiskit_transpile
import qiskit.qasm2 as qasm2
import qiskit.qasm3 as qasm3

from .code_loader import (
    detect_format,
    load_braket_code,
    load_cirq_code,
    load_pennylane_code,
    load_qiskit_code,
    load_qsharp_code,
)
from .quirk_parser import quirk_url_to_qiskit


_FORMAT_ALIASES: dict[str, str] = {
    "quirk": "quirk",
    "qiskit": "qiskit",
    "ibm": "qiskit",
    "braket": "braket",
    "aws": "braket",
    "openqasm2": "openqasm2",
    "qasm2": "openqasm2",
    "qasm": "openqasm2",
    "openqasm3": "openqasm3",
    "qasm3": "openqasm3",
    "cirq": "cirq",
    "pennylane": "pennylane",
    "qml": "pennylane",
    "qsharp": "qsharp",
    "q#": "qsharp",
    "azure": "qsharp",
    "qir": "qir",
}

_BRAKET_BASIS = ["h", "x", "y", "z", "s", "sdg", "t", "tdg", "rx", "ry", "rz", "cx", "cy", "cz", "swap", "ccx"]
_QSHARP_BASIS = ["h", "x", "y", "z", "s", "sdg", "t", "tdg", "rx", "ry", "rz", "cx", "cy", "cz", "swap", "ccx"]
_QIR_BASIS = ["h", "x", "y", "z", "s", "t", "rx", "ry", "rz", "cx", "cz"]


def normalize_format(fmt: str) -> str:
    """Normalize format aliases to canonical translator format names."""
    key = fmt.strip().lower()
    if key in _FORMAT_ALIASES:
        return _FORMAT_ALIASES[key]
    raise ValueError(f"Unsupported quantum circuit format: {fmt}")


def _strip_barriers_and_measurements(circuit: QuantumCircuit, strip_measure: bool = False) -> QuantumCircuit:
    """Return a copy of circuit without barriers (and optionally without measurements)."""
    cleaned = QuantumCircuit(*circuit.qregs, *circuit.cregs)
    for inst in circuit.data:
        name = inst.operation.name
        if name == "barrier":
            continue
        if strip_measure and name == "measure":
            continue
        cleaned.append(inst.operation, inst.qubits, inst.clbits)
    return cleaned


class TranslationEngine:
    """Translates quantum circuits between Quirk, Qiskit, Braket, OpenQASM 2/3, Cirq, PennyLane, Q#, and QIR."""

    SUPPORTED_SOURCES = ("quirk", "qiskit", "braket", "openqasm2", "openqasm3", "cirq", "pennylane", "qsharp")
    SUPPORTED_TARGETS = ("qiskit", "braket", "openqasm2", "openqasm3", "cirq", "pennylane", "qsharp", "qir")

    def to_qiskit(self, source: str | Any, source_format: str = "auto") -> QuantumCircuit:
        """Convert any supported circuit representation into a Qiskit QuantumCircuit."""
        if isinstance(source, QuantumCircuit):
            return source.copy()

        fmt = detect_format(source) if source_format == "auto" and isinstance(source, str) else normalize_format(source_format)

        if fmt == "quirk":
            return quirk_url_to_qiskit(source)
        if fmt == "qiskit":
            return load_qiskit_code(source)
        if fmt == "openqasm3":
            try:
                return qasm3.loads(source)
            except Exception:
                import qbraid

                return qbraid.transpile(source, "qiskit")
        if fmt == "openqasm2":
            try:
                return qasm2.loads(source, custom_instructions=qasm2.LEGACY_CUSTOM_INSTRUCTIONS)
            except Exception:
                import qbraid

                return qbraid.transpile(source, "qiskit")
        if fmt == "braket":
            import qbraid

            braket_circ = load_braket_code(source) if isinstance(source, str) else source
            return qbraid.transpile(braket_circ, "qiskit")
        if fmt == "cirq":
            import qbraid

            cirq_circ = load_cirq_code(source) if isinstance(source, str) else source
            return qbraid.transpile(cirq_circ, "qiskit")
        if fmt == "pennylane":
            import pennylane as qml
            import qbraid

            tape = load_pennylane_code(source) if isinstance(source, str) else source
            try:
                return qbraid.transpile(tape, "qiskit")
            except Exception:
                qasm2_str = qml.to_openqasm(tape)
                return qasm2.loads(qasm2_str, custom_instructions=qasm2.LEGACY_CUSTOM_INSTRUCTIONS)
        if fmt == "qsharp":
            return load_qsharp_code(source)
        if fmt == "qir":
            import qbraid

            return qbraid.transpile(source, "qiskit")

        raise ValueError(f"Unsupported source format: {fmt}")

    def to_qasm3(self, source: str | Any, source_format: str = "auto") -> str:
        """Convert any supported circuit into an OpenQASM 3 string."""
        qc = self.to_qiskit(source, source_format=source_format)
        try:
            return qasm3.dumps(qc)
        except Exception:
            decomposed = qiskit_transpile(qc, basis_gates=_BRAKET_BASIS, optimization_level=0)
            return qasm3.dumps(decomposed)

    def to_qasm2(self, circuit: QuantumCircuit) -> str:
        """Convert a Qiskit QuantumCircuit into an OpenQASM 2 string."""
        try:
            return qasm2.dumps(circuit)
        except Exception:
            decomposed = qiskit_transpile(circuit, basis_gates=_BRAKET_BASIS, optimization_level=0)
            return qasm2.dumps(decomposed)

    def to_braket_circuit(self, circuit: QuantumCircuit) -> Any:
        """Convert a Qiskit QuantumCircuit into an Amazon Braket Circuit using qBraid."""
        import qbraid

        cleaned = _strip_barriers_and_measurements(circuit, strip_measure=False)
        try:
            return qbraid.transpile(cleaned, "braket")
        except Exception:
            no_meas = _strip_barriers_and_measurements(circuit, strip_measure=True)
            decomposed = qiskit_transpile(no_meas, basis_gates=_BRAKET_BASIS, optimization_level=0)
            return qbraid.transpile(decomposed, "braket")

    def to_cirq_circuit(self, circuit: QuantumCircuit) -> Any:
        """Convert a Qiskit QuantumCircuit into a Cirq Circuit using qBraid."""
        import qbraid

        cleaned = _strip_barriers_and_measurements(circuit, strip_measure=False)
        try:
            return qbraid.transpile(cleaned, "cirq")
        except Exception:
            decomposed = qiskit_transpile(cleaned, basis_gates=_BRAKET_BASIS, optimization_level=0)
            return qbraid.transpile(decomposed, "cirq")

    def to_pennylane_tape(self, circuit: QuantumCircuit) -> Any:
        """Convert a Qiskit QuantumCircuit into a PennyLane QuantumTape (via qBraid with native fallback)."""
        import pennylane as qml
        import qbraid

        no_meas = _strip_barriers_and_measurements(circuit, strip_measure=True)
        try:
            return qbraid.transpile(no_meas, "pennylane")
        except Exception:
            decomposed = qiskit_transpile(
                no_meas,
                basis_gates=["h", "x", "y", "z", "s", "t", "rx", "ry", "rz", "p", "cx", "cy", "cz", "cp", "swap", "ccx", "cswap"],
                optimization_level=0,
            )
            q_idx = {q: idx for idx, q in enumerate(decomposed.qubits)}
            with qml.queuing.AnnotatedQueue() as q:
                for inst in decomposed.data:
                    name = inst.operation.name
                    wires = [q_idx[qb] for qb in inst.qubits]
                    params = [float(p) for p in inst.operation.params]
                    if name == "h":
                        qml.Hadamard(wires=wires[0])
                    elif name == "x":
                        qml.PauliX(wires=wires[0])
                    elif name == "y":
                        qml.PauliY(wires=wires[0])
                    elif name == "z":
                        qml.PauliZ(wires=wires[0])
                    elif name == "s":
                        qml.S(wires=wires[0])
                    elif name == "t":
                        qml.T(wires=wires[0])
                    elif name == "rx":
                        qml.RX(params[0], wires=wires[0])
                    elif name == "ry":
                        qml.RY(params[0], wires=wires[0])
                    elif name == "rz":
                        qml.RZ(params[0], wires=wires[0])
                    elif name == "p":
                        qml.PhaseShift(params[0], wires=wires[0])
                    elif name == "cx":
                        qml.CNOT(wires=wires)
                    elif name == "cy":
                        qml.CY(wires=wires)
                    elif name == "cz":
                        qml.CZ(wires=wires)
                    elif name == "cp":
                        qml.ControlledPhaseShift(params[0], wires=wires)
                    elif name == "swap":
                        qml.SWAP(wires=wires)
                    elif name == "ccx":
                        qml.Toffoli(wires=wires)
                    elif name == "cswap":
                        qml.CSWAP(wires=wires)
            return qml.tape.QuantumTape.from_queue(q)

    def to_qsharp_code(self, circuit: QuantumCircuit, offset: int = 0, include_wrapper: bool = True) -> str:
        """Convert a Qiskit QuantumCircuit into modern Q# source code."""
        decomposed = qiskit_transpile(circuit, basis_gates=_QSHARP_BASIS, optimization_level=0)
        q_idx = {q: idx + offset for idx, q in enumerate(decomposed.qubits)}
        body_lines: list[str] = []
        measured: list[int] = []

        for inst in decomposed.data:
            name = inst.operation.name
            qubits = [q_idx[q] for q in inst.qubits]
            params = [float(p) for p in inst.operation.params]

            if name == "barrier":
                continue
            if name == "measure":
                measured.append(qubits[0])
                continue
            if name in {"h", "x", "y", "z", "s", "t"}:
                body_lines.append(f"{name.upper()}(q[{qubits[0]}]);")
            elif name == "sdg":
                body_lines.append(f"Adjoint S(q[{qubits[0]}]);")
            elif name == "tdg":
                body_lines.append(f"Adjoint T(q[{qubits[0]}]);")
            elif name in {"rx", "ry", "rz"}:
                body_lines.append(f"R{name[1]}({params[0]:.10g}, q[{qubits[0]}]);")
            elif name == "cx":
                body_lines.append(f"CNOT(q[{qubits[0]}], q[{qubits[1]}]);")
            elif name == "cy":
                body_lines.append(f"CY(q[{qubits[0]}], q[{qubits[1]}]);")
            elif name == "cz":
                body_lines.append(f"CZ(q[{qubits[0]}], q[{qubits[1]}]);")
            elif name == "swap":
                body_lines.append(f"SWAP(q[{qubits[0]}], q[{qubits[1]}]);")
            elif name == "ccx":
                body_lines.append(f"CCNOT(q[{qubits[0]}], q[{qubits[1]}], q[{qubits[2]}]);")

        if not include_wrapper:
            for m in measured:
                body_lines.append(f"let _r{m} = MResetZ(q[{m}]);")
            return "\n".join(body_lines)

        lines = [
            "import Std.Intrinsic.*;",
            "import Std.Measurement.*;",
            "",
            "operation QuantumProgram() : Result[] {",
            f"    use q = Qubit[{decomposed.num_qubits}];",
        ]
        for line in body_lines:
            lines.append(f"    {line}")
        if measured:
            meas_expr = ", ".join(f"MResetZ(q[{m}])" for m in measured)
        else:
            meas_expr = ", ".join(f"MResetZ(q[{i}])" for i in range(decomposed.num_qubits))
        lines.append(f"    return [{meas_expr}];")
        lines.append("}")
        return "\n".join(lines)

    def to_qir(self, circuit: QuantumCircuit) -> str:
        """Convert a Qiskit QuantumCircuit into QIR LLVM IR."""
        try:
            from qbraid_qir.qiskit import qiskit_to_qir

            decomposed = qiskit_transpile(circuit, basis_gates=_QIR_BASIS, optimization_level=0)
            return str(qiskit_to_qir(decomposed))
        except Exception:
            pass

        # Built-in QIR Base Profile LLVM IR emitter fallback
        decomposed = qiskit_transpile(circuit, basis_gates=_QIR_BASIS, optimization_level=0)
        q_idx = {q: idx for idx, q in enumerate(decomposed.qubits)}
        c_idx = {c: idx for idx, c in enumerate(decomposed.clbits)}

        body: list[str] = []
        num_results = max(decomposed.num_clbits, decomposed.num_qubits)
        measured_pairs: list[tuple[int, int]] = []

        for inst in decomposed.data:
            name = inst.operation.name
            qubits = [q_idx[q] for q in inst.qubits]
            params = [float(p) for p in inst.operation.params]

            if name in {"h", "x", "y", "z", "s", "t"}:
                body.append(f"  call void @__quantum__qis__{name}__body(%Qubit* inttoptr (i64 {qubits[0]} to %Qubit*))")
            elif name in {"rx", "ry", "rz"}:
                body.append(
                    f"  call void @__quantum__qis__{name}__body(double {params[0]:.10g}, %Qubit* inttoptr (i64 {qubits[0]} to %Qubit*))"
                )
            elif name == "cx":
                body.append(
                    f"  call void @__quantum__qis__cnot__body(%Qubit* inttoptr (i64 {qubits[0]} to %Qubit*), %Qubit* inttoptr (i64 {qubits[1]} to %Qubit*))"
                )
            elif name == "cz":
                body.append(
                    f"  call void @__quantum__qis__cz__body(%Qubit* inttoptr (i64 {qubits[0]} to %Qubit*), %Qubit* inttoptr (i64 {qubits[1]} to %Qubit*))"
                )
            elif name == "measure":
                r_i = c_idx[inst.clbits[0]] if inst.clbits else qubits[0]
                measured_pairs.append((qubits[0], r_i))
                body.append(
                    f"  call void @__quantum__qis__mz__body(%Qubit* inttoptr (i64 {qubits[0]} to %Qubit*), %Result* inttoptr (i64 {r_i} to %Result*))"
                )

        lines = [
            "%Qubit = type opaque",
            "%Result = type opaque",
            "",
            "define void @main() #0 {",
            "entry:",
            *body,
        ]
        for _, r_i in measured_pairs:
            lines.append(
                f"  call void @__quantum__rt__result_record_output(%Result* inttoptr (i64 {r_i} to %Result*), i8* null)"
            )
        lines.extend(
            [
                "  ret void",
                "}",
                "",
                "declare void @__quantum__qis__h__body(%Qubit*)",
                "declare void @__quantum__qis__x__body(%Qubit*)",
                "declare void @__quantum__qis__y__body(%Qubit*)",
                "declare void @__quantum__qis__z__body(%Qubit*)",
                "declare void @__quantum__qis__s__body(%Qubit*)",
                "declare void @__quantum__qis__t__body(%Qubit*)",
                "declare void @__quantum__qis__rx__body(double, %Qubit*)",
                "declare void @__quantum__qis__ry__body(double, %Qubit*)",
                "declare void @__quantum__qis__rz__body(double, %Qubit*)",
                "declare void @__quantum__qis__cnot__body(%Qubit*, %Qubit*)",
                "declare void @__quantum__qis__cz__body(%Qubit*, %Qubit*)",
                "declare void @__quantum__qis__mz__body(%Qubit*, %Result*)",
                "declare void @__quantum__rt__result_record_output(%Result*, i8*)",
                "",
                f'attributes #0 = {{ "entry_point" "output_labeling_schema"="schema_id" "qir_profiles"="base_profile" "required_num_qubits"="{decomposed.num_qubits}" "required_num_results"="{num_results}" }}',
            ]
        )
        return "\n".join(lines)

    def _emit_qiskit_lines(self, circuit: QuantumCircuit, offset: int = 0, include_wrapper: bool = True) -> list[str]:
        """Emit clean Qiskit 2.x Python code lines for a circuit with optional qubit offset."""
        decomposed = qiskit_transpile(
            circuit,
            basis_gates=["h", "x", "y", "z", "s", "sdg", "t", "tdg", "rx", "ry", "rz", "cx", "cy", "cz", "swap", "ccx", "ch", "cswap", "p", "cp"],
            optimization_level=0,
        )
        q_idx = {q: idx + offset for idx, q in enumerate(decomposed.qubits)}
        c_idx = {c: idx + offset for idx, c in enumerate(decomposed.clbits)}

        lines: list[str] = []
        if include_wrapper:
            lines.extend(
                [
                    "import numpy as np",
                    "from math import pi",
                    "from qiskit import QuantumRegister, ClassicalRegister, QuantumCircuit",
                    f"qreg_q = QuantumRegister({decomposed.num_qubits}, 'q')",
                    f"creg_c = ClassicalRegister({max(decomposed.num_clbits, decomposed.num_qubits)}, 'c')",
                    "circuit = QuantumCircuit(qreg_q, creg_c)",
                ]
            )

        for inst in decomposed.data:
            name = inst.operation.name
            q_args = [f"qreg_q[{q_idx[q]}]" for q in inst.qubits]
            c_args = [f"creg_c[{c_idx[c]}]" for c in inst.clbits]
            params = [f"{float(p):.10g}" for p in inst.operation.params]
            if name == "barrier":
                continue
            if name == "measure":
                lines.append(f"circuit.measure({q_args[0]}, {c_args[0]})")
            else:
                all_args = ", ".join(params + q_args)
                lines.append(f"circuit.{name}({all_args})")

        if include_wrapper:
            lines.append("return circuit")
        return lines

    def _emit_braket_lines(self, circuit: QuantumCircuit, offset: int = 0, include_wrapper: bool = True) -> list[str]:
        """Emit Amazon Braket Python code lines for a circuit with optional qubit offset."""
        braket_circ = self.to_braket_circuit(circuit)
        lines: list[str] = []
        if include_wrapper:
            lines.extend(
                [
                    "import numpy as np",
                    "from math import pi",
                    "from braket.circuits import Circuit",
                    "circuit = Circuit()",
                ]
            )

        for instr in braket_circ.instructions:
            op = instr.operator
            op_name = op.name.lower()
            targets = [str(int(q) + offset) for q in instr.target]
            if op_name == "measure":
                continue
            if op_name == "phaseshift":
                op_name = "phaseshift"
            angle_attr = getattr(op, "angle", None)
            if angle_attr is not None:
                lines.append(f"circuit.{op_name}({', '.join(targets)}, {float(angle_attr):.10g})")
            elif hasattr(op, "angle_1") and hasattr(op, "angle_2") and hasattr(op, "angle_3"):
                lines.append(
                    f"circuit.{op_name}({', '.join(targets)}, {float(op.angle_1):.10g}, {float(op.angle_2):.10g}, {float(op.angle_3):.10g})"
                )
            else:
                lines.append(f"circuit.{op_name}({', '.join(targets)})")

        if include_wrapper:
            lines.append("return circuit")
        return lines

    def _emit_cirq_code(self, circuit: QuantumCircuit, offset: int = 0, include_wrapper: bool = True) -> str:
        """Emit Cirq Python source code from a Qiskit QuantumCircuit."""
        cirq_circ = self.to_cirq_circuit(circuit)
        lines: list[str] = []
        if include_wrapper:
            lines.extend(
                [
                    "import cirq",
                    "import numpy as np",
                    f"qubits = cirq.LineQubit.range({circuit.num_qubits})",
                    "circuit = cirq.Circuit()",
                ]
            )

        all_qubits = sorted(cirq_circ.all_qubits())
        q_map = {q: idx + offset for idx, q in enumerate(all_qubits)}
        for moment in cirq_circ:
            for op in moment.operations:
                q_args = ", ".join(f"qubits[{q_map[q]}]" for q in op.qubits)
                gate = op.gate
                gate_str = repr(gate)
                if gate_str.startswith("cirq."):
                    lines.append(f"circuit.append({gate_str}.on({q_args}))")
                else:
                    lines.append(f"circuit.append(cirq.{gate_str}.on({q_args}))")
        return "\n".join(lines)

    def _emit_pennylane_code(self, circuit: QuantumCircuit, offset: int = 0, include_wrapper: bool = True) -> str:
        """Emit PennyLane Python source code from a Qiskit QuantumCircuit."""
        tape = self.to_pennylane_tape(circuit)
        lines: list[str] = []
        if include_wrapper:
            lines.extend(
                [
                    "import pennylane as qml",
                    "import numpy as np",
                    f"dev = qml.device('default.qubit', wires={circuit.num_qubits})",
                    "",
                    "@qml.qnode(dev)",
                    "def circuit():",
                ]
            )
            indent = "    "
        else:
            indent = ""

        wire_map = {w: idx + offset for idx, w in enumerate(tape.wires)}
        for op in tape.operations:
            wires = [wire_map.get(w, int(w) + offset if isinstance(w, int) else w) for w in op.wires]
            params = [f"{float(p):.10g}" for p in op.data]
            wire_arg = f"wires={wires[0]}" if len(wires) == 1 else f"wires={wires}"
            args = ", ".join(params + [wire_arg])
            lines.append(f"{indent}qml.{op.name}({args})")

        if include_wrapper:
            lines.append(f"{indent}return qml.probs(wires=list(range({circuit.num_qubits})))")
        return "\n".join(lines)

    def emit_code(
        self,
        circuit: QuantumCircuit,
        target_format: str,
        offset: int = 0,
        include_wrapper: bool = True,
    ) -> str | list[str]:
        """Emit code in the target quantum format from a Qiskit QuantumCircuit."""
        fmt = normalize_format(target_format)
        if fmt == "qiskit":
            return self._emit_qiskit_lines(circuit, offset=offset, include_wrapper=include_wrapper)
        if fmt == "braket":
            return self._emit_braket_lines(circuit, offset=offset, include_wrapper=include_wrapper)
        if fmt == "openqasm3":
            return self.to_qasm3(circuit)
        if fmt == "openqasm2":
            return self.to_qasm2(circuit)
        if fmt == "cirq":
            return self._emit_cirq_code(circuit, offset=offset, include_wrapper=include_wrapper)
        if fmt == "pennylane":
            return self._emit_pennylane_code(circuit, offset=offset, include_wrapper=include_wrapper)
        if fmt == "qsharp":
            return self.to_qsharp_code(circuit, offset=offset, include_wrapper=include_wrapper)
        if fmt == "qir":
            return self.to_qir(circuit)
        raise ValueError(f"Unsupported target format: {target_format}")

    def translate(
        self,
        source: str,
        target_format: str,
        source_format: str = "auto",
        offset: int = 0,
        include_wrapper: bool = True,
    ) -> dict[str, Any]:
        """Translate source code or URL into the requested target format plus canonical OpenQASM 3."""
        detected = detect_format(source) if source_format == "auto" else normalize_format(source_format)
        target = normalize_format(target_format)
        qc = self.to_qiskit(source, source_format=detected)
        qasm3_code = self.to_qasm3(qc)
        emitted = self.emit_code(qc, target, offset=offset, include_wrapper=include_wrapper)
        code_str = "\n".join(emitted) if isinstance(emitted, list) else emitted

        return {
            "source_format": detected,
            "target_format": target,
            "code": code_str,
            "code_lines": emitted if isinstance(emitted, list) else code_str.splitlines(),
            "qasm3": qasm3_code,
            "num_qubits": qc.num_qubits,
            "depth": qc.depth(),
        }
