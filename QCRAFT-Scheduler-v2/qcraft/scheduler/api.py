"""Flask API for the QCRAFT Quantum Scheduler."""

from __future__ import annotations

import json
from threading import Thread
from typing import Any, Optional
from urllib.parse import urlparse
import uuid

from flask import Flask, jsonify, request
import requests

from ..config import Settings, load_settings
from ..core.models import CircuitJob
from ..core.unscheduler import divide_results
from ..policies.manager import PolicyManager
from ..providers.aws import AWSProviderAdapter
from ..providers.azure import AzureProviderAdapter
from ..providers.ibm import IBMProviderAdapter
from ..providers.registry import ProviderRegistry
from ..storage.pending_jobs import PendingJobsStore
from ..storage.repository import InMemoryResultRepository, MongoResultRepository, ResultRepository
from ..translator.code_loader import detect_format
from ..translator.engine import TranslationEngine


_DEFAULT_PROVIDER_BY_FORMAT = {
    "qiskit": "ibm",
    "braket": "aws",
    "qsharp": "azure",
    "qir": "azure",
}


def _build_default_registry(
    settings: Settings,
    pending_store: PendingJobsStore,
    translator_engine: TranslationEngine,
) -> ProviderRegistry:
    registry = ProviderRegistry()
    registry.register(IBMProviderAdapter(settings, pending_store=pending_store))
    registry.register(AWSProviderAdapter(settings, pending_store=pending_store, translator_engine=translator_engine))
    registry.register(AzureProviderAdapter(settings, pending_store=pending_store))
    return registry


def _build_default_repository(settings: Settings) -> ResultRepository:
    if settings.storage_backend == "memory":
        return InMemoryResultRepository()
    return MongoResultRepository(settings.mongo_uri, settings.db_name, settings.db_collection)


def _resolve_providers_and_shots(
    payload: dict[str, Any],
    registry: ProviderRegistry,
    default_provider: str = "ibm",
) -> tuple[dict[str, int], Optional[tuple[str, int]]]:
    raw_provider = payload.get("provider", default_provider)
    if raw_provider is None:
        raw_provider = default_provider

    if isinstance(raw_provider, str):
        if raw_provider.strip().lower() == "both":
            provider_list = ["ibm", "aws"]
        else:
            provider_list = [raw_provider.strip().lower()]
    elif isinstance(raw_provider, list) and raw_provider:
        provider_list = [str(p).strip().lower() for p in raw_provider]
    else:
        return {}, ("Invalid provider format", 400)

    # Deduplicate while preserving order
    provider_list = list(dict.fromkeys(provider_list))
    for prov in provider_list:
        if not registry.has(prov):
            return {}, (f"Unsupported provider: {prov}", 400)

    provider_shots_dict = payload.get("provider_shots")
    if isinstance(provider_shots_dict, dict) and all(p in provider_shots_dict for p in provider_list):
        resolved: dict[str, int] = {}
        for prov in provider_list:
            val = provider_shots_dict[prov]
            if not isinstance(val, int) or val <= 0 or val > 20000:
                return {}, ("Invalid shots value", 400)
            resolved[prov] = val
        return resolved, None

    # Legacy per-provider shot fields: ibm_shots, aws_shots, azure_shots
    if len(provider_list) > 1 and all(payload.get(f"{p}_shots") is not None for p in provider_list):
        resolved = {}
        for prov in provider_list:
            val = payload.get(f"{prov}_shots")
            if not isinstance(val, int) or val <= 0 or val > 20000:
                return {}, ("Invalid shots value", 400)
            resolved[prov] = val
        return resolved, None

    total_shots = payload.get("shots")
    if total_shots is None:
        return {}, ("Shots must be specified", 400)
    if not isinstance(total_shots, int) or total_shots <= 0 or total_shots > 20000:
        return {}, ("Invalid shots value", 400)

    n = len(provider_list)
    base = total_shots // n
    rem = total_shots - base * n
    resolved = {}
    for idx, prov in enumerate(provider_list):
        # Give remainder to the final provider to match legacy 2-provider split
        shot_val = base + (rem if idx == n - 1 else 0)
        if shot_val <= 0:
            return {}, ("Invalid shots value", 400)
        resolved[prov] = shot_val
    return resolved, None


def _resolve_machine_for_provider(payload: dict[str, Any], provider_name: str) -> Optional[str]:
    machine_spec = payload.get("machine")
    if isinstance(machine_spec, dict):
        return machine_spec.get(provider_name)
    if isinstance(machine_spec, str) and machine_spec.strip():
        return machine_spec.strip()
    return None


def create_scheduler_app(
    settings: Optional[Settings] = None,
    registry: Optional[ProviderRegistry] = None,
    translator_engine: Optional[TranslationEngine] = None,
    repository: Optional[ResultRepository] = None,
    policy_manager: Optional[PolicyManager] = None,
    pending_store: Optional[PendingJobsStore] = None,
    start_recovery: bool = True,
) -> Flask:
    """Create and configure the QCRAFT Scheduler Flask application."""
    cfg = settings or load_settings()
    pending = pending_store or PendingJobsStore(cfg.pending_jobs_file)
    engine = translator_engine or TranslationEngine()
    reg = registry or _build_default_registry(cfg, pending, engine)
    repo = repository or _build_default_repository(cfg)
    pm = policy_manager or PolicyManager(reg, repo, time_limit_seconds=cfg.policy_time_limit_seconds)

    app = Flask(__name__)
    app.config["SETTINGS"] = cfg
    app.config["PROVIDER_REGISTRY"] = reg
    app.config["TRANSLATOR_ENGINE"] = engine
    app.config["RESULT_REPOSITORY"] = repo
    app.config["POLICY_MANAGER"] = pm
    app.config["PENDING_JOBS_STORE"] = pending

    def _recover_pending_jobs() -> None:
        items = pending.list_all()
        if not items:
            return

        def _handle(job_id: str, entry: list[Any]) -> None:
            try:
                users, qubit_number, shots, provider_name, circuit_names = entry[:5]
                machine = entry[5] if len(entry) > 5 else None
                provider = reg.get(provider_name)
                counts = provider.retrieve_result(job_id, machine=machine)
                divided = divide_results(
                    counts=counts,
                    shots=shots,
                    bit_order=provider.bit_order,
                    qb=qubit_number,
                    users=users,
                    circuit_names=circuit_names,
                )
                for res in divided:
                    for (uid, cname), u_counts in res.items():
                        repo.add_counts(uid, cname, u_counts)
                pending.remove(job_id)
            except Exception as exc:
                print(f"Error recovering pending job {job_id}: {exc}")

        for jid, payload in items:
            Thread(target=_handle, args=(jid, payload), daemon=True).start()

    if start_recovery:
        _recover_pending_jobs()

    def _enqueue_circuit(
        source: str,
        source_format: str,
        circuit_name: str,
        provider_shots: dict[str, int],
        policy_name: str,
        payload: dict[str, Any],
    ) -> tuple[str, dict[str, Any], Optional[tuple[str, int]]]:
        if not pm.has_policy(policy_name):
            return "", {}, (f"Unknown policy: {policy_name}", 400)

        qc = engine.to_qiskit(source, source_format=source_format)
        qasm3_str = engine.to_qasm3(qc)
        num_qubits = qc.num_qubits

        for prov_name in provider_shots:
            provider = reg.get(prov_name)
            if num_qubits > provider.max_qubits:
                return "", {}, ("Circuit too large", 400)

        user_id = str(uuid.uuid4().int)
        repo.create_task(user_id, circuit_name)

        for prov_name, prov_shots in provider_shots.items():
            provider = reg.get(prov_name)
            machine = _resolve_machine_for_provider(payload, prov_name)
            depth = provider.get_depth(qc, machine=machine)
            job = CircuitJob(
                user_id=user_id,
                circuit_name=circuit_name,
                qasm3=qasm3_str,
                num_qubits=num_qubits,
                shots=prov_shots,
                depth=depth,
                provider=prov_name,
                machine=machine,
                source_format=source_format,
                raw_source=source,
            )
            pm.enqueue(policy_name, job)

        info = {
            "id": user_id,
            "providers": provider_shots,
            "policy": policy_name,
            "num_qubits": num_qubits,
            "source_format": source_format,
        }
        return user_id, info, None

    @app.route("/health", methods=["GET"])
    def health():
        return jsonify(
            {
                "status": "ok",
                "service": "scheduler",
                "providers": reg.names(),
                "policies": pm.policy_names(),
            }
        ), 200

    @app.route("/providers", methods=["GET"])
    def list_providers():
        return jsonify(reg.all_info()), 200

    @app.route("/policies", methods=["GET"])
    def list_policies():
        return jsonify({"policies": pm.policy_names()}), 200

    @app.route("/url", methods=["POST"])
    def store_url():
        payload = request.get_json(silent=True) or {}
        url = payload.get("url")
        if not url:
            return "URL must be specified", 400

        parsed_url = urlparse(url)
        if parsed_url.netloc != "algassert.com" or "quirk" not in parsed_url.path:
            return "URL must come from quirk", 400
        if not parsed_url.fragment.startswith("circuit="):
            return "Invalid URL", 400

        policy = payload.get("policy") or "time"
        provider_shots, err = _resolve_providers_and_shots(payload, reg, default_provider="ibm")
        if err:
            return err

        try:
            user_id, _, enqueue_err = _enqueue_circuit(
                source=url,
                source_format="quirk",
                circuit_name=url,
                provider_shots=provider_shots,
                policy_name=policy,
                payload=payload,
            )
            if enqueue_err:
                return enqueue_err
            return user_id, 200
        except Exception as exc:
            return f"Invalid circuit URL: {exc}", 400

    @app.route("/circuit", methods=["POST"])
    def store_url_circuit():
        payload = request.get_json(silent=True) or {}
        url = payload.get("url")
        if not url:
            return "URL must be specified", 400

        parsed_url = urlparse(url)
        if parsed_url.netloc != "raw.githubusercontent.com":
            return "URL must come from a raw GitHub file", 400

        try:
            resp = requests.get(url, timeout=15)
            resp.raise_for_status()
        except requests.exceptions.RequestException:
            return "Invalid URL", 400

        source_code = resp.text
        try:
            detected_format = detect_format(source_code)
        except Exception as exc:
            return f"Unsupported circuit format: {exc}", 400

        default_provider = _DEFAULT_PROVIDER_BY_FORMAT.get(detected_format, "ibm")
        provider_shots, err = _resolve_providers_and_shots(payload, reg, default_provider=default_provider)
        if err:
            return err

        policy = payload.get("policy") or "time"
        circuit_name = url.split("/")[-1] or "circuit"

        try:
            user_id, _, enqueue_err = _enqueue_circuit(
                source=source_code,
                source_format=detected_format,
                circuit_name=circuit_name,
                provider_shots=provider_shots,
                policy_name=policy,
                payload=payload,
            )
            if enqueue_err:
                return enqueue_err
            return user_id, 200
        except Exception as exc:
            return f"Error processing circuit: {exc}", 400

    @app.route("/submit", methods=["POST"])
    def submit_circuit():
        payload = request.get_json(silent=True) or {}
        source = payload.get("code") or payload.get("source") or payload.get("url")
        if not source:
            return jsonify({"error": "'code' (or 'source'/'url') must be specified."}), 400

        requested_format = payload.get("format") or payload.get("source_format") or "auto"
        try:
            detected_format = detect_format(source) if requested_format == "auto" else requested_format
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

        default_provider = _DEFAULT_PROVIDER_BY_FORMAT.get(detected_format, "ibm")
        provider_shots, err = _resolve_providers_and_shots(payload, reg, default_provider=default_provider)
        if err:
            return jsonify({"error": err[0]}), err[1]

        policy = payload.get("policy") or "time"
        circuit_name = payload.get("circuit_name") or "submitted_circuit"

        try:
            _, info, enqueue_err = _enqueue_circuit(
                source=source,
                source_format=detected_format,
                circuit_name=circuit_name,
                provider_shots=provider_shots,
                policy_name=policy,
                payload=payload,
            )
            if enqueue_err:
                return jsonify({"error": enqueue_err[0]}), enqueue_err[1]
            return jsonify(info), 200
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @app.route("/service/<service_name>", methods=["POST"])
    def service_route(service_name: str):
        if not pm.has_policy(service_name):
            return "This service does not exist", 404
        payload = request.get_json(silent=True) or {}
        circuit_src = payload.get("circuit")
        provider_name = str(payload.get("provider", "ibm")).lower()
        if not reg.has(provider_name):
            return f"Unsupported provider: {provider_name}", 400

        source_format = payload.get("source_format", "auto")
        qasm3_str = engine.to_qasm3(circuit_src, source_format=source_format)
        job = CircuitJob(
            user_id=str(payload["user"]),
            circuit_name=str(payload["circuit_name"]),
            qasm3=qasm3_str,
            num_qubits=int(payload["num_qubits"]),
            shots=int(payload["shots"]),
            depth=int(payload.get("maxDepth", 0)),
            provider=provider_name,
            machine=payload.get("machine"),
            source_format=source_format,
            raw_source=circuit_src,
        )
        pm.enqueue(service_name, job)
        return "Data received", 200

    @app.route("/unscheduler", methods=["POST"])
    def unschedule_route():
        data = request.get_json(silent=True) or {}
        provider_name = str(data.get("provider", "ibm")).lower()
        bit_order = reg.get(provider_name).bit_order if reg.has(provider_name) else ("big" if provider_name == "aws" else "little")
        results = divide_results(
            counts=data["counts"],
            shots=data["shots"],
            bit_order=bit_order,
            qb=data["qb"],
            users=data["users"],
            circuit_names=data["circuit_names"],
        )
        for item in results:
            for (uid, cname), u_counts in item.items():
                repo.add_counts(uid, cname, u_counts)
        return jsonify({"status": "success"}), 200

    @app.route("/result", methods=["GET"])
    def send_results():
        task_id = request.args.get("id")
        if task_id is None or task_id == "":
            return "No id provided", 400
        try:
            user = int(task_id)
        except ValueError:
            return "Invalid id value. It must be an integer.", 400
        if user <= 0:
            return "Invalid id value. It must be a positive integer.", 400

        documents = repo.get_results(str(user))
        json_documents = json.dumps(documents)
        return json.dumps(json_documents), 200

    @app.errorhandler(404)
    def not_found_error(error):
        return "This route does not exist", 404

    @app.errorhandler(500)
    def internal_error(error):
        return "Internal server error", 500

    return app
