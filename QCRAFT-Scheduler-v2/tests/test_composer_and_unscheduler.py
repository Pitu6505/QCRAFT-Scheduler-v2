"""Tests for CircuitComposer and result unscheduling across IBM, AWS, and Azure."""

from qiskit import QuantumCircuit

from qcraft.config import Settings
from qcraft.core.composer import CircuitComposer
from qcraft.core.unscheduler import divide_results, proportional_allocation, stratified_sampling
from qcraft.providers.aws import AWSProviderAdapter
from qcraft.providers.azure import AzureProviderAdapter
from qcraft.providers.ibm import IBMProviderAdapter


def _build_deterministic_test_circuits() -> list[QuantumCircuit]:
    # Circuit 0 (1 qubit): deterministic |1>
    c0 = QuantumCircuit(1)
    c0.x(0)

    # Circuit 1 (2 qubits): Bell state -> |00> or |11>
    c1 = QuantumCircuit(2, 2)
    c1.h(0)
    c1.cx(0, 1)
    c1.measure([0, 1], [0, 1])

    # Circuit 2 (2 qubits): deterministic |10> (q1=1, q0=0 -> bitstring "10")
    c2 = QuantumCircuit(2)
    c2.x(1)

    return [c0, c1, c2]


def test_compose_and_unschedule_across_all_local_providers():
    settings = Settings(storage_backend="memory", ibm_machine="local", aws_machine="local", azure_machine="local")
    providers = [
        IBMProviderAdapter(settings),
        AWSProviderAdapter(settings),
        AzureProviderAdapter(settings),
    ]

    circuits = _build_deterministic_test_circuits()
    combined, qb = CircuitComposer.compose(circuits)
    assert qb == [1, 2, 2]
    assert combined.num_qubits == 5
    assert combined.num_clbits == 5

    shots = [400, 400, 400]
    users = ["u0", "u1", "u2"]
    names = ["c0", "c1", "c2"]

    for provider in providers:
        counts = provider.execute(combined, shots=400, machine="local")
        divided = divide_results(counts, shots, provider.bit_order, qb, users, names)

        c0_counts = divided[0][("u0", "c0")]
        c1_counts = divided[1][("u1", "c1")]
        c2_counts = divided[2][("u2", "c2")]

        assert c0_counts == {"1": 400}, f"{provider.name} failed c0: {c0_counts}"
        assert set(c1_counts.keys()).issubset({"00", "11"}), f"{provider.name} failed c1: {c1_counts}"
        assert sum(c1_counts.values()) == 400
        assert c2_counts == {"10": 400}, f"{provider.name} failed c2: {c2_counts}"


def test_resampling_returns_plain_python_ints():
    raw = {"00": 600, "11": 400}
    strat = stratified_sampling(1000, raw, 250)
    assert sum(strat.values()) == 250
    assert all(type(v) is int for v in strat.values())

    prop = proportional_allocation(1000, raw, 250)
    assert prop == {"00": 150, "11": 100}
    assert all(type(v) is int for v in prop.values())
