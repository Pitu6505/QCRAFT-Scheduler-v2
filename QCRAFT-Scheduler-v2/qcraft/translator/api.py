"""Flask API for the QCRAFT multi-language quantum circuit translator."""

from __future__ import annotations

import json
from typing import Optional

from flask import Flask, jsonify, request

from ..config import Settings, load_settings
from ..core.composer import CircuitComposer
from .engine import TranslationEngine, normalize_format


def create_translator_app(
    settings: Optional[Settings] = None,
    engine: Optional[TranslationEngine] = None,
) -> Flask:
    """Create and configure the Translator Flask application."""
    cfg = settings or load_settings()
    translator = engine or TranslationEngine()

    app = Flask(__name__)
    app.config["SETTINGS"] = cfg
    app.config["TRANSLATOR_ENGINE"] = translator

    @app.route("/health", methods=["GET"])
    def health():
        return jsonify({"status": "ok", "service": "translator"}), 200

    @app.route("/formats", methods=["GET"])
    def formats():
        return jsonify(
            {
                "sources": list(translator.SUPPORTED_SOURCES),
                "targets": list(translator.SUPPORTED_TARGETS),
            }
        ), 200

    @app.route("/translate", methods=["POST"])
    def translate():
        payload = request.get_json(silent=True) or {}
        source = payload.get("source") or payload.get("code") or payload.get("url")
        target_format = payload.get("target_format") or payload.get("target")
        if not source or not target_format:
            return jsonify({"error": "Both 'source' and 'target_format' are required."}), 400

        source_format = payload.get("source_format", "auto")
        offset = int(payload.get("offset", 0))
        include_wrapper = bool(payload.get("include_wrapper", True))
        try:
            result = translator.translate(
                source=source,
                target_format=target_format,
                source_format=source_format,
                offset=offset,
                include_wrapper=include_wrapper,
            )
            return jsonify(result), 200
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @app.route("/code/<target_format>", methods=["POST"])
    def translate_batch_or_legacy(target_format: str):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or not payload:
            return jsonify({"error": "JSON body is required."}), 400

        try:
            canonical_target = normalize_format(target_format)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        if "source" in payload or "code" in payload:
            source = payload.get("source") or payload.get("code")
            try:
                res = translator.translate(
                    source=source,
                    target_format=canonical_target,
                    source_format=payload.get("source_format", "auto"),
                    offset=int(payload.get("offset", 0)),
                    include_wrapper=bool(payload.get("include_wrapper", True)),
                )
                return jsonify({"code": res["code_lines"], "code_str": res["code"], "qasm3": res["qasm3"]}), 200
            except Exception as exc:
                return jsonify({"error": str(exc)}), 400

        # Legacy mode: dictionary mapping keys -> Quirk URLs (e.g. {"0": url1, "1": url2})
        urls = payload.get("urls") if isinstance(payload.get("urls"), list) else list(payload.values())
        try:
            circuits = [translator.to_qiskit(u, source_format="auto") for u in urls]
            combined, _ = CircuitComposer.compose(circuits)
            emitted = translator.emit_code(combined, canonical_target, offset=0, include_wrapper=True)
            lines = emitted if isinstance(emitted, list) else emitted.splitlines()
            return app.response_class(
                response=json.dumps({"code": lines}, indent=4),
                status=200,
                mimetype="application/json",
            )
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @app.route("/code/<target_format>/individual", methods=["POST"])
    def translate_individual(target_format: str):
        payload = request.get_json(silent=True) or {}
        source = payload.get("url") or payload.get("source") or payload.get("code")
        offset = int(payload.get("d", payload.get("offset", 0)))
        if not source:
            return jsonify({"error": "Missing 'url' or 'source' field."}), 400

        try:
            canonical_target = normalize_format(target_format)
            qc = translator.to_qiskit(source, source_format=payload.get("source_format", "auto"))
            emitted = translator.emit_code(qc, canonical_target, offset=offset, include_wrapper=False)
            lines = emitted if isinstance(emitted, list) else emitted.splitlines()
            return app.response_class(
                response=json.dumps({"code": lines}, indent=4),
                status=200,
                mimetype="application/json",
            )
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    return app
