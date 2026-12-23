"""Flow translations (C4c): every form field, section and menu option is translated.

The test walks every flow step, takes the schema that is actually shown and
checks `strings.json`, `translations/en.json` and `translations/de.json`. The
notification texts (`common`) and the repair issues are checked as well.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import selector
import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.better_home_ventilation.const import (
    CONF_ACTUATOR,
    CONF_ENTITY_ID,
    CONF_EXPECTED_STATE,
    CONF_MAX_FLOW,
    CONF_NAME,
    DOMAIN,
    SUBENTRY_READINESS_CONDITION,
    SUBENTRY_WARNING_SOURCE,
)
from custom_components.better_home_ventilation.engine.models import (
    BypassReason,
    Mode,
    ProblemKey,
    Reason,
    Season,
    WindowHint,
    WindowReason,
)
from custom_components.better_home_ventilation.issues import ENTITY_OPTIONS
from custom_components.better_home_ventilation.notifications import Action

from .common import (
    CONTROL_MODE,
    NUMBER_FLOW,
    NUMBER_RAW,
    SUMMER_OPTIONS,
    form_input,
    mock_entry,
    schema_fields,
)

INTEGRATION = Path(__file__).parents[2] / "custom_components" / DOMAIN
FILES = {
    "strings": INTEGRATION / "strings.json",
    "en": INTEGRATION / "translations" / "en.json",
    "de": INTEGRATION / "translations" / "de.json",
}
PLACEHOLDER = re.compile(r"\{(\w+)\}")

CONFIG_ERRORS = {
    "actuator_not_found",
    "duplicate_sensor",
    "max_flow_required",
    "no_inputs",
    "off_entity_is_actuator",
    "off_entity_not_found",
    "select_mapping",
    "select_options",
    "sensor_not_found",
}
OPTIONS_ERRORS = {
    "actuator_in_use",
    "actuator_not_found",
    "bypass_entity_in_use",
    "bypass_inputs",
    "bypass_night_range",
    "bypass_positions",
    "co2_range",
    "dryness_overlap",
    "duplicate_sensor",
    "fallback_range",
    "humidity_range",
    "level_range",
    "night_window",
    "no_inputs",
    "off_entity_is_actuator",
    "off_entity_not_found",
    "quiet_range",
    "reminder_too_short",
    "season_states_required",
    "select_mapping",
    "select_options",
    "sensor_not_found",
    "window_inputs",
}
OPTIONS_STEPS = (
    "actuator",
    "inputs",
    "control",
    "boosts",
    "summer",
    "windows",
    "safety",
    "notifications",
)


def _load(name: str) -> dict[str, Any]:
    return json.loads(FILES[name].read_text(encoding="utf-8"))


def _keys(tree: Any, prefix: str = "") -> set[str]:
    """Return every key path of a nested dict."""
    if not isinstance(tree, dict):
        return {prefix}
    paths: set[str] = set()
    for key, value in tree.items():
        paths |= _keys(value, f"{prefix}/{key}")
    return paths


def _assert_form(strings: dict[str, Any], steps: dict[str, Any], result: Any) -> None:
    """Assert a shown form is completely translated."""
    assert result["type"] is FlowResultType.FORM
    step = steps[result["step_id"]]
    assert step["title"]
    assert step["description"]
    used = set(PLACEHOLDER.findall(step["description"]))
    assert used <= set(result["description_placeholders"] or {}), result["step_id"]
    for key, (section_name, _, field_selector) in schema_fields(
        result["data_schema"]
    ).items():
        node = step if section_name is None else step["sections"][section_name]
        if section_name is not None:
            assert node["name"], section_name
            assert node["description"], section_name
        assert node["data"][key], key
        assert node["data_description"][key], key
        if isinstance(field_selector, selector.SelectSelector) and (
            translation_key := field_selector.config.get("translation_key")
        ):
            options = strings["selector"][translation_key]["options"]
            for option in field_selector.config["options"]:
                assert options[option], (translation_key, option)


async def _walk_flows(hass: HomeAssistant) -> list[tuple[str, Any]]:
    """Open every 0.1 form and return (category, result) pairs."""
    shown: list[tuple[str, Any]] = []
    flow = hass.config_entries.flow
    result: Any = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    shown.append(("config", result))
    result = await flow.async_configure(
        result["flow_id"],
        {CONF_NAME: "Ventilation", CONF_ACTUATOR: NUMBER_RAW, CONF_MAX_FLOW: 400},
    )
    shown.append(("config", result))
    result = await flow.async_configure(result["flow_id"], {"actuator_unit": "flow"})
    shown.append(("config", result))

    entry = mock_entry(actuator=NUMBER_FLOW)
    entry.add_to_hass(hass)
    options = hass.config_entries.options
    for step in OPTIONS_STEPS:
        result = await options.async_init(entry.entry_id)
        result = await options.async_configure(
            result["flow_id"], {"next_step_id": step}
        )
        shown.append(("options", result))
    result = await options.async_init(entry.entry_id)
    result = await options.async_configure(
        result["flow_id"], {"next_step_id": "actuator"}
    )
    result = await options.async_configure(
        result["flow_id"],
        {CONF_ACTUATOR: NUMBER_RAW, CONF_MAX_FLOW: 400, "off": {}, "range": {}},
    )
    shown.append(("options", result))

    hass.config_entries.async_update_entry(
        entry, options={**entry.options, **SUMMER_OPTIONS}
    )
    result = await options.async_init(entry.entry_id)
    result = await options.async_configure(
        result["flow_id"], {"next_step_id": "summer"}
    )
    result = await options.async_configure(result["flow_id"], form_input(result))
    shown.append(("options", result))

    subentries = hass.config_entries.subentries
    for entity_id in (CONTROL_MODE, "binary_sensor.unit_ready", "number.unit_register"):
        result = await subentries.async_init(
            (entry.entry_id, SUBENTRY_READINESS_CONDITION),
            context={"source": SOURCE_USER},
        )
        shown.append(("readiness", result))
        result = await subentries.async_configure(
            result["flow_id"], {CONF_ENTITY_ID: entity_id}
        )
        shown.append(("readiness", result))
    await subentries.async_configure(result["flow_id"], {CONF_EXPECTED_STATE: 1})
    subentry_id = next(iter(entry.subentries))
    result = await entry.start_subentry_reconfigure_flow(hass, subentry_id)
    shown.append(("readiness", result))
    shown.extend(("warning", result) for result in await _walk_warning_flows(hass))
    return shown


async def _walk_warning_flows(hass: HomeAssistant) -> list[Any]:
    """Open every warning source form (with and without filters)."""
    hass.states.async_set("sensor.example_warning_level", "1")
    hass.states.async_set("binary_sensor.example_alert", "off")
    entry = mock_entry(actuator=NUMBER_FLOW)
    entry.add_to_hass(hass)
    subentries = hass.config_entries.subentries
    shown: list[Any] = []
    result: Any = await subentries.async_init(
        (entry.entry_id, SUBENTRY_WARNING_SOURCE), context={"source": SOURCE_USER}
    )
    shown.append(result)
    result = await subentries.async_configure(
        result["flow_id"], {"source_entity": "sensor.example_warning_level"}
    )
    shown.append(result)  # trigger
    result = await subentries.async_configure(
        result["flow_id"], {"trigger": "numeric", "threshold": 1}
    )
    shown.append(result)  # filters with keywords
    await subentries.async_configure(
        result["flow_id"], {"details": "auto", "keywords": {}, "min_severity": "none"}
    )
    subentry_id = next(iter(entry.subentries))
    result = await entry.start_subentry_reconfigure_flow(hass, subentry_id)
    shown.append(result)
    result = await subentries.async_configure(
        result["flow_id"], {"source_entity": "sensor.example_warning_level"}
    )
    result = await subentries.async_configure(
        result["flow_id"], {"trigger": "numeric", "threshold": 1}
    )
    result = await subentries.async_configure(
        result["flow_id"], {"details": "none", "keywords": {}, "min_severity": "none"}
    )
    result = await entry.start_subentry_reconfigure_flow(hass, subentry_id)
    result = await subentries.async_configure(
        result["flow_id"], {"source_entity": "sensor.example_warning_level"}
    )
    result = await subentries.async_configure(
        result["flow_id"], {"trigger": "numeric", "threshold": 1}
    )
    shown.append(result)  # filters without keywords (stored `none`)
    return shown


@pytest.mark.usefixtures("entities")
@pytest.mark.parametrize("language", list(FILES))
async def test_flows_are_translated(hass: HomeAssistant, language: str) -> None:
    """Every field has data and data_description, every section a name (C4c)."""
    hass.states.async_set("binary_sensor.unit_ready", "on")
    hass.states.async_set("number.unit_register", "1")
    async_mock_service(hass, "notify", "mobile_app_example_phone")
    strings = _load(language)
    steps = {
        "config": strings["config"]["step"],
        "options": strings["options"]["step"],
        "readiness": strings["config_subentries"][SUBENTRY_READINESS_CONDITION]["step"],
        "warning": strings["config_subentries"][SUBENTRY_WARNING_SOURCE]["step"],
    }

    shown = await _walk_flows(hass)

    assert {result["step_id"] for _, result in shown} == {
        "user",
        "actuator",
        "inputs",
        "control",
        "boosts",
        "summer",
        "bypass_positions",
        "windows",
        "safety",
        "notifications",
        "actuator_mapping",
        "state",
        "reconfigure",
        "trigger",
        "filters",
    }
    for category, result in shown:
        _assert_form(strings, steps[category], result)


@pytest.mark.parametrize("language", list(FILES))
def test_menu_errors_and_aborts_are_translated(language: str) -> None:
    """Menu options, error and abort keys exist in every translation."""
    strings = _load(language)
    menu = strings["options"]["step"]["init"]
    assert menu["title"]
    for option in OPTIONS_STEPS:
        assert menu["menu_options"][option]
        assert menu["menu_option_descriptions"][option]
    assert set(strings["config"]["error"]) == CONFIG_ERRORS
    assert set(strings["options"]["error"]) == OPTIONS_ERRORS
    assert strings["config"]["abort"]["already_configured"]
    readiness = strings["config_subentries"][SUBENTRY_READINESS_CONDITION]
    assert readiness["entry_type"]
    assert readiness["initiate_flow"]["user"]
    assert readiness["initiate_flow"]["reconfigure"]
    assert readiness["abort"]["already_configured"]
    assert set(readiness["error"]) == {"not_correctable", "entity_is_bypass"}
    warning = strings["config_subentries"][SUBENTRY_WARNING_SOURCE]
    assert warning["entry_type"]
    assert warning["initiate_flow"]["user"]
    assert warning["initiate_flow"]["reconfigure"]
    assert warning["abort"]["already_configured"]
    assert set(warning["error"]) == {
        "source_required",
        "invalid_regex",
        "keyword_conflict",
        "numeric_state",
        "threshold_required",
        "states_required",
    }
    for provider in (
        "nina",
        "dwd_weather_warnings",
        "environment_canada",
        "attributes",
        "none",
    ):
        assert strings["common"][f"provider_{provider}"]


@pytest.mark.parametrize("language", list(FILES))
def test_notification_texts_and_issues_are_translated(language: str) -> None:
    """Every notification kind, problem, action and repair issue has a text."""
    common = _load(language)["common"]
    for kind in (
        "safety",
        "safety_disabled",
        "restart",
        "restarted",
        "reminder",
        "problem",
    ):
        assert common[f"notify_{kind}_title"]
    for key in (
        "notify_safety_message_no_details",
        "notify_safety_disabled_message",
        "notify_safety_disabled_message_no_details",
        "notify_safety_blocked_title",
        "notify_safety_blocked_message",
        "notify_safety_blocked_message_no_details",
        "notify_blocked_not_ready",
        "notify_blocked_unavailable",
        "notify_restart_message",
        "notify_restarted_message",
        "notify_reminder_message",
    ):
        assert common[key]
    for problem in ProblemKey:
        assert common[f"notify_problem_{problem}"], problem
    for action in Action:
        assert common[f"notify_action_{action.lower()}"], action
    assert set(PLACEHOLDER.findall(common["notify_safety_title"])) == {"headline"}
    assert set(PLACEHOLDER.findall(common["notify_safety_disabled_title"])) == {
        "headline"
    }
    assert set(PLACEHOLDER.findall(common["notify_safety_disabled_message"])) == {
        "text"
    }
    assert set(
        PLACEHOLDER.findall(common["notify_safety_disabled_message_no_details"])
    ) == {"source"}
    assert set(PLACEHOLDER.findall(common["notify_safety_blocked_message"])) == {
        "text",
        "reason",
    }
    assert set(
        PLACEHOLDER.findall(common["notify_safety_blocked_message_no_details"])
    ) == {"source", "reason"}
    assert set(PLACEHOLDER.findall(common["notify_restart_message"])) == {"time"}
    assert set(PLACEHOLDER.findall(common["notify_reminder_title"])) == {"time"}
    issue = _load(language)["issues"]["missing_notify_service"]
    assert issue["title"]
    assert set(PLACEHOLDER.findall(issue["description"])) == {"service", "entries"}


@pytest.mark.parametrize("language", list(FILES))
def test_repair_issues_are_translated(language: str) -> None:
    """`missing_entity` and `state_reset` have a title and their placeholders (BHV-55)."""
    strings = _load(language)
    issues = strings["issues"]
    missing = issues["missing_entity"]
    assert set(PLACEHOLDER.findall(missing["title"])) == {"entity"}
    assert set(PLACEHOLDER.findall(missing["description"])) == {"entity", "usages"}
    reset = issues["state_reset"]
    assert set(PLACEHOLDER.findall(reset["title"])) == {"entry"}
    assert set(PLACEHOLDER.findall(reset["description"])) == {"entry"}
    common = strings["common"]
    for where in ENTITY_OPTIONS:
        assert not PLACEHOLDER.findall(common[f"issue_where_{where}"])
    for where in (SUBENTRY_READINESS_CONDITION, SUBENTRY_WARNING_SOURCE):
        assert set(PLACEHOLDER.findall(common[f"issue_where_{where}"])) == {"title"}


@pytest.mark.parametrize("language", list(FILES))
def test_intent_texts_are_translated(language: str) -> None:
    """Every intent speech and error has a text with its placeholders (BHV-22)."""
    common = _load(language)["common"]
    expected = {
        "intent_boost": {"name", "level", "time"},
        "intent_pause": {"name", "time"},
        "intent_pause_indefinite": {"name"},
        "intent_resume": {"name", "mode"},
        "intent_status": {"name", "mode", "setpoint", "reason"},
        "intent_status_until": {"name", "mode", "setpoint", "reason", "time"},
        "intent_status_not_started": {"name"},
        "intent_error_control_disabled": {"name"},
        "intent_error_level_out_of_range": {"min", "max"},
        "intent_error_entry_required": set(),
        "intent_error_entry_not_found": {"name"},
        "intent_error_no_entry": set(),
        "intent_error_entry_not_loaded": {"name"},
    }
    for key, placeholders in expected.items():
        assert set(PLACEHOLDER.findall(common[key])) == placeholders, key


@pytest.mark.parametrize("language", list(FILES))
def test_off_actuator_texts_match(language: str) -> None:
    """The off actuator reads the same at setup and in the options (BHV-02)."""
    strings = _load(language)
    setup = strings["config"]["step"]["user"]["sections"]["off"]
    options = strings["options"]["step"]["actuator"]["sections"]["off"]
    assert setup == options
    for error in ("off_entity_is_actuator", "off_entity_not_found"):
        assert strings["config"]["error"][error] == strings["options"]["error"][error]


@pytest.mark.parametrize("language", list(FILES))
def test_enum_sensor_states_are_translated_and_have_icons(language: str) -> None:
    """Every reason and mode has a state name and a state icon (04-interface)."""
    sensors = _load(language)["entity"]["sensor"]
    icons = json.loads((INTEGRATION / "icons.json").read_text(encoding="utf-8"))
    for key, enum in (
        ("reason", Reason),
        ("mode", Mode),
        ("season", Season),
        ("window_hint", WindowHint),
    ):
        assert set(sensors[key]["state"]) == {str(item) for item in enum}
        assert set(icons["entity"]["sensor"][key]["state"]) == {
            str(item) for item in enum
        }


@pytest.mark.parametrize("language", list(FILES))
def test_window_texts_are_translated(language: str) -> None:
    """Every window reason has a state name and a notification text (BHV-73)."""
    strings = _load(language)
    attributes = strings["entity"]["sensor"]["window_hint"]["state_attributes"]
    assert set(attributes["reason"]["state"]) == {str(item) for item in WindowReason}
    common = strings["common"]
    for reason in WindowReason:
        assert not PLACEHOLDER.findall(common[f"notify_window_{reason}"])
    assert common["notify_window_open_title"]
    assert common["notify_window_close_title"]
    assert set(PLACEHOLDER.findall(common["notify_window_close_message"])) == {
        "reason",
        "windows",
    }


@pytest.mark.parametrize("language", list(FILES))
def test_bypass_texts_are_translated(language: str) -> None:
    """Every bypass reason and both logbook sentences have a text (BHV-64)."""
    strings = _load(language)
    attributes = strings["entity"]["binary_sensor"]["bypass"]["state_attributes"]
    assert set(attributes["reason"]["state"]) == {str(item) for item in BypassReason}
    for position in ("open", "closed"):
        assert attributes["target"]["state"][position]
        text = strings["common"][f"logbook_bypass_{position}"]
        assert set(PLACEHOLDER.findall(text)) == {"reason"}


def test_translation_files_match() -> None:
    """`strings.json` equals `en.json`; `de.json` has the same keys and placeholders."""
    english = _load("en")
    german = _load("de")
    assert _load("strings") == english
    assert _keys(german) == _keys(english)

    def placeholders(tree: Any) -> list[set[str]]:
        if isinstance(tree, dict):
            return [p for key in sorted(tree) for p in placeholders(tree[key])]
        return [set(PLACEHOLDER.findall(tree))]

    assert placeholders(german) == placeholders(english)
