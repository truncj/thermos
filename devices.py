import json
import logging
import time

import redis
from RPi import GPIO
from pyhap.accessory import Accessory
from pyhap.const import CATEGORY_THERMOSTAT

import metrics
from control import DEFAULT_TARGET_C, HEAT_OFF, HEAT_ON, heat_wanted
from sensors import SensorBus, Zone

log = logging.getLogger(__name__)

# HomeKit only offers the modes this system actually supports.
HEAT_MODES = {'Off': HEAT_OFF, 'Heat': HEAT_ON}


class Thermostat(Accessory):
    category = CATEGORY_THERMOSTAT  # This is for the icon in the iOS Home app.

    def __init__(self, driver, display_name, *, bus: SensorBus, zone_config: dict, **kwargs):
        super().__init__(driver, display_name, **kwargs)
        self.bus = bus

        service = self.add_preload_service('Thermostat')
        # HomeKit values are always Celsius; this only sets the Home app's display unit.
        service.configure_char('TemperatureDisplayUnits', value=1)
        self.current_temp = service.get_characteristic('CurrentTemperature')
        self.target_temp = service.configure_char(
            'TargetTemperature', setter_callback=self.target_temp_changed)
        self.target_state = service.configure_char(
            'TargetHeatingCoolingState', valid_values=HEAT_MODES,
            setter_callback=self.target_state_changed)
        self.current_state = service.configure_char(
            'CurrentHeatingCoolingState', valid_values=HEAT_MODES)

        # Static config comes from config.json; only user settings are persisted.
        self.relay_pin = zone_config['relay_pin']
        self.temp_pin = zone_config['temp_pin']
        extra_sensor = zone_config.get('extra_sensor')
        if extra_sensor:
            log.info('%s uses extra sensor %s', display_name, extra_sensor)
        bus.register(Zone(display_name, zone_config['temp_id'], extra_sensor))

        if GPIO.getmode() is None:
            GPIO.setmode(GPIO.BCM)
        GPIO.setup(self.relay_pin, GPIO.OUT, initial=GPIO.LOW)
        GPIO.setup(self.temp_pin, GPIO.IN, pull_up_down=GPIO.PUD_OFF)
        self.relay_on = False

        self.r = redis.Redis(host='localhost', port=6379, password='', decode_responses=True)
        state = json.loads(self.r.get(display_name) or '{}')
        target_temp = state.get('target_temp', DEFAULT_TARGET_C)
        target_state = state.get('target_state', HEAT_OFF)
        if target_state not in HEAT_MODES.values():
            target_state = HEAT_OFF
        self.target_temp.set_value(target_temp, should_notify=False)
        self.target_state.set_value(target_state, should_notify=False)
        self._save(target_temp=self.target_temp.value, target_state=target_state)

        self.prev_status = ''
        self.started_at = time.monotonic()
        self.last_tick = None  # monotonic time of the last run(); checked by the watchdog

    def _save(self, **changes):
        state = json.loads(self.r.get(self.display_name) or '{}')
        state.update(changes)
        self.r.set(self.display_name, json.dumps(state))

    def target_state_changed(self, value):
        self._save(target_state=value)
        log.info('%s target state changed to %s', self.display_name, value)

    def target_temp_changed(self, value):
        self._save(target_temp=value)
        log.info('%s target temperature changed to %.1fC', self.display_name, value)

    def _set_relay(self, on: bool):
        GPIO.output(self.relay_pin, GPIO.HIGH if on else GPIO.LOW)
        self.relay_on = on
        state = HEAT_ON if on else HEAT_OFF
        if self.current_state.value != state:
            self.current_state.set_value(state)

    @Accessory.run_at_interval(3)
    async def run(self):
        """Non-blocking: sensor I/O happens on the SensorBus thread."""
        self.last_tick = time.monotonic()
        reading = self.bus.last_good(self.display_name)
        # Time since the last good reading, or since startup if there hasn't been one.
        age = time.monotonic() - (reading.at if reading else self.started_at)
        if reading:
            if self.current_temp.value != reading.value_c:
                self.current_temp.set_value(reading.value_c)
            metrics.reading_age_gauge.labels(room=self.display_name).set(age)

        on, status = heat_wanted(
            heat_requested=self.target_state.value == HEAT_ON,
            relay_on=self.relay_on,
            current_c=reading.value_c if reading else None,
            target_c=self.target_temp.value,
            reading_age_s=age,
        )
        self._set_relay(on)

        if status == self.prev_status:
            status = ''
        else:
            self.prev_status = status

        d = u"°"
        cf = round(9.0 / 5.0 * self.current_temp.value + 32, 2)
        tf = round(9.0 / 5.0 * self.target_temp.value + 32, 2)
        if reading:
            metrics.current_temp_gauge.labels(room=self.display_name, heat_status=self.target_state.value).set(cf)
        metrics.target_temp_gauge.labels(room=self.display_name, heat_status=self.target_state.value).set(tf)
        metrics.heat_status_gauge.labels(room=self.display_name).set(int(on))

        log.info(f'{self.display_name} (Current:{cf}{d}F Target:{tf}{d}F) {status}')

    def stop(self):
        """Leave the zone valve closed when the service stops."""
        self._set_relay(False)
        log.info('%s stopped, relay off', self.display_name)
