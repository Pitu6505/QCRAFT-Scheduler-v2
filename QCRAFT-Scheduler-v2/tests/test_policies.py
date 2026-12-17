"""Tests for all 5 scheduling policies and multi-provider PolicyManager execution."""

from qcraft.config import Settings
from qcraft.core.models import CircuitJob
from qcraft.policies.implementations import (
    DepthPolicy,
    ShotsDepthPolicy,
    ShotsOptimizedPolicy,
    ShotsPolicy,
    TimePolicy,
)
from qcraft.policies.manager import PolicyManager
from qcraft.providers.aws import AWSProviderAdapter
from qcraft.providers.azure import AzureProviderAdapter
from qcraft.providers.ibm import IBMProviderAdapter
from qcraft.providers.registry import ProviderRegistry
from qcraft.storage.repository import InMemoryResultRepository


QASM_BELL = """OPENQASM 3.0;
include "stdgates.inc";
qubit[2] q;
bit[2] c;
h q[0];
cx q[0], q[1];
c[0] = measure q[0];
c[1] = measure q[1];
"""

QASM_X = """OPENQASM 3.0;
include "stdgates.inc";
qubit[1] q;
bit[1] c;
x q[0];
c[0] = measure q[0];
"""


def _job(uid: str, qubits: int, shots: int, depth: int, provider: str = "ibm") -> CircuitJob:
    qasm = QASM_X if qubits == 1 else QASM_BELL
    return CircuitJob(
        user_id=uid,
        circuit_name=f"circ_{uid}",
        qasm3=qasm,
        num_qubits=qubits,
        shots=shots,
        depth=depth,
        provider=provider,
    )


def test_time_policy():
    queue = [_job("1", 3, 100, 5), _job("2", 2, 200, 8), _job("3", 4, 300, 2)]
    selected, shots = TimePolicy().select_batch(queue, max_qubits=5)
    assert [j.user_id for j in selected] == ["1", "2"]
    assert shots == [100, 200]
    assert [j.user_id for j in queue] == ["3"]


def test_shots_policy():
    queue = [_job("1", 2, 300, 5), _job("2", 2, 100, 5)]
    selected, shots = ShotsPolicy().select_batch(queue, max_qubits=5)
    assert [j.user_id for j in selected] == ["2", "1"]
    assert shots == [100, 100]
    assert len(queue) == 1
    assert queue[0].user_id == "1"
    assert queue[0].shots == 200


def test_depth_policy():
    queue = [_job("1", 2, 100, 10), _job("2", 2, 150, 25), _job("3", 2, 200, 11)]
    selected, shots = DepthPolicy().select_batch(queue, max_qubits=6)
    assert [j.user_id for j in selected] == ["1", "3"]
    assert shots == [100, 200]
    assert [j.user_id for j in queue] == ["2"]


def test_shots_depth_policy():
    queue = [_job("1", 2, 200, 10), _job("2", 2, 100, 10), _job("3", 2, 150, 30)]
    selected, shots = ShotsDepthPolicy().select_batch(queue, max_qubits=6)
    assert [j.user_id for j in selected] == ["2", "1"]
    assert shots == [100, 100]
    assert {(j.user_id, j.shots) for j in queue} == {("1", 100), ("3", 150)}


def test_shots_optimized_policy():
    queue = [_job("1", 1, 500, 3), _job("2", 1, 200, 3), _job("3", 1, 200, 3), _job("4", 1, 100, 3)]
    selected, shots = ShotsOptimizedPolicy().select_batch(queue, max_qubits=10)
    assert [j.user_id for j in selected] == ["2", "3", "1"]
    assert shots == [200, 200, 200]
    assert {(j.user_id, j.shots) for j in queue} == {("4", 100), ("1", 300)}


def test_policy_manager_executes_across_ibm_aws_azure():
    settings = Settings(storage_backend="memory", ibm_machine="local", aws_machine="local", azure_machine="local")
    reg = ProviderRegistry()
    reg.register(IBMProviderAdapter(settings))
    reg.register(AWSProviderAdapter(settings))
    reg.register(AzureProviderAdapter(settings))

    repo = InMemoryResultRepository()
    pm = PolicyManager(reg, repo, time_limit_seconds=600)

    try:
        for prov in ["ibm", "aws", "azure"]:
            uid = f"user_{prov}"
            repo.create_task(uid, f"circ_{uid}")
            pm.enqueue("time", _job(uid, qubits=1, shots=100, depth=2, provider=prov))

        pm.flush_all(sync=True)

        for prov in ["ibm", "aws", "azure"]:
            docs = repo.get_results(f"user_{prov}")
            assert docs[0]["value"] == {"1": 100}
    finally:
        pm.stop_all()
