"""Window hints: when opening or closing windows pays off (BHV-70…74).

docs/spec/08-windows.md. Only hints: nothing here moves a window or changes
the flow or the bypass.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Final

from .demand import in_window
from .models import (
    ClearNotification,
    ControllerState,
    Effect,
    InputSummary,
    InputValue,
    NotificationTag,
    Notify,
    NotifyKind,
    Options,
    Season,
    WindowDecision,
    WindowHint,
    WindowNotice,
    WindowReason,
    is_unavailable,
)
from .summer import Air, read_air
from .validity import Readings

#: A reason must hold this long before it becomes a hint.
HOLD: Final = timedelta(minutes=10)
#: A cleared hint is sent again after this time at the earliest.
REPEAT_AFTER: Final = timedelta(hours=2)
#: A CO₂ hint ends this much below its threshold, in ppm.
CO2_HYSTERESIS: Final = 200
#: Outdoor air this much warmer than indoors is a reason to close, in K.
HEAT_MARGIN: Final = 1.0
#: Reasons that count without waiting and are always sent.
IMMEDIATE: Final = frozenset(
    {WindowReason.WARNING, WindowReason.ALARM, WindowReason.BLOCKED}
)

type _Hint = tuple[WindowHint, WindowReason]


@dataclass(frozen=True, kw_only=True)
class _Situation:
    """What the reasons are judged by; ``active`` is the current reason."""

    active: WindowReason | None
    air: Air
    inputs: InputSummary
    season: Season | None
    options: Options

    def is_drier(self, margin: float) -> bool:
        """Outdoor dew point at least ``margin`` below the indoor one."""
        air = self.air
        return (
            air.indoor_dew_point is not None
            and air.outdoor_dew_point is not None
            and air.outdoor_dew_point <= air.indoor_dew_point - margin
        )

    @property
    def co2(self) -> bool:
        limit = self.options.window_co2
        if self.active is WindowReason.CO2:
            limit -= CO2_HYSTERESIS
        return self.inputs.co2_max is not None and self.inputs.co2_max >= limit

    @property
    def cooling(self) -> bool:
        air, options = self.air, self.options
        if self.season is not Season.SUMMER or air.indoor is None:
            return False
        if self.active is WindowReason.COOLING:
            target = options.bypass_indoor_target - options.bypass_hysteresis
            difference = margin = 0.0
        else:
            target = options.bypass_indoor_target
            difference = options.bypass_temperature_difference
            margin = options.bypass_dew_point_margin
        return (
            air.outdoor is not None
            and air.indoor >= target
            and air.outdoor <= air.indoor - difference
            and self.is_drier(margin)
        )

    @property
    def humidity(self) -> bool:
        if self.active is WindowReason.HUMIDITY:
            limit, margin = self.options.humidity_high_start, 0.0
        else:
            limit = self.options.humidity_high_end
            margin = self.options.bypass_dew_point_margin
        h_max = self.inputs.h_max
        return h_max is not None and h_max >= limit and self.is_drier(margin)

    @property
    def heat(self) -> bool:
        air, options = self.air, self.options
        if (
            self.season is not Season.SUMMER
            or air.indoor is None
            or air.outdoor is None
        ):
            return False
        margin = 0.0 if self.active is WindowReason.HEAT else HEAT_MARGIN
        return (
            air.indoor >= options.bypass_indoor_target - options.bypass_hysteresis
            and air.outdoor > air.indoor + margin
        )

    @property
    def humid(self) -> bool:
        indoor, outdoor = self.air.indoor_dew_point, self.air.outdoor_dew_point
        if self.season is not Season.SUMMER or indoor is None or outdoor is None:
            return False
        margin = (
            0.0
            if self.active is WindowReason.HUMID
            else self.options.bypass_dew_point_margin
        )
        return outdoor > indoor + margin

    def cold(self, open_for: timedelta) -> bool:
        """Winter and the windows open for the airing duration."""
        duration, outdoor = self.options.window_airing_duration, self.air.outdoor
        return (
            self.season is Season.WINTER
            and bool(duration)
            and outdoor is not None
            and outdoor < self.options.season_threshold
            and open_for >= duration
        )


def _reason_to_close(
    situation: _Situation,
    *,
    warning: bool,
    alarm: str | None,
    blocked: str | None,
    open_for: timedelta,
) -> WindowReason | None:
    if warning:
        return WindowReason.WARNING
    if alarm is not None and not is_unavailable(alarm) and alarm != "disarmed":
        return WindowReason.ALARM
    if blocked == "on":
        return WindowReason.BLOCKED
    co2 = situation.inputs.co2_max
    if co2 is not None and co2 >= situation.options.window_co2:
        return None
    if situation.heat:
        return WindowReason.HEAT
    if situation.humid:
        return WindowReason.HUMID
    return WindowReason.COLD if situation.cold(open_for) else None


def _reason_to_open(situation: _Situation) -> WindowReason | None:
    if situation.co2:
        return WindowReason.CO2
    if situation.cooling:
        return WindowReason.COOLING
    return WindowReason.HUMIDITY if situation.humidity else None


def _wanted(
    state: ControllerState,
    readings: Readings,
    states: Mapping[str, InputValue],
    options: Options,
    now: datetime,
    *,
    open_windows: bool,
) -> _Hint | None:
    """Return the first matching hint, before the waiting time."""

    def value(entity_id: str | None) -> str | None:
        entity = states.get(entity_id) if entity_id else None
        return entity.state if entity is not None else None

    warning = bool(state.safety.blocking)
    alarm, blocked = (
        value(options.window_alarm_entity),
        value(options.window_block_entity),
    )
    situation = _Situation(
        active=state.window_hint[1] if state.window_hint else None,
        air=read_air(readings),
        inputs=readings.summary(),
        season=state.season,
        options=options,
    )
    if open_windows:
        opened = state.window_open_since or now
        reason = _reason_to_close(
            situation,
            warning=warning,
            alarm=alarm,
            blocked=blocked,
            open_for=now - opened,
        )
        return (WindowHint.CLOSE, reason) if reason else None
    if (
        warning
        or readings.presence_home is False
        or (options.window_alarm_entity and alarm != "disarmed")
        or (options.window_block_entity and blocked != "off")
    ):
        return None
    reason = _reason_to_open(situation)
    return (WindowHint.OPEN, reason) if reason else None


def _notify(
    state: ControllerState,
    open_windows: tuple[str, ...],
    options: Options,
    now: datetime,
) -> tuple[ControllerState, tuple[Effect, ...]]:
    """Send a new hint or clear an ended one (BHV-73)."""
    notice = state.window_notice
    if state.window_hint is None:
        if notice is None or not notice.shown:
            return state, ()
        return (
            replace(state, window_notice=replace(notice, shown=False)),
            (ClearNotification(tag=NotificationTag.WINDOW),),
        )
    hint, reason = state.window_hint
    immediate = reason in IMMEDIATE
    if notice is not None and notice.hint is hint:
        if notice.shown and (notice.reason is reason or not immediate):
            return state, ()
        if not immediate and now - notice.at < REPEAT_AFTER:
            return state, ()
    if not immediate and in_window(
        now.time().replace(tzinfo=None), options.night_start, options.night_end
    ):
        if notice is None or not notice.shown:
            return state, ()
        # The other hint is shown and outdated; this one waits for the morning.
        return (
            replace(state, window_notice=replace(notice, shown=False)),
            (ClearNotification(tag=NotificationTag.WINDOW),),
        )
    kind = (
        NotifyKind.WINDOW_OPEN if hint is WindowHint.OPEN else NotifyKind.WINDOW_CLOSE
    )
    return (
        replace(
            state,
            window_notice=WindowNotice(hint=hint, reason=reason, at=now, shown=True),
        ),
        (Notify(kind=kind, window=reason, open_windows=open_windows),),
    )


def update_windows(
    state: ControllerState,
    readings: Readings,
    states: Mapping[str, InputValue],
    options: Options,
    now: datetime,
    *,
    in_grace: bool,
) -> tuple[ControllerState, WindowDecision | None, tuple[Effect, ...]]:
    """Decide the window hint and its notification."""
    if not options.window_hints_enabled:
        notice = state.window_notice
        state = replace(
            state,
            window_hint=None,
            window_waiting=None,
            window_open_since=None,
            window_notice=None,
        )
        if notice is not None and notice.shown:
            return state, None, (ClearNotification(tag=NotificationTag.WINDOW),)
        return state, None, ()
    open_windows = tuple(
        entity_id
        for entity_id in options.window_sensors
        if (entity := states.get(entity_id)) is not None and entity.state == "on"
    )
    state = replace(
        state,
        window_open_since=(state.window_open_since or now) if open_windows else None,
    )
    notice = state.window_notice
    if not state.started and notice is not None and notice.shown:
        # After a load the phones still show the hint: it goes on, or it is
        # cleared after the startup grace.
        state = replace(state, window_hint=(notice.hint, notice.reason))
    effects: tuple[Effect, ...] = ()
    if not in_grace:
        wanted = _wanted(
            state, readings, states, options, now, open_windows=bool(open_windows)
        )
        current, waiting = state.window_hint, state.window_waiting
        if (
            wanted is None
            or (current is not None and current[0] is wanted[0])
            or wanted[1] in IMMEDIATE
            or wanted[1] is WindowReason.COLD  # waited for the airing duration
            or (
                waiting is not None
                and waiting[0] is wanted[0]
                and now - waiting[1] >= HOLD
            )
        ):
            state = replace(state, window_hint=wanted, window_waiting=None)
        elif waiting is None or waiting[0] is not wanted[0]:
            state = replace(state, window_hint=None, window_waiting=(wanted[0], now))
        state, effects = _notify(state, open_windows, options, now)
    air = read_air(readings)
    current_hint = None if in_grace else state.window_hint
    hint, reason = current_hint or (WindowHint.NONE, None)
    return (
        state,
        WindowDecision(
            hint=hint,
            reason=reason,
            open_windows=open_windows,
            indoor_temperature=air.indoor,
            outdoor_temperature=air.outdoor,
            indoor_dew_point=air.indoor_dew_point,
            outdoor_dew_point=air.outdoor_dew_point,
        ),
        effects,
    )
