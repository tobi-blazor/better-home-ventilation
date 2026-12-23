"""Season, bypass and bypass boost in Home Assistant (BHV-60…64, 07-summer.md)."""

from __future__ import annotations

from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.better_home_ventilation.const import (
    EVENT_BYPASS_CHANGED,
    SUBENTRY_READINESS_CONDITION,
)
from custom_components.better_home_ventilation.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.better_home_ventilation.issues import configured_targets
from custom_components.better_home_ventilation.logbook import async_describe_events

from .common import (
    BYPASS_SELECT,
    HUMIDITY_LIVING,
    INDOOR_TEMPERATURE,
    NUMBER_FLOW,
    OUTDOOR_HUMIDITY,
    OUTDOOR_TEMPERATURE,
    SEASON_BOOLEAN,
    STANDBY_SWITCH,
    SUMMER_OPTIONS,
    MockUnit,
    advance,
    form_input,
    schema_fields,
    suggested,
)
from .test_controller import controller_of, readiness, setup_entry
from .test_lifecycle import register

SEASON = "sensor.ventilation_season"
BYPASS = "binary_sensor.ventilation_bypass"


@pytest.fixture(autouse=True)
def daytime(freezer: FrozenDateTimeFactory) -> None:
    """Run every test at 13:00 local time, outside the night window."""
    freezer.move_to("2026-07-15T20:00:00+00:00")


def _positions(unit: MockUnit) -> list[str]:
    return [
        call.data["option"]
        for call in unit.calls_for("select", "select_option")
        if call.data["entity_id"] == BYPASS_SELECT
    ]


# --- Entities and control -----------------------------------------------------------


@pytest.mark.usefixtures("entities")
async def test_entities_only_when_configured(
    hass: HomeAssistant, unit: MockUnit
) -> None:
    """No season source, no bypass: no entities; the season needs only a sensor."""
    entry = await setup_entry(hass)
    assert hass.states.get(SEASON) is None
    assert hass.states.get(BYPASS) is None

    options = {**entry.options, "outdoor_temperature_sensor": OUTDOOR_TEMPERATURE}
    hass.config_entries.async_update_entry(entry, options=options)
    await hass.async_block_till_done()
    season = hass.states.get(SEASON)
    assert season is not None
    assert season.state == "unknown"  # not a daily mean yet
    assert season.attributes["outdoor_mean"] == 18.0
    assert season.attributes["outdoor_mean_hours"] == 1
    assert hass.states.get(BYPASS) is None

    without = {
        key: value
        for key, value in options.items()
        if key != "outdoor_temperature_sensor"
    }
    hass.config_entries.async_update_entry(entry, options=without)
    await hass.async_block_till_done()
    assert er.async_get(hass).async_get(SEASON) is None


@pytest.mark.usefixtures("entities")
async def test_bhv61_bypass_opens_and_closes(
    hass: HomeAssistant, unit: MockUnit, freezer: FrozenDateTimeFactory
) -> None:
    """Nothing during the grace, then open, boost, event and logbook; then closed."""
    events = async_capture_events(hass, EVENT_BYPASS_CHANGED)
    entry = await setup_entry(hass, **SUMMER_OPTIONS)
    state = hass.states.get(BYPASS)
    assert state is not None
    assert state.state == "unknown"  # the select shows "Auto"
    assert state.attributes["reason"] == "startup"
    assert _positions(unit) == []

    await advance(hass, freezer, 61)
    assert _positions(unit) == ["Open"]
    state = hass.states.get(BYPASS)
    assert state is not None
    assert state.state == "on"
    assert state.attributes["device_class"] == "opening"
    assert state.attributes["target"] == "open"
    assert state.attributes["reason"] == "cooling"
    assert state.attributes["indoor_temperature"] == 26.0
    assert state.attributes["outdoor_temperature"] == 18.0
    assert state.attributes["indoor_dew_point"] == 13.1
    assert state.attributes["outdoor_dew_point"] == 7.4
    season = hass.states.get(SEASON)
    assert season is not None
    assert season.state == "summer"

    await advance(hass, freezer, 301)
    reason = hass.states.get("sensor.ventilation_reason")
    assert reason is not None
    assert reason.state == "bypass_boost"
    setpoint = hass.states.get("sensor.ventilation_setpoint")
    assert setpoint is not None
    assert setpoint.attributes["contributions"]["bypass_boost"] == 300

    hass.states.async_set(SEASON_BOOLEAN, "off")
    await hass.async_block_till_done()
    await advance(hass, freezer, 11)  # debounced
    assert _positions(unit) == ["Open", "Closed"]
    state = hass.states.get(BYPASS)
    assert state is not None
    assert state.state == "off"

    assert [
        (event.data["position"], event.data["reason"], event.data["entry_id"])
        for event in events
    ] == [("open", "cooling", entry.entry_id), ("closed", "winter", entry.entry_id)]
    described: dict[str, Any] = {}
    async_describe_events(hass, lambda _, kind, text: described.update({kind: text}))
    assert described[EVENT_BYPASS_CHANGED](events[0]) == {
        "name": "Ventilation",
        "message": "opened the bypass (cooling with outdoor air)",
        "entity_id": BYPASS,
    }


@pytest.mark.usefixtures("entities")
async def test_bhv61_bypass_switch(
    hass: HomeAssistant, unit: MockUnit, freezer: FrozenDateTimeFactory
) -> None:
    """A switch with inverted meaning (on = heat recovery) is switched off to open."""
    hass.states.async_set("switch.unit_heat_recovery", "on")
    await setup_entry(
        hass,
        **{
            **SUMMER_OPTIONS,
            "bypass_entity": "switch.unit_heat_recovery",
            "bypass_open_state": "off",
            "bypass_closed_state": "on",
        },
    )
    await advance(hass, freezer, 61)
    state = hass.states.get("switch.unit_heat_recovery")
    assert state is not None
    assert state.state == "off"
    bypass = hass.states.get(BYPASS)
    assert bypass is not None
    assert bypass.state == "on"


@pytest.mark.usefixtures("entities")
async def test_bhv61_fahrenheit_sensors(
    hass: HomeAssistant, unit: MockUnit, freezer: FrozenDateTimeFactory
) -> None:
    """Sensors in °F are converted; a non-numeric state stays an invalid input."""
    fahrenheit = {"device_class": "temperature", "unit_of_measurement": "°F"}
    hass.states.async_set(OUTDOOR_TEMPERATURE, "64.4", fahrenheit)
    hass.states.async_set(INDOOR_TEMPERATURE, "78.8", fahrenheit)
    entry = await setup_entry(hass, **SUMMER_OPTIONS)
    await advance(hass, freezer, 61)
    state = hass.states.get(BYPASS)
    assert state is not None
    assert state.attributes["indoor_temperature"] == 26.0
    assert state.attributes["outdoor_temperature"] == 18.0
    hass.states.async_set(OUTDOOR_TEMPERATURE, "unavailable", fahrenheit)
    await hass.async_block_till_done()
    await advance(hass, freezer, 11)
    decision = controller_of(entry).current_decision
    assert decision is not None
    assert decision.invalid_inputs == (OUTDOOR_TEMPERATURE,)


@pytest.mark.usefixtures("entities")
async def test_failing_bypass_does_not_stop_the_flow(
    hass: HomeAssistant, unit: MockUnit, freezer: FrozenDateTimeFactory
) -> None:
    """A bypass call that fails raises write_failed; the flow is still written."""
    unit.fail.add(BYPASS_SELECT)
    entry = await setup_entry(hass, **SUMMER_OPTIONS)
    await advance(hass, freezer, 61)
    assert unit.calls_for("number", "set_value")
    await advance(hass, freezer, 5)
    decision = controller_of(entry).current_decision
    assert decision is not None
    assert "write_failed" in [str(problem.key) for problem in decision.problems]


@pytest.mark.usefixtures("entities")
async def test_rename_missing_entities_and_diagnostics(
    hass: HomeAssistant, unit: MockUnit
) -> None:
    """The 0.4 entities are followed, checked and part of the download."""
    registry = register(hass, BYPASS_SELECT)
    entry = await setup_entry(hass, **SUMMER_OPTIONS, bypass_lock_entity=STANDBY_SWITCH)
    targets = configured_targets(entry)
    assert {
        BYPASS_SELECT,
        SEASON_BOOLEAN,
        OUTDOOR_TEMPERATURE,
        OUTDOOR_HUMIDITY,
        INDOOR_TEMPERATURE,
        STANDBY_SWITCH,
    } <= set(targets)
    registry.async_update_entity(BYPASS_SELECT, new_entity_id="select.main_bypass")
    hass.states.async_set("select.main_bypass", "Auto")
    await hass.async_block_till_done()
    assert entry.options["bypass_entity"] == "select.main_bypass"
    data = await async_get_config_entry_diagnostics(hass, entry)
    assert data["entities"]["select.main_bypass"]["state"] == "Auto"
    assert data["entities"][OUTDOOR_HUMIDITY]["state"] == "50"
    assert data["decisions"][-1]["bypass"]["reason"] == "startup"
    assert data["stored_state"]["season"] == "summer"


# --- Options flow --------------------------------------------------------------------


async def _open(hass: HomeAssistant, entry: Any, step: str = "summer") -> Any:
    result = await hass.config_entries.options.async_init(entry.entry_id)
    return await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": step}
    )


async def _submit(hass: HomeAssistant, result: Any, **changes: Any) -> Any:
    return await hass.config_entries.options.async_configure(
        result["flow_id"], form_input(result, **changes)
    )


INPUT = {key: value for key, value in SUMMER_OPTIONS.items() if "_state" not in key}


@pytest.mark.usefixtures("entities")
async def test_summer_step_with_bypass(hass: HomeAssistant, unit: MockUnit) -> None:
    """The bypass entity leads to its positions; both forms are saved together."""
    entry = await setup_entry(hass)
    result = await _submit(hass, await _open(hass, entry), **INPUT)
    assert result["step_id"] == "bypass_positions"
    assert result["description_placeholders"] == {"entity": "unit bypass"}
    selector = schema_fields(result["data_schema"])["bypass_open_state"][2]
    assert selector.config["options"] == ["Auto", "Closed", "Open"]
    assert suggested(result["data_schema"], "bypass_open_state") is None
    same = {"bypass_open_state": "Open", "bypass_closed_state": "Open"}
    result = await _submit(hass, result, **same)
    assert result["errors"] == {"base": "bypass_positions"}
    result = await _submit(hass, result, bypass_closed_state="Closed")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    for key, value in SUMMER_OPTIONS.items():
        assert entry.options[key] == value

    # Opened again: the positions are pre-filled; without the entity they go.
    form = await _open(hass, entry)
    result = await _submit(hass, form)
    assert suggested(result["data_schema"], "bypass_open_state") == "Open"
    form = await _open(hass, entry)
    user_input = form_input(form)
    del user_input["bypass"]["bypass_entity"]
    result = await hass.config_entries.options.async_configure(
        form["flow_id"], user_input
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert not {"bypass_entity", "bypass_open_state", "bypass_closed_state"} & set(
        result["data"]
    )


@pytest.mark.usefixtures("entities")
async def test_summer_step_switch_and_season_states(
    hass: HomeAssistant, unit: MockUnit
) -> None:
    """A switch is pre-filled with on = open; the season offers the HVAC modes."""
    hass.states.async_set("climate.heat_pump", "cool", {"hvac_modes": ["heat", "cool"]})
    entry = await setup_entry(hass, season_entity="climate.heat_pump")
    form = await _open(hass, entry)
    states = schema_fields(form["data_schema"])["season_summer_states"][2]
    assert states.config["options"] == ["heat", "cool"]
    result = await _submit(
        hass,
        form,
        **{
            **INPUT,
            "season_entity": "climate.heat_pump",
            "season_summer_states": ["cool"],
            "bypass_entity": STANDBY_SWITCH,
        },
    )
    assert result["step_id"] == "bypass_positions"
    assert suggested(result["data_schema"], "bypass_open_state") == "on"
    assert suggested(result["data_schema"], "bypass_closed_state") == "off"


@pytest.mark.usefixtures("entities")
@pytest.mark.parametrize(
    ("changes", "errors"),
    [
        ({"outdoor_humidity_sensor": None}, {"bypass": "bypass_inputs"}),
        ({"indoor_temperature_sensors": []}, {"bypass": "bypass_inputs"}),
        (
            {"outdoor_humidity_sensor": "sensor.nowhere"},
            {"bypass": "sensor_not_found"},
        ),
        (
            {"outdoor_humidity_sensor": HUMIDITY_LIVING},
            {"bypass": "duplicate_sensor"},
        ),
        (
            {"indoor_temperature_sensors": [OUTDOOR_TEMPERATURE]},
            {"bypass": "duplicate_sensor"},
        ),
        ({"season_entity": "sensor.unit_mode"}, {"season": "season_states_required"}),
        ({"bypass_entity": STANDBY_SWITCH}, {"bypass": "bypass_entity_in_use"}),
        (
            {"bypass_entity": "select.unit_control_mode"},
            {"bypass": "bypass_entity_in_use"},
        ),
        ({"bypass_boost_flow": 50}, {"bypass_boost": "level_range"}),
        ({"bypass_boost_night_flow": 50}, {"bypass_boost": "bypass_night_range"}),
    ],
)
async def test_summer_step_errors(
    hass: HomeAssistant, unit: MockUnit, changes: dict[str, Any], errors: dict[str, str]
) -> None:
    """Every validation rule reports on its section."""
    hass.states.async_set("sensor.unit_mode", "summer")
    entry = await setup_entry(
        hass,
        off_entity=STANDBY_SWITCH,
        subentries=[readiness("select.unit_control_mode", "Manual")],
    )
    result = await _submit(hass, await _open(hass, entry), **{**INPUT, **changes})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == errors
    # 0 = no bypass boost at night is valid.
    result = await _submit(
        hass, await _open(hass, entry), **INPUT, bypass_boost_night_flow=0
    )
    assert result["step_id"] == "bypass_positions"


@pytest.mark.usefixtures("entities")
async def test_bypass_entity_cannot_get_another_role(
    hass: HomeAssistant, unit: MockUnit
) -> None:
    """Not as actuator, off actuator or readiness condition."""
    assert await async_setup_component(hass, "homeassistant", {})
    entry = await setup_entry(hass, **SUMMER_OPTIONS)
    form = await _open(hass, entry, "actuator")
    result = await _submit(hass, form, actuator=BYPASS_SELECT)
    assert result["errors"] == {"actuator": "bypass_entity_in_use"}

    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "bypass_entity": STANDBY_SWITCH}
    )
    await hass.async_block_till_done()
    form = await _open(hass, entry, "actuator")
    result = await _submit(hass, form, actuator=NUMBER_FLOW, off_entity=STANDBY_SWITCH)
    assert result["errors"] == {"off": "bypass_entity_in_use"}

    flow: Any = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_READINESS_CONDITION), context={"source": "user"}
    )
    flow = await hass.config_entries.subentries.async_configure(
        flow["flow_id"], {"entity_id": STANDBY_SWITCH}
    )
    assert flow["errors"] == {"entity_id": "entity_is_bypass"}
