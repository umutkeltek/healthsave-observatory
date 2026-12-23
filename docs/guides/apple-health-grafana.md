# Apple Health in Grafana

Grafana cannot read Apple Health by itself: the data is on your iPhone and Apple has no web address for it. Something has to bring it into a database that Grafana can query. Observatory does that. It keeps your readings in TimescaleDB, which is PostgreSQL, so Grafana reads it with its built-in PostgreSQL data source.

```text
iPhone (HealthSave app) → Observatory on your server → PostgreSQL → Grafana
```

Grafana and six dashboards are included: overview, heart, sleep, activity, workouts, and a comparison of your devices.

## Start from nothing

You need a computer that stays on, with Docker.

1. Install Observatory:

   ```bash
   curl -fsSL https://raw.githubusercontent.com/umutkeltek/healthsave-observatory/main/install.sh | bash -s -- --basic --lan
   ```

2. Install [HealthSave](https://apps.apple.com/app/apple-store/id6759843047?pt=127599056&ct=github-observatory&mt=8) on the iPhone, scan the QR code the installer printed, and tap **Sync Latest Changes**. That sends the last 7 days and is free. Your whole history and automatic sending need [Pro](https://healthsave.app/pricing/?utm_source=github-observatory), one payment of $24.99 in the US.

3. Open `http://localhost:3000` on that computer. The user is `admin`; the password is `GRAFANA_PASSWORD` in the file `.env` in `~/healthsave-observatory`.

   To open it from another device at home, write `GRAFANA_BIND=0.0.0.0` in `.env`, then run `docker compose up -d grafana` in that folder.

## You already have Grafana

Use your own Grafana and import one dashboard:

1. Make a [read-only user and connect Grafana](../surfaces/grafana.md#import-apple-health-into-an-existing-grafana) to the Observatory database. That page has the commands for Grafana on the same computer and on another one.
2. In Grafana, open **Dashboards → New → Import**, enter `26155` ([Apple Health on grafana.com](https://grafana.com/grafana/dashboards/26155)), and choose your data source.

## Your own panels

Every table is open to you. The average resting heart rate of each week, for example:

```sql
SELECT time_bucket('7 days', time) AS time, avg(value) AS bpm
FROM quantity_samples
WHERE metric_name = 'resting_heart_rate' AND $__timeFilter(time)
GROUP BY 1 ORDER BY 1
```

## InfluxDB?

You do not need it, and Observatory does not write to it. If your dashboards already live in InfluxDB, take the values from the [API](apple-health-api-webhook.md) with a small script of your own.

More: [Grafana in Observatory](../surfaces/grafana.md) · [Apple Health in Home Assistant](apple-health-home-assistant.md) · [Apple Health by API or webhook](apple-health-api-webhook.md) · [Apple Health without a cloud](apple-health-without-a-cloud.md)
