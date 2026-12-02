from unittest import mock

from pyhap.loader import get_loader

import devices
import main


def test_watchdog_flags_zones_whose_loop_stopped():
    zone = lambda name, tick: mock.MagicMock(display_name=name, last_tick=tick)
    started = 1000.0
    zones = [zone('Ticking', 1290.0), zone('Stuck', 1100.0), zone('NeverRan', None)]

    # Shortly after startup nothing is flagged, even zones that haven't run yet.
    assert main.stalled_zones(zones[:1] + zones[2:], now=1060.0, started_at=started) == []
    # Later: the stuck loop and the one that never started are both flagged.
    assert main.stalled_zones(zones, now=1300.0, started_at=started) == ['Stuck', 'NeverRan']


def test_read_local_maps_reset_value_error_to_85c(monkeypatch):
    from w1thermsensor import ResetValueError
    from sensors import POWER_ON_RESET_C

    class Sensor:
        def __init__(self, sensor_id):
            self.sensor_id = sensor_id

        def get_temperature(self):
            raise ResetValueError(self.sensor_id)

    monkeypatch.setattr(main, 'W1ThermSensor', Sensor)
    assert main.read_local('abc') == POWER_ON_RESET_C


def test_bridge_has_every_zone_in_fixed_aid_order(monkeypatch):
    monkeypatch.setattr(devices.redis, 'Redis', lambda **kw: mock.MagicMock(get=lambda k: None))
    driver = mock.MagicMock()
    driver.loader = get_loader()
    config = {name: {'relay_pin': 10 + i, 'temp_pin': 4, 'temp_id': f'id{i}'}
              for i, name in enumerate(main.ZONES)}
    bus = mock.MagicMock()

    bridge = main.get_bridge(driver, bus, config)

    names = [bridge.accessories[aid].display_name for aid in sorted(bridge.accessories)]
    assert names == main.ZONES
    assert bus.register.call_count == len(main.ZONES)
