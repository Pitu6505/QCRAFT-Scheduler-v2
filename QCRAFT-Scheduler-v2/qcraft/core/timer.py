"""Thread-safe resettable timer utility."""

from __future__ import annotations

from threading import Lock, Thread, Timer
from typing import Callable


class ResettableTimer:
    """A thread-safe timer that can be started, reset, stopped, or triggered early."""

    def __init__(self, timeout: float, callback: Callable[[], None]):
        self.timeout = timeout
        self.callback = callback
        self._lock = Lock()
        self._timer = self._new_timer()

    def _new_timer(self) -> Timer:
        timer = Timer(self.timeout, self._callback_wrapper)
        timer.daemon = True
        return timer

    def _callback_wrapper(self) -> None:
        try:
            self.callback()
        finally:
            self.reset()

    def start(self) -> None:
        """Start the timer if it is not already running."""
        with self._lock:
            if not self._timer.is_alive():
                if getattr(self._timer, "_started", None) and self._timer._started.is_set():
                    self._timer = self._new_timer()
                self._timer.start()

    def reset(self) -> None:
        """Cancel any active timer and start a fresh countdown."""
        with self._lock:
            if self._timer.is_alive():
                self._timer.cancel()
            self._timer = self._new_timer()
            self._timer.start()

    def execute_and_reset(self) -> None:
        """Cancel pending countdown, run callback asynchronously, and reset timer."""
        with self._lock:
            if self._timer.is_alive():
                self._timer.cancel()
            worker = Thread(target=self._callback_wrapper, daemon=True)
            worker.start()

    def stop(self) -> None:
        """Stop the timer without restarting it."""
        with self._lock:
            if self._timer.is_alive():
                self._timer.cancel()

    def is_alive(self) -> bool:
        """Return True if the timer is currently counting down."""
        with self._lock:
            return self._timer.is_alive()
