# Home-Assistant-wundergroundpws

Forked from version 0.8.3 of cytech/home-assistant-wundergroundpws . No need for a API key!!

Add the integration from the integration menu, add your location (City, State, Country). It will search the API for the location. Remove any sensors you do not need . Check against the weather underground website to be sure it is bringing in the correct forecast    

Then make a card in your home assistant to display:
```yaml
type: entity-filter
entities:
  - entity: sensor.wupws_weather_1d
  - entity: sensor.wupws_weather_1n
  - entity: sensor.wupws_weather_2d
  - entity: sensor.wupws_weather_2n
  - entity: sensor.wupws_weather_3d
  - entity: sensor.wupws_weather_3n
  - entity: sensor.wupws_weather_4d
  - entity: sensor.wupws_weather_4n
  - entity: sensor.wupws_weather_5d
  - entity: sensor.wupws_weather_5n
  - entity: sensor.wupws_weather_6d
  - entity: sensor.wupws_weather_6n
state_filter:
  - operator: '!='
    value: unknown
```
