"""Persistance de l'état via homeassistant.helpers.storage.Store."""

from __future__ import annotations

from typing import Any

from .const import STORAGE_KEY, STORAGE_VERSION


class PowerLoadSheddingStorage:
    """Enveloppe légère autour de Store de Home Assistant."""

    def __init__(self, hass: Any, key: str = STORAGE_KEY, version: int = STORAGE_VERSION) -> None:
        from homeassistant.helpers.storage import Store

        self._store = Store(hass, version, key)

    async def async_load(self) -> dict[str, Any] | None:
        return await self._store.async_load()

    async def async_save(self, data: dict[str, Any]) -> None:
        await self._store.async_save(data)
