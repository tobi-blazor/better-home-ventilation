"""Season, bypass and bypass boost (BHV-60…64, docs/spec/07-summer.md)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from engine.models import (
    BoostCommand,
    BypassReason,
    ControllerState,
    ControlSwitchCommand,
    Decision,
    Effect,
    FireEvent,
    InputValue,
    Limit,
    Mode,
    Options,
    PauseCommand,
    ProblemKey,
    Profile,
    ReadinessCondition,
    Reason,
    Season,
    SetBypass,
    Source,
    WriteBlock,
)
from engine.serialize import state_from_dict, state_to_dict
from engine.summer import dew_point, update_season

from .helpers import (
    CO2_A,
    CO2_B,
    HUM_A,
    HUM_B,
    PRESENCE,
    READY,
    Sim,
    make_options,
    of_type,
    running_state,
    writes,
)

OUT_T = "sensor.outdoor_temperature"
OUT_H = "sensor.outdoor_humidity"
IN_T = "sensor.living_room_temperature"
IN_T2 = "sensor.bedroom_temperature"
SEASON = "input_boolean.summer"
LOCK = "input_boolean.dew_point_lock"
BYPASS = "select.ventilation_bypass"
#: A summer day at 14:00, outside the night window.
DAY = datetime(2026, 7, 15, 14, 0, tzinfo=UTC)
NIGHT = datetime(2026, 7, 15, 23, 0, tzinfo=UTC)


def summer_options(**overrides: Any) -> Options:
    """Return options with a season entity, a bypass select and its sensors."""
    return make_options(
        **{
            "season_entity": SEASON,
            "outdoor_temperature_sensor": OUT_T,
            "outdoor_humidity_sensor": OUT_H,
            "indoor_temperature_sensors": [IN_T, IN_T2],
            "bypass_entity": BYPASS,
            "bypass_open_state": "Open",
            "bypass_closed_state": "Closed",
            **overrides,
        }
    )


class SummerSim(Sim):
    """A simulator whose bypass entity follows the integration.

    Indoor 26 °C / 50 % (dew point 14.8 °C), outdoor 18 °C / 60 % (10.1 °C):
    the bypass opens.
    """

    def __init__(self, options: Options | None = None, **kwargs: Any) -> None:
        """Set up a warm house on a mild, dry summer day."""
        values = {
            SEASON: "on",
            OUT_T: "18",
            OUT_H: "60",
            IN_T: "26",
            IN_T2: "26",
            HUM_A: "50",
            HUM_B: "50",
            BYPASS: "Closed",
            **kwargs.pop("values", {}),
        }
        kwargs.setdefault("now", DAY)
        kwargs.setdefault(
            "state", running_state(last_write=kwargs["now"] - timedelta(hours=1))
        )
        super().__init__(options or summer_options(), values=values, **kwargs)
        self.follows = True

    def run(self) -> tuple[Decision, list[Effect]]:
        """Evaluate and let the bypass entity take the written position."""
        decision, effects = super().run()
        for effect in of_type(effects, SetBypass):
            if self.follows:
                self.set(effect.entity_id, effect.state)
        return decision, effects

    def reason(self) -> BypassReason:
        """Evaluate and return the bypass reason."""
        bypass = self.run()[0].bypass
        assert bypass is not None
        return bypass.reason

    def settle(self, minutes: int = 45) -> Decision:
        """Evaluate every 5 minutes until shaping has reached the target."""
        for _ in range(minutes // 5):
            self.run()
            self.advance(minutes=5)
        return self.run()[0]


# --- Season (BHV-60) ----------------------------------------------------------


def _season(
    hourly: list[float],
    *,
    season: Season | None = None,
    options: Options | None = None,
) -> Season | None:
    """Feed one value per hour and return the resulting season."""
    options = options or make_options(outdoor_temperature_sensor=OUT_T)
    state = ControllerState(season=season)
    for hour, value in enumerate(hourly):
        now = DAY + timedelta(hours=hour)
        state = update_season(state, value, {}, options, now)
    return state.season


@pytest.mark.parametrize(
    ("hourly", "before", "expected"),
    [
        ([15.0] * 24, None, Season.SUMMER),
        ([14.9] * 24, None, Season.WINTER),
        ([14.0] * 24, Season.SUMMER, Season.SUMMER),  # hysteresis
        ([13.0] * 24, Season.SUMMER, Season.SUMMER),
        ([12.9] * 24, Season.SUMMER, Season.WINTER),
        ([14.9] * 24, Season.WINTER, Season.WINTER),
        ([10.0] * 12 + [22.0] * 12, None, Season.SUMMER),  # daily mean 16 °C
        ([30.0] * 17, None, None),  # not a daily mean yet
        ([30.0] * 18, None, Season.SUMMER),
        ([30.0] * 17, Season.WINTER, Season.WINTER),
        ([30.0] * 24 + [5.0] * 24, None, Season.WINTER),  # old hours drop out
    ],
)
def test_bhv60_season_from_the_rolling_mean(
    hourly: list[float], before: Season | None, expected: Season | None
) -> None:
    """Summer from the threshold, winter below threshold - hysteresis."""
    assert _season(hourly, season=before) is expected


def test_bhv60_every_hour_counts_the_same() -> None:
    """A sensor that reports often in warm hours does not shift the daily mean."""
    options = make_options(outdoor_temperature_sensor=OUT_T)
    state = ControllerState()
    for hour in range(24):
        warm = hour >= 18
        for minute in range(0, 60, 1 if warm else 30):
            now = DAY + timedelta(hours=hour, minutes=minute)
            state = update_season(state, 30.0 if warm else 8.0, {}, options, now)
    assert state.season is Season.WINTER  # (18 x 8 + 6 x 30) / 24 = 13.5


def test_bhv60_missing_values_keep_the_season() -> None:
    """A lost outdoor sensor keeps the season, also when its hours are too old."""
    options = make_options(outdoor_temperature_sensor=OUT_T)
    state = ControllerState(season=Season.SUMMER)
    for hour in range(48):
        now = DAY + timedelta(hours=hour)
        state = update_season(state, 5.0 if hour < 10 else None, {}, options, now)
    assert state.season is Season.SUMMER
    assert state.outdoor_hours == {}


@pytest.mark.parametrize(
    ("states", "value", "expected"),
    [
        ((), "on", Season.SUMMER),
        ((), "off", Season.WINTER),
        (("Cool", "Standby"), "cool", Season.SUMMER),
        (("Cool",), "heat", Season.WINTER),
        ((), "unavailable", Season.SUMMER),  # kept
        ((), None, Season.SUMMER),
    ],
)
def test_bhv60_season_entity_has_priority(
    states: tuple[str, ...], value: str | None, expected: Season
) -> None:
    """The season entity wins over the outdoor temperature."""
    options = summer_options(season_summer_states=list(states))
    state = ControllerState(season=Season.SUMMER)
    values = {SEASON: InputValue(state=value)}
    assert update_season(state, -10.0, values, options, DAY).season is expected


def test_season_survives_a_restart_and_is_not_saved_every_minute() -> None:
    """Completed hours are stored, the running hour is not (persistence)."""
    options = make_options(outdoor_temperature_sensor=OUT_T)
    state = ControllerState()
    for hour in range(20):
        state = update_season(state, 20.0, {}, options, DAY + timedelta(hours=hour))
    saved = state_to_dict(state)
    later = DAY + timedelta(hours=19, minutes=30)
    assert state_to_dict(update_season(state, 25.0, {}, options, later)) == saved
    loaded = state_from_dict(saved, later).state
    assert loaded.season is Season.SUMMER
    assert loaded.outdoor_hours == state.outdoor_hours
    assert len(loaded.outdoor_hours) == 19


def test_no_season_and_no_bypass_without_configuration() -> None:
    """Nothing of phase 0.4 shows up in an entry that does not use it."""
    decision, effects = Sim().run()
    assert decision.season is None
    assert decision.bypass is None
    assert decision.contributions.bypass_boost is None
    assert not of_type(effects, SetBypass)


# --- Bypass position (BHV-61) ---------------------------------------------------


@pytest.mark.parametrize(
    ("temperature", "humidity", "expected"),
    [(20.0, 100.0, 20.0), (25.0, 50.0, 13.9), (18.0, 60.0, 10.1), (0.0, 80.0, -3.0)],
)
def test_dew_point(temperature: float, humidity: float, expected: float) -> None:
    """Magnus formula against table values."""
    assert dew_point(temperature, humidity) == pytest.approx(expected, abs=0.15)


def test_bhv61_opens_when_cooler_and_drier() -> None:
    """All conditions met: open, reason cooling, written once, one event."""
    sim = SummerSim()
    decision, effects = sim.run()
    assert decision.bypass is not None
    assert decision.bypass.open
    assert decision.bypass.reason is BypassReason.COOLING
    assert decision.bypass.position is False  # before the write
    assert of_type(effects, SetBypass) == [SetBypass(entity_id=BYPASS, state="Open")]
    [event] = of_type(effects, FireEvent)
    assert event.event_type == "better_home_ventilation_bypass_changed"
    assert event.data == {"position": "open", "reason": "cooling"}
    sim.advance(minutes=1)
    decision, effects = sim.run()
    assert decision.bypass is not None
    assert decision.bypass.position is True
    assert not of_type(effects, SetBypass)
    assert not of_type(effects, FireEvent)


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({SEASON: "off"}, BypassReason.WINTER),
        ({LOCK: "on"}, BypassReason.LOCKED),
        ({LOCK: "unavailable"}, BypassReason.LOCKED),
        ({OUT_T: "unavailable"}, BypassReason.INPUTS_INVALID),
        ({OUT_H: "unknown"}, BypassReason.INPUTS_INVALID),
        ({IN_T: None, IN_T2: None}, BypassReason.INPUTS_INVALID),
        ({HUM_A: None, HUM_B: None}, BypassReason.INPUTS_INVALID),
        ({OUT_T: "99"}, BypassReason.INPUTS_INVALID),
        ({IN_T: "23", IN_T2: "24"}, BypassReason.INDOOR_COOL),
        ({OUT_T: "9"}, BypassReason.OUTDOOR_COLD),
        ({OUT_T: "25"}, BypassReason.OUTDOOR_WARM),
        ({OUT_T: "20", OUT_H: "95"}, BypassReason.OUTDOOR_HUMID),
        # Several failed conditions: the first one in the order of the spec.
        ({SEASON: "off", LOCK: "on", OUT_T: "30"}, BypassReason.WINTER),
    ],
)
def test_bhv61_reasons_to_stay_closed(
    values: dict[str, str | None], expected: BypassReason
) -> None:
    """Every condition alone keeps the bypass closed."""
    sim = SummerSim(
        summer_options(bypass_lock_entity=LOCK), values={LOCK: "off", **values}
    )
    decision, effects = sim.run()
    assert decision.bypass is not None
    assert decision.bypass.reason is expected
    assert not decision.bypass.open
    assert not of_type(effects, SetBypass)


def test_bhv61_season_unknown_keeps_it_closed() -> None:
    """Without a daily mean yet the bypass stays closed."""
    sim = SummerSim(summer_options(season_entity=None))
    assert sim.reason() is BypassReason.SEASON_UNKNOWN


@pytest.mark.parametrize(
    ("entity_id", "stays", "closes", "reason"),
    [
        (IN_T, 20.1, 19.9, BypassReason.INDOOR_COOL),  # mean with 26: 23.05 / 22.95
        (OUT_T, 9.0, 8.9, BypassReason.OUTDOOR_COLD),
        (OUT_H, 81, 83, BypassReason.OUTDOOR_HUMID),
    ],
)
def test_bhv61_hysteresis_while_open(
    entity_id: str, stays: float, closes: float, reason: BypassReason
) -> None:
    """An open bypass closes only beyond the hysteresis, then at once."""
    sim = SummerSim()
    sim.run()
    sim.set(entity_id, stays)
    if entity_id == IN_T:
        sim.set(HUM_A, 70)  # keep the indoor dew point above the outdoor one
        sim.set(HUM_B, 70)
    assert sim.reason() is BypassReason.COOLING
    sim.set(entity_id, closes)
    assert sim.reason() is reason
    assert sim.values[BYPASS] == "Closed"


def test_bhv61_open_until_outdoor_is_warmer() -> None:
    """Opens 2 K below indoors, stays open until outdoors is warmer."""
    sim = SummerSim(values={OUT_H: "30"})
    sim.run()
    sim.set(OUT_T, 26)
    assert sim.reason() is BypassReason.COOLING
    sim.set(OUT_T, 26.1)
    assert sim.reason() is BypassReason.OUTDOOR_WARM


def test_bhv61_waits_before_reopening() -> None:
    """Closing is immediate, re-opening waits 10 minutes."""
    sim = SummerSim(summer_options(bypass_lock_entity=LOCK), values={LOCK: "off"})
    sim.run()
    sim.set(LOCK, "on")
    assert sim.reason() is BypassReason.LOCKED
    sim.set(LOCK, "off")
    sim.advance(minutes=9)
    assert sim.reason() is BypassReason.WAITING
    sim.advance(minutes=1)
    assert sim.reason() is BypassReason.COOLING


def test_bhv61_own_automatic_of_the_unit_is_replaced() -> None:
    """A select on "Auto" is neither open nor closed and is set to closed."""
    sim = SummerSim(values={BYPASS: "Auto", SEASON: "off"})
    decision, effects = sim.run()
    assert decision.bypass is not None
    assert decision.bypass.position is None
    assert of_type(effects, SetBypass) == [SetBypass(entity_id=BYPASS, state="Closed")]


def test_bhv61_ignored_writes_are_a_problem() -> None:
    """At most one write per 60 s, a problem after 3 attempts, one event."""
    sim = SummerSim()
    sim.follows = False
    sent = events = 0
    for _ in range(12):  # 3 minutes
        _, effects = sim.run()
        sent += len(of_type(effects, SetBypass))
        events += len(of_type(effects, FireEvent))
        sim.advance(seconds=15)
    assert (sent, events) == (3, 1)
    decision, _ = sim.run()
    assert (ProblemKey.BYPASS_MISMATCH, BYPASS) in [
        (problem.key, problem.entity_id) for problem in decision.problems
    ]
    # The flow is not affected and no boost runs without an open bypass.
    assert decision.write_blocked_by is None
    assert decision.contributions.bypass_boost is None
    sim.set(BYPASS, "Open")
    decision, _ = sim.run()
    assert not decision.problems


def test_bhv61_unavailable_bypass_does_not_block_the_flow() -> None:
    """Problem for the bypass entity, no bypass write, the flow is written."""
    sim = SummerSim(values={BYPASS: "unavailable", CO2_A: "1125"})
    decision, effects = sim.run()
    assert not of_type(effects, SetBypass)
    assert writes(effects)
    assert [(p.key, p.entity_id) for p in decision.problems] == [
        (ProblemKey.ACTUATOR_UNAVAILABLE, BYPASS)
    ]


def test_bhv61_no_write_while_disabled() -> None:
    """Hands-off: the position is calculated, nothing is written (BHV-03)."""
    sim = SummerSim()
    sim.command(ControlSwitchCommand(source=Source.BUTTON, enabled=False))
    decision, effects = sim.run()
    assert decision.bypass is not None
    assert decision.bypass.open
    assert not of_type(effects, SetBypass)
    assert decision.reason is Reason.BYPASS_BOOST  # shadow run
    sim.command(ControlSwitchCommand(source=Source.BUTTON, enabled=True))
    _, effects = sim.run()
    assert of_type(effects, SetBypass)


def test_bhv61_readiness_gates_the_bypass() -> None:
    """Not ready: no bypass write; written once the condition is met."""
    ready = ReadinessCondition(entity_id=READY, expected_state="Remote")
    sim = SummerSim(
        summer_options(readiness_conditions=[ready]), values={READY: "Manual"}
    )
    decision, effects = sim.run()
    assert decision.write_blocked_by is WriteBlock.NOT_READY
    assert not of_type(effects, SetBypass)
    sim.set(READY, "Remote")
    assert of_type(sim.run()[1], SetBypass)


def test_bhv61_held_while_the_unit_is_off() -> None:
    """In an off mode the position is kept; it is decided again afterwards."""
    sim = SummerSim()
    sim.run()
    sim.command(PauseCommand(source=Source.BUTTON, duration=timedelta(hours=1)))
    sim.set(SEASON, "off")
    decision, effects = sim.run()
    assert decision.mode is Mode.OFF
    assert decision.setpoint == 0
    assert decision.bypass is not None
    assert (decision.bypass.open, decision.bypass.reason) == (
        True,
        BypassReason.UNIT_OFF,
    )
    assert not of_type(effects, SetBypass)
    sim.advance(hours=1)
    assert sim.reason() is BypassReason.WINTER
    assert sim.values[BYPASS] == "Closed"


def test_bhv61_held_during_the_startup_grace() -> None:
    """Missing sensors after a restart do not move the damper."""
    before = SummerSim()
    before.run()
    loaded = state_from_dict(state_to_dict(before.state), DAY).state
    sim = SummerSim(
        state=loaded, started_at=DAY, values={BYPASS: "Open", OUT_T: "unavailable"}
    )
    decision, effects = sim.run()
    assert decision.bypass is not None
    assert (decision.bypass.open, decision.bypass.reason) == (
        True,
        BypassReason.STARTUP,
    )
    assert not of_type(effects, SetBypass)
    sim.set(OUT_T, 18)
    sim.advance(minutes=2)
    assert sim.reason() is BypassReason.COOLING


def test_invalid_summer_inputs_are_listed() -> None:
    """Outdoor, indoor, season and lock entities are inputs like the others."""
    sim = SummerSim(
        summer_options(bypass_lock_entity=LOCK),
        values={OUT_T: None, IN_T2: "bogus", SEASON: "unknown", LOCK: None},
    )
    decision, _ = sim.run()
    assert set(decision.invalid_inputs) == {OUT_T, IN_T2, SEASON, LOCK}


# --- Bypass boost (BHV-62, BHV-63) ------------------------------------------------


def test_bhv62_boost_while_cooling() -> None:
    """The flow goes to 300 (75 %) with reason bypass_boost, shaped as usual."""
    sim = SummerSim()
    decision, _ = sim.run()
    assert decision.contributions.bypass_boost is None  # not open yet
    sim.advance(minutes=5)
    decision, _ = sim.run()
    assert decision.contributions.bypass_boost == 300
    assert (decision.mode, decision.reason) == (Mode.AUTOMATIC, Reason.BYPASS_BOOST)
    assert (decision.target, decision.written) == (300, 130)
    assert sim.settle().setpoint == 300


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [({"bypass_boost_enabled": False}, 80), ({"bypass_boost_flow": 200}, 200)],
)
def test_bhv62_switch_and_flow(overrides: dict[str, Any], expected: float) -> None:
    """The boost can be switched off; the bypass opens anyway."""
    sim = SummerSim(summer_options(**overrides))
    assert sim.settle().target == expected
    assert sim.values[BYPASS] == "Open"


def test_bhv62_higher_demand_wins() -> None:
    """CO₂ asks for more than the boost: reason co2."""
    sim = SummerSim(values={CO2_A: "1400"})
    decision = sim.settle()
    assert (decision.target, decision.reason) == (400, Reason.CO2)


@pytest.mark.parametrize(
    ("now", "profile", "overrides", "expected"),
    [
        (NIGHT, Profile.BALANCED, {}, 200),
        (NIGHT, Profile.AIR_QUALITY, {}, 200),
        (NIGHT, Profile.BALANCED, {"night_enabled": False}, 200),
        (NIGHT, Profile.BALANCED, {"bypass_boost_night_flow": 0}, 80),
        # Independent of the quiet limit: 300 although quiet_max_flow is 250.
        (NIGHT, Profile.BALANCED, {"bypass_boost_night_flow": 300}, 300),
        # The night flow is a cap, not an own level.
        (NIGHT, Profile.BALANCED, {"bypass_boost_flow": 150}, 150),
        (DAY, Profile.QUIET, {}, 200),
        (DAY, Profile.WINTER, {}, 300),
    ],
)
def test_bhv63_night_cap(
    now: datetime, profile: Profile, overrides: dict[str, Any], expected: float
) -> None:
    """Own cap in the night window and all day in the quiet profile."""
    sim = SummerSim(
        summer_options(**overrides),
        now=now,
        state=running_state(profile=profile, last_write=now - timedelta(hours=1)),
    )
    assert sim.settle().target == expected


def test_bhv63_night_cap_is_strict() -> None:
    """At 22:00 a flow just above the cap is brought down despite the dead band."""
    before = datetime(2026, 7, 15, 21, 50, tzinfo=UTC)
    sim = SummerSim(
        summer_options(bypass_boost_flow=215),
        now=before,
        actuator="215",
        values={BYPASS: "Open"},
        state=running_state(bypass_open=True, last_write=before - timedelta(hours=1)),
    )
    assert sim.run()[0].setpoint == 215
    sim.advance(minutes=10)
    assert sim.run()[0].setpoint == 200


def test_bhv62_away_and_dryness() -> None:
    """An empty house is cooled as well; dry rooms are not dried further."""
    sim = SummerSim(
        summer_options(presence_entities=[PRESENCE]), values={PRESENCE: "not_home"}
    )
    decision = sim.settle()
    assert Limit.AWAY in decision.limits
    assert decision.reason is Reason.BYPASS_BOOST
    sim.set(HUM_A, 38)
    sim.set(HUM_B, 38)
    sim.set(OUT_H, 40)
    decision, _ = sim.run()
    assert decision.bypass is not None
    assert decision.bypass.open
    assert decision.contributions.bypass_boost is None


def test_bhv62_fallback_and_user_boost() -> None:
    """Without CO₂ values the mode stays fallback; a lower user boost keeps 300."""
    sim = SummerSim(values={CO2_A: None, CO2_B: None})
    decision = sim.settle()
    assert (decision.mode, decision.reason) == (Mode.FALLBACK, Reason.BYPASS_BOOST)
    sim.command(BoostCommand(source=Source.BUTTON, level=200))
    decision, _ = sim.run()
    assert decision.mode is Mode.BOOST
    assert (decision.setpoint, decision.reason) == (300, Reason.BYPASS_BOOST)
