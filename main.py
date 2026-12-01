"""Thermos: HomeKit bridge exposing one Thermostat per hydronic heating zone."""
import json
import logging
import signal

import requests
from prometheus_client import start_http_server
from pyhap.accessory import Bridge
from pyhap.accessory_driver import AccessoryDriver
from RPi import GPIO
from w1thermsensor import ResetValueError, W1ThermSensor

from devices import Thermostat
from sensors import POWER_ON_RESET_C, REMOTE_TIMEOUT_S, SensorBus

logging.basicConfig(level=logging.INFO, format="[%(module)s] %(asctime)s %(message)s", datefmt='%Y-%m-%d %H:%M:%S')

# GPIO pin powering the 1-Wire temperature sensors, so they can be power cycled on errors.
VCC_PIN = 22

# Order matters: the bridge assigns HomeKit accessory IDs in this order, and
# changing it would scramble rooms and automations in the Home app.
ZONES = ['LivingRoom', 'SunRoom', 'Bedrooms', 'MasterBedroom', 'Downstairs', 'DownstairsBedrooms']


def read_local(sensor_id):
    try:
        return W1ThermSensor(sensor_id=sensor_id).get_temperature()
    except ResetValueError:
        # w1thermsensor raises instead of returning the 85C power-up value; hand the
        # value to SensorBus so it can tell "settling after a power cycle" from a failure.
        return POWER_ON_RESET_C


def fetch_remote(url):
    resp = requests.get(url, timeout=REMOTE_TIMEOUT_S)
    resp.raise_for_status()
    return resp.json()['temp_c']


def get_bridge(driver, bus, config):
    bridge = Bridge(driver, 'Bridge')
    for name in ZONES:
        bridge.add_accessory(Thermostat(driver, name, bus=bus, zone_config=config[name]))
    return bridge


def main():
    with open('config/config.json') as f:
        config = json.load(f)

    GPIO.setmode(GPIO.BCM)
    bus = SensorBus(GPIO, VCC_PIN, read_local=read_local, fetch_remote=fetch_remote)

    # Start the accessory on port 51826 & save the accessory.state to our custom path
    driver = AccessoryDriver(port=51826, persist_file='./config/accessory.state')
    driver.add_accessory(accessory=get_bridge(driver, bus, config))

    # Let the driver handle SIGTERM so it stops accessories (relays off) and advertising.
    signal.signal(signal.SIGTERM, driver.signal_handler)

    start_http_server(8080)  # Prometheus metrics
    bus.start()
    try:
        driver.start()
    finally:
        bus.stop()


if __name__ == '__main__':
    main()
