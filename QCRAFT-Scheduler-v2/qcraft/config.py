"""Centralized configuration for QCRAFT Scheduler and Translator."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv


def _as_int(value: Optional[str], default: int) -> int:
    if value is None or value == "":
        return default
    return int(value)


@dataclass
class Settings:
    """Application settings loaded from db/.env and environment variables."""

    host: str = "localhost"
    port: int = 8082
    translator_host: str = "localhost"
    translator_port: int = 8081

    storage_backend: str = "mongo"
    db_host: str = "localhost"
    db_port: int = 27017
    db_name: str = "scheduler"
    db_collection: str = "scheduler"
    db_user: str = "root"
    db_password: str = "example"

    policy_time_limit_seconds: int = 15

    ibm_machine: str = "local"
    ibm_max_qubits: int = 127
    ibm_max_queued_jobs: int = 3

    aws_machine: str = "local"
    aws_max_qubits: int = 34
    aws_s3_bucket: str = ""
    aws_s3_prefix: str = "qcraft/"

    azure_machine: str = "local"
    azure_max_qubits: int = 29
    azure_resource_id: str = ""
    azure_location: str = ""
    azure_connection_string: str = ""

    pending_jobs_file: str = ""

    @property
    def translator_base_url(self) -> str:
        return f"http://{self.translator_host}:{self.translator_port}/code/"

    @property
    def unscheduler_url(self) -> str:
        return f"http://{self.host}:{self.port}/unscheduler"

    @property
    def policy_service_base_url(self) -> str:
        return f"http://{self.host}:{self.port}/service/"

    @property
    def mongo_uri(self) -> str:
        if self.db_user and self.db_password:
            return f"mongodb://{self.db_user}:{self.db_password}@{self.db_host}:{self.db_port}/"
        return f"mongodb://{self.db_host}:{self.db_port}/"


def load_settings(env_path: Optional[str | Path] = None, override_env: bool = False) -> Settings:
    """Load settings from db/.env and process environment variables."""
    package_root = Path(__file__).resolve().parent.parent
    resolved_env = Path(env_path) if env_path else package_root / "db" / ".env"
    if resolved_env.exists():
        load_dotenv(resolved_env, override=override_env)

    default_ids_file = str(package_root / "ids.txt")

    return Settings(
        host=os.getenv("HOST", "localhost"),
        port=_as_int(os.getenv("PORT"), 8082),
        translator_host=os.getenv("TRANSLATOR", "localhost"),
        translator_port=_as_int(os.getenv("TRANSLATOR_PORT"), 8081),
        storage_backend=os.getenv("STORAGE_BACKEND", "mongo").lower(),
        db_host=os.getenv("DB", "localhost"),
        db_port=_as_int(os.getenv("DB_PORT"), 27017),
        db_name=os.getenv("DB_NAME", "scheduler"),
        db_collection=os.getenv("DB_COLLECTION", "scheduler"),
        db_user=os.getenv("DB_USER", "root"),
        db_password=os.getenv("DB_PASSWORD", "example"),
        policy_time_limit_seconds=_as_int(os.getenv("POLICY_TIME_LIMIT_SECONDS"), 900),
        ibm_machine=os.getenv("IBM_MACHINE", "local"),
        ibm_max_qubits=_as_int(os.getenv("IBM_MAX_QUBITS"), 127),
        ibm_max_queued_jobs=_as_int(os.getenv("IBM_MAX_QUEUED_JOBS"), 3),
        aws_machine=os.getenv("AWS_MACHINE", "local"),
        aws_max_qubits=_as_int(os.getenv("AWS_MAX_QUBITS"), 34),
        aws_s3_bucket=os.getenv("AWS_S3_BUCKET", ""),
        aws_s3_prefix=os.getenv("AWS_S3_PREFIX", "qcraft/"),
        azure_machine=os.getenv("AZURE_MACHINE", "local"),
        azure_max_qubits=_as_int(os.getenv("AZURE_MAX_QUBITS"), 29),
        azure_resource_id=os.getenv("AZURE_QUANTUM_RESOURCE_ID", ""),
        azure_location=os.getenv("AZURE_QUANTUM_LOCATION", ""),
        azure_connection_string=os.getenv("AZURE_QUANTUM_CONNECTION_STRING", ""),
        pending_jobs_file=os.getenv("PENDING_JOBS_FILE", default_ids_file),
    )
