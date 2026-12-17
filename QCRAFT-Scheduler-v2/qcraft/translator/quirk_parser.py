"""Parser and Qiskit converter for Quirk circuit URLs."""

from __future__ import annotations

import ast
import json
import math
from typing import Any
from urllib.parse import unquote, urlparse

from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister
from qiskit.circuit.library import HGate, SwapGate, XGate, YGate, ZGate


_SINGLE_GATE_MAP = {
    "H": lambda qc, q: qc.h(q),
    "X": lambda qc, q: qc.x(q),
    "Y": lambda qc, q: qc.y(q),
    "Z": lambda qc, q: qc.z(q),
    "X^½": lambda qc, q: qc.rx(math.pi / 2, q),
    "X^-½": lambda qc, q: qc.rx(-math.pi / 2, q),
    "X^¼": lambda qc, q: qc.rx(math.pi / 4, q),
    "X^-¼": lambda qc, q: qc.rx(-math.pi / 4, q),
    "Y^½": lambda qc, q: qc.ry(math.pi / 2, q),
    "Y^-½": lambda qc, q: qc.ry(-math.pi / 2, q),
    "Y^¼": lambda qc, q: qc.ry(math.pi / 4, q),
    "Y^-¼": lambda qc, q: qc.ry(-math.pi / 4, q),
    "Z^½": lambda qc, q: qc.s(q),
    "Z^-½": lambda qc, q: qc.sdg(q),
    "Z^¼": lambda qc, q: qc.t(q),
    "Z^-¼": lambda qc, q: qc.tdg(q),
}


def parse_quirk_url(url: str) -> dict[str, Any]:
    """Extract and parse the circuit payload from a Quirk URL or circuit JSON string."""
    raw = url.strip()
    if raw.startswith("{"):
        payload = raw
    elif "circuit=" in raw:
        parsed = urlparse(raw)
        fragment = parsed.fragment if parsed.fragment else raw
        if "circuit=" in fragment:
            payload = fragment.split("circuit=", 1)[1]
        else:
            payload = raw.split("circuit=", 1)[1]
    else:
        raise ValueError(f"Invalid Quirk URL (missing 'circuit=' fragment): {url}")

    decoded = unquote(payload)
    try:
        data = json.loads(decoded)
    except json.JSONDecodeError:
        data = ast.literal_eval(decoded)

    if not isinstance(data, dict) or "cols" not in data or not isinstance(data["cols"], list):
        raise ValueError("Invalid Quirk circuit structure: missing 'cols' list.")
    return data


def quirk_to_qiskit(quirk_data: dict[str, Any]) -> QuantumCircuit:
    """Convert a parsed Quirk circuit dictionary into a Qiskit QuantumCircuit."""
    cols = quirk_data.get("cols", [])
    num_qubits = max((len(col) for col in cols if isinstance(col, list)), default=0)
    if num_qubits == 0:
        raise ValueError("Quirk circuit contains 0 qubits.")

    qreg = QuantumRegister(num_qubits, "q")
    creg = ClassicalRegister(num_qubits, "c")
    qc = QuantumCircuit(qreg, creg)

    for col in cols:
        if not isinstance(col, list):
            continue

        pos_controls = [idx for idx, gate in enumerate(col) if gate == "•"]
        anti_controls = [idx for idx, gate in enumerate(col) if gate == "◦"]
        controls = pos_controls + anti_controls
        consumed: set[int] = set(controls)

        swap_indices = [idx for idx, gate in enumerate(col) if gate == "Swap"]

        if controls:
            for ac in anti_controls:
                qc.x(qreg[ac])

            if len(swap_indices) == 2:
                consumed.update(swap_indices)
                ctrl_qubits = [qreg[idx] for idx in controls]
                if len(controls) == 1:
                    qc.cswap(ctrl_qubits[0], qreg[swap_indices[0]], qreg[swap_indices[1]])
                else:
                    qc.append(
                        SwapGate().control(len(controls)),
                        ctrl_qubits + [qreg[swap_indices[0]], qreg[swap_indices[1]]],
                    )
            else:
                controlled_targets = {
                    "X": (lambda c, t: qc.cx(c, t), XGate),
                    "Y": (lambda c, t: qc.cy(c, t), YGate),
                    "Z": (lambda c, t: qc.cz(c, t), ZGate),
                    "H": (lambda c, t: qc.ch(c, t), HGate),
                }
                for idx, gate in enumerate(col):
                    if gate in controlled_targets:
                        consumed.add(idx)
                        single_fn, gate_cls = controlled_targets[gate]
                        ctrl_qubits = [qreg[c] for c in controls]
                        if len(controls) == 1:
                            single_fn(ctrl_qubits[0], qreg[idx])
                        else:
                            qc.append(gate_cls().control(len(controls)), ctrl_qubits + [qreg[idx]])

            for ac in anti_controls:
                qc.x(qreg[ac])

        elif len(swap_indices) == 2:
            consumed.update(swap_indices)
            qc.swap(qreg[swap_indices[0]], qreg[swap_indices[1]])

        for idx, gate in enumerate(col):
            if idx in consumed:
                continue
            if gate == "Measure":
                qc.measure(qreg[idx], creg[idx])
            elif isinstance(gate, str) and gate in _SINGLE_GATE_MAP:
                _SINGLE_GATE_MAP[gate](qc, qreg[idx])

    return qc


def quirk_url_to_qiskit(url: str) -> QuantumCircuit:
    """Parse a Quirk URL and convert it directly into a Qiskit QuantumCircuit."""
    return quirk_to_qiskit(parse_quirk_url(url))
