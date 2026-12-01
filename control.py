"""Pure heating-control logic. No GPIO, HomeKit or network access, so it can be
unit-tested anywhere."""
import math
from typing import Optional, Tuple

# Turn on at target - HYSTERESIS_C, off at target + HYSTERESIS_C.
HYSTERESIS_C = 0.5

# Keep controlling a zone from its last good reading for this long. Short sensor
# glitches and bus power-cycles never change what a zone's heat is doing.
STALE_AFTER_S = 600

# What a zone does once it has had no good reading for STALE_AFTER_S.
# True = keep heating (protects pipes from freezing). Set False if you'd rather risk
# frozen pipes than an overheated zone.
FAILSAFE_HEAT = True

# Fallback target for a zone with no saved state: 21C ~= 70F.
# HomeKit temperatures are always Celsius; TemperatureDisplayUnits only changes
# what the Home app displays.
DEFAULT_TARGET_C = 21.0

HEAT_OFF = 0
HEAT_ON = 1


def heat_wanted(*, heat_requested: bool, relay_on: bool, current_c: Optional[float],
                target_c: float, reading_age_s: float,
                hysteresis: float = HYSTERESIS_C, stale_after: float = STALE_AFTER_S,
                failsafe_heat: bool = FAILSAFE_HEAT) -> Tuple[bool, str]:
    """Decide whether a zone's relay should be on. Returns (on, reason)."""
    if not heat_requested:
        return False, 'HEAT OFF - NOT REQUESTED'

    # reading_age_s is time since the last good reading, or since startup if there
    # hasn't been one yet, so a sensor that's dead at boot also gets the grace period.
    if not math.isfinite(reading_age_s) or reading_age_s > stale_after:
        action = 'HEAT ON' if failsafe_heat else 'HEAT OFF'
        return failsafe_heat, f'NO GOOD READING FOR OVER {stale_after:.0f}s - FAILSAFE {action}'

    if current_c is None:
        return relay_on, 'WAITING FOR FIRST READING'

    error = current_c - target_c
    if relay_on:
        if error >= hysteresis:
            return False, 'HEAT ON - TEMP IS ABOVE TOP THRESHOLD, TURNING OFF'
        return True, 'HEAT ON - TEMP IS BELOW TOP THRESHOLD, KEEPING ON'
    if error <= -hysteresis:
        return True, 'HEAT OFF - TEMP IS BELOW BOTTOM THRESHOLD, TURNING ON'
    return False, 'HEAT OFF - KEEPING OFF'
