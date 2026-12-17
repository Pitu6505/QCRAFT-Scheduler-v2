# QCRAFT-Scheduler v2

![Python Versions](https://img.shields.io/badge/python-3.10%20|%203.11%20|%203.12%20|%203.13-blue.svg)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](https://github.com/Qcraft-UEx/QCRAFT/blob/main/LICENSE)

## Description

QCRAFT-Scheduler is a modular quantum middleware API for circuit translation, multi-circuit composition, scheduling optimization, execution across **IBM Quantum**, **Amazon Braket (AWS)**, and **Azure Quantum**, and per-user result unscheduling.

## Installation

```bash
pip install -r requirements.txt
```

## Architecture

- `qcraft/config.py`: `Settings` configuration loader (`db/.env` + environment variables).
- `qcraft/core/`: `CircuitJob`, `ResettableTimer`, `CircuitComposer` (object-based Qiskit/OpenQASM 3 composition), `divide_results`.
- `qcraft/translator/`: `TranslationEngine` powered by `qBraid` + OpenQASM 3 supporting `quirk`, `qiskit` (`ibm`), `braket` (`aws`), `openqasm2`, `openqasm3`, `cirq`, `pennylane`, `qsharp` (`azure`), and `qir`.
- `qcraft/providers/`: `IBMProviderAdapter`, `AWSProviderAdapter`, `AzureProviderAdapter`, and `ProviderRegistry`.
- `qcraft/policies/`: `time`, `shots`, `depth`, `shots_depth`, `shots_optimized` policies + `PolicyManager`.
- `qcraft/storage/`: `MongoResultRepository`, `InMemoryResultRepository`, and `PendingJobsStore`.
- `qcraft/scheduler/`: Flask Scheduler API.
- `translator.py` & `scheduler.py`: Backward-compatible service entrypoints.

## Usage

Start MongoDB (or set `STORAGE_BACKEND=memory` in `db/.env` for in-memory mode):

```bash
cd db
docker compose up -d
```

Start both Flask services:

```bash
python translator.py
python scheduler.py
```

### Example: Submit a Quirk URL across IBM, AWS, and Azure

```python
import json
import requests

data = {
    "url": "https://algassert.com/quirk#circuit={'cols':[['H'],['•','X'],['Measure','Measure']]}",
    "shots": 3000,
    "provider": ["ibm", "aws", "azure"],
    "policy": "time",
}
resp = requests.post("http://localhost:8082/url", json=data)
circuit_id = resp.text

res = requests.get("http://localhost:8082/result", params={"id": circuit_id})
results = json.loads(json.loads(res.text))
```

### Example: Translate OpenQASM 3 or PennyLane to Q# / QIR / Cirq

```python
import requests

resp = requests.post(
    "http://localhost:8081/translate",
    json={
        "source": "OPENQASM 3.0;\ninclude \"stdgates.inc\";\nqubit[2] q;\nh q[0];\ncx q[0], q[1];",
        "target_format": "qsharp",
    },
)
print(resp.json()["code"])
```

### Example: Submit inline code to Azure Quantum via `/submit`

```python
import requests

resp = requests.post(
    "http://localhost:8082/submit",
    json={
        "code": "OPENQASM 3.0;\ninclude \"stdgates.inc\";\nqubit[2] q;\nbit[2] c;\nh q[0];\ncx q[0], q[1];\nc = measure q;",
        "provider": "azure",
        "machine": "ionq.simulator",  # or "local"
        "shots": 1000,
        "policy": "time",
    },
)
print(resp.json())
```

## Configuration

Copy `db/.env.example` to `db/.env` and configure:
- `HOST`, `PORT`, `TRANSLATOR`, `TRANSLATOR_PORT`
- `STORAGE_BACKEND` (`mongo` or `memory`), `DB`, `DB_PORT`, `DB_NAME`, `DB_COLLECTION`, `DB_USER`, `DB_PASSWORD`
- `IBM_MACHINE`, `AWS_MACHINE`, `AWS_S3_BUCKET`, `AWS_S3_PREFIX`
- `AZURE_MACHINE`, `AZURE_QUANTUM_CONNECTION_STRING` or (`AZURE_QUANTUM_RESOURCE_ID` + `AZURE_QUANTUM_LOCATION`)

## Tests

```bash
pytest tests -v
```
