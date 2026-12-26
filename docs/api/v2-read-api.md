# v2 read API (evolving)

The `/api/v2/` plane is **your private read API** — the agent-consumable JSON surface your own scripts, notebooks, and dashboards query locally, without handing your data to a third-party API vendor. It is what the Observatory web app reads today, and it is the contract the local MCP server speaks so your own AI client can query your body data ([Give your AI a body](../mcp.md)).

> **Status: evolving — not frozen.** Unlike the [v1 ingest contract](v1-apple-contract.md), the v2 read plane is under active development; request and response shapes may change between releases. Treat it as pre-stable and pin to a backend version when scripting against it.

This page is the orientation map. For payload-level request/response examples on every endpoint, see [`API_REFERENCE.md`](../../API_REFERENCE.md).

## Auth and versioning

Most v2 endpoints are **keyed** — send the `X-API-Key` header when `API_KEY` is set (see [API overview](index.md#authentication)). A few are **open** because they expose no health data: `/api/v2/meta`, `/api/v2/setup/diagnostics`, and `/api/v2/metrics` (the static catalog). The Whoop webhook authenticates by HMAC signature instead.

Check `GET /api/v2/meta` first — it reports the installed release (`observatory`) and the running backend's version axes (`api_contract`, `ontology`, `normalizer`, `fusion_policy`) so a client can detect contract drift before relying on a shape.

## People (participant keys)

An Observatory can hold several people: the primary person plus one owner per participant key
(`healthsave participants add`, see [Participants](../operations/participants.md)).

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET /api/v2/owners` | admin key | The default owner first (`label: null`), then each participant: `label`, `active`, live `scopes`, `last_ingest_at` |

The series, export, identity (`/sources`, `/devices`, `/streams`, `/streams/{stream_id}`) and
`/readiness` reads take an optional `owner=<uuid>`. The admin key may name any owner and defaults to the
default owner; a participant `read` key may name only its own (`403` otherwise); a malformed value is
`422`. Every other route answers for the primary person and is admin-only (`403` for participant keys).

## Metrics and time series

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET /api/v2/metrics` | open | List available canonical metrics (static catalog; ids are dotted, e.g. `vital.heart_rate`) |
| `GET /api/v2/metrics/{metric_id}/series` | key | Time series for one metric (`range`, e.g. `7d`, or `start`/`end`) |
| `GET /api/v2/series` | key | Batch time series for many metrics (`ids=` comma list, max 24; unknown ids return per-item errors) |

The series endpoints return points tagged with `source_id`, `unit`, optional `confidence`, and `interval_end`. `t` is the interval start. For categorical observations such as `sleep.stage`, `value: null` is intentional: `code` carries the category and `interval_end - t` is the recorded duration. The same contract feeds the web dashboard and local LLM narrator.

## Insights and readiness

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET /api/v2/insights/latest` | key | Latest daily-briefing + weekly-summary narratives, plus the last narrator run status per job (`runs.{daily_briefing,weekly_summary}` = `{ status, error, at, completed_at, provider }`), and which checks run by themselves (`checks.{anomaly_check,recovery_check,trend_analysis,correlation_analysis,daily_briefing,weekly_summary}` = `{ enabled, cron, after_sync }`) |
| `GET /api/v2/insights/findings` | key | Structured findings from the statistical engine (the evidence behind a briefing) |
| `GET /api/v2/insights/narratives` | key | Narrative history, newest first (`type=daily_briefing\|weekly_summary`, `limit=`) |
| `GET /api/v2/insights/correlations` | key | Recent cross-metric correlation findings |
| `POST /api/v2/insights/trigger` | key | Run an analysis job on demand (body `{ "type": "correlation_analysis" | "recovery_check" | "daily_briefing" | "weekly_summary" }`). `409`: this job is switched off in the server's settings; `status: "skipped"`: it ran and had nothing to store. While the same job is already running, the request waits for it |
| `GET /api/v2/readiness` | key | Per-metric data sufficiency — is there enough history to run anomaly/trend analysis |

Findings are computed by a deterministic statistical engine; the local LLM only narrates them. See [How the AI analysis works](../operations/local-llm.md) for the two-brain split.

## Identity — Source / Device / Stream

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET /api/v2/sources` | key | Source integrations (the path data entered through; optional `limit`/`offset`) |
| `GET /api/v2/devices` | key | Distinct device emitters (derived from streams; optional `limit`/`offset`) |
| `GET /api/v2/streams` | key | Source-device streams with stable deterministic UUIDs (optional `limit`/`offset`) |
| `GET /api/v2/streams/{stream_id}` | key | One stream (`404` if unknown) |
| `GET /api/v2/changes` | key | Cheap change fingerprint with ETag/`304` semantics (dashboard live poll) |
| `GET /api/v2/receipts` | key | Intelligence audit trail + ingest freshness (chain-of-custody proof) |

A *stream* is the join of "this device, via this integration" — the same band over HealthKit versus a direct poll is two streams. Stream UUIDs are stable, so Home Assistant and other consumers can key entities on them without fragmenting when you add devices.

## Labs

Blood test results imported with `healthsave labs import` (see
[Blood test results (CSV)](../capture/labs-csv.md)). Every result keeps the
reference range its lab printed and the lab stream it came from; results from
different labs are never averaged.

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET /api/v2/labs` | key | Every marker (LOINC) with its results, plus the labs that sent them |
| `GET /api/v2/labs/{loinc}` | key | One marker's results, oldest first (`422` malformed LOINC, `404` none) |

## Year in Health

One calendar year of the record, read as coverage, for one person (`?owner=`).
Days follow the analytical-time setting (time zone and day start). Every day
without data is in a gap run; headline numbers are per source and never
averaged across sources. The web dashboard draws it at `/year/<year>`, with a
share card at `/year/<year>/card` that carries no personal numbers unless the
person adds them. Field detail: [API_REFERENCE.md](../../API_REFERENCE.md).

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET /api/v2/year/{year}` | key | Months, sources per month, device changes, every gap per kind of data, per-source headline numbers, limitation codes (`422` for a year that has not started) |

## Health Age

`POST /api/v2/health-age` reads the last 90 complete days of the selected owner's synced Apple Health data. Send `age` in the JSON body. An optional `time_zone` selects the matching iPhone calendar. `GET /api/v2/health-age/time-zone` returns the selected person's setting, then the household setting or UTC if neither is saved. Include `steps`, `sleep_hours` or `cardio_minutes` in the body for a separate what-if estimate. Participant read keys can read their own records.

HealthSave can carry `writerBundleId` on v2 resting heart-rate and sleep samples. Unrecognized IDs are ignored without rejecting readings. A partial sync can produce a different estimate from the iPhone. Without a writer ID the server groups samples by normalized source name within the owner and metric and sets `used_source_names`. A single known writer can continue the same history. For overlapping sleep or multiple resting rates on one day, the server compares one source with two. A single watch can write a sleep block and its stages, or update a resting rate later in the day. The server cannot recover device identity from names alone.

A tied source ranking, a sustained change to a different range of daily values or alternating watches can give another plausible history. When a name substitutes for a writer ID, the server checks those histories with the same calculation, including rest days. It withholds the estimate if a competing history lacks enough days or could shift it by more than half a year. This check cannot detect every change of watch. When resting rate is withheld, weekly cardio is also unavailable because those dates count toward the weekly average.

`daily_totals_need_backfill` identifies history that needs step or exercise totals aligned to the selected calendar. `cardio_sync_coverage` reports whether the latest eligible iPhone sync planned to include Activity, workouts and heart rate. An omission withholds the estimate. Coverage stays unverified when there is no eligible plan.

## Experiments and agents

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET, POST /api/v2/experiments` | key | List / create n-of-1 self-experiments |
| `GET /api/v2/experiments/candidates` | key | Suggested experiments |
| `GET /api/v2/experiments/{experiment_id}` | key | One experiment |
| `POST /api/v2/experiments/{experiment_id}/analyze` | key | Analyze an experiment's result |
| `POST /api/v2/experiments/{experiment_id}/abandon` | key | Abandon an experiment |
| `GET, POST /api/v2/habit-tests` | key | List / start a fair test of one habit in your own words (`409` while another one runs) |
| `GET /api/v2/habit-tests/choices` | key | Results a habit test can measure, and the difference each could find |
| `POST /api/v2/habit-tests/{experiment_id}/stop` | key | Stop a habit test; it gives no answer |
| `PUT, DELETE /api/v2/habit-tests/{experiment_id}/missed-days/{day}` | key | Mark a day "I did not manage it", or take the mark back |
| `GET /api/v2/agents/proposals` | key | Pending agent action proposals |
| `POST /api/v2/agents/proposals/{proposal_id}/decide` | key | Approve / reject a proposal |

The agents surface is human-in-the-loop by design: an agent proposes an action, a person decides.

## Sync receipts

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET /api/v2/sync/runs/latest` | key | Most recent sync-run summary |
| `GET /api/v2/sync/runs/{sync_run_id}` | key | Per-run delivery-receipt summary + per-metric breakdown |
| `GET /api/v2/sync/coverage` | key | Per-metric receipt-vs-destination freshness |
| `GET /api/v2/sync/anomalies` | key | Overlapping / concurrent sync-run detection |

These prove a sync reached the backend and separate delivery-receipt time from sample-window freshness — with honest accounting that never counts aggregation rollups or in-batch dedup as "rejected." Details in [`API.md`](../../API.md).

## Export

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET /api/v2/export/metrics` | key | List exportable metrics with counts + date ranges |
| `GET /api/v2/export` | key | Export one metric (or `all`) as JSON or CSV (`limit` clamped to 100k) |

## Privacy and egress

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET /api/v2/privacy` | key | The egress policy + audit: what derived data may leave the host. `briefs_enabled` is `false` when both brief jobs are switched off: then no prompt is built, whatever `provider` says |

This makes the trust boundary inspectable. By default `raw_observations_leave_host` is `false`, cloud egress is off, and on-device prompt redaction is on — the moat, made queryable.

## Messages

What this server sends to its person: a weekly note, a reminder when the phone stops sending, a line when a habit test changes sides.

| Route | Auth | What it does |
|---|---|---|
| `GET /api/v2/messages` | admin key | Where messages go (kind and masked tail only), which of the three are on, when the next note is due, the last one delivered, and a failed one with the service's answer |
| `PUT /api/v2/messages` | admin key | Save the choices, and a new destination when one is given |
| `DELETE /api/v2/messages/destination` | admin key | Forget the destination; nothing is sent after that |
| `POST /api/v2/messages/test` | admin key | Send one test; the service's answer is passed on. One in 10 seconds |
| `GET /api/v2/messages/preview` | admin key | The weekly note as it would go out today; needs no setup |

## Webhooks

| Endpoint | Auth | Purpose |
|---|---|---|
| `POST /api/v2/sources/whoop/webhook` | HMAC | Whoop push webhook; authenticity via `X-WHOOP-Signature` (not `X-API-Key`) |

## MCP server

`healthsave mcp` connects your own AI client (Claude Code, Claude Desktop, any MCP
client) to this API through a read-only MCP server that sits on top of these
endpoints. It sends only `GET` requests, returns per-day, per-night and per-month
summaries rather than raw rows, and talks to the configured server only. Its key is a
read key minted for the primary person (`healthsave mcp key`): it reads the
owner-scoped routes plus findings, lab results and the time setting, and every
route that writes answers it `403`. See [Give your AI a body](../mcp.md).
