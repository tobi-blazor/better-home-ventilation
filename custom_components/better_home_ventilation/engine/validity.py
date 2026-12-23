"""Input validity and presence (BHV-18, docs/spec/02-control.md#input-validity).

An invalid value is excluded from every calculation; it is never read as 0.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import math
from typing import Final

from .models import InputSummary, InputValue, Options, is_unavailable

#: Plausibility range of CO₂ values in ppm (inclusive). The lower bound is far
#: below outdoor air (about 420 ppm) on purpose: a miscalibrated sensor that
#: reads 190-250 ppm at night still shows a rise in CO₂ and stays usable.
CO2_RANGE: Final = (100.0, 10000.0)
#: Plausibility range of relative humidity in % (inclusive).
HUMIDITY_RANGE: Final = (0.0, 100.0)
#: Plausibility range of indoor and outdoor temperatures in °C (inclusive).
TEMPERATURE_RANGE: Final = (-50.0, 60.0)
#: Cooking sensors (IAQ index, VOC, …) have no common unit: any finite value.
ANY_RANGE: Final = (-math.inf, math.inf)

_HOME_STATES: Final = frozenset({"home", "on"})


def parse_float(state: str | None) -> float | None:
    """Parse a state as a finite float; None for anything else."""
    if state is None or is_unavailable(state):
        return None
    try:
        value = float(state)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def numeric_value(
    value: InputValue | None,
    *,
    now: datetime,
    stale_timeout: timedelta,
    valid_range: tuple[float, float],
) -> float | None:
    """Return the valid numeric value of an input, or None if it is invalid.

    Invalid: missing entity, ``unavailable``/``unknown``/empty, not a finite
    float, ``last_reported`` older than ``stale_timeout``, or outside
    ``valid_range``.
    """
    if value is None:
        return None
    number = parse_float(value.state)
    if number is None:
        return None
    if value.last_reported is not None and now - value.last_reported > stale_timeout:
        return None
    low, high = valid_range
    if not low <= number <= high:
        return None
    return number


def is_home(value: InputValue | None) -> bool:
    """Return True if a presence entity counts as "home".

    ``home`` (person, device_tracker), ``on`` (binary_sensor, input_boolean)
    or a number > 0 (zone). Missing, ``unavailable`` and ``unknown`` count as
    home (fail-safe: no away reduction on missing data).
    """
    if value is None or value.state is None or is_unavailable(value.state):
        return True
    state = value.state.strip().lower()
    if state in _HOME_STATES:
        return True
    number = parse_float(state)
    return number is not None and number > 0


@dataclass(frozen=True, kw_only=True)
class Readings:
    """Valid input values of one evaluation, in configuration order.

    ``detectors`` holds the valid values of the bathroom humidity and cooking
    sensors (0.3), which feed only the detectors. The temperatures (°C) and
    the outdoor humidity feed only the summer operation (0.4).
    """

    co2: tuple[tuple[str, float], ...]
    humidity: tuple[tuple[str, float], ...]
    invalid: tuple[str, ...]
    presence_home: bool | None
    detectors: Mapping[str, float] = field(default_factory=dict)
    indoor_temperature: tuple[tuple[str, float], ...] = ()
    outdoor_temperature: float | None = None
    outdoor_humidity: float | None = None

    def summary(self) -> InputSummary:
        """Aggregate the readings for the decision record."""
        co2_entity, co2_max = _max(self.co2)
        h_entity, h_max = _max(self.humidity)
        h_mean = (
            sum(value for _, value in self.humidity) / len(self.humidity)
            if self.humidity
            else None
        )
        return InputSummary(
            co2_max=co2_max,
            co2_max_entity=co2_entity,
            h_max=h_max,
            h_max_entity=h_entity,
            h_mean=h_mean,
            presence_home=self.presence_home,
        )


def _max(values: Sequence[tuple[str, float]]) -> tuple[str | None, float | None]:
    """Highest value and its entity; on a tie the first configured entity wins."""
    best: tuple[str | None, float | None] = (None, None)
    for entity_id, value in values:
        if best[1] is None or value > best[1]:
            best = (entity_id, value)
    return best


def read_inputs(
    states: Mapping[str, InputValue], options: Options, now: datetime
) -> Readings:
    """Validate the room and detector inputs and evaluate presence.

    Invalid bathroom humidity and cooking sensors are invalid inputs as well
    (``invalid_inputs``, problem ``inputs_invalid``), and so are the sensors
    of the summer operation and an unavailable season or lock entity, window
    sensor, alarm or block entity of the window hints.
    """
    invalid: list[str] = []

    def collect(
        entity_ids: Sequence[str], valid_range: tuple[float, float]
    ) -> tuple[tuple[str, float], ...]:
        valid: list[tuple[str, float]] = []
        for entity_id in entity_ids:
            value = numeric_value(
                states.get(entity_id),
                now=now,
                stale_timeout=options.stale_timeout,
                valid_range=valid_range,
            )
            if value is None:
                if entity_id not in invalid:
                    invalid.append(entity_id)
            else:
                valid.append((entity_id, value))
        return tuple(valid)

    co2 = collect(options.co2_sensors, CO2_RANGE)
    humidity = collect(options.humidity_sensors, HUMIDITY_RANGE)
    detectors = dict(
        (
            *collect(options.bathroom_humidity_sensors, HUMIDITY_RANGE),
            *collect(options.cooking_sensors, ANY_RANGE),
        )
    )
    indoor = collect(options.indoor_temperature_sensors, TEMPERATURE_RANGE)

    def single(entity_id: str | None, valid_range: tuple[float, float]) -> float | None:
        values = collect((entity_id,) if entity_id else (), valid_range)
        return values[0][1] if values else None

    outdoor_temperature = single(options.outdoor_temperature_sensor, TEMPERATURE_RANGE)
    outdoor_humidity = single(options.outdoor_humidity_sensor, HUMIDITY_RANGE)
    for entity_id in (
        options.season_entity,
        options.bypass_lock_entity,
        *options.window_entities,
    ):
        if entity_id is None or entity_id in invalid:
            continue
        value = states.get(entity_id)
        if value is None or is_unavailable(value.state):
            invalid.append(entity_id)
    presence_home = (
        any(is_home(states.get(entity_id)) for entity_id in options.presence_entities)
        if options.presence_entities
        else None
    )
    return Readings(
        co2=co2,
        humidity=humidity,
        invalid=tuple(invalid),
        presence_home=presence_home,
        detectors=detectors,
        indoor_temperature=indoor,
        outdoor_temperature=outdoor_temperature,
        outdoor_humidity=outdoor_humidity,
    )
