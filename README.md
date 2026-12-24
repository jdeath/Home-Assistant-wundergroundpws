# Home-Assistant-wundergroundpws

Forked from version 0.8.3 of cytech/home-assistant-wundergroundpws . No need for a API key!!


To add Wunderground to your installation, add the following to your `configuration.yaml` file:

```yaml
# Example configuration.yaml entry
sensor:
  - platform: wundergroundpws
       location: "Los Angles, California, USA"
       monitored_conditions:
         - temp
         - humidity
         - windSpeed
         - weather_1d
         - weather_1n
         - weather_2d
         - weather_2n
```        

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
