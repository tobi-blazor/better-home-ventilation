"""Window hints in Home Assistant (BHV-70…74, docs/spec/08-windows.md)."""

from __future__ import annotations

from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.better_home_ventilation.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.better_home_ventilation.issues import configured_targets

from .common import (
    CO2_LIVING,
    INDOOR_TEMPERATURE,
    OUTDOOR_HUMIDITY,
    OUTDOOR_TEMPERATURE,
    SEASON_BOOLEAN,
    MockUnit,
    advance,
    form_input,
    suggested,
)
from .test_controller import setup_entry
from .test_safety import set_state

HINT = "sensor.ventilation_window_hint"
WINDOW = "binary_sensor.living_room_window"
ALARM = "alarm_control_panel.home"
RAIN = "binary_sensor.rain"
PHONE = "mobile_app_example_phone"
WINDOW_OPTIONS: dict[str, Any] = {
    "window_hints_enabled": True,
    "window_sensors": [WINDOW],
    "window_alarm_entity": ALARM,
    "window_block_entity": RAIN,
    "season_entity": SEASON_BOOLEAN,
    "outdoor_temperature_sensor": OUTDOOR_TEMPERATURE,
    "outdoor_humidity_sensor": OUTDOOR_HUMIDITY,
    "indoor_temperature_sensors": [INDOOR_TEMPERATURE],
}


@pytest.fixture(autouse=True)
def windows(
    hass: HomeAssistant, entities: None, freezer: FrozenDateTimeFactory
) -> None:
    """Add the window entities; 13:00 local time, outside the night window."""
    freezer.move_to("2026-07-15T20:00:00+00:00")
    hass.states.async_set(WINDOW, "off", {"friendly_name": "Living room window"})
    hass.states.async_set(ALARM, "disarmed")
    hass.states.async_set(RAIN, "off")


async def test_bhv74_sensor_and_notifications(
    hass: HomeAssistant, unit: MockUnit, freezer: FrozenDateTimeFactory
) -> None:
    """Cooling: open; the window opens: cleared; rain: close with its name."""
    phone = async_mock_service(hass, "notify", PHONE)
    entry = await setup_entry(hass, notify_services=[PHONE], **WINDOW_OPTIONS)
    state = hass.states.get(HINT)
    assert state is not None
    assert state.state == "none"
    await advance(hass, freezer, 61)
    assert phone == []
    await advance(hass, freezer, 601)

    state = hass.states.get(HINT)
    assert state is not None
    assert state.state == "open"
    assert state.attributes["options"] == ["none", "open", "close"]
    assert state.attributes["reason"] == "cooling"
    assert state.attributes["open_windows"] == []
    assert state.attributes["indoor_temperature"] == 26.0
    assert state.attributes["outdoor_dew_point"] == 7.4
    tag = f"bhv_{entry.entry_id[:8]}_window"
    assert [call.data for call in phone] == [
        {
            "title": "Open windows",
            "message": "It is cooler and drier outside: the house can be cooled now.",
            "data": {"tag": tag},
        }
    ]

    await set_state(hass, WINDOW, "on", {"friendly_name": "Living room window"})
    await advance(hass, freezer, 11)
    assert phone[-1].data == {"message": "clear_notification", "data": {"tag": tag}}

    await set_state(hass, RAIN, "on")
    await advance(hass, freezer, 11)
    state = hass.states.get(HINT)
    assert state is not None
    assert state.state == "close"
    assert state.attributes["open_windows"] == [WINDOW]
    assert phone[-1].data["title"] == "Close windows"
    assert phone[-1].data["message"] == (
        "Windows should stay closed now. Open: Living room window."
    )


async def test_bhv73_notifications_can_be_switched_off(
    hass: HomeAssistant, unit: MockUnit, freezer: FrozenDateTimeFactory
) -> None:
    """Without ``notify_windows`` only the sensor shows the hint."""
    phone = async_mock_service(hass, "notify", PHONE)
    hass.states.async_set(WINDOW, "on")
    hass.states.async_set(RAIN, "on")
    await setup_entry(
        hass, notify_services=[PHONE], notify_windows=False, **WINDOW_OPTIONS
    )
    await advance(hass, freezer, 61)
    state = hass.states.get(HINT)
    assert state is not None
    assert state.state == "close"
    assert phone == []


async def test_bhv70_options_step(hass: HomeAssistant, unit: MockUnit) -> None:
    """Off by default; the step switches the hints on, and off removes the sensor."""
    entry = await setup_entry(hass)
    assert hass.states.get(HINT) is None

    async def open_step() -> Any:
        result = await hass.config_entries.options.async_init(entry.entry_id)
        return await hass.config_entries.options.async_configure(
            result["flow_id"], {"next_step_id": "windows"}
        )

    result = await open_step()
    assert suggested(result["data_schema"], "window_hints_enabled") is False
    assert suggested(result["data_schema"], "window_co2") == 1400
    assert suggested(result["data_schema"], "window_airing_duration") == {
        "hours": 0,
        "minutes": 10,
        "seconds": 0,
    }
    changes = {"window_hints_enabled": True, "window_alarm_entity": ALARM}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        form_input(result, **changes, window_sensors=["binary_sensor.missing"]),
    )
    assert result["errors"] == {"window_sensors": "sensor_not_found"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        form_input(result, **changes, window_sensors=[WINDOW]),
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["window_sensors"] == [WINDOW]
    assert entry.options["window_airing_duration"] == 600
    assert hass.states.get(HINT) is not None

    result = await open_step()
    await hass.config_entries.options.async_configure(
        result["flow_id"], form_input(result, window_hints_enabled=False)
    )
    await hass.async_block_till_done()
    assert er.async_get(hass).async_get(HINT) is None


async def test_bhv70_hints_need_an_input(hass: HomeAssistant, unit: MockUnit) -> None:
    """Neither CO₂ nor temperatures nor a window contact: `window_inputs`."""
    entry = await setup_entry(hass, co2_sensors=[])
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "windows"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], form_input(result, window_hints_enabled=True)
    )
    assert result["errors"] == {"window_hints_enabled": "window_inputs"}


async def test_diagnostics_and_repairs(hass: HomeAssistant, unit: MockUnit) -> None:
    """The arming mode is reduced; the window entities are watched for removal."""
    hass.states.async_set(ALARM, "armed_vacation")
    entry = await setup_entry(hass, **WINDOW_OPTIONS)
    data = await async_get_config_entry_diagnostics(hass, entry)
    assert data["entities"][ALARM]["state"] == "armed"
    assert data["entities"][WINDOW]["state"] == "off"
    assert "armed_vacation" not in str(data)
    assert {WINDOW, ALARM, RAIN, CO2_LIVING} <= set(configured_targets(entry))
