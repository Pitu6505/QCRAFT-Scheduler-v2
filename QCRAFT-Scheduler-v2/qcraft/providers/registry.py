"""Dynamic provider registry for QCRAFT Scheduler."""

from __future__ import annotations

from .base import BaseProvider


class ProviderRegistry:
    """Stores and resolves registered quantum execution providers by name."""

    def __init__(self):
        self._providers: dict[str, BaseProvider] = {}

    def register(self, provider: BaseProvider) -> None:
        self._providers[provider.name.lower()] = provider

    def get(self, name: str) -> BaseProvider:
        key = name.strip().lower()
        if key not in self._providers:
            raise KeyError(f"Unknown quantum provider: {name}")
        return self._providers[key]

    def has(self, name: str) -> bool:
        return name.strip().lower() in self._providers

    def names(self) -> list[str]:
        return list(self._providers.keys())

    def all_info(self) -> dict[str, dict]:
        return {name: provider.info() for name, provider in self._providers.items()}
