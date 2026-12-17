"""End-to-end API tests for Translator and Scheduler Flask apps."""

import json
from unittest.mock import MagicMock

import pytest

from qcraft.config import Settings
from qcraft.scheduler.api import create_scheduler_app
from qcraft.storage.repository import InMemoryResultRepository
from qcraft.translator.api import create_translator_app


@pytest.fixture
def translator_client():
    app = create_translator_app(Settings())
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


@pytest.fixture
def scheduler_setup(tmp_path):
    settings = Settings(
        storage_backend="memory",
        ibm_machine="local",
        aws_machine="local",
        azure_machine="local",
        pending_jobs_file=str(tmp_path / "ids.txt"),
    )
    repo = InMemoryResultRepository()
    app = create_scheduler_app(settings=settings, repository=repo, start_recovery=False)
    app.config["TESTING"] = True
    pm = app.config["POLICY_MANAGER"]
    try:
        with app.test_client() as client:
            yield client, pm
    finally:
        pm.stop_all()


def test_translator_legacy_and_new_endpoints(translator_client):
    quirk = "https://algassert.com/quirk#circuit={'cols':[['H'],['•','X'],['Measure','Measure']]}"

    resp_formats = translator_client.get("/formats")
    assert resp_formats.status_code == 200
    assert "qsharp" in resp_formats.get_json()["targets"]

    # Legacy IBM batch
    r_ibm = translator_client.post("/code/ibm", json={"0": quirk})
    assert r_ibm.status_code == 200
    code_ibm = "\n".join(r_ibm.get_json()["code"])
    assert "QuantumCircuit" in code_ibm
    assert "import numpy as np" in code_ibm

    # Legacy IBM individual with offset
    r_ibm_ind = translator_client.post("/code/ibm/individual", json={"url": quirk, "d": 3})
    assert r_ibm_ind.status_code == 200
    assert "qreg_q[3]" in "\n".join(r_ibm_ind.get_json()["code"])

    # Legacy AWS batch
    r_aws = translator_client.post("/code/aws", json={"0": quirk})
    assert r_aws.status_code == 200
    assert "from braket.circuits import Circuit" in "\n".join(r_aws.get_json()["code"])

    # Azure / Q# target
    r_azure = translator_client.post("/code/azure", json={"0": quirk})
    assert r_azure.status_code == 200
    assert "operation QuantumProgram()" in "\n".join(r_azure.get_json()["code"])

    # Unified /translate endpoint
    r_tr = translator_client.post("/translate", json={"source": quirk, "target_format": "qir"})
    assert r_tr.status_code == 200
    assert "__quantum__qis__" in r_tr.get_json()["code"]


def test_scheduler_url_multi_provider_ibm_aws_azure(scheduler_setup):
    client, pm = scheduler_setup
    quirk_x = "https://algassert.com/quirk#circuit={'cols':[['X'],['Measure']]}"

    resp = client.post(
        "/url",
        json={
            "url": quirk_x,
            "shots": 300,
            "provider": ["ibm", "aws", "azure"],
            "policy": "time",
        },
    )
    assert resp.status_code == 200
    task_id = resp.get_data(as_text=True)

    pm.flush_all(sync=True)

    res = client.get("/result", query_string={"id": task_id})
    assert res.status_code == 200
    docs = json.loads(json.loads(res.get_data(as_text=True)))
    assert len(docs) == 1
    # 100 shots on each of the 3 providers -> 300 total counts of "1"
    assert docs[0]["value"] == {"1": 300}


def test_scheduler_submit_and_circuit_endpoints(scheduler_setup, monkeypatch):
    client, pm = scheduler_setup

    # Inline Q# submission targeting Azure local simulator
    qsharp_code = """
import Std.Intrinsic.*;
import Std.Measurement.*;

operation Flip() : Result[] {
    use q = Qubit[1];
    X(q[0]);
    return [MResetZ(q[0])];
}
"""
    resp = client.post(
        "/submit",
        json={
            "code": qsharp_code,
            "provider": "azure",
            "shots": 150,
            "policy": "time",
            "circuit_name": "qsharp_flip",
        },
    )
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["providers"] == {"azure": 150}
    assert data["source_format"] == "qsharp"

    pm.flush_all(sync=True)

    res = client.get("/result", query_string={"id": data["id"]})
    docs = json.loads(json.loads(res.get_data(as_text=True)))
    assert docs[0]["value"] == {"1": 150}

    # Mocked GitHub raw file submission using OpenQASM 3
    fake_resp = MagicMock()
    fake_resp.text = """OPENQASM 3.0;
include "stdgates.inc";
qubit[1] q;
bit[1] c;
x q[0];
c[0] = measure q[0];
"""
    fake_resp.raise_for_status = MagicMock()
    monkeypatch.setattr("qcraft.scheduler.api.requests.get", lambda url, timeout=15: fake_resp)

    gh_resp = client.post(
        "/circuit",
        json={
            "url": "https://raw.githubusercontent.com/user/repo/main/flip.qasm",
            "shots": 80,
            "provider": "aws",
            "policy": "time",
        },
    )
    assert gh_resp.status_code == 200
    gh_id = gh_resp.get_data(as_text=True)

    pm.flush_all(sync=True)
    gh_res = client.get("/result", query_string={"id": gh_id})
    gh_docs = json.loads(json.loads(gh_res.get_data(as_text=True)))
    assert gh_docs[0]["value"] == {"1": 80}


def test_scheduler_metadata_endpoints(scheduler_setup):
    client, _ = scheduler_setup
    assert client.get("/health").status_code == 200
    providers_resp = client.get("/providers")
    assert providers_resp.status_code == 200
    assert set(providers_resp.get_json().keys()) == {"ibm", "aws", "azure"}

    policies_resp = client.get("/policies")
    assert policies_resp.status_code == 200
    assert set(policies_resp.get_json()["policies"]) == {
        "time",
        "shots",
        "depth",
        "shots_depth",
        "shots_optimized",
    }
