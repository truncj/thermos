"""Exercises Thermostat against the real HAP-python library, with GPIO and Redis faked."""
import asyncio
import json
import time
from unittest import mock

import pytest
from pyhap.loader import get_loader

import devices
from devices import Thermostat
from sensors import Reading


class FakeRedis:
    def __init__(self, store):
        self.store = store

    def get(self, key):
        return self.store.get(key)

    def set(self, key, value):
        self.store[key] = value


class FakeBus:
    def __init__(self):
        self.readings = {}
        self.zones = []

    def register(self, zone):
        self.zones.append(zone)

    def last_good(self, name):
        return self.readings.get(name)


@pytest.fixture
def env(monkeypatch):
    store = {'LivingRoom': json.dumps({'relay_pin': 23, 'target_temp': 23.3, 'target_state': 1})}
    monkeypatch.setattr(devices.redis, 'Redis', lambda **kw: FakeRedis(store))
    gpio = devices.GPIO
    driver = mock.MagicMock()
    driver.loader = get_loader()
    return driver, FakeBus(), store, gpio


def make(env, name, relay_pin=23, **extra):
    driver, bus, _, _ = env
    cfg = dict(relay_pin=relay_pin, temp_pin=4, temp_id='id-' + name, **extra)
    return Thermostat(driver, name, bus=bus, zone_config=cfg)


def tick(acc):
    """Run one iteration of the interval-decorated run() body."""
    wrapper = Thermostat.__dict__['run']
    body = next(c.cell_contents for c in wrapper.__closure__
                if getattr(c.cell_contents, '__name__', '') == 'run')
    asyncio.run(body(acc))


def test_loads_saved_celsius_target(env):
    acc = make(env, 'LivingRoom')
    assert acc.target_temp.value == 23.3
    assert acc.target_state.value == 1


def test_new_zone_defaults_to_21c_heat_off_and_registers_sensor(env):
    _, bus, store, _ = env
    acc = make(env, 'NewZone', relay_pin=24, extra_sensor='http://t/temp')
    assert acc.target_temp.value == 21.0
    assert acc.target_state.value == 0
    assert json.loads(store['NewZone']) == {'target_temp': 21.0, 'target_state': 0}
    assert bus.zones[-1].extra_sensor == 'http://t/temp'


def test_only_off_and_heat_modes(env):
    acc = make(env, 'LivingRoom')
    with pytest.raises(ValueError):
        acc.target_state.set_value(2)  # Cool


def test_relay_and_homekit_state_follow_readings(env):
    _, bus, _, gpio = env
    acc = make(env, 'LivingRoom')
    assert acc.last_tick is None
    bus.readings['LivingRoom'] = Reading(20.0, time.monotonic(), 'x')
    tick(acc)
    assert acc.last_tick is not None  # heartbeat for the watchdog
    assert gpio.pins[23] == gpio.HIGH
    assert acc.current_state.value == 1
    assert acc.current_temp.value == 20.0

    bus.readings['LivingRoom'] = Reading(24.0, time.monotonic(), 'x')
    tick(acc)
    assert gpio.pins[23] == gpio.LOW
    assert acc.current_state.value == 0


def test_no_heat_flip_at_startup_before_first_reading(env):
    _, _, _, gpio = env
    acc = make(env, 'LivingRoom')  # Heat mode, no reading yet
    tick(acc)
    assert gpio.pins[23] == gpio.LOW


def test_failsafe_heats_when_sensor_dead_since_boot(env):
    _, _, _, gpio = env
    acc = make(env, 'LivingRoom')
    acc.started_at -= 3600
    tick(acc)
    assert gpio.pins[23] == gpio.HIGH


def test_failsafe_heats_when_sensor_dead(env):
    _, bus, _, gpio = env
    acc = make(env, 'LivingRoom')
    bus.readings['LivingRoom'] = Reading(24.0, time.monotonic() - 3600, 'x')
    tick(acc)
    assert gpio.pins[23] == gpio.HIGH


def test_stop_turns_relay_off(env):
    _, bus, _, gpio = env
    acc = make(env, 'LivingRoom')
    bus.readings['LivingRoom'] = Reading(20.0, time.monotonic(), 'x')
    tick(acc)
    acc.stop()
    assert gpio.pins[23] == gpio.LOW
