# Apple Health in Home Assistant

Yes, it works, and there are three ways. Start with the first if a few current values are enough.

| Way | What you get in Home Assistant | What it costs |
|---|---|---|
| **1. Home Assistant's own iPhone app** | About 30 sensors with the latest value: steps, heart rate, HRV, sleep, weight and more | Free |
| **2. Observatory over MQTT** (this repository) | 16 sensors with a 7-day HRV average, one device for each watch or app that sent data, a ready-made dashboard, three automations. Your readings also stay in a database on your server | The server is free. In the HealthSave app, sending the last 7 days by hand is free; automatic sending needs Pro |
| **3. The HealthSave app writes sensors directly**, no server | A small set of sensors named `sensor.healthsave_…` | Needs Pro |

HealthSave Pro is one payment, [$24.99 in the US](https://healthsave.app/pricing/?utm_source=github-observatory), with no subscription.

**One limit is the same for every app.** An iPhone does not let any app read Apple Health while it is locked. New values arrive after you unlock it, so do not build an automation that must react within seconds.

## 1. Home Assistant's own app

In the Home Assistant app on your iPhone, open **Settings → Companion app → Sensors → Apple Health Sensors** and switch on what you want. All of them are off until you do. The [Home Assistant documentation](https://companion.home-assistant.io/docs/core/sensors/) lists every sensor.

It sends the latest values, not the years that are already on your phone.

## 2. Observatory over MQTT

You need a computer that stays on, with Docker, and Home Assistant 2024.10 or later.

1. Install Observatory on that computer:

   ```bash
   curl -fsSL https://raw.githubusercontent.com/umutkeltek/healthsave-observatory/main/install.sh | bash -s -- --basic --lan
   ```

2. Install [HealthSave](https://apps.apple.com/app/apple-store/id6759843047?pt=127599056&ct=github-observatory&mt=8) on the iPhone, scan the QR code the installer printed, and tap **Sync Latest Changes**.

3. Turn on the bridge. This starts an MQTT broker next to Observatory and prints its login:

   ```bash
   cd ~/healthsave-observatory
   HA_MQTT_ENABLED=true ./healthsave up --mqtt --home-assistant
   ```

   Already have a broker, such as the Mosquitto add-on? Use [your own broker](../integrations/home-assistant.md#existing-mqtt-broker) instead.

4. In Home Assistant, open **Settings → Devices & services → Add integration → MQTT**. Enter the address of the Observatory computer, port `1883`, and the login from step 3. Leave the rest as it is. Within a minute a device called **HealthSave Observatory** appears.

5. Add the dashboard and the automations from the [Home Assistant pack](../../integrations/home-assistant/pack/README.md). They use plain Home Assistant, without HACS or custom cards.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../assets/home-assistant/body-dashboard-dark.png">
  <img src="../assets/home-assistant/body-dashboard-light.png" alt="The Body dashboard in Home Assistant: last sleep, resting heart rate and HRV, graphs of the last seven days, and how old the data is">
</picture>

<sub>Home Assistant 2026.12 with made-up data.</sub>

The three automations:

- a message in the morning with last night's sleep, HRV and resting heart rate;
- softer, warmer light in the evening after a short night;
- a warning when no new data has arrived for some hours.

### If it does not work

| What you see | What to do |
|---|---|
| Home Assistant cannot connect to the broker | Use the computer's network address, not `localhost`. Port 1883 must be open on it |
| The device appears but the values are empty | Nothing has arrived from the phone yet. Open the Observatory dashboard: if Today is empty too, send again from the app |
| The dashboard says "entity not found" | Your sensors have other names, for example because you installed before v1.8.0. See [Older installs](../integrations/home-assistant.md#older-installs-change-to-the-current-names) |

## 3. Directly from the HealthSave app

If you want no server at all, the app can write its own sensors to Home Assistant with a long-lived access token. You set it up under Integrations in the app. It needs Pro.

Use the sensors for comfort and for looking at your own numbers. Do not use them for anything that must not fail, or for medical decisions.

More: [Home Assistant and MQTT, every setting](../integrations/home-assistant.md) · [Apple Health in Grafana](apple-health-grafana.md) · [Apple Health by API or webhook](apple-health-api-webhook.md) · [Apple Health without a cloud](apple-health-without-a-cloud.md)
