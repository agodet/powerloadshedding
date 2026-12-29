"""Tests unitaires pour l'intégration personnalisée custom_components/powerloadshedding."""

import asyncio
import os
import sys
import types
import unittest
from unittest.mock import patch


def _ensure_package_stub():
    """Évite d'exécuter __init__.py (qui importe homeassistant) hors HA."""
    pkg_root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "custom_components")
    integ_dir = os.path.join(pkg_root, "powerloadshedding")
    if "custom_components" not in sys.modules:
        cc = types.ModuleType("custom_components")
        cc.__path__ = [pkg_root]
        sys.modules["custom_components"] = cc
    if "custom_components.powerloadshedding" not in sys.modules:
        d = types.ModuleType("custom_components.powerloadshedding")
        d.__path__ = [integ_dir]
        sys.modules["custom_components.powerloadshedding"] = d


_ensure_package_stub()

from custom_components.powerloadshedding.models import Status, build_loads  # noqa: E402
from custom_components.powerloadshedding.scheduler import PowerLoadSheddingManager  # noqa: E402


class FakeStateObj:
    def __init__(self, state, attributes=None):
        self.state = state
        self.attributes = dict(attributes or {})


class FakeStates:
    def __init__(self):
        self._data = {}

    def set(self, entity_id, state, attributes=None):
        self._data[entity_id] = FakeStateObj(state, attributes)

    def get(self, entity_id):
        return self._data.get(entity_id)


class FakeServices:
    def __init__(self, states: FakeStates):
        self._states = states
        self.calls = []

    async def async_call(self, domain, service, service_data=None, blocking=False):
        data = dict(service_data or {})
        self.calls.append((domain, service, data))
        entity_id = data.get("entity_id")
        if domain == "climate" and entity_id:
            obj = self._states.get(entity_id)
            if obj is not None:
                if service == "set_hvac_mode":
                    obj.state = data["hvac_mode"]
                    if data["hvac_mode"] == "off":
                        obj.attributes["hvac_action"] = "idle"
                elif service == "set_preset_mode":
                    obj.attributes["preset_mode"] = data["preset_mode"]
        elif domain == "switch" and entity_id:
            obj = self._states.get(entity_id)
            if obj is not None:
                obj.state = "on" if service == "turn_on" else "off"


class FakeHass:
    def __init__(self):
        self.states = FakeStates()
        self.services = FakeServices(self.states)


class FakeStorage:
    def __init__(self, initial=None):
        self.data = initial
        self.save_count = 0

    async def async_load(self):
        return self.data

    async def async_save(self, data):
        self.data = data
        self.save_count += 1


class TestPowerLoadSheddingIntegration(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.hass = FakeHass()
        self.hass.states.set("input_boolean.home_activation", "on")
        self.hass.states.set("input_number.max_power", "4.3")

    def _add_climate(
        self,
        entity_id,
        kw,
        priority,
        *,
        rad_type="heatzy",
        mode="heat",
        preset="comfort",
        action="heating",
        target=20.0,
        current=18.0,
    ):
        attrs = {"preset_mode": preset, "hvac_action": action, "current_temperature": current}
        if rad_type == "heatzy":
            if preset == "comfort":
                attrs["target_temp_high"] = target
                attrs["target_temp_low"] = 17.0
            else:
                attrs["target_temp_high"] = 20.0
                attrs["target_temp_low"] = target
        else:
            attrs["temperature"] = target
        self.hass.states.set(entity_id, mode, attrs)
        return {"name": entity_id, "kw": kw, "priority": priority}

    async def test_subset_sum_coupe_au_plus_juste(self):
        devs = [
            self._add_climate("climate.rad_2000", 2.0, 2),
            self._add_climate("climate.rad_1500", 1.5, 2),
            self._add_climate("climate.rad_1000_a", 1.0, 2),
            self._add_climate("climate.rad_1000_b", 1.0, 2),
        ]
        mgr = PowerLoadSheddingManager(self.hass, devs, "input_number.max_power", hysteresis_kw=0.0)
        await mgr.async_run(now=1000.0)
        self.assertEqual(list(mgr.radiateurs_delestes.keys()), ["climate.rad_1500"])
        self.assertEqual(self.hass.states.get("climate.rad_1500").state, "off")
        self.assertEqual(self.hass.states.get("climate.rad_2000").state, "heat")

    async def test_heatzy_consignes_high_et_low(self):
        dev_comfort = self._add_climate(
            "climate.ch1", 1.0, 2, preset="comfort", target=20.5, current=19.0
        )
        dev_eco = self._add_climate(
            "climate.ch2", 1.0, 2, preset="eco", target=16.5, current=15.5
        )
        loads = build_loads([dev_comfort, dev_eco], self.hass)
        self.assertEqual(loads[0].target_temp, 20.5)
        self.assertEqual(loads[0].get_temp_gap(), 1.5)
        self.assertEqual(loads[1].target_temp, 16.5)
        self.assertEqual(loads[1].get_temp_gap(), 1.0)

    async def test_relestage_individuel_cooldown_et_persistance(self):
        devs = [
            self._add_climate("climate.actif", 4.9, 1, mode="heat", action="heating"),
            self._add_climate("climate.rad_2000", 2.0, 1, mode="off", action="idle"),
            self._add_climate("climate.rad_1000_old", 1.0, 2, mode="off", action="idle"),
            self._add_climate("climate.rad_1000_new", 1.0, 2, mode="off", action="idle"),
        ]
        self.hass.states.set("input_number.max_power", "6.0")
        storage = FakeStorage(
            {
                "radiateurs_delestes": {
                    "climate.rad_2000": 700.0,
                    "climate.rad_1000_old": 800.0,
                    "climate.rad_1000_new": 900.0,
                },
                "derniere_commande": {
                    "climate.rad_1000_old": 800.0,
                    "climate.rad_1000_new": 900.0,
                },
                "marge_disponible_depuis": None,
            }
        )
        mgr = PowerLoadSheddingManager(
            self.hass,
            devs,
            "input_number.max_power",
            activation_entity="input_boolean.home_activation",
            storage=storage,
            hysteresis_kw=0.0,
            relestage_delay_sec=120,
            cooldown_sec=300,
        )
        await mgr.async_load_state()
        self.assertEqual(len(mgr.radiateurs_delestes), 3)

        # t=1000 : rad_1000_old et new encore en cooldown (200s / 100s < 300s)
        await mgr.async_run(now=1000.0)
        self.assertIn("climate.rad_1000_old", mgr.radiateurs_delestes)

        # t=1100 : rad_1000_old sort du cooldown -> démarre le timer de stabilisation
        await mgr.async_run(now=1100.0)
        self.assertIn("climate.rad_1000_old", mgr.radiateurs_delestes)

        # t=1220 : 120s de marge stable -> rallume uniquement rad_1000_old
        await mgr.async_run(now=1220.0)
        self.assertNotIn("climate.rad_1000_old", mgr.radiateurs_delestes)
        self.assertIn("climate.rad_1000_new", mgr.radiateurs_delestes)
        self.assertIn("climate.rad_2000", mgr.radiateurs_delestes)
        self.assertEqual(self.hass.states.get("climate.rad_1000_old").state, "heat")
        self.assertGreaterEqual(storage.save_count, 2)

    async def test_heatzy_start_sans_double_appel_et_stop_idempotent(self):
        devs = [self._add_climate("climate.hz", 1.5, 2, mode="off", preset="comfort", action="idle")]
        loads = build_loads(devs, self.hass)
        self.assertTrue(await loads[0].async_stop())
        self.assertEqual(self.hass.services.calls, [])

        self.assertTrue(await loads[0].async_start())
        self.assertEqual(
            self.hass.services.calls,
            [("climate", "set_hvac_mode", {"entity_id": "climate.hz", "hvac_mode": "heat"})],
        )

    async def test_cache_optimiste_en_attente_synchro_cloud(self):
        devs = [self._add_climate("climate.hz", 1.5, 2, mode="heat", action="heating")]
        mgr = PowerLoadSheddingManager(
            self.hass, devs, "input_number.max_power", hysteresis_kw=0.0, cache_state_sec=90
        )
        self.hass.states.set("input_number.max_power", "0.5")
        await mgr.async_run(now=1000.0)
        self.assertEqual(mgr.radiateurs_delestes, {"climate.hz": 1000.0})

        # Simule un cloud lent : HA voit encore heating
        self.hass.states.set(
            "climate.hz",
            "heat",
            {"preset_mode": "comfort", "hvac_action": "heating", "target_temp_high": 20.0, "current_temperature": 18.0},
        )
        calls_before = len(self.hass.services.calls)
        await mgr.async_run(now=1030.0)
        self.assertEqual(len(self.hass.services.calls), calls_before)
        self.assertEqual(mgr.last_conso_kw, 0.0)

    async def test_rate_limit_heatzy_espace_appels(self):
        devs = [
            self._add_climate("climate.hz1", 1.0, 2),
            self._add_climate("climate.hz2", 1.0, 2),
        ]
        self.hass.states.set("input_number.max_power", "0.1")
        mgr = PowerLoadSheddingManager(
            self.hass, devs, "input_number.max_power", heatzy_rate_limit_sec=1.5
        )
        sleeps = []

        async def fake_sleep(sec):
            sleeps.append(sec)

        with patch("custom_components.powerloadshedding.scheduler.asyncio.sleep", side_effect=fake_sleep):
            await mgr.async_run(now=1000.0)

        self.assertEqual(len(sleeps), 1)
        self.assertAlmostEqual(sleeps[0], 1.5, places=2)

    async def test_activation_entity_off_ignore_cycle(self):
        self.hass.states.set("input_boolean.home_activation", "off")
        devs = [self._add_climate("climate.hz", 2.0, 2)]
        self.hass.states.set("input_number.max_power", "1.0")
        mgr = PowerLoadSheddingManager(
            self.hass,
            devs,
            "input_number.max_power",
            activation_entity="input_boolean.home_activation",
        )
        ran = await mgr.async_run(now=1000.0)
        self.assertFalse(ran)
        self.assertEqual(self.hass.states.get("climate.hz").state, "heat")

    async def test_temperature_sacrifie_piece_proche_consigne(self):
        devs = [
            self._add_climate("climate.froid", 1.5, 2, target=20.0, current=17.0),
            self._add_climate("climate.proche", 1.5, 2, target=20.0, current=19.8),
        ]
        self.hass.states.set("input_number.max_power", "1.8")
        mgr = PowerLoadSheddingManager(self.hass, devs, "input_number.max_power", hysteresis_kw=0.0)
        await mgr.async_run(now=1000.0)
        self.assertEqual(list(mgr.radiateurs_delestes.keys()), ["climate.proche"])

    async def test_switch_monitor_only_et_smart_preset_hold(self):
        self.hass.states.set("switch.voiture", "on")
        self.hass.states.set("sensor.voiture_power", "3000")
        self.hass.states.set(
            "climate.moes",
            "off",
            {"preset_modes": ["hold", "away"], "preset_mode": "away", "temperature": 19.0},
        )
        loads = build_loads(
            [
                {"name": "switch.voiture", "kw": 3.0, "priority": 1, "sensor": "sensor.voiture_power", "monitor_only": True},
                {"name": "climate.moes", "kw": 1.5, "priority": 2},
            ],
            self.hass,
        )
        self.assertTrue(loads[0].is_actif())
        self.assertFalse(loads[0].is_enabled())
        self.assertFalse(await loads[0].async_stop())

        self.assertTrue(await loads[1].async_start())
        self.assertEqual(
            self.hass.services.calls,
            [
                ("climate", "set_hvac_mode", {"entity_id": "climate.moes", "hvac_mode": "heat"}),
                ("climate", "set_preset_mode", {"entity_id": "climate.moes", "preset_mode": "hold"}),
            ],
        )

    async def test_max_target_temp_plafonne_sans_delestage(self):
        devs = [
            self._add_climate("climate.hz_trop_chaud", 1.5, 1, preset="comfort", target=22.0, current=19.0),
            self._add_climate("climate.hz_ok", 1.0, 2, preset="comfort", target=19.5, current=18.0),
            self._add_climate("climate.smart_trop_chaud", 1.0, 3, rad_type="smart", target=23.0, current=20.0),
        ]
        self.hass.states.set("input_number.max_power", "10.0")
        mgr = PowerLoadSheddingManager(
            self.hass,
            devs,
            "input_number.max_power",
            max_target_temp=20.0,
        )
        # t=1000 : dépassement détecté, mais délai par défaut de 30 min non écoulé
        await mgr.async_run(now=1000.0)
        self.assertEqual(self.hass.services.calls, [])

        # t=2799 (29m59s) : toujours avant 30 min
        await mgr.async_run(now=2799.0)
        self.assertEqual(self.hass.services.calls, [])

        # t=2800 (30m) : plafonnement appliqué
        await mgr.async_run(now=2800.0)
        self.assertEqual(
            self.hass.services.calls,
            [
                (
                    "climate",
                    "set_temperature",
                    {"entity_id": "climate.hz_trop_chaud", "target_temp_high": 20.0, "target_temp_low": 17.0},
                ),
                (
                    "climate",
                    "set_temperature",
                    {"entity_id": "climate.smart_trop_chaud", "temperature": 20.0},
                ),
            ],
        )


if __name__ == "__main__":
    unittest.main()
