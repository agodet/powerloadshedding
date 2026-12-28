"""Capteurs exposés par l'intégration Délestage Chauffage."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfPower
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SIGNAL_UPDATED
from .scheduler import PowerLoadSheddingManager


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    manager: PowerLoadSheddingManager = hass.data[DOMAIN][entry.entry_id]["manager"]
    async_add_entities(
        [
            PowerLoadSheddingStatusSensor(manager, entry.entry_id),
            PowerLoadSheddingPowerSensor(manager, entry.entry_id, "conso", "Délestage Conso Estimée"),
            PowerLoadSheddingPowerSensor(manager, entry.entry_id, "margin", "Délestage Marge Libre"),
        ]
    )


class _BasePowerLoadSheddingSensor(SensorEntity):
    _attr_should_poll = False

    def __init__(self, manager: PowerLoadSheddingManager, entry_id: str) -> None:
        self._manager = manager
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="Délestage Chauffage",
            manufacturer="Custom",
            model="Subset Sum Scheduler",
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_UPDATED, self._handle_update)
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()


class PowerLoadSheddingStatusSensor(_BasePowerLoadSheddingSensor):
    _attr_name = "Délestage État"

    def __init__(self, manager: PowerLoadSheddingManager, entry_id: str) -> None:
        super().__init__(manager, entry_id)
        self._attr_unique_id = f"{entry_id}_status"

    @property
    def native_value(self) -> str:
        nb = len(self._manager.radiateurs_delestes)
        if nb == 0:
            return "ok"
        return f"{nb} deleste{'s' if nb > 1 else ''}"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "radiateurs_delestes": dict(self._manager.radiateurs_delestes),
            "derniere_commande": dict(self._manager.derniere_commande),
            "marge_disponible_depuis": self._manager.marge_disponible_depuis,
            "limite_kw": self._manager.last_limit_kw,
            "nb_equipements": len(self._manager.devices),
        }


class PowerLoadSheddingPowerSensor(_BasePowerLoadSheddingSensor):
    _attr_device_class = SensorDeviceClass.POWER
    _attr_native_unit_of_measurement = UnitOfPower.KILO_WATT

    def __init__(self, manager: PowerLoadSheddingManager, entry_id: str, kind: str, name: str) -> None:
        super().__init__(manager, entry_id)
        self._kind = kind
        self._attr_name = name
        self._attr_unique_id = f"{entry_id}_{kind}_kw"

    @property
    def native_value(self) -> float | None:
        if self._kind == "conso":
            return self._manager.last_conso_kw
        return self._manager.last_margin_kw
