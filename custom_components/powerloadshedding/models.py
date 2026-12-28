"""Modèles d'équipements pilotables pour l'intégration Délestage."""

from __future__ import annotations

import logging
from enum import Enum
from typing import Any, Callable

from .const import (
    DEFAULT_TEMP_GAP_WEIGHT,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    TYPE_CAR,
    TYPE_HEATZY,
    TYPE_MOES,
    TYPE_SMART,
    TYPE_TONGOU,
)

_LOGGER = logging.getLogger(__name__)


class Status(Enum):
    ON_HEAT = "on_heat"
    ON_IDLE = "on_idle"
    OFF = "off"


def safe_float(value: Any, default: float | None = None) -> float | None:
    """Convertit une valeur Home Assistant en float sans lever d'exception."""
    if value in (None, STATE_UNKNOWN, STATE_UNAVAILABLE, ""):
        return default
    try:
        return float(value)
    except (ValueError, TypeError):
        return default


def round_kw(value: float) -> float:
    """Évite les erreurs de virgule flottante (ex: 0.1 + 0.2 = 0.30000000000000004)."""
    return round(value, 3)


class LoadInterface:
    """Classe de base pour un équipement de chauffage / charge."""

    def __init__(self, device: dict[str, Any], hass: Any) -> None:
        self.name: str = device["name"]
        self.sensor: str | None = device.get("sensor")
        self.kw: float = float(device["kw"])
        self.priority: int = int(device["priority"])
        self.hass = hass
        self.available: bool = True
        self.status: Status = Status.OFF
        self.target_temp: float | None = None
        self.current_temp: float | None = None
        self.temp_gap: float | None = None
        self.init_status()

    def _get_state_obj(self, entity_id: str) -> Any:
        return self.hass.states.get(entity_id)

    def _get_target_temp(self, attrs: dict[str, Any], preset_mode: str | None) -> float | None:
        return safe_float(attrs.get("temperature"))

    def init_status(self) -> None:
        self.status = Status.OFF
        self.target_temp = None
        self.current_temp = None
        self.temp_gap = None

        state_obj = self._get_state_obj(self.name)
        if state_obj is None or state_obj.state in (None, STATE_UNKNOWN, STATE_UNAVAILABLE):
            self.available = False
            raw = None if state_obj is None else state_obj.state
            _LOGGER.warning("Équipement indisponible : %s (état=%s)", self.name, raw)
            return

        hvac_mode = state_obj.state
        attrs = dict(state_obj.attributes or {})
        preset_mode = attrs.get("preset_mode")

        self.target_temp = self._get_target_temp(attrs, preset_mode)
        self.current_temp = safe_float(attrs.get("current_temperature"))
        if self.target_temp is not None and self.current_temp is not None:
            self.temp_gap = round(self.target_temp - self.current_temp, 2)

        temp_for_frost = self.target_temp if self.target_temp is not None else self.current_temp
        hvac_action = attrs.get("hvac_action")

        is_frost_protect = preset_mode == "hold" and temp_for_frost is not None and temp_for_frost <= 7
        if is_frost_protect or hvac_mode == "off" or preset_mode == "away":
            self.status = Status.OFF
        elif hvac_action == "heating":
            self.status = Status.ON_HEAT
        else:
            self.status = Status.ON_IDLE

    def apply_optimistic_status(self, cached_status: Status) -> None:
        self.status = cached_status

    def format_status(self, temp_gap_weight: float = DEFAULT_TEMP_GAP_WEIGHT) -> str:
        if not self.available:
            etat = "INDISPO"
        elif self.status == Status.ON_HEAT:
            etat = f"ON ({self.kw:.2f} kW)"
        elif self.status == Status.ON_IDLE:
            etat = "IDLE"
        else:
            etat = "OFF"
        eff_prio = self.get_effective_priority(temp_gap_weight)
        if self.temp_gap is not None:
            priorite = f"(P{self.priority}, eff={eff_prio:.2f}, Δ={self.temp_gap:+.1f}°C)"
        else:
            priorite = f"(P{self.priority})"
        return f"'{self.name:<28}' : {etat:<14} {priorite}, {self.kw:.2f} kW"

    def is_enabled(self) -> bool:
        return self.available

    def get_name(self) -> str:
        return self.name

    def is_actif(self) -> bool:
        return self.status == Status.ON_HEAT

    def is_inactif(self) -> bool:
        return self.status == Status.OFF

    def get_kw(self) -> float:
        return self.kw

    def get_priority(self) -> int:
        return self.priority

    def get_temp_gap(self) -> float | None:
        return self.temp_gap

    def get_effective_priority(self, temp_gap_weight: float = DEFAULT_TEMP_GAP_WEIGHT) -> float:
        if self.temp_gap is None or temp_gap_weight == 0:
            return float(self.priority)
        return round(self.priority - (self.temp_gap * temp_gap_weight), 3)

    async def async_start(
        self,
        *,
        preset_only: bool = False,
        rate_limit_cb: Callable[[], Any] | None = None,
    ) -> bool:
        self.status = Status.ON_HEAT
        return True

    async def async_stop(
        self,
        *,
        rate_limit_cb: Callable[[], Any] | None = None,
    ) -> bool:
        self.status = Status.OFF
        return True


class HeatzyLoad(LoadInterface):
    """Radiateur Heatzy (Onyx / Glow) via cloud."""

    def _get_target_temp(self, attrs: dict[str, Any], preset_mode: str | None) -> float | None:
        attr_name = "target_temp_high" if preset_mode == "comfort" else "target_temp_low"
        return safe_float(attrs.get(attr_name))

    async def async_start(
        self,
        *,
        preset_only: bool = False,
        rate_limit_cb: Callable[[], Any] | None = None,
    ) -> bool:
        try:
            state_obj = self._get_state_obj(self.name)
            hvac_mode = None if state_obj is None else state_obj.state
            attrs = {} if state_obj is None else dict(state_obj.attributes or {})
            preset_mode = attrs.get("preset_mode")

            if hvac_mode == "heat" and preset_mode == "comfort":
                _LOGGER.debug("Heatzy %s déjà en heat/comfort, appel cloud ignoré.", self.name)
                self.status = Status.ON_HEAT
                return True

            if preset_only and hvac_mode == "off" and preset_mode != "comfort":
                if rate_limit_cb is not None:
                    await rate_limit_cb()
                await self.hass.services.async_call(
                    "climate",
                    "set_preset_mode",
                    {"entity_id": self.name, "preset_mode": "comfort"},
                    blocking=True,
                )
            else:
                if hvac_mode != "heat":
                    if rate_limit_cb is not None:
                        await rate_limit_cb()
                    await self.hass.services.async_call(
                        "climate",
                        "set_hvac_mode",
                        {"entity_id": self.name, "hvac_mode": "heat"},
                        blocking=True,
                    )
                if preset_mode != "comfort":
                    if rate_limit_cb is not None:
                        await rate_limit_cb()
                    await self.hass.services.async_call(
                        "climate",
                        "set_preset_mode",
                        {"entity_id": self.name, "preset_mode": "comfort"},
                        blocking=True,
                    )

            self.status = Status.ON_HEAT
            return True
        except Exception as err:
            _LOGGER.error("Erreur lors de l'allumage Heatzy %s : %s", self.name, err)
            return False

    async def async_stop(
        self,
        *,
        rate_limit_cb: Callable[[], Any] | None = None,
    ) -> bool:
        try:
            state_obj = self._get_state_obj(self.name)
            if state_obj is not None and state_obj.state == "off":
                _LOGGER.debug("Heatzy %s déjà en off, appel cloud ignoré.", self.name)
                self.status = Status.OFF
                return True

            if rate_limit_cb is not None:
                await rate_limit_cb()
            await self.hass.services.async_call(
                "climate",
                "set_hvac_mode",
                {"entity_id": self.name, "hvac_mode": "off"},
                blocking=True,
            )
            self.status = Status.OFF
            return True
        except Exception as err:
            _LOGGER.error("Erreur lors de l'arrêt Heatzy %s : %s", self.name, err)
            return False


class SmartLoad(LoadInterface):
    """Thermostat local (Moes / Smart)."""

    async def async_start(
        self,
        *,
        preset_only: bool = False,
        rate_limit_cb: Callable[[], Any] | None = None,
    ) -> bool:
        try:
            await self.hass.services.async_call(
                "climate",
                "set_hvac_mode",
                {"entity_id": self.name, "hvac_mode": "heat"},
                blocking=True,
            )
            await self.hass.services.async_call(
                "climate",
                "set_preset_mode",
                {"entity_id": self.name, "preset_mode": "hold"},
                blocking=True,
            )
            self.status = Status.ON_HEAT
            return True
        except Exception as err:
            _LOGGER.error("Erreur lors de l'allumage Smart %s : %s", self.name, err)
            return False

    async def async_stop(
        self,
        *,
        rate_limit_cb: Callable[[], Any] | None = None,
    ) -> bool:
        try:
            await self.hass.services.async_call(
                "climate",
                "set_hvac_mode",
                {"entity_id": self.name, "hvac_mode": "off"},
                blocking=True,
            )
            self.status = Status.OFF
            return True
        except Exception as err:
            _LOGGER.error("Erreur lors de l'arrêt Smart %s : %s", self.name, err)
            return False


class SwitchLoad(LoadInterface):
    """Charge pilotée par switch."""

    def init_status(self) -> None:
        self.status = Status.OFF
        state_obj = self._get_state_obj(self.name)
        if state_obj is None or state_obj.state in (None, STATE_UNKNOWN, STATE_UNAVAILABLE):
            self.available = False
            raw = None if state_obj is None else state_obj.state
            _LOGGER.warning("Switch indisponible : %s (état=%s)", self.name, raw)
            return

        if state_obj.state == "off":
            self.status = Status.OFF
            return

        if not self.sensor:
            self.status = Status.ON_IDLE
            return

        sensor_obj = self._get_state_obj(self.sensor)
        power = safe_float(None if sensor_obj is None else sensor_obj.state)
        if power is None:
            _LOGGER.warning("Capteur de puissance indisponible pour %s (%s)", self.name, self.sensor)
            self.status = Status.ON_IDLE
        elif power > 0:
            self.status = Status.ON_HEAT
        else:
            self.status = Status.ON_IDLE

    async def async_start(
        self,
        *,
        preset_only: bool = False,
        rate_limit_cb: Callable[[], Any] | None = None,
    ) -> bool:
        try:
            await self.hass.services.async_call(
                "switch", "turn_on", {"entity_id": self.name}, blocking=True
            )
            self.status = Status.ON_HEAT
            return True
        except Exception as err:
            _LOGGER.error("Erreur lors de l'allumage Switch %s : %s", self.name, err)
            return False

    async def async_stop(
        self,
        *,
        rate_limit_cb: Callable[[], Any] | None = None,
    ) -> bool:
        try:
            await self.hass.services.async_call(
                "switch", "turn_off", {"entity_id": self.name}, blocking=True
            )
            self.status = Status.OFF
            return True
        except Exception as err:
            _LOGGER.error("Erreur lors de l'arrêt Switch %s : %s", self.name, err)
            return False


class NoStopAndStartSwitchLoad(SwitchLoad):
    """Switch surveillé (comptabilisé dans la conso) mais jamais coupé ni rallumé."""

    def is_enabled(self) -> bool:
        return False

    async def async_start(self, **kwargs: Any) -> bool:
        return False

    async def async_stop(self, **kwargs: Any) -> bool:
        return False


LOAD_CLASSES: dict[str, type[LoadInterface]] = {
    TYPE_MOES: SmartLoad,
    TYPE_SMART: SmartLoad,
    TYPE_HEATZY: HeatzyLoad,
    TYPE_TONGOU: NoStopAndStartSwitchLoad,
    TYPE_CAR: NoStopAndStartSwitchLoad,
}


def build_loads(devices: list[dict[str, Any]], hass: Any) -> list[LoadInterface]:
    """Instancie les objets LoadInterface à partir de la configuration."""
    loads: list[LoadInterface] = []
    for device in devices:
        try:
            dev_type = device["type"]
            load_cls = LOAD_CLASSES.get(dev_type)
            if load_cls is None:
                raise ValueError(f"Type d'équipement inconnu : {dev_type}")
            loads.append(load_cls(device, hass))
        except Exception as err:
            _LOGGER.error("Erreur à l'init de %s : %s", device.get("name"), err)
    return loads
