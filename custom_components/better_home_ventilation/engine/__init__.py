"""Pure control engine of Better Home Ventilation.

Nothing in this package imports ``homeassistant``, does I/O, reads the clock or
logs; ``now`` is always passed in. Only relative imports are used inside the
package, so it can be imported as ``engine`` (engine tests without Home
Assistant) and as ``custom_components.better_home_ventilation.engine``.
See docs/spec/05-architecture.md#engine-and-glue.

Public API: :func:`evaluate` and :func:`apply_command`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from .demand import compute_demand, quiet_limit_applies, update_dryness
from .detector import DetectorUpdate, active_kinds, kind_deadline, update_detectors
from .mapping import (
    adjacent_stage,
    current_native,
    flow_range,
    flow_to_native,
    native_to_flow,
    off_native,
    same_native,
)
from .models import (
    AUTO_BOOST_MODES,
    EVENT_MODE_CHANGED,
    OFF_MODES,
    ActuatorDomain,
    AutoBoostKind,
    Boost,
    CommandRejected,
    ControllerState,
    Decision,
    Effect,
    FireEvent,
    Limit,
    Mode,
    OffMethod,
    Options,
    Problem,
    ProblemId,
    ProblemKey,
    Reason,
    SafetyRestore,
    ScheduleAt,
    Snapshot,
    Source,
    Trigger,
    TurnOff,
    TurnOn,
    WriteBlock,
    WriteFlow,
    is_unavailable,
)
from .modes import (
    SafetyUpdate,
    apply_command,
    auto_boost_levels,
    detect_external_command,
    expire_timers,
    mode_target,
    resolve_mode,
    safety_notifications,
    unit_running,
    unit_stopped,
    update_reminders,
    update_safety,
    wake_times,
)
from .readiness import ReadinessResult, check_readiness
from .safety import by_priority, warning_title
from .shaping import clamp, quantise, shape
from .summer import (
    BypassBoost,
    apply_bypass_boost,
    bypass_boost,
    decide_bypass,
    outdoor_mean,
    update_season,
    write_bypass,
)
from .validity import read_inputs
from .windows import update_windows

__all__ = ["CommandRejected", "apply_command", "evaluate"]


def evaluate(
    snapshot: Snapshot, state: ControllerState, options: Options
) -> tuple[Decision, ControllerState, list[Effect]]:
    """Run one evaluation (docs/spec/02-control.md#evaluation-loop).

    Returns the decision, the new controller state and the effects, which the
    glue executes in order: readiness corrections, off/on, write, bypass,
    notifications, events, schedule.
    """
    now = snapshot.now
    grace_until = snapshot.started_at + options.startup_grace
    in_grace = now < grace_until
    first_evaluation = not state.started
    if first_evaluation:
        # After a load the notification of a warning while control is disabled
        # is still on the phones if the loaded warnings blocked (Q14).
        state = replace(
            state,
            safety_disabled_notified=state.last_mode is Mode.DISABLED
            and bool(state.safety.blocking),
        )

    # 1. Timers, external stop/start and the warning sources change the
    #    controller state first.
    state = expire_timers(state, now)
    state = detect_external_command(state, snapshot, options)
    safety = update_safety(state, snapshot, options, in_grace=in_grace)
    state = safety.state
    if state.control_enabled and state.safety_restore is not None:
        state = replace(state, safety_restore=None)

    # 2. Inputs, dryness and the automatic demand.
    readings = read_inputs(snapshot.states, options, now)
    summary = readings.summary()
    dryness = update_dryness(
        active=state.dry_active,
        humidity_high_since=state.dry_humidity_high_since,
        h_mean=summary.h_mean,
        h_max=summary.h_max,
        options=options,
        now=now,
    )
    state = replace(
        state,
        dry_active=dryness.active,
        dry_humidity_high_since=dryness.humidity_high_since,
    )
    demand = compute_demand(readings, dryness, state.profile, options, now)

    # 3. Detectors (shower, cooking; BHV-30, BHV-31), mode and target. Auto
    #    boosts are capped while the profile applies the quiet limit (BHV-32).
    detection = update_detectors(
        state, readings.detectors, snapshot.states, options, now
    )
    state = detection.state
    auto_levels = auto_boost_levels(
        options,
        active_kinds(state),
        quiet=quiet_limit_applies(state.profile, options, now),
    )
    mode = resolve_mode(state, options, fallback=demand.fallback)
    # Summer operation (07-summer.md): season, bypass position and the bypass
    # boost, which raises the demand after the limits.
    state = update_season(
        state, readings.outdoor_temperature, snapshot.states, options, now
    )
    state, bypass = decide_bypass(
        state, readings, snapshot.states, options, now, mode=mode, in_grace=in_grace
    )
    boost = bypass_boost(
        bypass, options, now, mode=mode, profile=state.profile, dry=state.dry_active
    )
    demand = apply_bypass_boost(demand, boost)
    previous_mode = state.last_mode
    mode_changed = previous_mode is not None and mode != previous_mode
    target_raw, reason = mode_target(mode, demand, state, auto_levels)

    # 4. Readiness (in every evaluation), then the gated write. No correction
    #    while control is disabled, also not for the safety off/on.
    readiness = check_readiness(
        options.readiness_conditions,
        snapshot.states,
        state.readiness,
        now=now,
        may_correct=state.control_enabled and not in_grace,
    )
    state = replace(state, readiness=readiness.trackers)
    out = _write_stage(
        snapshot,
        state,
        options,
        mode=mode,
        target_raw=target_raw,
        bypass_reason=mode_changed or readiness.restored,
        ready=readiness.ready,
        in_grace=in_grace,
        quiet=_quiet_strict(mode, reason, demand.limits, options, boost),
    )
    bypass_write = write_bypass(
        out.state,
        bypass,
        snapshot.states,
        options,
        now,
        allowed=state.control_enabled
        and not in_grace
        and mode not in OFF_MODES
        and readiness.ready,
    )
    state = bypass_write.state
    effects: list[Effect] = [
        *readiness.corrections,
        *out.effects,
        *bypass_write.effects,
    ]
    if first_evaluation and previous_mode is Mode.SAFETY_OFF:
        # After a load: assume the phones show the wording that fits now.
        state = replace(state, safety_blocked_notified=out.off_blocked is not None)

    # 5. Notifications: safety shutdown and restart (BHV-41, BHV-43), reminders
    #    for long off states (BHV-24), window hints (BHV-73).
    state, notices = safety_notifications(
        state,
        safety,
        mode=mode,
        previous_mode=previous_mode,
        off_blocked=out.off_blocked if mode is Mode.SAFETY_OFF else None,
    )
    state, reminders, reminder_at = update_reminders(
        state,
        mode,
        options,
        now=now,
        in_grace=in_grace,
        stopped=unit_stopped(options, snapshot),
    )
    state, window, window_effects = update_windows(
        state, readings, snapshot.states, options, now, in_grace=in_grace
    )
    effects.extend((*notices, *reminders, *window_effects))

    # 6. Mode change event (BHV-52).
    blocking = by_priority(state.safety.blocking.values())
    awaiting_restart = (
        mode is Mode.SAFETY_OFF
        and not blocking
        and state.safety.restart_pending is not None
    )
    ends_at = _ends_at(state, mode, awaiting_restart=awaiting_restart)
    if mode_changed:
        trigger, source = _trigger(
            state,
            mode,
            previous_mode,
            first_evaluation=first_evaluation,
            safety=safety,
            detection=detection,
        )
        effects.append(
            FireEvent(
                event_type=EVENT_MODE_CHANGED,
                data={
                    "from_mode": str(previous_mode),
                    "to_mode": str(mode),
                    "reason": str(reason),
                    "setpoint": out.setpoint,
                    "trigger": str(trigger),
                    "source": str(source) if source is not None else None,
                    "warning": (
                        warning_title(blocking[0])
                        if mode is Mode.SAFETY_OFF and blocking
                        else None
                    ),
                    "ends_at": ends_at.isoformat() if ends_at is not None else None,
                },
            )
        )

    # 7. Problems, each with the time it first appeared.
    problem_since = {
        pid: state.problem_since.get(pid, now)
        for pid in _problem_ids(
            snapshot,
            options,
            invalid=readings.invalid,
            readiness=readiness,
            fallback=demand.fallback,
            in_grace=in_grace,
            safety=safety,
            bypass_mismatch=bypass_write.mismatch,
        )
    }
    problems = tuple(
        Problem(key=key, entity_id=entity_id, since=since)
        for (key, entity_id), since in problem_since.items()
    )

    # 8. Next scheduled evaluation (timer ends, readiness re-check, reminder,
    #    grace end).
    wake = [*readiness.wake_at, *bypass_write.wake_at, *wake_times(state)]
    if reminder_at is not None:
        wake.append(reminder_at)
    if in_grace:
        wake.append(grace_until)
    future = [when for when in wake if when > now]
    if future:
        effects.append(ScheduleAt(when=min(future)))

    state = replace(
        state,
        last_mode=mode,
        started=True,
        pending_trigger=None,
        pending_source=None,
        problem_since=problem_since,
    )
    manual = state.manual
    mean, mean_hours = outdoor_mean(state)
    decision = Decision(
        time=now,
        mode=mode,
        profile=state.profile,
        reason=reason,
        setpoint=out.setpoint,
        target=out.target,
        written=out.written,
        contributions=replace(
            demand.contributions,
            boost=manual.level
            if mode is Mode.BOOST and isinstance(manual, Boost)
            else None,
            shower=auto_levels.get(AutoBoostKind.SHOWER),
            cooking=auto_levels.get(AutoBoostKind.COOKING),
        ),
        inputs=summary,
        limits=demand.limits,
        invalid_inputs=readings.invalid,
        problems=problems,
        problem=any(now - p.since >= options.problem_delay for p in problems),
        ends_at=ends_at,
        write_blocked_by=out.blocked_by,
        off_method=out.off_method,
        actuator_value=current_native(options, snapshot.actuator),
        last_write=state.last_write,
        last_written_flow=state.last_written_flow,
        warnings=by_priority(state.safety.active.values()),
        overridden_incidents=state.safety.overridden,
        awaiting_restart=awaiting_restart,
        auto_boosts=tuple(auto for _, auto in sorted(state.auto_boosts.items())),
        season=state.season,
        outdoor_mean=mean,
        outdoor_mean_hours=mean_hours,
        bypass=bypass,
        window=window,
    )
    return decision, state, effects


def _ends_at(
    state: ControllerState, mode: Mode, *, awaiting_restart: bool
) -> datetime | None:
    """End of the current boost, pause, auto boost or restart wait (``ends_at``).

    For an auto boost it is the latest deadline of its kind (its maximum end;
    the detector may end it earlier).
    """
    if mode is Mode.SAFETY_OFF:
        restart = state.safety.restart_pending
        return restart.deadline if awaiting_restart and restart is not None else None
    for kind, auto_mode in AUTO_BOOST_MODES.items():
        if mode is auto_mode:
            return kind_deadline(state, kind)
    manual = state.manual
    return manual.until if manual is not None else None


@dataclass(frozen=True, kw_only=True)
class _Output:
    """Result of the write stage of one evaluation."""

    state: ControllerState
    setpoint: float
    target: float
    written: float | None = None
    blocked_by: WriteBlock | None = None
    off_method: OffMethod | None = None
    effects: tuple[Effect, ...] = ()
    #: The gate that kept an off state from stopping the unit (not when the
    #: unit is already stopped).
    off_blocked: WriteBlock | None = None


def _write_stage(
    snapshot: Snapshot,
    state: ControllerState,
    options: Options,
    *,
    mode: Mode,
    target_raw: float,
    bypass_reason: bool,
    ready: bool,
    in_grace: bool,
    quiet: _QuietStrict | None = None,
) -> _Output:
    """Shape the target, map it and decide off/on and writes behind the gate.

    Gate order (02-control.md#readiness-and-availability): control switch off
    -> startup grace -> availability -> readiness. A gate reason is reported
    in ``write_blocked_by`` even when no write is due. The safety off passes
    the startup grace (02-control.md#startup); while control is disabled it
    is the only write, apart from restoring the unit after it
    (``safety_when_disabled``).

    The setpoint is what the unit should run at: the written value, or
    ``current`` when nothing is written (shaping holds or a gate blocks the
    write), 0 in the off modes. ``disabled`` shows the target (shadow run,
    BHV-03).
    """
    now = snapshot.now
    actuator = snapshot.actuator
    native_now = current_native(options, actuator)
    flow_now = native_to_flow(options, native_now)
    if actuator.awaiting_confirmation and state.last_written_flow is not None:
        # The unit is still taking the last written value (02-control.md,
        # output shaping): it counts as current until the actuator confirms it.
        flow_now = state.last_written_flow
        native_now = flow_to_native(flow_now, options, actuator)
    current = flow_now if flow_now is not None else state.last_written_flow
    running = unit_running(options, snapshot)
    low, high = flow_range(options, actuator)

    def gate(*, uses_off_actuator: bool, restore: bool = False) -> WriteBlock | None:
        if mode is Mode.DISABLED and not restore:
            return WriteBlock.DISABLED
        if in_grace and mode is not Mode.SAFETY_OFF:
            return WriteBlock.GRACE
        off = snapshot.off_actuator
        if is_unavailable(actuator.state) or (
            uses_off_actuator and (off is None or is_unavailable(off.state))
        ):
            return WriteBlock.UNAVAILABLE
        if not ready:
            return WriteBlock.NOT_READY
        return None

    # Control disabled: the demand is shown, nothing is written (BHV-03),
    # except restoring the unit after a safety off (safety_when_disabled).
    if mode is Mode.DISABLED:
        target = clamp(quantise(target_raw, options.flow_quantum), low, high)
        idle = _Output(
            state=state, setpoint=target, target=target, blocked_by=WriteBlock.DISABLED
        )
        restore = state.safety_restore
        if restore is None:
            return idle
        restored = replace(state, safety_restore=None)
        if options.off_entity is not None:
            if not restore.turn_on:
                return replace(idle, state=restored)
            if (blocked := gate(uses_off_actuator=True, restore=True)) is not None:
                return replace(idle, blocked_by=blocked)
            if running is not False:
                return replace(idle, state=restored)
            return replace(
                idle,
                state=restored,
                effects=(TurnOn(entity_id=options.off_entity),),
            )
        if restore.flow is None:
            return replace(idle, state=restored)
        if (blocked := gate(uses_off_actuator=False, restore=True)) is not None:
            return replace(idle, blocked_by=blocked)
        before = flow_to_native(restore.flow, options, actuator, flow_now)
        flow = native_to_flow(options, before)
        if flow is None or same_native(before, native_now):
            return replace(idle, state=restored)
        return replace(
            idle,
            state=_written(restored, now, flow),
            written=flow,
            effects=(WriteFlow(flow=flow, native=before, bypass=True),),
        )

    # Off states: stop the unit with the off actuator or the lowest value; no
    # shaping. A safety off while control is disabled remembers how to
    # restore the unit afterwards.
    if mode in OFF_MODES:
        remember = (
            mode is Mode.SAFETY_OFF
            and not state.control_enabled
            and state.safety_restore is None
        )
        if options.off_entity is not None:
            blocked = gate(uses_off_actuator=True)
            if running is False or blocked is not None:
                return _Output(
                    state=state,
                    setpoint=0.0,
                    target=0.0,
                    blocked_by=blocked,
                    off_method=OffMethod.OFF_ACTUATOR,
                    off_blocked=blocked if running is not False else None,
                )
            stopped = replace(state, stopped_by_integration=True)
            if remember:
                stopped = replace(stopped, safety_restore=SafetyRestore(turn_on=True))
            return _Output(
                state=stopped,
                setpoint=0.0,
                target=0.0,
                off_method=OffMethod.OFF_ACTUATOR,
                effects=(TurnOff(entity_id=options.off_entity),),
            )
        lowest = off_native(options, actuator)
        blocked = gate(uses_off_actuator=False)
        if blocked is not None or same_native(native_now, lowest):
            return _Output(
                state=state,
                setpoint=0.0,
                target=0.0,
                blocked_by=blocked,
                off_method=OffMethod.MINIMUM,
                off_blocked=(blocked if not same_native(native_now, lowest) else None),
            )
        flow = native_to_flow(options, lowest) or 0.0
        written = _written(state, now, flow)
        if remember:
            written = replace(written, safety_restore=SafetyRestore(flow=flow_now))
        return _Output(
            state=written,
            setpoint=0.0,
            target=0.0,
            written=flow,
            off_method=OffMethod.MINIMUM,
            effects=(WriteFlow(flow=flow, native=lowest, bypass=True),),
        )

    # Running modes: switch the unit on again if the integration stopped it.
    target = clamp(quantise(target_raw, options.flow_quantum), low, high)
    turn_on = (
        options.off_entity is not None
        and running is False
        and state.stopped_by_integration
    )
    bypass = (
        state.bypass_pending
        or bypass_reason
        or not state.written_since_start
        or current is None
        or turn_on
    )
    blocked = gate(uses_off_actuator=turn_on)
    shaped = shape(
        target,
        current,
        bypass=bypass,
        now=now,
        last_write=state.last_write,
        options=options,
        strict_down=(
            quiet is not None and current is not None and quiet.applies(current, target)
        ),
    )
    value = shaped.value
    hold_reason = shaped.blocked_by
    # What the unit runs at when nothing is written; 0 while it waits to be
    # switched on again (stopped by the integration, a gate may keep it so).
    held = 0.0 if turn_on else (current if current is not None else target)
    native = None
    if value is not None:
        native = flow_to_native(value, options, actuator, flow_now)
        if options.actuator_domain == ActuatorDomain.SELECT:
            if not bypass and isinstance(native_now, str) and native == native_now:
                toward = flow_to_native(target, options, actuator, flow_now)
                native = adjacent_stage(options, native_now, str(toward))
            value = native_to_flow(options, native)
        if value is None or (not bypass and same_native(native, native_now)):
            value, native, hold_reason = None, None, WriteBlock.DEADBAND

    if value is None or native is None:
        return _Output(
            state=state,
            setpoint=held,
            target=target,
            blocked_by=blocked or hold_reason,
        )
    if blocked is not None:
        # Nothing reaches the unit: it keeps running at `current`.
        return _Output(
            state=replace(state, bypass_pending=state.bypass_pending or bypass_reason),
            setpoint=held,
            target=target,
            blocked_by=blocked,
        )
    effects: list[Effect] = []
    if turn_on and options.off_entity is not None:
        effects.append(TurnOn(entity_id=options.off_entity))
    effects.append(WriteFlow(flow=value, native=native, bypass=bypass))
    return _Output(
        state=replace(_written(state, now, value), bypass_pending=False),
        setpoint=value,
        target=target,
        written=value,
        effects=tuple(effects),
    )


@dataclass(frozen=True, kw_only=True)
class _QuietStrict:
    """The active quiet limit and whether it set the target."""

    max_flow: float
    capped: bool

    def applies(self, current: float, target: float) -> bool:
        """Return True if ``current`` is above the quiet limit (strict down)."""
        cap = min(self.max_flow, target) if self.capped else self.max_flow
        return current > cap


def _quiet_strict(
    mode: Mode,
    reason: Reason,
    limits: Sequence[Limit],
    options: Options,
    boost: BypassBoost | None = None,
) -> _QuietStrict | None:
    """When the quiet limit is strict for this target, or None (BHV-14).

    02-control.md#output-shaping: in ``automatic`` and ``fallback`` with the
    quiet limit active, a current flow above ``quiet_max_flow``, or above the
    target while the target is the quiet limit (reason ``quiet_limit``, e.g.
    quantised or clamped below it), is brought down without the dead band.
    The night cap of the bypass boost is strict in the same way (BHV-63).
    """
    if boost is not None and boost.night and reason is Reason.BYPASS_BOOST:
        return _QuietStrict(max_flow=boost.level, capped=True)
    if mode not in (Mode.AUTOMATIC, Mode.FALLBACK) or Limit.QUIET not in limits:
        return None
    return _QuietStrict(
        max_flow=options.quiet_max_flow, capped=reason is Reason.QUIET_LIMIT
    )


def _written(state: ControllerState, now: datetime, flow: float) -> ControllerState:
    """Record a write in the controller state."""
    return replace(
        state,
        last_write=now,
        last_written_flow=flow,
        written_since_start=True,
    )


def _trigger(
    state: ControllerState,
    mode: Mode,
    previous: Mode | None,
    *,
    first_evaluation: bool,
    safety: SafetyUpdate,
    detection: DetectorUpdate,
) -> tuple[Trigger, Source | None]:
    """Trigger and source of a mode change.

    A new warning or the immediate restart after the last warning comes
    first, then a pending command or timer, then startup, the detectors
    (start of the new auto boost, end of the previous one) and inputs.
    """
    if mode is Mode.SAFETY_OFF and safety.new_blocking:
        return Trigger.WARNING, None
    if previous is Mode.SAFETY_OFF and safety.ended_without_wait:
        return Trigger.WARNING_ENDED, None
    if state.pending_trigger is not None:
        return state.pending_trigger, state.pending_source
    if first_evaluation:
        return Trigger.STARTUP, None
    for kind, auto_mode in AUTO_BOOST_MODES.items():
        if mode is auto_mode and kind in detection.started:
            return Trigger.DETECTOR_START, None
    for kind, end_trigger in detection.ended:
        if previous is AUTO_BOOST_MODES[kind]:
            return end_trigger, None
    if mode is Mode.FALLBACK:
        return Trigger.INPUTS_LOST, None
    if previous is Mode.FALLBACK:
        return Trigger.INPUTS_RESTORED, None
    return Trigger.COMMAND, None


def _problem_ids(
    snapshot: Snapshot,
    options: Options,
    *,
    invalid: Sequence[str],
    readiness: ReadinessResult,
    fallback: bool,
    in_grace: bool,
    safety: SafetyUpdate,
    bypass_mismatch: bool,
) -> list[ProblemId]:
    """List the current problems; input problems are not raised during the grace.

    An unavailable warning source is an input problem as well (one per
    source, 03-modes.md#triggers); a failed details call is raised at once,
    and so is a missing entity (the glue reports it only after its own check,
    BHV-55).
    """
    ids: list[ProblemId] = []
    if is_unavailable(snapshot.actuator.state):
        ids.append((ProblemKey.ACTUATOR_UNAVAILABLE, options.actuator))
    if options.off_entity is not None and (
        snapshot.off_actuator is None or is_unavailable(snapshot.off_actuator.state)
    ):
        ids.append((ProblemKey.ACTUATOR_UNAVAILABLE, options.off_entity))
    if options.has_bypass:
        entity = snapshot.states.get(options.bypass_entity or "")
        if entity is None or is_unavailable(entity.state):
            ids.append((ProblemKey.ACTUATOR_UNAVAILABLE, options.bypass_entity))
        elif bypass_mismatch:
            ids.append((ProblemKey.BYPASS_MISMATCH, options.bypass_entity))
    ids.extend((ProblemKey.NOT_READY, entity_id) for entity_id in readiness.not_ready)
    if not in_grace:
        ids.extend((ProblemKey.INPUTS_INVALID, entity_id) for entity_id in invalid)
        if fallback:
            ids.append((ProblemKey.NO_VALID_CO2, None))
        ids.extend(
            (ProblemKey.WARNING_SOURCE_UNAVAILABLE, entity_id)
            for entity_id in safety.unavailable
        )
    ids.extend(
        (ProblemKey.WARNING_DETAILS_FAILED, entity_id)
        for entity_id in safety.details_failed
    )
    ids.extend(
        (ProblemKey.MISSING_ENTITY, entity_id)
        for entity_id in sorted(snapshot.missing_entities)
    )
    ids.extend((key, None) for key in sorted(snapshot.reported_problems))
    return ids
