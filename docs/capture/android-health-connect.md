# Android Health Connect

HealthSave for Android reads [Health Connect](https://developer.android.com/health-and-fitness/health-connect),
where Android phones keep health data from their apps and watches, and sends it
to your own server. It is in a closed test on Google Play that anyone can join:
[join the test group](https://groups.google.com/g/healthsave-test) with your
Google Play account, then
[tap "Become a tester"](https://play.google.com/apps/testing/com.healthsave.android).

Your server should be version 1.9.8 or newer. Versions before 1.9.7 counted a corrected
record twice. With 1.9.7, a day or a night could be too low for a person with two Android
phones.

## An https:// address comes first

**HealthSave for Android sends only over HTTPS.** The address of a server at home,
such as `http://192.168.1.20:8000`, works for an iPhone and not for Android. The
app then says "Android only sends health data over HTTPS".

| Way | What you need | The address for the app |
|---|---|---|
| [Tailscale](../operations/remote-access.md): private, opens no port on your router | a free Tailscale account, and its app on the phone | `https://healthsave-observatory.<tailnet>.ts.net:8443` |
| [Your own reverse proxy](../operations/reverse-proxy.md) | a domain, and a certificate that Android trusts | `https://health.yourdomain.com` |

If you have neither, take Tailscale. Android does not accept a certificate that
you signed yourself.

## Connect the phone

1. On the server, print the pairing code with your https:// address:

   ```bash
   healthsave pair --url https://healthsave-observatory.<tailnet>.ts.net:8443
   ```

2. Scan it with the phone's camera and open the link. HealthSave shows the server
   and asks before it saves. You can also type the address and the key under
   **Settings**.
3. Tap **Test connection**.
4. Choose what is sent under **Settings → Data Scope**.
5. Tap **Sync now**.

The setup and the connection test are free. Sending to a server needs HealthSave
Pro, a one-time purchase. Pro is a separate purchase on each store.

If more than one person sends to this server, give each person a key of their own
first: [Participants](../operations/participants.md).

## How the numbers are counted

- Health Connect corrects a record under the same id. **Only the newest value counts.**
- Steps, distance, floors and active energy have a total for each day. When two apps
  on one phone count the same steps, the larger sum is the day's total.
  For example, if one app reports 3,000 steps and later another 5,000,
  and a second app reports 7,600, the day shows 8,000. Resting energy and
  exercise minutes follow the same rule when present.
- When you use both an iPhone and an Android phone, the iPhone total already
  includes its apps and rings. A larger Android total wins for that day. On
  dates without an iPhone total, the largest device total counts. Devices
  are never added together. This works even when the watch sends thousands
  of short readings. The [series API](../../API.md) returns the selected
  numbers in `day_totals` and identifies the unfinished date in `phone_today`.
- To get those totals in the AI connector, update both the server and the
  connector. An older version of either can still count both apps together.
- When two sleep apps on one phone wrote the same night, the app with the longest single
  record of that night counts.
- The day begins at midnight in the person's saved time zone.
- A record that you delete in Health Connect no longer counts (limits below). The server
  keeps the upload that it came with.
- The phone gives an app only the last 30 days before you first allowed it, unless
  you also allow the **full history** in Health Connect.

## Known limits

- **The same ring, watch or sleep app on an iPhone and an Android phone** has one name on
  both. Around the time that the iPhone has sent data under that name, a corrected record
  still counts twice, and the Android phone gives no day totals. Let the app write on one
  phone only. On Android: Health Connect, **App permissions**, the app. On an iPhone: the
  Health app, your picture, **Apps**, the app.
- **A record that you delete in Health Connect** leaves the server's numbers when three things
  are true: the app is version 1.2.0 or newer, the server is version 1.9.8 or newer, and
  the same installation of the app has sent the record. If you installed the app again since, it
  stays. If a second phone sent the same record, it stays until you have deleted it on both
  phones, and that needs server version 1.9.9 or newer. A heart-rate reading can stay even
  then. A record that is older than about 85 days when you delete it stays too: Health Connect
  removes old records by itself, and the app cannot tell the two apart.
- **One device under two spellings of its name.** If the server has stored one device under two
  spellings, for example Pixel 9 and PIXEL 9, a heart-rate reading that you delete on Android
  can stay in the server's numbers.
- The other limits are in the [changelog](../../CHANGELOG.md), under 1.9.9, 1.9.8 and 1.9.7.

## See also

- [Troubleshooting](../operations/troubleshooting.md#numbers-from-an-android-phone-were-too-high):
  numbers that were too high before 1.9.7.
- [Capture index](./index.md): every way data gets in.
