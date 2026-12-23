# Better Home Ventilation

Demand-controlled ventilation for central home ventilation units (MVHR / HRV / ERV) in Home Assistant.

One integration instead of a pile of helpers, template sensors and automations: pick the entity that sets your unit's flow and your room sensors in a dialog, and Better Home Ventilation calculates the flow the unit should run at, writes it calmly to the unit and tells you why it chose that value.

> **Status: 0.3.0.** Contains the demand control, profiles, boost and pause, the safety shutdown on hazard warnings with phone notifications, voice control, diagnostics and repairs, and automatic boosts on showering and cooking. Summer operation with bypass control (0.4) and window hints (0.5) are not released yet. See [Not included yet](#not-included-yet).

## Contents

- [What it does](#what-it-does)
- [Not included yet](#not-included-yet)
- [Use cases](#use-cases)
- [Requirements and supported units](#requirements-and-supported-units)
- [Installation](#installation)
- [Setup](#setup)
- [Options](#options)
- [Readiness conditions](#readiness-conditions)
- [Warning sources](#warning-sources)
- [Phone notifications](#phone-notifications)
- [Profiles](#profiles)
- [How the setpoint is calculated](#how-the-setpoint-is-calculated)
- [Automatic boosts](#automatic-boosts)
- [Summer operation](#summer-operation)
- [Window hints](#window-hints)
- [When the setpoint is updated](#when-the-setpoint-is-updated)
- [Entities](#entities)
- [Actions](#actions)
- [Events and logbook](#events-and-logbook)
- [Voice control](#voice-control)
- [Repair issues](#repair-issues)
- [Diagnostics](#diagnostics)
- [Replay of recorded history](#replay-of-recorded-history)
- [Examples](#examples)
- [Limitations and FAQ](#limitations-and-faq)
- [Troubleshooting](#troubleshooting)
- [Removal](#removal)
- [Not in scope](#not-in-scope)
- [Development](#development)

## What it does

- **Room-based demand control.** CO₂ sensors in the rooms where people are drive a CO₂ ramp; the room with the highest valid value wins. A humidity-high ramp raises the flow when a living or sleeping room gets damp. A minimum flow keeps a basic air exchange for moisture protection.
- **Dryness protection.** When the mean humidity of the living rooms falls below a threshold in winter, the humidity-high ramp may only raise the flow for a limited time; the CO₂ demand still counts.
- **Quiet and away limits.** A quiet limit caps the flow in a night window (or all day in the quiet profile); while nobody is home the flow drops to the minimum unless the humidity is high.
- **Profiles.** A fixed set of strategies (balanced, air quality, quiet, winter) that you switch in daily use from a select entity.
- **Calm output.** A minimum time between changes, a maximum step per change, an asymmetric dead band and rounding to a flow step: no flapping between two values. Boosts, pauses and profile changes act at once.
- **Boost and pause.** Buttons and actions for a boost (level and duration, pressing again extends it) and a pause (for a duration or until resumed). Stopping the unit at the unit itself counts as a pause.
- **Automatic boosts.** A fast humidity rise in a bathroom or an air quality rise in the kitchen (or the hob or hood switching on) raises the flow until the air is back to normal, capped at night.
- **Free cooling in summer.** On cool nights the unit's bypass is opened and the flow raised, but only while the outdoor air is cooler and drier than indoors.
- **Robust.** Failed, stale or implausible sensor values are ignored, never read as 0. Without any valid CO₂ sensor a fallback flow is used. Readiness conditions (for example a control mode the unit must be in) are checked and can be corrected automatically. Boost, pause, profile and the control switch survive restarts.
- **Traceable.** A setpoint sensor carries the full decision (mode, reason, every contribution, limits, invalid inputs, why nothing was written) as attributes; a reason sensor and a mode sensor make the history readable; every mode change appears in the logbook.

Works with any unit Home Assistant can control through a `number` (m³/h or %), a `fan` (percentage) or a `select` (stages). The integration contains no device driver: it uses the entities your unit's own integration (or ESPHome package) already provides.

## Not included yet

| Feature | Planned for |
|---|---|
| Public repository in the HACS default list, brand images | 1.0 |

## Use cases

- **Replace a home-made automation or blueprint** that maps an extract-air sensor to a flow: control from the room sensors instead, with fallback, calm output and a reason for every value.
- **Shadow run before switching over:** create the entry, switch its **Control** switch off and let your existing automation keep writing. The integration still calculates and records the setpoint, so you can compare both in the history before you switch.
- **Daily control from the dashboard:** a boost while cooking or with guests, a pause while changing the filter or airing through open windows, the quiet profile for a home-office day, the winter profile in a dry heating season.
- **Nights and holidays:** the quiet limit keeps bedrooms quiet at night; the away limit drops to the minimum flow when nobody is home.

## Requirements and supported units

- **Home Assistant 2026.4 or newer.**
- A central ventilation unit whose flow can be set from Home Assistant through one of these entities (the **actuator**):

| Actuator | How the flow is written |
|---|---|
| `number` in m³/h (or `m3/h`) | the flow itself, rounded to the entity's step |
| `number` in % | percentage of the max flow |
| `number` without a unit or with another unit | you choose whether it takes m³/h or % |
| `fan` with percentage | percentage of the max flow (at least one step above 0) |
| `select` with stages | you assign a flow to each stage; the lowest stage that reaches the flow is chosen, with hysteresis when stepping down |

- Optional: an **off actuator** that stops the unit, such as a standby `switch` or `input_boolean` (you choose which state means "stopped"), or a `fan` that is turned off. Without one, "off" means the lowest actuator value, which some units do not take as a stop; such units need an off actuator.
- At least one room **CO₂ sensor** (device class `carbon_dioxide`) or room **humidity sensor** (device class `humidity`).
- Optional, for [free cooling in summer](#summer-operation): a `select` or `switch` that sets the unit's bypass, an outdoor temperature and an outdoor humidity sensor, and indoor temperature sensors.
- Optional: presence entities (persons, device trackers, zones, binary sensors, input booleans) for the away limit.

One entry controls exactly one unit through one actuator. Several units need several entries; one actuator can only be used by one entry.

## Installation

There is no YAML configuration. Everything is set up in the UI.

### HACS (custom repository)

1. In HACS, open the menu (⋮) → **Custom repositories**.
2. Add `https://github.com/tobi-blazor/better-home-ventilation` with the type **Integration**.
3. Search for **Better Home Ventilation** in HACS and download it.
4. Restart Home Assistant.

If HACS reports a download error, use the manual installation. After an update, always restart Home Assistant: reloading the entry does not load new code.

### Manual

1. Copy the folder `custom_components/better_home_ventilation/` of this repository into the `custom_components/` folder of your Home Assistant configuration directory (create `custom_components/` if it does not exist).
2. Restart Home Assistant.

## Setup

> **Before you start:** if an existing automation, blueprint or script already sets the unit's flow, disable it first. Two controllers writing to the same unit fight each other (see [FAQ](#running-two-controllers)). The integration starts writing about one minute after the entry is created.

**Settings → Devices & services → Helpers → Create helper → Better Home Ventilation.**

### Step 1: Create ventilation control

| Key | UI name | Default | Meaning |
|---|---|---|---|
| `name` | Name | Ventilation | Name of the unit, used for the device and its entities (stored as the entry title). |
| `actuator` | Actuator | – (required) | The entity that sets the unit's flow: a `number` (m³/h or %), a `fan` (percentage) or a `select` (stages). |
| `max_flow` | Max flow | the actuator's maximum | Nominal maximum flow of the unit in m³/h (10–2000). Leave empty to use the actuator's maximum if it is a `number` in m³/h. The default flows (minimum, fallback, quiet limit, boost level, steps) are calculated from it. |

Section **Off actuator** (collapsed, optional; the same fields as in the options, see [Actuator](#actuator)):

| Key | UI name | Default | Meaning |
|---|---|---|---|
| `off_entity` | Off actuator | none | A `switch` or `input_boolean` that stops the unit (e.g. a standby switch), or a `fan` that is turned off. Leave empty only if the unit stops at its lowest value. |
| `off_state` | Unit stopped when | On | Which state of the off actuator means "stopped": "On (e.g. a standby switch)" or "Off (e.g. a power switch)". Ignored for a `fan`. |

Without an off actuator, off and pause set the unit to its lowest value (0 %, the actuator minimum or the lowest stage). **Some units do not stop at their lowest value** and keep running, for example a unit that ignores flows below its own minimum. If your unit has a standby switch or a power switch in Home Assistant, choose it here (see [FAQ](#pause-does-not-stop-the-unit)).

Errors: the actuator does not exist; a `select` has fewer than two options; the max flow cannot be taken from the actuator and must be entered; the actuator is already controlled by another entry; the off actuator does not exist or is the actuator itself.

### Step 2: Actuator mapping

Shown only when needed:

- **`number` without a known unit:** **Actuator unit** (`actuator_unit`), either "Flow (m³/h)" or "Percentage of the max flow (%)".
- **`select`:** one field per option of the select, labelled with the option text (stored as `select_mapping`). Enter the flow in m³/h that the stage delivers; leave a field empty if that option should never be used. At least two options need a flow, and no two options may have the same flow.

A `number` in m³/h or %, and a `fan`, skip this step.

### Step 3: Room sensors

| Key | UI name | Default | Meaning |
|---|---|---|---|
| `co2_sensors` | CO₂ sensors | none | CO₂ sensors (device class `carbon_dioxide`) in living and sleeping rooms. The highest valid value drives the CO₂ demand. |
| `humidity_sensors` | Humidity sensors | none | Humidity sensors (device class `humidity`) in living and sleeping rooms only: no bathrooms, no rooms with a humidifier and no sensor in the extract duct. |

At least one CO₂ or humidity sensor is required, and a sensor cannot be in both lists.

The entry is created with all other settings at their defaults. Presence entities and all tuning are set afterwards in the options; the off actuator can also be added or changed there.

### Changing the settings later

Open the integration page: in **Settings → Devices & services → Devices**, open the controller's device (named after the entry, for example "Ventilation") and follow its link to **Better Home Ventilation**. Select **Configure** on the entry. (From **Settings → Devices & services → Helpers**, the settings of any of its entities also offer the options.) The menu **Ventilation settings** offers the steps **Actuator**, **Inputs**, **Control**, **Boosts**, **Summer**, **Windows**, **Safety** and **Notifications**. Saving a step applies it right away (the entry is reloaded; a running boost or pause continues).

Readiness conditions are added on the same page with **Add readiness condition** ([below](#readiness-conditions)).

## Options

Defaults marked "of max" are calculated from the max flow when the entry is created, rounded to 5 m³/h, and **do not follow a later change of the max flow**; the **Actuator** step shows the current values as a reminder. The defaults below are for a 400 m³/h unit. Durations are entered as hours:minutes:seconds.

### Actuator

| Key | UI name | Default | Meaning |
|---|---|---|---|
| `actuator` | Actuator | – | The entity that sets the unit's flow. Changing to a `select` or to a `number` without a known unit continues to **Actuator mapping**. |
| `max_flow` | Max flow | from step 1 | Nominal maximum flow of the unit in m³/h. |

Section **Off actuator**:

| Key | UI name | Default | Meaning |
|---|---|---|---|
| `off_entity` | Off actuator | from step 1 | A `switch` or `input_boolean` that stops the unit (e.g. a standby switch), or a `fan` that is turned off. Without it, off means the lowest actuator value, which some units do not take as a stop ([FAQ](#pause-does-not-stop-the-unit)). |
| `off_state` | Unit stopped when | On | Which state of the off actuator means "stopped": "On (e.g. a standby switch)" or "Off (e.g. a power switch)". Ignored for a `fan`. |

Errors: the off actuator does not exist or is the actuator itself.

Section **Native range** (collapsed):

| Key | UI name | Default | Meaning |
|---|---|---|---|
| `actuator_min` | Actuator minimum | entity's own limit | Lowest value written to the actuator, in its own unit. |
| `actuator_max` | Actuator maximum | entity's own limit | Highest value written to the actuator, in its own unit. |

**Actuator mapping** (only for a `select` or a `number` without a known unit, pre-filled with the stored mapping): same fields as [step 2](#step-2-actuator-mapping).

### Inputs

Section **Room sensors**: **CO₂ sensors** (`co2_sensors`) and **Humidity sensors** (`humidity_sensors`), as in [step 3](#step-3-room-sensors).

Section **Presence**:

| Key | UI name | Default | Meaning |
|---|---|---|---|
| `presence_entities` | Presence entities | none | Persons, device trackers, zones, binary sensors or input booleans. Home means `home` (person, device tracker), `on` (binary sensor, input boolean) or a number above 0 (zone). Away means none of them is home. Unavailable or unknown entities count as home, so missing data never lowers the flow. |

### Control

Section **CO₂ ramp**:

| Key | UI name | Default | Range | Meaning |
|---|---|---|---|---|
| `co2_start` | CO₂ start | 850 ppm | 400–2000 | CO₂ value at which the flow starts to rise above the minimum flow. |
| `co2_end` | CO₂ end | 1400 ppm | 500–3000 | CO₂ value at which the max flow is reached. Must be above the start. |

Section **Flows**:

| Key | UI name | Default | Range | Meaning |
|---|---|---|---|---|
| `min_flow` | Minimum flow | 80 m³/h (20 % of max) | 0–max | Lowest flow in automatic mode; keeps a basic air exchange for moisture protection. |
| `fallback_flow` | Fallback flow | 150 m³/h (37.5 % of max) | minimum–max | Flow used when CO₂ sensors are configured but none of them has a valid value. |

Section **Humidity**:

| Key | UI name | Default | Range | Meaning |
|---|---|---|---|---|
| `humidity_high_start` | Humidity-high start | 55 % | 30–90 | Highest room humidity at which the flow starts to rise above the minimum flow. |
| `humidity_high_end` | Humidity-high end | 70 % | 35–100 | Highest room humidity at which the max flow is reached. Must be above the start. |
| `dryness_threshold` | Dryness threshold | 40 % | 20–60 | When the mean room humidity is below this value, the air counts as dry. Threshold plus hysteresis must stay below the humidity-high start. |
| `dryness_hysteresis` | Dryness hysteresis | 2 % | 0–10 | Dry ends only when the mean humidity is this much above the threshold, so the state does not flap. |
| `dryness_humidity_high_limit` | Humidity-high time while dry | 1 h | | How long the humidity-high ramp may exceed the CO₂ demand while the air is dry. 0 suppresses it completely while dry. |

Section **Quiet limit**:

| Key | UI name | Default | Range | Meaning |
|---|---|---|---|---|
| `night_enabled` | Quiet limit at night | on | | Apply the quiet limit in the night window. The quiet profile applies it all day regardless. |
| `night_start` | Night start | 22:00 | | Start of the night window (local time, inclusive). |
| `night_end` | Night end | 07:00 | | End of the night window (exclusive); it may be on the next day. Must differ from the start. |
| `quiet_max_flow` | Quiet max flow | 250 m³/h (62.5 % of max) | minimum–max | Maximum flow while the quiet limit applies. User boosts are not limited. |
| `quiet_humidity_override` | Humidity override | 65 % | 40–100 | Above this highest room humidity the quiet limit does not apply. |

Section **Away**:

| Key | UI name | Default | Meaning |
|---|---|---|---|
| `away_enabled` | Away limit | on | Reduce the flow to the minimum while nobody is home, unless the humidity is high. Without presence entities it has no effect. Turning it off disables the away limit in every profile. |

Section **Output shaping** (collapsed):

| Key | UI name | Default | Range | Meaning |
|---|---|---|---|---|
| `min_write_interval` | Minimum write interval | 5 min | | Minimum time between two changes of the flow. Boosts and pauses act at once. |
| `max_step_up` | Maximum step up | 50 m³/h (12.5 % of max) | 5–max | Largest increase per change. |
| `max_step_down` | Maximum step down | 50 m³/h (12.5 % of max) | 5–max | Largest decrease per change. |
| `deadband_up` | Dead band up | 10 m³/h | 0–100 | The flow is only raised when the target is at least this much above the written flow. |
| `deadband_down` | Dead band down | 20 m³/h | 0–100 | The flow is only lowered when the target is at least this much below the written flow, so the unit does not flap. |
| `flow_quantum` | Flow step | 5 m³/h | 1–50 | Written flows are rounded to multiples of this value. |

Section **Advanced** (collapsed):

| Key | UI name | Default | Meaning |
|---|---|---|---|
| `evaluation_interval` | Evaluation interval | 1 min | The control is evaluated at least this often, in addition to every input change. |
| `debounce` | Debounce | 10 s | Input changes within this time are evaluated together. |
| `stale_timeout` | Stale timeout | 30 min | An input that has not reported a value for this long is ignored. |
| `startup_grace` | Startup grace | 1 min | After Home Assistant starts, nothing is written for this long so that all inputs can load. |
| `problem_delay` | Problem delay | 10 min | How long a problem must persist before the problem sensor turns on. |

### Boosts

Section **Manual boost**:

| Key | UI name | Default | Meaning |
|---|---|---|---|
| `boost_default_duration` | Default duration | 30 min | Duration of a boost when none is given. Also the initial value of the **Boost duration** entity (nearest option). |
| `boost_default_level` | Default level | 300 m³/h (75 % of max) | Flow of a boost when no level is given. Also the initial value of the **Boost level** entity. Must be between the minimum flow and the max flow. The automatic demand still wins if it is higher. |
| `boost_max_duration` | Maximum duration | 4 h | A boost never lasts longer than this from now, also when it is extended. |

The profile is not an option: it is chosen in daily use with the **Profile** entity.

How the shower and cooking detection works and how to tune it: [Automatic boosts](#automatic-boosts).

A detection is on when its sensors are selected; there are no extra switches. A sensor can be in only one input group (CO₂, room humidity, bathroom humidity, cooking), and every selected entity must exist.

Section **Shower detection**:

| Key | UI name | Default | Range | Meaning |
|---|---|---|---|---|
| `bathroom_humidity_sensors` | Bathroom humidity sensors | none | | Humidity sensors in bathrooms only. They feed only the shower detection, never the room humidity. |
| `shower_rise` | Rise | 8 % | 1–40 | A shower is detected when the humidity is this much above its lowest value within the window. |
| `shower_window` | Window | 10 min | | Time over which the rise is measured. A slower rise is no shower. |
| `shower_end_offset` | End offset | 5 % | 0–30 | The boost ends when the humidity is back at the value before the rise plus this offset. |
| `shower_level` | Level | 250 m³/h (62.5 % of max) | minimum–max | Flow while a shower is detected. The automatic demand still wins if it is higher. |
| `shower_max_duration` | Maximum duration | 1 h | | The boost ends after this time at the latest, also if the humidity stays high. |

Section **Cooking detection**:

| Key | UI name | Default | Range | Meaning |
|---|---|---|---|---|
| `cooking_sensors` | Kitchen air quality sensors | none | | IAQ or VOC sensors in the kitchen, not directly above the hob. Any numeric sensor; the values are in its own unit. |
| `cooking_higher_is_worse` | Higher value is worse | on | | On for VOC values and IAQ indexes where higher means worse air. Off for quality scores where lower is worse; the detection then looks for a fall. |
| `cooking_rise` | Rise | 50 | 1–500 | Cooking is detected when the value is this much worse than its best value within the window. |
| `cooking_window` | Window | 10 min | | Time over which the rise is measured. |
| `cooking_end_offset` | End offset | 15 | 0–200 | The boost ends when the value is back at the value before the rise plus this offset. |
| `cooking_trigger` | Trigger entity | none | | Optional: a `binary_sensor`, `switch`, `fan` or `light` that is on while cooking (hood, hob switch), or a `sensor` such as the hob power. It starts the boost directly. |
| `cooking_trigger_threshold` | Trigger threshold | 100 | ≥ 0 | A numeric trigger counts as active above this value (e.g. W). Ignored for on/off entities. |
| `cooking_trigger_run_on` | Run-on after the trigger | 15 min | | The boost keeps running for this time after the trigger turned inactive. |
| `cooking_level` | Level | 250 m³/h (62.5 % of max) | minimum–max | Flow while cooking is detected. The automatic demand still wins if it is higher. |
| `cooking_max_duration` | Maximum duration | 90 min | | The boost ends after this time from its start at the latest. |

Section **Automatic boosts** (collapsed):

| Key | UI name | Default | Range | Meaning |
|---|---|---|---|---|
| `auto_boost_quiet_cap` | Quiet cap | 200 m³/h (50 % of max) | minimum–max | Highest flow of an automatic boost while the quiet limit applies (night window, all day in the quiet profile, never in the air quality profile). Manual boosts are not capped. |
| `auto_boost_cooldown` | Cooldown | 10 min | | After an automatic boost ends, its sensor cannot start a new one for this time. |

Errors: a level or the quiet cap outside minimum flow to max flow; a sensor used in more than one input group; a selected entity does not exist.

### Summer

How it works: [Summer operation](#summer-operation).

Section **Season**:

| Key | UI name | Default | Range | Meaning |
|---|---|---|---|---|
| `outdoor_temperature_sensor` | Outdoor temperature | none | | Sensor in the shade, not in the supply duct after the exchanger. Needed for the season (without a season entity) and for the bypass. |
| `season_threshold` | Summer from | 15 °C | 5–25 | Summer starts when the mean of the last 24 hours reaches this value. |
| `season_hysteresis` | Hysteresis | 2 K | 0–5 | Winter starts when the mean falls below the threshold by more than this. |
| `season_entity` | Season entity | none | | Optional, has priority over the temperature: a helper of your own or, for example, the cooling mode of a heat pump. |
| `season_summer_states` | Summer states | none (= on) | | States of the season entity that mean summer. Required for entities other than on/off. The list offers the options of the saved season entity; own values can be typed. |

Section **Bypass**:

| Key | UI name | Default | Range | Meaning |
|---|---|---|---|---|
| `bypass_entity` | Bypass entity | none | | `select`, `input_select`, `switch` or `input_boolean` that sets the bypass. Without it only the season is shown. |
| `indoor_temperature_sensors` | Indoor temperatures | none | | Room temperature sensors; their mean counts. |
| `outdoor_humidity_sensor` | Outdoor humidity | none | | For the dew point. |
| `bypass_lock_entity` | Lock | none | | Optional: keeps the bypass closed while it is on or unavailable. |
| `bypass_indoor_target` | Cool from | 24 °C | 18–30 | The bypass opens from this indoor temperature. |
| `bypass_hysteresis` | Hysteresis | 1 K | 0–5 | It cools down to this much below **Cool from**. |
| `bypass_temperature_difference` | Temperature difference | 2 K | 0–10 | The outdoor air must be this much cooler to open. |
| `bypass_dew_point_margin` | Dew point margin | 1 K | 0–10 | The outdoor dew point must be this much lower to open. |
| `bypass_outdoor_min` | Lowest outdoor temperature | 10 °C | 0–20 | Below this the bypass stays closed. |

Section **Bypass boost**:

| Key | UI name | Default | Range | Meaning |
|---|---|---|---|---|
| `bypass_boost_enabled` | Bypass boost | on | | Raise the flow while the open bypass cools. |
| `bypass_boost_flow` | Flow | 300 m³/h (75 % of max) | minimum–max | Flow while cooling. A higher demand still wins. |
| `bypass_boost_night_flow` | Cap at night | 200 m³/h (50 % of max) | 0 or minimum–max | Highest flow of the bypass boost in the night window, and all day in the quiet profile. 0: no bypass boost at night. |

With a bypass entity the step **Bypass positions** follows: the state that means **Open** (`bypass_open_state`) and the state that means **Closed** (`bypass_closed_state`). Do not choose an automatic mode of the unit.

Errors: a needed sensor is missing (outdoor temperature and humidity, an indoor temperature, a room humidity sensor in **Inputs**); the bypass entity is already the actuator, the off actuator or a readiness condition; a sensor used in more than one input group; a flow outside its range; the same state for both positions; a season entity without summer states.

### Windows

How it works: [Window hints](#window-hints). The temperatures and the outdoor humidity come from **Summer** (a bypass is not needed).

| Key | UI name | Default | Range | Meaning |
|---|---|---|---|---|
| `window_hints_enabled` | Window hints | off | | Creates the sensor **Window hint**. |
| `window_sensors` | Window contacts | none | | Contacts of windows and patio doors (on = open). Without them there are only hints to open. |
| `window_alarm_entity` | Alarm system | none | | No hint to open while it is armed; a hint to close if a window is still open. |
| `window_block_entity` | Keep closed | none | | An entity that is on while windows should stay closed: rain, storm, pollen. |
| `window_co2` | Open from CO₂ | 1400 ppm | 800–3000 | Hint to open when a room stays at this value for 10 minutes. |
| `window_airing_duration` | Airing in winter | 10 min | | Hint to close after the windows have been open this long in winter. 0: no such hint. |

Errors: hints without any input (a CO₂ sensor, a window contact, or an outdoor and an indoor temperature); an entity that does not exist.

### Safety

| Key | UI name | Default | Meaning |
|---|---|---|---|
| `restart_confirm_timeout` | Restart confirmation timeout | 30 min | When the last warning ends, the unit stays off and asks on the phones whether to restart ([phone notifications](#phone-notifications)). Without an answer it restarts after this time. 0 restarts at once. |
| `safety_when_disabled` | Safety while control is off | on | Also switch the unit off for a warning while the **Control** switch is off, and back to its previous state after the restart. When off, a warning while control is off is only shown on the entities and notified (**Warning: <headline>**); the unit is not switched. |

The warning sources themselves are added on the integration page ([below](#warning-sources)); the step's description links there.

### Notifications

| Key | UI name | Default | Meaning |
|---|---|---|---|
| `notify_services` | Phones | none | The `notify.mobile_app_*` services of the Home Assistant Companion apps that get the notifications. The list shows the services that exist when the step opens. Without a phone, notifications appear as persistent notifications in Home Assistant, without actions. |
| `notify_safety` | Safety notifications | on | Safety shutdown with **Keep ventilating**, the restart question with **Restart now** and **Keep off**, and the restart notice. |
| `notify_reminders` | Reminders | on | Reminder with **Resume** while the unit stays off, repeated every 24 hours; while the **Control** switch is off with **Turn control on**. |
| `notify_windows` | Window hints | on | When opening windows helps or open windows should be closed ([window hints](#window-hints); only if they are switched on). |
| `notify_problems` | Problem notifications | on | A notification when a problem persists longer than the problem delay; cleared when it is resolved. |
| `pause_reminder_after` | Reminder for an indefinite pause after | 8 h | First reminder after a pause until resumed has lasted this long. At least 1 minute. |
| `off_notice_after` | Reminder for other off states after | 24 h | First reminder after a timed pause or a safety shutdown has lasted this long, or the unit has stood still this long while the **Control** switch is off. At least 1 minute. |

The problem delay is in **Control** (section **Advanced**), because it also sets when the problem sensor turns on.

## Readiness conditions

Some units ignore the written flow unless another entity has a certain state, for example a **control mode** `select` that must be set to a "remote" or "bus control" option. A readiness condition tells the integration about it.

On the integration page select **Add readiness condition**:

| Step | Key | UI name | Default | Meaning |
|---|---|---|---|---|
| 1 | `entity_id` | Entity | – | The entity whose state must match: a `select`, `input_select`, `switch`, `input_boolean`, `number`, `sensor` or `binary_sensor`, for example the control mode select `select.ventilation_unit_control_mode`. |
| 2 | `expected_state` | Expected state | – | Writes to the actuator only happen while the entity has this state. For a select one of its current options (for example `Remote`); for on/off entities "On" or "Off"; for a `number` a value (compared with a tolerance of 0.5); otherwise free text. |
| 2 | `auto_correct` | Correct automatically | off | Set the entity to the expected state before writing when it differs. Offered only for `select`, `input_select`, `switch`, `input_boolean` and `number`. |

Example: the unit only accepts a flow from Home Assistant while its control mode select is set to `Remote`, and the unit resets the mode after a power cut. Add a readiness condition with the control mode select, expected state `Remote` and **Correct automatically** on. After a power cut the integration sets the mode back to `Remote` and then writes the flow again.

The condition is listed as "<entity name> = <expected state>" and can be reconfigured or deleted there. Each entity can have only one condition.

How it works:

- Conditions are checked in every evaluation. While a condition is not met, nothing is written to the unit (also no off/on) and the setpoint attribute `write_blocked_by` shows `not_ready`.
- With **Correct automatically**, the integration sets the entity back to the expected state (at most once per minute per condition), fires the event `better_home_ventilation_readiness_corrected`, and writes the flow again right after it is restored. This also happens when no flow change is due, because the unit ignores the flow until the condition is met again. If the condition is still not met after three attempts, the problem `not_ready` is reported and further attempts follow every five minutes.
- Without automatic correction (or while the entity is unavailable), the problem `not_ready` is reported at once; the problem sensor still waits for the problem delay.
- No correction is made while the **Control** switch is off or during the startup grace.
- This also applies to a [safety shutdown](#warning-sources): while a condition is not met the unit is not switched off either. The mode is still "Safety off", and the safety notification says **Warning: <headline>** … "The ventilation could not be switched off yet (readiness not met)."; the problem `not_ready` (and its notification after the problem delay) shows it as well. The unit is switched off as soon as the condition is met, and the safety notification is replaced by the normal **Ventilation off: <headline>**.

## Warning sources

A warning source is a hazard signal that switches the ventilation off (**safety shutdown**), so that smoke or a chemical cloud outside is not pulled into the house and smoke inside is not spread through the ducts. Each source has its own trigger and filters, so a smoke detector, a NINA region and a weather warning sensor can be combined.

On the integration page select **Add warning source**:

| Step | Key | UI name | Default | Meaning |
|---|---|---|---|---|
| 1 | `source_entity` | Entity | – | A `binary_sensor`, `input_boolean` or `switch` (on = warning), a `sensor` with a warning level or count, or a `select`/`input_select` with states. |
| 1 | `source_device` | Device | – | Instead of an entity: a device whose binary sensors are all warnings, for example a NINA region with several message slots. All its enabled binary sensors count; slots added later are picked up automatically. Exactly one of entity and device. |
| 1 | `name` | Name | name of the entity or device | Shown on the **Safety warning** entity and in notifications. |
| 2 | `trigger` | Trigger | numeric for a numeric sensor, else state list | Only for a `sensor`, `select` or `input_select`. **Numeric threshold**: active while the state is a number at or above the threshold. **State list**: active while the state is one of the states (case does not matter). |
| 2 | `threshold` | Threshold | – | For a numeric threshold, for example `3` for DWD warning level 3 or `1` for one Environment Canada alert. |
| 2 | `states` | States | – | For a state list, for example `Orange` and `Rouge` for a Météo-France weather alert. Options of a select are offered; other values can be typed. |
| 3 | `details` | Warning details | Automatic | Where the text of a warning comes from. **Automatic** uses the detected provider (shown in the form). **Attributes** reads headline and text from the entity's attributes. **None**: every activation is one warning; keywords and severity do not apply. |
| 3 | `headline_keywords` | Event keywords (headline) | suggestions (NINA) | Matched in the headline only, for example "Brand" or "fire". |
| 3 | `text_keywords` | Advice keywords (whole text) | suggestions (NINA) | Matched in headline, text and recommended actions, for example "Lüftung" or "ventilation". |
| 3 | `exclude_keywords` | Exclude keywords | suggestions (NINA) | A warning that contains one of these anywhere never counts, for example "Entwarnung", "all clear", "Probealarm". Checked first. |
| 3 | `min_severity` | Minimum severity | No minimum | Warnings below this severity are ignored; a warning without a known severity counts as extreme. |

For an on/off entity or a device there is no step 2 (the trigger is on/off). For sources without details (smoke and CO detectors, template and group helpers, `input_boolean`, `switch`) the keywords and the severity are not shown, because they would never apply.

How warnings count:

- `unavailable` or `unknown` never makes a source active; after the problem delay the problem `warning_source_unavailable` is reported.
- A warning counts if it contains no exclude keyword, passes the minimum severity, and matches an event keyword in the headline **or** an advice keyword anywhere. With both include lists empty every warning that is not excluded counts. Keywords ignore case; `/…/` is a regular expression (for example `/brand(?!enburg)/`).
- Event words such as "Brand" are reliable in the short headline but give false hits in the body (the fire brigade as sender, "Amt für Brand- und Katastrophenschutz"). Advice words such as "Lüftung" are reliable anywhere, because authorities only mention ventilation when it must be switched off.
- A source without details, or whose details cannot be fetched within 10 seconds, **always counts** (fail-safe); a failed details call is reported as the problem `warning_details_failed`.
- While a warning is active the mode is **Safety shutdown** (`safety_off`): the unit is switched off (off actuator, or lowest value) and nothing else is written. By default this also happens while the **Control** switch is off.
- **Safety override** (or the action `override_safety`) keeps the ventilation running despite the current warnings. Updates of the same incident (for example "1. AKTUALISIERUNG: Großbrand …") stay overridden; a different warning switches the unit off again. Turning the switch off removes the override.
- When the last warning ends, the unit does not restart silently: it asks on the phones and waits for the restart confirmation (**Restart now** in the notification, or **Resume**) and restarts by itself after the restart confirmation timeout (30 minutes, [Safety](#safety) options). **Keep off** leaves it off until resumed. While it waits, the setpoint attribute `awaiting_restart` is true.

The suggested keywords for NINA come in German (server language `de`) and English (every other language) and are based on the standardised warning texts of the German authorities and on live NINA messages; the [specification](docs/spec/01-configuration.md#warning-sources-config-subentries) lists them with the reasons. They are only suggestions: change them in the source's **Reconfigure** dialog.

### Supported integrations

| Integration | Entity | Details | Typical setup |
|---|---|---|---|
| [NINA](https://www.home-assistant.io/integrations/nina/) | `binary_sensor` per message slot | action `nina.get_details` (Home Assistant 2026.4: the attributes) | the region **device** as source, details Automatic, the suggested keywords |
| [DWD Weather Warnings](https://www.home-assistant.io/integrations/dwd_weather_warnings/) | `sensor` (current warning level) | attributes `warning_<i>_headline`, `_description`, `_instruction`, `_level` | numeric threshold 3 or 4; usually not needed for ventilation |
| [Environment Canada](https://www.home-assistant.io/integrations/environment_canada/) | `sensor` per alert type (count) | attribute `alert_<i>` (title only) | numeric threshold 1 |
| [Meteoalarm](https://www.home-assistant.io/integrations/meteoalarm/) | `binary_sensor` | generic attributes (`headline`, `description`, `severity`, `awareness_level`) | on/off, minimum severity if wanted |
| [Météo-France](https://www.home-assistant.io/integrations/meteo_france/) | `sensor` weather alert (colour) | none | state list, for example `Orange`, `Rouge` |
| smoke and CO detectors, template, threshold or group `binary_sensor`, `input_boolean` | on/off | none | on/off; for example a threshold helper on outdoor PM2.5 or an `input_boolean` as manual danger switch |

Any other entity with a `headline`/`title`/`event` or `description`/`text`/`message` attribute works with the generic attributes provider; otherwise it counts without details.

**Setting up NINA:** add the [NINA integration](https://www.home-assistant.io/integrations/nina/) for your region with enough message slots (for example 5) and without its own filters, then add a warning source and choose the NINA region **device** (not a single slot: warnings move between slots). The suggested keywords filter out weather warnings, drinking-water notices, all-clear messages and tests.

**Indoor gas detectors are not a recommended source.** With gas in the house the advice is not to operate electrical equipment, to open the windows and to leave the building; switching the unit does not help and is itself switching. Indoor smoke and CO detectors are good sources (smoke must not be spread through the ducts; CO near a fireplace).

## Phone notifications

The integration sends notifications to the phones selected in **Notifications** ([options](#notifications)), through the `notify.mobile_app_*` actions of the [Home Assistant Companion app](https://companion.home-assistant.io/). Texts are in the server language (English and German).

| Notification | When | Actions |
|---|---|---|
| **Ventilation off: <headline>** with the recommended actions or the description of the warning (at most 300 characters) and the sender | a warning switches the unit off ([safety shutdown](#warning-sources)), also when a new warning arrives during the shutdown. A source without details shows its name. While the unit could not be switched off yet (a [readiness condition](#readiness-conditions) is not met or the actuator is unavailable) it reads **Warning: <headline>** … "The ventilation could not be switched off yet (readiness not met)." and is replaced by the normal text once the unit is off | **Keep ventilating** (the same as the **Safety override** switch), **OK** (nothing) |
| **Warning: <headline>** with the same text and "Control is off, so the integration does not switch the ventilation off." | a warning while the **Control** switch is off and **Safety while control is off** is disabled; nothing is switched. Removed when the warning ends | **OK** (nothing) |
| **Warning lifted** – "Restart ventilation? Restarts automatically at 14:30." | the last warning ended; replaces the safety notification | **Restart now** (resume), **Keep off** (the unit stays off until resumed) |
| **Ventilation restarted** | nobody answered and the restart confirmation timeout passed | – |
| **Ventilation off since 08:15** – "Moisture protection is inactive." | the unit has been off for the reminder time (8 h for a pause until resumed, 24 h otherwise), then every 24 hours. Also while the **Control** switch is off and the unit stands still (the off actuator is stopped, or without one the actuator is at its lowest value): after 24 h, counted from the start of a pause that stopped it. Removed when the unit runs again or control is switched on | **Resume**; while the **Control** switch is off **Turn control on** instead (switches **Control** on; the unit is started again if the integration had stopped it) |
| **Ventilation problem** with the problem text | a problem persists longer than the problem delay (one notification per kind of problem) | – |
| **Open windows** or **Close windows** with the reason and the open windows | a [window hint](#window-hints) | – |

How it works:

- Tapping an action fires the event `mobile_app_notification_action` in Home Assistant; the integration reacts to its own action ids (`BHV_<first 8 characters of the entry id>_<ACTION>`) and ignores all others, so the notifications do not interfere with your automations. The logbook shows the source "notification".
- A notification replaces the previous one of the same kind (tag `bhv_<entry>_safety`, `…_reminder`, `…_problem_<key>`), and it is removed from the phones when its reason is gone: the warning is overridden or ends, the unit runs again, the problem is resolved. A late answer (for example **Keep off** after the unit already restarted) does nothing.
- **iOS:** safety notifications and the restart question are sent as *time-sensitive* (`push.interruption-level`), so they break through a Focus mode if you allow time-sensitive notifications for the Companion app.
- **Android:** they are sent with `priority: high` and `ttl: 0`, so they are delivered at once also while the phone dozes.
- **Without phones**, or when none of the selected services exists any more, a persistent notification appears in Home Assistant instead (without actions; use the **Safety override** switch or the **Resume** button). It is dismissed when its reason is gone.
- A selected service that no longer exists (the app was removed, the phone renamed) raises a repair issue and the problem `missing_notify_service`; the other phones still get the notifications. Open **Notifications** and save: the missing service is not selected any more.
- Sending never delays the control. A phone that cannot be reached is logged once, and again when it works.
- Each kind can be switched off in **Notifications**; **Safety notifications** also covers **Warning: <headline>**. With **Safety while control is off** disabled, a warning while the **Control** switch is off is notified but switches nothing; there is no **Keep ventilating**, because the integration does not act while control is off (the **Safety override** switch still works for the time after control is switched on again).

## Profiles

The profile decides which limits apply and how CO₂ counts while the air is dry. It is chosen with the **Profile** select, takes effect at once (without step limits), is kept across restarts and can be changed while control is off. Profiles have no settings of their own; they use the options above.

The select shows each profile with a short description, e.g. "Quiet – limited all day" (German: "Leise – ganztägig gedrosselt").

| Profile | Quiet limit | Away limit | CO₂ while the air is dry |
|---|---|---|---|
| **Balanced** (default) | in the night window | yes | full CO₂ ramp |
| **Air quality** | never | never | full CO₂ ramp |
| **Quiet** | all day | yes | full CO₂ ramp |
| **Winter** | in the night window | yes | CO₂ ramp starts at its midpoint (1125 ppm with the defaults), so moderate CO₂ no longer raises the flow while the air is dry; high CO₂ still reaches the max flow |

In every profile:

- "In the night window" requires **Quiet limit at night**; the away limit requires **Away limit** and presence entities.
- Dryness protection of the humidity-high ramp applies.
- User boosts are never capped by the quiet limit.

Example with the defaults, dry air and CO₂ 1300 ppm: balanced 340 m³/h (reason CO₂), winter 285 m³/h (reason CO₂). At 1000 ppm: balanced 165 m³/h, winter 80 m³/h (reason dryness protection).

## How the setpoint is calculated

All values are flows in m³/h. The calculation has five stages: **contributions → demand → limits → target → shaping**.

1. **Contributions.** Each rule asks for a flow:
   - **minimum:** the minimum flow (80).
   - **CO₂:** a linear ramp over the highest valid room CO₂ value, from the minimum flow at CO₂ start to the max flow at CO₂ end. With the defaults: 850 ppm or less → 80, 1125 ppm → 240, 1400 ppm or more → 400.
   - **humidity-high:** the same kind of ramp over the highest valid room humidity, 55 % → 80 up to 70 % → 400 (62 % → about 229).
   - **fallback:** the fallback flow (150), only when CO₂ sensors are configured but none has a valid value.
2. **Demand.** The highest of the CO₂ contribution (or the fallback flow), the humidity-high contribution and the minimum.
   **Dryness protection:** when the mean room humidity is below 40 %, the air counts as dry (until it is back at 42 %). While dry, humidity-high may raise the flow above the CO₂ demand for at most 1 h at a time; after that it is suppressed until the most humid room is below the humidity-high start or the air is no longer dry. The CO₂ demand is never limited by dryness, except for the CO₂ ramp start in the winter profile.
3. **Limits** (depending on the [profile](#profiles)):
   - **away:** while nobody is home, CO₂ is ignored and the demand drops to the minimum, unless humidity-high or the fallback flow asks for more.
   - **quiet:** the demand is limited to the quiet max flow (250), unless the most humid room is at or above the humidity override (65 %). The quiet limit also applies to the fallback flow.
4. **Target** of the active mode:

| Mode | Target |
|---|---|
| Automatic | the demand |
| Fallback (no valid CO₂ sensor) | the demand, which contains the fallback flow |
| Boost | the boost level, or the demand before the quiet limit if that is higher |
| Shower, Cooking | the level of the [automatic boost](#automatic-boosts) (capped while the quiet limit applies), or the demand if that is higher |
| Off (pause) | the unit is stopped; the setpoint is 0 |
| Control off | the demand is calculated and shown, nothing is written |

5. **Shaping** turns the target into the **setpoint**, the flow actually written. The target is rounded to the flow step and kept within the actuator range. A mode change, a boost command, a profile change, the first write after startup and a restored readiness condition are written at once. Otherwise:
   - at most one change per minimum write interval (5 min);
   - up only if the target is at least 10 above the current flow, by at most 50 per change;
   - down only if the target is at least 20 below the current flow, by at most 50 per change. Exception: while the quiet limit applies and the current flow is above it, the flow is brought down to the target even if it is less than 20 above it (still at most one change per interval and at most 50 per change), so the quiet limit is always kept.

   Example: the unit runs at 80 and CO₂ jumps to 1400 ppm (target 400). The setpoint becomes 130, five minutes later 180, and so on.

   The current flow is read back from the actuator; a value changed at the unit or by someone else is taken as the new current flow. Until the actuator reports a written value (at most 60 s, for units that report only on their next poll) the written value counts as the current flow. 30 s after each write the actuator is checked; on a mismatch the value is written once more, then the problem `write_mismatch` is reported.

   While nothing is written (shaping holds, during the startup grace, while the actuator is unavailable or a readiness condition is not met), the setpoint shows the current flow, so it always matches what the unit runs at; the attribute `target` shows what the inputs ask for. In a pause or a safety shutdown the setpoint is 0. Only with the **Control** switch off does the setpoint show the calculated demand ([shadow run](#use-cases)).

### Reasons

The **Reason** sensor names the rule or mode that determined the setpoint:

| Reason | Meaning |
|---|---|
| `minimum` | the minimum flow |
| `co2` | the CO₂ ramp |
| `humidity_high` | the humidity-high ramp |
| `co2_and_humidity_high` | the CO₂ ramp and the humidity-high ramp ask for about the same flow (at most one flow step, 5 m³/h, apart after rounding to the flow step); shown as "CO₂ and humidity" |
| `dryness_protection` | the flow is lower than humidity-high (or, in the winter profile, the full CO₂ ramp) would ask for, because the air is dry |
| `away` | the away limit |
| `quiet_limit` | the quiet limit |
| `fallback` | no valid CO₂ sensor, fallback flow |
| `boost` | a manual boost |
| `off` | a pause |
| `safety_off` | a safety shutdown or the wait for the restart confirmation ([warning sources](#warning-sources)) |
| `shower`, `cooking` | an [automatic boost](#automatic-boosts) after a shower or while cooking |
| `bypass_boost` | the raised flow while the open bypass cools ([summer operation](#summer-operation)); shown as "Bypass cooling" |

During a boost the reason is the automatic rule (for example `co2`) when the automatic demand is higher than the boost level.

## Automatic boosts

Two detections raise the flow on their own while someone showers or cooks, and return to automatic control afterwards. They are set in **Boosts** ([options](#boosts)); without sensors they are off.

**Shower.** Each bathroom humidity sensor has its own detector. It keeps the values of the last **Window** (10 min). When the humidity is at least **Rise** (8 %) above the lowest value of the window, a shower boost starts: the flow goes to the **Level** (250 m³/h) at once, the lowest value is remembered as the baseline. The boost ends when the humidity is back at the baseline plus the **End offset** (5 %), after the **Maximum duration** (1 h) at the latest, or when the sensor has been invalid (unavailable, stale) for longer than the stale timeout (30 min). Example: 55 % → 64 % within 6 minutes starts the boost with baseline 55 %; it ends at 60 %.

**Cooking.** The same detector on kitchen air quality sensors (IAQ, VOC): **Rise** 50 in the unit of the sensor, **End offset** 15. For a quality score where a lower value is worse, turn **Higher value is worse** off; the detector then looks for a fall. In addition, a **Trigger entity** (the hood, a hob switch, or the hob power above the **Trigger threshold**, 100 W) starts the cooking boost directly; it runs on for **Run-on after the trigger** (15 min) after the trigger turned off, at most **Maximum duration** (90 min) from its start. A trigger that stays on after the maximum duration must turn off before it starts a new boost.

**Rules for both:**

- The mode is **Shower** or **Cooking** (priority below a pause and a manual boost, above fallback and automatic). With both active the higher level wins; with equal levels cooking.
- The target is the level, or the automatic demand if that is higher (then the reason is the automatic rule, e.g. `co2`).
- While the quiet limit applies (night window; all day in the quiet profile; never in the air quality profile) the level is capped at the **Quiet cap** (200 m³/h). Manual boosts are not capped. Above the humidity override the demand is not capped and still wins.
- **Resume** ends an automatic boost; switching **Control** off ends it as well. After every end the detector waits for the **Cooldown** (10 min) before it can start again.
- A pause or a manual boost has priority; an automatic boost that is still active takes over when it ends. While **Control** is off the detection runs and is shown, nothing is written.
- Active automatic boosts and cooldowns survive a restart; the values of the window are collected again.
- Every start and end appears in the logbook ("switched to Shower (detected, until 19:05)", "back to Automatic (detection ended)"); the **Ends at** entity shows the latest end.

**Sensor placement.**

- Bathroom sensors: in the bathroom, at head height, away from the shower spray and not directly at the extract valve (the extract air dilutes the rise). One sensor per bathroom; a guest bathroom gets its own. Never select a bathroom sensor as room humidity sensor: a shower would drive the humidity-high ramp to the max flow and distort the dryness protection.
- Kitchen sensors: an IAQ or VOC sensor in the kitchen, 1–2 m from the hob, not directly above it (steam, heat and grease give false values) and not in the extract duct. Cleaning agents, perfume and an open window to a smoker also raise VOC; the cooldown and the end offset keep such a boost short.
- A smart plug or a power meter of the hob is the most reliable cooking signal; combine it with the air quality sensor if the hob is not always used (an oven, a toaster).

**Tuning.**

1. Install the sensors, keep the defaults and watch a week of history of the sensors and of **Shower detected** / **Cooking detected**.
2. Missed showers (a slow rise, a large bathroom, a window open): lower **Rise** (e.g. 6 %) or extend the **Window** (15 min). False starts (a humid day, laundry drying): raise **Rise**.
3. A boost that ends too early: lower the **End offset**; one that runs too long (the bathroom stays humid): raise it, or shorten the **Maximum duration**.
4. For the kitchen, look at the typical rise of your sensor while cooking: VOC sensors in ppb may rise by several hundred, IAQ indexes by 50–150. Set **Rise** to about half of a typical cooking rise.
5. The [replay tool](#replay-of-recorded-history) runs recorded history of the bathroom and kitchen sensors with your settings, so you can try other values on past days; the [diagnostics](#diagnostics) show the values the detectors currently hold.

## Summer operation

A heat recovery unit warms the outdoor air with the extract air. On a cool summer night that is unwanted: with the **bypass** open, the air goes past the heat exchanger and cools the house. Set it up in **Summer** ([options](#summer)); without a bypass entity nothing is controlled.

**The bypass is open only while all of this is true:**

- it is **summer** (mean outdoor temperature of the last 24 hours at least 15 °C, or your season entity says so),
- the lock entity, if there is one, is off,
- the mean indoor temperature is at least 24 °C (then it cools down to 23 °C),
- the outdoor air is at least 10 °C and at least 2 K cooler than indoors,
- the outdoor air is **drier**: its dew point is at least 1 K below the indoor dew point. Relative humidity alone is misleading: 90 % at 14 °C is drier than 50 % at 26 °C.

Otherwise it is closed. Once open it stays open until the outdoor air is as warm or as humid as indoors; after closing it stays closed for at least 10 minutes. The attribute `reason` of the **Bypass** sensor says why it is open or closed.

**Bypass boost.** While the bypass cools, the flow is raised to 300 m³/h, in the night window (and all day in the quiet profile) to at most 200 m³/h. It has its own night cap because cooling happens mostly at night; the quiet limit and the away limit do not apply to it. It is not used while the rooms are too dry.

**Good to know**

- After the first setup the season is unknown until outdoor values of 18 hours are collected; the bypass stays closed until then. With a season entity it works at once.
- The unit's own bypass automatic is not used: a `select` that stands on "Auto" is set to the open or closed option. A change made elsewhere is corrected within a minute; to operate the bypass by hand, switch **Control** off or use the lock.
- In a pause and with **Control** off the bypass is not written.
- If the bypass does not react, the problem `bypass_mismatch` appears; the ventilation itself keeps running normally.
- The bypass can only cool as far as the outdoor air allows. It is not an air conditioner.

## Window hints

Sometimes a window does more than the unit: on a cool evening after a hot day, with many guests, or while the unit is off. At other times an open window works against the house. Switch the hints on in **Windows** ([options](#windows)); the sensor **Window hint** then shows **Open windows**, **Close windows** or **No hint**, with the reason as an attribute.

**Open** (only with all windows closed): `co2` (1400 ppm or more), `cooling` (summer, at least 24 °C indoors, cooler and drier outside; the limits are those of the bypass) and `humidity` (very humid indoors, drier outside). Never while a warning is active, the alarm is armed, the block entity is on or nobody is home.

**Close** (only with an open window): `warning`, `alarm` (armed) and `blocked` (for example rain) at once; `heat` and `humid` in summer, `cold` after 10 minutes of airing in winter. The last three wait while the CO₂ is still high.

Other reasons than the three immediate ones must hold for 10 minutes. The phones get a notification (**Notifications → Window hints**), removed when the hint ends; in the night window only for the three immediate reasons, and the same hint again after 2 hours at the earliest.

The integration never moves a window, and the hints do not change the flow. For motorised windows you can use the sensor in your own automation; protection against trapped fingers, rain and burglary is then up to you.

## When the setpoint is updated

The integration is event driven; it does not poll anything.

| Trigger | When |
|---|---|
| state change of a room sensor, presence entity, bathroom or kitchen sensor or the cooking trigger | after the debounce time (10 s); further changes within that time are evaluated together |
| periodic | every evaluation interval (1 min) |
| boost, pause, resume, profile change, control switch, end of a boost, pause or automatic boost | at once |
| state change of the actuator, off actuator, a readiness entity or a warning source | at once (warning details are fetched first, at most 10 s) |
| saving options, readiness conditions or warning sources | the entry is reloaded |

Control starts once Home Assistant has started. During the startup grace (1 min) the entities show values but nothing is written and no input problems are raised, because many sensors become available a few seconds after start; only a safety shutdown is applied at once. The setpoint keeps the flow the unit runs at until the first write after the grace.

Input values count only when they are **valid**: not `unavailable`, `unknown` or empty; numeric; reported within the stale timeout (30 min, also when the value did not change); and plausible (CO₂ 100–10000 ppm, humidity 0–100 %, temperature −50–60 °C, any number for kitchen sensors). Invalid values are left out of every calculation, listed in the setpoint attribute `invalid_inputs`, and reported as a problem after the problem delay.

## Entities

All entities belong to one device per entry (named after the entry, model "Demand controller"). The entity ids below are the ones created for the default name "Ventilation" with English as the server language; with German they are, for example, `sensor.ventilation_sollwert`. No entity is disabled by default.

| Entity | Entity id | Category | Description |
|---|---|---|---|
| Setpoint | `sensor.ventilation_setpoint` | | Flow the unit should run at (m³/h), after shaping; 0 in a pause. Attributes below. |
| Reason | `sensor.ventilation_reason` | | Rule or mode that determined the setpoint ([reasons](#reasons)). |
| Mode | `sensor.ventilation_mode` | | Automatic, Fallback, Boost, Shower, Cooking ([automatic boosts](#automatic-boosts)), Off, Safety shutdown (with [warning sources](#warning-sources)), Control off. |
| Ends at | `sensor.ventilation_ends_at` | | End of the current boost or timed pause, the latest end of an automatic boost; empty otherwise. |
| Boost | `button.ventilation_boost` | | Starts a boost with the **Boost duration** and **Boost level**; pressing again extends it by the duration. |
| Pause | `button.ventilation_pause` | | Stops the unit for the **Pause duration**. |
| Resume | `button.ventilation_resume` | | Ends a boost, pause or automatic boost and returns to automatic control. |
| Control | `switch.ventilation_control` | | Off: the integration writes nothing (no flow, no off/on, no readiness correction), rejects boost and pause, and ends a running boost or pause. It keeps calculating; the mode is "Control off". When it is switched on again after a pause had stopped the unit, the unit is started again. |
| Profile | `select.ventilation_profile` | | Balanced, Air quality, Quiet, Winter ([profiles](#profiles)). |
| Boost duration | `select.ventilation_boost_duration` | config | 15 min, 30 min, 1 h, 2 h. Restored after a restart. |
| Boost level | `number.ventilation_boost_level` | config | Flow of the boost button, minimum flow to max flow. Restored after a restart. |
| Pause duration | `select.ventilation_pause_duration` | config | 1 h (initial), 4 h, 8 h, Until resumed. Restored after a restart. |
| Problem | `binary_sensor.ventilation_problem` | diagnostic | On while a problem persists longer than the problem delay. |
| Safety warning | `binary_sensor.ventilation_safety_warning` | | Only with a warning source. On while any warning is active, overridden or not. Attribute `warnings`: list of `{source, headline, severity, overridden, since}`. |
| Shower detected | `binary_sensor.ventilation_shower_detected` | | Only with bathroom humidity sensors (0.3). On while a shower boost is active, also behind a pause or a manual boost. |
| Cooking detected | `binary_sensor.ventilation_cooking_detected` | | Only with kitchen sensors or a cooking trigger (0.3). On while a cooking boost is active. |
| Season | `sensor.ventilation_season` | | Only with an outdoor temperature sensor or a season entity (0.4). Summer or Winter; unknown until values of 18 hours exist. Attributes `outdoor_mean`, `outdoor_mean_hours`. |
| Bypass | `binary_sensor.ventilation_bypass` | | Only with a bypass entity (0.4). On while the bypass entity shows open; unknown for any other state. Attributes `target`, `reason`, `indoor_temperature`, `outdoor_temperature`, `indoor_dew_point`, `outdoor_dew_point`. |
| Window hint | `sensor.ventilation_window_hint` | | Only with window hints switched on (0.5). No hint, Open windows or Close windows. Attributes `reason`, `open_windows`, `indoor_temperature`, `outdoor_temperature`, `indoor_dew_point`, `outdoor_dew_point`. |
| Safety override | `switch.ventilation_safety_override` | | Only with a warning source. On: the active warnings are overridden and the unit keeps running. Off: an active warning switches the unit off again. Without an active warning turning it on has no effect. |

### Setpoint attributes

| Attribute | Content |
|---|---|
| `mode`, `reason`, `profile` | as the entities |
| `reasons` | the single reasons behind `reason`: `co2` and `humidity_high` for `co2_and_humidity_high`, otherwise just the reason |
| `target` | flow the active mode asks for, before shaping |
| `written`, `last_write` | last flow written to the unit and when |
| `actuator_value` | current native value of the actuator (not recorded) |
| `contributions` | `minimum`, `co2`, `humidity_high`, `fallback`, `boost`, `shower`, `cooking`, `bypass_boost` (flow or empty; `shower` and `cooking` are the capped levels while the automatic boost is active, `bypass_boost` the level while the open bypass cools) |
| `co2_max`, `co2_max_entity` | highest valid CO₂ value and its sensor |
| `humidity_max`, `humidity_max_entity`, `humidity_mean` | highest and mean valid room humidity |
| `limits` | active limits: `away`, `quiet`, `dry` (also when they did not change the value) |
| `invalid_inputs` | sensors currently ignored |
| `write_blocked_by` | why nothing was written: `grace`, `interval`, `deadband`, `disabled`, `not_ready`, `unavailable`, or empty (not recorded) |
| `off_method` | in a pause: `off_actuator` or `minimum` |

### Problems

The **Problem** sensor's attribute `problems` lists `{key, entity_id, since}` for every problem older than the problem delay. Problems clear themselves when the cause is gone.

| Key | Meaning |
|---|---|
| `actuator_unavailable` | the actuator or off actuator is unavailable; nothing is written. For the bypass entity only the bypass is not written |
| `not_ready` | a readiness condition is not met; nothing is written |
| `write_failed` | a service call to the unit failed (see the log) |
| `write_mismatch` | the actuator did not show the written value, also after a retry |
| `bypass_mismatch` | the bypass entity does not take the wanted position after 3 attempts; the flow is still controlled |
| `inputs_invalid` | a room sensor is invalid (one entry per sensor) |
| `no_valid_co2` | CO₂ sensors are configured but none is valid; the fallback flow is used |
| `warning_source_unavailable` | an entity of a warning source is unavailable (one entry per source) |
| `warning_details_failed` | the details of an active warning could not be fetched; it counts as a warning without details |
| `missing_entity` | a configured entity (or the device of a warning source) no longer exists (one entry per entity, see the [repair issue](#repair-issues)) |
| `missing_notify_service` | a phone selected in **Notifications** no longer exists (see the repair issue) |

## Actions

All actions take an optional **Entry** (`config_entry_id`). It can be left out when exactly one enabled entry exists.

| Action | Fields | Effect |
|---|---|---|
| `better_home_ventilation.boost` | `duration` (minutes, 5–720, optional; default: the **Boost duration** entity), `level` (m³/h, minimum flow to max flow, optional; default: the **Boost level** entity) | Starts a boost, or extends a running one by the duration (from its current end, never beyond the maximum duration from now); a given level replaces the running level. Replaces a pause. |
| `better_home_ventilation.pause` | `duration` (minutes, 1–10080, optional; without it the pause lasts until resumed) | Stops the unit. Replaces a boost. |
| `better_home_ventilation.resume` | – | Ends a boost or a pause; confirms the restart after a safety shutdown. |
| `better_home_ventilation.override_safety` | – | Keeps the ventilation running despite the current warnings, or ends the wait for the restart confirmation ([warning sources](#warning-sources)). |

Errors (shown translated in the UI):

| Error | When |
|---|---|
| `entry_required` | no entry given and there is not exactly one entry |
| `entry_not_found` | the given id is not a Better Home Ventilation entry |
| `entry_not_loaded` | the entry is not loaded (for example disabled or failed) |
| `level_out_of_range` | the boost level is outside minimum flow to max flow |
| `control_disabled` | boost or pause while the **Control** switch is off (the buttons raise the same error) |
| `no_active_warning` | `override_safety` without an active warning or restart wait |

Between boost and pause the last command wins. A boost or pause that ends while Home Assistant is offline ends at the next start.

## Events and logbook

| Event | When | Data |
|---|---|---|
| `better_home_ventilation_mode_changed` | the mode changed | `entry_id`, `device_id`, `name`, `from_mode`, `to_mode`, `reason`, `setpoint`, `trigger`, `source`, `warning` (headline of the warning, or the source name, when the new mode is `safety_off`), `ends_at` (end of a new boost or timed pause, the latest end of an automatic boost, ISO 8601) |
| `better_home_ventilation_readiness_corrected` | a readiness condition was corrected automatically | `entry_id`, `entity_id`, `from_state`, `to_state` |
| `better_home_ventilation_bypass_changed` | the integration changed the bypass position | `entry_id`, `device_id`, `name`, `position` (`open`, `closed`), `reason` |

`trigger` is one of `startup`, `command`, `timeout`, `timeout_while_offline`, `inputs_lost`, `inputs_restored`, `control_switch`, with warning sources `warning`, `warning_ended` and `override`, and for automatic boosts `detector_start` and `detector_end` (an automatic boost that ends at its maximum duration has `timeout`, one whose sensor failed `inputs_lost`). `source` (for commands) is `button`, `service`, `voice`, `notification` or `external` (at the unit).

Every mode change appears in the logbook of the device, linked to the **Mode** sensor, for example "Ventilation switched to Boost (button, until 18:30)" or "Ventilation back to Automatic (timeout)". Bypass changes appear as well ("Ventilation opened the bypass (cooling with outdoor air)"). The text is in the server language. The setpoint itself is not logged per write; its history is in the **Setpoint** sensor.

## Voice control

The integration registers four intents for Assist. They have no entity target; they act on the ventilation entry.

| Intent | Slots | Does | Answer (example) |
|---|---|---|---|
| `BetterVentilationBoost` | `duration` (minutes, 5–720), `level` (m³/h), `name` – all optional | boost like the action; without slots the **Boost duration** and **Boost level** entities | "Ventilation boosted to 300 m³/h until 18:30." |
| `BetterVentilationPause` | `duration` (minutes, 1–10080), `name` – optional | pause; without a duration until resumed | "Ventilation paused until 19:30." |
| `BetterVentilationResume` | `name` (optional) | ends a boost or pause | "Ventilation is back to Automatic." |
| `BetterVentilationStatus` | `name` (optional) | nothing, it answers | "Ventilation: Automatic, 165 m³/h, reason: CO₂." |

`name` is the title of the entry (case does not matter); it is only needed with more than one entry. Answers are in the language of the request (English and German). Errors are spoken too: control switched off, a level outside minimum to max flow, no or several matching entries. The logbook shows the source "voice".

**LLM conversation agents** (OpenAI, Google, Anthropic, Ollama and others with the Assist API enabled) get the four intents as tools by themselves, with a description of each and its slots: "Boost the ventilation for 45 minutes", "Why is the ventilation so loud?". Nothing has to be exposed. In Home Assistant 2026.10 and later the tools are called `better_home_ventilation__BetterVentilationBoost` and so on.

**The default conversation agent** ("Home Assistant") only understands sentences it knows. A custom integration cannot add sentences to it, so copy the example sentences:

1. Copy [`examples/custom_sentences/en/better_home_ventilation.yaml`](examples/custom_sentences/en/better_home_ventilation.yaml) (or [`de`](examples/custom_sentences/de/better_home_ventilation.yaml)) to `<config>/custom_sentences/en/` (or `de/`) of your Home Assistant, for example with the File editor or Samba add-on. Keep the folder name of the language.
2. Restart Home Assistant.
3. Try "boost the ventilation for 30 minutes", "ventilation off for 2 hours", "ventilation back to normal", "what is the ventilation doing" (German: „Lüftung Boost“, „Lüftung 30 Minuten stärker“, „Lüftung für 2 Stunden aus“, „Lüftung wieder normal“, „Was macht die Lüftung?“).

The files also contain the spoken error answers. Adapt the sentences as you like. They have no `name` slot, so they work with one entry; the file explains how to add the names of several entries. If a sentence collides with a built-in one (for example "turn off the ventilation" when an entity is called "Ventilation"), rephrase it in the file.

Independently of the intents, every button and switch of the integration can be exposed to Assist like any entity.

## Repair issues

Repair issues appear under **Settings → System → Repairs**.

| Issue | When | Fix |
|---|---|---|
| **<entity> not found** | an entity selected in the settings (actuator, off actuator, sensors, presence, a readiness condition or warning source entity) exists neither as an entity nor in the entity registry 5 minutes after Home Assistant started, or it was deleted from the entity registry; also a warning source device that was deleted. The issue names each entry and the step it is used in. The ventilation keeps running with the remaining entities, and the problem `missing_entity` is raised | open the settings of the entry and choose an existing entity in the named step (or delete the readiness condition or warning source); the issue disappears by itself when the entity exists again or is no longer used. A renamed entity is followed automatically and raises no issue |
| **Notify service … not found** | a phone selected in **Notifications** no longer exists | open **Notifications** and save |
| **Stored state of … was reset** | the stored state could not be read (damaged, or written by a newer version after a downgrade) and was replaced by the defaults: boost, pause and overrides ended, the control switch is on, the profile is Balanced | check the **Control** switch and the **Profile**; the issue is for information only, ignore it (it is gone after the next restart) |

## Diagnostics

**Download diagnostics** in the entry's menu (⋮) on the integration page gives a JSON file for bug reports and for the [replay](#replay-of-recorded-history):

- the settings (options) and all readiness conditions and warning sources,
- the stored state (boost, pause, profile, control switch, warnings, overrides, active automatic boosts and cooldowns),
- the values the shower and cooking detectors currently hold (`controller.detectors`),
- the current state, `last_changed` and `last_reported` of every entity the integration reads,
- the last 100 decisions (mode, reason, setpoint, every contribution, limits, invalid inputs, problems, why nothing was written),
- the current problems and warnings.

The selected phones (notify services) are removed from the file, entity attributes are not included, and the states of `person` and `device_tracker` entities are reduced to `home` / `not_home`, that of an alarm system to `armed` / `disarmed`. Warning texts are included as received.

## Replay of recorded history

`tools/replay.py` runs recorded sensor history through the same control logic and reports what the integration would have done, before you let it write to your unit. It needs only Python 3.14, not Home Assistant. Run it from a clone of the repository:

```bash
python tools/replay.py history.csv options.json --tz Europe/Berlin --decisions decisions.csv
```

- `history.csv`: one row per recorded state with a header row and the columns `time`, `entity_id`, `state` (ISO 8601 times; times without offset are in `--tz`). The history download of Home Assistant (`entity_id,state,last_changed`) and InfluxDB exports (`_time`, `_value`) work as they are. Include the CO₂ and humidity sensors and the presence entities, and for the [automatic boosts](#automatic-boosts) the bathroom and kitchen sensors and the cooking trigger, for the [summer operation](#summer-operation) the outdoor and indoor sensors (in °C) and the season and lock entities; the actuator and the bypass are simulated.
- `options.json`: the [diagnostics download](#diagnostics) of the entry (or just its options). Edit the options in the file to try other settings.
- `--profile balanced|air_quality|quiet|winter` (default balanced), `--interval` (seconds between periodic evaluations, default the evaluation interval of the options), `--stale` (a sensor without a recorded state for the stale timeout counts as invalid; off by default, because recordings usually hold only changes), `--decisions` (one CSV row per evaluation).

Example output:

```text
Replay 2026-01-12 01:00 - 2026-01-14 00:50 (2.0 days), 3154 evaluations, profile balanced
Setpoint (m³/h, time-weighted): min 80, p5 80, p25 80, p50 165, p75 250, p95 340, max 340, mean 178
Time per reason:
  co2                   40.1 %
  minimum               21.3 %
  away                  17.8 %
  quiet_limit           12.5 %
  humidity_high          6.3 %
  fallback               2.1 %
Time per mode:
  automatic             97.9 %
  fallback               2.1 %
Writes per day: mean 32.7, max 52 (2026-01-12), total 98
  2026-01-12  52
  2026-01-13  46
  2026-01-14  0
Longest at max flow (400 m³/h): never
```

The replay assumes that the unit takes every written value at once. It leaves out readiness conditions, warning sources and manual commands (boost, pause). Replay a winter month before going live and check the share of `co2` against `minimum` and the writes per day. To tune the shower and cooking detection, replay days with showers and cooking and compare the time in the modes `shower` and `cooking` (and the rows of `--decisions`) with when someone actually showered or cooked.

## Examples

### Dashboard

[`examples/dashboard.yaml`](examples/dashboard.yaml) is a dashboard with one view and built-in cards only: tiles for setpoint, mode, reason, end time, profile, control and problem, buttons for boost, pause and resume, the parameter entities, the key decision attributes, a history graph of setpoint, reason and mode, and a logbook card. Create a new dashboard, open **Edit dashboard → ⋮ → Raw configuration editor** and replace the content with the file (or paste its view under `views:` of an existing dashboard), then adjust the entity ids to your installation.

### Automations

Boost while the cooker hood runs (with 0.3, select the hood as **Trigger entity** of the [cooking detection](#automatic-boosts) instead):

```yaml
triggers:
  - trigger: state
    entity_id: switch.kitchen_hood
    to: "on"
actions:
  - action: better_home_ventilation.boost
    data:
      duration: 45
      level: 300
```

Pause while a window is open and resume when it is closed again:

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.living_room_window
    to: "on"
    for: "00:02:00"
    id: open
  - trigger: state
    entity_id: binary_sensor.living_room_window
    to: "off"
    id: closed
actions:
  - choose:
      - conditions:
          - condition: trigger
            id: open
        sequence:
          - action: better_home_ventilation.pause
            data:
              duration: 120
      - conditions:
          - condition: trigger
            id: closed
        sequence:
          - action: better_home_ventilation.resume
```

Note that `resume` also ends a boost that was started in the meantime.

## Limitations and FAQ

### Why are extract-duct IAQ, VOC or CO₂-equivalent sensors not supported?

A sensor in the extract duct measures the mixed air of the whole home, diluted by every room with good air, so one occupied bedroom with high CO₂ barely shows up. IAQ indices and CO₂-equivalent values (eCO₂) are estimates from VOC readings, not CO₂: they react to cooking, cleaning agents and perfume, and their baseline drifts. The integration controls from **real CO₂ sensors in the rooms** and lets the worst room win. The CO₂ field only offers sensors with the device class `carbon_dioxide`; do not select a CO₂-equivalent sensor even if it uses that device class. Temperature and humidity from the extract duct are fine for monitoring, but not as control inputs.

### Which humidity sensors should I use?

Only sensors in **living and sleeping rooms**. Not in bathrooms (a shower would drive the humidity-high ramp to the max flow and distort the mean that dryness protection relies on; bathroom sensors belong to the [shower detection](#automatic-boosts)), not in rooms with a humidifier (the integration would ventilate the added moisture away, and the room would never look dry), and not in the extract duct.

### Pets and away

While nobody is home, CO₂ is ignored and the flow drops to the minimum flow, because nobody produces CO₂. Pets do. If pets stay at home alone, choose the **Air quality** profile while you are away, turn off **Away limit**, or do not configure presence entities. Humidity-high and the fallback flow still apply while away.

### What happens when sensors fail?

Failed, stale or implausible values are ignored, never read as 0. If one of several CO₂ sensors fails, the others are used. If CO₂ sensors are configured and none is valid, the mode becomes **Fallback** and the fallback flow (150 m³/h) is used, also while away; the quiet limit still applies. Without any valid input and without CO₂ sensors, the minimum flow is used. Every invalid sensor is listed in `invalid_inputs` and, after the problem delay, turns the problem sensor on. When the actuator itself is unavailable, nothing is written until it is back.

A sensor that is removed from Home Assistant counts as invalid and raises a [repair issue](#repair-issues). A renamed sensor (new entity id) is followed automatically.

### My CO₂ sensor shows less than 400 ppm

Outdoor air has about 420 ppm, so a room cannot really be lower. Values well below ~400 ppm (for example 190–250 ppm at night) mean the sensor needs calibration: sensors with automatic baseline calibration drift when the room never gets fresh air, or they were calibrated in a closed room. The integration still uses such values (CO₂ from 100 ppm counts as valid), because the rise in an occupied room still shows, but the CO₂ ramp then starts later than it should. Calibrate the sensor outdoors or at an open window as its manual describes.

### Pause does not stop the unit

Without an off actuator, a pause (and every other "off") writes the lowest actuator value: 0 % for a `fan`, the lowest value of a `number` (**Actuator minimum** if set, else its `min` attribute, else 0), the lowest mapped stage for a `select`. The setpoint attribute `off_method` is then `minimum`. Many units do not stop at that value: they ignore flows below their own minimum (for example 50 m³/h) and keep running.

Fix: configure an **off actuator**, at setup in the section **Off actuator** or later in **Configure → Actuator**. Choose the entity that really stops the unit, for example a standby switch such as `switch.ventilation_standby`, and set **Unit stopped when** to the state that means stopped (On for a standby switch, Off for a power switch). A pause then switches that entity and writes no flow value; resuming switches it back and writes the setpoint again.

If the unit has no such entity, the lowest value is all the integration can do. Raising **Actuator minimum** does not help: it only moves the lowest written value.

### Stopping the unit at the unit counts as a pause

If the off actuator (or a `fan` actuator without an off actuator) is switched to "stopped" by anyone other than the integration, for example at the unit's panel or in its app before a filter change, the integration takes it as a **pause until resumed** (logbook: "at the unit"). Starting the unit there again ends the pause. Changes from or to `unavailable` (for example when the unit restarts) are not commands, and while the **Control** switch is off such changes are ignored. A reminder follows after the time set in the [Notifications](#notifications) options.

Many devices report a command only on their next poll (for example an ESPHome Modbus device every 30 s). If the unit reaches the state the integration has just switched it to within 60 s, that is the integration's own change, not a stop or start at the unit: a pause for one hour stays a pause for one hour.

A changed flow value at the unit is not a pause: it is taken as the current flow, and the next write follows the normal shaping rules.

### Running two controllers

Only one controller may write to the unit. If an existing automation, blueprint or the unit's own schedule also sets the flow, both fight: values jump, the integration reports `write_mismatch`, and the history is meaningless. **Disable the existing automation while the integration writes** and re-enable it if you remove the integration or switch its **Control** switch off for good. For a comparison without writing, keep the **Control** switch off ([shadow run](#use-cases)).

### Other limitations

- One actuator per entry; multi-zone systems with dampers are not supported.
- A pause without an off actuator writes the lowest actuator value, which may not stop the unit completely (`off_method: minimum`, see [Pause does not stop the unit](#pause-does-not-stop-the-unit)).
- Changing the max flow does not change the flows derived from it; adjust them in **Control**, **Boosts** and **Summer**.
- The logbook text is in the server language, not in each user's language.
- An entity without an entity registry entry (for example a YAML template sensor without `unique_id`) that disappears while Home Assistant runs is reported as missing only after the next restart.
- The place in the text of the repair issue "… not found" (for example "step Inputs") is in the server language.

## Troubleshooting

| Symptom | What to check |
|---|---|
| The target changes but the setpoint and the unit do not | Setpoint attribute `write_blocked_by`: `disabled` (Control switch off; the setpoint shows the demand), `not_ready` (readiness condition, for example the control mode), `unavailable` (actuator), `grace` (just started), `interval` / `deadband` (shaping holds on purpose). Then the **Problem** sensor's `problems` attribute. |
| The unit runs at another value than the setpoint | Another automation or the unit's own program writes too ([two controllers](#running-two-controllers)); the problem `write_mismatch` appears. Or the unit needs a readiness condition. |
| `write_failed` | A service call to the unit failed; the Home Assistant log has the error. |
| A sensor is in `invalid_inputs` | It is unavailable, not numeric, has not reported within the stale timeout, or is outside the plausible range (CO₂ 100–10000 ppm, humidity 0–100 %). |
| The flow reacts slowly | That is the output shaping: one change per 5 minutes, at most 50 m³/h per change by default. Boosts, pauses and profile changes act at once. Tune the **Output shaping** section if needed. |
| The flow stays low although CO₂ is high | Look at `limits` and the reason: `away` (nobody home), `quiet_limit` (night window or quiet profile) or `dryness_protection` (winter profile). |
| The mode is Fallback | No CO₂ sensor is valid; see `invalid_inputs`. |
| Boost or pause is rejected | The **Control** switch is off (`control_disabled`). |
| The unit went into a pause by itself | It was stopped at the unit or by another integration ([external stop](#stopping-the-unit-at-the-unit-counts-as-a-pause)); the logbook shows "at the unit". |
| The bypass stays closed | The attribute `reason` of the **Bypass** sensor: for example `season_unknown` (less than 18 hours of outdoor values), `indoor_cool`, `outdoor_humid` or `locked` ([summer operation](#summer-operation)). |
| Entity ids differ from this README | They depend on the device name and the server language. |
| No notification arrives on the phone | The phone is selected in **Notifications** and the kind is switched on; the Companion app may notify (test with **Developer tools → Actions**, `notify.mobile_app_…`); a repair issue `missing_notify_service` means the service was renamed or removed. Without a reachable phone a persistent notification is created; a failed send is in the log. |
| Assist does not understand a voice command | The default conversation agent needs the [example sentences](#voice-control) in `<config>/custom_sentences/<language>/` and a restart. "There are several ventilation units": say the entry title or add the names to the sentence file. |
| A repair issue "… not found" | An entity used in the settings was deleted or its integration is not loaded; see [repair issues](#repair-issues). |
| Tapping an action does nothing | The answer came late (the warning was already lifted or the unit restarted), or the notification belongs to an entry that was deleted and created again. Use the **Safety override** switch or the **Resume** button. |

For more detail enable debug logging on the integration page (**Enable debug logging**), reproduce the issue, and disable it again to download the log.

## Removal

1. Press **Resume** and wait until the unit runs, so that it is not left stopped. Removing the integration does not write anything to the unit: it stays at the last written flow, or stopped if a pause had stopped it.
2. Open the integration page ([see above](#changing-the-settings-later)) and select **Delete** in the entry's menu (⋮). The device, its entities, the readiness conditions, the warning sources and the stored controller state are removed.
3. If you installed with HACS: in HACS, open **Better Home Ventilation** and select **Remove**. If you installed manually: delete the folder `custom_components/better_home_ventilation/`.
4. Restart Home Assistant.
5. Re-enable your previous automation if you had one.

## Not in scope

Device drivers (use the integration or ESPHome package for your unit), humidifier control, multi-zone systems. See [non-goals](docs/spec/README.md#non-goals).

## Documentation

- [Specification](docs/spec/README.md) (source of truth for the behavior)
- [Glossary](CONTEXT.md)
- [Implementation plan](docs/plan.md)
- [Changelog](CHANGELOG.md)

## Development

Home Assistant does not run on Windows, so development happens in WSL (Ubuntu) with [uv](https://docs.astral.sh/uv/) and Python 3.14. Keep the virtual environment in the WSL home directory, not on `/mnt/c`.

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh   # installs uv to ~/.local/bin
uv python install 3.14
uv venv --python 3.14 ~/.venvs/bhv
uv pip install --python ~/.venvs/bhv/bin/python -r requirements_test.txt
source ~/.venvs/bhv/bin/activate
```

`requirements_test.txt` pins `pytest-homeassistant-custom-component` to the latest supported Home Assistant version; CI also runs the tests against the minimum version (2026.4).

From the repository root:

| Check | Command |
|---|---|
| format | `ruff format --check .` (`ruff format .` to fix) |
| lint | `ruff check .` |
| types | `mypy` and `MYPYPATH=custom_components/better_home_ventilation mypy tests/engine tools tests/tools` |
| tests | `pytest --cov` (fails below 90 % coverage) |
| engine and replay tool tests only (no Home Assistant needed) | `pytest tests/engine tests/tools` |

The control logic lives in `custom_components/better_home_ventilation/engine/` and must not import Home Assistant. Ruff enforces this through `engine/ruff.toml`, and a test imports the engine with Home Assistant blocked. The Home Assistant glue (controller, actuator adapters, entities, actions, logbook, config flow) lives next to it in `custom_components/better_home_ventilation/`.

### Adding a details provider

Details providers live in `custom_components/better_home_ventilation/warning_providers/`, one module per integration, registered in `REGISTRY` by the entity registry platform. A provider is one class:

```python
class ExampleProvider:
    name = "example_platform"

    async def async_get_details(
        self, hass: HomeAssistant, entity_id: str, state: State
    ) -> list[WarningDetails]:
        # Called only for an active entity.
        return [
            make_details(
                key=..., headline=..., text=..., actions=..., severity=..., sender=...
            )
        ]
```

- Build every warning with `engine.safety.make_details`; it strips HTML and normalises the severity (CAP words, levels 1–4, Meteoalarm awareness levels).
- `key` is the provider's identity of the warning (for example a CAP id); warnings with the same key are the same warning across evaluations.
- Return an empty list when the entity has no details (it then counts as one warning without details). Raise `DetailsError` when the details cannot be fetched; the call must finish within `DETAILS_TIMEOUT` (10 s).
- Add a test with a recorded state of the integration (see `tests/components/test_warning_providers.py`).

Behavior changes start in the [specification](docs/spec/README.md); see [CLAUDE.md](CLAUDE.md) for the working rules. User-visible changes go into [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE)
