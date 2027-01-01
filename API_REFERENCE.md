# API Reference — payload-level contract

Every HTTP endpoint: **what it returns, the request/response payload, when it's called, and by whom.** This is the human-readable companion to the machine-readable OpenAPI lock (`contracts/openapi/v1.locked.json`) and the frozen-v1 prose in [`API.md`](API.md). Examples use **synthetic values** (no real health data).

> Two directions, never conflated:
> - **INGEST (inbound, FROZEN):** the HealthSave iOS app → `/api/apple/*`. Shapes are byte-stable; never change them.
> - **READ (outbound, evolvable):** dashboards / Home Assistant / integrators → `/api/v2/*` (+ frozen `/api/insights/*`).

## Conventions

- **Base URL:** `http://<host>:8000` (local) / `http://<host>:18080` (reference VM deploy). The iOS app is given the base URL and appends the path.
- **Timestamps:** ISO 8601 UTC with a trailing `Z` (e.g. `2026-06-08T20:17:39Z`). Naive timestamps are assumed UTC.
- **Content type:** `application/json` for request and response bodies.
- **IDs:** canonical metric ids are dotted (`vital.heart_rate`, `sleep.stage`); run/stream ids are UUIDs.

## Authentication

Auth is a single shared key sent as the **`X-API-Key`** header.

| Server state | Keyed endpoint behavior |
|---|---|
| `API_KEY` set (production) | missing/wrong key → **`401`**; correct key → `200` |
| `API_KEY` unset **and** `ALLOW_NO_AUTH=true` (local demo) | served open |
| `API_KEY` unset **and not** acknowledged | **`503 auth_not_configured`** (SECURITY-001 default-deny) |

**Open** (no key): `/health`, `/api/health`, `/ready`, `/metrics`, `/api/v2/meta`, `/api/v2/setup/diagnostics`, `/api/v2/metrics` (static catalog only — no health data).
**Keyed** (`401` without key): everything else, i.e. all endpoints that return health data.

---

## 1. Health & ops — open

| Endpoint | Who calls it | Returns |
|---|---|---|
| `GET /health` | orchestrator/Docker healthcheck | process liveness |
| `GET /api/health` | iOS app liveness probe (1.5+), monitors | app-friendly liveness |
| `GET /ready` | orchestrator, deploy verify | API **+ DB** readiness |
| `GET /metrics` | Prometheus | text exposition (not JSON) |

```jsonc
// GET /api/health
{ "status": "ok" }
// GET /ready
{ "status": "ready", "database": "ok" }
```

---

## 2. Ingest — v1 (FROZEN) · caller: HealthSave iOS app

### `POST /api/apple/batch` — keyed
One HealthKit metric batch (the app chunks each metric into batches). Full metric catalog + dedicated-table mapping in [`API.md`](API.md).

**Request**
```json
{
  "metric": "heart_rate",
  "batch_index": 0,
  "total_batches": 1,
  "samples": [
    { "date": "2026-06-08T20:17:39Z", "qty": 62, "unit": "count/min", "source": "Apple Watch" }
  ]
}
```
**Response** (`processed` | `empty`)
```json
{ "status": "processed", "metric": "heart_rate", "batch": 0, "total_batches": 1, "records": 1 }
```
- **Sleep** (`"metric": "sleep_analysis"`) has no `qty`: each sample is one stage with `startDate`, `endDate` and the stage name in `value` (`Awake`, `REM`, `Core`, `Deep`, `Light`, `Asleep`, `Asleep Unspecified`, `In Bed`, `Unknown`; any letter case). Send a whole night in one batch; `records` counts the sessions it became. Details in [`API.md`](API.md#sleep-samples).
- **`X-HealthSave-Payload-Hash`** (optional) is `sha256:` plus the lowercase hex SHA-256 of the exact body bytes. Anything else, also a bare hex digest, answers `409` with `error_code: "payload_hash_body_mismatch"` and stores nothing. The same holds for the v2 route.
- Dedicated tables: `heart_rate, hrv, blood_oxygen, body_temperature, sleep_sessions, workouts, daily_activity`; everything else → `quantity_samples`. Every raw batch is logged to `raw_ingestion_log` before processing (replay trail).

### `POST /api/v2/apple/batch` — keyed (additive over v1, iOS 1.7.2+)
The versioned ingest route that addresses Eric Lorenzo Benjamin Jr.'s longitudinal-engine feedback (Plan 2026-09-03). Same metric catalog and dedicated-table mapping as v1, but samples carry `uuid`, `startDate`, `endDate`, `unit`, `tzOffsetMinutes`, `motionContext`; a top-level `deletions` array propagates `HKDeletedObject`; the server's response shape is unchanged from v1. The v1 route stays live for shipped clients.

**Request**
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
      "uuid": "D2C7…-0000-4000-8000-000000000001",
      "startDate": "2026-08-30T07:14:00-04:00",
      "endDate":   "2026-08-30T07:14:00-04:00",
      "qty": 52,
      "unit": "count/min",
      "tzOffsetMinutes": -240,
      "motionContext": "sedentary",
      "source": "Apple Watch"
    }
  ],
  "deletions": [
    { "uuid": "D2C7…-0000-4000-8000-00000000007A" }
  ]
}
```
**Response** (`processed` | `empty`) — identical to v1:
```json
{ "status": "processed", "metric": "heart_rate", "batch": 0, "total_batches": 1, "records": 1 }
```

**Sample-key set** (pinned by `tests/contract/v2/test_v2_apple_batch.py`):
| Key | Type | Required | Notes |
|---|---|---|---|
| `uuid` | UUID string | required on every anchored sample (`startDate`/`start` present): quantity, category, workout, ECG and medication dose events. Absent only on `date`-only HKStatistics aggregates | Stable HKSample identity; supersedes via `deletions` |
| `startDate` | ISO-8601 with offset | required | Parser also accepts `start` / legacy `date` for migration window |
| `endDate` | ISO-8601 with offset | required for intervals; falls back to `startDate` for instantaneous | |
| `qty` | number | required (quantity) | |
| `unit` | UCUM (`HKUnit.unitString`) | required | Validated against the metric's allowed-units list; unknown unit → `422` |
| `tzOffsetMinutes` | int (-1440…+1440) | optional | Server stamps the offset on the raw payload + canonical provenance |
| `motionContext` | enum | optional (HR only) | `sedentary` / `active` / `notSet`; omitted means "not present on the sample" |
| `writerBundleId` | string | optional (resting heart rate and sleep) | The HealthKit writer's bundle identifier. May differ between samples from an app with the same display name. |
| `source` | string | required | |

**Top-level keys:** `schema_version` (**required**, must be `2`; absent or ≠ 2 → 422 — an unversioned body is refused, never assumed), `metric`, `batch_index` / `total_batches`, optional `source_bundle_id`, `device`, `deletions`, `phone_deletions`.

**Response.** The v1 delivery receipt plus `wire_schema_version: 2` and a `deletions` block (`received`, `canonical_superseded`, `v1_dedicated_superseded` per table). `status: "empty"` (no samples, no deletions) carries only `wire_schema_version`.

**Percent family.** `unit: "%"` is UCUM per-hundred on the v2 wire (oxygen saturation arrives as `94`, not HealthKit's `0.94`); applies to every `%` metric. The server never rescales a declared `%`.

**Example payloads.** `tests/fixtures/apple_healthsave_v2/` — one golden per iOS emission family, byte-equal to the iOS goldens and replayed through the live handler by `tests/contract/test_v2_requests_accepted.py`.

**Deletion semantics.** Each entry runs **two** SQL updates inside the route transaction: (1) `canonical_observations.status='superseded'` for `source_record_uid = ANY(:uuids) AND status='active'`; (2) `heart_rate` / `hrv` / `blood_oxygen` / `body_temperature` / `sleep_sessions` `.status='superseded'` for `source_uuid = ANY(:uuids) AND status='active'`. The RHR delete+reinsert path is the motivating case.

**Deletions from Health Connect.** `phone_deletions` (`metrics`, `records: [{id, only_from}]`, at most 1,000) names records deleted on an Android phone. The answer is `"phone_deletions": {"received", "removed", "not_found"}`, counted in record ids; `received: 0` means "not yet, send again". Details in [`API.md`](API.md#deletions-from-health-connect-phone_deletions).

**Idempotency.** Same `_claim_or_replay_receipt_idempotency` helper as v1; the `Idempotency-Key` header still drives receipt-level replay. Sample identity is governed by `uuid` via `(owner_id, source_uuid, time) WHERE source_uuid IS NOT NULL` on the v1 dedicated tables (hypertables require the partition column) and `source_record_uid` on `canonical_observations`.

**Sleep.** A `sleep_analysis` sample carries `uuid`, `startDate`, `endDate` and the stage name in `value`, without `qty` or `unit`. The stage names are those of the v1 route.

**Headers** (additive over v1): one advisory `X-HealthSave-Schema-Version: 2`. Canonical manifest `contracts/v2-ios-headers.json` (mirrored byte-equal at `ios_app/Tests/HealthSyncTests/Fixtures/v2-ios-headers.json`; enforced by `tests/contract/test_ios_v2_headers_in_sync.py`).

**Error cases (deterministic 422, never 5xx):**
| Condition | Status |
|---|---|
| `schema_version` absent or ≠ 2 | `422` (`bad_schema_version`) |
| Sample missing `uuid` (quantity / category / workout / ECG) | `422` (`missing_uuid`) |
| Sample `unit` not in metric's allowed-units list | `422` (`unknown_unit`) |
| `motionContext` not in `{sedentary, active, notSet}` | `422` (`bad_motion_context`) |
| `tzOffsetMinutes` outside -1440…+1440 | `422` (`bad_tz`) |
| `startDate` malformed / missing | `422` (`bad_start_date`) |

**iOS route selection.** `HealthSave 1.7.2+` defaults to the v2 endpoint. `404` / `405` on v2 → fall back to v1 for the rest of the run (latch `SyncEngine.didFallBackToV1ThisRun`). `422` is treated as permanent reject — iOS does **not** fall back; the batch is dropped, surfaced in the sync receipt.

### `POST /api/v2/ingest/health-auto-export` — keyed
Takes in one request of the iPhone app Health Auto Export (another company's app): JSON, export version 2. Settings and shapes: [guide](docs/capture/health-auto-export.md).

**Request**
```json
{ "data": {
    "metrics": [ { "name": "step_count", "units": "count",
                   "data": [ { "date": "2026-11-03 00:00:00 +0300", "qty": 9120, "source": "Example Watch" } ] } ],
    "workouts": [] } }
```
The optional header `automation-aggregation` (the app sends it: `none`, `minutes`, `hours`, `days`, …) says how the rows are grouped.

**Response**
```json
{ "status": "processed", "received": 1, "stored": 1, "left_out": [] }
```
`left_out` lists `{ "name", "count", "reason" }` for each row that was not kept: an unknown metric or unit, a day that HealthSave has too, a time sent twice. Sending the same days again replaces them.

**Errors:** `400` not JSON; `422` with `detail.error_code` `wrong_shape` | `batch_too_large` | `finite_number` | `unprocessable_samples` and one sentence in `detail.message`; `413` body above 16 MB.

### `GET /api/apple/status` — keyed
Per-table record counts + date ranges. The app + operators use it to confirm sync. **Flat shape** (top-level table keys — the iOS app parses this directly; do not wrap it).
```json
{
  "heart_rate":       { "count": 2964878, "oldest": "2024-08-01T00:00:00Z", "newest": "2026-06-08T20:17:39Z" },
  "hrv":              { "count": 13557,   "oldest": "...", "newest": "..." },
  "blood_oxygen":     { "count": 79273,   "oldest": "...", "newest": "..." },
  "daily_activity":   { "count": 3428,    "oldest": "...", "newest": "2026-06-07" },
  "sleep_sessions":   { "count": 2562,    "oldest": "...", "newest": "..." },
  "workouts":         { "count": 592,     "oldest": "...", "newest": "..." },
  "quantity_samples": { "count": 229114,  "oldest": "...", "newest": "..." }
}
```

### `GET /api/apple/coverage` — keyed
Lean companion to `/api/apple/status`: the newest sample timestamp per metric, `{metric: iso_ts_or_null}`. The iOS app uses it for backfill-recovery reconciliation — it clears a sticky `deliveryIncomplete` flag only when this proves the server holds data at/after the flagged gap window. Metric keys mirror `status`; a failing metric degrades to `null` (the flag stays set, so a genuine gap still surfaces). Owner-scoped like `status`.
```json
{
  "heart_rate":       "2026-06-08T20:17:39Z",
  "hrv":              "2026-06-08T19:55:00Z",
  "blood_oxygen":     "2026-06-08T18:03:00Z",
  "daily_activity":   "2026-06-07",
  "sleep_sessions":   "2026-06-08T06:41:00Z",
  "workouts":         "2026-06-07T17:22:00Z",
  "quantity_samples": "2026-06-08T20:10:00Z"
}
```

---

## 3. Read — v2 (evolvable) · callers: dashboard (apps/web), Home Assistant bridge, integrators, operator

### `GET /api/v2/meta` — open
The installed release (`observatory`) and the version axes of the running backend (for clients to detect contract/ontology drift).
```json
{ "v2_status": "active",
  "versions": { "observatory": "1.6.0", "api_contract": "1", "ontology": "1", "normalizer": "1", "fusion_policy": "1" },
  "decision_record": "ADR-0001" }
```

### `GET /api/v2/metrics` — open (catalog only)
The static metric catalog (no values → safe to expose).
```json
[ { "id": "vital.heart_rate", "display_name": "Heart Rate", "category": "vital",
    "value_type": "quantity", "canonical_unit": "count/min" } ]
```

### `GET /api/v2/metrics/{metric_id}/series` — keyed
Time series for one canonical metric. **Query:** `range` (e.g. `7d`) or `start`/`end` (ISO). The dashboard reads this; the local LLM narrator is designed to consume the same contract.
```json
{ "metric": { "id": "vital.heart_rate", "display_name": "Heart Rate", "category": "vital",
              "value_type": "quantity", "canonical_unit": "count/min" },
  "range": "7d", "start": "2026-06-01T00:00:00Z", "end": "2026-06-08T00:00:00Z",
  "points": [ { "t": "2026-06-08T20:17:39Z", "interval_end": "2026-06-08T20:17:39Z",
                "value": 62.0, "code": null,
                "unit": "count/min", "source_id": "apple_watch", "confidence": null } ] }
```
`t` is the observation start and `interval_end` is its end. For categorical intervals such as `sleep.stage`, `value` is intentionally `null`; read the category from `code` and compute duration as `interval_end - t`.

### `GET /api/v2/series` — keyed
Batch time-series read: many canonical metrics in one request (the dashboard's grid fetch, replacing per-metric fan-out). **Query:** `ids` (comma-separated metric ids, max 24, deduped), `range` (e.g. `7d`), optional `stream_id` applied to every id. Unknown ids come back as per-item `{"metric_id","error"}` entries instead of failing the request. Each known item matches the `/metrics/{id}/series` shape minus the envelope-hoisted `range`/`start`/`end`.
```json
{ "range": "7d", "start": "2026-06-01T00:00:00Z", "end": "2026-06-08T00:00:00Z",
  "series": [
    { "metric": { "id": "vital.heart_rate", "display_name": "Heart Rate", "category": "vital",
                  "value_type": "quantity", "canonical_unit": "count/min" },
      "points": [ { "t": "2026-06-08T20:17:39Z", "interval_end": "2026-06-08T20:17:39Z",
                    "value": 62.0, "code": null,
                    "unit": "count/min", "source_id": "apple_watch", "confidence": null } ] },
    { "metric_id": "not.a.metric", "error": "unknown metric" } ] }
```

### `GET /api/v2/metrics/{metric_id}/daily` — keyed
A whole range of one metric, one bucket per day and per device. The series reads above return at most the newest 5000 readings (`row_limit`), so a long range of a dense metric such as heart rate loses its older part; this read has no row limit. **Query:** `range` (`24h`, `7d`, `30d`, `90d`, `1y`, `all`; default `30d`), optional `owner`. A bucket is one day in the owner's time zone for one source, device stream, aggregation scope and unit. Buckets are never merged: two devices are two buckets, and a phone's all-source day total is never added to its own readings. `value` is the day's number and `rollup` says which: the metric's own rollup over that day's readings (`mean` for heart rate, `sum` for steps, also `latest`, `min`, `max`, `count`, or `none` with `value: null`), a reported day total (`day_total`), or a total calculated for an Android phone (`phone_day_total`). Readings with the same semantic key count once. A reading shared by two phones can appear in both devices' buckets.

By default, `time_zone` and `day_boundary_minutes` give the settings used for the range (`/api/v2/settings/analytical-time`). For activity metrics that add up, `activity_totals=true` sets the boundary to zero for this request. Replay uses this option for steps. `start` gives the first day's date and time at the request's boundary. Each bucket's `t` labels its date at local midnight. For a participant key without its own saved settings, both settings are `null` and `start` and `t` are dates only.

Most readings count toward the day that starts `day_boundary_minutes` after local midnight. Resting heart rate, walking heart rate average and Android daily activity records use calendar days. Their first bucket can include readings before `start` on that date. For a device day total, the server adds 12 hours to the stored timestamp before taking the local date, regardless of the boundary. 404 for an unknown metric, 422 for an unknown range.
```json
{ "metric": { "id": "vital.heart_rate", "display_name": "Heart Rate", "category": "vital",
              "value_type": "quantity", "canonical_unit": "bpm" },
  "range": "all", "start": "1976-06-27T00:00:00+01:00", "end": "2026-06-08T07:00:00+00:00",
  "view": "daily", "time_zone": "Europe/Zurich", "day_boundary_minutes": 0, "row_limit": 5000, "reading_count": 48210,
  "buckets": [ { "day": "2025-06-09", "t": "2025-06-09T00:00:00+02:00",
                 "source_id": "<uuid>", "stream_id": "<uuid>", "aggregation_scope": "interval_component",
                 "unit": "bpm", "rollup": "mean", "value": 63.4, "count": 141, "numeric_count": 141,
                 "mean": 63.4, "min": 48.0, "max": 131.0, "sum": 8939.4, "latest": 58.0,
                 "first_at": "2025-06-08T22:01:12+00:00", "last_at": "2025-06-09T21:58:40+00:00" } ] }
```

### `GET /api/v2/health-age/time-zone` — keyed

Returns the selected person's saved `time_zone`, falling back to the household setting and then UTC.

### `POST /api/v2/health-age` — keyed

Reads the selected owner's recent synced Apple Health data. Send a JSON object with `age` as an integer from 18 to 110. Use `time_zone` to supply the iPhone's IANA time zone or let the route use the owner's setting. Optional `steps`, `sleep_hours` and `cardio_minutes` change the corresponding inputs for a separate what-if calculation. Participant read keys can read their own records.

The response includes `health_age`, `future_age`, the input averages and days with evidence. The server groups readings without writer IDs by source name and sets `used_source_names`. If the sources cannot be distinguished safely, the estimate is null and `writer_backfill_needed` is true. Conflicting evidence sets `writer_match_ambiguous`. `daily_totals_need_backfill` lists any affected inputs. `cardio_sync_coverage` describes the owner's latest eligible iPhone sync plan.

### `GET /api/v2/privacy` — keyed
The egress trust-boundary posture (the moat, made inspectable).
```json
{ "briefs_enabled": true, "provider": "ollama", "destination": "local", "is_local": true,
  "allow_cloud_egress": false, "cloud_active": false, "cloud_prompt_redaction": true,
  "raw_observations_leave_host": false,
  "egress": [ { "payload_class": "RAW_OBSERVATIONS", "allowed": false, "leaves_host": false,
                "reason": "raw rows never cross the host boundary" } ] }
```

### `GET /api/v2/settings/analytical-time` · `PUT /api/v2/settings/analytical-time` — keyed
Observatory person-local analytical calendar: time zone and day-start boundary for reproducible daily/weekly/hour analyses. Observation timestamps remain UTC; these settings control only the derived calendar grouping.
```json
// GET response
{ "time_zone": "Europe/Istanbul", "day_boundary_minutes": 240,
  "day_boundary": "04:00", "revision": 1, "sleep_day_assignment": "wake_time" }
// PUT body
{ "time_zone": "Europe/Istanbul", "day_boundary_minutes": 240 }
```

### `GET /api/v2/messages` · `PUT /api/v2/messages` — admin key
Messages this server sends to its person: one note a week, a reminder when the phone stops sending, a line when a habit test changes sides. Off until a destination is saved. The destination is stored encrypted and never returned: `destination` holds its kind and a masked tail, and a `422` never repeats what was sent. Participant and read keys cannot call these routes.
```json
// GET response; PUT answers the same
{ "can_store_destination": true,
  "destination": { "kind": "ntfy", "hint": "••••9f2c", "readable": true },
  "settings": { "weekly_note": true, "feed_reminder": true, "habit_line": true,
                "include_numbers": false, "note_weekday": 6, "note_hour": 18, "dashboard_url": null },
  "time_zone": "Europe/Istanbul", "next_note_at": "2026-12-27T15:00:00Z",
  "last_delivered": { "kind": "weekly", "delivered_at": "2026-12-20T15:00:04Z" },
  "problem": null }
// PUT body: the settings, and a destination only when it changes
{ "weekly_note": true, "feed_reminder": true, "habit_line": true, "include_numbers": false,
  "note_weekday": 6, "note_hour": 18, "dashboard_url": null,
  "destination": { "kind": "ntfy", "fields": { "server": "https://ntfy.sh", "topic": "observatory-9f2c" } } }
```
`note_weekday` 0 is Monday; the hour is in the saved time zone. Fields per kind: `ntfy` (`server`, `topic`, `token`), `telegram` (`token`, `chat`), `email` (`server`, `port`, `security`: `starttls`, `ssl` or `none`, `user`, `password`, `from`, `to`), `home_assistant` (`server`, `token`, `service`), `discord` (`webhook`), `other` (`address`, an Apprise address of an allowed service). `can_store_destination` is false, and saving a destination answers `409`, when the server has no `HDH_TOKEN_ENC_KEY`. `problem` names a message that could not be delivered: `{ "kind": "weekly", "due_on": "2026-12-20", "answer": "The server refused the connection.", "next_try_at": null }`; a null `next_try_at` means that the server has stopped trying.

### `DELETE /api/v2/messages/destination` — admin key
Forgets the destination. Nothing is sent after that; the other choices stay. Answers like the `GET`.

### `POST /api/v2/messages/test` — admin key
Sends one test to the saved destination: `{ "delivered": false, "answer": "403 Forbidden: forbidden" }`. `409` without a destination; `429` with `Retry-After` within 10 seconds of the last test.

### `GET /api/v2/messages/preview` — admin key
The weekly note as it would go out today, also before anything is set up: `{ "title": "...", "lines": ["..."] }`. Optional `include_numbers=true|false` (default: the saved choice).

### `GET /api/v2/moments` · `POST /api/v2/moments` — keyed
Personal-context moments: illness, travel, lifestyle events that may explain or confound physiological changes. Host-local — never eligible for egress.
```json
// GET response
{ "moments": [{ "id": 1, "kind": "illness", "grade": "moderate", "title": "Mild cold",
  "note": "Started Monday evening", "start_at": "2026-07-20T18:00:00Z",
  "end_at": "2026-07-22T12:00:00Z", "created_at": "2026-07-20T18:05:00Z" }],
  "count": 1 }
// POST/PUT body
{ "kind": "illness", "title": "Mild cold", "start_at": "2026-07-20T18:00:00Z",
  "end_at": "2026-07-22T12:00:00Z", "grade": "moderate", "note": "Started Monday evening" }
```

### `PUT /api/v2/moments/{id}` · `DELETE /api/v2/moments/{id}` — keyed
Update or delete one personal-context moment by id.

### Private reviewed lab imports — admin key

These routes operate on the primary person's record. Participant ingest/read keys
cannot call them. User data is never sent to a remote extraction or AI service.

| Route | Behavior |
|---|---|
| `GET /api/v2/lab-imports` | Latest 100 documents, including draft/committed timestamps. |
| `POST /api/v2/lab-imports` | Raw CSV/PDF bytes; URL-encoded simple file name in `X-File-Name`. Returns a draft (201). Bounded to 5 MB, 12 pages, and 250 rows. |
| `GET /api/v2/lab-imports/catalog` | Supported LOINC test metadata. |
| `GET /api/v2/lab-imports/{document_id}` | Draft with extracted pages, editable rows and warnings. |
| `GET /api/v2/lab-imports/{document_id}/deletion` | Preview deletion and count observations last written by this document. |
| `DELETE /api/v2/lab-imports/{document_id}` | JSON `{ "confirmation": "<document UUID>", "delete_results": false }`. Deletes the document/report; optionally deletes observations whose current provenance names this document. Later corrections survive. |
| `POST /api/v2/lab-imports/{document_id}/commit` | Body `{ "rows": [...] }`, retaining draft `row_id` values; manually added rows use `manual-` followed by an alphanumeric/hyphen identifier. Every row requires `confirmed: true`. |
| `GET /api/v2/lab-imports/{document_id}/original` | Original bytes as an attachment; private, no-store. |
| `GET /api/v2/lab-imports/{document_id}/report` | Immutable report with provenance, reference-range descriptions, evidence limits, and source URLs. |

Review fields are `specimen_datetime`, `loinc`, `marker_name`, `value`, `unit`,
`reference_low`, `reference_high`, `lab`, and `panel`; they are revalidated on the
server. Unknown/missing values must be corrected before confirmation. Optional
ownership fields must match the default owner/workspace. The response receipt
includes inserted/updated/unchanged counts and the report URL. Save uses a row
lock and one transaction; an identical retry returns the saved receipt. A changed
retry returns 409 and requires a new draft. Missing documents return 404;
invalid files/rows return 422, oversized uploads 413, busy extraction 429,
and unavailable extraction tools or transient storage failures 503.

The browser proxy requires a signed-in web session when sign-in is enabled,
checks same-origin mutation metadata, and rejects non-primary person views.
The original is retained, and no cache or external AI receives its bytes.
See [lab import and review](docs/capture/labs-csv.md).

### `GET /api/v2/labs` — keyed
Blood test results imported with `healthsave labs import` (docs/capture/labs-csv.md). One entry per marker (LOINC code), newest first, each result with the reference range its lab printed and the lab stream it came from. Results from different labs are separate rows, never averaged. Host-local — raw lab rows never egress.

Every reading is computed by the statistical engine (`analysis/statistical/labs.py`): `band` places each result against **its own lab's** range (`below` / `within` / `above` / `no_range` / `censored`; `band_fraction` is 0 at the low bound, 1 at the high bound); `assessment` compares the latest result with the previous one (withheld, with a reason, when a value is a `<`/`>` limit or the units differ) and with the person's earlier range; `gap_count` counts pairs of results from different labs within 14 days.
```json
{ "markers": [{ "loinc": "2276-4", "metric_id": "loinc:2276-4", "name": "Ferritin",
  "unit": "ng/mL", "display_unit": "ng/mL", "result_count": 1, "lab_count": 1,
  "first_specimen_at": "2026-09-08T05:50:00Z", "last_specimen_at": "2026-09-08T05:50:00Z",
  "results": [{ "id": "…", "specimen_at": "2026-09-08T05:50:00Z", "date_only": false,
    "value": 24.0, "comparator": null, "unit": "ng/mL", "display_unit": "ng/mL",
    "reference_low": 30.0, "reference_high": 400.0, "lab": "Northfield Diagnostics",
    "stream_id": "…", "source_plugin_id": "labs-csv", "panel": "Iron studies",
    "quality_flags": [], "band": "below", "band_fraction": -0.0162 }],
  "assessment": { "latest_band": "below", "previous_specimen_at": null,
    "previous_from_other_lab": false, "change": null, "change_pct": null, "direction": null,
    "change_withheld": "first result", "prior_count": 0, "prior_min": null, "prior_max": null,
    "versus_history": null, "outside_streak": 1 },
  "gap_count": 0, "related_metric_id": "vital.resting_heart_rate" }],
  "labs": [{ "stream_id": "…", "lab": "Northfield Diagnostics", "source_plugin_id": "labs-csv",
    "result_count": 1, "first_specimen_at": "2026-09-08T05:50:00Z",
    "last_specimen_at": "2026-09-08T05:50:00Z" }],
  "count": 1, "result_count": 1 }
```

### `GET /api/v2/labs/{loinc}` — keyed
One marker's results, oldest first, in the same shape as one `markers[]` entry above, plus:

- `gaps[]` — two labs that measured the marker within 14 days: both values, both band verdicts, the difference (`difference`, `difference_pct`, relative to the earlier result). Never a mean.
- `cross_match` — for markers with a paired wearable signal (ferritin → resting heart rate, hemoglobin → HRV SDNN): a Finding Card (`finding_type: "lab_wearable_cross_match"`) comparing the 30 days of that signal before each draw on **one** wearable stream, with coverage (21 of 30 days needed), effect size (Spearman ρ across 4+ draws, otherwise Cohen's d between the last two windows), confidence and limitations. When coverage is missing, `card` is `null` and `reason` says what is missing. `null` for markers without a pairing.

`422` when `{loinc}` is not a valid LOINC code (the check digit must match), `404` when there are no results for it.

### `GET /api/v2/year/{year}` — keyed
Year in Health: one calendar year of the record read as coverage, for one owner (`?owner=`, like the other person-scoped reads). Days are the person's analytical days (`/api/v2/settings/analytical-time`: time zone and day start); a daily total stamped at local midnight stays on its own day. The current year runs to today; `422` for a year that has not started, and for a year outside 1970-2200.

Every value comes from the statistical engine (`analysis/statistical/year.py`); nothing is narrated:

- `mask` and each `families[].mask` hold one character per day of the window (`1` data, `0` none). `gaps[]` (overall) and `families[].gaps[]` partition every `0` into runs, none filtered by length: `kind` is `before_first` (the record had not started), `inside`, `after_last` or `no_data`. `day_family_counts[]` counts the kinds of data recorded each day.
- `months[]` — twelve entries: days in the window, days with data, `coverage`, the families and `source_ids` seen that month, the sources first or last seen that month, and `confidence` (`ok`, `low` under half the days, `none`, `future`).
- `sources[]` — device streams with readings this year (all-source daily totals count as data but are not a device), each with its first and last day this year and its all-time first and last observation; `device_changes[]` lists `first_seen` / `last_seen` (a source silent for 14+ days before the end of the window).
- `headlines[]` — record counts (`days_recorded`, `sources`, `longest_gap`), then per-source medians (`basis: "median_one_source"`: `value` is p50, `low`/`high` p10/p90) for resting heart rate and daily steps. Two sources are never averaged; fewer than 7 days moves a source to `withheld[]`, under 30 days is `confidence: "low"`.
- `limitations[]` — codes with their facts (`time_basis`, `day_presence_only`, `partial_year`, `record_starts_late`, `no_data`, `device_labels`, `unattributed`, `derived_excluded`, `headline_thin`); the web view words them.

Cached per owner and year under the owner's last ingest time, so a sync shows on the next read.
```json
{ "year": 2026, "owner_id": "00000000-0000-0000-0000-000000000001", "time_zone": "UTC",
  "day_boundary": "04:00", "window_start": "2026-01-01", "window_end": "2026-11-06",
  "days_in_window": 310, "days_with_data": 303, "mask": "1111…", "day_family_counts": [3, 4, 3, …],
  "gaps": [{ "start": "2026-08-04", "end": "2026-08-10", "days": 7, "kind": "inside" }],
  "longest_inside_gap": 7,
  "months": [{ "month": 4, "days": 30, "days_with_data": 30, "coverage": 1.0,
               "families": ["heart", "sleep", "activity", "body"], "source_ids": ["…"],
               "first_seen_ids": ["…"], "last_seen_ids": [], "confidence": "ok" }],
  "families": [{ "id": "heart", "label": "Heart and vitals", "metric_ids": ["vital.heart_rate"],
                 "days_with_data": 301, "days_without_data": 9, "first_day": "2026-01-01",
                 "last_day": "2026-11-06", "mask": "1111…", "longest_inside_gap": 8,
                 "gaps": [{ "start": "2026-08-03", "end": "2026-08-10", "days": 8, "kind": "inside" }],
                 "confidence": "ok" }],
  "sources": [{ "stream_id": "…", "label": "Oura Ring", "source_plugin_id": "apple_health",
                "first_day": "2026-04-10", "last_day": "2026-11-06", "days_with_data": 202,
                "months": [4, 5, 6, 7, 8, 9, 10, 11], "families": ["heart"],
                "first_seen_at": "2026-04-10T06:30:00Z", "last_seen_at": "2026-11-06T06:30:00Z",
                "new_this_year": true, "stopped_this_year": false }],
  "device_changes": [{ "day": "2026-04-10", "kind": "first_seen", "stream_id": "…", "label": "Oura Ring" }],
  "headlines": [{ "id": "resting_heart_rate", "label": "Resting heart rate", "value": 54.0, "unit": "bpm",
                  "stream_id": "…", "source_label": "Oura Ring", "low": 52.0, "high": 56.0, "days": 202,
                  "of_days": null, "basis": "median_one_source", "confidence": "ok" }],
  "withheld": [], "limitations": [{ "code": "partial_year", "day": "2026-11-06", "count": null }],
  "confidence": "ok", "generated_at": "2026-11-07T02:00:00Z" }
```

### `GET /api/v2/intelligence` · `PUT /api/v2/intelligence` — keyed
The LLM-narrator ("Intelligence") settings. `GET` returns the current posture with **no secrets** (only `key_last4`); `managed_by_env` is true when deploy-time env config is still the effective source. `PUT` applies `mode` (off/local/cloud) + the primary provider/model (+ optional write-only `api_key`) + the fallback chain. The server classifies each route's trust zone; `PUT` does **not** grant cloud egress (see `/consent`).
```json
// GET response
{ "mode": "cloud", "managed_by_env": false, "env_provider": null,
  "allow_cloud_egress": true, "redact_cloud_prompts": true, "revision": 3,
  "consent": { "granted": true, "version": "2026-06", "at": "2026-06-09T00:00:00Z" },
  "primary": { "id": 1, "provider": "deepseek", "model": "deepseek/deepseek-chat",
               "destination": "cloud", "key_last4": "••••abcd", "enabled": true },
  "fallback": [ { "priority": 0, "connection_id": 2, "provider": "openrouter",
                  "model": "openrouter/openai/gpt-oss-120b:free", "destination": "cloud" } ] }
// PUT body
{ "mode": "cloud", "primary": { "provider": "deepseek", "model": "deepseek/deepseek-chat",
  "api_key": "sk-…" }, "redact_cloud_prompts": true, "fallback": [] }
```

### `POST /api/v2/intelligence/consent` — keyed
The separate consent step: grant or revoke the cloud-egress opt-in. `mode=cloud` alone never sends anything until consent is granted here (409 if granted before a cloud provider is configured).
```json
{ "granted": true, "consent_version": "2026-06", "consent_text_hash": null }
```

### `POST /api/v2/intelligence/test-connection` — keyed
Verify a provider key works before consent — an SSRF-guarded one-token probe carrying no health data. Test a stored connection by `connection_id`, or an ad-hoc `{provider, model, base_url?, api_key?}`. Audited as `provider_healthcheck`.
```json
{ "ok": true, "destination": "cloud", "model": "deepseek/deepseek-chat", "latency_ms": 412, "error": null }
```

### `GET /api/v2/intelligence/detect-local` — keyed
Probe the known local Ollama endpoints (the bundled sidecar / host) so the UI can auto-fill "Local". No egress, no health data.
```json
{ "candidates": [ { "url": "http://ollama:11434", "reachable": true, "models": ["llama3.1:8b"] },
                  { "url": "http://host.docker.internal:11434", "reachable": false, "models": [] } ] }
```

### `GET /api/v2/owners` — admin key
Who this Observatory holds data for: the default owner first (`label: null`), then one entry per participant (migration 029). `active` is false once every key of that person is revoked; their data stays. Participant keys get 403. The web shell shows its participant switcher only when `count` is above 1.

```json
{ "count": 2,
  "owners": [ { "id": "00000000-0000-0000-0000-000000000001", "label": null, "is_default": true,
                "active": true, "scopes": [], "created_at": null, "last_ingest_at": "2026-11-02T08:10:00Z" },
              { "id": "7d0c4f8e-2b6a-4a51-9a7e-0d6a3c2b1f00", "label": "Alice", "is_default": false,
                "active": true, "scopes": ["ingest"], "created_at": "2026-11-01T09:00:00Z",
                "last_ingest_at": "2026-11-02T07:55:00Z" } ] }
```

The owner-scoped reads (`/api/v2/metrics/{metric_id}/series`, `/api/v2/metrics/{metric_id}/daily`, `/api/v2/series`, `/api/v2/export/metrics`, `/api/v2/export`, `/api/v2/sources`, `/api/v2/devices`, `/api/v2/streams`, `/api/v2/streams/{stream_id}`, `/api/v2/readiness`) take an optional `owner=<uuid>` query parameter: the admin key may name any owner (default: the default owner), a participant `read` key only its own (403 otherwise), and a malformed value is 422.

A `read` key minted for the primary person (`healthsave mcp key`, used by the MCP server in `docs/mcp.md`) reads the same owner-scoped routes for the default owner, plus `GET /api/v2/insights/findings`, `GET /api/v2/insights/correlations`, `GET /api/v2/labs`, `GET /api/v2/labs/{loinc}` and `GET /api/v2/settings/analytical-time`. A participant's `read` key gets 403 on those, and no `read` key may call any route that writes.

### `GET /api/v2/readiness` — keyed
Per-metric data sufficiency (is there enough history to run anomaly/trend analysis). Drives the dashboard "what can I analyze yet" view.
```json
{ "as_of": "2026-06-08T20:00:00Z", "last_observation_at": "...", "last_ingested_at": "...",
  "sources": [ { "source_plugin_id": "apple_healthkit", "observation_count": 123456, "last_ingested_at": "..." } ],
  "metrics": [ { "metric_id": "vital.heart_rate", "display_name": "Heart Rate", "category": "vital",
    "observation_count": 2964878, "days_with_data": 280,
    "first_observation_at": "...", "last_observation_at": "...",
    "analyzable": { "anomaly_detection": { "is_sufficient": true, "missing": null, "days_until_sufficient": 0 },
                    "trend_analysis":   { "is_sufficient": true, "missing": null, "days_until_sufficient": 0 } } } ],
  "summary": { "metrics_with_data": 12 } }
```

### `GET /api/v2/setup/diagnostics` — open
Self-describing setup helper (endpoint map + whether auth is required). Used by the iOS setup flow to validate a server URL/port.
```json
{ "service": "health-data-hub", "kind": "datahub", "status": "ok", "auth_required": true,
  "health_endpoint": "/api/health", "status_endpoint": "/api/apple/status",
  "ingest_endpoint": "/api/apple/batch", "v2_ingest_endpoint": "/api/v2/apple/batch",
  "coverage_endpoint": "/api/v2/sync/coverage", "anomalies_endpoint": "/api/v2/sync/anomalies",
  "packed_readings": true, "grafana_required": false, "wrong_port_hint": "..." }
```

### `GET /api/v2/export` · `GET /api/v2/export/metrics` — keyed
Bulk export. `export/metrics` lists exportable metrics + counts/ranges; `export` streams rows. **Query:** `metric` (a name from `export/metrics`, such as `heart_rate`, not the dotted id), `format` (`json` or `csv`), `limit` (clamped to 100k), time filters. Example: `/api/v2/export?metric=heart_rate&format=csv&limit=5`.
```json
// GET /api/v2/export/metrics
[ { "metric": "heart_rate", "display_name": "Heart Rate", "count": 2964878,
    "oldest": "...", "newest": "..." } ]
```

### Sync verification — keyed
The "honest accounting" surface: how much the app sent vs what was accepted/inserted/deduped.

- `GET /api/v2/sync/coverage` — per-metric received/accepted/inserted/deduped + destination row counts.
- `GET /api/v2/sync/runs/latest` — the most recent sync run summary.
- `GET /api/v2/sync/runs/{sync_run_id}` — one run, with per-metric breakdown + verification level.
- `PUT /api/v2/sync/runs/{sync_run_id}/summary` — the client's closing summary for a run (iOS 1.8.0+; counts + metric names only, never values). This is what lets a run that had NOTHING to send still become `runs/latest` instead of the server repeating the previous run; `runs/latest` and `runs/{id}` answer with `evidence: delivery_receipts | run_summary | delivery_receipts+run_summary` and a `run_summary` object. Optional for third-party servers — the app treats 404/405 as unsupported.
- `GET /api/v2/sync/anomalies` — overlapping/concurrent-run detection.

```json
// GET /api/v2/sync/runs/latest
{ "sync_run_id": "4d8b…", "started_at": "...", "completed_at": "...", "status": "ok",
  "batches_seen": 42, "batches_processed": 42, "batches_empty": 0, "batches_failed": 0,
  "records_received": 5120, "records_accepted": 5120,
  "records_inserted_new": 1903, "records_deduped_existing": 3217, "records_skipped": 0,
  "metrics": ["vital.heart_rate", "vital.hrv"],
  "sample_window": { "min_sample_time": "...", "max_sample_time": "..." },
  "latest_sample_time": "2026-06-08T20:17:39Z" }
```
```json
// PUT /api/v2/sync/runs/{sync_run_id}/summary  →  { "status": "ok", "sync_run_id": "…", "recorded": true, "received_at": "…", "updated_at": "…" }
{ "schema_version": 1, "outcome": "completed", "delivery": "none", "records_sent": 0,
  "metrics_checked": ["heart_rate", "sleep_analysis", "step_count"], "metrics_with_changes": [],
  "trigger": "observer", "intent": "latest_changes",
  "client_platform": "ios", "client_app_version": "1.8.0",
  "started_at": "2026-01-01T06:20:00.000Z", "completed_at": "2026-01-01T06:20:04.000Z" }
```
```json
// GET /api/v2/sync/coverage  (summary + per-metric[])
{ "status": "ok",
  "summary": { "metrics_seen": 12, "batches_seen": 42, "records_received": 5120,
               "records_accepted": 5120, "records_inserted_new": 1903,
               "records_deduped_existing": 3217, "records_skipped": 0 },
  "metrics": [ { "metric": "vital.heart_rate", "batches_seen": 8, "records_received": 1900,
                 "records_inserted_new": 900, "records_deduped_existing": 1000,
                 "storage_result_level": "ok", "newest_receipt_at": "...",
                 "receipt_sample_window": { "min_sample_time": "...", "max_sample_time": "..." },
                 "destination_row_count": 2964878 } ] }
```

### AI insights (v2) — keyed
- `GET /api/v2/insights/latest` — current daily briefing + weekly summary (`null` until generated), plus `runs.{daily_briefing,weekly_summary}` — the last narrator attempt per job as `{ status, error, at, completed_at, provider }` (`null` if that job never ran), so a missing brief is distinguishable from a failed one.
- `GET /api/v2/insights/findings` — structured findings from the statistical engine (the analyst's evidence).
- `GET /api/v2/insights/correlations` — discovered metric correlations.
- `POST /api/v2/insights/trigger` — request a run. **Body:** `{ "type": "correlation_analysis" | "recovery_check" | "daily_briefing" | "weekly_summary" }` (the briefing types regenerate the brief — findings plus narration).

```json
// GET /api/v2/insights/findings
{ "findings": [ { "id": 1, "finding_type": "recovery_score", "metric": "recovery", "severity": "info",
    "structured_data": { "score": 71, "method": "supplement_v2_available_weight", "formula_version": 2,
      "signals_available": ["hrv", "resting_heart_rate", "respiratory_rate"],
      "missing_inputs": ["temperature", "sleep_efficiency"],
      "input_count": 3, "input_total": 5, "available_weight": 0.65, "evidence_level": "partial",
      "contributors": { "hrv_vs_baseline_pct": 4.0, "rhr_vs_baseline_pct": -2.0,
                        "respiratory_rate_vs_baseline_pct": 0.0, "temperature_deviation_c": null,
                        "sleep_efficiency": null } },
    "created_at": "2026-06-08T07:05:00Z" } ],
  "count": 1 }
```

The recovery score uses heart rate variability, resting heart rate, respiratory rate and temperature, and needs three of the four. Sleep is not part of it: `sleep_efficiency` is always `null` and always listed in `missing_inputs`.

---

## 4. Insights — v1 (FROZEN, keyed) · caller: iOS app + legacy clients

Typed responses (schemas in the OpenAPI lock):
- `GET /api/insights/latest` → `InsightsLatestResponse` (example below)
- `GET /api/insights/daily` → `DailyBriefingResponse`
- `GET /api/insights/weekly` → `WeeklySummaryResponse`
- `GET /api/insights/anomalies` → `AnomaliesListResponse`
- `GET /api/insights/trends` → `TrendsListResponse`
- `GET /api/insights/runs` → `RunsListResponse`
- `POST /api/insights/trigger` → `TriggerResponse`

```json
// GET /api/insights/latest -> InsightsLatestResponse
{ "daily_briefing": { "id": 10, "date": "2026-06-08", "narrative": "…",
      "findings": [ { "id": 1, "finding_type": "anomaly", "metric": "vital.hrv",
                      "severity": "warn", "structured_data": {}, "created_at": "…" } ],
      "created_at": "…" },
  "weekly_summary": { "id": 3, "week_start": "2026-06-01", "week_end": "2026-06-07",
                      "narrative": "…", "findings": [], "created_at": "…" },
  "recent_findings": [] }
```
```json
// GET /api/insights/trends -> TrendsListResponse
{ "count": 1, "trends": [ { "metric": "vital.resting_heart_rate", "direction": "down",
    "slope": -0.3, "p_value": 0.02, "confidence": "high", "period_days": 30 } ] }
// POST /api/insights/trigger  body {"type":"daily"} -> TriggerResponse
{ "status": "queued", "run_id": 41, "run_type": "daily", "message": null }
```
Other typed shapes: `AnomaliesListResponse {count, anomalies[{id,metric,severity,direction,magnitude,detected_at,context}]}`, `DailyBriefingResponse`, `WeeklySummaryResponse`, `RunsListResponse {count, runs[{id,job_kind,status,attempt,started_at,ended_at,error,triggered_by}]}`.

---

## 5. Experiments & agents — v2 (keyed) · caller: dashboard / power users

**Experiments** (n-of-1 self-experiments):
- `GET /api/v2/experiments` → `{count, experiments[ExperimentView]}`
- `POST /api/v2/experiments` — body `CreateExperimentRequest {lever_metric_id*, outcome_metric_id*, hypothesis, design, block_days, start_date}`
- `GET /api/v2/experiments/candidates` → `{candidates, count, testable_count}`
- `GET /api/v2/experiments/{experiment_id}` · `POST /api/v2/experiments/{experiment_id}/abandon` · `POST /api/v2/experiments/{experiment_id}/analyze` → `ExperimentView`

```json
// ExperimentView (abridged)
{ "id": "exp_…", "status": "running", "hypothesis": "…", "design": "AB",
  "lever": "Caffeine", "lever_metric_id": "intake.caffeine_mg",
  "outcome": "Sleep efficiency", "outcome_metric_id": "sleep.efficiency",
  "block_days": 7, "start_date": "2026-06-01", "created_at": "…",
  "calendar": [ { "index": 0, "label": "A", "start": "…", "end": "…" } ],
  "progress": { "day_index": 4, "total_days": 14, "days_remaining": 10, "pct": 28.5,
                "current_phase": "A", "is_complete": false },
  "results": {} }
```

**Habit tests** (one habit in your own words, 32 days, one answer; how it works: `docs/habit-tests.md`):
- `GET /api/v2/habit-tests` → `{tests[HabitTestView], count}`. A view holds the sides up to today, never the days to come; `answer` and `result` stay `null` until the test is over.
- `GET /api/v2/habit-tests/choices` → `{choices[{metric_id, days, enough, could_find}], days_needed, days_looked_at}`
- `POST /api/v2/habit-tests` — body `{habit*, label_with*, label_without*, outcome_metric_id*}` → `201 HabitTestView`; `409` while another test runs, `422` when the result has too few days
- `POST /api/v2/habit-tests/{experiment_id}/stop` → `HabitTestView`; a stopped test gives no answer
- `PUT /api/v2/habit-tests/{experiment_id}/missed-days/{day}` · `DELETE /api/v2/habit-tests/{experiment_id}/missed-days/{day}` → `HabitTestView`; marks a day as not managed, or takes the mark back
- A habit test also appears in `GET /api/v2/experiments` with `lever_metric_id` `habit.own`; its `/analyze` answers `409`.

**Agents** (proposed actions awaiting a human decision):
- `GET /api/v2/agents/proposals` → `{count, undecided_only, proposals[ProposalView]}`
- `POST /api/v2/agents/proposals/{proposal_id}/decide` — body `DecideRequest {decision*, rationale}` → `DecideResponse {proposal_id, decision, decided_by, decision_id}`

---

## 6. Webhooks

### `POST /api/v2/sources/whoop/webhook` · caller: Whoop
Inbound Whoop events. Verifies `base64(HMAC-SHA256(secret, ts + raw_body))` against `X-WHOOP-Signature` (constant-time). `X-WHOOP-Signature-Timestamp` (milliseconds since the epoch) must be within 5 minutes of the server clock either way, else `401`. The same signed delivery sent again inside that window answers `200` with `result.duplicate: 1` and is not applied twice. Unset secret → warn + allow (unconfigured no-op).

---

## 7. Identity — Source / Device / Stream (v2, keyed) · caller: dashboard / HA setup

The identity model, **typed** (R2). Populated as batches arrive (the ingest path upserts each batch's origins, fail-soft). Stream ids are **stable deterministic UUIDs** — Home Assistant keys entities on them.

- `GET /api/v2/sources` — integrations data entered through.
- `GET /api/v2/devices` — distinct emitters (derived from streams).
| **HealthSave iOS app** | `POST /api/apple/batch`, `POST /api/v2/apple/batch` (1.7.2+, default), `GET /api/apple/status`, `GET /api/health`, `GET /api/v2/setup/diagnostics`, `GET /api/v2/sync/*`, `GET /api/insights/*`; iOS 1.7.2+ picks v1 vs v2 per build (`Config.v2BatchEndpoint`) and falls back to v1 on 404/405 |
- `GET /api/v2/streams/{stream_id}` — one stream (`404` if unknown).
- `POST /api/v2/device-identity-links` — operator-confirmed direct-vendor → relayed-stream link for session fusion. Accepts only `confirmed` links with `medium` or `strong` confidence.
- `POST /api/v2/device-identity-links/session-reconciliations` — operator-triggered session fusion over confirmed device identity links. Accepts `limit` (1–1000, default 100) and returns counts only.

All three list endpoints take optional **`limit`** (1–1000) + **`offset`** pagination; omitted = full list, unchanged. When paginating, the additive `total` field carries the full row count (`count` = page size). Ordering is part of the contract: sources by `plugin_id`, streams by `last_seen_at` DESC, devices by `device_label`.

```json
// GET /api/v2/sources
{ "count": 1, "total": 1, "sources": [ { "id": "f0…", "plugin_id": "apple-healthkit-ios",
    "display_name": "apple-healthkit-ios", "first_seen_at": "…", "last_seen_at": "…" } ] }
// GET /api/v2/streams
{ "count": 2, "total": 2, "streams": [ { "id": "9e…", "source_plugin_id": "apple-healthkit-ios",
    "origin_key": "apple watch", "device_label": "Apple Watch",
    "first_seen_at": "…", "last_seen_at": "…" } ] }
// GET /api/v2/devices
{ "count": 2, "total": 2, "devices": [ { "device_label": "Apple Watch", "stream_count": 1,
"first_seen_at": "…", "last_seen_at": "…" } ] }

// POST /api/v2/device-identity-links
{ "direct_stream_id": "3de17cc1-a369-5a9b-92ac-01c75e85d8dc",
  "relayed_stream_id": "1a506ee4-3143-5bf0-a11e-4537f8c5635b",
  "confidence": "strong",
  "evidence": { "vendor_family": "polar",
    "provider_subject_id": "polar-user-10579",
    "reason": "operator confirmed same physical device" } }
// POST /api/v2/device-identity-links/session-reconciliations?limit=25
{ "matched_pairs": 2, "assigned": 1, "rejected": 1 }
```

### `GET /api/v2/insights/narratives` — keyed
Narrative history, newest first — the brief card's "previous briefs". **Query:** optional `type` (`daily_briefing` / `weekly_summary`), `limit` (1–100, default 20).
```json
{ "narratives": [ { "insight_type": "weekly_summary",
    "narrative": "Recovery dipped midweek …", "created_at": "2026-06-08T07:00:00Z" } ],
  "count": 1 }
```

### `GET /api/v2/changes` — keyed
Cheap change fingerprint for near-real-time UIs: latest ingest, latest sync run, latest narrative. `version_token` doubles as an **ETag** — poll with `If-None-Match` and an unchanged state answers `304` with no body. The dashboard polls this (~30s) and refreshes on change; SSE remains the documented upgrade path if sub-5s latency is ever needed.
```json
{ "last_ingested_at": "2026-06-10T08:00:00Z",
  "latest_sync_run": { "sync_run_id": "…", "last_seen_at": "…" },
  "last_narrative_at": "2026-06-10T07:45:00Z",
  "version_token": "\"3f9c…\"" }
```

### `GET /api/v2/receipts` — keyed
The Local Vault's inspectable chain of custody: the stored intelligence audit trail (settings changes, consent grants, credential rotations, provider healthchecks — every event that could change what leaves the host) plus ingest freshness. **Query:** `limit` (1–500, default 50). On a DB that predates migration 017 the events list reports `events_unavailable: true` instead of silently showing empty.
```json
{ "events_unavailable": false, "count": 1,
  "events": [ { "id": 1, "actor": "user", "event_type": "consent_granted",
                "before_revision": 1, "after_revision": 2,
                "metadata": { "version": "2026-06" }, "created_at": "…" } ],
  "ingest": { "sources": [ { "source_plugin_id": "apple_healthsave", "last_ingested_at": "…" } ],
              "latest_sync_run": { "sync_run_id": "…" } } }
```

---

## Who calls what (quick matrix)

| Caller | Endpoints |
|---|---|
| **HealthSave iOS app** | `POST /api/apple/batch`, `GET /api/apple/status`, `GET /api/health`, `GET /api/v2/setup/diagnostics`, `GET /api/v2/sync/*`, `GET /api/insights/*` |
| **Home Assistant bridge** (`homeassistant_mqtt`) | **Does not call the API** — reads the DB directly via a storage repository and publishes to MQTT. (R3: will key HA entities on canonical stream UUIDs.) |
| **Dashboard (apps/web "Private Observatory")** | `GET /api/v2/{meta,metrics,metrics/{id}/series,metrics/{id}/daily,readiness,privacy,insights/*,sync/*,experiments,agents/proposals}` |
| **Grafana** | direct DB (not the API) |
| **Worker / scheduler** | internal (writes findings consumed via `/api/v2/insights/*`) |
| **Operator** | `GET /ready`, `GET /api/v2/setup/diagnostics`, `GET /api/v2/sync/coverage`, `GET /metrics` |
| **Whoop** | `POST /api/v2/sources/whoop/webhook` |


## Private genetic evidence

Admin-only, primary-person uploads and immutable local ClinVar evidence.
See [the workflow](docs/capture/genetic-evidence.md) and [request details](API.md#private-genetic-evidence-v2).

| Method | Path | Purpose |
|---|---|---|
| GET, POST | `/api/v2/genetics` | List documents or import a private genotype file |
| GET, POST | `/api/v2/genetics/reference` | Read reference status or confirm a public reference update |
| GET, DELETE | `/api/v2/genetics/{document_id}` | Read a document or confirm deletion of all its versions |
| GET, DELETE | `/api/v2/genetics/{document_id}/original` | Download or remove the optional retained original |
| POST | `/api/v2/genetics/{document_id}/reanalyze` | Reanalyze a retained file using the installed reference |
| GET | `/api/v2/genetics/{document_id}/reports/{report_id}` | Read an immutable saved report |
