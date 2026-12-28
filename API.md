# HealthSave API Contract

> This file is the **frozen v1 ingest contract** (the byte-stable surface the iOS app depends on). For a payload-level reference to **every** endpoint — v1 *and* v2 read/insights/identity, with request/response examples, auth, and who-calls-what — see [`API_REFERENCE.md`](API_REFERENCE.md).

HealthSave expects the server URL to be the base URL only, for example
`https://health.example.com`. The app appends the paths below.

If `API_KEY` is set on the server, protected endpoints require:

```http
x-api-key: your-api-key
```

## Health Checks

### `GET /health`

Returns a minimal process health response.

```json
{
  "status": "ok"
}
```

### `GET /api/health`

Returns the same app-friendly health response.

```json
{
  "status": "ok"
}
```

### `GET /ready`

Checks that the API can reach the database.

```json
{
  "status": "ok",
  "database": "ok"
}
```

## Batch Ingest

### `POST /api/apple/batch`

Receives one HealthKit metric batch.

```json
{
  "metric": "heart_rate",
  "batch_index": 0,
  "total_batches": 1,
  "samples": [
    {
      "date": "2026-04-10T12:00:00Z",
      "qty": 72,
      "unit": "count/min",
      "source": "Apple Watch"
    }
  ]
}
```

Success response:

```json
{
  "status": "processed",
  "metric": "heart_rate",
  "batch": 0,
  "total_batches": 1,
  "records": 1
}
```

The server records the original batch in `raw_ingestion_log` before processing
and marks the raw log row as processed after the batch commit succeeds. This
keeps a replay/debug trail without changing the HealthSave response shape.

Empty batch response:

```json
{
  "status": "empty",
  "metric": "heart_rate",
  "batch": 0,
  "records": 0
}
```

### Dedicated Metrics

These metrics are stored in first-class tables:

| Metric | Table | Notes |
|--------|-------|-------|
| `heart_rate` | `heart_rate` | Beats per minute |
| `heart_rate_variability` | `hrv` | Stored as SDNN milliseconds |
| `blood_oxygen` | `blood_oxygen` | Accepts `97` or `0.97` |
| `oxygen_saturation` | `blood_oxygen` | Alias used by HealthSave |
| `body_temperature` | `body_temperature` | Celsius |
| `wrist_temperature` | `body_temperature` | Alias used by HealthSave |
| `sleep_analysis` | `sleep_sessions` | Aggregates sleep stage samples into sessions |
| `workouts` | `workouts` | Stores workout summaries |
| `activity_summaries` | `daily_activity` | Stores day-level activity summary payloads |

### Daily Activity Quantity Metrics

HealthSave can send these day-level totals as ordinary quantity batches.
The server maps them into `daily_activity` so Grafana dashboards populate
without requiring a separate `activity_summaries` payload. A total is stored
under its `localDate`. A total that names no `localDate` is stored under the UTC
date of its `date`, as before 1.9.5.

| Metric | `daily_activity` column |
|--------|--------------------------|
| `step_count` | `steps` |
| `distance_walking_running` | `distance_m` |
| `flights_climbed` | `floors_climbed` |
| `active_energy_burned` | `active_calories` |
| `basal_energy_burned` | `total_calories` |
| `apple_exercise_time` | `active_minutes` |

`apple_stand_time` stays in `quantity_samples` because HealthKit sends it in
minutes, while `daily_activity.stand_hours` is populated from
`activity_summaries.appleStandHours`. `distance_cycling` and
`distance_wheelchair` also stay in `quantity_samples`; the reference schema has
only one `daily_activity.distance_m` column, so mapping multiple sport-specific
distance totals into it would make the stored value depend on batch order.

### Blood Pressure Correlation

When the iOS app sends `"metric": "blood_pressure"`, individual samples may
carry an inner `"metric"` field with the sub-type:

- `blood_pressure_systolic`
- `blood_pressure_diastolic`

The server preserves the inner metric name when storing to `quantity_samples`.

### Device / Source Identity

Each sample's `source`, `source_id`, `sourceName`, `device`, `deviceName`, or
`device_id` field is used as the device identity when present. If no source-like
field is present, the server falls back to `HealthSave`. This prevents samples
from different devices at the same timestamp from overwriting each other.

### ECG

`ecg` batches are accepted for compatibility. HealthSave ECG samples can
include `start`, `end`, `classification`, `numberOfVoltageMeasurements`,
`samplingFrequency`, and `averageHeartRate`. ECG records are not persisted by
this small-footprint server because the current schema has no ECG table.

### Sleep Samples

A night is sent as `"metric": "sleep_analysis"` with one sample per sleep stage.
The stage name goes in `value`; there is no `qty` and no `unit`.

```json
{
  "metric": "sleep_analysis",
  "batch_index": 0,
  "total_batches": 1,
  "samples": [
    {
      "startDate": "2026-04-09T22:30:00Z",
      "endDate": "2026-04-10T01:00:00Z",
      "value": "Core",
      "source": "Apple Watch"
    },
    {
      "startDate": "2026-04-10T01:00:00Z",
      "endDate": "2026-04-10T02:15:00Z",
      "value": "Deep",
      "source": "Apple Watch"
    }
  ]
}
```

| `value` | Counted as |
|---------|------------|
| `Deep` | deep sleep |
| `REM` | REM sleep |
| `Core`, `Light`, `Asleep`, `Asleep Unspecified` | light sleep |
| `Awake` | awake, not part of the time asleep |
| `In Bed`, `Unknown` | kept as a stage, in no total |

- Upper and lower case do not matter. Use these names, not Apple's constants
  (`HKCategoryValueSleepAnalysisAsleepDeep`): those are stored as stages but do
  not make a session.
- `startDate` and `endDate` are both needed, and the end must be later than the
  start. Send a time zone (`Z` or an offset).
- Send a whole night in one batch. Sessions are built inside one batch, and a
  gap of more than four hours between two samples starts a new session.
- `records` in the reply counts sessions, not samples: the night above answers 1.
- On `POST /api/v2/apple/batch` each sample also needs its own `uuid`.

### Workout Payload Details

Workout samples can include these fields:

```json
{
  "name": "Running",
  "start": "2026-04-10T07:00:00Z",
  "end": "2026-04-10T07:45:00Z",
  "duration": 2700,
  "source": "Apple Watch",
  "activeEnergy": 420,
  "distance": 6500,
  "elevationGain": 84.5,
  "avgHeartRate": 145,
  "maxHeartRate": 178,
  "heartRateData": [
    {"date": "2026-04-10T07:01:00Z", "qty": 132}
  ],
  "route": [
    {
      "latitude": 41.01,
      "longitude": 28.97,
      "altitude": 42.0,
      "speed": 2.8,
      "timestamp": "2026-04-10T07:01:00Z"
    }
  ]
}
```

The reference server stores the workout summary fields in `workouts`.
`heartRateData` and `route` are accepted as part of the client payload but are
not persisted by this small-footprint server.

`elevationGain` is the workout's total ascent in metres (HealthSave iOS 1.9.4+,
from the workout's own elevation-ascended metadata). It is sent only when the
device recorded one, a recorded flat workout as `0`, and it lands in
`workouts.elevation_gain_m` (1.5.0+). A workout re-sent without it keeps the
value already stored. A value that is not a finite number >= 0 (negative, NaN
or infinite, `true` or `false`, or a string that does not parse as a number) is
dropped: the workout is stored without it, and a value already stored for that
workout is kept. A number sent as a string, such as `"84.5"`, is read as that
number. Servers before 1.5.0 accept the key and ignore it.

### Full HealthKit Metric Catalog

The server accepts any metric name. Below is the complete catalog of metrics
that HealthSave can send. Quantity-like metrics not listed above as dedicated
or daily activity types are stored in `quantity_samples` when each sample has
`date` and `qty` fields.

**Heart & Cardiovascular:**
`heart_rate`, `resting_heart_rate`, `walking_heart_rate_average`,
`heart_rate_variability`, `heart_rate_recovery`,
`atrial_fibrillation_burden`, `vo2_max`, `oxygen_saturation`,
`respiratory_rate`, `peripheral_perfusion_index`

**Blood Pressure & Metabolic:**
`blood_pressure`, `blood_pressure_systolic`, `blood_pressure_diastolic`,
`blood_glucose`, `insulin_delivery`, `blood_alcohol_content`,
`number_of_alcoholic_beverages`

**Activity & Movement:**
`step_count`, `distance_walking_running`, `distance_cycling`,
`distance_swimming`, `distance_wheelchair`,
`distance_downhill_snow_sports`, `distance_cross_country_skiing`,
`distance_paddle_sports`, `distance_rowing`, `distance_skating_sports`,
`flights_climbed`, `swimming_stroke_count`, `push_count`, `nike_fuel`,
`apple_exercise_time`, `apple_stand_time`, `apple_move_time`,
`active_energy_burned`, `basal_energy_burned`, `number_of_times_fallen`

**Walking & Running Dynamics:**
`walking_speed`, `walking_step_length`, `walking_asymmetry`,
`walking_double_support`, `stair_ascent_speed`, `stair_descent_speed`,
`apple_walking_steadiness`, `six_minute_walk_test_distance`,
`running_power`, `running_speed`, `running_stride_length`,
`running_vertical_oscillation`, `running_ground_contact_time`

**Cycling (iOS 17+):**
`cycling_speed`, `cycling_power`, `cycling_cadence`,
`cycling_functional_threshold_power`

**Sport-Specific Speeds (iOS 18+):**
`cross_country_skiing_speed`, `paddle_sports_speed`, `rowing_speed`

**Effort & Exertion:**
`physical_effort`, `workout_effort_score`, `estimated_workout_effort_score`

**Body & Vitals:**
`body_temperature`, `wrist_temperature`, `basal_body_temperature`,
`body_mass`, `body_fat_percentage`, `bmi`, `lean_body_mass`, `height`,
`waist_circumference`, `electrodermal_activity`

**Respiratory:**
`forced_expiratory_volume_1`, `forced_vital_capacity`,
`peak_expiratory_flow_rate`, `inhaler_usage`

**Sleep:**
`sleep_analysis`, `sleeping_breathing_disturbances`

**Environment & Audio:**
`environmental_audio_exposure`, `headphone_audio_exposure`,
`environmental_sound_reduction`, `uv_exposure`, `time_in_daylight`

**Water & Diving:**
`underwater_depth`, `water_temperature`

**Nutrition (38 types):**
`dietary_energy_consumed`, `dietary_protein`, `dietary_fat_total`,
`dietary_fat_saturated`, `dietary_fat_monounsaturated`,
`dietary_fat_polyunsaturated`, `dietary_carbohydrates`, `dietary_sugar`,
`dietary_fiber`, `dietary_cholesterol`, `dietary_sodium`,
`dietary_potassium`, `dietary_calcium`, `dietary_iron`,
`dietary_magnesium`, `dietary_phosphorus`, `dietary_zinc`,
`dietary_manganese`, `dietary_copper`, `dietary_selenium`,
`dietary_chromium`, `dietary_molybdenum`, `dietary_chloride`,
`dietary_biotin`, `dietary_vitamin_a`, `dietary_vitamin_b6`,
`dietary_vitamin_b12`, `dietary_vitamin_c`, `dietary_vitamin_d`,
`dietary_vitamin_e`, `dietary_vitamin_k`, `dietary_folate`,
`dietary_niacin`, `dietary_pantothenic_acid`, `dietary_riboflavin`,
`dietary_thiamin`, `dietary_iodine`, `dietary_water`, `dietary_caffeine`

**Structured Types:**
`workouts`, `activity_summaries`, `ecg`

**Category Events:**
`high_heart_rate_event`, `low_heart_rate_event`,
`irregular_heart_rhythm_event`, `low_cardio_fitness_event`,
`mindful_session`, `handwashing_event`, `toothbrushing_event`,
`environmental_audio_exposure_event`, `headphone_audio_exposure_event`,
`apple_walking_steadiness_event`

**Reproductive Health:**
`menstrual_flow`, `intermenstrual_bleeding`, `ovulation_test_result`,
`cervical_mucus_quality`, `sexual_activity`, `contraceptive`,
`pregnancy`, `pregnancy_test_result`, `lactation`,
`progesterone_test_result`, `infrequent_menstrual_cycles`,
`irregular_menstrual_cycles`, `persistent_intermenstrual_bleeding`,
`prolonged_menstrual_periods`

**Symptoms:**
`abdominal_cramps`, `acne`, `appetite_changes`,
`generalized_body_ache`, `bloating`, `breast_pain`,
`chest_tightness_or_pain`, `chills`, `constipation`, `coughing`,
`diarrhea`, `dizziness`, `fainting`, `fatigue`, `fever`, `headache`,
`heartburn`, `hot_flashes`, `lower_back_pain`, `loss_of_smell`,
`loss_of_taste`, `mood_changes`, `nausea`, `pelvic_pain`,
`rapid_pounding_or_fluttering_heartbeat`, `runny_nose`,
`shortness_of_breath`, `sinus_congestion`, `skipped_heartbeat`,
`sleep_changes`, `sore_throat`, `vomiting`, `wheezing`,
`bladder_incontinence`, `dry_skin`, `hair_loss`, `vaginal_dryness`,
`memory_lapse`, `night_sweats`

**iOS 18+ Category Events:**
`bleeding_after_pregnancy`, `bleeding_during_pregnancy`, `sleep_apnea_event`

### Category Event Sample Format

Category events use the same batch structure as quantity metrics. The iOS app
sends `date`, `qty`, `source`, and, when available, `endDate` plus `rawValue`.
For duration-based events, `qty` is the duration in seconds and `rawValue`
keeps the raw HealthKit category value. For instant events without a duration,
`qty` is the raw HealthKit category value.

```json
{
  "metric": "mindful_session",
  "batch_index": 0,
  "total_batches": 1,
  "samples": [
    {
      "date": "2024-03-15T08:00:00Z",
      "endDate": "2024-03-15T08:15:00Z",
      "qty": 900,
      "rawValue": 0,
      "source": "Apple Watch"
    }
  ]
}
```

**Symptom category values:** `0` = not present, `1` = mild, `2` = moderate,
`3` = severe, `4` = unspecified.

**Menstrual flow values:** `1` = unspecified, `2` = light, `3` = medium,
`4` = heavy, `5` = none.

**Heart event values:** `0` = the event occurred (no severity scale).

All other metric names are accepted and stored in `quantity_samples` with:

```json
{
  "time": "sample date",
  "metric_name": "metric",
  "value": "qty",
  "unit": "unit",
  "source_id": "source"
}
```

## Sync Status

### `GET /api/apple/status`

Returns a flat JSON object. This shape is important: the HealthSave iOS app
reads each top-level value as a metric status object.

Correct response shape:

```json
{
  "heart_rate": {
    "count": 123,
    "oldest": "2026-04-01 08:00:00+00:00",
    "newest": "2026-04-10 12:00:00+00:00"
  },
  "hrv": {
    "count": 45,
    "oldest": "2026-04-01 08:00:00+00:00",
    "newest": "2026-04-10 12:00:00+00:00"
  },
  "blood_oxygen": {
    "count": 12,
    "oldest": "2026-04-02 09:00:00+00:00",
    "newest": "2026-04-09 21:00:00+00:00"
  },
  "daily_activity": {
    "count": 10,
    "oldest": "2026-04-01",
    "newest": "2026-04-10"
  },
  "sleep_sessions": {
    "count": 8,
    "oldest": "2026-04-02 23:10:00+00:00",
    "newest": "2026-04-10 06:45:00+00:00"
  },
  "workouts": {
    "count": 3,
    "oldest": "2026-04-03 17:30:00+00:00",
    "newest": "2026-04-08 18:15:00+00:00"
  },
  "quantity_samples": {
    "count": 900,
    "oldest": "2026-04-01 00:00:00+00:00",
    "newest": "2026-04-10 12:00:00+00:00"
  }
}
```

Do not wrap this endpoint as `{"status":"ok","counts":{...}}`; that shape is
not compatible with the current iOS status UI.

### `GET /api/apple/coverage`

The newest sample the server holds per metric. The iOS app reads it after a sync
to clear a Recovery-lane row for a **day total** once the server has that day (it
never uses it for individual samples: a newer sample proves nothing about an
older one that is missing). Optional: without it, rows clear only when the upload
that raised them lands, or by Backfill Past Data.

The app decodes only `metrics`, keyed by HealthSave wire metric, with ISO 8601
UTC timestamps (milliseconds, `Z`); `null` or an absent key means "no data", and
the app keeps its row:

```json
{
  "metrics": {
    "heart_rate_variability": "2026-09-14T12:08:00.503Z",
    "step_count": "2026-09-13T22:00:00.000Z",
    "activity_summaries": "2026-09-14T00:00:00.000Z"
  }
}
```

A day total's timestamp is the start of its local day, as sent in the day-total
sample's `startDate`. Data Hub also returns flat per-table keys (`heart_rate`,
`hrv`, `daily_activity`, ...) next to `metrics`, mirroring `/api/apple/status`;
the app ignores them. Before 2026-09-15 Data Hub returned only those flat keys, so
the app read every answer as unreachable and never cleared a row from it. The
shape is pinned in the shared response corpus (`coverage.json`).

## Sync Receipts and Setup Diagnostics

These v2 operator endpoints are additive. They do not change the released v1
HealthSave ingest/status contract, but they make setup and end-to-end proof much
clearer.

## Compatibility tiers

HealthSave-compatible servers do **not** need to be Data Hub. The stable minimum
contract is split into a small core app/setup surface, recommended retry-safe
behavior, and optional Data Hub proof endpoints.

**Core app/setup contract**

1. `GET /api/health` returns a successful `2xx` liveness response. iOS 1.5+
   also accepts `GET /health` as a fallback — see "iOS liveness probe
   behavior" below.
2. `GET /api/apple/status` returns flat metric status objects.
3. `POST /api/apple/batch` accepts HealthSave metric batches and returns a
   successful `2xx` response for uploads it accepts.

**Recommended retry-safe behavior**

Servers should make `POST /api/apple/batch` idempotent by batch ID, run ID, or a
deterministic record key so retries and backfills do not double-count records.
This is strongly recommended for production destinations, but it is separate
from the minimal setup probe contract.

**Optional Data Hub extensions**

Data Hub also implements `GET /api/v2/sync/runs/latest` and
`GET /api/v2/sync/coverage` for richer receipt and coverage diagnostics.
HealthSave uses those only when present, so third-party servers can start with
the core contract and add receipt proof later. The iOS app reads run-specific
receipts via `GET /api/v2/sync/runs/{sync_run_id}` to light up its
"delivery receipt" confidence tier, and (1.8.0+) closes every completed run
with `PUT /api/v2/sync/runs/{sync_run_id}/summary`; a v1-only server still
syncs cleanly and simply doesn't unlock that tier. A 404/405 on any
`/api/v2/sync/*` route is treated as "not supported", never as a failure.

**Known caveat for iOS ≤ 1.7.2.** Those builds' confirm stage leaned on the
receipt routes more than this section promised: against a server that served
the batch endpoint plus status and coverage but not `runs/latest` /
`runs/{id}`, a run where every metric had nothing new to send ended as
"needs retry" and cleared the moment the receipt routes answered. 1.8.0
fixes the client (a run whose every metric settled with nothing to send is
complete by construction). If you support 1.7.x users on a receipt-less
server, expect that label on no-op runs; the data was never at risk.

### iOS liveness probe behavior (1.5+)

HealthSave 1.5 broadened the liveness probe so third-party servers don't fail
on plausible variations the v1 contract never pinned. Third-party
implementers should know the tolerances:

- **Endpoint discovery.** iOS calls `GET /api/health` first. If the response
  is `404`, iOS retries once at `GET /health`. Implement either one (or both);
  Data Hub exposes both.
- **Status-value accept-list.** The response `status` field is matched
  case-insensitively with surrounding whitespace trimmed against
  `{ "ok", "healthy", "alive", "ready", "up" }`. The reference Data Hub
  returns `"ok"`; other values in the set are accepted. Anything else
  (`"broken"`, `"error"`, `"down"`, `"starting"`, …) is rejected as
  not-HealthSave.
- **Authentication.** The configured `x-api-key` header is forwarded on the
  liveness request when the user has set one. Servers that protect
  `/api/health` (defense in depth) are welcome.
- **Auth classification.** `401` or `403` on the liveness path is classified
  as `authFailed` (the user sees "check your API key" copy), not
  `notHealthsave`. This means a key-rotation issue surfaces with actionable
  copy instead of pointing the user at the wrong problem.
- **Timeout.** 10 seconds on the liveness request.

These behaviors are pinned by `BackendCompatibilityTests` in the iOS repo;
see `ios_app/Sources/HealthSync/BackendCompatibility.swift` for the source of
truth.

### `GET /api/v2/setup/diagnostics`

Unauthenticated, no health data. Use this to confirm that a base URL points at
Data Hub API rather than Grafana or Homepage.

Example response:

```json
{
  "service": "health-data-hub",
  "kind": "HealthSave Data Hub API",
  "status": "ok",
  "auth_required": true,
  "health_endpoint": "/api/health",
  "status_endpoint": "/api/apple/status",
  "ingest_endpoint": "/api/apple/batch",
  "latest_sync_endpoint": "/api/v2/sync/runs/latest",
  "coverage_endpoint": "/api/v2/sync/coverage",
  "packed_readings": true,
  "grafana_required": false,
  "wrong_port_hint": "If you see Grafana auth JSON or Homepage HTML 404, the app is pointed at the wrong port. Use the Data Hub API base URL, not Grafana/Homepage."
}
```

`packed_readings` is `false` when the storage backend keeps no upload log.

### HealthSave sync receipt headers

The released iOS app already sends these optional headers on batch sync:

- `Idempotency-Key`
- `X-HealthSave-Sync-Run-ID`
- `X-HealthSave-Batch-ID`
- `X-HealthSave-Payload-Hash`
- `X-HealthSave-Metric`
- `X-HealthSave-Batch-Index`
- `X-HealthSave-Total-Batches`
- `X-HealthSave-Sync-Mode`
- `X-HealthSave-Anchor-Present`
- `X-HealthSave-Lower-Bound-Reason`
- `X-HealthSave-Full-Export`
- `X-HealthSave-Query-Lower-Bound`
- `X-HealthSave-Sample-Min-Time`
- `X-HealthSave-Sample-Max-Time`

Data Hub records them in `healthsave_sync_receipts` so operators can prove that a
sync reached the API, see which batches were processed, and separate delivery
receipt time from sample-window freshness and Grafana dashboard visibility.

`X-HealthSave-Payload-Hash` is the SHA-256 of the exact body bytes you send, as
`sha256:` followed by 64 lowercase hex digits. Without the `sha256:` prefix, or
when the body was changed after hashing, the server answers `409 Conflict` with
`"error_code": "payload_hash_body_mismatch"` and stores nothing. Leave the header
out if you do not need it.

```bash
curl -X POST "$API_URL/api/apple/batch" \
  -H "x-api-key: $API_KEY" -H "Content-Type: application/json" \
  -H "X-HealthSave-Payload-Hash: sha256:$(sha256sum < batch.json | cut -d ' ' -f 1)" \
  --data-binary @batch.json
```

If the same `Idempotency-Key` is reused with a different payload hash, Data Hub
returns `409 Conflict` and does not ingest the replacement payload.

### `GET /api/v2/sync/runs/latest`

Protected by `x-api-key` when `API_KEY` is set. Returns the latest observed
HealthSave sync run with batch counts, accepted / rejected / in-batch-deduped
record counts, and metric names.

"Observed" means the server either received batches for the run (delivery
receipts) **or** the client closed it with a run summary (below). Before the
summary route existed, a run that checked every metric and found nothing new
left no trace, so this endpoint kept answering with the *previous* run for as
long as that stayed true — an app syncing every 10 minutes looked, from the
Observatory, like it had stopped hours ago. Now the newest evidence of either
kind wins (judged by server-stamped time; client clocks never participate),
and the response says which it was:

| Key | Values | Meaning |
|---|---|---|
| `evidence` | `delivery_receipts` · `run_summary` · `delivery_receipts+run_summary` | What the server actually saw for this run |
| `run_summary` | object or `null` | The client's closing summary when one was PUT (see below) |

A zero-delivery run reports every receipt-derived count as `0` (not `null`):
nothing was delivered, so there is nothing to be unsure about. `metrics` is
empty; the metrics the client *checked* are in `run_summary.metrics_checked`.

### `GET /api/v2/sync/runs/{sync_run_id}`

Protected by `x-api-key` when `API_KEY` is set. Returns the delivery receipt
summary for one HealthSave sync run. This endpoint proves Data Hub saw the
batches HealthSave sent; it is not a full sample-by-sample manifest verifier.

Example response:

```json
{
  "status": "ok",
  "sync_run_id": "run_01HY...",
  "receipt_id": "run_01HY...",
  "verification_level": "delivery_receipt",
  "records_received": 512,
  "records_accepted": 488,
  "records_inserted_new": null,
  "records_deduped_existing": null,
  "storage_result_level": "accepted_only",
  "records_skipped": 0,
  "records_rejected": 0,
  "records_deduped_in_batch": 24,
  "sample_window": {
    "min_sample_time": "2026-05-24T07:10:00Z",
    "max_sample_time": "2026-05-24T07:13:00Z"
  },
  "latest_sample_time": "2026-05-24T07:13:00Z",
  "batches_seen": 2,
  "batches_processed": 2,
  "batches_failed": 0,
  "metrics": ["heart_rate", "step_count"],
  "oldest_received_at": "2026-05-24T07:12:00Z",
  "newest_receipt_at": "2026-05-24T07:13:22Z"
}
```

**Honest accounting (1.5+).** `records_rejected` (and the persisted
`records_skipped`) count ONLY true validation failures — samples missing a
parseable time/value/date. They never include aggregation rollup (sleep stage
samples folded into sessions are preserved in `sleep_stages`) nor
`records_deduped_in_batch` (legitimate HealthKit full-export overlap collapsed
on the conflict key). A healthy full-history sync therefore reports
`records_rejected: 0`, not a large number derived from
`records_received - records_accepted`. In the example above, 512 received
samples yielded 488 unique rows with 24 in-batch duplicates collapsed and 0
genuine rejections.

### `PUT /api/v2/sync/runs/{sync_run_id}/summary`

Protected by `x-api-key` when `API_KEY` is set. **Optional**, like every
`/api/v2/sync/*` route — a client treats 404/405 as "not supported" and carries
on. iOS 1.8.0+ sends exactly one per completed run, after its last batch (or
after finding nothing to send), and treats the call as best-effort: a failure
here never fails the sync.

The body carries counts and metric **names** only — never a health value.
Idempotent on `sync_run_id` (the client may retry; `received_at` is preserved,
`updated_at` moves). Deterministic validation failures are `422`, never `500`.

```json
{
  "schema_version": 1,
  "outcome": "completed",
  "delivery": "none",
  "records_sent": 0,
  "metrics_checked": ["heart_rate", "sleep_analysis", "step_count"],
  "metrics_with_changes": [],
  "trigger": "observer",
  "intent": "latest_changes",
  "client_platform": "ios",
  "client_app_version": "1.8.0",
  "started_at": "2026-01-01T06:20:00.000Z",
  "completed_at": "2026-01-01T06:20:04.000Z"
}
```

| Field | Values | Notes |
|---|---|---|
| `schema_version` | `1` | Required literal |
| `outcome` | `completed` · `failed` | iOS sends `completed`; `failed` is reserved for a client that closes failed runs |
| `delivery` | `none` · `foreground` · `background_queued` | `none` ⇒ nothing was sent; `background_queued` ⇒ batches may still land after this PUT and are merged in as their receipts arrive |
| `records_sent` | int ≥ 0 | |
| `metrics_checked` | string[] | Every metric the run planned to read (names only) |
| `metrics_with_changes` | string[] | Subset that produced at least one batch |
| `trigger` | string, optional | `foreground` · `appRefresh` · `processing` · `observer` · `system` |
| `intent` | `latest_changes` · `backfill` · `date_range`, optional | |
| `error_class`, `client_platform`, `client_app_version` | string, optional | |
| `started_at`, `completed_at` | ISO-8601, optional | Client clocks; stored as such. The server stamps its own `received_at` |

Response:

```json
{ "status": "ok", "sync_run_id": "corpus-run-002", "recorded": true,
  "received_at": "2026-01-01T06:20:05+00:00", "updated_at": "2026-01-01T06:20:05+00:00" }
```

Effect on the read routes: `runs/latest` may now answer with this run (see
above), and `runs/{sync_run_id}` for a run with no receipts answers
`status: "ok"` with `verification_level: "run_summary"` and an all-zero
`summary` instead of the `status: "empty"` sentinel — the empty sentinel keeps
meaning "nothing known about this run", which a closed run is not.

### `GET /api/v2/sync/coverage`

Protected by `x-api-key` when `API_KEY` is set. Returns metric-level receipt
coverage and destination sample coverage. `newest_receipt_at` proves delivery
time; `latest_destination_sample_time` proves the newest sample currently stored
for that metric. They are intentionally separate because a recent receipt can
contain old samples.

The Timescale writer splits accepted rows into inserted-new vs deduped-existing
(`storage_result_level: inserted_vs_existing`) and reports true
`records_rejected` plus `records_deduped_in_batch` counts. Backends that cannot
distinguish inserted-vs-existing leave those fields nullable and report
`storage_result_level: accepted_only`.

## Insights

These endpoints are server-side analysis surfaces. They do not change the
HealthSave iOS ingestion/status contract.

### `GET /api/insights/anomalies`

Returns recent anomaly findings. Optional query parameters:

- `since`: ISO-8601 lower bound on finding creation time
- `severity`: comma-separated list of `info`, `watch`, `alert`

### `GET /api/insights/trends`

Returns persisted HR / HRV trend findings from the statistical engine.
Optional query parameters:

- `period`: day window such as `30d` or `90d`

Example response:

```json
{
  "trends": [
    {
      "metric": "hrv",
      "slope": -0.9,
      "direction": "down",
      "period_days": 30,
      "p_value": 0.02,
      "confidence": "medium"
    }
  ],
  "count": 1
}
```

## v2 read API (evolving)

> **Status: evolving — not a frozen contract.** Unlike the v1 ingest surface
> above (byte-locked for the HealthSave iOS app), the `/api/v2/*` read plane is
> under active development; request/response shapes may change between releases.
> Treat it as pre-stable. **Auth:** routes marked `key` require the `X-API-Key`
> header when `API_KEY` is set; routes marked `open` are intentionally
> unauthenticated; the Whoop webhook authenticates via its HMAC signature, not
> `X-API-Key`.

**Participant keys (migration 029):** `X-API-Key` may also be a participant key minted by
`healthsave participants add`. An `ingest` key reaches only the phone surface (`/api/apple/batch`,
`/api/apple/status`, `/api/apple/coverage`, `/api/v2/apple/batch`,
`/api/v2/ingest/health-auto-export`, `/api/v2/sync/runs/*`) and always
as its own owner; a `read` key reaches GETs on that surface and the owner-scoped reads below, as its
own owner; anything else is 403. The owner-scoped reads (`/metrics/{metric_id}/series`,
`/metrics/{metric_id}/daily`, `/series`,
`/export/metrics`, `/export`, `/sources`, `/devices`, `/streams`, `/streams/{stream_id}`, `/readiness`)
take an optional `owner=<uuid>`: the admin key may name any owner (default: the default owner); a
read key may name only its own. See [Participants](docs/operations/participants.md).

| Endpoint | Method | Auth | Purpose |
|----------|--------|------|---------|
| `/api/v2/meta` | GET | open | the installed release (`versions.observatory`) and the v2 version axes (api_contract / ontology / normalizer / fusion_policy) |
| `/api/v2/setup/diagnostics` | GET | open | self-describe the service so a misconfigured client (e.g. pointed at Grafana) detects it |
| `/api/v2/metrics` | GET | open | list available canonical metrics |
| `/api/v2/metrics/{metric_id}/series` | GET | key | time-series for one metric |
| `/api/v2/metrics/{metric_id}/daily` | GET | key | the whole range as one bucket per local day, source, device stream and scope (no row limit; the series route keeps the newest 5000 rows) |
| `/api/v2/series` | GET | key | batch time-series for many metrics (`ids=` comma list, max 24) |
| `/api/v2/health-age/time-zone` | GET | key | selected person's saved time zone for Health Age |
| `/api/v2/health-age` | POST | key | Health Age and an optional what-if estimate from the selected owner's Apple Health sync |
| `/api/v2/sources` | GET | key | Source integrations (Source/Device/Stream identity; optional `limit`/`offset`) |
| `/api/v2/devices` | GET | key | distinct device emitters (derived from streams; optional `limit`/`offset`) |
| `/api/v2/streams` | GET | key | source-device streams with stable UUIDs (HA keys on these; optional `limit`/`offset`) |
| `/api/v2/streams/{stream_id}` | GET | key | one source-device stream |
| `/api/v2/device-identity-links` | POST | key | operator-confirmed direct-vendor → relayed-stream identity link for session fusion |
| `/api/v2/device-identity-links/session-reconciliations` | POST | key | operator-triggered session fusion over confirmed device identity links (`limit=` max 1000; returns counts only) |
| `/api/v2/insights/latest` | GET | key | latest daily-briefing + weekly-summary narratives + last narrator run status per job (`runs`) |
| `/api/v2/insights/correlations` | GET | key | recent cross-metric correlation findings |
| `/api/v2/insights/findings` | GET | key | recent structured analysis findings |
| `/api/v2/insights/narratives` | GET | key | narrative history, newest first (`type=`, `limit=`) |
| `/api/v2/insights/trigger` | POST | key | run a briefing / trend / analysis job on demand |
| `/api/v2/sync/runs/latest` | GET | key | latest sync-run summary |
| `/api/v2/sync/runs/{sync_run_id}` | GET | key | per-run delivery-receipt summary |
| `/api/v2/sync/coverage` | GET | key | per-metric receipt-vs-destination freshness |
| `/api/v2/sync/anomalies` | GET | key | overlapping-sync-run + coverage anomalies |
| `/api/v2/changes` | GET | key | cheap change fingerprint with ETag/304 (the dashboard's live poll) |
| `/api/v2/receipts` | GET | key | intelligence audit trail + ingest freshness (the Local Vault's proof) |
| `/api/v2/experiments` | GET, POST | key | list / create self-experiments |
| `/api/v2/experiments/candidates` | GET | key | suggested experiments |
| `/api/v2/experiments/{experiment_id}` | GET | key | one experiment |
| `/api/v2/experiments/{experiment_id}/analyze` | POST | key | analyze an experiment's result |
| `/api/v2/experiments/{experiment_id}/abandon` | POST | key | abandon an experiment |
| `/api/v2/habit-tests` | GET, POST | key | list / start a fair test of one habit in your own words |
| `/api/v2/habit-tests/choices` | GET | key | results a habit test can measure |
| `/api/v2/habit-tests/{experiment_id}/stop` | POST | key | stop a habit test (it gives no answer) |
| `/api/v2/habit-tests/{experiment_id}/missed-days/{day}` | PUT, DELETE | key | mark a day as not managed / take the mark back |
| `/api/v2/agents/proposals` | GET | key | pending agent action proposals |
| `/api/v2/agents/proposals/{proposal_id}/decide` | POST | key | approve / reject a proposal |
| `/api/v2/readiness` | GET | key | readiness / recovery summary |
| `/api/v2/privacy` | GET | key | egress policy + audit (what derived data may leave the host) |
| `/api/v2/intelligence` | GET, PUT | key | narrator (LLM) settings: mode (off/local/cloud), primary provider+model, fallback chain — keys never returned |
| `/api/v2/intelligence/consent` | POST | key | grant / revoke the cloud-egress opt-in (separate from provider setup) |
| `/api/v2/intelligence/test-connection` | POST | key | SSRF-guarded provider probe (one token, no health data) |
| `/api/v2/intelligence/detect-local` | GET | key | probe known local Ollama endpoints (sidecar / host) for easy local-AI setup |
| `/api/v2/settings/analytical-time` | GET, PUT | key | person-local time zone and physiological-day boundary for reproducible calendar analyses |
| `/api/v2/messages` | GET, PUT | admin key | where this server's own messages go (kind and masked tail only), which of the three are on, when the next is due, the last one delivered, a failed one with the service's answer |
| `/api/v2/messages/destination` | DELETE | admin key | forget the destination; nothing is sent after that |
| `/api/v2/messages/test` | POST | admin key | send one test and pass the service's answer on (one in 10 seconds, `429` before that; `409` without a destination) |
| `/api/v2/messages/preview` | GET | admin key | the weekly note as it would go out today (`?include_numbers=`); needs no setup |
| `/api/v2/moments` | GET, POST | key | list / create personal-context moments (illness, travel, lifestyle events) |
| `/api/v2/moments/{moment_id}` | PUT, DELETE | key | update / delete one moment |
| `/api/v2/labs` | GET | key | blood test results per marker (LOINC), each with the lab's own reference range and its lab stream; the labs that sent them |
| `/api/v2/labs/{loinc}` | GET | key | one marker's results, oldest first (`422` for a malformed LOINC code, `404` when there are none) |
| `/api/v2/lab-imports` | GET, POST | admin key | list private documents; upload raw CSV/PDF bytes with `X-File-Name` for local extraction and review (5 MB, 12 pages) |
| `/api/v2/lab-imports/catalog` | GET | admin key | supported test codes, names and units |
| `/api/v2/lab-imports/{document_id}` | GET, DELETE | admin key | reopen a draft; delete an explicitly confirmed document and optionally its last-written results |
| `/api/v2/lab-imports/{document_id}/deletion` | GET | admin key | preview the document and count results still owned by this import |
| `/api/v2/lab-imports/{document_id}/commit` | POST | admin key | validate explicitly confirmed rows; atomically save observations and an immutable receipt/report |
| `/api/v2/lab-imports/{document_id}/original` | GET | admin key | original private attachment, with no-store and nosniff headers |
| `/api/v2/lab-imports/{document_id}/report` | GET | admin key | source-backed descriptive report; 409 until the draft is confirmed |
| `/api/v2/year/{year}` | GET | key | Year in Health: one calendar year read as coverage, in the person's analytical days (months covered, sources per month, each source's first/last observation, every run of days with no data per kind of data, headline numbers computed per source and never averaged across sources, limitation codes; `?owner=`; `422` for a year that has not started) |
| `/api/v2/export/metrics` | GET | key | list exportable metrics with counts + date ranges |
| `/api/v2/export` | GET | key | export one metric (or `all`) as JSON or CSV |
| `/api/v2/owners` | GET | admin key | people this Observatory holds data for: the default owner plus one entry per participant key (label, live scopes, last ingest); drives the web participant switcher |
| `/api/v2/sources/whoop/webhook` | POST | HMAC | Whoop push webhook; authenticity via `X-WHOOP-Signature` |

A participant read key can read its own daily buckets. If that person has
no saved time zone, the reply does not name the household's time zone.
The days still follow it, so someone with frequent readings can work out
the UTC offset from the day boundaries. In that case `time_zone` is null,
`start` and each bucket's `t` are calendar dates (`YYYY-MM-DD`), and
`first_at` and `last_at` are UTC instants.

A single or batch series of an activity metric that adds up over a day can
include `day_totals` beside `points`: for settled Android activity, and for
a person whose devices sent only parts of a day, such as single walks, and
no iPhone day total. It gives one answer per local date for the requested
person, metric and optional device stream. For example, a day
in a step series might look like this.

```json
{
  "day_totals": {
    "2026-12-25": {
      "value": 8000,
      "stream_id": "22222222-2222-2222-2222-222222222222",
      "source_id": "11111111-1111-1111-1111-111111111111",
      "aggregation_scope": "device_day_total"
    }
  },
  "phone_today": "2026-12-26"
}
```

The dates cover the full range from the first local midnight, even when
only the newest 5,000 samples fit in `points`. A 30-day request covers the
previous 30 calendar dates and today so far. Dates without data are absent.
`value` uses the metric's canonical unit. The other fields identify the
chosen source and what its total covers.

- On one Android phone the largest sum from a single app counts.
- An iPhone's `owner_all_source_day_total` already covers its apps and
  rings. Only a larger settled Android total can replace it.
- Without an iPhone total, the largest device total for that date counts.
  A device's daily snapshot replaces its individual readings. Devices are
  never added together.

`phone_today` is the current calendar date in the person's saved time zone,
or the server's if none was saved. It changes at midnight even when other
days start later. Leave this unfinished date out of full-day averages.
Observing when it changes can reveal the UTC offset.

When the points of the range hold an iPhone's own day totals and there are
no settled Android totals, both fields are absent from the series routes:
the day's number is already among the points. For activity metrics that add up over a day, Explore
requests `/daily?activity_totals=true`. This groups readings from local
midnight and returns `day_totals` and `phone_today`, even for an iPhone
alone. Each finished date with data counts once toward an average.
Without this option the device buckets keep their usual day boundary.

The raw `points` are unchanged and can include the same walk from more
than one app. For a breakdown by device, use `/daily`. A bucket with
`rollup: "phone_day_total"` has the settled total in `value` and the sum
of raw readings in `sum`.

## Compatibility Notes

- Timestamp values should be ISO 8601 strings. A trailing `Z` is accepted.
- Date-only daily activity values can use `YYYY-MM-DD` or an ISO timestamp.
- Batch ingestion is idempotent for first-class time-series tables through
  `ON CONFLICT` upserts, including sleep sessions and workouts.
- Unknown metric names are intentionally accepted. Unknown quantity-like
  samples with `date` and `qty` can be stored before they receive first-class
  dashboards.
- Invalid quantity samples are skipped instead of failing the whole batch.

---

## v2 Batch Ingest — `POST /api/v2/apple/batch` (Plan 2026-09-03)

> **Status: additive over v1.** The v1 contract above is **frozen and unchanged**
> (the shipped App Store HealthSave binary parses it byte-exact). The v2 route
> is the destination for `HealthSave 1.7.2+` builds that ship the new wire
> shape (1.7.0 and 1.7.1 shipped the frozen v1 wire). Self-hosters do **not** need to migrate — the v2 route is added at
> the URL layer with no v1 changes and no DB schema renames.

Receives one HealthKit metric batch in the v2 wire format. The v2 wire carries
per-sample identity (`uuid`), interval bounds (`startDate`/`endDate`),
per-sample `unit`, local UTC offset (`tzOffsetMinutes`), and an HR motion
context (`motionContext`); it also carries a top-level `deletions` array
sourced from `HKAnchoredObjectQuery`'s `HKDeletedObject` stream.

### Request

```json
{
  "schema_version": 2,
  "metric": "heart_rate",
  "batch_index": 0,
  "total_batches": 1,
  "source_bundle_id": "com.healthsave.ios",
  "device": { "name": "Apple Watch", "model": "Watch7,2" },
  "samples": [
    {
      "uuid": "D2C70000-0000-4000-8000-000000000001",
      "startDate": "2026-08-30T11:14:00.000Z",
      "endDate":   "2026-08-30T11:14:00.000Z",
      "date":      "2026-08-30T11:14:00.000Z",
      "qty": 52,
      "unit": "count/min",
      "tzOffsetMinutes": -240,
      "motionContext": "sedentary",
      "source": "Apple Watch"
    }
  ],
  "deletions": [
    { "uuid": "D2C70000-0000-4000-8000-00000000007A" }
  ]
}
```

Timestamps are ISO-8601 UTC (`Z`) exactly as the iOS formatter emits them;
the local offset travels separately in `tzOffsetMinutes`. `date` duplicates
`startDate` on quantity samples so the v2 body stays a strict superset of the
frozen v1 shape (the 404/405 fallback re-posts the same bytes to
`/api/apple/batch`).

**Example payloads for every emission family** live in
`tests/fixtures/apple_healthsave_v2/` (byte-equal mirrors of the iOS goldens
`ios_app/Tests/HealthSyncTests/Fixtures/v2_health_data_hub_*_batch.json`):
heart rate (motion context + deletions), resting heart rate (interval
window), oxygen saturation (percent family), body temperature, step count
(daily aggregate), sleep stages, workouts, ECG, medication dose event,
mindful session (category event) and activity summaries. They replay through
the live handler in `tests/contract/test_v2_requests_accepted.py`.

### Sample-key set (pinned by `tests/contract/v2/test_v2_apple_batch.py`)

Validation is split in two layers: a **transport envelope** (field formats —
UUID shape, non-empty strings, tz/motion domains) and a **metric-keyed
semantic gate** driven by the ontology. The gates key on the sample's
*emission family*, not on the metric name, because HealthKit emits several
legitimate shapes per batch type:

| Key | Type | Required | Notes |
|---|---|---|---|
| `uuid` | UUID string | required on anchored samples (`startDate`/`start` present) | Stable HKSample identity; supersedes by deletion. HKStatistics aggregates (`date`-only) legitimately have none |
| `startDate` | ISO-8601 with offset | required on anchored samples | Legacy `start` accepted for the migration window |
| `endDate` | ISO-8601 with offset | required on anchored samples | The end bound is what distinguishes a RHR revision from a duplicate |
| `qty` | number | required (quantity) | |
| `unit` | UCUM (`HKUnit.unitString`) | required when `qty` + anchored, and on a declared `day_total` | Validated against the metric's `allowed_units` (HealthKit spellings included); unknown unit → `422` (deterministic, frozen-client-safe). Date-only aggregates from a client ≤ 1.7.2 send no unit and fall back to the exact canonical unit |
| `tzOffsetMinutes` | int (-1440…+1440) | optional | Server stamps the offset on the raw payload + the canonical row's provenance |
| `motionContext` | enum | optional (HR only) | `sedentary` / `active` / `notSet`; omitted means "not present on the sample" |
| `writerBundleId` | string | optional (resting heart rate and sleep) | The HealthKit writer's bundle identifier for this sample |
| `source` | string | required | |
| `aggregation` | `component` \| `day_total` | optional (iOS 1.8.0+) | Declares what the value covers instead of leaving the server to infer it. Unknown value → `422`; it is never guessed. Absent ⇒ a client ≤ 1.7.2 and the legacy inference applies. iOS 1.8.0+ declares `component` on every raw sample of a cumulative metric it sends (per-metric *Individual Samples* toggle; hand-logged metrics such as water and nutrition are on by default, high-volume ones such as steps and energy are opt-in) and `day_total` on the statistics bucket that always ships alongside |
| `localDate` | `YYYY-MM-DD` | required on `day_total` | The local calendar day the total covers. A day total's identity is `(metric, local day)`, not an instant — sending it means the server never re-derives "which day is this" from a timestamp plus an offset. Cross-checked against `startDate` + `tzOffsetMinutes`; a disagreement is `422` |
| `units` | object `{field: unit}` | required on a COMPOSITE `day_total` | `activity_summaries` bundles several daily totals in one dict (kcal, minutes, a count) which the server fans out per metric, so one scalar `unit` cannot describe it |

#### Aggregation scope — what a value actually covers

Every stored observation carries an `aggregation_scope`, surfaced on
`GET /api/v2/metrics/{id}/series` and typed in the published TypeScript client.
Two of its values are assertable on the wire:

| Wire `aggregation` | Stored `aggregation_scope` | Meaning |
|---|---|---|
| `component` | `interval_component` | One raw sample — one contribution to a larger total |
| `day_total` | `owner_all_source_day_total` | HealthKit's own all-source deduplicated total for one local day |

The remaining scopes (`device_day_total`, `provider_account_day_total`,
`provider_reconciled_day_total`) describe vendor connectors and **cannot** be
claimed by a HealthKit client.

**The rule that matters for anyone building against this: values in different
scopes are never summed and never fused.** A daily total is not its own
components, and an all-source aggregate is not one device's contribution. Sum a
day total together with the raw samples it already contains and you double-count.
The server enforces this by selecting a single scope for every rollup rather than
mixing them (`normalization.fusion.can_sum` states the rule;
`preferred_read_scope` picks the side).

A cumulative metric can legitimately hold BOTH scopes for the same day. That is
not a duplicate — it is the day's authoritative total plus the intra-day shape
that makes it up. Read one or the other, never the union.

Where a client sends no `aggregation` (iOS ≤ 1.7.2), the server infers: an
HKSample `uuid` means a component; otherwise a daily-total metric whose `source`
is the literal `"HealthKit Statistics"` is treated as a day total. That
inference is retained permanently for shipped binaries, but new clients should
declare.

### Top-level keys

| Key | Required | Notes |
|---|---|---|
| `schema_version` | **required**, must be `2` | Absent or ≠ 2 → `422`. A body without a version is ambiguous and is refused, never assumed |
| `metric` | required | Same enum as v1 |
| `batch_index` / `total_batches` | required | Same semantics as v1 |
| `source_bundle_id` | optional | iOS sends `com.healthsave.ios` |
| `device` | optional | Free-form `{name, model}` |
| `samples` | required | The per-sample array |
| `deletions` | optional | `[{uuid}]` — see Deletion semantics below |
| `phone_deletions` | optional | HealthSave for Android only — see Deletions from Health Connect below |

### Response

The v1 delivery receipt (`_delivery_receipt_response` in
`apps/api/server/api/ingest.py`) plus two additive keys — the wire version
echoed back (Eric's "schema version in every delivery", both directions) and
the per-table supersede counts for the batch's deletions:

```json
{ "status": "processed", "metric": "heart_rate", "batch": 0,
  "total_batches": 1, "records": 1,
  "wire_schema_version": 2,
  "deletions": {
    "received": 1,
    "canonical_superseded": 1,
    "v1_dedicated_superseded": { "heart_rate": 1, "hrv": 0, "blood_oxygen": 0,
                                 "body_temperature": 0, "sleep_sessions": 0 }
  } }
```

`status: "empty"` responses (no samples, no deletions) carry
`wire_schema_version` but no `deletions` block. Idempotent replays return the
originally frozen receipt.

### Percent-family values

HealthKit's `percent` unit is a fraction (`0.94` for 94 %), but UCUM `%` — and
every other exporter — is per-hundred. On the v2 wire the client scales, so
`unit: "%"` always means per-hundred: oxygen saturation arrives as `94`, not
`0.94`. This covers the whole percent family (oxygen saturation, AFib burden,
peripheral perfusion index, blood alcohol content, walking asymmetry /
double-support / steadiness, body fat percentage). The server never rescales
a declared `%`; only unit-less v1 samples get the legacy ≤ 1 → × 100 rule
(`packages/py/normalization/apple.py`).

### Heartbeat series (`heartbeat_series`)

Next to most Apple Watch HRV readings, HealthKit keeps the heartbeat series the
reading was computed from (`HKHeartbeatSeriesSample`). HRV (SDNN) is one number
per reading; the same number can come from steady variability, from a missed
stretch in the middle, or from a heart rate that changed during the reading, and
only the beats tell those apart.

HealthSave iOS sends them as their own metric, `heartbeat_series`, one sample per
series. It is **off unless the user turns it on** (Settings → Heartbeat Series),
and the app sends it only to a server that has acknowledged a v2 batch: a
v1-only server never receives it.

```json
{"schema_version": 2, "metric": "heartbeat_series", "batch_index": 0, "total_batches": 1,
 "samples": [{
   "uuid": "D2C70000-0000-4000-8000-00000000000C",
   "startDate": "2026-08-30T07:12:00.000Z", "endDate": "2026-08-30T07:12:08.000Z",
   "tzOffsetMinutes": -240, "source": "Apple Watch",
   "hrvUUID": "D2C70000-0000-4000-8000-0000000000B1",
   "heartbeats": [{"timeSinceStart": 0, "precededByGap": false},
                  {"timeSinceStart": 0.9765625, "precededByGap": false},
                  {"timeSinceStart": 5.859375, "precededByGap": true}]
 }],
 "deletions": [{"uuid": "D2C70000-0000-4000-8000-00000000007D"}]}
```

| Key | Meaning |
|---|---|
| `uuid`, `startDate`, `endDate`, `tzOffsetMinutes`, `source` | The series' own identity and interval, as for every anchored sample |
| `heartbeats[].timeSinceStart` | Seconds from `startDate` to this beat (HealthKit's `timeSinceSeriesStart`), non-negative, in order |
| `heartbeats[].precededByGap` | `true` when collection had a gap before this beat: one or more beats may have happened since the previous one, so the interval between the two is not a beat-to-beat interval |
| `hrvUUID` | Optional. The `uuid` of the `heart_rate_variability` sample this series belongs to. HealthKit stores no link between the two; the app sets it only when exactly one HRV sample from the same source has the same interval (±1 s), and leaves it out rather than guess. Without it, join on source and interval |

There is no `qty` and no `unit`. A series with no beats is sent as
`"heartbeats": []`. Deletions work as for every anchored metric. Batches hold at
most 20 series.

Data Hub stores each series as one `vital.heartbeat_series` event in
`canonical_observations`, with the whole sample (beat list and `hrvUUID`
included) in the value's `summary` JSONB; there is no v1 table for it. A sample
whose `heartbeats` is missing or malformed is counted in `records_rejected` with
its reason, never silently dropped. No read endpoint returns the beats yet:
`GET /api/v2/metrics/vital.heartbeat_series/series` lists each series' interval,
and the beat list is read from the database.

### Deletion semantics

`deletions` is a top-level array of `{uuid}` entries sourced from the iOS
extractor capturing `[HKDeletedObject]` on every `HKAnchoredObjectQuery`
callback. A page with zero added samples and non-empty deletions is posted as
its own batch with `samples: []` — Apple's delete-and-reinsert revisions
often arrive that way — and the route applies it through the normal path
(the `status: "empty"` short-circuit only fires when both arrays are empty). Clients may also include a client-stamped observation timestamp
under any key name — ``extra='allow'`` on the schema swallows unknown fields
silently; server-stamped timing lives in the sync receipt. For every entry,
1. `UPDATE canonical_observations SET status='superseded'
   WHERE owner_id = :o AND source_record_uid = ANY(:uuids) AND status = 'active'`
2. `UPDATE <v1 dedicated table> SET status='superseded'
   WHERE owner_id = :o AND source_uuid = ANY(:uuids) AND status = 'active'`
   for each of `heart_rate`, `hrv`, `blood_oxygen`, `body_temperature`,
   `sleep_sessions`.

RHR (and other Apple HealthKit metrics that revise via delete+reinsert) is the
motivating case. The schema-version=1 route silently ignores deletions; the v2
route is the only path that propagates them.

### Deletions from Health Connect (`phone_deletions`)

HealthSave for Android 1.2.0 and newer names the records that were deleted in Health
Connect. `samples` is empty in such a message.

```json
{"schema_version": 2, "metric": "blood_pressure_systolic", "batch_index": 0, "total_batches": 1,
 "client_platform": "android-health-connect", "client_schema_version": 1,
 "bridge_install_id": "5b0c0000-0000-4000-8000-000000000001",
 "samples": [],
 "phone_deletions": {
   "metrics": ["blood_pressure_systolic", "blood_pressure_diastolic"],
   "records": [{"id": "0b5f7c1e-0000-4000-8000-000000000001", "only_from": "2026-09-30T14:00:00Z"}]}}
```

| Key | Meaning |
|---|---|
| `metrics` | Every name that this kind of record is stored under |
| `records[].id` | The Health Connect id. It stands for `id` itself and for `id#` with a number. At most 1,000 records in one message |
| `records[].only_from` | A record that begins earlier stays |

The answer has a block of its own, counted in record ids:

```json
{"phone_deletions": {"received": 12, "removed": 11, "not_found": 1}}
```

`received: 0` means that nothing was changed so far, and the app sends the message again
later. That is the answer while the server still repairs older uploads, and when it still has
to read more than about 500 stored uploads, of everybody in the home, before it can be sure.
It reads them in the background. A record without a readable `only_from` is not counted in
`received`.

A record is removed as a whole or not at all, and only when the same person and the same
`bridge_install_id` sent it. When other installations of that person sent it too, it is
removed with the message of the last one: each of them must have reported it as deleted since
it last sent it, and the record must begin at or after the `only_from` of each. Until then the
answer counts it in `not_found`. Before 1.9.9 such a record always stayed. Its rows become
`superseded`, and its night and day totals are counted again. Nothing is erased. An upload
that comes later under the same id counts again. The same message twice gets the same answer.

### Idempotency

Idempotency claim uses the same `_claim_or_replay_receipt_idempotency` helper
as v1 — the `Idempotency-Key` header still drives receipt-level replay
protection. Sample-level identity is governed by `uuid` via the
`(owner_id, source_uuid, time) WHERE source_uuid IS NOT NULL` partial
unique index on the v1 dedicated tables (TimescaleDB hypertables require
the partition column `time` in every unique index) and `source_record_uid`
on `canonical_observations`.

An upload from Android is not a replay when it holds a record that its own phone has reported
as deleted since the first time: the record was put back. It is then processed like a new
upload. Before 1.9.9 it got the first answer again, and the record stayed away.

### Error cases

For a validation failure, HTTP `422` carries a **list** in `detail`. Each
entry has a `type`, a location (`loc`) and a message (`msg`). Locations use
zero-based sample indexes. An empty location refers to the whole body.
For example, if the first sample contains a non-finite JSON number, both
Apple batch routes refuse the whole batch before saving it:

```json
{"detail":[{"type":"finite_number","loc":["samples",0],"msg":"Sample 1 contains NaN or infinity. Correct it and resend the batch."}]}
```

| Condition | Status | What to correct |
|---|---|---|
| `schema_version` absent or ≠ 2 | `422` | Send `schema_version: 2` on the v2 route |
| Anchored sample missing `uuid` | `422` | Include its stable sample identifier |
| Anchored sample missing an interval bound | `422` | Supply both bounds for that sample family |
| Anchored quantity sample missing `unit` or using an unknown unit | `422` | Use a unit allowed for that metric |
| Invalid `motionContext` | `422` | Use `sedentary`, `active` or `notSet` |
| Invalid `tzOffsetMinutes` | `422` | Use an offset from -1440 to +1440 |
| Non-string or empty time field | `422` | Use a non-empty ISO-8601 string |
| Bare NaN, infinity or a number that overflows to infinity | `422` | Correct the number and resend the batch |

For `batch_too_large` and `unprocessable_samples`, `detail` is an object
with `status`, `error_code` and `message`. A successful receipt can also
count individual rejected samples in `records_rejected`.

Deterministic bad-payload writes return `422`, never `5xx` — clients treat
5xx as retryable forever (workspace CLAUDE.md Error semantics), so a
deterministic 500 would wedge a metric permanently.

### Headers (additive over v1)

The v2 manifest is **additive over** `contracts/ios-headers.json`: every v1
header is preserved, plus one advisory header `X-HealthSave-Schema-Version: 2`.
The body's `schema_version=2` is the source of truth for the wire version;
the header is advisory only. See `contracts/v2-ios-headers.json` (canonical)
and `ios_app/Tests/HealthSyncTests/Fixtures/v2-ios-headers.json` (byte-equal
mirror; enforced by `tests/contract/test_ios_v2_headers_in_sync.py`).

### Workouts

Workouts are `HKSample`s too, so they carry `uuid`, `startDate`, `endDate`
and `tzOffsetMinutes` like every anchored family, plus the v1 keys
(`name`, `start`, `end`, `duration`, `activeEnergy`, `distance`,
`avgHeartRate`, `maxHeartRate`, `source`) unchanged, and `elevationGain` when
the workout recorded one (iOS 1.9.4+; see Workout Payload Details).

### iOS route selection

`HealthSave 1.7.2+` defaults to the v2 endpoint via
`Config.v2BatchEndpoint = "/api/v2/apple/batch"`. If the server returns `404`
or `405` on the v2 route, iOS falls back to v1 for the rest of the run
(`SyncEngine.didFallBackToV1ThisRun` latch; no infinite retry). A `422` on
v2 is treated as a permanent reject — the batch is dropped, the failure is
surfaced in the sync receipt, and iOS does **not** fall back. This matches
workspace CLAUDE.md Error semantics.

### Client behaviour a server can rely on (HealthSave iOS 1.8.0+)

For anyone implementing this route rather than running datahub:

- **Timestamps.** `startDate` / `endDate` / `date` are UTC (`Z`) with exactly
  three fractional digits, rounded to the nearest millisecond. The local offset
  travels separately in `tzOffsetMinutes`. To match the same sample from a
  feed that sends whole seconds, key on `uuid` where present, otherwise
  compare at one-second resolution.
- **Day totals are re-sent on purpose.** Each run re-reads a rolling window of
  cumulative day totals (7 days behind the last successful send, capped at 30)
  so late HealthKit corrections land. A day total's identity is
  `(metric, localDate)`: upsert it, never append. Most batches in a run
  therefore carry nothing new; that is expected.
- **Raw components** (`aggregation: "component"`) are sent only to a server
  that has already acknowledged a v2 batch. The first run after an upgrade,
  and every run against a v1-only server, sends day totals only.
- **Delivery is the batch's own 2xx.** Sync-run receipts
  (`/api/v2/sync/runs/*`) feed the app's status screen only; the app never
  treats a receipt as proof that a particular batch arrived.
- **Retries.** `5xx`, `408` and `429` are retried (with backoff while the app
  is open; on the next run from a background wake). Other `4xx` hold the
  batch and pause that metric; `401` / `403` are replayed once the key works.
  Return `422` for a deterministic bad payload, never `500`.
- **Duplicates carry the same `Idempotency-Key`** (the payload hash). A batch
  can arrive twice — for example a background upload iOS delivered late after
  the app had already resent it directly — so treat a repeated key as a
  replay.
- **The API key is always present when one is configured.** Before 1.8.0 the
  key was unreadable while the phone was locked and background requests went
  out without it. A request with no `X-API-Key` now means no key is set in the
  app.

### Migration notes for self-hosters

- **No `API_KEY` change required.** The v2 route enforces the same
  `X-API-Key` header as v1.
- **No DB migration is required for this route to function** — the
  `source_uuid` + `status='superseded'` columns are additive
  (`db/migrations/025_apple_source_uuid_and_superseded.sql`) and the compose
  `migrate` service applies them automatically before the API comes up.
- **v1 clients keep working** unchanged. The v2 route is added at the URL
  layer; no v1 routes are touched.
- **Android adoption is a follow-up** (Slice 8 of Plan 2026-09-03) — Android
  does not emit the v2 wire yet.

## Health Auto Export — `POST /api/v2/ingest/health-auto-export`

Takes in one request of the iPhone app Health Auto Export (another company's
app): JSON, export version 2. Settings, shapes and limits are in the
[guide](docs/capture/health-auto-export.md).

- **Auth:** `X-API-Key`, as on the other ingest routes; a person's `ingest` key
  writes to that person's record.
- **Repeats:** the same day, hour or record sent again replaces the stored one.
- **HealthSave wins:** where HealthSave has the same day of the same metric, its
  data is used, whichever app sends first.
- **Answer:** `{"status": "processed", "received": 13, "stored": 16, "left_out":
  [{"name": "…", "count": 1, "reason": "…"}]}`. An unknown metric or unit is named
  in `left_out` and never fails the request.
- **Errors:** `400` for a body that is not JSON; `422` with `detail.error_code`
  `wrong_shape`, `batch_too_large` (more than 50,000 rows), `finite_number` or
  `unprocessable_samples`, and a sentence in `detail.message`; `413` above 16 MB.

## Private genetic evidence (v2)

Admin-only, primary-person records. All responses are private/no-store. See
[the workflow and scientific limits](docs/capture/genetic-evidence.md).

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v2/genetics` | List private genetic documents |
| POST | `/api/v2/genetics` | Import and match a genotype file locally |
| GET | `/api/v2/genetics/reference` | Installed public references and update status |
| POST | `/api/v2/genetics/reference` | Start explicit public ClinVar installation/update |
| GET | `/api/v2/genetics/{document_id}` | Document, latest report and version list |
| GET | `/api/v2/genetics/{document_id}/reports/{report_id}` | Immutable saved evidence report |
| GET | `/api/v2/genetics/{document_id}/original` | Download a retained original |
| DELETE | `/api/v2/genetics/{document_id}/original` | Remove the original, preserve reports |
| POST | `/api/v2/genetics/{document_id}/reanalyze` | Analyze retained original using current reference |
| DELETE | `/api/v2/genetics/{document_id}` | Delete document, original and all report versions |

Upload raw bytes with `Content-Type: application/octet-stream`, a URL-encoded
`X-File-Name`, `X-Genome-Assembly: GRCh37` or `GRCh38`,
`X-Genetic-Consent: accepted`, and `X-Forward-Strand: confirmed`.
`X-Retain-Original: true` opts into retaining the original; omission leaves it off.

Reference updates accept `{"assembly":"GRCh38","confirmed":true}` and return
202 with process status. Reanalysis accepts `{"confirmed":true}`. Deletion
accepts `{"confirmation":"<exact document UUID>"}`. Wrong ownership is rejected.
No public reference download occurs as a side effect of uploading private data.
Unsupported or inconsistent input returns 422; missing reference/original 409;
size overflow 413; another active analysis 429. The single analysis slot is per
API process; reference installation uses a cross-process filesystem lock.
