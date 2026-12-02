# Thermos
## HomeKit Thermostat for Hydronic Heating Systems

Thermos is a HomeKit thermostat designed for multi-zone hydronic heating systems

## Benefits:
* You only need one Thermos to control all of your heating system's zone valves
* Much cheaper than using smart thermostats for every single zone/thermostat in your home
* No need to worry if you have a common wire in your wall or not.. Thermos can use your existing wires!

## Usage

`docker compose up -d`

## System Design

![thermos architecture](images/thermos_architecture.png)

## Sensor Wiring

![DS18B20 sensor wiring](images/sensor_wiring.svg)

The DS18B20 temperature sensors share a single 1-Wire data line to the Pi (GPIO17 above).
They run in parasite-power mode: each sensor's VDD is tied to GND, and the sensors draw
power from the data line through a 4.7 kΩ pull-up resistor. The pull-up is fed from GPIO22
rather than the Pi's 3.3V pin, so Thermos can switch the sensors off and on to reset them
when they return bad readings. Each sensor has a unique ID, which is the `temp_id` that
maps it to a zone in `config/config.json`.

## Release Notes

### December 2026

**More reliable heating**
* A bad temperature reading no longer switches a zone's heat on or off. Zones keep running
  on their last good reading through sensor glitches.
* If a zone's sensor stops responding for more than 10 minutes, that zone keeps heating to
  protect against frozen pipes. This can be changed with `FAILSAFE_HEAT` in `control.py`.
* A failed sensor reading now triggers a quick sensor reset right away. If a sensor stays
  broken, resets slow down so they don't disrupt the other zones.
* Heating relays start off at power-up and switch off when Thermos stops.

**Home app**
* New zones default to 70°F. Previously a new zone could default to 100°F.
* The Home app now shows when a zone is actively heating.
* Only Off and Heat modes are offered.
* Zones respond more quickly. Sensor reads no longer hold up HomeKit.

**Under the hood**
* Updated to Python 3.13 and current versions of all libraries, including security fixes.
* Redis updated to 7.4, which fixes a critical security vulnerability.
* New metrics: `sensor_reading_age_seconds` and `sensor_power_cycle_count`.
  `response_time` now measures actual elapsed time.

**Upgrading:** Existing HomeKit pairings carry over. Redis data and
`config/accessory.state` are converted to newer formats on first start, so back up
`redis-data/` and `config/accessory.state` before upgrading if you might want to go back.
