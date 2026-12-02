"""One background poller for every temperature sensor.

- Reads all zones once per interval on its own thread, so slow 1-Wire reads and
  HTTP requests never block the HomeKit event loop.
- Keeps each zone's last *good* reading; bad readings never reach the control logic.
- Owns the sensor-bus power pin. Any zone's failed read triggers an immediate power
  cycle, but cycles are coordinated (one per pass), wait for sensors to settle after
  power-up, and back off while a sensor stays broken, so a dead sensor can't keep
  knocking out the others.
"""
import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, Optional, Sequence

import metrics

log = logging.getLogger(__name__)

# Anything outside this range is a read error (e.g. -127C), not a real room temperature.
VALID_MIN_C = 0.0
VALID_MAX_C = 37.0

# A DS18B20 reports exactly 85C on its first conversion after power-up.
POWER_ON_RESET_C = 85.0

# After the sensors are powered (at startup, or after a power cycle), the kernel's
# 1-Wire driver needs time to rediscover them (it searches every ~10s). During this
# window failures are recorded but never trigger another power cycle, and 85C is
# ignored. GPIO22 starts low at boot, so this also covers sensors coming up for the
# first time.
SETTLE_AFTER_POWER_ON_S = 30.0

# Minimum wait between power cycles while failures continue; resets after a clean pass.
BACKOFF_S = (3, 30, 120, 600)

REMOTE_TIMEOUT_S = 3


@dataclass(frozen=True)
class Reading:
    value_c: float
    at: float  # time.monotonic()
    source: str


@dataclass(frozen=True)
class Zone:
    name: str
    sensor_id: str
    extra_sensor: Optional[str] = None


class SensorBus:
    def __init__(self, gpio, vcc_pin: int, read_local: Callable[[str], float],
                 fetch_remote: Callable[[str], float], interval_s: float = 3.0,
                 backoff_s: Sequence[float] = BACKOFF_S,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self._gpio = gpio
        self._vcc_pin = vcc_pin
        self._read_local = read_local
        self._fetch_remote = fetch_remote
        self._interval_s = interval_s
        self._backoff_s = tuple(backoff_s)
        self._clock = clock
        self._sleep = sleep

        self._zones = {}  # type: Dict[str, Zone]
        self._last_good = {}  # type: Dict[str, Reading]
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None  # type: Optional[threading.Thread]

        self._fail_streak = 0
        self._next_cycle_at = 0.0
        self._powered_at = clock()

        gpio.setup(vcc_pin, gpio.OUT, initial=gpio.HIGH)

    def register(self, zone: Zone) -> None:
        self._zones[zone.name] = zone

    def last_good(self, name: str) -> Optional[Reading]:
        with self._lock:
            return self._last_good.get(name)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name='sensor-bus', daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.poll_once()
            except Exception:  # never let the poller die
                log.exception('sensor poll failed')
            self._stop.wait(self._interval_s)

    def poll_once(self) -> None:
        failed = []
        settling = False
        for zone in list(self._zones.values()):
            start = time.perf_counter()
            result = self._read_zone(zone)
            metrics.response_time_gauge.labels(room=zone.name).set(time.perf_counter() - start)

            if isinstance(result, Reading):
                with self._lock:
                    self._last_good[zone.name] = result
            elif result == 'failed':
                failed.append(zone.name)
                metrics.reset_error_counter.labels(room=zone.name).inc()
            else:
                # Power-on value right after a cycle: not a failure, but not good either.
                settling = True

        if failed:
            self._maybe_power_cycle(failed)
        elif self._fail_streak and not settling:
            # Only a pass where every sensor read cleanly resets the backoff.
            log.info('all sensors reading normally again')
            self._fail_streak = 0
            self._next_cycle_at = 0.0

    def _read_zone(self, zone: Zone):
        if zone.extra_sensor:
            try:
                value = float(self._fetch_remote(zone.extra_sensor))
                if VALID_MIN_C <= value <= VALID_MAX_C:
                    return Reading(value, self._clock(), zone.extra_sensor)
                log.error('%s extra_sensor returned out-of-range %.2fC, using %s',
                          zone.name, value, zone.sensor_id)
            except Exception as error:
                log.error('%s extra_sensor unavailable, using %s - %s', zone.name, zone.sensor_id, error)

        try:
            value = float(self._read_local(zone.sensor_id))
        except Exception as error:
            log.error('%s sensor %s read failed - %r', zone.name, zone.sensor_id, error)
            return 'failed'

        now = self._clock()
        if value == POWER_ON_RESET_C and now - self._powered_at < SETTLE_AFTER_POWER_ON_S:
            log.info('%s sensor %s settling after power-up, ignoring 85C', zone.name, zone.sensor_id)
            return 'settling'
        if not VALID_MIN_C <= value <= VALID_MAX_C:
            log.error('%s sensor %s reading out of range (%.2fC)', zone.name, zone.sensor_id, value)
            return 'failed'
        return Reading(value, now, zone.sensor_id)

    def _maybe_power_cycle(self, failed) -> None:
        now = self._clock()
        if now < self._next_cycle_at:
            return
        if now - self._powered_at < SETTLE_AFTER_POWER_ON_S:
            return  # still coming up; give the 1-Wire driver time to find them
        wait = self._backoff_s[min(self._fail_streak, len(self._backoff_s) - 1)]
        self._fail_streak += 1
        self._next_cycle_at = now + wait
        log.error('power cycling sensors (failed: %s); next cycle no sooner than %ss',
                  ', '.join(failed), wait)
        metrics.power_cycle_counter.inc()
        self._gpio.output(self._vcc_pin, self._gpio.LOW)
        self._sleep(1)
        self._gpio.output(self._vcc_pin, self._gpio.HIGH)
        self._powered_at = self._clock()
