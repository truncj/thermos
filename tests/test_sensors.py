import pytest

from sensors import BACKOFF_S, SETTLE_AFTER_POWER_ON_S, SensorBus, Zone


class FakeGPIO:
    OUT, LOW, HIGH = 'out', 0, 1

    def __init__(self):
        self.writes = []

    def setup(self, pin, mode, initial=None):
        self.writes.append((pin, initial))

    def output(self, pin, value):
        self.writes.append((pin, value))

    def power_cycles(self):
        return sum(1 for w in self.writes if w == (22, self.LOW))


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def rig():
    gpio, clock, values, remote = FakeGPIO(), Clock(), {}, {}

    def read_local(sensor_id):
        v = values[sensor_id]
        if isinstance(v, Exception):
            raise v
        return v

    def fetch_remote(url):
        v = remote[url]
        if isinstance(v, Exception):
            raise v
        return v

    bus = SensorBus(gpio, 22, read_local, fetch_remote, clock=clock, sleep=lambda s: None)
    bus.register(Zone('Kids', 'a'))
    bus.register(Zone('Living', 'b'))
    clock.t += SETTLE_AFTER_POWER_ON_S + 1
    return bus, gpio, clock, values, remote


def test_no_power_cycle_while_sensors_come_up_at_boot():
    # GPIO22 starts low at boot; the 1-Wire driver needs time to find the sensors.
    gpio, clock = FakeGPIO(), Clock()

    def read_local(sensor_id):
        raise FileNotFoundError('not discovered yet')

    bus = SensorBus(gpio, 22, read_local, lambda url: None, clock=clock, sleep=lambda s: None)
    bus.register(Zone('Kids', 'a'))
    for _ in range(int(SETTLE_AFTER_POWER_ON_S // 3)):
        bus.poll_once()
        clock.t += 3
    assert gpio.power_cycles() == 0

    clock.t += 3
    bus.poll_once()  # still failing after the window: now it may cycle
    assert gpio.power_cycles() == 1


def test_good_readings_are_stored(rig):
    bus, gpio, clock, values, _ = rig
    values.update(a=20.0, b=21.0)
    bus.poll_once()
    assert bus.last_good('Kids').value_c == 20.0
    assert gpio.power_cycles() == 0


def test_single_bad_reading_cycles_immediately_and_keeps_last_good(rig):
    bus, gpio, clock, values, _ = rig
    values.update(a=20.0, b=21.0)
    bus.poll_once()
    values['a'] = -127.0
    clock.t += 3
    bus.poll_once()
    assert gpio.power_cycles() == 1
    assert bus.last_good('Kids').value_c == 20.0  # bad value never stored


def test_one_cycle_per_pass_when_several_zones_fail(rig):
    bus, gpio, _, values, _ = rig
    values.update(a=RuntimeError('crc'), b=-127.0)
    bus.poll_once()
    assert gpio.power_cycles() == 1


def test_persistent_failure_backs_off_then_resets(rig):
    bus, gpio, clock, values, _ = rig
    values.update(a=-127.0, b=21.0)
    cycle_times = []
    for _ in range(400):  # 20 minutes of 3s polls
        before = gpio.power_cycles()
        bus.poll_once()
        if gpio.power_cycles() > before:
            cycle_times.append(clock.t)
        clock.t += 3
    gaps = [b - a for a, b in zip(cycle_times, cycle_times[1:])]
    # Never sooner than the settle window, never later than the max backoff.
    assert min(gaps) >= SETTLE_AFTER_POWER_ON_S
    assert max(gaps) <= BACKOFF_S[-1] + 3
    assert len(cycle_times) < 10  # not every 3 seconds

    values['a'] = 20.0
    clock.t += SETTLE_AFTER_POWER_ON_S
    bus.poll_once()  # clean pass resets backoff
    values['a'] = -127.0
    clock.t += 3
    before = gpio.power_cycles()
    bus.poll_once()
    assert gpio.power_cycles() == before + 1


def test_85c_after_power_up_is_ignored_without_cycling(rig):
    bus, gpio, clock, values, _ = rig
    values.update(a=-127.0, b=21.0)
    bus.poll_once()  # cycle
    assert gpio.power_cycles() == 1
    values.update(a=85.0, b=85.0)
    clock.t += BACKOFF_S[0] + 1
    bus.poll_once()
    assert gpio.power_cycles() == 1
    assert bus.last_good('Living').value_c == 21.0


def test_sensor_alternating_settling_and_failing_still_backs_off(rig):
    # A broken sensor that reports 85C after each power-up, then fails again,
    # must not reset the backoff and get the bus cycled every few seconds.
    bus, gpio, clock, values, _ = rig
    values.update(b=21.0)
    for _ in range(200):  # 10 minutes of 3s polls
        recently_powered = clock.t - bus._powered_at < SETTLE_AFTER_POWER_ON_S
        values['a'] = 85.0 if recently_powered else -127.0
        bus.poll_once()
        clock.t += 3
    assert gpio.power_cycles() <= 5


def test_85c_long_after_power_up_is_a_failure(rig):
    bus, gpio, _, values, _ = rig
    values.update(a=85.0, b=21.0)
    bus.poll_once()
    assert gpio.power_cycles() == 1


def test_extra_sensor_falls_back_to_local_without_cycling(rig):
    bus, gpio, _, values, remote = rig
    bus.register(Zone('Bedrooms', 'c', 'http://temppi/temp'))
    values.update(a=20.0, b=21.0, c=19.5)
    remote['http://temppi/temp'] = ConnectionError('down')
    bus.poll_once()
    assert bus.last_good('Bedrooms').value_c == 19.5
    remote['http://temppi/temp'] = 22.5
    bus.poll_once()
    assert bus.last_good('Bedrooms').value_c == 22.5
    assert gpio.power_cycles() == 0
