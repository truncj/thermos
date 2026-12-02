import pytest

from control import DEFAULT_TARGET_C, STALE_AFTER_S, heat_wanted


def decide(**overrides):
    args = dict(heat_requested=True, relay_on=False, current_c=20.0, target_c=21.0, reading_age_s=3)
    args.update(overrides)
    return heat_wanted(**args)[0]


def test_default_target_is_celsius_within_homekit_range():
    assert 10 <= DEFAULT_TARGET_C <= 38
    assert round(DEFAULT_TARGET_C * 9 / 5 + 32) == 70


def test_off_when_not_requested_even_if_cold():
    assert decide(heat_requested=False, current_c=5.0) is False


@pytest.mark.parametrize('relay_on, current, expected', [
    (False, 20.6, False),  # within band, stays off
    (False, 20.5, True),   # at bottom threshold, turns on
    (True, 21.4, True),    # within band, stays on
    (True, 21.5, False),   # at top threshold, turns off
])
def test_hysteresis(relay_on, current, expected):
    assert decide(relay_on=relay_on, current_c=current) is expected


def test_keeps_heating_on_recent_last_good_reading():
    # A sensor glitch must not turn off a zone that is heating.
    assert decide(relay_on=True, current_c=20.0, reading_age_s=STALE_AFTER_S - 1) is True


@pytest.mark.parametrize('current, age', [(20.0, STALE_AFTER_S + 1), (None, float('inf'))])
def test_failsafe_when_no_good_reading(current, age):
    # Default: keep heating so pipes don't freeze while a sensor is dead.
    assert decide(relay_on=False, current_c=current, reading_age_s=age) is True
    assert heat_wanted(heat_requested=True, relay_on=True, current_c=current, target_c=21.0,
                       reading_age_s=age, failsafe_heat=False)[0] is False


@pytest.mark.parametrize('relay_on', [False, True])
def test_no_reading_yet_holds_relay_until_grace_period_ends(relay_on):
    # Just started, no reading yet: don't flip anything (no instant failsafe at boot).
    assert decide(relay_on=relay_on, current_c=None, reading_age_s=5) is relay_on
    # Dead since boot for longer than the grace period: failsafe applies.
    assert decide(relay_on=False, current_c=None, reading_age_s=STALE_AFTER_S + 1) is True


def test_failsafe_never_overrides_heat_off_mode():
    assert decide(heat_requested=False, current_c=None, reading_age_s=float('inf')) is False
