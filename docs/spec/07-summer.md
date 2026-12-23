# 07 Summer operation and bypass

Phase 0.4, BHV-60 to BHV-64. Answers [Q12](README.md#open-questions) (decided 2026-12-22 from ventilation practice, the requirements of 2026-10-21 and the rules of the earlier phases). The engine part is `engine/summer.py`; everything here is pure except the reading and writing of entities.

A heat recovery unit warms the outdoor air with the extract air. On a cool summer night that works against the user: the **bypass** leads the air past the exchanger, so the house is cooled for free. Cool outdoor air can still be more humid than the indoor air (warm rain, morning fog), and with a cooled floor or ceiling humid air condenses. So the bypass opens only when the outdoor air is cooler **and** drier.

## Season (BHV-60)

The season is `summer`, `winter` or unknown (not determined yet). It only releases the bypass; it changes neither the ramps nor the profiles.

| Source | Rule |
|---|---|
| `season_entity` configured | summer while its state is one of `season_summer_states` (case-insensitive; empty list = `on`), otherwise winter. `unavailable`/`unknown`: the last season is kept, the entity is an invalid input |
| otherwise `outdoor_temperature_sensor` | rolling mean of the last 24 h: summer when mean ≥ `season_threshold`, winter when mean < `season_threshold − season_hysteresis`, in between unchanged (winter if unknown) |

The rolling mean is the mean of hourly means (UTC hours), so a sensor that reports often in one hour does not outweigh the others. Every evaluation adds the current valid value to the current hour. The season is only (re)determined with values in at least **18** of the last 24 hours; a few warm afternoon hours are not a daily mean. Until then the stored season is kept; on the first start it is unknown for up to 18 hours (a `season_entity` works at once).

Completed hours and the season are persisted. The running hour is not: it changes with every evaluation and would write the store every minute.

Defaults: threshold 15 °C (the usual heating limit), hysteresis 2 K.

## Bypass position (BHV-61)

The bypass is **open** only if all conditions hold; the first one that fails, in this order, is the reason for **closed**:

| # | Condition | Reason if it fails |
|---|---|---|
| 1 | season known | `season_unknown` |
| 2 | season is summer | `winter` |
| 3 | `bypass_lock_entity`, if configured, is not `on` (unavailable counts as locked) | `locked` |
| 4 | indoor temperature, outdoor temperature, outdoor humidity and living humidity all have a valid value | `inputs_invalid` |
| 5 | indoor ≥ `bypass_indoor_target` | `indoor_cool` |
| 6 | outdoor ≥ `bypass_outdoor_min` (no cold draught, no condensation on ducts) | `outdoor_cold` |
| 7 | outdoor ≤ indoor − `bypass_temperature_difference` | `outdoor_warm` |
| 8 | outdoor dew point ≤ indoor dew point − `bypass_dew_point_margin` | `outdoor_humid` |
| 9 | the bypass has been closed for at least 10 minutes | `waiting` |

With all met the reason is `cooling`.

**Hysteresis:** the thresholds above are for opening. An open bypass stays open until indoor < target − `bypass_hysteresis`, outdoor < minimum − 1 K, outdoor > indoor, or outdoor dew point > indoor dew point. Closing is never delayed; condition 9 only limits re-opening, so the damper does not move back and forth.

- **Indoor temperature** = mean of the valid `indoor_temperature_sensors`; one sunny room must not cool the whole house.
- **Dew points** with the Magnus formula (17.62 / 243.12 °C, over water). Indoor: mean indoor temperature and mean living humidity (`humidity_sensors`). The sensors are not paired per room; a difference of 1–2 K between rooms shifts the result by a few tenths, less than the margin.
- All temperatures are calculated in °C; the glue converts sensors that report °F.
- The outdoor and indoor sensors follow the usual [input validity](02-control.md#input-validity) with a plausibility range of −50…60 °C.

**Held position:** during the startup grace (`startup`; sensors may still be missing) and in the off modes (`unit_off`; no air flows) nothing is decided or written; the last position is kept.

The profiles do not change the bypass decision. The unit's own automatic bypass must not interfere: a `select` with an "auto" option is always set to the open or the closed option.

### Writing the bypass

- Actuator: `select`/`input_select` (one option per position) or `switch`/`input_boolean`. `bypass_open_state` and `bypass_closed_state` name the two states; every other state (e.g. "Auto") is neither.
- The entity is compared with the wanted position in every evaluation. If it differs, it is written, at most once per 60 s; after 3 attempts it is the problem `bypass_mismatch` and the retry interval is 5 min (the mechanism of the [readiness conditions](02-control.md#readiness-and-availability)). This is verification, retry and the correction of changes made elsewhere in one rule.
- Nothing is written while control is disabled (hands-off, the position is only calculated), during the startup grace, in the off modes, while a readiness condition is not met, or while the entity is unavailable (problem `actuator_unavailable` with its entity id). None of this blocks the flow.
- Switching control off leaves the bypass where it is.
- The bypass entity must not be the actuator, the off actuator or the entity of a readiness condition; two rules would fight over it.

## Bypass boost (BHV-62, BHV-63)

While the bypass is open for cooling, the demand is raised to the **bypass boost level**:

```text
night  = now in night_start…night_end, or profile is quiet
level  = min(bypass_boost_flow, bypass_boost_night_flow) if night else bypass_boost_flow
active = bypass_boost_enabled and level > 0 and not dry
         and wanted position is open and (control disabled or the entity shows open)
demand = max(demand after limits, level)          # reason bypass_boost if level is higher
```

- It is applied **after** the limits: the away limit does not stop it (an empty house may be cooled as well), and the quiet limit does not cap it. At night its own cap `bypass_boost_night_flow` applies instead; 0 = no bypass boost at night.
- The night window counts here even if `night_enabled` is off, because the cap is independent of the quiet limit. The quiet profile counts as night all day.
- `dry` (dryness protection) stops the boost: drier outdoor air would dry the rooms further. The bypass itself may stay open.
- `demand_unquiet` is raised as well, so a user boost or an auto boost never lowers the flow while cooling.
- The mode stays `automatic` (or `fallback`). Output shaping is as usual; when the night cap takes over, a flow above it is brought down without the dead band, like the [strict quiet limit](02-control.md#output-shaping).

## Visibility (BHV-64)

- Sensor `season` and binary sensor `bypass`, see [04-interface.md](04-interface.md#entities).
- Event `better_home_ventilation_bypass_changed` with `position` (`open`/`closed`) and `reason`, fired with the first write of a new position (or of a correction after a change elsewhere), and described in the logbook.

## Persistence

`season`, `outdoor_hours` (completed hours, at most 24), `bypass_open` and `bypass_closed_since` are stored (store minor version 4).
