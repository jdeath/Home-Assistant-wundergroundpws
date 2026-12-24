"""
Support for WUndergroundPWS weather service.

For more details about this platform, please refer to the documentation at
https://github.com/cytech/Home-Assistant-wundergroundpws
"""
import asyncio
from datetime import timedelta
import logging
import re

import aiohttp
import async_timeout
import voluptuous as vol

from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType
from homeassistant.components import sensor
from homeassistant.components.sensor import PLATFORM_SCHEMA
from homeassistant.const import (
    ATTR_ATTRIBUTION,
    CONF_MONITORED_CONDITIONS,
    PERCENTAGE,
    UnitOfLength,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
    UnitOfVolumetricFlux,
)
from homeassistant.exceptions import PlatformNotReady
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import Throttle
import homeassistant.helpers.config_validation as cv
from homeassistant.util.unit_system import METRIC_SYSTEM

# import homeassistant.config as config

_LOCATION_SEARCH = 'https://api.weather.com/v3/location/search'
_RESOURCECURRENT = 'https://api.weather.com/v3/wx/observations/current'
_RESOURCEFORECAST = 'https://api.weather.com/v3/wx/forecast/daily/5day'
# Weather Underground's public website key is required by these endpoints.
# It is embedded here, not requested in the integration configuration. The
# endpoints are not truly keyless when called without this key.
_WEBSITE_API_KEY = 'f6d2efe5720d47ea92efe5720df7eaa8'
_LOGGER = logging.getLogger(__name__)

CONF_ATTRIBUTION = "Data provided by the WUnderground weather service"
CONF_LOCATION = 'location'
CONF_LANG = 'lang'

DEFAULT_LANG = 'en-US'

MIN_TIME_BETWEEN_UPDATES = timedelta(minutes=5)

TEMPUNIT = 0
LENGTHUNIT = 1
ALTITUDEUNIT = 2
SPEEDUNIT = 3
PRESSUREUNIT = 4
RATE = 5
PERCENTAGEUNIT = 6


def _first_value(values, default=None):
    """Return the first item from an API parallel-array field."""
    if isinstance(values, list) and values and values[0] is not None:
        return values[0]
    return default


# Helper classes for declaring sensor configurations

class WUSensorConfig:
    """WU Sensor Configuration.
    defines basic HA properties of the weather sensor and
    stores callbacks that can parse sensor values out of
    the json data received by WU API.
    """

    def __init__(self, friendly_name, feature, value,
                 unit_of_measurement=None, entity_picture=None,
                 icon="mdi:gauge", device_state_attributes=None,
                 device_class=None):
        """Constructor.
        Args:
            friendly_name (string|func): Friendly name
            feature (string): WU feature. See:
                https://docs.google.com/document/d/1eKCnKXI9xnoMGRRzOL1xPCBihNV2rOet08qpE_gArAY/edit
            value (function(WUndergroundData)): callback that
                extracts desired value from WUndergroundData object
            unit_of_measurement (string): unit of measurement
            entity_picture (string): value or callback returning
                URL of entity picture
            icon (string): icon name
            device_state_attributes (dict): dictionary of attributes,
                or callable that returns it
        """
        self.friendly_name = friendly_name
        self.unit_of_measurement = unit_of_measurement
        self.feature = feature
        self.value = value
        self.entity_picture = entity_picture
        self.icon = icon
        self.device_state_attributes = device_state_attributes or {}
        self.device_class = device_class


class WUCurrentConditionsSensorConfig(WUSensorConfig):
    """Helper for defining sensor configurations for current conditions."""

    def __init__(self, friendly_name, field, icon="mdi:gauge",
                 unit_of_measurement=None, device_class=None):
        """Constructor.

        Args:
            friendly_name (string|func): Friendly name of sensor
            field (string): Field name in the "observations[0][unit_system]"
                            dictionary.
            icon (string): icon name , if None sensor
                           will use current weather symbol
            unit_of_measurement (string): unit of measurement
        """
        super().__init__(
            friendly_name,
            "conditions",
            value=lambda wu: wu.data['observations'][0][wu.unit_system][field],
            icon=icon,
            unit_of_measurement=lambda wu: wu.units_of_measurement[unit_of_measurement],
            device_state_attributes={
                'date': lambda wu: wu.data['observations'][0][
                    'obsTimeLocal']
            },
            device_class=device_class
        )


class WUDailyTextForecastSensorConfig(WUSensorConfig):
    """Helper for defining sensor configurations for daily text forecasts."""

    def __init__(self, period):
        """Constructor.
        Args:
            period (int): forecast period number
        """
        super().__init__(
            friendly_name=lambda wu: wu.data['daypart'][0]['daypartName'][period],
            feature='forecast',
            value=lambda wu: wu.data['daypart'][0]['narrative'][period],
            entity_picture=lambda wu: '/local/wupws_icons/' + str(wu.data['daypart'][0]['iconCode'][period]) + '.png',
            device_state_attributes={
                'date': lambda wu: wu.data['observations'][0]['obsTimeLocal']
            }
        )


class WUDailySimpleForecastSensorConfig(WUSensorConfig):
    """Helper for defining sensor configurations for daily simpleforecasts."""

    def __init__(self, friendly_name, period, field,
                 unit_of_measurement=None, icon=None, device_class=None):
        """Constructor.

        Args:
            period (int): forecast period number
            field (string): field name to use as value
            unit_of_measurement (string): corresponding unit in home assistant
            title (string): friendly_name of the sensor
        """
        super().__init__(
            friendly_name=friendly_name,
            feature='forecast',
            value=(lambda wu: wu.data['daypart'][0][field][period]),
            unit_of_measurement=lambda wu: wu.units_of_measurement[unit_of_measurement],
            entity_picture=lambda wu: str(wu.data['daypart'][0]['iconCode'][period]) if not icon else None,
            icon=icon,
            device_state_attributes={
                'date': lambda wu: wu.data['observations'][0]['obsTimeLocal']
            },
            device_class=device_class
        )


# Declaration of supported WU sensors
# (see above helper classes for argument explanation)

SENSOR_TYPES = {
    # current
    'neighborhood': WUSensorConfig(
        'Neighborhood', 'observations',
        value=lambda wu: wu.data['observations'][0]['neighborhood'],
        icon="mdi:map-marker"),
    'obsTimeLocal': WUSensorConfig(
        'Local Observation Time', 'observations',
        value=lambda wu: wu.data['observations'][0]['obsTimeLocal'],
        icon="mdi:clock"),
    'humidity': WUSensorConfig(
        'Relative Humidity', 'observations',
        value=lambda wu: int(wu.data['observations'][0]['humidity'] or 0),
        unit_of_measurement='%',
        icon="mdi:water-percent",
        device_class="humidity"),
    'stationID': WUSensorConfig(
        'Station ID', 'observations',
        value=lambda wu: wu.data['observations'][0].get('stationID'),
        icon="mdi:home"),
    'solarRadiation': WUSensorConfig(
        'Solar Radiation', 'observations',
        value=lambda wu: wu.data['observations'][0].get('solarRadiation'),
        unit_of_measurement='w/m2',
        icon="mdi:weather-sunny"),
    'uv': WUSensorConfig(
        'UV', 'observations',
        value=lambda wu: str(wu.data['observations'][0]['uv']),
        unit_of_measurement='',
        icon="mdi:sunglasses", ),
    'winddir': WUSensorConfig(
        'Wind Direction', 'observations',
        value=lambda wu: int(wu.data['observations'][0]['winddir'] or 0),
        unit_of_measurement='\u00b0',
        icon="mdi:weather-windy"),
    'windDirectionName': WUSensorConfig(
        'Wind Direction', 'observations',
        value=lambda wu: wind_direction_to_friendly_name(int(wu.data['observations'][0]['winddir'] or -1)),
        unit_of_measurement='',
        icon="mdi:weather-windy"),
    'today_summary': WUSensorConfig(
        'Today Summary', 'observations',
        value=lambda wu: str(wu.data['narrative'][0]),
        unit_of_measurement='',
        icon="mdi:gauge"),
    # current conditions
    'elev': WUCurrentConditionsSensorConfig(
        'Elevation', 'elev', 'mdi:elevation-rise', ALTITUDEUNIT),
    'dewpt': WUCurrentConditionsSensorConfig(
        'Dewpoint', 'dewpt', 'mdi:water', TEMPUNIT),
    'heatIndex': WUCurrentConditionsSensorConfig(
        'Heat index', 'heatIndex', "mdi:thermometer", TEMPUNIT),
    'windChill': WUCurrentConditionsSensorConfig(
        'Wind chill', 'windChill', "mdi:thermometer", TEMPUNIT),
    'precipRate': WUCurrentConditionsSensorConfig(
        'Precipitation Rate', 'precipRate', "mdi:umbrella", RATE),
    'precipTotal': WUCurrentConditionsSensorConfig(
        'Precipitation Today', 'precipTotal', "mdi:umbrella", LENGTHUNIT),
    'pressure': WUCurrentConditionsSensorConfig(
        'Pressure', 'pressure', "mdi:gauge", PRESSUREUNIT,
        device_class="pressure"),
    'temp': WUCurrentConditionsSensorConfig(
        'Temperature', 'temp', "mdi:thermometer", TEMPUNIT,
        device_class="temperature"),
    'windGust': WUCurrentConditionsSensorConfig(
        'Wind Gust', 'windGust', "mdi:weather-windy", SPEEDUNIT),
    'windSpeed': WUCurrentConditionsSensorConfig(
        'Wind Speed', 'windSpeed', "mdi:weather-windy", SPEEDUNIT),
    # forecast
    'weather_1d': WUDailyTextForecastSensorConfig(0),
    'weather_1n': WUDailyTextForecastSensorConfig(1),
    'weather_2d': WUDailyTextForecastSensorConfig(2),
    'weather_2n': WUDailyTextForecastSensorConfig(3),
    'weather_3d': WUDailyTextForecastSensorConfig(4),
    'weather_3n': WUDailyTextForecastSensorConfig(5),
    'weather_4d': WUDailyTextForecastSensorConfig(6),
    'weather_4n': WUDailyTextForecastSensorConfig(7),
    'weather_5d': WUDailyTextForecastSensorConfig(8),
    'weather_5n': WUDailyTextForecastSensorConfig(9),
    'weather_6d': WUDailyTextForecastSensorConfig(10),
    'weather_6n': WUDailyTextForecastSensorConfig(11),
    'temp_high_1d': WUDailySimpleForecastSensorConfig(
        "High Temperature Today", 0, "temperature", TEMPUNIT,
        "mdi:thermometer", device_class="temperature"),
    'temp_high_2d': WUDailySimpleForecastSensorConfig(
        "High Temperature Tomorrow", 2, "temperature", TEMPUNIT,
        "mdi:thermometer", device_class="temperature"),
    'temp_high_3d': WUDailySimpleForecastSensorConfig(
        "High Temperature in 3 Days", 4, "temperature", TEMPUNIT,
        "mdi:thermometer", device_class="temperature"),
    'temp_high_4d': WUDailySimpleForecastSensorConfig(
        "High Temperature in 4 Days", 6, "temperature", TEMPUNIT,
        "mdi:thermometer", device_class="temperature"),
    'temp_high_5d': WUDailySimpleForecastSensorConfig(
        "High Temperature in 5 Days", 8, "temperature", TEMPUNIT,
        "mdi:thermometer", device_class="temperature"),
    'temp_low_1d': WUDailySimpleForecastSensorConfig(
        "Low Temperature Today", 1, "temperature", TEMPUNIT,
        "mdi:thermometer", device_class="temperature"),
    'temp_low_2d': WUDailySimpleForecastSensorConfig(
        "Low Temperature Tomorrow", 3, "temperature", TEMPUNIT,
        "mdi:thermometer", device_class="temperature"),
    'temp_low_3d': WUDailySimpleForecastSensorConfig(
        "Low Temperature in 3 Days", 5, "temperature", TEMPUNIT,
        "mdi:thermometer", device_class="temperature"),
    'temp_low_4d': WUDailySimpleForecastSensorConfig(
        "Low Temperature in 4 Days", 7, "temperature", TEMPUNIT,
        "mdi:thermometer", device_class="temperature"),
    'temp_low_5d': WUDailySimpleForecastSensorConfig(
        "Low Temperature in 5 Days", 9, "temperature", TEMPUNIT,
        "mdi:thermometer", device_class="temperature"),
    'wind_1d': WUDailySimpleForecastSensorConfig(
        "Avg. Wind Today", 0, "windSpeed", SPEEDUNIT,
        "mdi:weather-windy"),
    'wind_2d': WUDailySimpleForecastSensorConfig(
        "Avg. Wind Tomorrow", 2, "windSpeed", SPEEDUNIT,
        "mdi:weather-windy"),
    'wind_3d': WUDailySimpleForecastSensorConfig(
        "Avg. Wind in 3 Days", 4, "windSpeed", SPEEDUNIT,
        "mdi:weather-windy"),
    'wind_4d': WUDailySimpleForecastSensorConfig(
        "Avg. Wind in 4 Days", 6, "windSpeed", SPEEDUNIT,
        "mdi:weather-windy"),
    'wind_5d': WUDailySimpleForecastSensorConfig(
        "Avg. Wind in 5 Days", 8, "windSpeed", SPEEDUNIT,
        "mdi:weather-windy"),
    'precip_1d': WUDailySimpleForecastSensorConfig(
        "Precipitation Intensity Today", 0, 'qpf', LENGTHUNIT,
        "mdi:umbrella"),
    'precip_2d': WUDailySimpleForecastSensorConfig(
        "Precipitation Intensity Tomorrow", 2, 'qpf', LENGTHUNIT,
        "mdi:umbrella"),
    'precip_3d': WUDailySimpleForecastSensorConfig(
        "Precipitation Intensity in 3 Days", 4, 'qpf', LENGTHUNIT,
        "mdi:umbrella"),
    'precip_4d': WUDailySimpleForecastSensorConfig(
        "Precipitation Intensity in 4 Days", 6, 'qpf', LENGTHUNIT,
        "mdi:umbrella"),
    'precip_5d': WUDailySimpleForecastSensorConfig(
        "Precipitation Intensity in 5 Days", 8, 'qpf', LENGTHUNIT,
        "mdi:umbrella"),
    'precip_chance_1d': WUDailySimpleForecastSensorConfig(
        "Precipitation Probability Today", 0, "precipChance", PERCENTAGEUNIT,
        "mdi:umbrella"),
    'precip_chance_2d': WUDailySimpleForecastSensorConfig(
        "Precipitation Probability Tomorrow", 2, "precipChance", PERCENTAGEUNIT,
        "mdi:umbrella"),
    'precip_chance_3d': WUDailySimpleForecastSensorConfig(
        "Precipitation Probability in 3 Days", 4, "precipChance", PERCENTAGEUNIT,
        "mdi:umbrella"),
    'precip_chance_4d': WUDailySimpleForecastSensorConfig(
        "Precipitation Probability in 4 Days", 6, "precipChance", PERCENTAGEUNIT,
        "mdi:umbrella"),
    'precip_chance_5d': WUDailySimpleForecastSensorConfig(
        "Precipitation Probability in 5 Days", 8, "precipChance", PERCENTAGEUNIT,
        "mdi:umbrella"),
}

def wind_direction_to_friendly_name(argument):
    if (argument < 0):
        return ""
    if 348.75 <= argument or 11.25 > argument:
        return "N"
    if 11.25 <= argument < 33.75:
        return "NNE"
    if 33.75 <= argument < 56.25:
        return "NE"
    if 56.25 <= argument < 78.75:
        return "ENE"
    if 78.75 <= argument < 101.25:
        return "E"
    if 101.25 <= argument < 123.75:
        return "ESE"
    if 123.75 <= argument < 146.25:
        return "SE"
    if 146.25 <= argument < 168.75:
        return "SSE"
    if 168.75 <= argument < 191.25:
        return "S"
    if 191.25 <= argument < 213.75:
        return "SSW"
    if 213.75 <= argument < 236.25:
        return "SW"
    if 236.25 <= argument < 258.75:
        return "WSW"
    if 258.75 <= argument < 281.25:
        return "W"
    if 281.25 <= argument < 303.75:
        return "WNW"
    if 303.75 <= argument < 326.25:
        return "NW"
    if 326.25 <= argument < 348.75:
        return "NNW"
    return ""

# Language Supported Codes
LANG_CODES = [
    'ar-AE', 'az-AZ', 'bg-BG', 'bn-BD', 'bn-IN', 'bs-BA', 'ca-ES', 'cs-CZ', 'da-DK', 'de-DE', 'el-GR', 'en-GB', 'en-IN',
    'en-US', 'es-AR', 'es-ES', 'es-LA', 'es-MX', 'es-UN', 'es-US', 'et-EE', 'fa-IR', 'fi-FI', 'fr-CA', 'fr-FR', 'gu-IN',
    'he-IL', 'hi-IN', 'hr-HR', 'hu-HU', 'in-ID', 'is-IS', 'it-IT', 'iw-IL', 'ja-JP', 'jv-ID', 'ka-GE', 'kk-KZ', 'kn-IN',
    'ko-KR', 'lt-LT', 'lv-LV', 'mk-MK', 'mn-MN', 'ms-MY', 'nl-NL', 'no-NO', 'pl-PL', 'pt-BR', 'pt-PT', 'ro-RO', 'ru-RU',
    'si-LK', 'sk-SK', 'sl-SI', 'sq-AL', 'sr-BA', 'sr-ME', 'sr-RS', 'sv-SE', 'sw-KE', 'ta-IN', 'ta-LK', 'te-IN', 'tg-TJ',
    'th-TH', 'tk-TM', 'tl-PH', 'tr-TR', 'uk-UA', 'ur-PK', 'uz-UZ', 'vi-VN', 'zh-CN', 'zh-HK', 'zh-TW'
]

PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend({
    vol.Required(CONF_LOCATION): vol.All(cv.string, vol.Length(min=1)),
    vol.Optional(CONF_LANG, default=DEFAULT_LANG): vol.All(vol.In(LANG_CODES)),
    vol.Required(CONF_MONITORED_CONDITIONS):
        vol.All(cv.ensure_list, vol.Length(min=1), [vol.In(SENSOR_TYPES)])
})


async def async_setup_platform(hass: HomeAssistant, config: ConfigType,
                               async_add_entities, discovery_info=None):
    """Set up location-based WUnderground sensors."""
    location = config[CONF_LOCATION].strip()

    if hass.config.units is METRIC_SYSTEM:
        unit_system_api = 'm'
        unit_system = 'metric'
    else:
        unit_system_api = 'e'
        unit_system = 'imperial'

    rest = WUndergroundData(
        hass, location, unit_system_api, unit_system, config.get(CONF_LANG))

    try:
        await rest.async_resolve_location()
    except (ValueError, asyncio.TimeoutError, aiohttp.ClientError) as err:
        _LOGGER.error("Could not resolve WUnderground location %s: %s",
                      location, repr(err))
        raise PlatformNotReady

    sensors = []
    for variable in config[CONF_MONITORED_CONDITIONS]:
        sensors.append(WUndergroundSensor(hass, rest, variable,
                                          rest.place_id))

    await rest.async_update()
    if not rest.data:
        raise PlatformNotReady

    async_add_entities(sensors, True)


class WUndergroundSensor(Entity):
    """Implementing the WUnderground sensor."""

    def __init__(self, hass: HomeAssistant, rest, condition,
                 unique_id_base: str):
        """Initialize the sensor."""
        self.rest = rest
        self._condition = condition
        self._state = None
        self._attributes = {
            ATTR_ATTRIBUTION: CONF_ATTRIBUTION,
        }
        self._icon = None
        self._entity_picture = None
        self._unit_of_measurement = self._cfg_expand("unit_of_measurement")
        self.rest.request_feature(SENSOR_TYPES[condition].feature)
        # This is only the suggested entity id, it might get changed by
        # the entity registry later.
        self.entity_id = sensor.ENTITY_ID_FORMAT.format('wupws_' + condition)
        self._unique_id = "{},{}".format(unique_id_base, condition)
        self._device_class = self._cfg_expand("device_class")

    def _cfg_expand(self, what, default=None):
        """Parse and return sensor data."""
        cfg = SENSOR_TYPES[self._condition]
        val = getattr(cfg, what)
        if not callable(val):
            return val
        try:
            val = val(self.rest)
        except (KeyError, IndexError, TypeError, ValueError) as err:
            _LOGGER.warning("Failed to expand cfg from WU API."
                            " Condition: %s Attr: %s Error: %s",
                            self._condition, what, repr(err))
            val = default

        return val

    def _update_attrs(self):
        """Parse and update device state attributes."""
        attrs = self._cfg_expand("device_state_attributes", {})

        for (attr, callback) in attrs.items():
            if callable(callback):
                try:
                    self._attributes[attr] = callback(self.rest)
                except (KeyError, IndexError, TypeError, ValueError) as err:
                    _LOGGER.warning("Failed to update attrs from WU API."
                                    " Condition: %s Attr: %s Error: %s",
                                    self._condition, attr, repr(err))
            else:
                self._attributes[attr] = callback

    @property
    def name(self):
        """Return the name of the sensor."""
        return self._cfg_expand("friendly_name")

    @property
    def state(self):
        """Return the state of the sensor."""
        return self._state

    @property
    def extra_state_attributes(self):
        """Return the state attributes."""
        return self._attributes

    @property
    def icon(self):
        """Return icon."""
        return self._icon

    @property
    def entity_picture(self):
        """Return the entity picture."""
        return self._entity_picture

    @property
    def unit_of_measurement(self):
        """Return the units of measurement."""
        return self._unit_of_measurement

    @property
    def device_class(self):
        """Return the units of measurement."""
        return self._device_class

    async def async_update(self):
        """Update current conditions."""
        await self.rest.async_update()

        if not self.rest.data:
            # no data, return
            return

        self._state = self._cfg_expand("value")
        self._update_attrs()
        self._icon = self._cfg_expand("icon", super().icon)
        url = self._cfg_expand("entity_picture")
        if isinstance(url, str):
            self._entity_picture = re.sub(r'^http://', 'https://',
                                          url, flags=re.IGNORECASE)

    @property
    def unique_id(self) -> str:
        """Return a unique ID."""
        return self._unique_id


class WUndergroundData:
    """Get location-based current conditions and forecasts from WUnderground."""

    def __init__(self, hass, location, unit_system_api, unit_system, lang):
        """Initialize the data object for a configured location."""
        self._hass = hass
        self._location = location
        self._place_id = None
        self._location_label = location
        self._unit_system_api = unit_system_api
        self.unit_system = unit_system
        self.units_of_measurement = None
        self._lang = lang
        self._features = set()
        self.data = None
        self._session = async_get_clientsession(self._hass)

        if unit_system_api == 'm':
            self.units_of_measurement = (UnitOfTemperature.CELSIUS, UnitOfLength.MILLIMETERS, UnitOfLength.METERS, UnitOfSpeed.KILOMETERS_PER_HOUR,
                                         UnitOfPressure.MBAR, UnitOfVolumetricFlux.MILLIMETERS_PER_HOUR, PERCENTAGE)
        else:
            self.units_of_measurement = (UnitOfTemperature.FAHRENHEIT, UnitOfLength.INCHES, UnitOfLength.FEET, UnitOfSpeed.MILES_PER_HOUR,
                                         UnitOfPressure.INHG, UnitOfVolumetricFlux.INCHES_PER_HOUR, PERCENTAGE)

    @property
    def place_id(self):
        """Return the resolved Weather Underground place ID."""
        return self._place_id

    def request_feature(self, feature):
        """Register feature to be fetched from WU API."""
        self._features.add(feature)

    def _request_params(self):
        """Build parameters shared by current and forecast requests."""
        return {
            'placeid': self._place_id,
            'units': self._unit_system_api,
            'language': self._lang,
            'format': 'json',
            'apiKey': _WEBSITE_API_KEY,
        }

    async def _async_get_json(self, url, params):
        """Fetch and validate one JSON response."""
        headers = {
            'Accept': 'application/json',
            'Accept-Encoding': 'gzip',
            'Referer': 'https://www.wunderground.com/',
        }
        async with async_timeout.timeout(10):
            async with self._session.get(url, params=params, headers=headers) as response:
                if response.status >= 400:
                    detail = await response.text()
                    raise ValueError(
                        f'Weather API returned HTTP {response.status}: {detail[:300]}')
                result = await response.json()

        if not isinstance(result, dict):
            raise ValueError('Weather API returned a non-object response')
        return result

    async def async_resolve_location(self):
        """Resolve a city, address, or other location to a place ID."""
        if self._place_id is not None:
            return

        result = await self._async_get_json(_LOCATION_SEARCH, {
            'query': self._location,
            'language': self._lang,
            'format': 'json',
            'apiKey': _WEBSITE_API_KEY,
        })
        locations = result.get('location')
        if not isinstance(locations, dict):
            raise ValueError(f'No location found for {self._location!r}')

        place_id = _first_value(locations.get('placeId'))
        if not place_id:
            raise ValueError(f'No place ID found for {self._location!r}')
        self._place_id = str(place_id)

        address = _first_value(locations.get('address'))
        name = _first_value(locations.get('displayName'), self._location)
        context = _first_value(locations.get('displayContext'))
        self._location_label = address or ', '.join(
            part for part in (name, context) if part)

    def _normalize_current(self, current):
        """Adapt flat location observations to the legacy sensor mapping."""
        observation = {
            'neighborhood': self._location_label,
            'obsTimeLocal': current.get('validTimeLocal'),
            'humidity': current.get('relativeHumidity'),
            # The location-based observations endpoint has no PWS station ID,
            # solar radiation, or elevation fields.
            'stationID': None,
            'solarRadiation': None,
            'uv': current.get('uvIndex'),
            'winddir': current.get('windDirection'),
            self.unit_system: {
                'elev': None,
                'dewpt': current.get('temperatureDewPoint'),
                'heatIndex': current.get('temperatureHeatIndex'),
                'windChill': current.get('temperatureWindChill'),
                'precipRate': current.get('precip1Hour'),
                'precipTotal': current.get('precip24Hour'),
                'pressure': current.get('pressureAltimeter'),
                'temp': current.get('temperature'),
                'windGust': current.get('windGust'),
                'windSpeed': current.get('windSpeed'),
            },
        }
        return {'observations': [observation]}

    @Throttle(MIN_TIME_BETWEEN_UPDATES)
    async def async_update(self):
        """Get the latest location-based current and forecast data."""
        try:
            await self.async_resolve_location()
            params = self._request_params()
            result_current = await self._async_get_json(_RESOURCECURRENT, params)
            result_forecast = await self._async_get_json(_RESOURCEFORECAST, params)

            if not result_current or not result_forecast:
                raise ValueError('Empty current or forecast result')

            # Keep the daypart shape expected by the existing sensor configs.
            if isinstance(result_forecast.get('daypart'), dict):
                result_forecast['daypart'] = [result_forecast['daypart']]

            self.data = {
                **result_current,
                **result_forecast,
                **self._normalize_current(result_current),
            }
        except ValueError as err:
            _LOGGER.error("Check WUnderground API %s", err.args)
        except (asyncio.TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.error("Error fetching WUnderground data: %s", repr(err))
