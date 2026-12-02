# Thermos
## HomeKit Thermostat for Hydronic Heating Systems

Thermos is a HomeKit thermostat designed for multi-zone hydronic heating systems. One
Raspberry Pi reads a temperature sensor in each zone and switches that zone's valve on and
off, and every zone shows up as its own thermostat in the Home app.

## Benefits
* You only need one Thermos to control all of your heating system's zone valves
* Much cheaper than using smart thermostats for every single zone/thermostat in your home
* No need to worry about whether you have a common wire in your wall. Thermos can use your existing wires!

## Hardware Overview

![Thermos hardware: sensors, Raspberry Pi, relay board, zone valves](images/hardware_overview.svg)

A DS18B20 sensor in each zone reports the temperature to the Raspberry Pi. For each zone,
the Pi switches a relay that sends 24 V from the transformer to the zone valve (T1). When
the valve has opened, its end switch (T3) tells the boiler to fire.

## How It Works

![Thermos software: Home app, thermos, redis, prometheus, grafana](images/software_overview.svg)

Every few seconds Thermos reads each zone's temperature, compares it to the target you set
in the Home app, and switches the zone's relay on or off. Targets and modes are saved in
Redis so they survive restarts. Prometheus records temperatures and heating activity, and
Grafana graphs them.

![When a zone's heat turns on and off](images/zone_control.svg)

## What You Need
* A Raspberry Pi running Raspberry Pi OS, on your network
* A relay board with one relay per zone, wired to your zone valves (or zone controller)
* One DS18B20 temperature sensor per zone, plus a 4.7 kΩ resistor (see [Sensor Wiring](#sensor-wiring))
* Docker with Docker Compose v2 (`docker compose`)

## Setup

1. **Wire the sensors and relays.** Each zone needs a DS18B20 on a 1-Wire bus and a relay on
   its own GPIO pin. Thermos drives the relay pin high to call for heat.

2. **Turn on 1-Wire.** Add one line per sensor bus to `/boot/config.txt` and reboot:
   ```
   dtoverlay=w1-gpio,gpiopin=4
   dtoverlay=w1-gpio,gpiopin=17
   ```
   Each sensor then appears with its ID, for example `28-00000cb052ee`:
   ```bash
   ls /sys/bus/w1/devices
   ```
   To tell sensors apart, warm one in your hand and watch which reading changes:
   `cat /sys/bus/w1/devices/28-*/temperature` (thousandths of a °C).

3. **Install Docker**, following [Docker's instructions](https://docs.docker.com/engine/install/)
   for your OS. This includes Docker Compose v2.

4. **Get Thermos and configure your zones.**
   ```bash
   git clone https://github.com/truncj/thermos.git && cd thermos
   ```
   Create `config/config.json` as described in [Configuration](#configuration).

5. **Start it.**
   ```bash
   docker compose up -d
   ```

6. **Add it to the Home app.** On first start Thermos prints a HomeKit setup code and QR code:
   ```bash
   docker logs thermos
   ```
   In the Home app, tap **+ → Add Accessory** and scan the QR code or enter the code. Each
   zone appears as its own thermostat. The pairing is saved in `config/accessory.state`;
   keep that file, or you'll have to remove and re-add Thermos in the Home app.

## Configuration

`config/config.json` has one entry per zone:

```json
{
  "LivingRoom": {
    "relay_pin": 23,
    "temp_pin": 4,
    "temp_id": "00000cb119b4"
  },
  "Bedrooms": {
    "relay_pin": 12,
    "temp_pin": 4,
    "temp_id": "00000cb052ee",
    "extra_sensor": "http://temppi:3000/temp"
  }
}
```

| Field | Meaning |
|---|---|
| `relay_pin` | GPIO pin (BCM numbering) of the zone's relay |
| `temp_pin` | GPIO pin of the 1-Wire bus the zone's sensor is on |
| `temp_id` | The sensor's ID: its name under `/sys/bus/w1/devices` without the `28-` prefix |
| `extra_sensor` | Optional. URL of a networked sensor in the room, used instead of the wired sensor when it answers |

**Zone names** come from `ZONES` in `main.py`, and every name there needs an entry in
`config.json`. The order of `ZONES` sets each zone's HomeKit identity: add new zones at the
end, and don't reorder or rename existing ones, or rooms and automations in the Home app get
mixed up.

**Extra sensors** are useful when a zone's wired sensor is far from the room it heats. The
URL must start with `http://` and return JSON with the temperature in Celsius, for example
`{"temp_c": 21.5}`. If it doesn't answer within 3 seconds, Thermos uses the zone's wired
sensor for that reading.

**If a sensor fails:** Thermos keeps a zone running on its last good reading for up to 10
minutes. After that it keeps the zone heating, to protect against frozen pipes. To turn the
zone off instead, set `FAILSAFE_HEAT = False` in `control.py`.

## Sensor Wiring

![DS18B20 sensor wiring](images/sensor_wiring.svg)

The DS18B20 sensors on a bus share a single 1-Wire data line to the Pi. The diagram shows
the bus on GPIO17; Thermos can read several buses, set per zone with `temp_pin`. The sensors
run in parasite-power mode: each sensor's VDD is tied to GND, and the sensors draw power
from the data line through a 4.7 kΩ pull-up resistor. The pull-up is fed from GPIO22 rather
than the Pi's 3.3V pin, so Thermos can switch the sensors off and on to reset them when
they return bad readings. Each sensor has a unique ID, which is the `temp_id` that maps it
to a zone in `config/config.json`.

## Monitoring

| What | Where |
|---|---|
| Grafana dashboards | `http://<pi>:3000` |
| Prometheus | `http://<pi>:9090` |
| Thermos metrics | `http://<pi>:8080/metrics` |
| Thermos log | `docker logs thermos` |

Useful metrics, each labelled by `room`:
* `current_temperature`, `target_temperature`: in °F
* `heat_status`: 1 while the zone is calling for heat
* `sensor_reading_age_seconds`: how old the zone's last good reading is
* `reset_error_count_total`: failed readings; `sensor_power_cycle_count_total` (no
  `room` label) counts sensor resets

## Updating

```bash
./deploy/smoke-test.sh      # optional: check the new version against your setup first
./deploy/thermos-deploy.sh
```

`smoke-test.sh` only reads: it checks that the new version runs on your Pi, can read every
sensor, and accepts your config, saved settings and HomeKit pairing, without touching the
heating. `thermos-deploy.sh` switches to the new version and checks it's healthy; if it
isn't, it switches back automatically.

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
* If Thermos ever stops responding, it restarts itself automatically.

**Home app**
* New zones default to 70°F. Previously a new zone could default to 100°F.
* The Home app now shows when a zone is actively heating.
* Only Off and Heat modes are offered.
* Zones respond more quickly. Sensor reads no longer hold up HomeKit.

**Under the hood**
* Updated to Python 3.13 and current versions of all libraries, including security fixes.
* Redis updated to 7.4, which fixes a critical security vulnerability.
* Grafana updated to 13 and Prometheus to 3.
* Log files are now size-limited, so they can't fill the SD card.
* New metrics: `sensor_reading_age_seconds` and `sensor_power_cycle_count_total`.
  `response_time` now measures actual elapsed time.

**Upgrading:** Existing HomeKit pairings carry over. Redis data and
`config/accessory.state` are converted to newer formats on first start, so back up
`redis-data/` and `config/accessory.state` before upgrading if you might want to go back.
This release needs Docker Compose v2 (`docker compose`); the older `docker-compose` v1 can't
read the new `docker-compose.yml`.
