# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

Summer operation: free cooling through the unit's bypass on cool, dry nights (phase 0.4). Nothing changes until sensors and a bypass entity are selected in the new options step **Summer**; existing entries are migrated on the first start.

### Added

- Window hints (phase 0.5, off by default; options step **Windows**): the sensor **Window hint** and a notification say when opening windows helps (CO₂, free cooling, drying) and when open windows should be closed (warning, alarm armed, rain or another block entity, heat, humid air, aired long enough in winter). Windows are never moved.
- Season: summer or winter from the mean outdoor temperature of the last 24 hours (threshold 15 °C, hysteresis 2 K) or from an entity of your own, shown on the sensor **Season**.
- Bypass control: a `select` or `switch` that opens the bypass of the unit is opened in summer while indoors is at least 24 °C and the outdoor air is cooler and drier (dew point check), and closed otherwise. An optional lock entity keeps it closed. The binary sensor **Bypass** shows the position, with the wanted position, its reason, temperatures and dew points as attributes.
- Bypass boost: while the open bypass cools, the flow is raised (default 75 % of the max flow), at night with its own cap (default 50 %, 0 = no boost at night). New reason and contribution `bypass_boost`.
- Event `better_home_ventilation_bypass_changed`, and bypass changes in the logbook.
- Problem `bypass_mismatch` when the bypass entity does not take the position.
- Replay tool: the bypass is simulated; `--decisions` has the new columns `season`, `bypass` and `bypass_reason`.

## [0.3.0] - 2026-11-04

Safety shutdown on hazard warnings, phone notifications, voice control, diagnostics and repairs, and automatic boosts on showering and cooking. Phases 0.2 and 0.3 are released together; there is no 0.2.0. Existing 0.1 entries are migrated on the first start.

### Added

- Warning sources: **Add warning source** on the integration page adds a hazard signal that switches the ventilation off (safety shutdown). A source is one entity (`binary_sensor`, `input_boolean`, `switch`, a `sensor` with a numeric threshold or a `sensor`/`select` with a list of states) or one device, whose binary sensors all count (for example a NINA region with several message slots; new slots are picked up automatically). Each source has its own name, trigger and filters and can be reconfigured or deleted.
- Warning details: for NINA the details come from the `nina.get_details` action (Home Assistant 2026.4 reads the attributes instead), for DWD Weather Warnings and Environment Canada from their attributes, for other integrations such as Meteoalarm from generic attributes. Filters per source: event keywords in the headline, advice keywords in the text, exclude keywords for all-clear messages and tests, and a minimum severity. German and English keyword suggestions are filled in for NINA. A source without details, or whose details cannot be fetched within 10 seconds, always counts as a warning.
- Entities **Safety warning** (on while any warning is active, with the list of warnings as attribute) and **Safety override** (keep ventilating despite the current warnings; turning it off shuts down again), created only when at least one warning source exists.
- Action `better_home_ventilation.override_safety`.
- Problems `warning_source_unavailable` and `warning_details_failed` on the problem sensor.
- Phone notifications through the Home Assistant Companion app: the safety shutdown with **Keep ventilating**, the restart question with **Restart now** and **Keep off** when the warning ends, a notice when the unit restarted by itself, reminders with **Resume** while the unit stays off, and problem notifications after the problem delay. Notifications are removed from the phones when their reason is gone. Safety notifications are time-sensitive on iOS and high priority on Android. Without a phone, persistent notifications are created in Home Assistant instead. Texts in English and German.
- Options **Safety** (restart confirmation timeout, safety while control is off) and **Notifications** (phones, which notifications they get, reminder times).
- Repair issue and problem `missing_notify_service` when a selected phone's notify service no longer exists.
- Voice control: the Assist intents `BetterVentilationBoost`, `BetterVentilationPause`, `BetterVentilationResume` and `BetterVentilationStatus` (optional duration, level and entry name; spoken answers and errors in English and German). LLM conversation agents get them as tools by themselves; for the default agent, example sentences in English and German are in `examples/custom_sentences/` to copy to `<config>/custom_sentences/`.
- Repair issue and problem `missing_entity` when an entity selected in the settings (or the device of a warning source) no longer exists: 5 minutes after Home Assistant started, or at once when it is deleted from the registry. The issue names the entry and the settings step, and disappears when the entity is back or no longer used.
- Repair issue `state_reset` (for information) when the stored state could not be read and was reset to the defaults.
- Diagnostics download with the settings, the stored state, the states of all used entities, the last 100 decisions, problems and warnings; phones are removed and person/device tracker states reduced to home/not home.
- Replay tool `tools/replay.py`: runs recorded sensor history (CSV) with the settings of an entry (or its diagnostics download) through the control logic and reports setpoint percentiles, the share of time per reason and mode, writes per day and the longest time at max flow, optionally with every decision as CSV. Needs only Python, not Home Assistant.
- Shower detection: a fast rise of a bathroom humidity sensor (default 8 % within 10 minutes) starts an automatic boost (mode and reason **Shower**, default 62.5 % of the max flow) until the humidity is back near the value before the rise (default + 5 %), at most for 1 hour. Bathroom sensors are selected in the options step **Boosts**; without them the detection is off.
- Cooking detection: a fast rise of a kitchen IAQ/VOC sensor (or a fall, for quality scores where lower is worse), or an optional trigger entity such as the hob power above a threshold or the hood, starts an automatic boost (mode and reason **Cooking**) with a run-on after the trigger turns off, at most for 90 minutes.
- Automatic boosts are capped at their own quiet cap (default 50 % of the max flow) while the quiet limit applies (night window, all day in the quiet profile, never in the air quality profile); manual boosts are not capped. With both active, the higher level wins. **Resume** and switching control off end them; afterwards a detector waits for its cooldown (default 10 minutes). The automatic demand still wins when it asks for more.
- Entities **Shower detected** and **Cooking detected**, created only when their sensors (or the cooking trigger) are selected. Active automatic boosts and cooldowns survive a restart; the diagnostics show the detector samples.
- Notification **Warning: <headline>** for a warning while the **Control** switch is off and **Safety while control is off** is disabled: it says that the integration does not switch the unit off because control is off (action **OK**), and it is removed when the warning ends. Nothing is switched.
- While a safety shutdown cannot switch the unit off yet (a readiness condition is not met or the actuator is unavailable), the safety notification says so ("The ventilation could not be switched off yet (readiness not met).") and is replaced by the normal one once the unit is off.
- Reminders also while the **Control** switch is off and the unit stands still (the off actuator is stopped, or without one the actuator is at its lowest value): the first after the reminder time for other off states (24 hours, counted from the start of a pause that stopped the unit), then every 24 hours. They stop when the unit runs again or control is switched on. While control is off the reminder offers **Turn control on** instead of **Resume**.
- New reason **CO₂ and humidity** (`co2_and_humidity_high`) when CO₂ and humidity-high ask for about the same flow (at most one flow step apart). Before, the reason flipped between CO₂ and humidity with every sensor reading in that case. The setpoint attribute `reasons` lists the single reasons (`co2`, `humidity_high`).

### Changed

- The profile select shows a short description with each profile (e.g. "Quiet – limited all day"), so the choice is clear in the dropdown.
- Existing entries and their stored state are migrated for 0.3: the shower and cooking settings get their defaults (levels and quiet cap from the stored max flow, rounded to 5 m³/h); both detections stay off until sensors are selected.
- A sensor can be used in only one input group (CO₂, room humidity, bathroom humidity, cooking); selecting it twice is rejected with "used in more than one input group".
- Existing entries and their stored state are migrated for 0.2: the defaults of the new safety and notification settings are added (restart confirmation after 30 minutes, safety also while control is off, reminders after 8 hours of indefinite pause and after 24 hours of any other off state). Nothing changes in operation until warning sources and notifications are available.
- CO₂ values from 100 ppm (before: 250 ppm) count as plausible. Miscalibrated sensors that read 190–250 ppm at night are no longer ignored, so they raise no problem and do not cause the fallback flow. Values well below ~400 ppm mean the sensor needs calibration (README FAQ).

### Fixed

- The quiet limit is kept strictly: a flow above the active quiet limit is brought down even when it is less than the dead band down above it. Before, for example, 260 m³/h written in the evening stayed for hours after the quiet limit of 250 m³/h started at 22:00. The minimum write interval and the maximum step down still apply.
- The setpoint sensor shows what the unit runs at while nothing is written: during the startup grace, while the actuator is unavailable or a readiness condition is not met it keeps the current flow instead of the unshaped target (a pause or safety shutdown still shows 0), and right after a write it no longer jumps back to the old value for a moment before a unit that reports on its next poll confirms the new one.

## [0.1.0] - 2026-10-21

First version, for test runs on a real installation. The safety shutdown on hazard warnings is not included yet (planned for 0.2), so this version is not meant for unattended everyday operation.

### Added

- Helper integration `better_home_ventilation` for Home Assistant 2026.4 and later, set up from **Settings → Devices & services → Helpers**; no YAML configuration. Installation through HACS (custom repository) or by copying the folder.
- Setup in three short steps: name, actuator and max flow; the actuator mapping (unit of a `number`, flow per stage of a `select`) only when needed; room CO₂ and humidity sensors. All other settings start with defaults calculated from the max flow.
- Actuators: `number` in m³/h or %, `fan` (percentage) and `select` (stages with hysteresis), with an optional off actuator (`switch`, `input_boolean` or `fan`) and an optional override of the native range.
- Demand control from room sensors: CO₂ ramp (the room with the highest CO₂ wins), humidity-high ramp, minimum flow, dryness protection with hysteresis and a time limit for humidity-high while the air is dry, and a fallback flow when no CO₂ sensor is valid.
- Quiet limit in a night window (with a humidity override) and away limit from presence entities.
- Profiles balanced, air quality, quiet and winter, switched with the **Profile** entity.
- Calm output: minimum write interval, maximum step up and down, asymmetric dead band and a flow step; boosts, pauses and profile changes act at once.
- Inputs that are unavailable, non-numeric, stale or implausible are ignored, never read as 0.
- Readiness conditions (for example a control mode the unit must be in) with optional automatic correction and the event `better_home_ventilation_readiness_corrected`.
- Options for actuator, inputs, control (CO₂, flows, humidity, quiet, away, output shaping, advanced timing) and manual boost defaults, with validation of every cross-field rule. Saving applies the change at once.
- Entities on the controller device: setpoint (with the full decision as attributes), reason, mode and end time sensors; boost, pause and resume buttons; control switch; profile select; boost duration, boost level and pause duration settings; problem sensor. English and German names, states and icons.
- Actions `better_home_ventilation.boost`, `pause` and `resume`, with an optional entry for setups with more than one unit and translated errors.
- Stopping or starting the unit at the unit itself is taken as a pause or resume.
- Every write is checked after 30 s and retried once; an unavailable actuator, an unmet readiness condition, invalid inputs and failed or ignored writes are shown on the problem sensor.
- Boost, pause, profile and control switch are kept across restarts; a boost or pause that ended while Home Assistant was offline ends on startup. Nothing is written during the first minute after startup.
- Mode changes fire `better_home_ventilation_mode_changed` and appear in the logbook of the device (for example "switched to Boost (button, until 18:30)").
- Renamed sensors and actuators are followed in the settings and readiness conditions automatically.
- User documentation in the README (setup, every option, profiles, calculation, entities, actions, limitations, troubleshooting, removal) and an example dashboard in `examples/dashboard.yaml`.
- The off actuator and the state that means "stopped" can be chosen during setup or later in the options; without one the unit is set to its lowest value, which some units do not take as a stop. An off actuator that does not exist or is the actuator itself is rejected.
- A unit that confirms a command only on its next poll (for example an ESPHome Modbus device) is handled: reaching the state or value the integration has just commanded within 60 s counts as the integration's own change, not as a stop, start or flow change at the unit.

[Unreleased]: https://github.com/tobi-blazor/better-home-ventilation/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/tobi-blazor/better-home-ventilation/compare/v0.1.0...v0.3.0
[0.1.0]: https://github.com/tobi-blazor/better-home-ventilation/releases/tag/v0.1.0
