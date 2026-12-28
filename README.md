# Power load shedding (Home Assistant)

Intégration personnalisée Home Assistant pour piloter le délestage et le relestage de radiateurs électriques (Heatzy Onyx/Glow, Moes/Smart, switches surveillés).

## Fonctionnalités

- **Délestage optimal (Subset Sum)** : coupe la combinaison exacte de radiateurs qui minimise la puissance coupée en trop et le nombre de pièces impactées.
- **Relestage individuel et dynamique** : rallume un radiateur à la fois dès qu'une marge nette suffisante est stable pendant le délai configuré (sans rester bloqué sur un plus gros radiateur).
- **Pondération par température** : sacrifie d'abord les pièces les plus proches de (ou au-dessus de) leur consigne et protège/rallume d'abord les plus froides (`target_temp_high` / `target_temp_low` pour Heatzy, `temperature` pour Moes/Smart).
- **Protection cloud Heatzy** : évite le double appel `heat` + `comfort`, skip les appels redondants, cache optimiste entre deux synchronisations cloud, cooldown par radiateur et espacement entre requêtes (`heatzy_rate_limit_sec`).
- **Configuration 100 % dans l'UI** : assistant d'installation (`ConfigFlow`) et menu **Configurer** (`OptionsFlow`) pour gérer les paramètres globaux et la liste des équipements.
- **Persistance native** : état sauvegardé dans `.storage/powerloadshedding.state` via `Store` (survit aux redémarrages de Home Assistant).
- **Capteurs de suivi** :
  - `Délestage État` (`ok` / `N deleste(s)` + attributs détaillés)
  - `Délestage Conso Estimée` (kW)
  - `Délestage Marge Libre` (kW)

## Installation via HACS

1. Ouvrez **HACS → Intégrations** dans Home Assistant.
2. Cliquez sur le menu `⋮` en haut à droite → **Dépôts personnalisés**.
3. Ajoutez l'URL de ce dépôt GitHub avec la catégorie **Intégration**.
4. Recherchez **Délestage Chauffage** puis cliquez sur **Télécharger**.
5. Redémarrez Home Assistant.

### Installation manuelle

1. Copiez le dossier `custom_components/powerloadshedding` dans `/config/custom_components/powerloadshedding`.
2. Redémarrez Home Assistant.

## Configuration

1. Allez dans **Paramètres → Appareils et services → Ajouter une intégration**.
2. Recherchez **Délestage Chauffage**.
3. Renseignez :
   - **Entité de puissance max (kW)** (ex. `input_number.max_power`)
   - **Entité somme des puissances (W)** (optionnel, ex. `sensor.heater_power_sum`)
   - **Interrupteur d'activation** (optionnel, ex. `input_boolean.home_activation`)
   - Les paramètres de temporisation, hystérésis, cooldown et rate-limit.
4. Une fois l'intégration créée, cliquez sur **Configurer** pour :
   - ajouter vos radiateurs (`heatzy`, `moes`, `smart`, `tongou`, `car`),
   - modifier ou supprimer des équipements,
   - ajuster les paramètres globaux (rechargement automatique sans redémarrer HA).

## Types d'équipements supportés

| Type | Comportement |
|---|---|
| `heatzy` | Radiateur cloud Heatzy (Onyx / Glow) — lit `target_temp_high` (comfort) / `target_temp_low` (autres presets) |
| `moes` / `smart` | Thermostat local — lit `temperature`, pilote `heat` / `hold` |
| `tongou` / `car` | Switch surveillé via un capteur de puissance (comptabilisé, jamais coupé ni rallumé) |

## Service disponible

- `powerloadshedding.run` : force l'exécution immédiate d'un cycle de délestage/relestage (même si l'interrupteur d'activation est sur `off`).

## Avant publication sur GitHub

Pensez à remplacer les URLs et le pseudo GitHub dans [custom_components/powerloadshedding/manifest.json](custom_components/powerloadshedding/manifest.json) :
- `documentation`
- `issue_tracker`
- `codeowners`

## Tests unitaires

```bash
python3 -m unittest -v test_integration.py
```
