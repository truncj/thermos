"""Thermos: HomeKit bridge exposing one Thermostat per hydronic heating zone."""
import json
import logging
import os
import signal
import threading
import time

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

# Exit if any zone's control loop hasn't run for this long, so Docker restarts us.
WATCHDOG_TIMEOUT_S = 120

log = logging.getLogger(__name__)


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


def stalled_zones(zones, now, started_at, timeout_s=WATCHDOG_TIMEOUT_S):
    """Names of zones whose control loop hasn't run within timeout_s (counting from
    startup for zones that have never run)."""
    return [z.display_name for z in zones
            if now - (z.last_tick if z.last_tick is not None else started_at) > timeout_s]


def start_watchdog(zones, timeout_s=WATCHDOG_TIMEOUT_S):
    """If HomeKit fails to start (e.g. network not up at boot) or a zone's loop dies,
    the process would keep running with relays unmanaged. Exit instead, so Docker's
    restart policy brings Thermos back; relays start off on restart."""
    started_at = time.monotonic()

    def watch():
        while True:
            time.sleep(15)
            stalled = stalled_zones(zones, time.monotonic(), started_at, timeout_s)
            if stalled:
                log.critical('control loop stalled for %s; exiting so Docker restarts thermos',
                             ', '.join(stalled))
                logging.shutdown()
                os._exit(1)

    threading.Thread(target=watch, name='watchdog', daemon=True).start()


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
    bridge = get_bridge(driver, bus, config)
    driver.add_accessory(accessory=bridge)

    # Let the driver handle SIGTERM so it stops accessories (relays off) and advertising.
    signal.signal(signal.SIGTERM, driver.signal_handler)

    start_http_server(8080)  # Prometheus metrics
    bus.start()
    start_watchdog(list(bridge.accessories.values()))
    try:
        driver.start()
    finally:
        bus.stop()


if __name__ == '__main__':
    main()
