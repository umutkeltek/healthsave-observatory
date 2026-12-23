# Apple Health by API or webhook

Apple has no web API for Apple Health. The data leaves an iPhone only through an app on that phone. The HealthSave app gives you two ways to get it into your own program:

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

From another computer, use the server's network address instead of `localhost`. The key opens all your data, so keep it out of web pages and public code.

**To learn quickly that something new arrived,** ask `/api/v2/changes`. It answers with an `ETag`. Send that back as `If-None-Match`, and you get an empty `304` until there is new data. That is cheap enough to ask every few seconds.

**To be told instead,** use MQTT: Observatory publishes your latest values to a broker once a minute, and any program can subscribe. See [Home Assistant and MQTT](../integrations/home-assistant.md). Observatory does not post readings to a webhook of yours.

An AI assistant can read the same data through [MCP](../mcp.md).

All routes: [API reference](../../API_REFERENCE.md). The `/api/v2/` routes can still change between releases; `GET /api/v2/meta` tells you which release you talk to.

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
            print(body["metric"], samples[:1], flush=True)  # your code goes here
            self.answer(200, {
                "status": "processed" if samples else "empty",
                "metric": body["metric"],
                "batch": body["batch_index"],
                "total_batches": body["total_batches"],
                "records": len(samples),
            })


ThreadingHTTPServer(("0.0.0.0", 8000), Receiver).serve_forever()
```

Save it as `receiver.py` and start it with a key of your choice:

```bash
KEY=choose-a-long-key python3 receiver.py
```

In the app, enter `http://<address-of-that-computer>:8000` and the same key, then tap **Sync Latest Changes**. To try it without the phone:

```bash
curl -X POST http://localhost:8000/api/apple/batch -H "X-API-Key: choose-a-long-key" \
  -d '{"metric":"heart_rate","batch_index":0,"total_batches":1,"samples":[{"date":"2026-12-23T08:17:39Z","qty":62,"unit":"count/min","source":"Apple Watch"}]}'
```

Three things to know before you build on it:

- **The same reading can arrive twice,** after a lost connection for example. Store it by kind, time and source, and replace instead of adding.
- **Today's step total is sent again** each time with a higher number. Keep the last one.
- **Answer with a 2xx only after you have stored the batch.** The app then counts it as delivered. After a `500` it tries again.

**A larger example is ready to run:** [examples/webhook-receiver](../../examples/webhook-receiver/README.md) is also one Python file. It does these three things for you, keeps the readings in SQLite, follows deletions, and passes each change on to your webhook, a Google Sheet or InfluxDB.

The names of all kinds of data and the shape of sleep and workouts are in [API.md](../../API.md). The first version of this format is frozen: a receiver you write today keeps working.

## A spreadsheet

Google Sheets cannot reach a server in your home, so it cannot fetch the data itself. The [example receiver](../../examples/webhook-receiver/README.md) can send it there, one row a day. Or import the file that the CSV line above gives you. For a file now and then you need no server at all: the HealthSave app exports CSV by itself, up to 7 days at a time without Pro.

More: [Apple Health in Home Assistant](apple-health-home-assistant.md) · [Apple Health in Grafana](apple-health-grafana.md) · [Apple Health without a cloud](apple-health-without-a-cloud.md)
