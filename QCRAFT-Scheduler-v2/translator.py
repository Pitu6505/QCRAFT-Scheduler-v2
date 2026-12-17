"""Entrypoint for the QCRAFT multi-language quantum circuit translator API."""

from qcraft.config import load_settings
from qcraft.translator.api import create_translator_app

settings = load_settings()
app = create_translator_app(settings=settings)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=settings.translator_port, debug=False)
