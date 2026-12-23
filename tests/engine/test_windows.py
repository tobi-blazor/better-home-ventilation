"""Window hints (BHV-70…74, docs/spec/08-windows.md)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from engine.models import (
    ClearNotification,
    ControllerState,
    ControlSwitchCommand,
    NotificationTag,
    Notify,
    NotifyKind,
    Options,
    OverrideSafetyCommand,
    Reason,
    Season,
    Source,
    WarningSource,
    WindowHint,
    WindowNotice,
    WindowReason,
)
from engine.serialize import migrate_store_data, state_from_dict, state_to_dict

from .helpers import CO2_A, HUM_A, HUM_B, PRESENCE, Sim, make_options, running_state

OUT_T = "sensor.outdoor_temperature"
OUT_H = "sensor.outdoor_humidity"
IN_T = "sensor.living_room_temperature"
SEASON = "input_boolean.summer"
WINDOW = "binary_sensor.living_room_window"
WINDOW_2 = "binary_sensor.bedroom_window"
ALARM = "alarm_control_panel.home"
RAIN = "binary_sensor.rain"
SMOKE = "binary_sensor.smoke"
DAY = datetime(2026, 7, 15, 14, 0, tzinfo=UTC)
NIGHT = datetime(2026, 7, 15, 23, 0, tzinfo=UTC)

Shown = tuple[WindowHint, WindowReason | None]
NONE: Shown = (WindowHint.NONE, None)


def window_options(*remove: str, **overrides: Any) -> Options:
    """Return options with every input of the window hints."""
    values = {
        "window_hints_enabled": True,
        "window_sensors": [WINDOW, WINDOW_2],
        "window_alarm_entity": ALARM,
        "window_block_entity": RAIN,
        "season_entity": SEASON,
        "outdoor_temperature_sensor": OUT_T,
        "outdoor_humidity_sensor": OUT_H,
        "indoor_temperature_sensors": [IN_T],
        **overrides,
    }
    return make_options(**{k: v for k, v in values.items() if k not in remove})


class WindowSim(Sim):
    """A comfortable summer day with closed windows: no hint.

    Indoor 22 °C / 45 % (dew point 9.5 °C), outdoor 22 °C / 40 % (7.8 °C).
    """

    def __init__(self, options: Options | None = None, **kwargs: Any) -> None:
        """Set up the house."""
        values = {
            SEASON: "on",
            OUT_T: "22",
            OUT_H: "40",
            IN_T: "22",
            WINDOW: "off",
            WINDOW_2: "off",
            ALARM: "disarmed",
            RAIN: "off",
            **kwargs.pop("values", {}),
        }
        kwargs.setdefault("now", DAY)
        kwargs.setdefault(
            "state", running_state(last_write=kwargs["now"] - timedelta(hours=1))
        )
        super().__init__(options or window_options(), values=values, **kwargs)
        self.sent: list[Notify | ClearNotification] = []

    def hint(self, **delta: float) -> Shown:
        """Move the clock, evaluate and return the hint and its reason."""
        self.advance(**delta)
        decision, effects = self.run()
        self.sent = [
            effect
            for effect in effects
            if isinstance(effect, (Notify, ClearNotification))
            and effect.tag is NotificationTag.WINDOW
        ]
        assert decision.window is not None
        return decision.window.hint, decision.window.reason

    def settled(self) -> Shown:
        """Return the hint after the waiting time of 10 minutes."""
        self.hint()
        return self.hint(minutes=10)


def test_bhv70_off_by_default() -> None:
    """Without the switch nothing is decided, whatever is configured."""
    sim = Sim(make_options())
    decision, _ = sim.run()
    assert decision.window is None


def test_bhv70_no_hint_on_a_mild_day() -> None:
    """Nothing to gain: no hint, no notification, windows open or closed."""
    sim = WindowSim()
    assert sim.settled() == NONE
    sim.set(WINDOW, "on")
    assert sim.settled() == NONE
    assert sim.sent == []


# --- Open (BHV-71) ------------------------------------------------------------

COOL_EVENING = {IN_T: "26", OUT_T: "18", OUT_H: "60", HUM_A: "50", HUM_B: "50"}


def test_bhv71_co2_waits_and_has_a_hysteresis() -> None:
    """1400 ppm for 10 minutes -> open; it ends below 1200 ppm."""
    sim = WindowSim(values={CO2_A: "1400"})
    assert sim.hint() == NONE
    assert sim.hint(minutes=9) == NONE
    assert sim.hint(minutes=1) == (WindowHint.OPEN, WindowReason.CO2)
    assert sim.sent == [Notify(kind=NotifyKind.WINDOW_OPEN, window=WindowReason.CO2)]
    sim.set(CO2_A, "1200")
    assert sim.hint(minutes=1) == (WindowHint.OPEN, WindowReason.CO2)
    assert sim.sent == []
    sim.set(CO2_A, "1199")
    assert sim.hint(minutes=1) == NONE
    assert sim.sent == [ClearNotification(tag=NotificationTag.WINDOW)]


def test_bhv71_an_interruption_starts_the_waiting_time_again() -> None:
    """A value that drops in between starts the 10 minutes anew."""
    sim = WindowSim(values={CO2_A: "1500"})
    sim.hint()
    sim.set(CO2_A, "1390")
    assert sim.hint(minutes=9) == NONE
    sim.set(CO2_A, "1500")
    assert sim.hint(minutes=1) == NONE
    assert sim.hint(minutes=9) == NONE
    assert sim.hint(minutes=1)[0] is WindowHint.OPEN


def test_bhv71_cooling_and_its_end() -> None:
    """Warm house, cooler and drier outdoor air -> open; down to 23 °C."""
    sim = WindowSim(values=COOL_EVENING)
    assert sim.settled() == (WindowHint.OPEN, WindowReason.COOLING)
    sim.set(IN_T, "23")
    assert sim.hint(minutes=1)[1] is WindowReason.COOLING
    sim.set(IN_T, "22.9")
    assert sim.hint(minutes=1) == NONE


@pytest.mark.parametrize(
    "changed",
    [
        {IN_T: "23.9"},
        {OUT_T: "24.5"},
        {OUT_H: "95"},  # 17.2 °C dew point, indoors 14.8 °C
        {OUT_H: "unavailable"},
        {IN_T: "unknown"},
        {SEASON: "off"},
    ],
)
def test_bhv71_no_cooling(changed: dict[str, str]) -> None:
    """Indoors cool enough, outdoors not cooler or not drier, a value missing."""
    sim = WindowSim(values={**COOL_EVENING, **changed})
    assert sim.settled() == NONE


def test_bhv71_humidity_needs_drier_outdoor_air() -> None:
    """Living humidity at the end of the ramp: only drier outdoor air helps."""
    sim = WindowSim(values={HUM_A: "80", HUM_B: "80", SEASON: "off", OUT_T: "10"})
    assert sim.settled() == (WindowHint.OPEN, WindowReason.HUMIDITY)
    sim.set(HUM_A, "61")
    sim.set(HUM_B, "61")
    assert sim.hint(minutes=1) == (WindowHint.OPEN, WindowReason.HUMIDITY)
    sim.set(HUM_A, "50")
    sim.set(HUM_B, "50")
    assert sim.hint(minutes=1) == NONE
    sim = WindowSim(values={HUM_A: "80", HUM_B: "80", OUT_T: "24", OUT_H: "90"})
    assert sim.settled() == NONE


@pytest.mark.parametrize(
    "changed",
    [
        {ALARM: "armed_away"},
        {ALARM: "unavailable"},
        {RAIN: "on"},
        {RAIN: "unavailable"},
        {PRESENCE: "not_home"},
        {WINDOW: "on"},
    ],
)
def test_bhv71_nothing_to_open(changed: dict[str, str]) -> None:
    """Armed, raining, nobody home or a window already open: no hint to open."""
    sim = WindowSim(
        window_options(presence_entities=[PRESENCE]),
        values={CO2_A: "1500", PRESENCE: "home", **changed},
    )
    assert sim.settled() == NONE


def test_bhv71_without_window_sensors_and_outdoor_values() -> None:
    """CO₂ alone is enough for hints to open."""
    sim = WindowSim(make_options(window_hints_enabled=True), values={CO2_A: "1500"})
    assert sim.settled() == (WindowHint.OPEN, WindowReason.CO2)


# --- Close (BHV-72) -----------------------------------------------------------


@pytest.mark.parametrize(
    ("changed", "reason"),
    [
        ({ALARM: "armed_home"}, WindowReason.ALARM),
        ({ALARM: "triggered", RAIN: "on"}, WindowReason.ALARM),
        ({RAIN: "on"}, WindowReason.BLOCKED),
    ],
)
def test_bhv72_close_at_once(changed: dict[str, str], reason: WindowReason) -> None:
    """Alarm and block entity count without waiting; the open windows are named."""
    sim = WindowSim(values={WINDOW_2: "on"})
    assert sim.hint() == NONE
    for entity_id, value in changed.items():
        sim.set(entity_id, value)
    assert sim.hint(seconds=5) == (WindowHint.CLOSE, reason)
    assert sim.sent == [
        Notify(kind=NotifyKind.WINDOW_CLOSE, window=reason, open_windows=(WINDOW_2,))
    ]
    sim.set(WINDOW_2, "off")
    assert sim.hint(seconds=5) == NONE


def test_bhv72_warning_and_override() -> None:
    """A blocking warning -> close; an overridden one no longer counts."""
    source = WarningSource(subentry_id="smoke", name="Smoke", entities=(SMOKE,))
    sim = WindowSim(
        window_options(warning_sources=(source,)),
        values={WINDOW: "on", SMOKE: "off", RAIN: "on"},
    )
    assert sim.hint() == (WindowHint.CLOSE, WindowReason.BLOCKED)
    sim.warn(SMOKE)
    assert sim.hint(seconds=5) == (WindowHint.CLOSE, WindowReason.WARNING)
    assert [n.window for n in sim.sent if isinstance(n, Notify)] == [
        WindowReason.WARNING
    ]
    sim.set(RAIN, "off")
    sim.command(OverrideSafetyCommand(source=Source.BUTTON))
    assert sim.hint(seconds=5) == NONE


def test_bhv72_heat_with_hysteresis() -> None:
    """Outdoors more than 1 K warmer in a warm house, until it is as cool."""
    sim = WindowSim(values={WINDOW: "on", IN_T: "24", OUT_T: "25", OUT_H: "30"})
    assert sim.settled() == NONE
    sim.set(OUT_T, "25.1")
    assert sim.settled() == (WindowHint.CLOSE, WindowReason.HEAT)
    sim.set(OUT_T, "24.1")
    assert sim.hint(minutes=1)[1] is WindowReason.HEAT
    sim.set(OUT_T, "24")
    assert sim.hint(minutes=1) == NONE


def test_bhv72_warm_air_is_welcome_in_a_cool_house() -> None:
    """Below 23 °C indoors warmer outdoor air is no reason to close."""
    sim = WindowSim(values={WINDOW: "on", IN_T: "22.5", OUT_T: "28", OUT_H: "25"})
    assert sim.settled() == NONE


def test_bhv72_humid_air() -> None:
    """The outdoor dew point more than 1 K above the indoor one -> close."""
    sim = WindowSim(values={WINDOW: "on", OUT_H: "60"})  # 13.9 °C, indoors 9.5 °C
    assert sim.settled() == (WindowHint.CLOSE, WindowReason.HUMID)
    sim.set(CO2_A, "1400")  # the airing is still needed
    assert sim.hint(minutes=1) == NONE


def test_bhv72_cold_after_the_airing_duration() -> None:
    """Winter: close after 10 minutes open, counted per airing."""
    winter = {SEASON: "off", OUT_T: "2", OUT_H: "80", WINDOW: "on"}
    sim = WindowSim(values=winter)
    assert sim.hint() == NONE
    assert sim.hint(minutes=9) == NONE
    assert sim.hint(minutes=1) == (WindowHint.CLOSE, WindowReason.COLD)
    sim.set(WINDOW, "off")
    assert sim.hint(minutes=1) == NONE
    sim.set(WINDOW, "on")
    assert sim.hint(minutes=1) == NONE
    assert sim.hint(minutes=9) == NONE
    sim.set(OUT_T, "15")
    assert sim.hint(minutes=9) == NONE

    never = WindowSim(window_options(window_airing_duration=0), values=winter)
    never.hint()
    assert never.hint(hours=5) == NONE


def test_bhv72_unavailable_inputs() -> None:
    """Unavailable alarm, block and window sensors: no hint to close, but invalid."""
    lost = dict.fromkeys((ALARM, RAIN, WINDOW_2), "unavailable")
    sim = WindowSim(values={**lost, WINDOW: "on"})
    assert sim.settled() == NONE
    assert sim.decision is not None
    assert set(sim.decision.invalid_inputs) == set(lost)
    assert sim.decision.window is not None
    assert sim.decision.window.open_windows == (WINDOW,)


# --- Notifications (BHV-73) ---------------------------------------------------


def test_bhv73_night_window_waits_until_morning() -> None:
    """At night a hint is only shown; still valid in the morning it is sent."""
    sim = WindowSim(values=COOL_EVENING, now=NIGHT)
    assert sim.settled()[0] is WindowHint.OPEN
    assert sim.sent == []
    sim.hint(hours=9)  # 08:10
    assert [type(item) for item in sim.sent] == [Notify]


def test_bhv73_rain_is_sent_at_night() -> None:
    """The immediate reasons do not wait for the morning."""
    sim = WindowSim(values={WINDOW: "on", RAIN: "on"}, now=NIGHT)
    sim.hint()
    assert len(sim.sent) == 1


def test_bhv73_outdated_notice_is_cleared_at_night() -> None:
    """A hint that turns around at night: the old one goes, the new one waits."""
    sim = WindowSim(values=COOL_EVENING, now=NIGHT - timedelta(hours=2))
    sim.settled()
    assert len(sim.sent) == 1
    sim.set(WINDOW, "on")
    sim.set(OUT_T, "28")
    sim.now = NIGHT
    # The first evaluation at night: the hint to open has ended.
    sim.hint()
    assert sim.sent == [ClearNotification(tag=NotificationTag.WINDOW)]
    assert sim.hint(minutes=10)[0] is WindowHint.CLOSE
    assert sim.sent == []


def test_bhv73_close_shown_and_open_wanted_at_night() -> None:
    """After a restart at night a shown hint of the other kind is cleared."""
    notice = WindowNotice(
        hint=WindowHint.CLOSE, reason=WindowReason.HEAT, at=NIGHT, shown=True
    )
    state = running_state(
        window_notice=notice,
        window_waiting=(WindowHint.OPEN, NIGHT - timedelta(minutes=10)),
    )
    sim = WindowSim(values=COOL_EVENING, now=NIGHT, state=state)
    assert sim.hint() == (WindowHint.OPEN, WindowReason.COOLING)
    assert sim.sent == [ClearNotification(tag=NotificationTag.WINDOW)]


def test_bhv73_same_hint_again_after_two_hours() -> None:
    """A returning hint is not sent again within 2 hours."""
    sim = WindowSim(values={CO2_A: "1500"})
    sim.settled()
    assert len(sim.sent) == 1
    sim.set(CO2_A, "700")
    sim.hint(minutes=1)
    sim.set(CO2_A, "1500")
    assert sim.settled()[0] is WindowHint.OPEN
    assert sim.sent == []
    sim.hint(minutes=108)
    assert sim.sent == []
    sim.hint(minutes=1)
    assert len(sim.sent) == 1


def test_bhv73_changed_reason_is_not_sent_again() -> None:
    """While "open" is shown, CO₂ taking over from cooling sends nothing."""
    sim = WindowSim(values=COOL_EVENING)
    assert sim.settled()[1] is WindowReason.COOLING
    sim.set(CO2_A, "1500")
    sim.hint(minutes=1)
    assert sim.hint(minutes=10) == (WindowHint.OPEN, WindowReason.CO2)
    assert sim.sent == []


def test_bhv73_restart_keeps_the_notice() -> None:
    """After a restart the notice is not repeated and is cleared when outdated."""
    sim = WindowSim(values={CO2_A: "1500"})
    sim.settled()
    restored = state_from_dict(state_to_dict(sim.state), sim.now).state
    assert restored.window_notice == WindowNotice(
        hint=WindowHint.OPEN, reason=WindowReason.CO2, at=sim.now, shown=True
    )
    for value, sent in (("1500", 0), ("700", 1)):
        again = WindowSim(
            values={CO2_A: value}, now=sim.now, state=restored, started_at=sim.now
        )
        assert again.hint() == NONE  # startup grace
        assert again.sent == []
        again.hint(minutes=2)
        assert len(again.sent) == sent
        cleared = again.state.window_notice
        assert cleared is not None
        assert cleared.shown is (sent == 0)


def test_bhv73_switched_off_clears() -> None:
    """Switching the hints off removes a shown notification."""
    sim = WindowSim(values={CO2_A: "1500"})
    sim.settled()
    sim.options = make_options()
    decision, effects = sim.run()
    assert decision.window is None
    assert ClearNotification(tag=NotificationTag.WINDOW) in effects
    assert sim.state.window_notice is None


# --- Independence and persistence ---------------------------------------------


def test_bhv70_hints_do_not_change_the_flow() -> None:
    """The hints change no setpoint and also work while control is disabled."""
    sim = WindowSim(values={WINDOW: "on", RAIN: "on"})
    sim.command(ControlSwitchCommand(source=Source.BUTTON, enabled=False))
    assert sim.hint()[0] is WindowHint.CLOSE
    assert sim.decision is not None
    assert sim.decision.reason is Reason.MINIMUM
    assert sim.state.season is Season.SUMMER


def test_store_migration_and_corrupt_notice() -> None:
    """1.4 -> 1.5 adds no notice; an unreadable one resets."""
    assert migrate_store_data(1, 4, {})["window_notice"] is None
    assert state_from_dict({"window_notice": None}, DAY).state == ControllerState()
    for notice in ("x", {"hint": "open"}, {"hint": "tilt", "reason": "co2"}):
        assert state_from_dict({"window_notice": notice}, DAY).reset
