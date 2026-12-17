"""Tests for Quirk URL parsing and Qiskit circuit generation."""

from qiskit import transpile
from qiskit_aer import AerSimulator

from qcraft.translator.quirk_parser import parse_quirk_url, quirk_url_to_qiskit


def test_parse_quirk_bell_state_and_simulate():
    url = "https://algassert.com/quirk#circuit={'cols':[['H'],['•','X'],['Measure','Measure']]}"
    parsed = parse_quirk_url(url)
    assert len(parsed["cols"]) == 3

    qc = quirk_url_to_qiskit(url)
    assert qc.num_qubits == 2
    assert qc.num_clbits == 2

    sim = AerSimulator()
    counts = sim.run(transpile(qc, sim), shots=400).result().get_counts()
    assert set(counts.keys()).issubset({"00", "11"})
    assert counts.get("00", 0) > 100
    assert counts.get("11", 0) > 100


def test_quirk_swap_and_rotations():
    url = (
        "https://algassert.com/quirk#circuit={'cols':["
        "['X',1],"
        "['Swap','Swap'],"
        "['X^½','X^-½'],"
        "['Measure','Measure']"
        "]}"
    )
    qc = quirk_url_to_qiskit(url)
    ops = qc.count_ops()
    assert ops.get("swap", 0) == 1
    assert ops.get("rx", 0) == 2
    assert ops.get("measure", 0) == 2


def test_quirk_multi_controlled_gates_and_anticontrol():
    url = (
        "https://algassert.com/quirk#circuit={'cols':["
        "['X','X',1],"
        "['•','•','X'],"
        "['◦','•','Z'],"
        "['•','◦','Y'],"
        "['Measure','Measure','Measure']"
        "]}"
    )
    qc = quirk_url_to_qiskit(url)
    assert qc.num_qubits == 3

    sim = AerSimulator()
    counts = sim.run(transpile(qc, sim), shots=200).result().get_counts()
    # q0=1, q1=1 -> Toffoli flips q2 to 1 -> bitstring "111"
    assert counts == {"111": 200}
