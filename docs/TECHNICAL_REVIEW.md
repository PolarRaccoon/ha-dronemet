# Technical review and design decisions

## Interpreted product goal

DroneMet is a conservative pre-flight environmental dashboard. Green means
all configured **required environmental conditions** are known and inside the
user's limits. Caution or bad deliberately opens a manual risk evaluation; it
does not attempt to make the pilot's final decision. Local observations should
win, cloud data should fill gaps, and contextual signals such as Kp or another
receiver's satellite count should remain visible without vetoing a flight by
default.

## Prototype findings

| Severity | Finding | Consequence | Beta resolution |
|---|---|---|---|
| Critical | “Safe to fly” naming conflicted with the safety binary-sensor convention and the code comments | A person or automation could interpret `on` in the wrong direction | Replaced with an enum verdict and a `problem` binary sensor: `on` means caution/bad |
| Critical | Overall “safe” implied checks that were not implemented | Green could be mistaken for legal or complete clearance | Renamed to Flight conditions; airspace/legal/aircraft exclusions are prominent |
| High | Satellite count was derived from Kp rather than measured | Plausible-looking but fictitious GNSS coverage | Removed; satellite support now requires a real numeric HA entity |
| High | Only precipitation probability was scored | Rain could be present while probability looked acceptable | Added current precipitation state/amount; any reported current precipitation is bad |
| High | Daylight used `sun.sun` for HA home and next-event logic could select tomorrow after sunset | Wrong location and a post-sunset false green were possible | Solar elevation is calculated for configured coordinates every minute |
| High | Missing data handling and terminology were inconsistent | Unknown data could be hard to distinguish from a clear result | Required unknown input makes both verdict entities unavailable |
| Medium | Visibility was inferred from cloud/fog heuristics | It could report false precision | Visibility is accepted only from a provider or explicit sensor |
| Medium | Satellite and Kp were both hard vetoes | Contextual GNSS indicators dominated direct hazards | Kp and real satellite count are advisory unless explicitly required |
| Medium | The only drone profile was hard-coded | Unsafe or unusable for other aircraft | Added a Mini 4 Pro preset, editable thresholds, and a custom profile |
| Medium | A new HTTP session was created and sources were fetched sequentially | Extra connections and slow updates | Uses HA's shared session and concurrent independent requests |
| Medium | No per-field provenance | Manual investigation could not tell local from provider data | Raw and scored sensors expose source and source timestamp |
| Release blocker | No HACS layout, translations, license, tests, or release docs | Not suitable for a public repository | Added complete repository structure and beta documentation |

## Decision model

Conditions use four internal states:

- `good`: known and inside the conservative recommended range;
- `caution`: known, outside the recommendation but inside the hard range;
- `bad`: known and outside the hard range, or current precipitation is present;
- `unknown`: no usable input.

The overall result is the worst required state in this order: bad, caution,
unknown, good. This preserves the dashboard's “tap and evaluate” workflow while
ensuring incomplete data is never displayed as green.

Kp remains visible because geomagnetic storms are useful context, but the
default boundaries now follow storm-scale meaning rather than treating ordinary
Kp 3–4 activity as unsafe. It is not a local GNSS measurement.

Cloud percentage and cloud height are intentionally separate. Total and
low-level cloud cover remain context. Only a supplied cloud-base value is
scored: at or below the planned ceiling is bad, inside the configured buffer is
caution, and above it is good. The condition is advisory by default because
most general weather models do not provide a dependable cloud base.

## Local-first merge

The merge is performed per field, not per provider. A direct local sensor wins
over a configured weather entity, which wins over the selected provider.
Unavailable or malformed local states are skipped, allowing the next source to
fill the field. State changes on configured local entities trigger immediate
re-evaluation; cloud calls remain on a 15-minute coordinator interval.

Source timestamps are exposed for review. Home Assistant integrations do not
all update an unchanged sensor state at a fixed cadence, so DroneMet does not
apply a universal local-sensor age cutoff. Sensor availability and freshness
remain important items for beta testing.

## Twilight model

The model has two stages:

1. Astral calculates current solar elevation for the launch coordinates. This
   naturally incorporates latitude, date, season, and time.
2. A continuous clear-sky lux approximation is attenuated by cloud cover.

A selected outdoor illuminance sensor overrides the estimate. The estimate is
fit for coarse daylight/twilight classification, not photometry; local terrain,
fog, buildings, snow, and layered clouds are outside its inputs.

## Performance characteristics

- Weather and Kp fetch concurrently.
- MET Norway and Open-Meteo fallback fetch concurrently when MET is selected.
- DMI HARMONIE and general Open-Meteo fallback fetch concurrently when DMI is
  selected.
- Home Assistant owns the reusable HTTP session and connection pool.
- Provider data refreshes every 15 minutes.
- Local state changes re-score without a provider request.
- Solar elevation and derived light refresh every minute.
- Pure scoring and twilight code is isolated and covered by boundary tests.

## Remaining limitations and sensible next work

1. **Airspace/NOTAM:** add only after choosing authoritative services for the
   target jurisdictions, with source age, geometry, altitude, and failure mode
   exposed. Keep legal status separate from environmental conditions.
2. **Forecast horizon:** the beta answers “conditions now.” A future forecast
   entity could expose the next good window without weakening current-state
   semantics.
3. **Wind at route altitude:** provider levels are contextual; terrain and urban
   effects require local or specialized data.
4. **Cloud-base coverage:** DMI HARMONIE or a local entity can provide cloud
   base, but model availability is regional and the estimate is not a route-wide
   ceiling observation. Do not derive cloud base from a simplistic
   temperature/dew-point formula.
5. **Lightning:** Kp is not a thunderstorm indicator. A dedicated lightning or
   convective-weather input would be a more relevant future hazard.
6. **Aircraft telemetry:** battery health, firmware warnings, compass status,
   Remote ID, and the aircraft's own satellite solution are not available here.
7. **Additional presets:** every manufacturer preset should cite the exact
   manual/version and separate official limits from conservative defaults.
8. **More translations and tests:** add languages requested by users and full
   Home Assistant config-flow/coordinator tests before aiming for a higher
   integration quality tier.
