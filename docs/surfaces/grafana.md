# Grafana Dashboards

Grafana is the bundled power-user dashboard surface for HealthSave Observatory. It is not the product identity and it is not the normal first-run experience; [Observatory web](observatory-web.md) is the primary insight-first surface.

Use Grafana when you want raw charting, SQL-backed exploration, custom panels, or homelab dashboards.

See [Web vs Grafana](web-vs-grafana.md) for the separation.

## What Is Bundled

Fresh installs auto-provision:

- `deploy/grafana/provisioning/datasources/healthsave.yaml` - TimescaleDB datasource
- `deploy/grafana/provisioning/dashboards/default.yaml` - provisioning manifest
- `deploy/grafana/dashboards/` - dashboard JSON files

Grafana runs on:

```text
http://localhost:3000
```

Default login:

- user: `admin`
- password: `GRAFANA_PASSWORD` from `.env`

Grafana binds `127.0.0.1` by default. To reach it from another LAN device, deliberately set:

```bash
GRAFANA_BIND=0.0.0.0
```

Grafana opens on the Overview dashboard. Its own front page would load its maker's blog.

Do not expose Grafana directly to the internet over plain HTTP.

## Supported Dashboards

Dashboards load automatically:

| Dashboard | File | Depends On | Notes |
|---|---|---|---|
| HealthSave Overview | `deploy/grafana/dashboards/healthsave-overview.json` | `heart_rate`, `hrv`, `blood_oxygen`, `daily_activity`, `sleep_sessions`, `workouts` | Best first dashboard |
| Activity & Movement | `deploy/grafana/dashboards/activity.json` | `daily_activity`, `quantity_samples` | Activity and movement panels |
| Heart & Cardiovascular | `deploy/grafana/dashboards/heart.json` | `heart_rate`, `hrv`, cardiovascular streams | Heart, HRV, resting-rate panels |
| Sleep Analysis | `deploy/grafana/dashboards/sleep.json` | `sleep_sessions`, sleep-related streams | Sleep duration and sleep-stage panels |
| Cross-Device Insights | `deploy/grafana/dashboards/insights.json` | canonical source/device/stream tables | Source comparison and data-quality panels |
| Workouts | `deploy/grafana/dashboards/workouts.json` | `workouts`, activity streams | Workout volume and session panels |

### Import Apple Health into an existing Grafana

**1. Make a user that can only read.** Run this in the Observatory folder, with a password of your own:

```bash
docker compose exec -T db psql -U healthsave -d healthsave <<'SQL'
CREATE ROLE grafana_reader LOGIN PASSWORD 'choose-a-long-password';
GRANT CONNECT ON DATABASE healthsave TO grafana_reader;
GRANT USAGE ON SCHEMA public TO grafana_reader;
GRANT SELECT ON heart_rate, hrv, blood_oxygen, body_temperature, daily_activity,
  sleep_sessions, sleep_stages, workouts, quantity_samples TO grafana_reader;
SQL
```

**2. Let Grafana reach the database.** By default only the Observatory computer itself can.

| Your Grafana runs | Do this | Host in Grafana |
|---|---|---|
| in Docker on the same computer | `docker network connect healthsave-observatory_default <your Grafana container>` | `db:5432` |
| on the same computer, without Docker | nothing | `localhost:5432` |
| on another computer, safest | on that computer, keep an SSH tunnel open: `ssh -N -L 5433:127.0.0.1:5432 you@<observatory-computer>` | `localhost:5433` |
| on another computer, without a tunnel | open the port in your home network, as below | `<observatory-computer>:5432` |

To open the port, create `docker-compose.override.yml` in the Observatory folder and run `docker compose up -d db`. Git ignores this file, so updates leave it alone:

```yaml
services:
  db:
    ports:
      - "192.168.1.20:5432:5432"
```

Write the fixed address of the Observatory computer. If that address changes, the database cannot start until you correct the file. Every device in your home network can then try the database password. Never forward this port on your router.

**3. Add the data source.** In Grafana, choose **Connections → Data sources → PostgreSQL**: the host from the table, database `healthsave`, user `grafana_reader`, your password, TLS/SSL mode `disable`.

**4. Import the dashboard.** In **Dashboards → New → Import**, enter `26155`
([Apple Health on grafana.com](https://grafana.com/grafana/dashboards/26155)), or upload
[the same dashboard as a file](../../deploy/grafana/public/apple-health-observatory.json).
Choose your data source for **HealthSave Observatory database**.

The dashboard shows data synced from the HealthSave iPhone app for the primary
person. Set the dashboard time range to a period with synced data. Sleep and
daily activity dates are grouped in UTC.

Grafana reads the canonical TimescaleDB schema directly. Any panel you can express in SQL can work.

### More than one person

The bundled dashboards have a **Person** list at the top. It begins with the primary person, and
every panel shows one person only, in that person's time zone: their own, or yours when they have
none ([Participants](../operations/participants.md)). In a panel of your own, write
`owner_id = '$person'` for each table with health data. `devices` has no person, because one device
name can belong to several.

The dashboard for an existing Grafana always shows the primary person.

## Metrics

Grafana can also point at Prometheus metrics from the API/worker. Example: rows ingested per second by metric:

```promql
sum by (metric) (rate(hdh_ingest_rows_total[5m]))
```

## Rule Of Thumb

Use Observatory web for everyday "what changed compared with my baseline?" reading.

Use Grafana when you want full control over charts, SQL, and debugging panels.
