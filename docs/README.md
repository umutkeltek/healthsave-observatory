# HealthSave Observatory Documentation

HealthSave Observatory is a self-hosted private body observatory. It brings health data into a canonical record you own, compares changes against your own baseline, computes evidence-linked findings, and lets your tools query or route selected signals.

Raw data stays on your hardware unless you enable an egress route. Apple Health through the HealthSave iOS app is the most polished shipped capture path today. Other sources resolve into the same canonical model.

New here? Start with [Zero To Ready](zero-to-ready.md), then [Connect HealthSave](connect-healthsave.md).

## Start

- [Overview](overview.md) - what ships today and how health data moves through sources, storage, surfaces, and routes.
- [Zero To Ready](zero-to-ready.md) - clean-machine path from install to iOS sync, web, Grafana, optional AI, and Home Assistant.
- [Quick Start](quick-start.md) - shorter install path and core commands.
- [Connect HealthSave](connect-healthsave.md) - pair the iOS app with the self-hosted backend.

## Guides

- [Apple Health in Home Assistant](guides/apple-health-home-assistant.md) - three ways compared, then the short steps, with a dashboard and automations.
- [Apple Health in Grafana](guides/apple-health-grafana.md) - from nothing, or with the Grafana you already have.
- [Apple Health by API or webhook](guides/apple-health-api-webhook.md) - read your data from your own server, or have the app post it to a program you write.
- [Example: a small webhook receiver](../examples/webhook-receiver/README.md) - one Python file that takes what the app sends and passes it on, without Observatory.
- [Apple Health without a cloud](guides/apple-health-without-a-cloud.md) - every way to take the data out, where it goes, and what the server contacts.

## Concepts

- [Private body observatory](concepts/private-body-observatory.md) - product thesis: one owned longitudinal health record, local analysis, no diagnostic claims.
- [Source / Device / Stream](concepts/source-device-stream.md) - identity model for integrations, physical devices, and metric streams.
- [Canonical observations](concepts/canonical-observations.md) - append-only raw readings, typed values, provenance, and read-time fusion.
- [Privacy & egress boundary](concepts/privacy-and-egress.md) - default-deny egress, local narration, and opt-in redacted cloud paths.

## Capture

- [Capture overview](capture/index.md) - source status across Apple Health, Android Health Connect, wearable plugins, importers, and planned webhook ingest.
- [Apple Health](capture/apple-health.md) - how HealthSave iOS pushes HealthKit metrics into the frozen v1 ingest contract.
- [Health Auto Export](capture/health-auto-export.md) - take in what this other iPhone app sends, with the exact settings.
- [Plugins: Whoop & Amazfit](capture/plugins-whoop-amazfit.md) - early direct plugin architecture and OAuth token storage.
- [Importers: Garmin & Samsung](capture/importers-garmin-samsung.md) - file/importer path into the same canonical model.
- [Private genetic evidence](capture/genetic-evidence.md) - local ClinVar matching, source review, immutable reports and data controls.
- [Blood test results (CSV)](capture/labs-csv.md) - import lab results with the lab's own reference ranges, kept per lab and never averaged.
- [Android Health Connect](capture/android-health-connect.md) - connect HealthSave for Android, which needs an https:// address.
- [Webhook roadmap](capture/roadmap-android-webhooks.md) - planned generic signed ingest.

## API

- [API overview](api/index.md) - stable v1 ingest versus evolving v2 read/query APIs.
- [v1 Apple contract](api/v1-apple-contract.md) - frozen app compatibility contract.
- [v2 read API](api/v2-read-api.md) - private read plane for scripts, dashboards, and the MCP server.
- [Give your AI a body (MCP)](mcp.md) - one setup line lets Claude Code or Claude Desktop read your record; read-only, summaries only.

## Surfaces

- [Observatory web](surfaces/observatory-web.md) - primary product UX.
- [Grafana](surfaces/grafana.md) - bundled SQL-backed power-user dashboard.
- [Web vs Grafana](surfaces/web-vs-grafana.md) - product UX versus raw dashboard boundary.
- [Findings & Body Briefs](surfaces/findings-and-body-briefs.md) - deterministic findings and optional local narration.
- [Test a habit](habit-tests.md) - try one habit for 32 days: how the test is fair, and what it cannot say.

## Integrations

- [Home Assistant & MQTT](integrations/home-assistant.md) - publish HealthSave signals through MQTT discovery/state topics.
- [Messages](messages.md) - a weekly note, a reminder when the phone stops sending and a habit test line, sent to ntfy, Telegram, e-mail, Home Assistant or Discord.
- [Home Assistant pack](integrations/home-assistant-pack.md) - blueprints and a Body dashboard built on the MQTT bridge's entities.

## Operations

- [Deployment](operations/deployment.md) - run the stack on a laptop, VM, NAS, Proxmox VM, or homelab box.
- [CLI distribution](operations/cli-distribution.md) - installer, npm/npx path, repo-local fallback, and Homebrew release shape.
- [Local LLM](operations/local-llm.md) - choose and operate the optional Ollama narration model.
- [Reverse proxy & HTTPS](operations/reverse-proxy.md) - expose API surfaces safely behind HTTPS.
- [Remote access without opening ports](operations/remote-access.md) - sync and use the dashboard away from home over Tailscale, with no router port opened.
- [Security model](operations/security.md) - API keys, fail-closed auth, network exposure, secret storage, egress limits, and backup security.
- [Backup & migrations](operations/backup-and-migrations.md) - back up TimescaleDB and apply migrations safely.
- [Observatory Care](operations/observatory-care.md) - the optional licence: encrypted off-site and scheduled backups, restore drills, update rollback; checked offline.
- [Metrics](operations/metrics.md) - scrape Prometheus metrics for ingest throughput, latency, and briefing health.
- [Multi-user / household](operations/multi-user.md) - use `owner_id` to separate multiple residents on one backend.
- [Participants](operations/participants.md) - one Observatory for a coach or clinic: one key per participant, a Viewing switcher, revoke and re-pair.
- [Troubleshooting](operations/troubleshooting.md) - diagnose first-run sync, service, AI, network, and dashboard failures.

## Development

- [Dev setup](development/dev-setup.md) - set up Python 3.12 development and run the same checks as CI.
- [Storage backends](development/storage-backends.md) - implement custom ingest backends while preserving idempotent writes.

## Project

- [Roadmap](roadmap.md) - release sequence: web app, Body Briefs, CLI/MCP, universal ingest, hosted options.
- [Licensing](licensing.md) - Apache-2.0 for the protocol and SDK, Elastic License 2.0 for the core, commercial terms for the reserved managed layer.
