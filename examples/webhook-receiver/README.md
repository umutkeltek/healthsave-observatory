# Apple Health webhook receiver

One Python file that takes Apple Health data from the [HealthSave](https://apps.apple.com/app/apple-store/id6759843047?pt=127599056&ct=github-observatory&mt=8) iPhone app and passes every change on to an address you choose. It needs Python 3.9 or newer and no packages.

This is for you if you want the raw data in your own program. If you want charts, history and an API ready to use, install [Observatory](../../README.md) instead. The two do not need each other.

## Start it

On a computer that stays on:

```bash
curl -fsSLO https://raw.githubusercontent.com/umutkeltek/healthsave-observatory/main/examples/webhook-receiver/healthsave-receiver.py
API_KEY=choose-a-long-key WEBHOOK_URL=https://example.com/my-hook python3 healthsave-receiver.py
```

In HealthSave, open **Settings → Server Sync**. Enter `http://<address-of-that-computer>:8000` and the same key, then tap **Sync Latest Changes**. Sending the last 7 days by hand is free. Automatic sending and your whole history need [HealthSave Pro](https://healthsave.app/pricing/?utm_source=github-observatory), one payment.

Try it without the phone:

```bash
curl -X POST http://localhost:8000/api/v2/apple/batch -H "x-api-key: choose-a-long-key" \
  -d '{"metric":"heart_rate","batch_index":0,"total_batches":1,"samples":[{"uuid":"example-1","date":"2026-12-23T08:17:39Z","qty":62,"unit":"count/min","source":"Apple Watch"}]}'

curl -H "x-api-key: choose-a-long-key" "http://localhost:8000/days?from=2026-12-01"
```

## Where it can send the data

Set one or more of these. With none of them, it only stores the data.

| Setting | What arrives there |
|---|---|
| `WEBHOOK_URL` | Every new, changed or deleted reading as JSON: your own program, n8n, Make, Zapier |
| `SHEET_URL`, `SHEET_SECRET` | One row a day in a Google Sheet, through [a small script in the sheet](https://healthsave.app/guides/apple-health-to-google-sheets/?utm_source=github-observatory) |
| `INFLUX_URL`, `INFLUX_TOKEN` | Every reading and one number a day in [InfluxDB](https://healthsave.app/guides/apple-health-to-influxdb/?utm_source=github-observatory), for Grafana |

Also: `PORT` (8000 if you set nothing) and `DB_FILE` (`healthsave.db` in the folder where you start it).

What your webhook gets:

```json
{"rows": [{"id": "example-1", "metric": "heart_rate", "day": "2026-12-23",
           "start": "2026-12-23T08:17:39Z", "end": "2026-12-23T08:17:39Z",
           "value": 62, "unit": "count/min", "source": "Apple Watch", "kind": "reading",
           "deleted": false, "sample": {"...": "the reading as the app sent it"}}]}
```

## What it takes care of

- **The same reading sent twice** is stored once.
- **Today's step total** replaces the one before it.
- **A reading you delete in Apple Health** is passed on with `"deleted": true` and does not come back.
- **Your webhook is down:** the receiver keeps the data, tries again after a minute and goes on from the same place. A call that failed halfway is sent again, so use `metric` and `id` together as the key on your side.

## Good to know

- The connection is plain HTTP. Use it at home or through a VPN such as Tailscale or WireGuard. Do not open the port to the internet.
- `healthsave.db` holds your health data without encryption. Treat it like any private file.
- The readings go only to the addresses you set.
- It was tested with made-up readings in the app's format. The [test](../../tests/test_example_webhook_receiver.py) runs with every change to this repository.

The full guide, with Docker and the format of each kind of data: [healthsave.app/guides/apple-health-webhook](https://healthsave.app/guides/apple-health-webhook/?utm_source=github-observatory).
