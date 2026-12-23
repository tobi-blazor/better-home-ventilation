"""Problem, safety warning, detection and bypass sensors (docs/spec/04-interface.md#entities)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import BYPASS_ENTITY_KEY, COOKING_ENTITY_KEY, SHOWER_ENTITY_KEY
from .controller import BetterVentilationConfigEntry, VentilationController
from .engine.models import AutoBoostKind, Decision
from .entity import PushedEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BetterVentilationConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the problem sensor and the sensors of configured features.

    The safety warning needs a warning source, the shower and cooking
    detection their sensors (or the cooking trigger entity), the bypass sensor
    a bypass entity.
    """
    controller = entry.runtime_data
    entities: list[BinarySensorEntity] = [ProblemSensor(controller)]
    if controller.has_warning_sources:
        entities.append(SafetyWarningSensor(controller))
    if controller.has_shower_detection:
        entities.append(
            DetectionSensor(controller, SHOWER_ENTITY_KEY, AutoBoostKind.SHOWER)
        )
    if controller.has_cooking_detection:
        entities.append(
            DetectionSensor(controller, COOKING_ENTITY_KEY, AutoBoostKind.COOKING)
        )
    if controller.options.has_bypass:
        entities.append(BypassSensor(controller))
    async_add_entities(entities)


def warnings_attribute(decision: Decision) -> list[dict[str, Any]]:
    """Return the ``warnings`` attribute: every active warning (04-interface.md)."""
    return [
        {
            "source": warning.source_name,
            "headline": warning.headline,
            "severity": str(warning.severity) if warning.severity else None,
            "overridden": warning.incident_key in decision.overridden_incidents,
            "since": warning.since,
        }
        for warning in decision.warnings
    ]


class ProblemSensor(PushedEntity, BinarySensorEntity):
    """On while any problem persists longer than ``problem_delay``."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, controller: VentilationController) -> None:
        """Initialize the sensor."""
        super().__init__(controller, "problem")

    @property
    def is_on(self) -> bool | None:
        """Return True if a problem persists longer than ``problem_delay``."""
        return self.decision.problem if self.decision else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the problems that count (persisting longer than the delay)."""
        decision = self.decision
        if decision is None:
            return {"problems": []}
        delay = self.controller.options.problem_delay
        problems: list[dict[str, Any]] = []
        for problem in decision.problems:
            if decision.time - problem.since < delay:
                continue
            item: dict[str, Any] = {"key": str(problem.key)}
            if problem.entity_id is not None:
                item["entity_id"] = problem.entity_id
            item["since"] = problem.since
            problems.append(item)
        return {"problems": problems}


class SafetyWarningSensor(PushedEntity, BinarySensorEntity):
    """On while any warning is active, overridden or not (BHV-40)."""

    _attr_device_class = BinarySensorDeviceClass.SAFETY

    def __init__(self, controller: VentilationController) -> None:
        """Initialize the sensor."""
        super().__init__(controller, "safety_warning")

    @property
    def is_on(self) -> bool | None:
        """Return True while a warning is active."""
        return bool(self.decision.warnings) if self.decision else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the active warnings."""
        decision = self.decision
        return {"warnings": warnings_attribute(decision) if decision else []}


class DetectionSensor(PushedEntity, BinarySensorEntity):
    """On while an auto boost of its kind is active (BHV-30, BHV-31).

    No device class; the icon comes from ``icons.json`` (``mdi:shower``,
    ``mdi:stove``).
    """

    def __init__(
        self, controller: VentilationController, key: str, kind: AutoBoostKind
    ) -> None:
        """Initialize the sensor for one auto boost kind."""
        super().__init__(controller, key)
        self._kind = kind

    @property
    def is_on(self) -> bool | None:
        """Return True while an auto boost of the kind is active."""
        decision = self.decision
        if decision is None:
            return None
        return any(boost.kind is self._kind for boost in decision.auto_boosts)


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 1)


class BypassSensor(PushedEntity, BinarySensorEntity):
    """On while the bypass entity shows open (BHV-64).

    Unknown while it shows neither position (for example "Auto") or is
    unavailable. The attributes hold the wanted position and its reason.
    """

    _attr_device_class = BinarySensorDeviceClass.OPENING

    def __init__(self, controller: VentilationController) -> None:
        """Initialize the sensor."""
        super().__init__(controller, BYPASS_ENTITY_KEY)

    @property
    def is_on(self) -> bool | None:
        """Return True if the bypass is open."""
        bypass = self.decision.bypass if self.decision else None
        return bypass.position if bypass else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the wanted position, its reason and what it is based on."""
        bypass = self.decision.bypass if self.decision else None
        if bypass is None:
            return None
        return {
            "target": "open" if bypass.open else "closed",
            "reason": str(bypass.reason),
            "indoor_temperature": _rounded(bypass.indoor_temperature),
            "outdoor_temperature": _rounded(bypass.outdoor_temperature),
            "indoor_dew_point": _rounded(bypass.indoor_dew_point),
            "outdoor_dew_point": _rounded(bypass.outdoor_dew_point),
        }
