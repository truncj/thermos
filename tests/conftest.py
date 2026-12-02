import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# w1thermsensor loads 1-Wire kernel modules on import unless told not to.
os.environ.setdefault('W1THERMSENSOR_NO_KERNEL_MODULE', '1')


class FakeGPIO:
    """Minimal stand-in for RPi.GPIO so modules import off the Pi."""
    BCM, OUT, IN, LOW, HIGH, PUD_OFF = 'BCM', 'OUT', 'IN', 0, 1, 'PUD_OFF'
    mode = None
    pins = {}

    @classmethod
    def getmode(cls):
        return cls.mode

    @classmethod
    def setmode(cls, mode):
        cls.mode = mode

    @classmethod
    def setup(cls, pin, direction, initial=None, pull_up_down=None):
        cls.pins[pin] = initial

    @classmethod
    def output(cls, pin, value):
        cls.pins[pin] = value


try:
    import RPi.GPIO  # noqa: F401  (real hardware)
except (ImportError, RuntimeError):
    rpi = types.ModuleType('RPi')
    rpi.GPIO = FakeGPIO
    sys.modules['RPi'] = rpi
    sys.modules['RPi.GPIO'] = FakeGPIO
