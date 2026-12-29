# Apple Health by REST API or webhook, on your own server

HealthSave Observatory gives your Apple Health data a REST API on a server you own: the HealthSave iPhone app sends the data there, and your program reads JSON or CSV. If you want a webhook instead, the same app can post JSON straight to an address you write yourself.

Apple has no web API for Apple Health. The data leaves an iPhone only through an app on that phone. So there are two ways to get it into your own program:

| You want | Use |
|---|---|
| **To ask for the data** when your program needs it | Observatory: the app sends to your server, and your program reads a REST API there |
| **To be sent the data** as it arrives | The app posts JSON straight to an address you write yourself, like a webhook |

Sending the last 7 days by hand is free. Automatic sending and your whole history need Pro, one payment of [$24.99 in the US](https://healthsave.app/pricing/?utm_source=github-observatory).

## Ask for the data: a REST API on your own server

Install Observatory on a computer that stays on, with Docker:

```bash
curl -fsSL https://raw.githubusercontent.com/umutkeltek/healthsave-observatory/main/install.sh | bash -s -- --basic --lan
```

Scan the QR code it prints with your iPhone (install [HealthSave](https://apps.apple.com/app/apple-store/id6759843047?pt=127599056&ct=github-observatory&mt=8) first) and tap **Sync Latest Changes**. Then, on the server:

```bash
cd ~/healthsave-observatory
KEY=$(grep '^API_KEY=' .env | cut -d= -f2)
API=http://localhost:8000

# every kind of data, with its id
curl -s "$API/api/v2/metrics"

# heart rate of the last 7 days
curl -s -H "X-API-Key: $KEY" "$API/api/v2/metrics/vital.heart_rate/series?range=7d"

# several at once
curl -s -H "X-API-Key: $KEY" "$API/api/v2/series?ids=vital.hrv_sdnn,activity.steps&range=30d"

# a CSV file for a spreadsheet
curl -s -H "X-API-Key: $KEY" "$API/api/v2/export?metric=heart_rate&format=csv" -o heart_rate.csv
```

The heart rate answer looks like this. We left out most readings and some fields:

```json
{"metric": {"id": "vital.heart_rate", "display_name": "Heart Rate", "canonical_unit": "bpm"},
 "range": "7d",
 "points": [{"t": "2026-12-17T03:00:00+00:00", "value": 51.0, "unit": "bpm"},
            {"t": "2026-12-17T03:30:00+00:00", "value": 47.0, "unit": "bpm"}]}
```

And the CSV file:

```text
time,bpm,context,source_id
2026-12-24 02:30:00+00:00,53,,apple-health-healthsave
2026-12-24 02:00:00+00:00,51,,apple-health-healthsave
```

| Address | What you get |
|---|---|
| `/api/v2/metrics` | Every kind of data, with its id |
| `/api/v2/metrics/{id}/series?range=7d` | Each reading |
| `/api/v2/metrics/{id}/daily?range=30d` | One line a day for each source, with mean, lowest, highest and latest value. `time_zone` in the answer says where the days are cut |
| `/api/v2/series?ids=…&range=30d` | Several kinds in one answer |
| `/api/v2/export/metrics` | The names for the CSV export, and how much each file holds |
| `/api/v2/export?metric=…&format=csv` | A CSV file |
| `/api/v2/changes` | Whether something new arrived |

From another computer, use the server's network address instead of `localhost`. The key opens all your data, so keep it out of web pages and public code.

**To learn quickly that something new arrived,** ask `/api/v2/changes`. It answers with an `ETag`. Send that back as `If-None-Match`, and you get an empty `304` until there is new data. That is cheap enough to ask every few seconds.

**To be told instead,** use MQTT: Observatory publishes your latest values to a broker once a minute, and any program can subscribe. See [Home Assistant and MQTT](../integrations/home-assistant.md). Observatory does not post readings to a webhook of yours.

An AI assistant can read the same data through [MCP](../mcp.md).

All routes: [API reference](../../API_REFERENCE.md). The `/api/v2/` routes can still change between releases; `GET /api/v2/meta` tells you which release you talk to.

### Which CSV file has it

Many kinds share one file, so `metric=steps` does not exist:

| You want | `metric=` |
|---|---|
| Steps, distance, floors, active and resting calories, exercise minutes, for each day | `daily_activity` |
| Heart rate, HRV, blood oxygen, temperature, workouts | `heart_rate`, `hrv`, `blood_oxygen`, `body_temperature`, `workouts` |
| Sleep, one line a night, or one line for each phase | `sleep_sessions`, `sleep_stages` |
| All other kinds, such as resting heart rate, weight, blood pressure and food | `quantity_samples`. The column `metric_name` says which kind a line is |

```bash
# steps of each day, the last 30 days
curl -s -H "X-API-Key: $KEY" "$API/api/v2/export?metric=daily_activity&format=csv&days=30" -o days.csv

# one kind out of the shared file
curl -s -H "X-API-Key: $KEY" "$API/api/v2/export?metric=quantity_samples&format=csv&days=30" \
  | grep -E '^time|,resting_heart_rate,' > resting_heart_rate.csv
```

In `daily_activity` a day can have two lines. The one with steps is the day's total. The other holds your Activity rings, so do not add the two together. `total_calories` holds the resting calories only. One file holds at most the 100,000 newest lines. For older ones, ask for a part with `from=2026-01-01&to=2026-03-31` instead of `days`.

## Be sent the data: your own receiver

The app does not need Observatory. In **Settings → Server Sync** you can enter the address of any server that answers three requests:

| Request | What it is for |
|---|---|
| `GET /api/health` | Answers `{"status": "ok"}` |
| `GET /api/apple/status` | How many readings you have of each kind |
| `POST /api/apple/batch` | Receives the readings |

This is a complete receiver in Python, with nothing to install:

```python
import json
import os
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = os.environ["KEY"]
received = Counter()


class Receiver(BaseHTTPRequestHandler):
    def answer(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/api/health":
            self.answer(200, {"status": "ok"})
        elif self.path == "/api/apple/status":
            self.answer(200, {name: {"count": n} for name, n in received.items()})
        else:
            self.answer(404, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path != "/api/apple/batch":
            self.answer(404, {})
        elif self.headers["X-API-Key"] != KEY:
            self.answer(401, {})
        else:
            samples = body["samples"]
            received[body["metric"]] += len(samples)
            print(body["metric"], samples[:1], flush=True)  # store them here, before the answer
            self.answer(200, {
                "status": "processed" if samples else "empty",
                "metric": body["metric"],
                "batch": body["batch_index"],
                "total_batches": body["total_batches"],
                "records": len(samples),
            })


ThreadingHTTPServer(("0.0.0.0", 8000), Receiver).serve_forever()
```

Save it as `receiver.py` and start it with a key of your choice. If Observatory runs on the same computer, port 8000 is taken, so change it in the last line first:

```bash
KEY=choose-a-long-key python3 receiver.py
```

In the app, open **Settings → Server Sync**, enter `http://<address-of-that-computer>:8000` and the same key, then tap **Sync Latest Changes**. To try it without the phone:

```bash
curl -X POST http://localhost:8000/api/apple/batch -H "X-API-Key: choose-a-long-key" \
  -d '{"metric":"heart_rate","batch_index":0,"total_batches":1,"samples":[{"date":"2026-12-23T08:17:39Z","qty":62,"unit":"count/min","source":"Apple Watch"}]}'
```

It answers:

```json
{"status": "processed", "metric": "heart_rate", "batch": 0, "total_batches": 1, "records": 1}
```

What the app sends in each batch:

| Key | Meaning |
|---|---|
| `metric` | The kind of data, such as `heart_rate` |
| `batch_index`, `total_batches` | Which part this is. The first is 0 |
| `samples` | The readings |
| `date`, `qty`, `unit`, `source` in a reading | Time in UTC, value, unit, and the device or app that measured it |

Five things to know before you build on it:

- **The same reading can arrive twice,** after a lost connection for example. Store it by kind, time and source, and replace instead of adding.
- **Today's step total is sent again** each time with a higher number. Keep the last one.
- **A day ends at your midnight, not at midnight UTC.** The times are in UTC, so an evening workout can land on the wrong day if you cut the text at the date.
- **The simple format above does not report deletions.** The newer one, `POST /api/v2/apple/batch`, does, but a deletion names only the reading's `uuid`, not its time or value. Save the `uuid` with every reading, or you cannot find it again. A deleted reading can also come back, for example after you restore a phone. [API.md](../../API.md) describes this format.
- **Answer with a 2xx only after you have stored the batch.** The app then counts it as delivered. After a `500` it tries again.

**A larger example is ready to run:** [examples/webhook-receiver](../../examples/webhook-receiver/README.md) is also one Python file. It handles repeated readings and step totals for you, keeps the readings in SQLite, follows deletions, and passes each change on to your webhook, a Google Sheet or InfluxDB.

The names of all kinds of data and the shape of sleep and workouts are in [API.md](../../API.md). The first version of this format is frozen: a receiver you write today keeps working.

## A spreadsheet

Google Sheets cannot reach a server in your home, so it cannot fetch the data itself. The [example receiver](../../examples/webhook-receiver/README.md) can send it there, one row a day. Or import a CSV file from [the list above](#which-csv-file-has-it); the one for steps is `daily_activity`. For a file now and then you need no server at all: the HealthSave app exports CSV by itself, up to 7 days at a time without Pro.

## If it does not work

| What you see | What to do |
|---|---|
| `{"detail":"Invalid API key"}`, status 401 | Send the header `X-API-Key` with the value of `API_KEY` in `.env` |
| `{"detail":"unknown metric: heart_rate"}`, status 404 | The series addresses use the ids from `/api/v2/metrics`, such as `vital.heart_rate`. The export uses the short names, such as `heart_rate` |
| `{"detail":"unknown metric: steps"}`, status 404 | Steps have no file of their own. Ask for `daily_activity`, or see [which CSV file has it](#which-csv-file-has-it) |
| `points` is empty | Nothing in that range. A first free sync holds the last 7 days |
| The app cannot reach your receiver | Use the computer's network address, not `localhost`. The phone must be in the same network, and the firewall must let port 8000 in |
| It works at home but not outside | Use a VPN such as [Tailscale](../operations/remote-access.md). The connection is plain HTTP, so do not open the port to the internet |

## Other projects that do this

| Project | What it is | Good to know |
|---|---|---|
| [Health Auto Export](https://www.healthyapps.dev/) | An iPhone app that posts JSON to an address of yours on a schedule | Its automations need its paid plan. Observatory [takes in this format](../capture/health-auto-export.md) too |
| [Open Wearables](https://github.com/the-momentum/open-wearables) | A server for app makers with one API and webhooks for many wearables | MIT licence. Made for products with many users |
| [healthkit-relay](https://github.com/leblancfg/healthkit-relay) | A free iPhone app and a small server that keeps Parquet files | MIT licence. Look on its page whether the app is in the App Store yet |

Read from their pages on 24 December 2026. Observatory is free to run on your own server and its source is public, under the [Elastic License 2.0](../../LICENSING.md).

More: [Apple Health in Home Assistant](apple-health-home-assistant.md) · [Apple Health in Grafana](apple-health-grafana.md) · [Apple Health without a cloud](apple-health-without-a-cloud.md)

<sub>Commands on this page were run on 24 December 2026 with v1.9.3 on a fresh Debian computer, with made-up data. The steps in the iPhone app were not part of that run.</sub>
