# 08 Window hints

Phase 0.5, BHV-70 to BHV-74. Details decided 2026-12-23 ([Q16](README.md#open-questions)). The engine part is `engine/windows.py`.

The unit covers the everyday demand. Some situations are better solved with a window: a warm house on a cool evening, a room full of guests, a unit that is off. In others an open window works against the house: heat or muggy air comes in, heating energy is lost, or it stands open while a warning is active or the alarm is armed. The integration already has the measurements, so it says when opening or closing pays off.

It only gives **hints**. It never moves a window: a motorised window needs protection against trapped fingers, rain and burglary that an integration cannot give. The hint sensor can be used in own automations. Hints change neither the flow nor the bypass.

Hints are off until `window_hints_enabled` is switched on.

## Inputs

| Input | Use |
|---|---|
| `window_sensors` (optional, on = open) | which windows are open. Without them there are only hints to open |
| CO₂ and living humidity sensors | as for the demand |
| indoor and outdoor temperature, outdoor humidity, season | from the step `summer` ([07-summer.md](07-summer.md)); a bypass is not needed |
| `window_alarm_entity` (optional) | an alarm control panel; every state but `disarmed` counts as armed |
| `window_block_entity` (optional) | an on/off entity that wants closed windows while on: rain, storm, pollen |
| warning sources | the blocking warnings of the [safety shutdown](03-modes.md#safety-shutdown); an overridden warning does not count |

A missing value only switches off the reasons that need it. An unavailable window sensor counts as not open. An unavailable alarm or block entity prevents hints to open but gives none to close. All three are invalid inputs while unavailable.

## Hint and reason (BHV-70, BHV-71, BHV-72)

The hint is `close` or `open` with a reason, or `none`. The first matching reason counts.

**`close`** (only while at least one window sensor is on):

| # | Reason | Condition | Ends |
|---|---|---|---|
| 1 | `warning` | a blocking warning | at once |
| 2 | `alarm` | the alarm is armed | at once |
| 3 | `blocked` | the block entity is on | at once |
| 4 | `heat` | summer, indoor ≥ `bypass_indoor_target − bypass_hysteresis`, outdoor > indoor + 1 K | outdoor ≤ indoor |
| 5 | `humid` | summer, outdoor dew point > indoor dew point + `bypass_dew_point_margin` | outdoor dew point ≤ indoor dew point |
| 6 | `cold` | winter, outdoor < `season_threshold`, a window open for `window_airing_duration` (0 = never) | windows closed |

4 to 6 do not apply while the CO₂ is at or above `window_co2`: the airing is still needed.

**`open`** (only while no window sensor is on, nobody is known to be away, no blocking warning, alarm disarmed, block entity off):

| # | Reason | Condition | Ends |
|---|---|---|---|
| 1 | `co2` | highest CO₂ ≥ `window_co2` | CO₂ < `window_co2` − 200 ppm |
| 2 | `cooling` | summer, indoor ≥ `bypass_indoor_target`, outdoor ≤ indoor − `bypass_temperature_difference`, outdoor dew point ≤ indoor dew point − `bypass_dew_point_margin` | indoor below target − hysteresis, or outdoor warmer or more humid than indoors |
| 3 | `humidity` | highest living humidity ≥ `humidity_high_end`, outdoor dew point ≤ indoor dew point − `bypass_dew_point_margin` | humidity < `humidity_high_start`, or outdoor dew point > indoor dew point |

- `warning`, `alarm` and `blocked` count at once. Every other reason must hold for 10 minutes first: the unit gets time to solve it, and a door that opens briefly gives no hint.
- `cooling` also applies while the bypass cools; open windows move several times the air of the unit.
- 1400 ppm is about 1000 ppm above outdoor air, the limit to low indoor air quality; the ramp has the unit at its maximum before that.
- 10 minutes of airing exchange the air in winter; after that mainly walls and furniture cool down.
- During the startup grace there is no hint (`none`).

## Notifications (BHV-73)

With `notify_windows` a hint is sent to the phones (kinds `window_open` and `window_close`, tag `window`), with the reason and, for `close`, the open windows.

- It is cleared when the hint ends.
- In the night window (`night_start`…`night_end`, whatever `night_enabled` says) only `warning`, `alarm` and `blocked` are sent. A hint that still applies in the morning is sent then.
- While a hint is shown, a change of its reason is not sent again, unless the new reason is one of these three.
- After a hint was cleared, the same hint is sent again after 2 hours at the earliest; these three reasons are always sent.

## Visibility (BHV-74)

Sensor `window_hint`, see [04-interface.md](04-interface.md#entities).

## Persistence

The last notification (`window_notice`: hint, reason, time, shown) is stored (store minor version 5), so a restart neither repeats it nor leaves an outdated one on the phone: a shown hint goes on after the startup grace if it still applies, otherwise it is cleared. Waiting times and the time a window was opened start anew.
