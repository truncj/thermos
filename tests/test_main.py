from unittest import mock

from pyhap.loader import get_loader

import devices
import main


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
