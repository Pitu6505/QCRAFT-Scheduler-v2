"""Entrypoint for the QCRAFT quantum circuit scheduler API."""

from qcraft.config import load_settings
from qcraft.scheduler.api import create_scheduler_app

settings = load_settings()
app = create_scheduler_app(settings=settings)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=settings.port, debug=False)
