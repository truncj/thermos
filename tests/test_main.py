from unittest import mock

from pyhap.loader import get_loader

import devices
import main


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
