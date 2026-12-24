"""Config flow for the Wundergroundpws integration."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_MONITORED_CONDITIONS
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector

from .api import (
    LocationNotFoundError,
    WUndergroundAPI,
    WeatherUndergroundError,
)
from .const import (
    CONF_LANG,
    CONF_LOCATION,
    CONF_LOCATION_LABEL,
    CONF_PLACE_ID,
    DEFAULT_LANG,
    DOMAIN,
)
from .sensor import LANG_CODES, SENSOR_TYPES


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Wundergroundpws."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial location and sensor selection step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            location = user_input.get(CONF_LOCATION, "").strip()
            monitored_conditions = user_input.get(
                CONF_MONITORED_CONDITIONS, SENSOR_TYPES
            )
            if isinstance(monitored_conditions, str):
                monitored_conditions = [monitored_conditions]
            lang = user_input.get(CONF_LANG, DEFAULT_LANG)

            if not location:
                errors["base"] = "invalid_location"
            elif not monitored_conditions:
                errors["base"] = "invalid_sensors"
            else:
                try:
                    place_id, label = await WUndergroundAPI(
                        self.hass
                    ).async_resolve_location(location, lang)
                except LocationNotFoundError:
                    errors["base"] = "invalid_location"
                except WeatherUndergroundError:
                    errors["base"] = "cannot_connect"
                else:
                    await self.async_set_unique_id(place_id)
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(
                        title=label,
                        data={
                            CONF_LOCATION: location,
                            CONF_PLACE_ID: place_id,
                            CONF_LOCATION_LABEL: label,
                            CONF_LANG: lang,
                            CONF_MONITORED_CONDITIONS: list(
                                monitored_conditions
                            ),
                        },
                    )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_LOCATION): selector.TextSelector(),
                    vol.Required(
                        CONF_MONITORED_CONDITIONS,
                        default=list(SENSOR_TYPES),
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=list(SENSOR_TYPES),
                            multiple=True,
                        )
                    ),
                    vol.Optional(
                        CONF_LANG, default=DEFAULT_LANG
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(options=LANG_CODES)
                    ),
                }
            ),
            errors=errors,
        )
