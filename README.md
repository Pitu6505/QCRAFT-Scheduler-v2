<p align="center">
   <picture>
     <source media="(prefers-color-scheme: dark)" srcset="https://github.com/Qcraft-UEx/Qcraft/blob/main/docs/_images/qcraft_logo.png?raw=true" width="60%">
     <img src="https://github.com/Qcraft-UEx/Qcraft/blob/main/docs/_images/qcraft_logo.png?raw=true" width="60%" alt="Qcraft Logo">
   </picture>
</p>

# QCRAFT Scheduler v2

QCRAFT Scheduler is a quantum middleware that sits between users and cloud quantum providers (IBM Quantum, Amazon Braket, and Azure Quantum). It translates quantum circuits across multiple quantum languages, applies multi-circuit scheduling policies to optimize QPU utilization, composes circuits onto disjoint qubit slices, executes them, and unschedules results per user.

![Python Versions](https://img.shields.io/badge/python-3.10%20|%203.11%20|%203.12%20|%203.13-blue.svg)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](https://github.com/Qcraft-UEx/QCRAFT/blob/main/LICENSE)

## Architecture

The codebase under `QCRAFT-Scheduler-v2/` is organized into modular packages:

- `qcraft/config.py`: Centralized `Settings` loaded from `db/.env` and environment variables.
- `qcraft/core/`: Domain models (`CircuitJob`), thread-safe `ResettableTimer`, object-based `CircuitComposer` (Qiskit + OpenQASM 3), and bitstring `unscheduler` (`divide_results`, `stratified_sampling`, `proportional_allocation`).
- `qcraft/translator/`: Multi-language `TranslationEngine` powered by `qBraid` + OpenQASM 3, Quirk parser, safe AST code loaders, and Flask Translator API (`port 8081`).
  - **Supported sources:** `quirk`, `qiskit` (`ibm`), `braket` (`aws`), `openqasm2`, `openqasm3`, `cirq`, `pennylane`, `qsharp` (`azure`).
  - **Supported targets:** `qiskit`, `braket`, `openqasm2`, `openqasm3`, `cirq`, `pennylane`, `qsharp` (`azure`), `qir`.
- `qcraft/providers/`: Pluggable `BaseProvider` adapters and `ProviderRegistry`:
  - `IBMProviderAdapter` (`ibm`): Qiskit 2.x + `SamplerV2` + local `AerSimulator`.
  - `AWSProviderAdapter` (`aws`): Amazon Braket `AwsDevice` + `LocalSimulator` (using `qBraid` conversion).
  - `AzureProviderAdapter` (`azure`): `azure-quantum[qiskit]` (`AzureQuantumProvider`) + local `AerSimulator`.
- `qcraft/policies/`: `time`, `shots`, `depth`, `shots_depth`, `shots_optimized` policies and `PolicyManager`.
- `qcraft/storage/`: `MongoResultRepository`, `InMemoryResultRepository` (`STORAGE_BACKEND=memory`), and `PendingJobsStore`.
- `qcraft/scheduler/`: Scheduler Flask API (`port 8082`).

## Installation

```bash
cd QCRAFT-Scheduler-v2
pip install -r requirements.txt
```

## Running the Services

1. Start MongoDB (optional if using `STORAGE_BACKEND=memory`):
```bash
cd QCRAFT-Scheduler-v2/db
docker compose up -d
```

2. Start the Translator API and Scheduler API:
```bash
cd QCRAFT-Scheduler-v2
python translator.py
python scheduler.py
```

## API Endpoints

### Translator (`http://localhost:8081`)
- `POST /translate`: Translate between any supported formats (`source`, `source_format="auto"`, `target_format`, `offset`, `include_wrapper`).
- `POST /code/<target_format>` and `POST /code/<target_format>/individual`: Compatible with legacy `/code/ibm`, `/code/aws`, and extended to `azure`, `qsharp`, `qir`, `openqasm2`, `openqasm3`, `cirq`, `pennylane`.
- `GET /formats` & `GET /health`.

### Scheduler (`http://localhost:8082`)
- `POST /url`: Submit a Quirk URL with `shots` (or `ibm_shots`, `aws_shots`, `azure_shots`, `provider_shots`), `provider` (`"ibm"`, `"aws"`, `"azure"`, `"both"`, or list like `["ibm", "aws", "azure"]`), `policy`, and optional `machine`.
- `POST /circuit`: Submit a raw GitHub URL containing Qiskit, Braket, Cirq, PennyLane, OpenQASM 2/3, or Q# code.
- `POST /submit`: Submit inline circuit `code` (or `url`) in any supported format to any provider/machine.
- `GET /result?id=<id>`: Retrieve unscheduled execution counts for a task ID.
- `GET /providers`, `GET /policies`, `GET /health`.

## Configuration (`db/.env`)

See [db/.env.example](QCRAFT-Scheduler-v2/db/.env.example) for all available environment variables, including IBM, AWS S3, Azure Quantum (`AZURE_QUANTUM_CONNECTION_STRING` / `AZURE_QUANTUM_RESOURCE_ID` + `AZURE_QUANTUM_LOCATION`), and local simulator defaults (`IBM_MACHINE=local`, `AWS_MACHINE=local`, `AZURE_MACHINE=local`).

## Running Tests

```bash
pytest QCRAFT-Scheduler-v2/tests -v
```
