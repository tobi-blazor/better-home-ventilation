"""Summer operation: season, bypass position and bypass boost (BHV-60…64).

docs/spec/07-summer.md. The bypass leads outdoor air past the heat exchanger;
it opens only in summer, when the outdoor air is cooler and drier than the
indoor air. While it cools, the bypass boost raises the flow.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
import math
from typing import Final

from .demand import DemandResult, in_window
from .models import (
    EVENT_BYPASS_CHANGED,
    OFF_MODES,
    BypassDecision,
    BypassReason,
    ControllerState,
    Effect,
    FireEvent,
    InputValue,
    Mode,
    Options,
    Profile,
    ReadinessCondition,
    Reason,
    Season,
    SetBypass,
    is_unavailable,
)
from .readiness import check_readiness
from .validity import Readings

#: Window of the rolling outdoor mean, in hours.
SEASON_WINDOW: Final = 24
#: Hours with a value needed before the mean decides the season.
SEASON_MIN_HOURS: Final = 18
#: The bypass is not opened again earlier than this after it was closed.
REOPEN_AFTER: Final = timedelta(minutes=10)
#: Hysteresis of the lowest outdoor temperature in K.
OUTDOOR_MIN_HYSTERESIS: Final = 1.0

_MAGNUS_B: Final = 17.62
_MAGNUS_C: Final = 243.12


def dew_point(temperature: float, humidity: float) -> float:
    """Dew point in °C (Magnus formula over water); humidity in %."""
    gamma = math.log(max(humidity, 1.0) / 100) + _MAGNUS_B * temperature / (
        _MAGNUS_C + temperature
    )
    return _MAGNUS_C * gamma / (_MAGNUS_B - gamma)


# --- Season (BHV-60) ----------------------------------------------------------


def outdoor_mean(state: ControllerState) -> tuple[float | None, int]:
    """Return the rolling outdoor mean (of hourly means) and its number of hours."""
    hours = [*state.outdoor_hours.values()]
    if state.outdoor_current is not None:
        _, total, count = state.outdoor_current
        hours.append(total / count)
    return (sum(hours) / len(hours) if hours else None), len(hours)


def _add_outdoor_value(
    state: ControllerState, value: float | None, now: datetime
) -> ControllerState:
    """Add a value to the current hour, complete the last one, drop old hours."""
    hour = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    hours = dict(state.outdoor_hours)
    current = state.outdoor_current
    if current is not None and current[0] != hour:
        hours[current[0]] = round(current[1] / current[2], 2)
        current = None
    if value is not None:
        total, count = (current[1], current[2]) if current is not None else (0.0, 0)
        current = (hour, total + value, count + 1)
    oldest = hour - timedelta(hours=SEASON_WINDOW)
    return replace(
        state,
        outdoor_hours={
            start: mean for start, mean in hours.items() if oldest < start < hour
        },
        outdoor_current=current,
    )


def update_season(
    state: ControllerState,
    outdoor_temperature: float | None,
    states: Mapping[str, InputValue],
    options: Options,
    now: datetime,
) -> ControllerState:
    """Update the rolling outdoor mean and the season.

    A configured season entity has priority; while it is unavailable, and
    while too few hours have a value, the last season is kept.
    """
    if not options.has_season:
        return replace(state, season=None, outdoor_hours={}, outdoor_current=None)
    state = _add_outdoor_value(state, outdoor_temperature, now)
    season = state.season
    if options.season_entity is not None:
        entity = states.get(options.season_entity)
        if entity is not None and entity.state is not None:
            value = entity.state.strip().lower()
            if not is_unavailable(value):
                summer = {item.lower() for item in options.season_summer_states}
                season = Season.SUMMER if value in (summer or {"on"}) else Season.WINTER
        return replace(state, season=season)
    mean, hours = outdoor_mean(state)
    if mean is None or hours < SEASON_MIN_HOURS:
        return state
    if mean >= options.season_threshold:
        season = Season.SUMMER
    elif season is None or mean < options.season_threshold - options.season_hysteresis:
        season = Season.WINTER
    return replace(state, season=season)


# --- Bypass position (BHV-61) -------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class Air:
    """Temperatures and dew points in °C, None if not known."""

    indoor: float | None
    outdoor: float | None
    indoor_dew_point: float | None
    outdoor_dew_point: float | None


def read_air(readings: Readings) -> Air:
    """Mean indoor and outdoor temperature with their dew points."""
    temperatures = [value for _, value in readings.indoor_temperature]
    indoor = sum(temperatures) / len(temperatures) if temperatures else None
    humidity = readings.summary().h_mean
    outdoor = readings.outdoor_temperature
    return Air(
        indoor=indoor,
        outdoor=outdoor,
        indoor_dew_point=(
            dew_point(indoor, humidity)
            if indoor is not None and humidity is not None
            else None
        ),
        outdoor_dew_point=(
            dew_point(outdoor, readings.outdoor_humidity)
            if outdoor is not None and readings.outdoor_humidity is not None
            else None
        ),
    )


def _locked(states: Mapping[str, InputValue], options: Options) -> bool:
    """Return True if the lock entity is on or unavailable (fail-safe)."""
    if options.bypass_lock_entity is None:
        return False
    lock = states.get(options.bypass_lock_entity)
    return lock is None or is_unavailable(lock.state) or lock.state == "on"


def _wanted(
    state: ControllerState,
    states: Mapping[str, InputValue],
    air: Air,
    options: Options,
    now: datetime,
) -> BypassReason:
    """Return ``cooling`` or the first reason to close, in the order of the spec."""
    is_open = state.bypass_open
    if state.season is None:
        return BypassReason.SEASON_UNKNOWN
    if state.season is Season.WINTER:
        return BypassReason.WINTER
    if _locked(states, options):
        return BypassReason.LOCKED
    if (
        air.indoor is None
        or air.outdoor is None
        or air.indoor_dew_point is None
        or air.outdoor_dew_point is None
    ):
        return BypassReason.INPUTS_INVALID
    hysteresis = options.bypass_hysteresis if is_open else 0.0
    if air.indoor < options.bypass_indoor_target - hysteresis:
        return BypassReason.INDOOR_COOL
    if air.outdoor < options.bypass_outdoor_min - (
        OUTDOOR_MIN_HYSTERESIS if is_open else 0.0
    ):
        return BypassReason.OUTDOOR_COLD
    difference = 0.0 if is_open else options.bypass_temperature_difference
    if air.outdoor > air.indoor - difference:
        return BypassReason.OUTDOOR_WARM
    margin = 0.0 if is_open else options.bypass_dew_point_margin
    if air.outdoor_dew_point > air.indoor_dew_point - margin:
        return BypassReason.OUTDOOR_HUMID
    closed_since = state.bypass_closed_since
    if not is_open and closed_since is not None and now - closed_since < REOPEN_AFTER:
        return BypassReason.WAITING
    return BypassReason.COOLING


def bypass_position(states: Mapping[str, InputValue], options: Options) -> bool | None:
    """Position the entity shows: open, closed or None (e.g. "Auto", unavailable)."""
    entity = states.get(options.bypass_entity) if options.bypass_entity else None
    if entity is None:
        return None
    if entity.state == options.bypass_open_state:
        return True
    if entity.state == options.bypass_closed_state:
        return False
    return None


def decide_bypass(
    state: ControllerState,
    readings: Readings,
    states: Mapping[str, InputValue],
    options: Options,
    now: datetime,
    *,
    mode: Mode,
    in_grace: bool,
) -> tuple[ControllerState, BypassDecision | None]:
    """Decide the bypass position; held in the off modes and the startup grace."""
    if not options.has_bypass:
        return replace(state, bypass_open=False, bypass_closed_since=None), None
    air = read_air(readings)
    if mode in OFF_MODES:
        reason = BypassReason.UNIT_OFF
    elif in_grace:
        reason = BypassReason.STARTUP
    else:
        reason = _wanted(state, states, air, options, now)
        is_open = reason is BypassReason.COOLING
        if state.bypass_open and not is_open:
            state = replace(state, bypass_closed_since=now)
        state = replace(state, bypass_open=is_open)
    return state, BypassDecision(
        open=state.bypass_open,
        reason=reason,
        position=bypass_position(states, options),
        indoor_temperature=air.indoor,
        outdoor_temperature=air.outdoor,
        indoor_dew_point=air.indoor_dew_point,
        outdoor_dew_point=air.outdoor_dew_point,
    )


@dataclass(frozen=True, kw_only=True)
class BypassWrite:
    """Effects of the bypass stage; ``mismatch``: it does not take the position."""

    state: ControllerState
    effects: tuple[Effect, ...] = ()
    mismatch: bool = False
    wake_at: tuple[datetime, ...] = ()


def write_bypass(
    state: ControllerState,
    bypass: BypassDecision | None,
    states: Mapping[str, InputValue],
    options: Options,
    now: datetime,
    *,
    allowed: bool,
) -> BypassWrite:
    """Set the bypass entity to the wanted position, if it shows another one.

    ``allowed`` is False while nothing may be written (control disabled,
    startup grace, off modes, not ready). Attempts, intervals and the problem
    follow the readiness conditions; the first attempt fires the event.
    """
    entity_id = options.bypass_entity
    entity = states.get(entity_id) if entity_id else None
    if (
        bypass is None
        or entity_id is None
        or not allowed
        or entity is None
        or is_unavailable(entity.state)
    ):
        return BypassWrite(state=state)
    wanted = options.bypass_open_state if bypass.open else options.bypass_closed_state
    if wanted is None:
        return BypassWrite(state=state)
    same_target = state.bypass_target == wanted
    result = check_readiness(
        (
            ReadinessCondition(
                entity_id=entity_id, expected_state=wanted, auto_correct=True
            ),
        ),
        states,
        state.bypass_trackers if same_target else {},
        now=now,
        may_correct=True,
    )
    effects: list[Effect] = []
    for correction in result.corrections:
        effects.append(SetBypass(entity_id=entity_id, state=correction.to_state))
        if result.trackers[entity_id].attempts == 1:
            effects.append(
                FireEvent(
                    event_type=EVENT_BYPASS_CHANGED,
                    data={
                        "position": "open" if bypass.open else "closed",
                        "reason": str(bypass.reason),
                    },
                )
            )
    return BypassWrite(
        state=replace(state, bypass_target=wanted, bypass_trackers=result.trackers),
        effects=tuple(effects),
        mismatch=bool(result.not_ready),
        wake_at=result.wake_at,
    )


# --- Bypass boost (BHV-62, BHV-63) --------------------------------------------


@dataclass(frozen=True, kw_only=True)
class BypassBoost:
    """Level of the active bypass boost; ``night``: its night cap applies."""

    level: float
    night: bool


def bypass_boost(
    bypass: BypassDecision | None,
    options: Options,
    now: datetime,
    *,
    mode: Mode,
    profile: Profile,
    dry: bool,
) -> BypassBoost | None:
    """Return the bypass boost while the open bypass cools, or None.

    The night cap applies in the night window, whatever ``night_enabled`` and
    the profile say, and all day in the quiet profile. While control is
    disabled the wanted position counts (shadow run).
    """
    if (
        bypass is None
        or not options.bypass_boost_enabled
        or dry
        or not bypass.open
        or not (bypass.position or mode is Mode.DISABLED)
    ):
        return None
    night = profile is Profile.QUIET or in_window(
        now.time().replace(tzinfo=None), options.night_start, options.night_end
    )
    level = options.bypass_boost_flow
    if night:
        level = min(level, options.bypass_boost_night_flow)
    return BypassBoost(level=level, night=night) if level > 0 else None


def apply_bypass_boost(demand: DemandResult, boost: BypassBoost | None) -> DemandResult:
    """Raise the demand after the limits to the bypass boost level."""
    if boost is None:
        return demand
    level = boost.level
    result = replace(
        demand, contributions=replace(demand.contributions, bypass_boost=level)
    )
    if level > demand.demand:
        result = replace(result, demand=level, reason=Reason.BYPASS_BOOST)
    if level > demand.demand_unquiet:
        result = replace(
            result, demand_unquiet=level, reason_unquiet=Reason.BYPASS_BOOST
        )
    return result
