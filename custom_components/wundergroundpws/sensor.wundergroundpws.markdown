# Wundergroundpws

The `wundergroundpws` platform provides location-based current conditions and
five-day forecasts from [Weather Underground](https://www.wunderground.com/).
It no longer uses a personal weather station (PWS) configuration.

## Configuration

This version is configured from the Home Assistant UI; the old YAML platform
setup has been removed.

1. Go to **Settings → Devices & services → Add integration → Wundergroundpws**.
2. Enter a city, address, or other location. There is no default location.
3. All sensors are selected by default; deselect any you do not want, and
   optionally choose a response language.

When you submit the config flow, the integration resolves the location once and
stores its place ID and display label in the config entry. Sensor updates use
that cached place ID and do not repeat the location search. If an entry is missing
cached location metadata, setup resolves it once and saves it for later setups.

The old `api_key`, `pws_id`, `numeric_precision`, `latitude`, and `longitude`
settings are not used by this version.

> **API-key note:** Weather Underground's API endpoints still require its public
> website key when called without credentials. This integration embeds the same
> website key used by `wunderground_forecast.py`, so you do not need to configure
> an API key yourself. It is not a genuinely keyless API.

Current conditions are location-based observations, not observations from a
personal weather station. The location-based endpoint does not provide the PWS
`stationID`, `solarRadiation`, or `elev` values, so those sensors are unavailable.

## Monitored conditions

The following condition names can be selected in the config flow.

### Current conditions

- `neighborhood`: resolved location name
- `obsTimeLocal`: local observation time
- `humidity`: relative humidity
- `stationID`: unavailable with location-based observations
- `solarRadiation`: unavailable with location-based observations
- `uv`: UV index
- `winddir`: wind direction in degrees
- `windDirectionName`: wind direction as a cardinal direction
- `today_summary`: current day forecast summary
- `elev`: unavailable with location-based observations
- `dewpt`: dew point
- `heatIndex`: heat index
- `windChill`: wind chill
- `precipRate`: precipitation for the last hour
- `precipTotal`: precipitation for the last 24 hours
- `pressure`: altimeter pressure
- `temp`: temperature
- `windGust`: wind gust
- `windSpeed`: wind speed

### Daily and nightly forecasts

Forecast sensors use `_1d` through `_5d` for days and `_1n` through `_5n` for
nights. For example:

- `weather_1d` and `weather_1n`: narrative and weather conditions for today
- `temp_high_1d`: today's high temperature
- `temp_low_1d`: today's low temperature
- `wind_1d`: average wind speed
- `precip_1d`: forecast precipitation amount
- `precip_chance_1d`: forecast precipitation probability

Replace the day number to select another forecast period, for example
`weather_3d`, `temp_high_4d`, or `precip_chance_5n`.

All conditions are updated every five minutes.
