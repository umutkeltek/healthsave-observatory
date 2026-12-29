# Home Assistant And MQTT

New to this? [Apple Health in Home Assistant](../guides/apple-health-home-assistant.md) compares the ways and has the short steps. This page has every setting.

HealthSave Observatory can publish canonical health signals into Home Assistant so wearable and Apple Health data can appear in dashboards and reversible automations.

Recommended route:

```text
HealthSave Observatory -> MQTT -> Home Assistant
```

Home Assistant does not need database credentials. The HealthSave bridge reads the Observatory store, publishes retained MQTT discovery/state topics, and Home Assistant creates entities from MQTT discovery.

## Supported Paths

| Path | Recommended? | Why |
|---|---|---|
| HealthSave MQTT bridge | Yes | Home Assistant only talks MQTT; no DB credentials; works with an external or bundled broker |
| Direct SQL package | Legacy/example | Useful for learning the schema, but Home Assistant needs DB access |

## Existing MQTT Broker

Use this when you already run Mosquitto, EMQX, Home Assistant's MQTT add-on, or another broker:

```bash
HA_MQTT_ENABLED=true HA_MQTT_BROKER=mqtt.home.arpa healthsave up --home-assistant
```

The command keeps the address in `.env` for the next start. Set `HA_MQTT_USERNAME` and `HA_MQTT_PASSWORD` there too when your broker requires credentials. Avoid putting MQTT passwords directly in shell history.

Bridge service: `homeassistant-mqtt`.

## Bundled Broker

Use this when you want HealthSave to run Mosquitto in the same Docker Compose stack:

```bash
HA_MQTT_ENABLED=true healthsave up --mqtt --home-assistant
```

This starts:

- `mqtt` - bundled Mosquitto broker, profile `mosquitto`.
- `homeassistant-mqtt` - HealthSave bridge, profile `home-assistant`.

The bundled broker publishes host port `1883` by default so a Home Assistant instance on the same LAN can connect to the host IP.

The broker requires a login when `MOSQUITTO_USERNAME` and `MOSQUITTO_PASSWORD` are set in `.env`. `healthsave setup` generates both for new installs, and `healthsave up --home-assistant` prints them. Enter the same broker address, username and password in Home Assistant's MQTT integration. The bridge uses this login too when `HA_MQTT_USERNAME` and `HA_MQTT_PASSWORD` are empty.

An older `.env` without these values keeps the broker anonymous, so anyone who can reach port 1883 can read your health topics, and `docker compose logs mqtt` warns about it. To add a login, set both values, restart with `healthsave up --mqtt --home-assistant`, then update Home Assistant's MQTT integration. Base config: `deploy/mosquitto/mosquitto.conf`; authentication is added at start by `deploy/mosquitto/entrypoint.sh`.

## Published Topics

The bridge publishes retained state and Home Assistant discovery topics.

Aggregate parent device:

- State topic: `observatory/sensor/state`
- Discovery topics: `homeassistant/sensor/observatory/<metric>/config`
- Availability topic: `observatory/status`

Default parent entities:

- `sensor.healthsave_observatory_heart_rate`
- `sensor.healthsave_observatory_hrv`
- `sensor.healthsave_observatory_hrv_7d_avg`
- `sensor.healthsave_observatory_resting_heart_rate`
- `sensor.healthsave_observatory_last_sleep_hours`
- `sensor.healthsave_observatory_sleep_duration`
- `sensor.healthsave_observatory_sleep_efficiency`
- `sensor.healthsave_observatory_steps_today`
- `sensor.healthsave_observatory_steps_synced_at`
- `sensor.healthsave_observatory_active_calories`
- `sensor.healthsave_observatory_blood_oxygen`
- `sensor.healthsave_observatory_recovery_score`
- `sensor.healthsave_observatory_strain`
- `sensor.healthsave_observatory_latest_medication_status`
- `sensor.healthsave_observatory_room_state`
- `sensor.healthsave_observatory_source_model`

Home Assistant makes these ids from the device name and the sensor name. The [pack README](../../integrations/home-assistant/pack/README.md#entity-ids) says what each one holds. If yours start with `sensor.healthsave_` instead, see [Older installs](#older-installs-change-to-the-current-names).

Per-source sub-devices:

- State topic: `observatory/source/<slug>/state`
- Discovery topics: `homeassistant/sensor/observatory_<slug>/<metric>/config`
- Metrics: `heart_rate`, `hrv_latest_ms`, `steps_today`, `last_sleep_hours`

Sub-devices link to the parent HealthSave Observatory device through Home Assistant `via_device`, so they appear as separate devices under the Observatory.

A source has only the metrics that are stored under its name. For data from Apple Health, heart rate, HRV and steps of every watch and app are together under `apple-health-healthsave` (slug `apple_health_healthsave`). Last night's sleep is under the name of the watch or app that recorded it, for example Apple Watch (slug `apple_watch`).

## Defaults

| Setting | Default |
|---|---|
| Discovery prefix | `homeassistant` |
| State prefix | `observatory` |
| Device identifier | `observatory` |
| Device name | `HealthSave Observatory` |
| Publish interval | `60` seconds |
| Per-metric readiness entities | Off |
| Source slug allowlist | Empty (publish all sources) |
| Person published (`HEALTHSAVE_BRIDGE_OWNER`) | The default owner (the person your `.env` `API_KEY` maps to) |

The bridge publishes exactly one person. Every query it runs is filtered to that person's `owner_id`, so on an Observatory that also holds participants (see [Participants](../operations/participants.md)) their heart rate, sleep and steps never reach your Home Assistant. Leave `HEALTHSAVE_BRIDGE_OWNER` empty for the primary person, or set it to another owner UUID (listed by `GET /api/v2/owners`) to publish that person instead. A malformed UUID stops the bridge at start rather than falling back. Discovery topics and entity IDs do not change.

Set `HA_MQTT_READINESS_ENTITIES=true` only when you want per-metric readiness discovery entities. Readiness fields remain in the aggregate JSON state payload when this is off.

Set `HA_MQTT_SOURCE_SLUGS` to a comma-separated allowlist when Home Assistant should expose only selected source devices:

```bash
HA_MQTT_SOURCE_SLUGS=apple_health_healthsave,apple_watch
```

With `apple_watch` alone you get its sleep, but no heart rate, HRV or steps.

## Older Installs: Change To The Current Names

Installs made before v1.8.0 wrote the device name `HealthSave` into `.env`, so their entities are called `sensor.healthsave_…`. The dashboard and the automations of the [Home Assistant pack](home-assistant-pack.md) expect `sensor.healthsave_observatory_…`. An update never changes a bridge that is already running, because your own dashboards may use the old names. If the bridge was off, the update gives it the current names when you first turn it on.

To change a running bridge:

1. Stop the bridge:

   ```bash
   docker compose --profile home-assistant stop homeassistant-mqtt
   ```

2. In Home Assistant, open **Settings → Devices & services → MQTT**, open the device **HealthSave** and delete it. Do the same with the devices of your sources, for example **Apple Watch** and **apple-health-healthsave**. This also removes their old messages from the broker. If you leave a device there, its new entities get names that end in `_2`.
3. Set these three lines in `.env`:

   ```bash
   HA_MQTT_STATE_TOPIC_PREFIX=observatory
   HA_MQTT_DEVICE_IDENTIFIER=observatory
   HA_MQTT_DEVICE_NAME=HealthSave Observatory
   ```

4. Start it again: `./healthsave up --mqtt --home-assistant`, or without `--mqtt` if you use your own broker.
5. Change the ids in your own dashboards and automations. The history under the old names stays under the old names.

The names `sensor.healthsave_*` also belong to the HealthSave iPhone app, which can write to Home Assistant directly. With both running, the old names can collide, and the bridge writes a warning about it at start.

To keep the old names for a while next to the new ones, publish both. The second set gets its own device:

```bash
HA_MQTT_LEGACY_STATE_TOPIC_PREFIX=healthsave
HA_MQTT_LEGACY_DEVICE_IDENTIFIER=healthsave
HA_MQTT_LEGACY_DEVICE_NAME=HealthSave
```

## Direct SQL Example

Older direct-SQL examples remain available:

- `integrations/home-assistant/healthsave-package.yaml`
- `integrations/home-assistant/secrets.example.yaml`

Minimal example:

```yaml
sensor:
  - platform: sql
    db_url: !secret healthsave_db_url
    queries:
      - name: HealthSave Latest Heart Rate
        query: "SELECT value FROM heart_rate ORDER BY time DESC LIMIT 1;"
        column: "value"
```

Use this only if you deliberately want Home Assistant to connect to TimescaleDB.

## Dashboards And Automations

For a ready-made set built on the MQTT bridge, see the [Home Assistant pack](home-assistant-pack.md): three automation blueprints and a Body dashboard that use plain Home Assistant cards.

Older example files:

- `integrations/home-assistant/README.md`
- `integrations/home-assistant/nervous-system-core-package.yaml`
- `integrations/home-assistant/dashboards/nervous-system-core.raw-lovelace.json`

The example dashboard shows HRV against a 7-day baseline, derived recovery/readiness signals, recent sleep, resting HR, SpO2, and source attribution.

Example automations are disabled by default. Edit entity IDs such as `light.your_room_light`, review thresholds, and enable them manually.

## Safety

Use HealthSave signals for personal dashboards and reversible comfort automations only. Do not use health signals for safety-critical automation, access control, medical decisions, or anything that could harm someone if data is delayed, incomplete, or wrong.
