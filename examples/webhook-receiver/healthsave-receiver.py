#!/usr/bin/env python3
"""HealthSave receiver: your own Apple Health webhook, in one file.

The HealthSave iPhone app sends Apple Health data here. This script keeps it in one
SQLite file and passes every change on to where you want it:

  WEBHOOK_URL   any address that takes JSON: your app, n8n, Make, Zapier
  SHEET_URL     a Google Sheet (one row per day), through your own Apps Script
  INFLUX_URL    InfluxDB, for Grafana

It needs Python 3.9 or newer and nothing else. Use it and change it as you like. Start it with:

  API_KEY=choose-a-long-key python3 healthsave-receiver.py

Then in HealthSave open Settings, Server Sync. Server URL: http://<this computer>:8000.
API key: the same key. https://healthsave.app/guides/apple-health-webhook/
"""
import hmac
import json
import os
import re
import sqlite3
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

env = os.environ.get
API_KEY = env("API_KEY", "")
PORT = int(env("PORT", "8000"))
WEBHOOK_URL = env("WEBHOOK_URL", "")
SHEET_URL, SHEET_SECRET = env("SHEET_URL", ""), env("SHEET_SECRET", "")
INFLUX_URL, INFLUX_TOKEN = env("INFLUX_URL", ""), env("INFLUX_TOKEN", "")
ASLEEP = {"Asleep", "Core", "Deep", "REM"}

lock = threading.RLock()
db = sqlite3.connect(env("DB_FILE", "healthsave.db"), check_same_thread=False)
db.row_factory = sqlite3.Row
db.execute(
    "CREATE TABLE IF NOT EXISTS rows (id TEXT, metric TEXT, day TEXT, start TEXT, end TEXT, value,"
    " unit TEXT, source TEXT, kind TEXT, sample TEXT, deleted INT DEFAULT 0, rev INT, PRIMARY KEY (metric, id))"
)
db.execute("CREATE INDEX IF NOT EXISTS by_day ON rows (day, metric)")
db.execute("CREATE INDEX IF NOT EXISTS by_rev ON rows (rev)")
db.execute("CREATE TABLE IF NOT EXISTS passed_on (url TEXT PRIMARY KEY, rev INT)")


def when(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def flatten(metric, s):
    """One Apple Health sample in, one or more simple rows out."""
    start = s.get("startDate") or s.get("start") or s.get("date")
    end = s.get("endDate") or s.get("end") or start
    local = when(start) + timedelta(minutes=s.get("tzOffsetMinutes") or 0)
    if metric == "sleep_analysis":
        local += timedelta(hours=6)  # sleep after 6 pm counts for the day you wake up
    row = {
        "id": s.get("uuid"), "metric": metric, "day": s.get("localDate") or local.date().isoformat(),
        "start": start, "end": end, "value": s.get("qty", s.get("value", s.get("duration"))),
        "unit": s.get("unit") or ("s" if metric in ("workouts", "mindful_session") else ""), "source": s.get("source", ""),
        "kind": s.get("aggregation") or "reading", "sample": json.dumps(s, sort_keys=True),
    }
    if "units" in s:  # activity rings: several daily totals in one sample
        for field, unit in s["units"].items():
            name = re.sub(r"([A-Z])", r"_\1", field).lower()
            yield {**row, "metric": name, "value": s.get(field), "unit": unit, "id": f"{name}:{row['day']}"}
    elif row["id"]:
        yield row
    else:  # a daily total has no id of its own: the day is its id, so a new total replaces the old
        yield {**row, "id": f"{metric}:{row['day'] if row['kind'] == 'day_total' else start}"}


def save(batch):
    metric = batch["metric"]
    rows = [r for s in batch.get("samples") or [] for r in flatten(metric, s)]
    with lock, db:
        rev = db.execute("SELECT MAX(rev) FROM rows").fetchone()[0] or 0  # every change gets the next number
        for r in rows:
            rev += 1
            db.execute(
                "INSERT INTO rows (id, metric, day, start, end, value, unit, source, kind, sample, rev) VALUES"
                " (:id, :metric, :day, :start, :end, :value, :unit, :source, :kind, :sample, :rev)"
                " ON CONFLICT (metric, id) DO UPDATE SET day=excluded.day, start=excluded.start, end=excluded.end,"
                " value=excluded.value, unit=excluded.unit, source=excluded.source, sample=excluded.sample,"
                " rev=excluded.rev WHERE rows.deleted = 0 AND rows.sample != excluded.sample",
                {**r, "rev": rev},
            )
        for d in batch.get("deletions") or []:  # deleted in Apple Health: mark it, never bring it back
            rev += 1
            db.execute(
                "INSERT INTO rows (id, metric, deleted, rev) VALUES (?, ?, 1, ?)"
                " ON CONFLICT (metric, id) DO UPDATE SET deleted=1, rev=excluded.rev WHERE rows.deleted = 0",
                (d["uuid"], metric, rev),
            )
    print(f"Saved {len(rows)} rows of {metric}", flush=True)
    return {"status": "processed", "metric": metric, "records": len(rows), "wire_schema_version": 2}


def day_values(day):
    """One day, one number per metric."""
    with lock:
        rows = db.execute("SELECT * FROM rows WHERE day = ? ORDER BY start", (day,)).fetchall()
    values, units, readings, totals, asleep = {}, {}, {}, set(), []
    for r in rows:
        if r["deleted"]:  # all readings of the day deleted: the number becomes empty, not old
            values.setdefault("sleep" if r["metric"] == "sleep_analysis" else r["metric"], None)
        elif r["metric"] == "sleep_analysis":
            if r["value"] in ASLEEP:
                asleep.append((when(r["start"]), when(r["end"])))
        elif not isinstance(r["value"], (int, float)):
            continue
        elif r["kind"] == "day_total":
            totals.add(r["metric"])
            values[r["metric"]], units[r["metric"]] = r["value"], r["unit"]
        else:
            readings.setdefault(r["metric"], []).append(r)
    for metric, rs in readings.items():
        if metric in totals:  # Apple's own total is right; adding up iPhone and Watch would count twice
            continue
        total = sum(r["value"] for r in rs)
        if metric in ("workouts", "mindful_session"):  # they come in seconds
            values[metric], units[metric] = round(total / 60, 1), "min"
        else:  # food and water add up; heart rate, weight and the like become the day's average
            add_up = rs[0]["kind"] == "component"
            values[metric], units[metric] = round(total if add_up else total / len(rs), 2), rs[0]["unit"]
    seconds, last = 0, datetime.min.replace(tzinfo=timezone.utc)
    for a, b in sorted(asleep):  # two devices can record the same night: count each minute once
        seconds += max(0, (b - max(a, last)).total_seconds())
        last = max(last, b)
    if asleep:
        values["sleep"], units["sleep"] = round(seconds / 3600, 2), "h"
    return {"day": day, "values": values, "units": units}


def post(url, body, headers=None):
    if isinstance(body, dict):
        body, headers = json.dumps(body).encode(), {"Content-Type": "application/json", **(headers or {})}
    with urllib.request.urlopen(urllib.request.Request(url, body, headers or {}), timeout=120) as answer:
        return answer.read()


def tag(text):
    return re.sub(r"([,= ])", r"\\\1", text or "unknown")


def influx_line(r):
    number = isinstance(r["value"], (int, float))
    field = f"value={float(r['value'])}" if number else f"text={json.dumps(str(r['value']))}"
    seconds = (when(r["end"]) - when(r["start"])).total_seconds()
    stamp = int(when(r["start"]).timestamp() * 1000)
    return f"apple_health,metric={tag(r['metric'])},source={tag(r['source'])},kind={r['kind']} {field},seconds={seconds} {stamp}"


def to_webhook(rows):
    keep = [k for k in rows[0].keys() if k not in ("rev", "sample")]
    post(WEBHOOK_URL, {"rows": [{**{k: r[k] for k in keep}, "deleted": bool(r["deleted"]),
                                 "sample": json.loads(r["sample"] or "null")} for r in rows]})


def to_sheet(rows):
    days = [day_values(day) for day in sorted({r["day"] for r in rows if r["day"]})]
    if not days:
        return
    answer = post(SHEET_URL, {"secret": SHEET_SECRET, "days": days})
    if answer.strip() != b"ok":
        raise RuntimeError(f"the sheet did not answer ok but {answer[:200]!r}")


def to_influx(rows):
    lines = [influx_line(r) for r in rows if not r["deleted"] and r["value"] is not None]
    for day in sorted({r["day"] for r in rows if r["day"]}):  # and for charts, one number per metric and day
        found, at = day_values(day), when(day + "T10:30:00Z")  # the same date from Hawaii to New Zealand
        for metric, value in found["values"].items():
            if value is not None:
                head = f"apple_health_day,metric={tag(metric)},unit={tag(found['units'][metric])}"
                lines.append(f"{head} value={float(value)} {int(at.timestamp() * 1000)}")
    if lines:
        post(INFLUX_URL, "\n".join(lines).encode(), {"Authorization": f"Token {INFLUX_TOKEN}"})


def pass_on(url, send, limit):
    """Send every change once, in order. If the other side is down, wait and go on from the same place."""
    while True:
        try:
            with lock:
                done = db.execute("SELECT rev FROM passed_on WHERE url = ?", (url,)).fetchone()
                rows = db.execute(
                    "SELECT * FROM rows WHERE rev > ? ORDER BY rev LIMIT ?", (done["rev"] if done else 0, limit)
                ).fetchall()
            if rows:
                send(rows)
                with lock, db:
                    db.execute("REPLACE INTO passed_on VALUES (?, ?)", (url, rows[-1]["rev"]))
            time.sleep(0 if len(rows) == limit else 5)
        except Exception as error:
            print("Not passed on yet, trying again in a minute:", error, flush=True)
            time.sleep(60)


class Receiver(BaseHTTPRequestHandler):
    def reply(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def allowed(self):
        if hmac.compare_digest(self.headers.get("x-api-key", "").encode(), API_KEY.encode()):
            return True
        self.reply(401, {"error": "Wrong or missing x-api-key"})

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        ask = dict(urllib.parse.parse_qsl(url.query))
        if url.path == "/api/health":
            return self.reply(200, {"status": "ok"})
        if not self.allowed():
            return
        if url.path == "/api/apple/status":  # HealthSave shows these counts in the app
            with lock:
                found = db.execute(
                    "SELECT metric, COUNT(*) n, MIN(start) a, MAX(end) b FROM rows WHERE deleted = 0 GROUP BY metric"
                ).fetchall()
            return self.reply(200, {r["metric"]: {"count": r["n"], "oldest": r["a"], "newest": r["b"]} for r in found})
        if url.path == "/days":  # for your own app: GET /days?from=2026-12-01
            with lock:
                days = db.execute(
                    "SELECT DISTINCT day FROM rows WHERE deleted = 0 AND day >= ? ORDER BY day", (ask.get("from", ""),)
                ).fetchall()
            return self.reply(200, [day_values(d["day"]) for d in days])
        self.reply(404, {"error": "Not found"})

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(size) if 0 < size <= 32_000_000 else b""
        if not self.allowed():
            return
        if self.path != "/api/v2/apple/batch":
            return self.reply(404, {"error": "Not found"})
        try:
            self.reply(200, save(json.loads(body)))
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            self.reply(422, {"error": f"Not a HealthSave batch: {error!r}"})

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    if not API_KEY:
        raise SystemExit("Choose a key first: API_KEY=choose-a-long-key python3 healthsave-receiver.py")
    for place in ((WEBHOOK_URL, to_webhook, 500), (SHEET_URL, to_sheet, 20000), (INFLUX_URL, to_influx, 5000)):
        if place[0]:
            threading.Thread(target=pass_on, args=place, daemon=True).start()
    print(f"Waiting for HealthSave on port {PORT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Receiver).serve_forever()
