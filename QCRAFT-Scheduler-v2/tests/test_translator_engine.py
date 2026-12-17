"""Tests for the unified TranslationEngine and multi-language code loaders."""

from pathlib import Path

import pytest

from qcraft.translator.engine import TranslationEngine


REPO_ROOT = Path(__file__).resolve().parents[2]
CIRCUITS_DIR = REPO_ROOT / "circuits-code"


@pytest.fixture
def engine():
    return TranslationEngine()


def test_cross_translate_from_quirk_to_all_targets(engine):
    quirk_url = "https://algassert.com/quirk#circuit={'cols':[['H'],['•','X'],['Measure','Measure']]}"

    for target in ["qiskit", "braket", "openqasm2", "openqasm3", "cirq", "pennylane", "qsharp", "qir"]:
        result = engine.translate(quirk_url, target_format=target)
        assert result["source_format"] == "quirk"
        assert result["num_qubits"] == 2
        assert result["code"].strip() != ""
        assert "OPENQASM 3" in result["qasm3"]


def test_roundtrip_openqasm3_and_openqasm2(engine):
    qasm3_src = """
OPENQASM 3.0;
include "stdgates.inc";
qubit[2] q;
bit[2] c;
h q[0];
cx q[0], q[1];
c[0] = measure q[0];
c[1] = measure q[1];
"""
    qasm2_res = engine.translate(qasm3_src, target_format="openqasm2")
    assert "OPENQASM 2.0" in qasm2_res["code"]

    back_to_qasm3 = engine.translate(qasm2_res["code"], target_format="openqasm3")
    assert "OPENQASM 3" in back_to_qasm3["code"]
    assert back_to_qasm3["num_qubits"] == 2


def test_translate_from_cirq_pennylane_braket_qsharp(engine):
    cirq_src = """
import cirq
q = cirq.LineQubit.range(2)
circuit = cirq.Circuit(cirq.H(q[0]), cirq.CNOT(q[0], q[1]))
"""
    res_cirq = engine.translate(cirq_src, target_format="qiskit")
    assert res_cirq["source_format"] == "cirq"
    assert res_cirq["num_qubits"] == 2

    pennylane_src = """
import pennylane as qml
dev = qml.device("default.qubit", wires=2)

@qml.qnode(dev)
def circuit():
    qml.Hadamard(wires=0)
    qml.CNOT(wires=[0, 1])
    return qml.probs(wires=[0, 1])
"""
    res_pl = engine.translate(pennylane_src, target_format="openqasm3")
    assert res_pl["source_format"] == "pennylane"
    assert res_pl["num_qubits"] == 2

    braket_src = """
from braket.circuits import Circuit
circuit = Circuit()
circuit.h(0)
circuit.cnot(0, 1)
"""
    res_braket = engine.translate(braket_src, target_format="qsharp")
    assert res_braket["source_format"] == "braket"
    assert "CNOT" in res_braket["code"]

    qsharp_src = """
import Std.Intrinsic.*;
import Std.Measurement.*;

operation Bell() : Result[] {
    use q = Qubit[2];
    H(q[0]);
    CNOT(q[0], q[1]);
    return [MResetZ(q[0]), MResetZ(q[1])];
}
"""
    res_qs = engine.translate(qsharp_src, target_format="qiskit")
    assert res_qs["source_format"] == "qsharp"
    assert res_qs["num_qubits"] == 2
    assert "circuit.h" in res_qs["code"]


def test_qir_generation(engine):
    qasm3_src = """
OPENQASM 3.0;
include "stdgates.inc";
qubit[2] q;
bit[2] c;
h q[0];
cx q[0], q[1];
c[0] = measure q[0];
c[1] = measure q[1];
"""
    res = engine.translate(qasm3_src, target_format="qir")
    assert "__quantum__qis__" in res["code"]
    assert "define void @" in res["code"]


@pytest.mark.parametrize(
    "filename,expected_qubits",
    [
        ("grover.py", 2),
        ("Deutsch-Jozsa.py", 4),
        ("teleportation.py", 3),
        ("qaoa.py", 2),
        ("shor.py", 4),
    ],
)
def test_load_legacy_circuits_from_repo(engine, filename, expected_qubits):
    path = CIRCUITS_DIR / filename
    if not path.exists():
        pytest.skip(f"Sample circuit not found: {path}")
    src = path.read_text(encoding="utf-8")
    res = engine.translate(src, target_format="openqasm3")
    assert res["source_format"] == "qiskit"
    assert res["num_qubits"] == expected_qubits
    assert "OPENQASM 3" in res["qasm3"]
