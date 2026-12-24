"""Async API client for Weather Underground."""

from __future__ import annotations

import asyncio
from typing import Any

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOCATION_SEARCH = "https://api.weather.com/v3/location/search"
_RESOURCECURRENT = "https://api.weather.com/v3/wx/observations/current"
_RESOURCEFORECAST = "https://api.weather.com/v3/wx/forecast/daily/5day"

# Weather Underground's public website key is required by these endpoints. It
# is embedded here, not requested in the integration configuration. The
# endpoints are not truly keyless when called without this key.
_WEBSITE_API_KEY = "f6d2efe5720d47ea92efe5720df7eaa8"


class WeatherUndergroundError(Exception):
    """Raised when Weather Underground cannot provide the requested data."""


class LocationNotFoundError(WeatherUndergroundError):
    """Raised when a location search returns no usable result."""


def _first_value(values: Any, default: Any = None) -> Any:
    """Return the first item from an API parallel-array field."""
    if isinstance(values, list) and values and values[0] is not None:
        return values[0]
    return default


class WUndergroundAPI:
    """Fetch location, current-condition, and forecast data asynchronously."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize the client with Home Assistant's shared HTTP session."""
        self._session = async_get_clientsession(hass)

    async def _async_get_json(
        self, url: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        """Fetch and validate one JSON response."""
        headers = {
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            "Referer": "https://www.wunderground.com/",
        }
        try:
            async with asyncio.timeout(10):
                async with self._session.get(
                    url, params=params, headers=headers
                ) as response:
                    if response.status >= 400:
                        detail = await response.text()
                        raise WeatherUndergroundError(
                            f"Weather API returned HTTP {response.status}: "
                            f"{detail[:300]}"
                        )
                    result = await response.json()
        except WeatherUndergroundError:
            raise
        except (asyncio.TimeoutError, aiohttp.ClientError, ValueError) as err:
            raise WeatherUndergroundError(
                f"Could not fetch Weather Underground data: {err}"
            ) from err

        if not isinstance(result, dict):
            raise WeatherUndergroundError(
                "Weather API returned a non-object response"
            )
        return result

    async def async_resolve_location(
        self, location: str, lang: str
    ) -> tuple[str, str]:
        """Resolve a location once and return its place ID and display label."""
        result = await self._async_get_json(
            _LOCATION_SEARCH,
            {
                "query": location,
                "language": lang,
                "format": "json",
                "apiKey": _WEBSITE_API_KEY,
            },
        )
        locations = result.get("location")
        if not isinstance(locations, dict):
            raise LocationNotFoundError(f"No location found for {location!r}")

        place_id = _first_value(locations.get("placeId"))
        if not place_id:
            raise LocationNotFoundError(
                f"No place ID found for {location!r}"
            )

        address = _first_value(locations.get("address"))
        name = _first_value(locations.get("displayName"), location)
        context = _first_value(locations.get("displayContext"))
        label = address or ", ".join(
            str(part) for part in (name, context) if part
        )
        return str(place_id), str(label or location)

    async def async_get_weather(
        self, place_id: str, unit_system_api: str, lang: str
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Fetch current conditions and a forecast using a cached place ID."""
        params = {
            "placeid": place_id,
            "units": unit_system_api,
            "language": lang,
            "format": "json",
            "apiKey": _WEBSITE_API_KEY,
        }
        current = await self._async_get_json(_RESOURCECURRENT, params)
        forecast = await self._async_get_json(_RESOURCEFORECAST, params)
        if not current or not forecast:
            raise WeatherUndergroundError("Empty current or forecast result")
        return current, forecast
