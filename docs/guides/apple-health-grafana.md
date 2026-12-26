# Apple Health in Grafana, with PostgreSQL or InfluxDB

HealthSave Observatory is a self-hosted server that receives Apple Health data from the HealthSave iPhone app, stores it in PostgreSQL (TimescaleDB) and shows it in Grafana. One Docker command installs the server, the database, Grafana and six dashboards.

Grafana cannot read Apple Health by itself: the data is on your iPhone, and Apple has no web address for it. An app has to send it to a database first.

```text
iPhone (HealthSave app) → Observatory on your server → PostgreSQL → Grafana
```

Choose your way:

| You want | Use |
|---|---|
| Charts that keep up with your phone, and no Grafana yet | [Start from nothing](#start-from-nothing) |
| The same in a Grafana you already run | [Your own Grafana](#you-already-have-grafana) |
| The data in InfluxDB | [The receiver for InfluxDB](#influxdb) |
| One look at Apple's `export.zip`, nothing kept up to date | [apple-health-grafana](https://github.com/k0rventen/apple-health-grafana), a different project |

## Start from nothing

You need a computer that stays on, with Docker, 2 processor cores and 4 GB of memory. The download is about 1.2 GB.

1. On that computer, install Observatory:

   ```bash
   curl -fsSL https://raw.githubusercontent.com/umutkeltek/healthsave-observatory/main/install.sh | bash -s -- --basic --lan
   ```

2. Install [HealthSave](https://apps.apple.com/app/apple-store/id6759843047?pt=127599056&ct=github-observatory&mt=8) on the iPhone and scan the QR code the installer printed. The app opens with the address and the key filled in.

3. In the app, tap **Sync Latest Changes**. This sends the last 7 days and is free. Your whole history and automatic sending need [Pro](https://healthsave.app/pricing/?utm_source=github-observatory), one payment of $24.99 in the US.

4. The installer printed Grafana's password. To see it again:

   ```bash
   cd ~/healthsave-observatory
   grep '^GRAFANA_PASSWORD=' .env
   ```

5. On the same computer, open `http://localhost:3000`. The user is `admin`. Under **Dashboards** you find Overview, Heart, Sleep, Activity, Workouts and Cross-Device Insights.

To open Grafana from another device at home, write `GRAFANA_BIND=0.0.0.0` in `.env` and run `docker compose up -d grafana` in that folder.

## You already have Grafana

First install Observatory and send data to it, steps 1 to 3 above. It always brings its own Grafana on port 3000. If yours already uses that port on the same computer, the install stops with `port is already allocated`. Then save this as `~/healthsave-observatory/docker-compose.override.yml` and run the install line again:

```yaml
services:
  grafana:
    ports: !override
      - "127.0.0.1:3001:3000"
```

Observatory's own Grafana is then on port 3001, although the installer still prints 3000.

1. Make a user that can only read, and let your Grafana reach the database: [three short steps](../surfaces/grafana.md#import-apple-health-into-an-existing-grafana), for Grafana on the same computer and on another one. For the device names in the queries below, let that user read one more table:

   ```bash
   cd ~/healthsave-observatory
   docker compose exec -T db psql -U healthsave -d healthsave -c 'GRANT SELECT ON devices TO grafana_reader'
   ```

2. In Grafana, open **Dashboards → New → Import**, enter `26155` ([Apple Health on grafana.com](https://grafana.com/grafana/dashboards/26155)), and choose your data source.

## Your own panels

Add a panel, choose the PostgreSQL data source, switch the editor to **Code** and paste one of these.

Resting heart rate, the average of each week, one line for each device:

```sql
SELECT time_bucket('7 days', q.time) AS time, d.device_type AS metric, avg(q.value) AS bpm
FROM quantity_samples q
JOIN devices d ON d.id = q.device_id
WHERE q.metric_name = 'resting_heart_rate' AND $__timeFilter(q.time)
GROUP BY 1, 2 ORDER BY 1
```

Steps of each day:

```sql
SELECT date::timestamp AS time, max(steps) AS steps
FROM daily_activity
WHERE $__timeFilter(date) AND steps IS NOT NULL
GROUP BY date ORDER BY date
```

Hours asleep, one point for each stretch of sleep, one line for each device:

```sql
SELECT start_time AS time, source_id AS metric, total_duration_ms / 3600000.0 AS hours
FROM sleep_sessions
WHERE status = 'active' AND $__timeFilter(start_time)
ORDER BY 1
```

Where the data is:

| Table | One row is | Columns you will use |
|---|---|---|
| `heart_rate` | one reading | `time`, `bpm`, `device_id`, `status` |
| `hrv` | one reading | `time`, `value_ms`, `device_id`, `status` |
| `blood_oxygen` | one reading | `time`, `spo2_pct`, `device_id`, `status` |
| `daily_activity` | one day from one source | `date`, `steps`, `distance_m`, `active_calories` |
| `sleep_sessions` | one stretch of sleep of one device | `start_time`, `end_time`, `total_duration_ms`, `deep_ms`, `rem_ms`, `source_id`, `status` |
| `workouts` | one workout | `sport_type`, `start_time`, `duration_ms`, `distance_m`, `avg_hr` |
| `quantity_samples` | one reading of any other kind | `time`, `metric_name`, `value`, `unit`, `device_id` |
| `devices` | one watch, ring or app | `id`, `device_type` (its name) |

To see which other kinds you have, set **Format** to **Table** and run:

```sql
SELECT metric_name, count(*) FROM quantity_samples GROUP BY 1 ORDER BY 2 DESC
```

If you wear a watch and a ring, both measure the same night and the same heart, so show them apart as above and do not mix them. `device_id` points to the name in `devices`. In `sleep_sessions`, `source_id` is already the name. Where a table has `status`, `status = 'active'` leaves out readings that were deleted or replaced. `total_duration_ms` is time asleep, without the time awake. `daily_activity` can hold more than one row for a day, which is why the steps query takes the highest and not the sum.

**Known limits in v1.9.10.** In the table `sleep_sessions`, a night that reached the server in two parts is two rows; the dashboards that come with Observatory show it as one night. A night or workout you edited or deleted in Apple Health can stay in its table in its old form. A step total is stored under the day your phone gave it. A total from before v1.9.5 can still stand one day early if you live east of UTC and the server could not prove its day.

## InfluxDB

Observatory itself does not write to InfluxDB, and you do not need InfluxDB for the charts above. If your dashboards already live there, use the small [receiver in this repository](../../examples/webhook-receiver/README.md) instead. It is one Python file and needs Python 3.9 or newer. It takes the data from the HealthSave app and writes each reading to InfluxDB 2.

It uses port 8000, as Observatory does. To run both on one computer, put `PORT=8100` in front of `python3` and use 8100 in the app. The app sends to one of them, the one whose address you enter.

```bash
curl -fsSLO https://raw.githubusercontent.com/umutkeltek/healthsave-observatory/main/examples/webhook-receiver/healthsave-receiver.py
API_KEY=choose-a-long-key \
INFLUX_URL="http://<influxdb-computer>:8086/api/v2/write?org=home&bucket=health&precision=ms" \
INFLUX_TOKEN=your-influxdb-token \
python3 healthsave-receiver.py
```

Put the address of your InfluxDB, your organisation and your bucket into that line, and keep `precision=ms`. In the app, open **Settings → Server Sync** and enter `http://<address-of-that-computer>:8000` and the same key.

One reading then looks like this in InfluxDB:

| Measurement | Tags | Field | Time |
|---|---|---|---|
| `apple_health` | `metric=heart_rate`, `source=Apple Watch`, `kind=reading` | `value=62` | `2026-12-23T08:17:39Z` |
| `apple_health_day` | `metric=heart_rate`, `unit=count/min` | `value=62` | one point a day |

The query for a Grafana panel, with an InfluxDB data source set to **Flux**:

```text
from(bucket: "health")
  |> range(start: v.timeRangeStart, stop: v.timeRangeStop)
  |> filter(fn: (r) => r._measurement == "apple_health" and r.metric == "heart_rate" and r._field == "value")
```

If that Grafana runs in Docker, `localhost:8086` is the container itself, so give the data source the computer's network address. The receiver stops when you close the terminal. [This longer guide](https://healthsave.app/guides/apple-health-to-influxdb/?utm_source=github-observatory) sets up the receiver, InfluxDB and Grafana together in Docker.

## If it does not work

| What you see | What it means and what to do |
|---|---|
| The installer says Docker is not installed | It prints the commands for your system. Run them, then run the install line again |
| `Bind for 0.0.0.0:3000 failed: port is already allocated` | Another program, often your own Grafana, uses port 3000. See [You already have Grafana](#you-already-have-grafana) |
| `db has no time column` | The query gives a list, not a line. Set **Format** to **Table** |
| `localhost:3000` does not open from another device | Grafana answers only its own computer until you set `GRAFANA_BIND=0.0.0.0` |
| Your Grafana says `lookup db … no such host` | Your Grafana container is not in Observatory's Docker network. Run the `docker network connect` line, wait ten seconds and test again |
| `connect: connection refused` with `localhost:5432` | Your Grafana runs in Docker, and there `localhost` is the container itself. Use `db:5432` and the `docker network connect` line |
| `password authentication failed for user "grafana_reader"` | The password in the data source is not the one you wrote in the `CREATE ROLE` line |
| `server refused TLS connection` | Set **TLS/SSL mode** to `disable` |
| `permission denied for table …` | The reading user may open only the health tables in the `GRANT` line. Add the table there if you need it |
| Panels are empty, without an error | No data in the time range. A first free sync holds 7 days, so choose **Last 7 days** |
| The receiver prints `HTTP Error 401: Unauthorized` | InfluxDB does not accept `INFLUX_TOKEN`. The readings are kept, and the receiver tries again every minute |

## Other projects that do this

| Project | How the data gets there | Good to know |
|---|---|---|
| [apple-health-grafana](https://github.com/k0rventen/apple-health-grafana) | You copy Apple's `export.zip` to the computer. A parser writes it to InfluxDB, with Grafana dashboards | Its page says it is for looking at long trends, not a live dashboard. It also draws workout routes |
| [apple-health-ingester](https://github.com/irvinlim/apple-health-ingester) | The iPhone app Health Auto Export sends to it, and it writes to InfluxDB or to files | You bring your own Grafana. The app's automations need its paid plan |
| [health-auto-export-server](https://github.com/HealthyApps/health-auto-export-server) | Health Auto Export sends to it, and it stores in MongoDB, with Grafana | From the makers of that app |
| [healthkit-relay](https://github.com/leblancfg/healthkit-relay) | Its own iPhone app sends to it, and it keeps Parquet files | Also covers ECG and routes, and can forward to InfluxDB. Look on its page whether the app is in the App Store yet |

Read from their pages on 24 December 2026. We did not run them side by side.

If you already use Health Auto Export, Observatory [takes in its data](../capture/health-auto-export.md) too, and the dashboards work the same way.

More: [Grafana in Observatory](../surfaces/grafana.md) · [Apple Health by API or webhook](apple-health-api-webhook.md) · [Apple Health in Home Assistant](apple-health-home-assistant.md) · [Apple Health without a cloud](apple-health-without-a-cloud.md)

<sub>The install, the queries, the reading user, the dashboard import, the receiver with InfluxDB 2 and the error messages from Grafana were run on 24 December 2026 with v1.9.3 on a fresh Debian computer, with made-up data. The steps in the iPhone app were not part of that run.</sub>
