"""Constantes pour l'intégration Délestage Chauffage."""

DOMAIN = "delestage"
STORAGE_KEY = "delestage.state"
STORAGE_VERSION = 1

# Clés de configuration YAML
CONF_MAX_KW_ENTITY = "max_kw_entity"
CONF_POWER_SUM_ENTITY = "power_sum_entity"
CONF_ACTIVATION_ENTITY = "activation_entity"
CONF_DEVICES = "devices"
CONF_INTERVAL_SEC = "interval_sec"
CONF_HYSTERESIS_KW = "hysteresis_kw"
CONF_RELESTAGE_DELAY_SEC = "relestage_delay_sec"
CONF_CACHE_STATE_SEC = "cache_state_sec"
CONF_COOLDOWN_SEC = "cooldown_sec"
CONF_HEATZY_RATE_LIMIT_SEC = "heatzy_rate_limit_sec"
CONF_HEATZY_PRESET_ONLY_START = "heatzy_preset_only_start"
CONF_TEMP_GAP_WEIGHT = "temp_gap_weight"

CONF_DEVICE_NAME = "name"
CONF_DEVICE_TYPE = "type"
CONF_DEVICE_KW = "kw"
CONF_DEVICE_PRIORITY = "priority"
CONF_DEVICE_SENSOR = "sensor"

# Valeurs par défaut (identiques à delestage.py)
DEFAULT_INTERVAL_SEC = 60
DEFAULT_HYSTERESIS_KW = 0.5
DEFAULT_RELESTAGE_DELAY_SEC = 120
DEFAULT_CACHE_STATE_SEC = 90
DEFAULT_COOLDOWN_SEC = 300
DEFAULT_HEATZY_RATE_LIMIT_SEC = 1.5
DEFAULT_HEATZY_PRESET_ONLY_START = False
DEFAULT_TEMP_GAP_WEIGHT = 0.5

# Types d'équipements supportés
TYPE_MOES = "moes"
TYPE_SMART = "smart"
TYPE_HEATZY = "heatzy"
TYPE_TONGOU = "tongou"
TYPE_CAR = "car"

# États Home Assistant
STATE_UNKNOWN = "unknown"
STATE_UNAVAILABLE = "unavailable"

# Dispatcher / événements internes
SIGNAL_UPDATED = f"{DOMAIN}_updated"
