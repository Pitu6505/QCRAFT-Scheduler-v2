"""Ensure the QCRAFT package root is on sys.path and caches are writable during pytest runs."""

import os
from pathlib import Path
import sys

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))


def _ensure_writable_cache_env() -> None:
    local_app_data = os.environ.get("LOCALAPPDATA")
    needs_fallback = True
    if local_app_data:
        probe_file = Path(local_app_data) / "Python Entry Points" / f".probe_{os.getpid()}"
        try:
            probe_file.parent.mkdir(parents=True, exist_ok=True)
            with probe_file.open("w", encoding="utf-8") as fh:
                fh.write("ok")
            probe_file.unlink(missing_ok=True)
            needs_fallback = False
        except OSError:
            needs_fallback = True

    if needs_fallback:
        fallback_dir = PACKAGE_ROOT.parent / ".pytest_cache" / "localappdata"
        (fallback_dir / "Python Entry Points").mkdir(parents=True, exist_ok=True)
        os.environ["LOCALAPPDATA"] = str(fallback_dir)


_ensure_writable_cache_env()
