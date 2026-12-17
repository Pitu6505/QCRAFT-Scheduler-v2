"""Tests for ProviderRegistry and IBM, AWS, Azure provider adapters."""

import sys
import types
from unittest.mock import MagicMock

from qiskit import QuantumCircuit

from qcraft.config import Settings
from qcraft.providers.aws import AWSProviderAdapter
from qcraft.providers.azure import AzureProviderAdapter
from qcraft.providers.ibm import IBMProviderAdapter
from qcraft.providers.registry import ProviderRegistry
from qcraft.storage.pending_jobs import PendingJobsStore


def test_registry_and_lazy_init(tmp_path):
    settings = Settings(pending_jobs_file=str(tmp_path / "ids.txt"))
    pending = PendingJobsStore(settings.pending_jobs_file)

    # Instantiating all 3 adapters must not attempt any cloud network connection
    ibm = IBMProviderAdapter(settings, pending_store=pending)
    aws = AWSProviderAdapter(settings, pending_store=pending)
    azure = AzureProviderAdapter(settings, pending_store=pending)

    reg = ProviderRegistry()
    reg.register(ibm)
    reg.register(aws)
    reg.register(azure)

    assert reg.names() == ["ibm", "aws", "azure"]
    assert reg.get("IBM") is ibm
    assert reg.get("AWS") is aws
    assert reg.get("Azure") is azure


def test_ibm_cloud_execution_and_recovery_mocked(monkeypatch, tmp_path):
    settings = Settings(ibm_machine="ibm_brisbane", pending_jobs_file=str(tmp_path / "ids.txt"))
    pending = PendingJobsStore(settings.pending_jobs_file)
    adapter = IBMProviderAdapter(settings, pending_store=pending)

    mock_data_bin = MagicMock()
    mock_data_bin.get_counts.return_value = {"00": 50, "11": 50}
    mock_pub = MagicMock()
    mock_pub.join_data.return_value = mock_data_bin

    mock_job = MagicMock()
    mock_job.job_id.return_value = "ibm-job-123"
    mock_job.result.return_value = [mock_pub]

    mock_sampler = MagicMock()
    mock_sampler.run.return_value = mock_job

    mock_backend = MagicMock()
    mock_service = MagicMock()
    mock_service.backend.return_value = mock_backend
    mock_service.job.return_value = mock_job

    monkeypatch.setattr(adapter, "_get_service", lambda: mock_service)
    monkeypatch.setattr("qcraft.providers.ibm.transpile", lambda qc, backend=None: qc)

    fake_runtime_mod = types.ModuleType("qiskit_ibm_runtime")
    fake_runtime_mod.SamplerV2 = MagicMock(return_value=mock_sampler)
    monkeypatch.setitem(sys.modules, "qiskit_ibm_runtime", fake_runtime_mod)

    qc = QuantumCircuit(2, 2)
    qc.h(0)
    qc.cx(0, 1)
    qc.measure([0, 1], [0, 1])

    counts = adapter.execute(
        qc,
        shots=100,
        machine="ibm_brisbane",
        metadata={"users": ["u1"], "qubits": [2], "circuit_names": ["bell"], "shots": [100]},
    )
    assert counts == {"00": 50, "11": 50}
    assert pending.list_all() == []  # cleaned up after completion

    recovered = adapter.retrieve_result("ibm-job-123")
    assert recovered == {"00": 50, "11": 50}


def test_aws_cloud_execution_and_recovery_mocked(monkeypatch, tmp_path):
    settings = Settings(
        aws_machine="arn:aws:braket:::device/quantum-simulator/amazon/sv1",
        aws_s3_bucket="my-bucket",
        aws_s3_prefix="test/",
        pending_jobs_file=str(tmp_path / "ids.txt"),
    )
    pending = PendingJobsStore(settings.pending_jobs_file)
    adapter = AWSProviderAdapter(settings, pending_store=pending, poll_interval_seconds=0.01)

    mock_task = MagicMock()
    mock_task.id = "arn:aws:braket:us-east-1:123:quantum-task/abc"
    mock_task.state.return_value = "COMPLETED"
    mock_task.result.return_value.measurement_counts = {"00": 60, "11": 40}

    mock_device = MagicMock()
    mock_device.run.return_value = mock_task

    fake_braket_aws = types.ModuleType("braket.aws")
    fake_braket_aws.AwsDevice = MagicMock(return_value=mock_device)
    fake_braket_aws.AwsQuantumTask = MagicMock(return_value=mock_task)
    monkeypatch.setitem(sys.modules, "braket.aws", fake_braket_aws)

    qc = QuantumCircuit(2, 2)
    qc.h(0)
    qc.cx(0, 1)

    counts = adapter.execute(
        qc,
        shots=100,
        machine=settings.aws_machine,
        metadata={"users": ["u1"], "qubits": [2], "circuit_names": ["bell"], "shots": [100]},
    )
    assert counts == {"00": 60, "11": 40}
    assert pending.list_all() == []

    recovered = adapter.retrieve_result(mock_task.id)
    assert recovered == {"00": 60, "11": 40}


def test_azure_cloud_execution_and_probability_normalization(monkeypatch, tmp_path):
    settings = Settings(
        azure_machine="ionq.simulator",
        azure_resource_id="/subscriptions/sub/resourceGroups/rg/providers/Microsoft.Quantum/workspaces/ws",
        azure_location="eastus",
        pending_jobs_file=str(tmp_path / "ids.txt"),
    )
    pending = PendingJobsStore(settings.pending_jobs_file)
    adapter = AzureProviderAdapter(settings, pending_store=pending)

    mock_result = MagicMock()
    # IonQ simulator often returns probabilities summing to 1.0
    mock_result.get_counts.return_value = {"00": 0.5, "11": 0.5}
    mock_result.shots = 200

    mock_job = MagicMock()
    mock_job.id.return_value = "azure-job-456"
    mock_job.result.return_value = mock_result

    mock_backend = MagicMock()
    mock_backend.run.return_value = mock_job
    mock_backend.retrieve_job.return_value = mock_job

    mock_provider = MagicMock()
    mock_provider.get_backend.return_value = mock_backend

    monkeypatch.setattr(adapter, "_get_provider", lambda: mock_provider)

    qc = QuantumCircuit(2)
    qc.h(0)
    qc.cx(0, 1)

    counts = adapter.execute(
        qc,
        shots=200,
        machine="ionq.simulator",
        metadata={"users": ["u1"], "qubits": [2], "circuit_names": ["bell"], "shots": [200]},
    )
    assert counts == {"00": 100, "11": 100}
    assert pending.list_all() == []

    recovered = adapter.retrieve_result("azure-job-456", machine="ionq.simulator")
    assert recovered == {"00": 100, "11": 100}
