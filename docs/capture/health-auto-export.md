# Health Auto Export

[Health Auto Export](https://help.healthyapps.dev/en/health-auto-export/) is an
iPhone app by another company that sends Apple Health data to an address you
choose. This server can take in what it sends. We are not connected with that
app or its maker.

Its automations need its paid plan: its free version
["does not include automations"](https://help.healthyapps.dev/en/health-auto-export/purchases/pricing).

The app's words and formats on this page were read in its public help on
2026-12-23. A later version of the app may name things differently.

## What you get

Steps, energy, distance, heart rate, sleep, weight, workouts and most other
Apple Health numbers show on Today, in Trends, in Grafana, in the read API, for
your AI tools and in Home Assistant, the same as data from HealthSave. The
source is shown as **Health Auto Export**.

## Set it up

You need the server's address and its API key. `./healthsave pair` prints both.

In the app, open **Export → Automated** on an iPhone (**Automations** on an
iPad), then **New Automation**, and set:

| Setting in the app | Value |
|---|---|
| Automation type | REST API |
| URL | `http://<server>:8000/api/v2/ingest/health-auto-export` |
| HTTP Headers | key `x-api-key`, value: your API key |
| Data Type | Health Metrics |
| Select Health Metrics | what you want to send |
| Export Format | JSON |
| Export Version | Version 2 |
| Date Range | Default (the day before and today) |
| Summarize Data | on |
| Time Grouping | Days |
| Batch Requests | on, if you send many days at once |

Turn on **Enabled**, tap **Save**, then **Run Now** to send once.

One automation sends one data type. For **workouts**, make a second one with the
same address and header, and **Workouts** as the Data Type. Leave **Include Route
Data** off.

For **sleep stages at their true times**, make another automation with only Sleep
Analysis selected and **Summarize Data** off. With it on, the app sends only the
sum of each stage, see [below](#good-to-know).

In the app's settings, leave **Localize Units** off, so that units keep their
English names.

**Older days:** use **Manual Upload** on the automation, pick the start and the end, and
tap **Begin Export**.

The app sends in the background only when the iPhone is unlocked, and iOS picks
the time.

### Check the address and the key

This line sends an empty request. It stores nothing:

```bash
curl -X POST "http://<server>:8000/api/v2/ingest/health-auto-export" \
  -H "x-api-key: <key>" -H "Content-Type: application/json" \
  -d '{"data": {"metrics": []}}'
```

The answer is:

```json
{"status": "processed", "received": 0, "stored": 0, "left_out": []}
```

`401` means that the key is missing or wrong.

## The answer to each request

| Field | Meaning |
|---|---|
| `received` | rows in the request |
| `stored` | values kept. One row can hold two, such as blood pressure |
| `left_out` | what was not kept: its `name`, how many (`count`) and the `reason` |

One kind of data that the server does not know never stops the rest. A request
of the wrong shape is refused as a whole with `422` and one sentence that names
the field.

## Sending the same days again

A day that is sent again is replaced, never added. The steps sent at noon become
the steps sent at night, once. The order in which days arrive does not matter.

If you change **Time Grouping** from Hours to Days, a day that already came in
hours keeps its hours for heart rate and other averages. The day's average that
arrives later is stored but not shown.

A single record that you later delete in Apple Health stays here: the app does
not report deletions.

## When HealthSave sends too

Nothing is counted twice. **Where both apps have a day, HealthSave's data is
used**, for each kind of data on its own:

- steps on Monday from both apps: HealthSave's are shown;
- weight on Monday only from Health Auto Export: that one is shown;
- a night belongs to the evening it starts in; a workout that both apps have is
  kept once.

It does not matter which app sends first. The answer names those rows in
`left_out` with the reason "HealthSave sent this day too, and its data is used".

### Switching from one app to the other

**To HealthSave:** [connect it](../connect-healthsave.md) and send. The days it
sends replace the same days of Health Auto Export; older days stay. Then turn the
automation off.

**To Health Auto Export:** turn the automation on and stop HealthSave's sync.
Everything HealthSave sent stays. On the day you switch, HealthSave's numbers are
used even though that day may be incomplete; from the next day on, Health Auto
Export's are.

### If you go back to 1.8.0

Everything Health Auto Export sent stays, but 1.8.0 does not know the rule above.
A day that HealthSave sends while you are on 1.8.0 can count beside the same day
of Health Auto Export. After you update again, that day is put right when either
app sends it once more.

## Size of a request

One request can hold 50,000 rows and 16 MB. Days of totals are far below that.
Single heart rate records over months are not: turn on **Batch Requests**, or send
a week at a time with **Manual Upload**. A request with too many rows is refused
with `422` and stores nothing.

A full request of 50,000 rows can take a minute or more to store. If you send that
many, set **Request Timeout** in the app to 300 seconds.

## What is left out

- **GPS routes of workouts.** They are cut before anything is stored.
- Totals by week, month or year, because they cannot be split into days.
- The lowest and highest heart rate of a day or hour; the average is kept.
- Meal time and similar notes on blood glucose and insulin; the value is kept.
- Mindful minutes, handwashing, toothbrushing and sexual activity.
- State of mind, medications, symptoms, cycle tracking, ECG and heart rate
  notifications.
- Stand hours, unless Time Grouping is Days.
- Extra details of a workout, such as its minute by minute heart rate.
- A value with a unit that the server does not know.

Everything left out is named in the answer.

## Good to know

- **Nights sent as sums.** With Summarize Data on, the app sends how long each
  sleep stage lasted, not when. The lengths shown are right. The order of the
  stages in the night's picture is not known, so do not read anything into it.
- **Hours or days.** With Time Grouping on Hours or Minutes, the server adds the
  parts up to the day's total. Where a watch and a phone counted the same time,
  it is counted once.
- **Today** is the total up to the last request, not up to now.
- **Units** such as kJ, miles, pounds and mmol/L are converted.
- **More than one person:** each person uses their own `ingest` key, see
  [Participants](../operations/participants.md).

## The format

The body is one JSON object. These are the app's documented shapes, with made-up
values:

```json
{
  "data": {
    "metrics": [
      {"name": "step_count", "units": "count",
       "data": [{"date": "2026-11-03 00:00:00 +0300", "qty": 9120, "source": "Example Watch"}]},
      {"name": "heart_rate", "units": "count/min",
       "data": [{"date": "2026-11-03 00:00:00 +0300", "Min": 49, "Avg": 68, "Max": 151}]},
      {"name": "blood_pressure", "units": "mmHg",
       "data": [{"date": "2026-11-03 07:30:00 +0300", "systolic": 121, "diastolic": 78}]}
    ],
    "workouts": [
      {"id": "00000000-0000-4000-8000-0000000000a1", "name": "Outdoor Run",
       "start": "2026-11-03 08:00:00 +0300", "end": "2026-11-03 08:45:00 +0300",
       "duration": 2700, "distance": {"qty": 7.2, "units": "km"}}
    ]
  }
}
```

A night of sleep comes in one of two shapes:

```json
{"startDate": "2026-11-02 23:00:00 +0300", "endDate": "2026-11-02 23:40:00 +0300",
 "qty": 0.667, "value": "Core"}
```

```json
{"date": "2026-11-03 00:00:00 +0300",
 "sleepStart": "2026-11-02 23:00:00 +0300", "sleepEnd": "2026-11-03 06:30:00 +0300",
 "totalSleep": 7, "core": 4, "deep": 1, "rem": 2, "awake": 0.5}
```

The first is one stage with its times (Summarize Data off), the second is the sum
for a night (on). The server also reads the app's `automation-aggregation` header,
which says whether rows are hours or days.

The answer and the errors are in the [API reference](../../API_REFERENCE.md).
