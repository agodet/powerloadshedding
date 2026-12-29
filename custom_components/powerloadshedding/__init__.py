"""Intégration personnalisée Home Assistant : Délestage Chauffage (configurée via UI)."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import Event, HomeAssistant, ServiceCall
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)

from .const import (
    CONF_ACTIVATION_ENTITY,
    CONF_CACHE_STATE_SEC,
    CONF_COOLDOWN_SEC,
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
    SIGNAL_UPDATED,
)
from .models import safe_float
from .scheduler import PowerLoadSheddingManager
from .storage import PowerLoadSheddingStorage

_LOGGER = logging.getLogger(__name__)
PLATFORMS: list[Platform] = [Platform.SENSOR]


def _get_entry_config(entry: ConfigEntry) -> dict[str, Any]:
    conf = dict(entry.data)
    conf.update(entry.options)
    return conf


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Configure l'intégration à partir d'une entrée UI (ConfigEntry)."""
    conf = _get_entry_config(entry)
    storage = PowerLoadSheddingStorage(hass)
    manager = PowerLoadSheddingManager(
        hass,
        devices=list(conf.get(CONF_DEVICES) or []),
        max_kw_entity=conf[CONF_MAX_KW_ENTITY],
        activation_entity=conf.get(CONF_ACTIVATION_ENTITY),
        storage=storage,
        hysteresis_kw=conf.get(CONF_HYSTERESIS_KW, DEFAULT_HYSTERESIS_KW),
        relestage_delay_sec=conf.get(CONF_RELESTAGE_DELAY_SEC, DEFAULT_RELESTAGE_DELAY_SEC),
        cache_state_sec=conf.get(CONF_CACHE_STATE_SEC, DEFAULT_CACHE_STATE_SEC),
        cooldown_sec=conf.get(CONF_COOLDOWN_SEC, DEFAULT_COOLDOWN_SEC),
        heatzy_rate_limit_sec=conf.get(CONF_HEATZY_RATE_LIMIT_SEC, DEFAULT_HEATZY_RATE_LIMIT_SEC),
        temp_gap_weight=conf.get(CONF_TEMP_GAP_WEIGHT, DEFAULT_TEMP_GAP_WEIGHT),
        max_target_temp=conf.get(CONF_MAX_TARGET_TEMP, DEFAULT_MAX_TARGET_TEMP),
        max_target_temp_delay_min=conf.get(
            CONF_MAX_TARGET_TEMP_DELAY_MIN, DEFAULT_MAX_TARGET_TEMP_DELAY_MIN
        ),
    )
    await manager.async_load_state()

    unsubs: list[Any] = []
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "manager": manager,
        "unsubs": unsubs,
    }

    async def _run_and_notify(*, force: bool = False) -> None:
        await manager.async_run(force=force)
        async_dispatcher_send(hass, SIGNAL_UPDATED)

    # 1. Tick périodique (indispensable pour faire avancer le timer de relestage)
    interval_sec = max(10, int(conf.get(CONF_INTERVAL_SEC, DEFAULT_INTERVAL_SEC)))

    async def _on_interval(_now: Any) -> None:
        await _run_and_notify()

    unsubs.append(async_track_time_interval(hass, _on_interval, timedelta(seconds=interval_sec)))

    # 2. Réaction immédiate sur changement de la limite max
    async def _on_limit_change(_event: Event) -> None:
        await _run_and_notify()

    unsubs.append(
        async_track_state_change_event(hass, [conf[CONF_MAX_KW_ENTITY]], _on_limit_change)
    )

    # 3. Réaction immédiate en cas de dépassement sur power_sum_entity (en Watts)
    power_sum_entity = conf.get(CONF_POWER_SUM_ENTITY)
    if power_sum_entity:

        async def _on_power_sum_change(event: Event) -> None:
            new_state = event.data.get("new_state")
            limit_state = hass.states.get(conf[CONF_MAX_KW_ENTITY])
            power_w = safe_float(None if new_state is None else new_state.state)
            limit_kw = safe_float(None if limit_state is None else limit_state.state)
            if power_w is not None and limit_kw is not None and power_w > limit_kw * 1000:
                await _run_and_notify()

        unsubs.append(
            async_track_state_change_event(hass, [power_sum_entity], _on_power_sum_change)
        )

    # 4. Recharge automatique quand l'utilisateur sauvegarde dans l'UI (OptionsFlow)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    # 5. Service manuel powerloadshedding.run (enregistré une seule fois)
    if not hass.services.has_service(DOMAIN, "run"):

        async def _handle_run_service(_call: ServiceCall) -> None:
            for item in hass.data.get(DOMAIN, {}).values():
                await item["manager"].async_run(force=True)
            async_dispatcher_send(hass, SIGNAL_UPDATED)

        hass.services.async_register(DOMAIN, "run", _handle_run_service)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    _LOGGER.info(
        "Intégration %s initialisée via UI (%d équipement(s), intervalle=%ds).",
        DOMAIN,
        len(manager.devices),
        interval_sec,
    )
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Recharge proprement l'intégration après modification dans l'UI."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Décharge proprement les listeners et plateformes."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    data = hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    if data:
        for unsub in data["unsubs"]:
            unsub()
    if not hass.data.get(DOMAIN) and hass.services.has_service(DOMAIN, "run"):
        hass.services.async_remove(DOMAIN, "run")
    return unload_ok
