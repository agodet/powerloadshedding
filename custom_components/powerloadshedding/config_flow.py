"""Config Flow et Options Flow pour configurer Délestage Chauffage depuis l'UI."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_ACTIVATION_ENTITY,
    CONF_CACHE_STATE_SEC,
    CONF_COOLDOWN_SEC,
    CONF_DEVICE_KW,
    CONF_DEVICE_MONITOR_ONLY,
    CONF_DEVICE_NAME,
    CONF_DEVICE_PRIORITY,
    CONF_DEVICE_SENSOR,
    CONF_DEVICES,
    CONF_HEATZY_RATE_LIMIT_SEC,
    CONF_HYSTERESIS_KW,
    CONF_INTERVAL_SEC,
    CONF_MAX_KW_ENTITY,
    CONF_MAX_TARGET_TEMP,
    CONF_MAX_TARGET_TEMP_DELAY_MIN,
    CONF_POWER_SUM_ENTITY,
    CONF_RELESTAGE_DELAY_SEC,
    CONF_TEMP_GAP_WEIGHT,
    DEFAULT_CACHE_STATE_SEC,
    DEFAULT_COOLDOWN_SEC,
    DEFAULT_HEATZY_RATE_LIMIT_SEC,
    DEFAULT_HYSTERESIS_KW,
    DEFAULT_INTERVAL_SEC,
    DEFAULT_MAX_TARGET_TEMP,
    DEFAULT_MAX_TARGET_TEMP_DELAY_MIN,
    DEFAULT_RELESTAGE_DELAY_SEC,
    DEFAULT_TEMP_GAP_WEIGHT,
    DOMAIN,
)


def _build_settings_schema(defaults: dict[str, Any]) -> vol.Schema:
    max_temp_default = defaults.get(CONF_MAX_TARGET_TEMP, DEFAULT_MAX_TARGET_TEMP)
    fields: dict[Any, Any] = {
            vol.Required(
                CONF_MAX_KW_ENTITY, default=defaults.get(CONF_MAX_KW_ENTITY)
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["input_number", "number", "sensor"])
            ),
            vol.Optional(
                CONF_POWER_SUM_ENTITY, default=defaults.get(CONF_POWER_SUM_ENTITY)
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["sensor"])
            ),
            vol.Optional(
                CONF_ACTIVATION_ENTITY, default=defaults.get(CONF_ACTIVATION_ENTITY)
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["input_boolean", "switch"])
            ),
            vol.Required(
                CONF_INTERVAL_SEC,
                default=defaults.get(CONF_INTERVAL_SEC, DEFAULT_INTERVAL_SEC),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=10, max=600, step=10, mode="box", unit_of_measurement="s")
            ),
            vol.Required(
                CONF_HYSTERESIS_KW,
                default=defaults.get(CONF_HYSTERESIS_KW, DEFAULT_HYSTERESIS_KW),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0.0, max=5.0, step=0.05, mode="box", unit_of_measurement="kW")
            ),
            vol.Required(
                CONF_RELESTAGE_DELAY_SEC,
                default=defaults.get(CONF_RELESTAGE_DELAY_SEC, DEFAULT_RELESTAGE_DELAY_SEC),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=1800, step=10, mode="box", unit_of_measurement="s")
            ),
            vol.Required(
                CONF_COOLDOWN_SEC,
                default=defaults.get(CONF_COOLDOWN_SEC, DEFAULT_COOLDOWN_SEC),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=1800, step=10, mode="box", unit_of_measurement="s")
            ),
            vol.Required(
                CONF_CACHE_STATE_SEC,
                default=defaults.get(CONF_CACHE_STATE_SEC, DEFAULT_CACHE_STATE_SEC),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=600, step=10, mode="box", unit_of_measurement="s")
            ),
            vol.Required(
                CONF_HEATZY_RATE_LIMIT_SEC,
                default=defaults.get(CONF_HEATZY_RATE_LIMIT_SEC, DEFAULT_HEATZY_RATE_LIMIT_SEC),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0.0, max=10.0, step=0.1, mode="box", unit_of_measurement="s")
            ),
            vol.Required(
                CONF_TEMP_GAP_WEIGHT,
                default=defaults.get(CONF_TEMP_GAP_WEIGHT, DEFAULT_TEMP_GAP_WEIGHT),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0.0, max=5.0, step=0.1, mode="box")
            ),
    }
    max_temp_selector = selector.NumberSelector(
        selector.NumberSelectorConfig(min=5.0, max=30.0, step=0.5, mode="box", unit_of_measurement="°C")
    )
    if max_temp_default is not None:
        fields[vol.Optional(CONF_MAX_TARGET_TEMP, default=max_temp_default)] = max_temp_selector
    else:
        fields[vol.Optional(CONF_MAX_TARGET_TEMP)] = max_temp_selector
    fields[
        vol.Required(
            CONF_MAX_TARGET_TEMP_DELAY_MIN,
            default=defaults.get(
                CONF_MAX_TARGET_TEMP_DELAY_MIN, DEFAULT_MAX_TARGET_TEMP_DELAY_MIN
            ),
        )
    ] = selector.NumberSelector(
        selector.NumberSelectorConfig(min=0, max=240, step=1, mode="box", unit_of_measurement="min")
    )
    return vol.Schema(fields)


def _build_device_schema(defaults: dict[str, Any] | None = None, *, include_name: bool = True) -> vol.Schema:
    defaults = defaults or {}
    fields: dict[Any, Any] = {}
    if include_name:
        fields[vol.Required(CONF_DEVICE_NAME)] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain=["climate", "switch"])
        )
    fields[vol.Required(CONF_DEVICE_KW, default=defaults.get(CONF_DEVICE_KW, 1.0))] = (
        selector.NumberSelector(
            selector.NumberSelectorConfig(min=0.1, max=20.0, step=0.1, mode="box", unit_of_measurement="kW")
        )
    )
    sensor_default = defaults.get(CONF_DEVICE_SENSOR)
    if sensor_default:
        fields[vol.Optional(CONF_DEVICE_SENSOR, default=sensor_default)] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain=["sensor"])
        )
    else:
        fields[vol.Optional(CONF_DEVICE_SENSOR)] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain=["sensor"])
        )
    fields[
        vol.Optional(CONF_DEVICE_MONITOR_ONLY, default=defaults.get(CONF_DEVICE_MONITOR_ONLY, False))
    ] = selector.BooleanSelector()
    return vol.Schema(fields)


def _normalize_settings(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        CONF_MAX_KW_ENTITY: raw[CONF_MAX_KW_ENTITY],
        CONF_POWER_SUM_ENTITY: raw.get(CONF_POWER_SUM_ENTITY) or None,
        CONF_ACTIVATION_ENTITY: raw.get(CONF_ACTIVATION_ENTITY) or None,
        CONF_INTERVAL_SEC: int(raw.get(CONF_INTERVAL_SEC, DEFAULT_INTERVAL_SEC)),
        CONF_HYSTERESIS_KW: float(raw.get(CONF_HYSTERESIS_KW, DEFAULT_HYSTERESIS_KW)),
        CONF_RELESTAGE_DELAY_SEC: int(raw.get(CONF_RELESTAGE_DELAY_SEC, DEFAULT_RELESTAGE_DELAY_SEC)),
        CONF_COOLDOWN_SEC: int(raw.get(CONF_COOLDOWN_SEC, DEFAULT_COOLDOWN_SEC)),
        CONF_CACHE_STATE_SEC: int(raw.get(CONF_CACHE_STATE_SEC, DEFAULT_CACHE_STATE_SEC)),
        CONF_HEATZY_RATE_LIMIT_SEC: float(
            raw.get(CONF_HEATZY_RATE_LIMIT_SEC, DEFAULT_HEATZY_RATE_LIMIT_SEC)
        ),
        CONF_TEMP_GAP_WEIGHT: float(raw.get(CONF_TEMP_GAP_WEIGHT, DEFAULT_TEMP_GAP_WEIGHT)),
        CONF_MAX_TARGET_TEMP: (
            float(raw[CONF_MAX_TARGET_TEMP])
            if raw.get(CONF_MAX_TARGET_TEMP) is not None
            else None
        ),
        CONF_MAX_TARGET_TEMP_DELAY_MIN: int(
            raw.get(CONF_MAX_TARGET_TEMP_DELAY_MIN, DEFAULT_MAX_TARGET_TEMP_DELAY_MIN)
        ),
    }


def _ordered_devices(devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        (dict(d) for d in devices),
        key=lambda d: int(d.get(CONF_DEVICE_PRIORITY, 9999)),
    )


def _reindex_priorities(devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for idx, device in enumerate(devices, start=1):
        updated = dict(device)
        updated[CONF_DEVICE_PRIORITY] = idx
        result.append(updated)
    return result


def _normalize_device(name: str, raw: dict[str, Any], priority: int) -> dict[str, Any]:
    device: dict[str, Any] = {
        CONF_DEVICE_NAME: name,
        CONF_DEVICE_KW: float(raw[CONF_DEVICE_KW]),
        CONF_DEVICE_PRIORITY: int(priority),
        CONF_DEVICE_MONITOR_ONLY: bool(raw.get(CONF_DEVICE_MONITOR_ONLY, False)),
    }
    sensor = raw.get(CONF_DEVICE_SENSOR)
    if sensor:
        device[CONF_DEVICE_SENSOR] = sensor
    return device


class PowerLoadSheddingConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Assistant de configuration initiale de l'intégration."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()

        if user_input is not None:
            data = _normalize_settings(user_input)
            data[CONF_DEVICES] = []
            return self.async_create_entry(title="Délestage Chauffage", data=data)

        return self.async_show_form(
            step_id="user",
            data_schema=_build_settings_schema({}),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        return PowerLoadSheddingOptionsFlow(config_entry)


class PowerLoadSheddingOptionsFlow(config_entries.OptionsFlow):
    """Menu UI permettant de modifier les paramètres et gérer les équipements."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._entry = config_entry
        self._selected_device: str | None = None

    def _current_data(self) -> dict[str, Any]:
        merged = dict(self._entry.data)
        merged.update(self._entry.options)
        return merged

    def _save_options(self, data: dict[str, Any]):
        return self.async_create_entry(title="", data=data)

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        data = self._current_data()
        devices = list(data.get(CONF_DEVICES) or [])
        menu_options = ["settings", "add_device"]
        if devices:
            menu_options.extend(["edit_device", "remove_device"])
        if len(devices) > 1:
            menu_options.append("reorder_devices")
        return self.async_show_menu(step_id="init", menu_options=menu_options)

    async def async_step_settings(self, user_input: dict[str, Any] | None = None):
        data = self._current_data()
        if user_input is not None:
            updated = dict(data)
            updated.update(_normalize_settings(user_input))
            return self._save_options(updated)

        return self.async_show_form(
            step_id="settings",
            data_schema=_build_settings_schema(data),
        )

    async def async_step_add_device(self, user_input: dict[str, Any] | None = None):
        data = self._current_data()
        devices = list(data.get(CONF_DEVICES) or [])
        errors: dict[str, str] = {}

        if user_input is not None:
            name = user_input[CONF_DEVICE_NAME]
            if any(d[CONF_DEVICE_NAME] == name for d in devices):
                errors["base"] = "device_exists"
            else:
                ordered = _ordered_devices(devices)
                ordered.append(_normalize_device(name, user_input, len(ordered) + 1))
                updated = dict(data)
                updated[CONF_DEVICES] = _reindex_priorities(ordered)
                return self._save_options(updated)

        return self.async_show_form(
            step_id="add_device",
            data_schema=_build_device_schema(include_name=True),
            errors=errors,
        )

    async def async_step_edit_device(self, user_input: dict[str, Any] | None = None):
        data = self._current_data()
        devices = list(data.get(CONF_DEVICES) or [])
        names = [d[CONF_DEVICE_NAME] for d in devices]

        if user_input is not None:
            self._selected_device = user_input[CONF_DEVICE_NAME]
            return await self.async_step_edit_device_details()

        schema = vol.Schema(
            {
                vol.Required(CONF_DEVICE_NAME): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=names, mode="dropdown")
                )
            }
        )
        return self.async_show_form(step_id="edit_device", data_schema=schema)

    async def async_step_edit_device_details(self, user_input: dict[str, Any] | None = None):
        data = self._current_data()
        devices = list(data.get(CONF_DEVICES) or [])
        current = next((d for d in devices if d[CONF_DEVICE_NAME] == self._selected_device), None)
        if current is None:
            return self.async_abort(reason="device_not_found")

        if user_input is not None:
            new_devices = [
                _normalize_device(
                    self._selected_device,
                    user_input,
                    int(d.get(CONF_DEVICE_PRIORITY, idx)),
                )
                if d[CONF_DEVICE_NAME] == self._selected_device
                else d
                for idx, d in enumerate(devices, start=1)
            ]
            updated = dict(data)
            updated[CONF_DEVICES] = _reindex_priorities(_ordered_devices(new_devices))
            return self._save_options(updated)

        return self.async_show_form(
            step_id="edit_device_details",
            data_schema=_build_device_schema(current, include_name=False),
            description_placeholders={"device": self._selected_device or ""},
        )

    async def async_step_remove_device(self, user_input: dict[str, Any] | None = None):
        data = self._current_data()
        devices = list(data.get(CONF_DEVICES) or [])
        names = [d[CONF_DEVICE_NAME] for d in devices]

        if user_input is not None:
            to_remove = set(user_input.get("devices_to_remove") or [])
            remaining = [d for d in _ordered_devices(devices) if d[CONF_DEVICE_NAME] not in to_remove]
            updated = dict(data)
            updated[CONF_DEVICES] = _reindex_priorities(remaining)
            return self._save_options(updated)

        schema = vol.Schema(
            {
                vol.Required("devices_to_remove"): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=names, multiple=True, mode="list")
                )
            }
        )
        return self.async_show_form(step_id="remove_device", data_schema=schema)

    async def async_step_reorder_devices(self, user_input: dict[str, Any] | None = None):
        data = self._current_data()
        ordered = _ordered_devices(list(data.get(CONF_DEVICES) or []))
        if len(ordered) <= 1:
            return await self.async_step_init()

        if user_input is not None:
            name = user_input[CONF_DEVICE_NAME]
            target_idx = max(0, min(len(ordered) - 1, int(user_input["position"]) - 1))
            device = next((d for d in ordered if d[CONF_DEVICE_NAME] == name), None)
            if device is None:
                return self.async_abort(reason="device_not_found")
            ordered.remove(device)
            ordered.insert(target_idx, device)
            updated = dict(data)
            updated[CONF_DEVICES] = _reindex_priorities(ordered)
            return self._save_options(updated)

        names = [d[CONF_DEVICE_NAME] for d in ordered]
        order_text = "\n".join(f"{idx}. {name}" for idx, name in enumerate(names, start=1))
        schema = vol.Schema(
            {
                vol.Required(CONF_DEVICE_NAME): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=names, mode="dropdown")
                ),
                vol.Required("position", default=1): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=1, max=len(ordered), step=1, mode="box")
                ),
            }
        )
        return self.async_show_form(
            step_id="reorder_devices",
            data_schema=schema,
            description_placeholders={"order": order_text},
        )
