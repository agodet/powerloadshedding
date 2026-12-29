"""Moteur de délestage (Subset Sum) et de relestage individuel dynamique."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from .const import (
    DEFAULT_CACHE_STATE_SEC,
    DEFAULT_COOLDOWN_SEC,
    DEFAULT_HEATZY_RATE_LIMIT_SEC,
    DEFAULT_HYSTERESIS_KW,
    DEFAULT_MAX_TARGET_TEMP,
    DEFAULT_MAX_TARGET_TEMP_DELAY_MIN,
    DEFAULT_RELESTAGE_DELAY_SEC,
    DEFAULT_TEMP_GAP_WEIGHT,
)
from .models import PowerLoad, Status, build_loads, round_kw, safe_float

_LOGGER = logging.getLogger(__name__)


def calculer_conso_actuelle(loads: list[PowerLoad]) -> float:
    """Somme des puissances des équipements actuellement actifs (en kW)."""
    return round_kw(sum(load.get_kw() for load in loads if load.is_actif()))


def trouver_meilleure_combinaison_powerloadshedding(
    candidats: list[PowerLoad],
    cible_kw: float,
    temp_gap_weight: float = DEFAULT_TEMP_GAP_WEIGHT,
) -> list[PowerLoad]:
    """
    Recherche exacte (Subset Sum avec élagage branch-and-bound) :
    optimise dans cet ordre :
      1. Dépassement minimal (total_kw - cible_kw au plus proche de 0).
      2. Nombre minimal de radiateurs coupés.
      3. Somme maximale des priorités effectives (sacrifie d'abord les pièces
         les moins prioritaires / les plus proches de leur consigne).
    """
    valides = [rad for rad in candidats if rad.get_kw() > 0]
    if not valides or cible_kw <= 0:
        return []

    total_disponible = round_kw(sum(rad.get_kw() for rad in valides))
    if total_disponible < cible_kw:
        return valides

    tries = sorted(
        valides,
        key=lambda r: (r.get_effective_priority(temp_gap_weight), r.get_kw(), r.get_name()),
        reverse=True,
    )
    n = len(tries)
    kws = [r.get_kw() for r in tries]
    prios = [r.get_effective_priority(temp_gap_weight) for r in tries]

    suffixe_kw = [0.0] * (n + 1)
    for i in range(n - 1, -1, -1):
        suffixe_kw[i] = round_kw(suffixe_kw[i + 1] + kws[i])

    meilleur_score: tuple[float, int, float] | None = None
    meilleure_combo: list[PowerLoad] = []
    combo_courante: list[PowerLoad] = []

    def explorer(idx: int, kw_courant: float, prio_courante: float) -> None:
        nonlocal meilleur_score, meilleure_combo

        if kw_courant >= cible_kw:
            overshoot = round_kw(kw_courant - cible_kw)
            score = (overshoot, len(combo_courante), round(-prio_courante, 3))
            if meilleur_score is None or score < meilleur_score:
                meilleur_score = score
                meilleure_combo = list(combo_courante)
            return

        if idx >= n or round_kw(kw_courant + suffixe_kw[idx]) < cible_kw:
            return

        combo_courante.append(tries[idx])
        explorer(idx + 1, round_kw(kw_courant + kws[idx]), prio_courante + prios[idx])
        combo_courante.pop()

        explorer(idx + 1, kw_courant, prio_courante)

    explorer(0, 0.0, 0.0)
    return meilleure_combo


class PowerLoadSheddingManager:
    """Orchestre le délestage, le relestage, le cache optimiste, le cooldown et la persistance."""

    def __init__(
        self,
        hass: Any,
        devices: list[dict[str, Any]],
        max_kw_entity: str,
        *,
        activation_entity: str | None = None,
        storage: Any | None = None,
        hysteresis_kw: float = DEFAULT_HYSTERESIS_KW,
        relestage_delay_sec: float = DEFAULT_RELESTAGE_DELAY_SEC,
        cache_state_sec: float = DEFAULT_CACHE_STATE_SEC,
        cooldown_sec: float = DEFAULT_COOLDOWN_SEC,
        heatzy_rate_limit_sec: float = DEFAULT_HEATZY_RATE_LIMIT_SEC,
        temp_gap_weight: float = DEFAULT_TEMP_GAP_WEIGHT,
        max_target_temp: float | None = DEFAULT_MAX_TARGET_TEMP,
        max_target_temp_delay_min: float = DEFAULT_MAX_TARGET_TEMP_DELAY_MIN,
    ) -> None:
        self.hass = hass
        self.devices = devices
        self.max_kw_entity = max_kw_entity
        self.activation_entity = activation_entity
        self.storage = storage

        self.hysteresis_kw = float(hysteresis_kw)
        self.relestage_delay_sec = float(relestage_delay_sec)
        self.cache_state_sec = float(cache_state_sec)
        self.cooldown_sec = float(cooldown_sec)
        self.heatzy_rate_limit_sec = float(heatzy_rate_limit_sec)
        self.temp_gap_weight = float(temp_gap_weight)
        self.max_target_temp = float(max_target_temp) if max_target_temp is not None else None
        self.max_target_temp_delay_min = float(max_target_temp_delay_min)

        # État persistant
        self.radiateurs_delestes: dict[str, float] = {}
        self.derniere_commande: dict[str, float] = {}
        self.marge_disponible_depuis: float | None = None
        self.max_temp_depassement_depuis: dict[str, float] = {}

        # État éphémère (RAM uniquement)
        self.dernier_ordre: dict[str, tuple[Status, float]] = {}
        self.dernier_appel_heatzy: float | None = None

        # Dernières métriques exposées aux capteurs
        self.last_conso_kw: float = 0.0
        self.last_limit_kw: float | None = None
        self.last_margin_kw: float | None = None

        self._lock = asyncio.Lock()
        self._last_snapshot: tuple[Any, ...] | None = None

    def _snapshot(self) -> tuple[Any, ...]:
        return (
            tuple(sorted(self.radiateurs_delestes.items())),
            tuple(sorted(self.derniere_commande.items())),
            self.marge_disponible_depuis,
            tuple(sorted(self.max_temp_depassement_depuis.items())),
        )

    async def async_load_state(self) -> None:
        if self.storage is None:
            self._last_snapshot = self._snapshot()
            return
        data = await self.storage.async_load()
        if data:
            self.radiateurs_delestes = {
                k: float(v)
                for k, v in (data.get("radiateurs_delestes") or {}).items()
                if safe_float(v) is not None
            }
            self.derniere_commande = {
                k: float(v)
                for k, v in (data.get("derniere_commande") or {}).items()
                if safe_float(v) is not None
            }
            self.marge_disponible_depuis = safe_float(data.get("marge_disponible_depuis"))
            self.max_temp_depassement_depuis = {
                k: float(v)
                for k, v in (data.get("max_temp_depassement_depuis") or {}).items()
                if safe_float(v) is not None
            }
            if self.radiateurs_delestes:
                _LOGGER.warning(
                    "État persistant restauré : %d radiateur(s) délesté(s).",
                    len(self.radiateurs_delestes),
                )
        self._last_snapshot = self._snapshot()

    async def async_save_state(self, *, force: bool = False) -> None:
        if self.storage is None:
            return
        snap = self._snapshot()
        if not force and snap == self._last_snapshot:
            return
        await self.storage.async_save(
            {
                "radiateurs_delestes": dict(self.radiateurs_delestes),
                "derniere_commande": dict(self.derniere_commande),
                "marge_disponible_depuis": self.marge_disponible_depuis,
                "max_temp_depassement_depuis": dict(self.max_temp_depassement_depuis),
            }
        )
        self._last_snapshot = snap

    def _record_command(self, entity_id: str, status: Status, now: float) -> None:
        self.dernier_ordre[entity_id] = (status, now)
        self.derniere_commande[entity_id] = now

    def _is_in_cooldown(self, entity_id: str, now: float) -> bool:
        if self.cooldown_sec <= 0:
            return False
        ts = self.derniere_commande.get(entity_id)
        return ts is not None and (now - ts) < self.cooldown_sec

    async def _rate_limit_heatzy(self, now: float | None = None) -> None:
        current = time.time() if now is None else now
        if self.dernier_appel_heatzy is not None and self.heatzy_rate_limit_sec > 0:
            elapsed = current - self.dernier_appel_heatzy
            if elapsed < self.heatzy_rate_limit_sec:
                wait_sec = self.heatzy_rate_limit_sec - elapsed
                _LOGGER.debug("Pause rate-limit Heatzy de %.2fs.", wait_sec)
                await asyncio.sleep(wait_sec)
                current = time.time()
        self.dernier_appel_heatzy = current

    def _apply_optimistic_cache(self, loads: list[PowerLoad], now: float) -> None:
        for load in loads:
            entry = self.dernier_ordre.get(load.get_name())
            if entry is None:
                continue
            cached_status, ts = entry
            if (now - ts) >= self.cache_state_sec:
                self.dernier_ordre.pop(load.get_name(), None)
                continue
            if (
                (cached_status == Status.OFF and load.status == Status.OFF)
                or (cached_status == Status.ON_HEAT and load.status in (Status.ON_HEAT, Status.ON_IDLE))
            ):
                self.dernier_ordre.pop(load.get_name(), None)
                continue
            _LOGGER.debug(
                "Cache optimiste appliqué pour %s : %s -> %s",
                load.get_name(),
                load.status.value,
                cached_status.value,
            )
            load.apply_optimistic_status(cached_status)

    def _is_active(self) -> bool:
        if not self.activation_entity:
            return True
        state_obj = self.hass.states.get(self.activation_entity)
        return state_obj is not None and state_obj.state == "on"

    async def async_run(self, *, now: float | None = None, force: bool = False) -> bool:
        """Exécute un cycle complet de délestage/relestage protégé par un verrou."""
        async with self._lock:
            if not force and not self._is_active():
                _LOGGER.debug("Délestage désactivé (%s != on).", self.activation_entity)
                return False

            current = time.time() if now is None else now
            limit_obj = self.hass.states.get(self.max_kw_entity)
            limite_kw = safe_float(None if limit_obj is None else limit_obj.state)
            if limite_kw is None or limite_kw <= 0:
                _LOGGER.error(
                    "Limite de puissance invalide pour %s : %s",
                    self.max_kw_entity,
                    None if limit_obj is None else limit_obj.state,
                )
                return False

            loads = build_loads(self.devices, self.hass)
            self._apply_optimistic_cache(loads, current)

            if self.max_target_temp is not None:
                await self._async_enforce_max_target_temp(loads, current)

            conso = calculer_conso_actuelle(loads)
            if conso > limite_kw:
                self.marge_disponible_depuis = None
                await self._async_delester(loads, limite_kw, current)
            else:
                await self._async_relester(loads, limite_kw, current)

            self.last_conso_kw = calculer_conso_actuelle(loads)
            self.last_limit_kw = limite_kw
            self.last_margin_kw = round_kw(limite_kw - self.last_conso_kw)

            await self.async_save_state()
            _LOGGER.debug(
                "Conso : %.2f kW / %.2f kW | Délestés : %s",
                self.last_conso_kw,
                limite_kw,
                ", ".join(sorted(self.radiateurs_delestes.keys())) or "aucun",
            )
            return True

    async def _async_enforce_max_target_temp(self, loads: list[PowerLoad], now: float) -> None:
        if self.max_target_temp is None:
            self.max_temp_depassement_depuis.clear()
            return
        delay_sec = max(0.0, self.max_target_temp_delay_min) * 60.0
        noms_existants = {load.get_name() for load in loads}
        self.max_temp_depassement_depuis = {
            k: v for k, v in self.max_temp_depassement_depuis.items() if k in noms_existants
        }

        for load in loads:
            name = load.get_name()
            if (
                load.is_switch
                or not load.available
                or load.monitor_only
                or load.target_temp is None
                or load.target_temp <= self.max_target_temp
            ):
                self.max_temp_depassement_depuis.pop(name, None)
                continue

            since = self.max_temp_depassement_depuis.setdefault(name, now)
            elapsed = max(0.0, now - since)
            if elapsed < delay_sec:
                _LOGGER.debug(
                    "Consigne > %.1f°C pour %s depuis %ds / %ds.",
                    self.max_target_temp,
                    name,
                    int(elapsed),
                    int(delay_sec),
                )
                continue

            if await load.async_enforce_max_target_temp(
                self.max_target_temp,
                rate_limit_cb=lambda: self._rate_limit_heatzy(now),
            ):
                self.max_temp_depassement_depuis.pop(name, None)

    async def _async_delester(self, loads: list[PowerLoad], limite_kw: float, now: float) -> None:
        conso = calculer_conso_actuelle(loads)
        a_delester = round_kw(conso - limite_kw)
        if a_delester <= 0:
            return

        _LOGGER.debug("SURCONSOMMATION de %.2f kW. Délestage requis.", a_delester)
        actifs_pilotables = [rad for rad in loads if rad.is_actif() and rad.is_enabled()]
        hors_cooldown = [rad for rad in actifs_pilotables if not self._is_in_cooldown(rad.get_name(), now)]

        if hors_cooldown and round_kw(sum(r.get_kw() for r in hors_cooldown)) >= a_delester:
            candidats = hors_cooldown
        else:
            if len(hors_cooldown) < len(actifs_pilotables):
                _LOGGER.debug("Cooldown ignoré car la puissance hors cooldown est insuffisante.")
            candidats = actifs_pilotables

        combinaison = trouver_meilleure_combinaison_powerloadshedding(
            candidats, a_delester, temp_gap_weight=self.temp_gap_weight
        )

        total_coupe = 0.0
        for rad in combinaison:
            if await rad.async_stop(rate_limit_cb=lambda: self._rate_limit_heatzy(now)):
                self.radiateurs_delestes[rad.get_name()] = now
                self._record_command(rad.get_name(), Status.OFF, now)
                total_coupe = round_kw(total_coupe + rad.get_kw())
                _LOGGER.warning("  -> Coupure de %s", rad.format_status(self.temp_gap_weight))

        if total_coupe < a_delester:
            _LOGGER.warning(
                "  -> Délestage insuffisant : %.2f kW coupés pour %.2f kW requis.",
                total_coupe,
                a_delester,
            )

    async def _async_relester(self, loads: list[PowerLoad], limite_kw: float, now: float) -> None:
        noms_existants = {rad.get_name() for rad in loads}
        restants = {
            rad.get_name(): self.radiateurs_delestes[rad.get_name()]
            for rad in loads
            if rad.get_name() in self.radiateurs_delestes and rad.is_inactif()
        }
        if len(restants) < len(set(self.radiateurs_delestes.keys()) & noms_existants):
            _LOGGER.debug("Certains radiateurs délestés ont été rallumés manuellement.")
        self.radiateurs_delestes = restants

        if not self.radiateurs_delestes:
            self.marge_disponible_depuis = None
            return

        conso = calculer_conso_actuelle(loads)
        marge_nette = round_kw(limite_kw - conso - self.hysteresis_kw)
        if marge_nette <= 0:
            self.marge_disponible_depuis = None
            _LOGGER.debug("Marge insuffisante (%.2f kW) pour relester.", marge_nette)
            return

        eligibles = [
            rad
            for rad in loads
            if rad.get_name() in self.radiateurs_delestes
            and rad.is_enabled()
            and rad.get_kw() <= marge_nette
            and not self._is_in_cooldown(rad.get_name(), now)
        ]
        if not eligibles:
            self.marge_disponible_depuis = None
            _LOGGER.debug(
                "Marge de %.2f kW insuffisante ou radiateurs en cooldown pour relester.",
                marge_nette,
            )
            return

        if self.marge_disponible_depuis is None:
            self.marge_disponible_depuis = now

        duree = max(0.0, now - self.marge_disponible_depuis)
        if duree < self.relestage_delay_sec:
            _LOGGER.debug(
                "Marge libre de %.2f kW disponible depuis %ds / %ds.",
                marge_nette,
                int(duree),
                int(self.relestage_delay_sec),
            )
            return

        eligibles_tries = sorted(
            eligibles,
            key=lambda rad: (
                rad.get_effective_priority(self.temp_gap_weight),
                self.radiateurs_delestes[rad.get_name()],
                rad.get_name(),
            ),
        )

        for rad in eligibles_tries:
            if await rad.async_start(
                rate_limit_cb=lambda: self._rate_limit_heatzy(now),
            ):
                attente = int(max(0, now - self.radiateurs_delestes[rad.get_name()]))
                self.radiateurs_delestes.pop(rad.get_name(), None)
                self._record_command(rad.get_name(), Status.ON_HEAT, now)
                self.marge_disponible_depuis = now
                _LOGGER.warning(
                    "  -> Réactivation de %s (en attente depuis %ds)",
                    rad.format_status(self.temp_gap_weight),
                    attente,
                )
                break
