# Changelog

Every tagged release of HealthSave Observatory, newest first. Self-hosters
install tags, not `main`; see [RELEASING.md](RELEASING.md) for how a release is
cut and [UPGRADING.md](UPGRADING.md) for upgrade detail.

Versions follow [semantic versioning](https://semver.org): tag `vX.Y.Z`.
Plugins carry their own versions.

## [1.11.0] - 2027-01-02

Replay on the Timeline page can now answer a question about a week. Choose one or two targets, predict
how many days will meet them, and compare.

### Upgrade

- Run `healthsave update --to v1.11.0`. It backs up the database first if it is running. On TrueNAS,
  update the app when the catalogue offers 1.11.0.
- Did you start your server from the one file? Back up, then follow
  [Update](docs/one-file-install.md#update) in its guide.
- You can go back to 1.10.0: `git checkout v1.10.0`, then `healthsave up`. This version changes no
  table, so what your phone sent since the update stays. 1.10.0 has no questions, so it cannot open a
  question file that you downloaded. [More about going back](UPGRADING.md#going-back).
- **Do you come from a version before 1.9.14?** Read the part for 1.9.14 below, too. It
  closes published security holes in the web pages.

### Replay on the Timeline

- **My question** checks a week against one or two targets that you choose, for example more
  steps and enough sleep. Predict how many days will meet both, then compare the week with
  your prediction. Questions and blood draws are available to the primary person only.
- **One year** and **All history** let you look further back. If you change the last day of
  a trip, the comparison starts the next day. A return to your chosen range takes two
  consecutive days with readings in range for every selected measurement.
- Questions, revisions, notes, feelings and first reviews last only on the page. Leaving,
  reloading or signing out clears them. To return to a prediction later, choose **Show the
  evidence** and **Download question JSON**. In **Review a prediction later**, reopen your
  own file to recalculate the result from your current readings. The file contains health
  readings and device codes. It omits notes and question text. Feelings are optional.
- If you used an earlier preview, Replay no longer opens its browser records. Those records
  remain readable in browser storage after sign-out until you confirm **Remove earlier questions**.
- You can ask about a week using a model on your device if your browser already has one.
  The model reads only the question you type. Replay checks the answer against the dates and
  readings. Try it with sample data at `/demo`.
- Each source now says how it measures a day, for example "Daily sum" or "Longest session". If two
  sources measure in different ways, Replay says so and does not compare them. If they measure in the
  same way, it says on how many dates both have a reading. The replay file has new fields for this.

### Sample data

- The README and the setup guides now say how to open the demo before you connect an iPhone.
- The demo's Replay also shows heart rate variability (HRV). On the demo page the HRV finding, the
  HRV change (24% below the average, it said 18%), the score and the average steps now match its
  charts. The four bars under the score are visible, and the sleep time stays on one line.
- The README now gives 5.2 GB as the most disk space the programs take. It said 4.8 GB.

### Words that said too much

- The Activity page no longer says what your heart rate means for your health. It now says what each
  number is and how it is computed. "Cardiovascular load" is now called "Walking vs resting heart
  rate". Its number is computed as before.
- Three project pictures and three documents said that raw health data never leaves your host. It does
  when you send it, for example when you download an export. They now say so.

### Known limits, not new

- If you rename a medicine on the iPhone and the app then sends the whole history again, its doses
  are stored a second time, as in 1.10.0. Compare the number with Apple Health before you use it.
- If the server has stored one device under two spellings of its name, for example Pixel 9 and
  PIXEL 9, a heart-rate reading that you delete on Android can stay in the server's numbers.
- A heart-rate reading that two Android phones sent can stay even after you delete it on both.

## [1.10.0] - 2027-01-01

You can now start the whole server from one downloaded file. New on the Timeline page: Replay shows
the week before and the week after a day you choose.

### Upgrade

- Run `healthsave update --to v1.10.0`. It backs up the database first if it is running. On TrueNAS,
  update the app when the catalogue offers 1.10.0.
- You can go back to 1.9.18: `git checkout v1.9.18`, then `healthsave up`. This version changes no
  table, so what your phone sent since the update stays. [More about going back](UPGRADING.md#going-back).
- **Do you come from a version before 1.9.14?** Read the part for 1.9.14 below, too. It
  closes published security holes in the web pages.

### Start from one file

- For a **new, empty server**: copy one Compose file into your server dashboard and start it. There
  is no checkout, no password to fill in and no second file. Open the dashboard at once, because
  the first visitor sets the password. Then pair your iPhone. [Guide](docs/one-file-install.md).
- Do you already run Observatory? Keep your installation as it is. This file is not an update for it.
- The one file leaves out Grafana and the optional AI model.

### Replay

- Open **Timeline** and choose a saved moment, a blood draw or any day of the last 83 days. Replay
  shows sleep, steps, resting heart rate and heart rate variability for the seven days before and
  after it, with the middle value of each week.
- It compares only when both weeks have at least four days with readings. Days without a reading stay
  empty. If two devices disagree, it says so. The order of events alone cannot show a cause.
- On a server that several people use, each person's days start at the hour that person chose. Steps
  and resting heart rate always count from midnight. For a person in another time zone than the
  server's saved one, Replay shows a message and no chart.
- It reads what is already on your server. You can save the numbers as a file; names and notes stay
  out of it, and nothing is sent to an AI. `/demo` shows it with sample data.

### For your own scripts

- `GET /api/v2/metrics/{metric_id}/daily` now returns `day_boundary_minutes`, the start of the day
  in minutes after midnight for this request. Replay requests midnight for steps. Resting heart rate,
  walking heart rate average and daily totals keep their calendar dates regardless of this setting.
  For a participant key without its own settings, the field is `null`.

### Known limits, not new

- If you rename a medicine on the iPhone and the app then sends the whole history again, its doses
  are stored a second time, as in 1.9.18. Compare the number with Apple Health before you use it.
- A heart-rate reading that you delete on Android can stay in the server's numbers in two cases. The
  server has stored one device under two spellings of its name, for example Pixel 9 and PIXEL 9. Or
  two phones sent the same reading, even when you delete it on both.

## [1.9.18] - 2026-12-30

**Does more than one person send data to your server? Update now.** On a shared server, the
heart-rate trend, the unusual-heart-rate check and the daily briefing could show or count hourly
averages of another person. This version closes that fault.

### Upgrade

- Run `healthsave update --to v1.9.18`. On TrueNAS, update the app when the
  catalogue offers 1.9.18.
- **Do you come from a version before 1.9.14?** Read the part for 1.9.14 below, too. It
  closes published security holes in the web pages.
- The update adds two small tables and reads your heart-rate history once. It changes and
  deletes no stored reading and no saved hour. In our test with one year of readings, one a
  minute, this step took less than a second.
- You can go back to 1.9.17: `git checkout v1.9.17`, then `healthsave up`. The new tables can
  stay, and no reading is lost. After going back, 1.9.17 can mix people again on a shared
  server, so switch analysis off there until you are on 1.9.18 again. Late readings are missing
  again, and hours that 1.9.18 holds back are shown again.
  [More about the way back](docs/operations/backup-and-migrations.md#heart-rate-history-on-shared-servers).

### Heart rate on a server that several people use

- The server saves an average for each hour, and these saved hours do not name the person. After
  single readings had been deleted or removed by age, a saved hour could count for the wrong
  person. Now, once two people have sent heart rate to a server, each person's trend, check and
  briefing use only that person's own single readings.
- On such a server, saved hours whose single readings are gone are no longer shown to anyone,
  because nobody can tell whose they are. The saved rows stay in the database. The page does not
  tell you that hours are missing.
- **One person, and you removed old readings yourself?** Then some of those old hours can also
  leave your trend. The saved rows stay. This command, run in the Observatory folder, counts the
  hours that are held back:

  ```bash
  docker compose exec db psql -U healthsave -d healthsave -c "SELECT count(*) FROM unattributed_heart_rate_hours;"
  ```

  On a server that already had readings from two people before the update, it can say 0 although
  old hours are held back.
- Do you have a dashboard of your own that reads the table `hr_hourly`? That table still mixes
  people. Read `heart_rate` with `owner_id` instead.

### Readings that arrive late

- A heart-rate reading that is more than 3 days old when it reaches the server now counts in
  the trend, the check and the briefing. Before, its hour was missing.
- Known limit: if that hour already had a saved average, for example because half of its
  readings came earlier, the saved average stays as it was.

### Speed

- Scripts that write straight into the table `heart_rate` take about 1.9 times as long. Uploads
  from a phone take about 3 to 5 % longer.
- A view of one whole year can take about 1.5 times as long to load.

## [1.9.17] - 2026-12-30

### Upgrade

- Run `healthsave update --to v1.9.17`. On TrueNAS, update the app when the
  catalogue offers 1.9.17.
- **Do you come from a version before 1.9.14?** Read the part for 1.9.14 below, too. It
  closes published security holes in the web pages.
- You can go back to 1.9.16 at any time: `git checkout v1.9.16`, then `healthsave up`.
  Nothing that is stored changes.
- No table changes, so the update does not work through your history.

### Heart rate from Android

- A heart-rate reading that you delete on your Android phone now also leaves the hourly
  averages the server had already saved. The unusual-heart-rate check, the daily briefing and
  the trend no longer count it.
- Known limit, as before: a reading that is more than 3 days old when it reaches the server is
  still missing from the trend and the check.

## [1.9.16] - 2026-12-29

### Upgrade

- Run `healthsave update --to v1.9.16`. On TrueNAS, update the app when the
  catalogue offers 1.9.16.
- **Do you come from a version before 1.9.14?** Read the part for 1.9.14 below, too. It
  closes published security holes in the web pages.
- You can go back to 1.9.15 at any time: `git checkout v1.9.15`, then `healthsave up`.
  Nothing that is stored changes.
- No table changes, so the update does not work through your history.

### Messages

- The weekly note now tells the answer of a habit test once. Before, an answer that came on
  Sunday after the hour of the note was never told, because the next note thought it was a
  week too old. If a note went out late on Monday, the same answer could also stand in two
  notes; that came with 1.9.15.
- If a weekly note could not be delivered, the next one tells the answer, up to 30 days after
  the test ended. If a new test already runs, the note has a line for each.
- With **Include numbers** switched on, the note now names the same difference as the page.
  Before, the page could say 5.4 bpm and the note 5.5.

## [1.9.15] - 2026-12-29

### Upgrade

- Run `healthsave update --to v1.9.15`. On TrueNAS, update the app when the
  catalogue offers 1.9.15.
- **Do you come from a version before 1.9.14?** Read the part for 1.9.14 below, too. It
  closes published security holes in the web pages.
- You can go back to 1.9.14 at any time: `git checkout v1.9.14`, then `healthsave up`.
  Nothing that is stored changes.
- No table changes, so the update does not work through your history.

### Messages

- When the server was off at the hour of the weekly note, the note goes out up to a day
  later. Its line about a running habit test now names the side of the day it is sent.
  Before, it could say "until tonight" about the evening before, next to a message that
  named the other side.

## [1.9.14] - 2026-12-29

### Upgrade

- Run `healthsave update --to v1.9.14`. On TrueNAS, update the app when the
  catalogue offers 1.9.14.
- **Do you come from a version before 1.9.8?** Read the upgrade parts below first, back to
  your version.
- You can go back to 1.9.13 at any time: `git checkout v1.9.13`, then `healthsave up`.
  Nothing that is stored changes.
- No table changes, so the update does not work through your history.
- **Can your web page be reached from the internet? Update soon.** The web pages now use
  Next.js 16.5.3. The older one in 1.9.13 has published security holes, and some are rated
  critical.

### Buttons that stayed on "Working…"

- After a press, a button on a page could stay grey or on "Working…" although the server had
  saved the change. Only a reload helped. In our test of "I did not manage it today" and
  "Take it back", this happened to 24 of 120 quick presses on a small server. With the new
  Next.js it was 0 of 120.

### Test a habit

- The form now says what is missing next to the grey "Start the test" button.
- A field that is full now says so. Before, the end of a long text was cut without a word.
- If the server does not answer, the page says that in words. Before, it showed an internal
  address. This applies to the other buttons that save something, too.
- The difference in an answer now agrees with the two averages beside it. Before, 60.7 and
  55.3 could stand next to 5.5. The calculation and the stored answers are the same.
- One very long word no longer pushes Today out of the screen.

### More than one person

- When you view another person, Experiments, Test a habit, Findings and Blood tests now say
  that they belong to the primary person. Before, they said the server could not be reached.

### Known limits

- The known limits of 1.9.13 below still apply.

## [1.9.13] - 2026-12-27

### Upgrade

- Run `healthsave update --to v1.9.13`. On TrueNAS, update the app when the
  catalogue offers 1.9.13.
- **Do you come from a version before 1.9.8?** Read the upgrade parts below first, back to
  your version.
- You can go back to 1.9.12 at any time: `git checkout v1.9.12`, then `healthsave up`. The
  pages then show the numbers of 1.9.12 again. A reading that this version switched off
  because it was stored twice stays switched off; nothing was deleted.
- No table changes, so the update does not work through your history.

### A day of single walks

- If your phone sends single walks and no daily total, Today, Activity and Explore now
  show the same number. Before, Activity could show one walk where the whole day belongs,
  for example 3,001 steps instead of 6,002.
- Today no longer says "Welcome" to such a home.
- If your iPhone sends daily totals and single walks, the small cards on Data now show the
  day's total. Before, they showed the last walk, for example 2,705 steps instead of 6,012.
- With an Android phone, the small charts on Data and Today and the goal line now draw
  daily totals too.

### Old versions of the iPhone app

- HealthSave before 1.7.2 sent readings without Apple Health's own number. When the app
  later sent the same reading again with that number, both counted. The older one is now
  switched off when the new one arrives, and nothing is deleted. This happens only for a
  reading that the old iPhone app surely sent.
- HealthSave 1.7.2 and older did not name the day of a daily total. East of London the
  export, the sync coverage and the Grafana activity panels showed it one day early. They
  now show the day it was where the phone was.

### Also fixed

- When the database takes too long, the server now asks the phone to send the upload
  again. Before, the phone gave that upload up. If you have set `DB_STATEMENT_TIMEOUT_MS`
  and the same upload keeps coming back, raise that number.
- Heart rate readings you deleted on the phone no longer count in the hourly average.
- `healthsave` now reads a line such as `export API_HOST_PORT=8123` in `.env`.

### Known limits

- A reading that is already stored twice counts twice until the phone sends it again. If
  the server no longer has the old upload, or if the upload log is off, both stay. Sleep
  stages are not covered.
- If your home has daily totals from an iPhone, a day without one stays empty in Activity,
  while Explore adds up that day's walks.
- Home Assistant and the daily table of the export have no step count for a home that
  sends only single walks. As before, the value is missing, not wrong.
- With an old iPhone app in New Zealand in summer, and all year in Samoa, Tonga and a few
  other Pacific islands, days still show one day early if no time zone is saved, or another
  one. Open the web page once: it saves your time zone. You can also set it in Settings.
- The public Grafana board and the ready-made Home Assistant package still use the stored
  day of an old iPhone app.
- If the phone and the server's saved time zone are about 12 hours or more apart, Activity
  and Explore can show a day one day off. As before. The export, the sync coverage and the
  Grafana activity panels show the right day.
- After an update from an iPhone app of 1.7.2 or older: if the phone sends the activity
  rings of a day again but not its steps, the active calories and stand hours of that day
  show one day late in the export and Grafana, and one extra day appears. This is rare. A
  Backfill from the phone puts it right.
- When a phone sends one part of a night again, without the rest, the export lists that part
  as a row of its own. "Last Sleep Hours" in the ready-made Home Assistant package can then
  show the part instead of the whole night. If it is the first part, the night looks shorter
  in Grafana, Home Assistant and the export until the rest arrives. As before.

## [1.9.12] - 2026-12-26

### Upgrade

- Run `healthsave update --to v1.9.12`. On TrueNAS, update the app when the
  catalogue offers 1.9.12.
- **Do you use the AI connector? Update it too.** After the server, run `healthsave mcp` on it
  again and paste the new line into your AI client. In Claude Code, run
  `claude mcp remove healthsave` first, because it does not replace a server it already has.
- **Do you come from a version before 1.9.8?** Read the upgrade parts below first, back to
  your version.
- You can go back to 1.9.11 at any time: `git checkout v1.9.11`, then `healthsave up`. The
  Health Age page is then gone and charts show the numbers of 1.9.11 again. Nothing that is
  stored changes.

### Health Age, a new page

- Health Age puts four of your averages on an age scale: resting heart rate, daily
  steps, sleep and weekly cardio. You type your age, choose Calculate and see one
  number with the averages behind it. Your age is not saved.
- It needs Apple Health readings from an iPhone, with at least 14 days of each average
  in the last 90 days. In most homes the readings you have already sent are enough. If
  not, the page says what is missing. Readings from an Android phone do not count.
- If two of your watches share a name, the page may not be able to tell them apart. When
  it sees that this could change the result by more than half a year, it shows no number
  and says why. It cannot see every case.
- "Try your own" shows the result for other steps, sleep or cardio.
- The formula comes from a 2026 study that has not been peer reviewed yet. The page links
  to it. Health Age is not a medical test, and the study does not say how far off the
  number can be for one person.

### Explore

- A busy watch no longer cuts a month of heart rate short. Daily, weekly
  and weekday charts and their saved views use the full range, even with
  more than 5,000 readings. Each reading counts once toward the average.
- Explore now counts each walk once. If your iPhone sends a daily total,
  Explore uses it instead of adding the walks again. On days without a
  total, it adds up the readings. Older days stay in the chart even when
  you have more than 5,000 readings.
- Daily and weekly activity averages use finished days with data. Today
  still counts toward sums. Views you pinned to Today follow the same rules.
- Today names the source of the step count when devices overlap.

Your saved readings and database tables stay as they are.

## [1.9.11] - 2026-12-26

### Upgrade

- Run `healthsave update --to v1.9.11`. On TrueNAS, update the app when the
  catalogue offers 1.9.11.
- **Do you use the AI connector? Update it too.** After the server, run `healthsave mcp` on it
  again and paste the new line into your AI client. In Claude Code, run
  `claude mcp remove healthsave` first, because it does not replace a server it already has.
- **Do you come from a version before 1.9.8?** Read the upgrade parts below first, back to
  your version.
- You can go back to 1.9.10 at any time: `git checkout v1.9.10`, then `healthsave up`. Nothing
  that is stored changes. If two apps on one Android phone counted the same walk, charts and
  the connector then show the old, wrong numbers for those days again.

### Daily activity

- If two Android apps count the same walk, Today, Activity, Explore sums and the
  connector now use the phone's daily total from the export. This covers steps,
  distance, flights climbed, active and resting calories, and exercise minutes.
  You can still see the individual readings.
- If you leave your old iPhone at home, a larger daily count from your Android
  phone now shows up. The iPhone total already includes its apps and rings.
  On days without an iPhone total, you see the device that counted most that
  day. Observatory never adds two devices' counts together.
- If you use both phones and your watch sends thousands of readings, older
  days now keep their full counts in charts and in the connector's averages.
- A year of steps can take longer to load if you use two devices. The page now
  waits up to 30 seconds for long ranges, so the chart no longer stays empty.
- The connector keeps today's unfinished phone total out of full-day averages.
  Update both the server and the connector to get these changes.
- A read key can now open its own person's daily charts. If that person uses
  the household's time zone, the reply leaves its name out. The days still
  follow that time zone, so someone can work out the UTC offset from their
  readings.

### Running Observatory at home

- If you set `API_HOST_PORT`, startup, status, diagnostics and updates check that
  address and port, including a binding like `127.0.0.1:8000`. An explicit
  `API_URL` still takes priority.
- After `docker compose restart`, Observatory waits up to a minute for the
  database to start. A wrong password still gives an error right away.

Your saved readings and database tables stay as they are.

## [1.9.10] - 2026-12-26

This version stops calls to the internet that nobody turned on, and it repairs the bundled
message broker for Home Assistant. No reading and no table changes.

### Upgrade

- Run `healthsave update --to v1.9.10`. On TrueNAS, update the app when the
  catalogue offers 1.9.10.
- The update restarts the database container once.
- **Do you come from a version before 1.9.8?** Read the upgrade parts below first, back to
  your version.
- You can go back to 1.9.9 at any time: `git checkout v1.9.9`, then `healthsave up`. The
  numbers stay as they are there.

### Fixed: calls to the internet

- **The database no longer sends usage reports to its maker.** Observatory stores your data in
  TimescaleDB. Up to 1.9.9 it sent reports to `telemetry.timescale.com`: every hour in the first
  12 hours, then once a day, for our database and for the server's own database `postgres`. We had
  not switched that off, and our privacy pages said that no such call was made. That was wrong.
  - In the report: a random number for the database, the versions of the database and of the
    operating system, the type of processor, when the database was made, how big it is, how many
    tables and rows it has, which built-in functions were used, how often its own background
    jobs ran, and the error codes they ended with. As with every connection, the receiver sees the internet address it comes from.
  - Not in the report: readings, dates of readings, names, passwords or keys.
  - It stops with this update. Each start and update of Observatory also turns it off in a
    restored or new database, and on a database server of your own.
  - If you cannot update now, run this once in the server's folder:

    ```bash
    docker compose exec db psql -U healthsave -d healthsave -c "ALTER SYSTEM SET timescaledb.telemetry_level = 'off'" -c "SELECT pg_reload_conf()"
    ```

- **The bundled Grafana no longer calls out by itself.** It fetched plugin keys from
  `grafana.com`, asked `gravatar.com` for a profile picture, and its front page loaded the blog
  of its maker in your browser. All three are off, and Grafana now opens on the Overview
  dashboard.

### Fixed: Home Assistant and the bundled broker

- **The bundled broker comes back after a restart or a power cut.** With a login set, it stopped
  with "Permission denied" at its second start, and Home Assistant got nothing more.
- `HA_MQTT_BROKER=... healthsave up --home-assistant` keeps the address for the next start.
- `healthsave down` also stops the optional services, such as the broker and the bridge. Your
  data stays. A plain `healthsave up` does not start them again, so `down` prints the line that
  does, for example `healthsave up --mqtt --home-assistant`.
- The log of the bridge says "publishing" only when it is connected to the broker.

### Known limits

- A new installation on TrueNAS can still send two of these reports in its first seconds. There
  the database starts before Observatory can switch them off. It is empty at that time.
- The other limits of 1.9.9 and 1.9.8 below still hold.

## [1.9.9] - 2026-12-25

This version is for people who send from HealthSave for Android, above all from two or more
phones that share their Health Connect records. Nothing else changes, and what the server has
stored from an iPhone stays as it is.

### Upgrade

- Run `healthsave update --to v1.9.9`. On TrueNAS, update the app when the
  catalogue offers 1.9.9.
- **Do you come from a version before 1.9.8?** Read the upgrade parts below first, back to
  your version.
- You can go back to 1.9.8 at any time: `git checkout v1.9.8`, then `healthsave up`. The
  numbers stay as they are there.

### Fixed, for Android

- **A record that you deleted on both phones no longer counts.** When two Android phones had
  sent the same Health Connect record, it stayed on the server for good, also after you had
  deleted it on both. Now it leaves the day, the night and the total with the last phone that
  deletes it. With three phones, all three have to delete it.
- As long as one phone still has the record, it stays. It also stays when a phone sent it
  again after deleting it, and when the server cannot be sure that no phone has it.
- **A record that you deleted and then put back unchanged counts again.** The server took it
  for an upload that it already had, and the reading stayed away. This happened with one
  phone too.

### Known limits

- A record that both phones had already deleted while the server ran 1.9.8 stays. When only
  one phone had deleted it by then, the server remembers that, and the record leaves when the
  other phone deletes it too.
- A record that was deleted and put back unchanged while the server ran 1.9.8 stays away until
  the app sends it again. With two phones it can still count, and then it leaves when the
  other phone deletes it.
- An app that was installed again counts as another phone. What only the earlier installation
  could delete stays.
- The other limits of 1.9.8 below still hold.

## [1.9.8] - 2026-12-25

This version is mostly for people who send from HealthSave for Android. What the server has
stored from an iPhone stays as it is.

### Upgrade

- Run `healthsave update --to v1.9.8`. On TrueNAS, update the app when the
  catalogue offers 1.9.8.
- **Do you come from a version before 1.9.5?** Read the upgrade part of 1.9.5 below first.
  That update moves stored day totals.
- After the update the server goes once more through the uploads that it keeps from Android
  phones, in the background. It answers and takes uploads meanwhile. Until it is done, a day
  that two Android phones share can change, a new reading from Android can be missing from the
  day's total in Grafana, and a record that is corrected meanwhile can count twice. All of
  this is right again at the end. `docker compose logs api | grep "older uploads from
  Android"` shows when it is done.
- You can go back to 1.9.7 at any time: `git checkout v1.9.7`, then `healthsave up`. No
  reading is lost. But for a person with two Android phones, the web pages of 1.9.7 show the
  old, too low days again, and after new uploads Grafana can show them too. After the next
  update the server goes through the uploads again and puts them right.

### Added, for Android

- **A record that you delete in Health Connect no longer counts on the server.** This needs
  HealthSave for Android 1.2.0 or newer. The reading, the night and the day's total are
  counted again without it, on the web pages, in Home Assistant and in Grafana. Nothing is
  erased: the server keeps the upload that the record came with. If you enter the reading
  again, it counts again.
- While the server still repairs older uploads (see 1.9.7), or still reads a phone's many
  uploads for the first time, it answers "not yet", and the app asks again later.

### Fixed, for Android

- **Two Android phones of one person that hold the same readings.** The day or the night of
  one of them could be too low: 400 steps instead of 650, or two hours of sleep instead of
  four. Now a reading counts for each phone that sent it, and still only once on each. Your
  older numbers are put right without sending anything: after the update the server goes
  through the stored uploads from Android once more, in the background.
- When a record was corrected or deleted, the same reading of another record could leave
  with it. Now it stays, for as long as one record holds it.

### Fixed

- When the first uploads of a new device arrived together, the server could refuse all but
  one of them with an error 500. The app sent them again, so nothing was lost. Now they are
  almost always stored at once.
- **Observatory Care: after each renewal, fetch the licence again** with `healthsave license
  fetch CODE`, every month or every year. The server never asks whether you paid, so without
  the new file Care features and scheduled backups stop 14 days after the expiry date. The
  messages about an ended licence, the activation and the Care guide now say so.
- **The first pages of an empty server speak to both phones.** Today, Sleep, the data card,
  Settings and the pairing page named only the iPhone, and promised everybody "the last 7
  days for free". That is true for the iPhone. On Android, setup and the connection test are
  free, and sending to a server needs Pro and an https:// address. Each phone now has its own
  line. "Explore your data" is gone from Today while there is no data.

### Known limits

- These stay on the server: a record that was sent before the app was installed again, a
  record that a second phone sent too (1.9.9 removes it when both phones have deleted it), a
  record under a name that an iPhone uses too, and a record that began more than about 85
  days before you deleted it. Health Connect removes old records by itself, and the app
  cannot tell the two apart.
- When two records of one phone begin at the same second, the older tables, which Grafana
  reads, keep one of them. After you delete one, they show the other.

## [1.9.7] - 2026-12-25

This version is for people who send from HealthSave for Android. What the server has stored
from an iPhone stays as it is, also for a person with both phones, and also when the iPhone
sends while the server repairs older uploads.

### Upgrade

- Run `healthsave update --to v1.9.7`. On TrueNAS, update the app when the
  catalogue offers 1.9.7.
- **Do you come from a version before 1.9.5?** Read the upgrade part of 1.9.5 below first.
  That update moves stored day totals.
- **After the update the server repairs what came from an Android phone.** It does this in
  the background, and it answers and takes uploads meanwhile. It goes through the uploads
  that it keeps, oldest first. `docker compose logs api | grep "older uploads from Android"`
  shows when it is done.
- **Every row that it changes is kept as it was** in the new table `phone_record_changes`.
- You can go back to 1.9.6 at any time: `git checkout v1.9.6`, then `healthsave up`. The
  repaired numbers stay repaired there.
  [Troubleshooting](docs/operations/troubleshooting.md) has the command that brings the old
  rows back, if you want them.

### Fixed, for Android

- **A corrected record counts once.** Health Connect corrects a record under the same id.
  The server kept both values: a step count that grew from 2,000 to 5,000 and 8,200 in one
  day counted as 15,200. Now only the newest value counts. The same holds for workouts,
  weight, sleep and every other kind except heart rate.
- **Steps, distance, floors and active energy have a total for each day.** The Year page,
  the Home Assistant sensors, Grafana and the activity board had no steps from a person
  with only an Android phone. When two apps on one phone count the same steps, the larger
  sum is the day's total. The day begins at midnight in the person's saved time zone.
- **A night that is sent again is one night.** When the phone added the sleep stages later,
  or corrected the start, the older night stayed next to the new one, and the hours
  doubled. A night that came in two uploads was two nights.
- **Two sleep apps on one phone are not added up.** When both wrote the same night, the app
  with the longest single record of that night counts.
- **A correction from the Android phone changes only its own data.** An iPhone app that sends
  no ids can have sent the same reading at the same second under another name. The server
  keeps such a reading once. When the Android phone corrects it, the iPhone's reading stays.
- New guide: [connect an Android phone](docs/capture/android-health-connect.md).

### Fixed, for everybody

- **The activity board takes one value for each day, the largest.** The table
  `daily_activity` has a row for each source, so a day can have two: from an iPhone and an
  Android phone, or from two apps. The board added them up in "Total Calories This Week"
  and mixed them in the averages. "Daily Steps by Device" still shows each source.
- The example package for Home Assistant takes the largest value too, and leaves out
  nights and readings that were replaced or deleted.
- The page **Settings → Pair** offers the HTTPS address also when the server is reached
  over Tailscale.
- The move of day totals from 1.9.5 works with five temporary tables. If you had made a
  table of your own in the same database with the name `sent_totals`, `last_named`,
  `stored_cells`, `day_cells` or `day_changes`, it was dropped. Now it is left alone.

### Known limits, for Android

- **The same ring, watch or sleep app on an iPhone and an Android phone:** its name is the
  same on both, and the older tables tell sources apart by that name only. Where the iPhone
  has sent data under the name, and four days before and after, nothing is repaired: a
  corrected record can count twice there, as in 1.9.6, and there are no day totals from the
  Android phone. When the Android phone sent first and the iPhone comes later, the Android
  day total stays at its last value. The rest of the time is repaired. To end this, let the
  app write on one phone only. On Android: Health Connect, **App permissions**, the app. On
  an iPhone: the Health app, your picture, **Apps**, the app.
- When an older upload arrives after a newer one, the older value wins.
- A night that is corrected to a shorter one, and is sent in two uploads that are cut exactly
  at the new end, keeps its old end.
- A record that is moved to another time counts twice when it moves further than 2 days
  (steps, distance, floors, active energy) or 31 days (every other kind).
- A record that is deleted in Health Connect stays on the server. The app does not send
  deletions.
- When a heart rate record is sent again with fewer readings, the readings that it lost stay.
- Two workouts, or two readings of one kind, that begin at the same second: the older tables,
  which Grafana reads, keep one of them. The web pages show both.
- Two records of one app that begin at the same second with the same number count once.
- When an iPhone app that sends no ids has the same reading at the same second as the
  Android phone, the Android phone's day total or night can leave that reading out. If the
  Android phone has moved its reading since, the old one can stay.
- When a number changes and then changes back, and the phone sends exactly the same upload
  as the first time, the server takes it for a repeat and keeps the number in between.
- Known: when two Android phones of one person hold the same readings and one holds only a
  part of them, a day or a night of the fuller phone can show too little in Grafana and Home
  Assistant. The readings themselves are all kept.
- Everybody's day begins in their saved time zone, also on a journey.

## [1.9.6] - 2026-12-24

### Upgrade

- Run `healthsave update --to v1.9.6`. On TrueNAS, update the app when the
  catalogue offers 1.9.6. From 1.9.5 it adds no tables and changes nothing that is
  stored. So you can go back to 1.9.5 at any time:
  `git checkout v1.9.5`, then `healthsave up`.
- **Do you come from an older version?** Read the upgrade part of 1.9.5 below first.
  That update moves stored day totals.
- The server image is larger: about 340 MB to download instead of 261 MB. The library
  that talks to AI providers has grown.
- **Did you change one of the bundled Grafana dashboards under a name of your own?**
  Your copy stays as it is, and it still mixes people. The bundled ones are replaced.

### Security

- FastAPI, Starlette, Pydantic, Uvicorn and LiteLLM are new versions without a known
  security notice. The versions in 1.9.5 had open ones, some of them serious. For the
  85 packages in the server image, the public list of notices (osv.dev) has none today.
- The new LiteLLM would fetch files from the internet when it starts. That is switched
  off: the server still contacts nobody that you did not set up.

### Added

- **Grafana: a Person list at the top of each bundled dashboard.** Every panel shows
  one person. Before, the panels added up everybody on the server.
- **Each person's days begin in that person's own time zone.** Set it with
  `healthsave participants zone "Alice Smith" America/New_York`. Without it, the person
  has the time zone that you saved for yourself in Settings. This solves the limit about
  time zones in 1.9.5.

### Fixed

- Saving the API key of an AI provider on a server that has no `HDH_TOKEN_ENC_KEY` ended
  in "Internal Server Error". Now the page says what to set. A server that was set up long
  ago can be without this key.

### Known limits

- A panel that shows an average for each day of a long period, such as resting heart
  rate, still cuts its days in UTC.
- Grafana draws its time axis in the time zone of your browser. A night of somebody in
  another zone stands at the midnight of that zone.
- Whoever may open Grafana can pick any person in the list.
- The dashboard for an existing Grafana (26155) shows the primary person, in UTC.
- The other limits of 1.9.5 still hold.

## [1.9.5] - 2026-12-24

### Upgrade

- Run `healthsave update --to v1.9.5`. On TrueNAS, update the app when the
  catalogue offers 1.9.5.
- **This update moves stored day totals.** Steps, distance, flights, energy, exercise
  minutes and stand hours of a day were stored under the UTC date of your midnight.
  East of UTC that is the day before. The update looks up each stored total in the
  uploads that the server keeps, and moves it to the date the phone gave it. It
  moves a total only when its upload is still there, holds the same number and names
  the day. **A day that no stored upload proves stays as it is.** So not every old
  day is right afterwards. HealthSave names the day since 1.8.0 of the iPhone app.
  East of UTC, one date can look empty where the named days begin. The number of that
  day stands one day earlier, and Backfill Past Data fills the gap.
- The update writes what it did into its log, for example "Day totals: 3744 days
  moved to the date the phone gave them, 3560 days were right already, 0 days left as
  they are". To see it: `docker compose logs migrate`. "Left as they are" also counts
  days that an upload proves, when a day without proof stands on their date.
- **Nothing is deleted without a copy.** Every row it changes is kept as it was in the
  new table `day_total_moves`. If you go back to 1.9.4, stop the API and put them back
  with one command before you install it:

  ```bash
  docker compose stop api
  docker compose exec db psql -U healthsave -d healthsave -c "SELECT * FROM undo_day_total_moves();"
  ```

  Use it only to go back to 1.9.4, not to stay on 1.9.5. A day that a later upload has
  changed is left as it is then. If that was a past day, the total of the day next to it
  can be missing until the move runs again. The backup that `healthsave update` makes
  first is the other way back.
- The server does not answer while the update runs, and the phone sends again later.
  In our test with ten years of made-up data and 306,792 uploads, the move took
  28 to 68 seconds with 2 processor cores and 3 GB of memory. A slower disk or processor
  needs longer.
- If you go back to 1.9.4 and update again later, run the move once by hand:
  [Troubleshooting](docs/operations/troubleshooting.md) has the command.
- **Do you use the Home Assistant sensors in an automation?** A sensor now reads
  `unknown` when the server has no recent value. Before, it kept the last number.

### Fixed

- **A day's steps and rings are stored under the day your phone gave them.** Before,
  the server took the UTC date. East of UTC every day stood one day early in the
  table, and Grafana showed yesterday's steps as today's.
- **A flight no longer damages other days.** After landing, the phone sends its last
  days again, cut at the new midnight. Their UTC dates could meet the dates of other
  days, and right values were replaced. The server also kept two totals for one day
  and added them up. Now the total that came last is the one that counts.
- Two phones that send with two keys, in two time zones, do not touch each other's
  days. An upload that names no day is stored as before.
- **A reading that you deleted and that came back counts again.** This happens when an
  app writes the same reading once more. It stayed hidden on the server for heart rate,
  HRV and blood oxygen. A reading that is hidden now shows again when the phone sends it
  the next time.
- An upload with a heart rate reading that the server had once with and once without an
  id is no longer refused.
- **Grafana leaves out deleted and replaced readings** in every panel.
- **One bar for each night, on its evening.** A night that reached the server in pieces
  is one night now, also in Home Assistant and in the MCP sleep tools. Bedtime after
  midnight no longer puts two nights into one bar, and a nap does not take the place of
  the night.
- Home Assistant shows no number instead of an old one.
- "Steps Today" and "Stand Hours Today" in Grafana show today, in your time zone.
- Overnight HRV, the workouts of this month and the year page use your time zone. They
  used UTC hours, months and years.
- A run that two apps recorded counts once. The panels by device still show both.
- The 30-day averages of steps and active minutes leave today out, because it is not
  over yet.
- "Heart Rate Zones Distribution" shows time. Before, it counted readings, and a watch
  reads much more often in a workout.
- The Home Assistant values and three Grafana tiles no longer read all of history at
  each refresh.
- `anyio` is 4.14.2 (#65).

### Known limits

- A total is moved only when its upload proves the day. What stays on the wrong day are
  mostly totals from HealthSave 1.7.2 or older, and days whose upload you removed.
- A total that a flight had replaced comes back only if the server still has its upload.
- If you run the move by hand a second time, it can take away a right day. This needs an
  old upload that named no day, a flight east, and the same number on the next day. A
  copy stays in `day_total_moves`.
- The Grafana panels use the time zone of the first person on the server for everybody.
  For people in another zone, "today" can be the wrong day there.
- The server knows a phone by its key and its model. Two phones of the same model with
  the same key count as one phone. Give each phone its own key.
- If the time zone saved in Observatory is more than 12 hours away from the one where
  the phone was, some pages can still show a total on the next day.
- In the table `sleep_sessions`, a night that came in two parts is still two rows.
- The limits of 1.9.4 about Backfill Past Data and about TimescaleDB compression still
  hold.

## [1.9.4] - 2026-12-24

### Upgrade

- Run `healthsave update --to v1.9.4`. On TrueNAS, update the app when the
  catalogue offers 1.9.4. The update makes the database container again, from the
  same image and on the same data. From 1.9.1 or later it adds no tables and
  changes nothing that is stored.
- **Coming from an older version?** Then the update also does what the versions
  between brought. From before 1.9.1, it removes readings that you had deleted in
  Apple Health and that had stayed on the server, so you can see fewer rows than
  before. Where such a reading had covered another one at the same time, that one is
  shown again. From before 1.8.0, it also adds three tables, and more if you come
  from before 1.5.0.
- **Does your server hold about five years of data or more? Then readings can be
  missing on it.** Since 1.1.0 it could refuse uploads, and HealthSave gave a
  refused upload up. Signs on the iPhone: Server Sync shows "Run Backfill Past Data
  to recover" beside a data type, or the widget says "Sync failed". You can have
  missing readings without having seen either.
- **To get them back,** update, then open HealthSave on the iPhone, tap **Sync Latest
  Changes** and then **Backfill Past Data** (needs HealthSave Pro if you installed
  HealthSave with 1.9.7 or later). It sends readings again, and the server keeps one
  copy of each. It may not bring back all of the missing ones: see Known limits.
- Backfill does not send deletions. A reading that you deleted in Apple Health while
  uploads failed can still be on your server, and for a reading you edited the old
  value can stay beside the new one.
- **Did you edit `docker-compose.yml` to raise `max_locks_per_transaction`?**
  `healthsave update` stops at an edited file. Undo the edit first; the new release
  brings the setting itself. The commands below put **every** edit of that file
  aside. Did you change something else there, such as a port or a folder? Write that
  into `docker-compose.override.yml` first, or your server starts without it.

  Then, in your server's folder:

  ```bash
  git diff docker-compose.yml        # look at what you changed
  git stash push docker-compose.yml  # puts your edits aside, nothing is lost
  healthsave update --to v1.9.4
  ```

  Do you need more than 1024? Write `DB_MAX_LOCKS_PER_TRANSACTION=2048` in `.env`
  and run `healthsave up`. The value there also wins over one in
  `postgresql.conf`. An index you added to the database can stay.
- **Coming from a version before 1.9.1, with many years of data, and the database
  is your own or on TrueNAS?** The update can stop with "out of shared memory".
  Nothing is half done then. Raise the setting once, as
  [Troubleshooting](docs/operations/troubleshooting.md) says, and update again.
  The database that our `docker-compose.yml` starts has the room already.

### Fixed

- **Uploads from the HealthSave app no longer fail on a server with many years of
  data.** Uploads that also delete a reading failed from about five years on, all
  others later. The server's log said "out of shared memory" and "You might need to
  increase max_locks_per_transaction". The server keeps one part of each big table
  per week, and every upload took hold of all weeks. In our tests with made-up data
  and the smallest database setting we ship:

  | | before | now |
  |---|---|---|
  | 5 years, uploads that also delete a reading, four at once | 20 of 20 failed | 0 of 20 |
  | 10 years, the same | 40 of 40 failed | 0 of 40 |
  | 20 years, the same | 40 of 40 failed | 0 of 40 |
  | 20 years, other uploads while a Backfill runs | 28 of 40 failed | 0 of 40 |

  Uploads have worked this way since 1.1.0.
- Opening the readiness page, the start of the server and the phone's check of
  what has arrived read all of history in one go too, and took the room the
  uploads needed. They now read a part at a time. The numbers they show are the
  same. In our test with 20 years, uploads with these pages open went from 12
  of 12 failed to 0 of 12.
- When the server itself is out of room (locks, memory, disk or connections), it
  now tells the phone to try again later. Before, it called the upload invalid,
  and the phone gave up. If the server stays out of room for days, the phone stops
  trying; then run Backfill Past Data (it can end too early, see Known limits).
- The bundled database has room for more locks. This takes about 20 MB of memory
  on a small machine.
- `healthsave backup` counts the rows of a long history too. Before, the backup
  itself was complete, but the counts were missing, and `healthsave restore
  --drill` refused it.

### Known limits

- **Backfill Past Data on the iPhone can end too early.** For one kind of data,
  workouts for example, it can end at an entry that was deleted in Apple Health and
  still say that it finished. What was saved in Apple Health after that entry is not
  sent for that kind of data, and a second Backfill ends at the same place. We saw
  this in our tests on a simulator, not yet on a real iPhone. The readings stay in
  Apple Health on your iPhone. A repair is being tested for a coming version of the
  iPhone app.
- On a slow disk with very many years of data, an upload in the first minutes after
  the machine starts can need several more tries. The phone sends it again by itself.
  In our test with 20 years on a slow hard disk, with a backup running as well, the
  fifth try got through, after about four and a half minutes. Nothing is stored half.
- Did you switch on TimescaleDB compression yourself? We never do. A deletion in a
  compressed week still needs room for all weeks: keep `max_locks_per_transaction`
  at 1024 or more. As before, the server refuses an upload that edits a reading in a
  compressed week, or sends one there again, as Backfill does. A deletion there can
  be refused too, with a newer TimescaleDB or when more than 100,000 readings are
  compressed.

## [1.9.3] - 2026-12-23

### Upgrade

- Run `healthsave update --to v1.9.3`. On TrueNAS, update the app when the
  catalogue offers 1.9.3. The update makes the database container again, from the
  same image and on the same data. It adds no tables and changes nothing that is
  stored.

### Fixed

- **The first install no longer stops where the kernel's memory controller is
  off.** Raspberry Pi OS ships with it off. There the first install ended with
  "container healthsave-observatory-db-1 is unhealthy", and the same command run
  a second time worked. We tested this on a Debian machine with that setting
  switched off, not on a Raspberry Pi. If you run one, please tell us how the
  install went.
- The restore drill starts on such a machine too.
- The pairing code skips the addresses of Docker's networks and of libvirt's
  `virbr` networks, which no phone can reach. Before, it could offer one of them
  when it came first in the machine's list.
- On Linux systems whose `hostname` command has no `-I`, such as Alpine, the
  pairing code finds the machine's address too. Before, it stayed empty.
- The big chart on Today opens on a reading that has data. Before, it opened on
  HRV and stayed empty for someone who had sent only steps and heart rate.
- A reading with one day of data says "1 day covered", not "1 days covered".

## [1.9.2] - 2026-12-23

### Upgrade

- Run `healthsave update --to v1.9.2`. On TrueNAS, update the app when the
  catalogue offers 1.9.2. The update adds no tables and changes nothing that is
  already stored.
- **Did your server store RMSSD readings before 1.5.3, or did you ever run the
  RMSSD back-fill?** Then run it once after this update, from your Observatory
  folder. That also puts right what the old command got wrong:

  ```bash
  docker compose exec api python -m scripts.backfill_metric --metric heart_rate_variability_rmssd
  ```

  If your first version was 1.5.3 or later and you never ran it, there is
  nothing to do.

### Fixed

- **The RMSSD back-fill no longer hides a reading that came back.** Apple Health
  can delete a reading and send the same one again later, for example after a
  restore. The command replayed the deletion as if it had come last and switched
  the reading off. Now the later of the two counts.
- The command also takes a deleted RMSSD reading out of the Grafana dashboards,
  Home Assistant and the export, as uploads do since 1.9.1. Before, it stayed
  there.
- Other readings, SDNN among them, were not affected.

## [1.9.1] - 2026-12-23

### Upgrade

- Run `healthsave update --to v1.9.1`. On TrueNAS, update the app when the
  catalogue offers 1.9.1. The update looks once through what your phone sent and
  takes out the readings you had already deleted. Usually that takes seconds;
  with many years of data it can take a minute or two.

### Fixed

- **A reading you delete in Apple Health is no longer shown.** For readings such
  as walking speed, noise level or the heart rate of an ECG, the server noted
  the deletion but kept the number in the Grafana dashboards, in Home Assistant
  and in the export. The upload it came with stays in your database.
- If the deleted reading had covered an earlier one for the same time, the
  earlier one is shown again.
- Only your own reading goes. Someone else on the same server who has the same
  one keeps it.

### Known limits

- A deletion that arrives in the seconds of the update, or while you are back on
  1.9.0 or older, is noted, but that number stays in the dashboards.

## [1.9.0] - 2026-12-23

### Upgrade

- Run `healthsave update --to v1.9.0`. On TrueNAS, update the app when the
  catalogue offers 1.9.0. The update adds no tables and changes nothing that is
  already stored.

### Added

- **Health Auto Export can send to your server.** Point its REST API automation
  at `/api/v2/ingest/health-auto-export` with your key. The answer says what was
  stored, what was left out and why. See
  [the setup guide](docs/capture/health-auto-export.md) for the settings and
  for what is not kept.
- Send a period again and it is replaced. If HealthSave has the same day,
  HealthSave's data is used and nothing counts twice.
- Each person's own key works for Health Auto Export.
- **Gemini CLI:** `gemini extensions install https://github.com/umutkeltek/healthsave-observatory`
  connects it to your server, read-only. See [Give your AI a body](docs/mcp.md).
- Health Auto Export has its own name in Sources, Devices and data freshness,
  and you see a warning when its data is more than a day old.

### Changed

- The reminder for a phone that stopped sending watches the app that sent last,
  and names it.
- Home Assistant shows when the steps of today arrived, whichever app sent them.

### Known limits

- This was tested with made-up exports in the app's documented format, not yet
  with a real iPhone. If something of yours is left out, please open an issue
  with the answer your server gave, without your health numbers.

## [1.8.0] - 2026-12-23

### Upgrade

- Run `healthsave update --to v1.8.0`. On TrueNAS, update the app when the
  catalogue offers 1.8.0. The update adds three new tables and changes nothing
  that is already stored.
- Your recovery score can change once. The daily resting heart rate of a watch
  now keeps its own date.
- Messages are off until you set them up. An install made before this release
  adds one key to its `.env` file first; Settings shows the command.

### Added

- **Your server can write to you:** one note a week, a reminder when your
  phone stops sending, and a line on the day a habit test changes sides. It is
  off until you choose where it goes. See [messages](docs/messages.md).
- Messages work with ntfy, Telegram, e-mail, Home Assistant, Discord and other
  services. They use no AI, and they carry no health numbers unless you switch
  them on. Your password or token is stored sealed and never shown again.
  Messages are in English for now.
- **Test a habit in your own words.** 32 days in a drawn order, then one plain
  answer: it changed, no clear difference, or not enough days. The form says
  before you start how large a difference your test could find.
- Today shows which side of your test it is, and you can mark a day you did
  not manage.
- **Portuguese for everyone** in the dashboard, and `NARRATOR_LANGUAGE=pt-BR`
  for AI briefs.
- Four guides: Apple Health in [Home Assistant](docs/guides/apple-health-home-assistant.md),
  in [Grafana](docs/guides/apple-health-grafana.md), by
  [API and webhook](docs/guides/apple-health-api-webhook.md), and
  [without a cloud](docs/guides/apple-health-without-a-cloud.md). The Grafana
  guide also covers Grafana on another computer.
- Forms for questions and feedback, with a link in Settings.

### Changed

- The old 28-day experiment is no longer offered. Experiments you already have
  stay.

### Fixed

- Home Assistant names its sensors after what they measure on new installs.
  The guide says how an older install switches.
- Less noise in the Home Assistant log.
- The daily resting heart rate of a watch stands on the right date, on the
  pages and in AI clients.
- Grafana's walking asymmetry chart no longer shows newer readings 100 times
  too high.
- A stricter filter keeps unsupported health claims out of the AI brief.
- The API reference matches what the server really answers.

## [1.7.0] - 2026-12-23

### Upgrade

- Run `healthsave update --to v1.7.0`. On TrueNAS, update the app when
  the catalogue offers 1.7.0. No migration is needed, your settings stay,
  and a dashboard that was closed to your network stays closed.
- Open the dashboard once after the update. It saves the time zone of your
  browser and says so on Today. Change it in Settings.
- Your recovery score can change once. The readings are the same, but the
  days and nights it compares are now cut at your own midnight.
- Scheduled checks now run by the clock at home. Until a time zone is saved
  they follow the clock of the server, as before.

### Added

- **One command from nothing to a dashboard you can open.** Paste the line
  from the README. It says before any download when Docker is missing,
  stopped or not allowed for your user, and what to do then.
- **`healthsave lan on` and `healthsave lan off`** open and close the
  dashboard for your home network. It stays closed unless you choose
  otherwise, and it opens only when it asks for a password.
- The pairing code now shows in the terminal without installing anything,
  and the pairing page is easier to use on a phone.
- **Resting heart rate is checked for unusual days too.** The check starts
  once there are 14 earlier values.
- Settings shows the installed version and how to update.
- The Findings page says which checks run by themselves and when, and when
  AI briefs are switched off.
- The guides say what the server needs, what is free, what HealthSave Pro
  costs, and how to remove everything.

### Fixed

- **Days start at your own midnight** on every page, in briefings, findings
  and experiments, and for "steps today" in Home Assistant. They were cut at
  midnight UTC, so a workout or a night could stand on the wrong day.
- **A day that is not over is marked "today so far"** and no longer pulls
  down the 7-day step average.
- **One plain warning per event and one card per result.** The same event
  used to appear several times, in numbers that were hard to read.
- A range is called "usual" only after 14 days of readings. A red dot no
  longer marks a normal day on the small charts.
- The recovery score says which signals it uses, and that sleep is not one
  of them. Trends and relationships say how many days hold data.
- The AI brief never calls a higher heart rate or a lower heart rate
  variability better recovery or fitness.
- Refresh says what it did.
- **The dashboard says what really brings new readings.** When the newest
  reading is more than a day old, it shows the free way first: scan the
  pairing code and tap Sync Latest Changes to send the last 7 days. It then
  says what HealthSave Pro does by itself. The old text said that opening the
  app was enough, which is true only with Pro. The empty Sleep page no longer
  points to a setting that needs Pro.
- `healthsave update` works again on copies that were installed without git,
  and on early copies that said "Could not reach the release server".
- Setup, status and backup print less, and the next step they name works in
  the folder you are in.
- The sign-in page says where the web password is for every way to install: a
  command or Docker Compose, an app catalog such as TrueNAS, or a password
  changed later in Settings.
- The Backups card tells TrueNAS users how to back up. Their app does not
  include the `healthsave` commands.
- The demo page says that its numbers are samples.
- The API guide explains the sleep format and the `sha256:` prefix.

## [1.6.14] - 2026-12-22

### Upgrade

- Run `healthsave update --to v1.6.14`. On TrueNAS, update the app when
  the catalogue offers 1.6.14. No migration or settings change is needed.

### Fixed

- **Converted blood-test results print as your lab would write them.** A
  hemoglobin of 132 g/L now reads 13.2 g/dL, not 13.200000000000001 g/dL.
  Two equal results in different units no longer show as a rise or a new
  high. Results already stored are cleaned when shown; nothing is rewritten.
  If you import an old file again, a converted result can count as "updated"
  once although its value is the same.
- **A PDF line with a one-sided limit is no longer left out.** A line such
  as `CRP 0.8 mg/L < 5.0` now becomes a result to check, with the limit
  filled in.
- The saved report writes a one-sided range as "up to 5 mg/L", says when no
  range was printed, uses the printed unit names, and shows the date of the
  earlier result in a readable form.
- The marker page keeps every digit your lab printed, for example 100.25
  instead of 100.3, so a result just past its limit no longer looks equal
  to it.
- When a file has no results, wrong columns, or cannot be read, the import
  page no longer offers a retry that cannot succeed. The list of fields to
  correct uses the names on the form.

## [1.6.13] - 2026-12-22

### Upgrade

- Run `healthsave update --to v1.6.13`. On TrueNAS, update the app when
  the catalogue offers 1.6.13. No migration or settings change is needed.

### Fixed

- Both Apple sync routes now explain when a batch contains NaN or infinity.
  The server refuses the batch before saving it and identifies the sample
  when possible. Correct the number and resend the batch.
- An activity summary containing a text value such as `"Infinity"` keeps
  the previous total for that field and saves the other valid fields.
- Today checks again on the next page load after an empty dashboard, so a
  first sync can appear without waiting for the old empty result to expire.

## [1.6.12] - 2026-12-22

### Upgrade

- Run `healthsave update --to v1.6.12`. On TrueNAS, update the app when
  the catalogue offers 1.6.12.
- To use the Brazilian Portuguese preview, keep
  `HEALTHSAVE_EXPERIMENTAL_LOCALES=1` on the web service and choose
  **Settings → Language → Português (Brasil)**. See the
  [setup instructions](docs/surfaces/observatory-web.md#brazilian-portuguese-preview).

### Fixed

- **Brazilian Portuguese throughout the dashboard.** Charts, empty states,
  settings, and reports now follow the language you select. Dates and numbers
  use Brazilian formatting. Long labels wrap on smaller screens.
- The language setting only affects how the dashboard displays your data.
  Measurements, calculations, imports and the API stay compatible. There is
  no database migration.

## [1.6.11] - 2026-12-21

### Upgrade

- Run `healthsave update --to v1.6.11`. You do not need a migration or any
  settings change.
- On the TrueNAS app, update the app when the catalogue offers 1.6.11.

### Fixed

- **A day total that cannot be true no longer replaces the real one.** A
  day's steps, distance, flights, energy or exercise minutes is a sum, so it
  is never negative. Before, one negative value (for example -5 steps) sent
  for a day replaced that day's stored total, and Activity and Today showed
  it, while the reply said nothing was rejected. Now the server refuses such
  a value and counts it in `records_rejected`; the stored total stays. This
  holds on both batch routes, for `qty` and `value`, and for activity
  summaries, where only the impossible field is dropped and the rest is
  stored.
- A day total sent as `NaN`, `Infinity` or an integer too large for a number
  is refused the same way instead of failing the batch.
- A 422 reply from `POST /api/v2/apple/batch` no longer repeats the batch
  back in `detail[].input`. A `NaN` in a refused batch made that reply fail
  with a 500.

### Compatible

- No database or setting changes. Requests and replies keep their shape.
  Phones and connectors that work with 1.6.10 work with 1.6.11; HealthKit
  never sends a negative day total.

## [1.6.10] - 2026-12-19

### Upgrade

- Run `healthsave update --to v1.6.10`. You do not need a migration or any
  settings change.
- On the TrueNAS app, update the app when the catalogue offers 1.6.10.

### Fixed

- **Activity, Today and the body dial** now group the digits of large numbers.
  The Steps card shows "6,137", the same way as the "7d avg 6,480" line under
  it. Before, it showed "6137".
- **Setup and `healthsave doctor`** warn when `config.yaml` holds an AI
  provider key, because other users on the host may be able to read that
  file. Keep the key in `LLM_API_KEY` in `.env` and leave `api_key` empty in
  `config.yaml`. New `.env` files made by setup include an empty
  `LLM_API_KEY` line.

### Compatible

- No API, database or setting changes. Phones and connectors that work with
  1.6.9 work with 1.6.10.

## [1.6.9] - 2026-12-16

### Upgrade

- Run `healthsave update --to v1.6.9`. You do not need a migration or any
  settings change.
- On the TrueNAS app, update the app when the catalogue offers 1.6.9.

### Fixed

- **Restore** now refuses every wrong backup passphrase with
  "Could not decrypt". Before, about one wrong passphrase in 256 got past the
  first check and restore said the file was not a HealthSave backup. Nothing
  was restored in either case. The backup file format is the same, so backups
  made by earlier versions restore as before.
- **Restore** removes its decrypted working files on every exit, also when it
  stops early, for example when Docker is not running. A failed restore prints
  only an error count, not database log lines.

### Added

- **Lab import** drafts two more tests: uric acid (`Ácido úrico`) and total
  creatine kinase (`Creatinoquinase total`, `CK total`, `CK`), when the line
  includes a compatible unit. Every drafted row still waits for you to check
  and confirm it.
- **Brazilian Portuguese preview.** With `HEALTHSAVE_EXPERIMENTAL_LOCALES=1`
  on the `web` service, **Settings → Language → Português (Brasil)**
  translates menus, page titles, the sign-in screen, shared controls and the
  analytical day settings. This is a preview: some page content is still in
  English. Without the setting nothing changes. See
  [the preview guide](docs/surfaces/observatory-web.md#brazilian-portuguese-preview),
  which also covers the TrueNAS app.

### Not changed

- No new route, field, migration or setting. The App Store app works as
  before.

## [1.6.8] - 2026-12-14

### Upgrade

- Run `healthsave update --to v1.6.8`. You do not need a migration or any
  settings change.

### Fixed

- **Lab import** no longer drafts a wrong value from some English line
  layouts. It now leaves these lines out, so you add them by hand:
  - a thousands value split by a space or a comma, such as
    `White blood cells 6 500 /uL` or `Ferritin 1,250 ng/mL`;
  - a note after the unit, such as `Creatinine 80 mg/dL (urine 24h)`;
  - an hour mark before the unit, such as `Glucose 2 h mg/dL 70-99`;
  - a range printed high to low, such as `70` to `99` written as `99-70`;
  - other words after the result, such as `see note`.

  The review page tells you when it found test names but left their values out.
- One malformed line in a PDF no longer stops the whole import. The reader
  skips that line and drafts the rest.

### Not changed

- The reader adds no new rows. Every row 1.6.7 drafted is drafted the same in
  1.6.8, or left out. Flags such as `H`, `(L)`, `HH`, `H*`, `(High)` and `↑`
  keep their row, and so do bracketed units such as `m[IU]/L`.
- Every drafted row still waits for you to check and confirm it.

## [1.6.7] - 2026-12-14

### Upgrade

- Run `healthsave update --to v1.6.7`. No migration or settings changes are needed.

### Added

- **Lab import** now reads lab PDFs printed in Portuguese, Spanish, German or
  French for the tests it already reads in English, for example
  `HEMOGLOBINA GLICADA (HbA1c)`, `GLICOSE`, `Glukose` or
  `cholestérol HDL`. Values with a comma decimal such as `5,4 %` work.
  The reader is strict: a line whose shape or unit does not fit gives no row.
  Every drafted row still waits for you to check and confirm it.
- If a PDF gives no rows, the review page now says so in plain words.

### Not changed

- Tests outside the reader's list (for example uric acid or CK) still give no
  row. Use **Add a result** for them.
- English reports give the same rows as in 1.6.6.

## [1.6.6] - 2026-12-14

### Upgrade

- Run `healthsave update --to v1.6.6`. Your saved time zone and day boundary
  stay the same. No migration is needed.

### Fixed

- **Settings → Analytical day** now lists your browser’s IANA time zones,
  including `America/Sao_Paulo` and `Asia/Kolkata`. If your days are counted
  in UTC and your browser uses a different zone, choose **Use it** to select
  that zone. Only **Save time basis** changes how charts group your days.

## [1.6.5] - 2026-12-13

### Upgrade

- Run `healthsave update --to v1.6.5`. No migration or settings changes are needed.

### Fixed

- Before your first sync, **Today** now links directly to **Pair an iPhone**.
  Scan the QR code or open the link on your iPhone to send the last 7 days
  for free. HealthSave Pro adds automatic sync and your full history.

## [1.6.4] - 2026-12-12

### Upgrade

- Run `healthsave update --to v1.6.4` to update your server. No migration and
  no setting to change.
- If `healthsave doctor` now says `config.yaml is readable only by you`, run
  `chmod 644 config.yaml`, then `healthsave up`.

### Fixed

- **A first start no longer stops at the migration step.** The database
  health check asked over the local socket. On first start the database image
  runs a socket-only server while it creates the database, so the check could
  pass before the real server took network connections, and `migrate` failed
  with `Connect call failed ... 5432`. The check now asks over TCP
  (`pg_isready -h 127.0.0.1`), so `migrate` waits for the real server.
- **Setup writes `config.yaml` readable by the containers.** With a strict
  shell setting (`umask 077`) the file was readable only by you, and the API
  and worker restarted in a loop. Setup now writes it with mode 644 and keeps
  the mode of an existing file when it edits it. The file holds no passwords;
  they stay in `.env` (mode 600). `healthsave doctor` warns when the
  containers cannot read it.
- **A clone made with `umask 077` starts.** The database schema and the
  Grafana, MQTT and Tailscale files are mounted from the checkout, and the
  containers run as their own users, so private copies stopped the database
  and Grafana on first start. Setup, `healthsave up` and `healthsave update`
  now make these public repository files readable before they start the
  stack.
- **Setup waits for Grafana before it reports done.** Grafana sets up its own
  database on first start, about a minute after the API is ready, so a
  `healthsave doctor` run straight after setup reported Grafana as down.
- **`healthsave doctor` no longer prints the Grafana password.** Its output is
  often pasted into issues. It now says where the password is
  (`GRAFANA_PASSWORD` in `.env`). Setup still shows it once at the end.

### Compatible

- A running server sees no difference. Every route answers as before.

## [1.6.3] - 2026-12-12

Sign in to the dashboard and open Settings → Pair an iPhone. Scan the code with the iPhone Camera to connect without a shell. Pairing requires web sign-in.

## [1.6.2] - 2026-12-11

### Upgrade

- Run `healthsave update --to v1.6.2` to update your server. No migration and
  no setting to change. An existing server sees no difference.

### Fixed

- **The image can set up an empty database by itself.** Until now the database
  tables came from `db/schema.sql`, which `docker-compose.yml` mounts into the
  database container's first-start folder. A setup that runs only the published
  images, without the repository's files (an app catalogue, a plain
  `docker run`), got a database with no tables, and `migrate` stopped with
  `relation "devices" does not exist`. The API image now carries
  `db/schema.sql`, and `migrate` applies it once, in one transaction, when the
  database has no `devices` table. Then it applies the migrations as before.

### Compatible

- A database that already has its tables is never touched by the new step:
  `migrate` checks for the `devices` table first. The stock
  `docker-compose.yml` works as before. Every route answers as before.

## [1.6.1] - 2026-12-10

### Upgrade

- Run `healthsave update --to v1.6.1` to update your server. No migration and
  no setting to change.

### Fixed

- **The short-history note names both causes.** When a long range on a
  signal's page in the Library holds only a few weeks of iPhone data, the note
  under the chart named one cause only: Backfill has not finished. It now
  names both. The HealthSave iPhone app's first sync sends up to the last 30
  days, and older readings arrive when Backfill Past Data finishes in the app.
  Also, since iOS 27 Apple Health can let HealthSave read data only from a date
  the person chose, and days before that date are not sent to the server. The
  note says where on the iPhone that choice can be seen. The server cannot tell
  which cause applies, so the note names both and asks for nothing.

### Compatible

- Every route answers as before. Only the wording of the note changed.

## [1.6.0] - 2026-12-09

### Upgrade

- Run `healthsave update --to v1.6.0` to update your server. No migration and
  no setting to change.

### Fixed

- **Charts over a long range show the whole range.** A chart reads at most the
  newest 5,000 readings. For a busy signal such as heart rate that is only a
  few weeks, so the "90 days", "1 year" and "All time" charts on a signal's
  page in the Library stopped about a month back even when the server held
  years. Now, when a range holds more
  than 5,000 readings, the Signal page draws one value per day for each
  device instead: the day's average for heart rate, the day's sum for steps,
  and the day total exactly as the phone sent it. Two devices stay two lines;
  they are never averaged together.
- **The page says which view it shows.** Above the chart, one line says either
  "Every reading" or "Daily view", what a day's value is, and how many
  readings the range holds.
- **Short history is explained.** When a long range holds only a few weeks of
  iPhone data, the page says so: older readings arrive when Backfill Past Data
  finishes in the HealthSave iPhone app, which runs while the app is open.
- **A wide chart with several devices draws its lines to the end.** On a large
  screen the draw-in animation could stop a line partway across the chart.

### Added

- `GET /api/v2/metrics/{metric_id}/daily?range=` returns the whole range as one
  bucket per local day, source, device stream and aggregation scope, with no
  row limit. Days follow the time zone set under Settings, and the first day of
  the range is a whole day. See
  [API_REFERENCE.md](API_REFERENCE.md).

### Compatible

- Every existing route answers as before. `/api/v2/metrics/{metric_id}/series`
  still returns at most 5,000 readings. This release changes the chart on each
  signal's own page in the Library; the small charts on other pages read as
  before.
- Setup docs: onboarding and pairing now use the same installed checkout.

## [1.5.4] - 2026-12-01

### Upgrade

- Run `healthsave update --to v1.5.4` to update your server.

- If you connected Whoop, run the Whoop back-fill once after the update
  (dry run first). It turns the Whoop recovery readings your server already
  stored into shown readings; it only adds, never touches Apple Watch or
  SDNN readings, and a second run adds nothing:

  ```bash
  docker compose exec api python -m scripts.backfill_whoop_recovery --dry-run
  docker compose exec api python -m scripts.backfill_whoop_recovery
  ```

### Fixed

- Daily syncs now reuse database queries across different batch sizes. On Linux, 30 synthetic days of Apple Health data peaked at 136.3 MB of API memory, down from 1,201 MB.

- **Whoop recovery readings show.** Whoop's HRV (as RMSSD, never SDNN),
  resting heart rate and blood oxygen now reach the pages, the metric list
  and the AI connector, each named "Whoop".
- **Two devices are never averaged.** When an Apple Watch and a Whoop both
  report a reading, the Data page shows each device with its own value and
  line, Today names the device it shows and gives the other's reading beside
  it, and the AI connector lists both. The weekly brief, the recovery score
  and the correlations read one device per metric instead of averaging all
  of them.

## [1.5.3] - 2026-11-25

The second heart rate variability measure, RMSSD, now shows. HealthSave for
iPhone 1.9.8 on iOS 27 and the Android app send it; until now the server stored
it but no page, list or AI connector showed it.

### Upgrade

```bash
healthsave update --to v1.5.3
```

- No migration and no `.env` change.
- **Run the back-fill once** after the update, from your Observatory folder.
  It turns the RMSSD readings your server already stored into shown readings.
  First the dry run, which writes nothing and prints how many readings it
  would add; then the real run:

  ```bash
  docker compose exec api python -m scripts.backfill_metric --metric heart_rate_variability_rmssd --dry-run
  docker compose exec api python -m scripts.backfill_metric --metric heart_rate_variability_rmssd
  ```

  It only adds RMSSD readings, never changes or removes anything, and never
  touches your SDNN readings. A reading HealthKit later deleted stays deleted.
  Running it again adds nothing. If you never sent RMSSD it reports 0.

  *Added later:* update to 1.9.2 or newer before you run this. Until then the
  command could switch off a reading that was deleted and then sent again.

### Fixed

- **RMSSD is its own metric.** `heart_rate_variability_rmssd` now becomes
  `vital.hrv_rmssd` ("Heart Rate Variability (RMSSD)", ms), next to and apart
  from `vital.hrv_sdnn`. Before, each such batch logged
  `v2 dual-write divergence ... canonical_accepted=0`.
- **Whoop recovery HRV is recorded as RMSSD**, the measure Whoop reports, no
  longer under the SDNN name. Readings stored by older versions stay where
  they are.

### Added

- **RMSSD on the web.** Today and Data show an "HRV · RMSSD" card right after
  SDNN, only when RMSSD has readings, with one line on how to read it: "A
  second way to measure HRV. Compare it only with its own past readings." The
  two are never merged, averaged or drawn on one line. The Library page has
  its own notes.
- **RMSSD in the AI connector.** `today_vs_usual` lists it as a separate,
  labelled reading against its own usual range; `metric_trend` reads
  `vital.hrv_rmssd`. Both HRV measures carry a `how_to_read` line.
- **RMSSD in the weekly brief's summary**, on its own baseline.
- `scripts/backfill_metric.py`: the one-metric back-fill above.

### Known gap

- Whoop's recovery readings (HRV, resting heart rate, blood oxygen) are still
  stored only in the older per-metric tables, so the pages above do not show
  them yet. Unchanged from earlier versions.

### Docs

- The capture docs say which sending needs HealthSave Pro (the QR pairing
  screen sends by hand without it) and name the app's real buttons.

## [1.5.2] - 2026-11-21

Settings now has a Backups card that shows the two backup commands, and the
docs say plainly what the optional Observatory Care licence is.

### Upgrade

```bash
healthsave update --to v1.5.2
```

- No migration and no `.env` change.

### Added

- **Backups card in Settings.** It names `healthsave backup` and
  `healthsave restore FILE`, which are free, and adds one line with a link to
  Observatory Care. The card loads nothing from outside your server. The link
  opens only when you click it, and it sends no referrer, so your server's
  address is not passed on.

### Docs

- The README, the deployment guide, the backup guide and the Care page now say
  what Observatory Care costs ($99 a year or $9 a month) and what it adds:
  encrypted, scheduled, off-site backups to storage you choose, restore drills,
  and update rollback. The free backup and restore come first and are
  unchanged. The links to the pricing page carry a `utm_source` tag, so the
  website can count which page a visit came from. Observatory itself still has
  no analytics.

## [1.5.1] - 2026-11-18

Three fixes: the Whoop webhook refuses old and repeated deliveries, briefs stop
saying "down -4.8%", and one kind of broken upload no longer jams a metric.

### Upgrade

```bash
healthsave update --to v1.5.1
```

- No migration and no `.env` change.

### Fixed

- **Whoop webhook: old or repeated deliveries.** With `WHOOP_CLIENT_SECRET`
  set, a Whoop push is accepted only when its signed time is within 5 minutes
  of your server's clock, and the same delivery sent twice in that time is
  applied once (the repeat is answered 200 with `"duplicate": 1`). Before, a
  captured signed delivery could be sent again at any later time. If your
  server's clock is more than 5 minutes off, pushes are refused with 401; the
  30-minute Whoop poll still brings the data in. Without `WHOOP_CLIENT_SECRET`
  nothing changes.
- **Briefs no longer say "down -4.8%".** The daily and weekly brief could put a
  minus sign after a word that already says the number fell ("down -4.8%",
  "decreased by -1.7%"). That minus is now removed from the written brief; no
  number changes. A sign that is the number itself ("change -4.8%", ranges,
  temperatures) stays as written. Briefs already stored keep their wording.
- **One broken upload no longer jams its metric.** An upload holding a number
  more than 4,300 digits long, or a body that is not UTF-8, was answered with a
  server error (500), which the iPhone and Android apps retry forever, so that
  one batch held up its metric. It is now answered 400 `invalid JSON body`, the
  answer any malformed upload already gets and the apps treat as final. The
  Whoop webhook had the same gap and is fixed too. Real uploads never contain
  such a number, and every other answer is unchanged, so the apps need no
  update.

Workouts keep their elevation gain, from the iPhone app through to the export,
Grafana and your AI. Blood test reports (CSV or PDF) and raw DNA files can be
read on your own server. Per-day charts read one day at a time. And a long list
of fixes for what the server, the connectors and the web app did when something
failed halfway.

### Upgrade

```bash
healthsave update --to v1.5.0
```

- Eight migrations, 030 to 037, run on boot (the `migrate` service, before
  `api` and `worker` start). All are additive: new tables for connector poll
  cursors, lab documents and genetic reports, new columns, one index, and one
  more allowed audit event type. No existing row changes. 037 adds
  `workouts.elevation_gain_m`, empty until a phone or connector fills it.
  Nothing to change in `.env` for them.
- **Run the migrations before starting the new image.** The worker's source
  polls and the connector authorize scripts (`scripts/whoop_authorize.py`
  and the others) read and write the column migration 033 adds; against a
  database without it every source poll fails and authorizing fails. `docker
  compose up` and `healthsave update` already run `migrate` first; only a
  hand-run container started without it is affected.
- The migration runner now records a checksum for each applied file; its
  first run records them for the files your database already ran. If a file
  changes after it ran, `migrate` logs an ERROR naming it on every run. It
  still exits 0, so the stack starts.
- `HDH_KEYRING` now reaches the `api` and `worker` containers. The code read
  it before, but `docker-compose.yml` never passed it through, so a value in
  `.env` had no effect. Once it does, a non-empty ring decides which key seals
  and opens the saved AI provider keys. Nothing to do before upgrading:
  provider keys saved so far still open, because the key in
  `HDH_TOKEN_ENC_KEY` is always kept as a fallback for opening them, even
  when the ring does not list it. New keys are saved with the ring's first
  key.
  - If a saved key ever cannot be opened (for example, both keys were
    changed), Test connection on the Intelligence settings page now says so
    and asks you to enter the key again, instead of failing with a server
    error.
- New optional `WEB_TRUST_PROXY` (default `false`, passed to the `web`
  container). Set it to `true` only when a reverse proxy you trust is the only
  way to the web port: the sign-in limiter then counts wrong passwords per
  client address, so a guesser elsewhere cannot lock you out, with a ceiling
  of thirty a minute across all addresses. Left `false`, sign-in keeps one
  shared count of ten a minute, as before; the sign-in page now says how long
  to wait.
- A new Docker volume, `genetics_reference`, holds the public ClinVar
  reference if you install one (see Genetics below). `docker compose up`
  creates it. Allow about 3 GB of free disk for each genome build you install.
- The API image now includes Poppler and Tesseract, so blood test PDFs,
  scanned ones too, are read on your server; the image is larger. Running the
  API from source, put `pdfinfo`, `pdftotext`, `pdftoppm` and `tesseract` on
  its PATH.
- If you run your own copy of `deploy/reverse-proxy/nginx.conf`, replace it
  with the new one. It sends the web app's own upload and export paths
  (`/api/genetics`, `/api/lab-imports`, `/api/export`, `/api/changes`) to the
  web app, which checks the sign-in; allows 50 MB genotype uploads and 5 MB
  lab uploads; and streams them instead of writing them to temporary files.
  Any other proxy in front needs to allow 50 MB request bodies and 120 seconds
  for a genotype upload.
- After `healthsave update`, run `healthsave mcp` again and paste the new setup
  line into your AI client to get the new `workouts` tool.

### Added

- Workouts now keep their elevation gain: the total ascent in metres, when the
  watch recorded one. iPhone app 1.9.4 and later sends it; the Whoop connector
  fills it from Whoop's altitude gain. It shows in the workouts export
  (`elevation_gain_m`, JSON and CSV), the Grafana workout log, and each record
  of the MCP `workouts` tool. Workouts saved before this release read empty
  until the phone sends them again (in the iPhone app, Backfill Past Data); a
  re-send without the value, from an older app or another source, never
  clears one already saved. Android does not send it yet.
- MCP: a ninth read-only tool, `workouts`. One record per workout over a period
  or between two dates (`from_date`, `to_date`): start and end in the time
  zone it was recorded in, type, duration, active energy, distance, elevation
  gain, average and highest heart rate, and the device that recorded it. The
  newest 60 are listed one by one; longer periods add counts per source and
  per month. A session that two devices recorded is listed twice and marked,
  never merged or added. ([Give your AI a body](docs/mcp.md))
- MCP: `sleep_summary`, `activity_summary`, `today_vs_usual`, `metric_trend`
  and `workouts` now say when the phone last synced before a finished day ended
  (limitation `awaiting_sync`, and `awaiting_sync` on that day's row or night),
  so a morning read no longer passes off a partial yesterday, or a night that
  has not arrived yet, as final. Shown only when the phone app reports its
  syncs to the Observatory.
- Blood test reports in the browser. **Labs → Import a lab report** takes a
  CSV, a text PDF or a scanned PDF (up to 5 MB and 12 pages). Text extraction and
  OCR run on your server. You check each row against the original, pick the
  test, correct values, units or ranges, and confirm it; nothing enters Labs
  before that. A saved import keeps the original file and a report: each
  result against the range your lab printed, and the change from your previous
  result for the same test at the same lab. Deleting an import removes the
  original and its report together, and, if you choose, the results it wrote.
  ([Blood test results](docs/capture/labs-csv.md))
- Genetics (**Explore → Genetics**). Match a 23andMe- or Ancestry-style raw
  data file, or a single-sample VCF, against public ClinVar annotations on your
  own server. First install the ClinVar reference for GRCh37 or GRCh38 from
  that page. A report lists each match with ClinVar's classification and review
  status, says what was left out and why, and links to the public ClinVar
  record. It is evidence with its sources, not a diagnosis or a risk score. The
  original file is kept only if you choose to; reports stay until you delete
  them. Admin only, and only for the primary person.
  ([Private genetic evidence](docs/capture/genetic-evidence.md))
- Web: a day ruler under per-day charts. The Today reading card and the Sleep
  and Activity 30-day trends read one day at a time: press or drag on the
  chart, or use the arrow keys on the ruler, and one line gives that day's
  value against your usual range. A missing day stays a gap. A vertical swipe
  over a chart still scrolls the page.
- Briefs may now add short general wellness context and one small everyday
  suggestion, shown under "Try this", with a one-line note that this is not
  medical advice. They still never diagnose, name a condition, mention
  medication or a dose, or set diet or weight targets; a sentence that does is
  removed before you see it.
- API: `/api/v2/lab-imports` and `/api/v2/genetics` routes behind the two
  features above ([API reference](API_REFERENCE.md)).

### Changed

- Sleep's 30-day trend shows one value per night. When a date has two sleep
  sessions it shows the longest and says so, never an average. Activity's
  steps take one value per day (the all-source day total, otherwise one
  stream), as Today does, instead of plotting every source's points as one
  line.
- Cards drop their tinted backgrounds; colour is kept for the data.
- Briefs describe what was measured, in rounded numbers and plain metric names.
  Before, a local model often turned them into health claims, repeated example
  numbers from its own instructions as if they were data, or printed raw
  decimals. The weekly brief no longer says "1 day of data" for a full week.
- Finding titles use the catalog's metric names in sentence case ("Heart rate
  variability (SDNN) trending up", "Steps averaged 8,357"), and p-values read
  the way people write them ("p < 0.001").
- Finding cards no longer turn a p-value or a severity into a confidence level
  (`confidence` is now empty). They say instead that p-values are exploratory:
  repeated tests are not corrected for, and medical significance is not
  assessed.

### Fixed

- Phone sync:
  - A batch whose attempt failed can be sent again; the failed attempt no
    longer ties its idempotency key to that body.
  - Sync coverage counts only processed batches as delivered, and readiness
    says "failed" when every batch received failed.
  - A stored batch's receipt names its sync run in the same transaction.
  - On the v2 batch route, a sample deleted in the same batch that added it is
    never copied into the v1 tables, and the v1 copy takes its device from the
    samples actually copied.
  - A revised sleep night replaces the earlier one instead of failing; a sample
    sent again after it was deleted counts again; a re-sent copy of a fused
    workout keeps its fusion.
- Connectors (Whoop, Amazfit, Polar, Google):
  - After a dead token, a vendor outage or a stopped worker, the next poll
    reaches back to the last successful one (up to 30 days) instead of leaving
    a permanent gap. A range the vendor refuses is given up after 3 polls, one
    it keeps timing out on after 12, while recent data keeps arriving. A vendor
    outage uses up neither count, authorizing a token resets both, and a gap
    that was given up on is recorded and listed with the sync anomalies.
  - A poll skipped for want of a token is recorded as skipped, not as a
    success, and does not move the cursor.
  - Token refreshes: one at a time per token, committed on their own, keeping
    the account details stored when you authorized. A refused access token
    that looks valid is refreshed once, and a vendor request that fails for a
    moment is retried before the poll fails.
  - Whoop webhook: a workout deleted in Whoop is removed here too (before, the
    deletion failed and the workout stayed), and a failure that repeats is
    never answered with a 500.
  - The worker closes pipeline runs that were left marked as running.
- Workouts recorded by two devices: a rejected pair is decided once instead of
  on every poll, a device link that stops qualifying undoes the fusion it
  made, and deleting a fused workout makes the other copy count again.
- AI settings and privacy:
  - Cloud consent is withdrawn when the mode or the cloud destination changes,
    or prompt redaction is turned off. A fallback to the `.env` narrator never
    carries a cloud opt-in.
  - A changed endpoint or key clears the old connection test result; two saves
    of the fallback chain take turns; granting or withdrawing consent counts as
    a settings change.
  - A brief written by a fallback narrator no longer fails after the narrator
    answered: migration 030 allows the audit entry that records the switch.
- Analysis, agents, experiments and moments:
  - One analysis run of each type at a time, across processes; a triggered run
    waits for the one in progress instead of being skipped; a run that hits a
    database error is recorded as failed.
  - The anomaly watcher works through a backlog oldest first and sees findings
    committed late; a proposal the store rejects is dropped instead of being
    retried forever.
  - Experiments: an invalid design is refused before it is stored; only a
    collecting experiment can be abandoned; an analysis run cannot complete an
    abandoned one.
  - A moment that ends before it starts, or whose time cannot be held in UTC,
    is refused with a 422, not a 500.
- Labs: a number such as "1,250", which reads as 1250 on a US report and 1.25
  on a German one, is refused with a message naming both readings instead of
  being read as 1.25. A value or range that overflows after unit conversion,
  or a date out of range, is a row error instead of a failure.
- `GET /api/apple/status` and coverage: one metric whose query fails no longer
  makes every metric after it read zero, and after a statement timeout the
  remaining metrics are skipped at once instead of each waiting out the
  timeout. The response shape is unchanged.
- The export returns only active rows from the tables that keep superseded
  ones.
- A raw replay refuses when the rows could belong to another person, and the
  check works on a database without the `api_keys` table.
- Home Assistant: entities under a legacy topic prefix turn unavailable when
  the MQTT bridge stops, and a source that ages out turns unavailable, instead
  of freezing on the last value.
- MCP: `metric_trend` on `workout.session` no longer answers "use
  sleep_summary for sleep stages". It names the tool that reads the metric.
- Web app:
  - A read that fails says the server did not answer; it never shows demo
    data. An expired session reads as signed out; a failed privacy read shows
    "unknown", never "stays local" or "off"; a metric the server does not know
    reads as not found; empty, unreachable and withheld for this person read
    differently; Library detail never labels all-time data as the requested
    range.
  - The read cache no longer serves stale data as current. A write clears the
    reads it changes, new data on the server expires them, and the cache is
    bounded.
  - Which person a page is about is decided in one place, and the export
    follows the same decision.
  - Sign-in: with `WEB_TRUST_PROXY`, wrong passwords from one address no
    longer lock the owner out; a blocked sign-in shows a readable page, not raw
    JSON; Sign in is disabled while it is sending.
  - Today and Explore: a pin or saved view that does not fit is no longer
    dropped without a word; the customizer is a real modal that keeps focus
    and locks while saving; an emptied view cannot be saved to Today, and a
    saved view with no panels can still be removed.
  - The brief card shows the current brief and says what a refresh did; the
    Intelligence form sends only the fields the selected mode shows; an
    integration that stopped syncing no longer reads "connected"; a completed
    experiment no longer blocks testing the same pair again.
  - Language and theme: error messages and status pills follow the interface
    language, a language picked in one tab reaches the others, and the
    last-resort error page follows the saved theme. The search box finds every
    page the sidebar shows.
  - Phones and tablets, 320 px and up: touch targets at least 44 px, form
    fields that do not zoom, a sidebar that scrolls, a phone drawer that does
    not scroll the page behind it, charts that answer a tap or a finger drag
    while a vertical swipe still scrolls, and tables, chips and labels that fit
    instead of overflowing.
  - Dark mode: native controls render dark, text on dark cards reaches 4.5:1
    contrast, chips, sparklines and legends stay visible, and printed reports
    use the light palette.

### Compatibility

- No change to the routes the iPhone app depends on (`POST /api/apple/batch`,
  `GET /api/apple/status`, `GET /api/health`), to any other v1 route, or to
  `/api/insights/*`. Everything new is under `/api/v2/`.
- Older iPhone and Android apps work with 1.5.0 unchanged. iPhone app 1.9.4
  works with a 1.4.0 server: its workouts are accepted there and the elevation
  gain is ignored.
- The 1.5.0 AI connector works with a 1.4.0 server (the `workouts` tool then
  leaves elevation gain out), and a 1.4.0 connector keeps working with 1.5.0,
  without the `workouts` tool.
- The workouts CSV export has a new column, `elevation_gain_m`, right after
  `distance_m`, so `source_id` moves one column to the right. A script that
  reads columns by their header name is unaffected; one that reads them by
  position must be updated. The JSON export gains the same key.

### Privacy

- Lab reports and genotype files are read on your server. No cloud AI, OCR
  service or other outside service receives them.
- Installing the ClinVar reference is the one new outbound connection: it
  downloads a fixed public file from NCBI (`ftp.ncbi.nlm.nih.gov`) over HTTPS,
  only after you confirm it on the Genetics page, and sends no personal data.
  Updates are never automatic. Opening a ClinVar link in a report is an
  ordinary link to NCBI's site.
- Only the admin key reaches DNA records and lab documents. Read keys,
  including the one your AI client uses, and ingest keys cannot.
- Originals and reports are stored in PostgreSQL with the rest of your record
  and are in your backups. Genetics adds no encryption beyond your database's
  own.

## [1.4.0] - 2026-11-07

Give your AI a body: your own Claude can read your record. `healthsave mcp`
prints one line that connects Claude Code or Claude Desktop to this server,
read-only.

### Upgrade

```bash
healthsave update --to v1.4.0
```

- No migration and no `.env` change on upgrade. `healthsave mcp` adds
  `MCP_READ_KEY` to `.env` the first time you run it.
- The API image now also carries the MCP server
  (`/opt/healthsave-mcp/bin/healthsave-mcp`, in its own environment; the
  server's own packages are unchanged).

### Added

- MCP read server (`packages/mcp`, [Give your AI a body](docs/mcp.md)). Eight
  read-only tools: overview, today against your usual, sleep, activity, one
  metric over time, findings, blood test results and Year in Health. Ask "how
  did I sleep this year?" and it answers from your own record: nights, hours
  asleep, bedtimes, stages, the nights with no data, month by month. Every
  answer carries its units, the endpoints it read and plain limitation codes.
  Two sources are never averaged.
- `healthsave mcp` prints the setup line for Claude Code, the config block for
  Claude Desktop and a Docker line, with this server's address and a read key
  filled in. `healthsave mcp --check` starts the server the way an AI client
  does and calls one tool. `healthsave mcp key --rotate` replaces the key.
- A read key for the primary person. Until now a read key always belonged to a
  participant. The new key reads your readings plus findings, correlations, lab
  results and your time setting, so your AI client never needs the admin key.
  A participant can never be bound to the primary person's record, even with
  the same name as that key.

### Privacy and safety

- The MCP server sends only `GET` requests, to the address you give it and
  nowhere else; it does not follow redirects or use proxy settings. It hands
  your AI per-day, per-night and per-month summaries, not raw readings; lab
  results are listed one by one (at most 20 per marker).
- No read key may call any route that writes. A test now fails the build if
  one ever can.
- What your AI reads goes to that AI's provider, like the rest of your
  conversation. Your record stays on your hardware.

### Not yet

- ChatGPT. It reaches MCP servers from OpenAI's cloud, so it would need your
  Observatory open to the internet.
- A read covers at most 5,000 readings per request; the tools say from which
  day an answer is complete when a long period is cut.


## [1.3.0] - 2026-11-07

Year in Health: one calendar year of your record on one page, with every gap
shown and each device kept separate, plus a share card that carries no
personal numbers unless you add them.

### Upgrade

```bash
healthsave update --to v1.3.0
```

- No migration and no `.env` change. Existing installs keep every setting.
- The new page reads the data you already have; nothing is recomputed or
  rewritten.

### Added

- Year in Health. `/year` in the dashboard shows one calendar year of your
  record: a month-by-month strip of small calendars, one strip per kind of data
  (heart, sleep, activity, body, ...) with every day without data drawn and
  listed, the devices that sent data and when each one started or stopped, and
  a few numbers for each device on its own (two devices are never averaged into
  one number). Low coverage is marked, and a block says what the view cannot
  tell you. `GET /api/v2/year/{year}` returns the same facts for scripts and
  takes `?owner=` like the other person-scoped reads. Days follow your
  analytical time setting (time zone and day start).
- A share card for the year: a 1080 x 1350 SVG drawn on your server (the PNG
  download is made from it in your browser). By default it shows only the shape of the year (which days have data,
  where the gaps are) and the year itself: no counts, no dates, no device
  names. Tick "Show my numbers" or "Show device names" on the page to add them.
  Nothing leaves your server unless you post the file yourself.

## [1.2.0] - 2026-11-03

A new install is locked down from the first start: it gets an API key, a
dashboard password and a QR code to pair the app. Releases now ship as
pre-built images, and `healthsave update`, `backup` and `restore` handle
upgrades and backups. Observatory Care, an optional licence, adds encrypted
off-site backups, restore drills and update rollback. Everything that was free
stays free.

### Upgrade

```bash
git fetch --tags
git checkout v1.2.0
docker compose up -d
```

- From this release on, `docker compose up -d` pulls pre-built images for
  `linux/amd64` and `linux/arm64` instead of building them on your machine.
  To keep building from source, add the build override:
  `docker compose -f docker-compose.yml -f docker-compose.build.override.yml up -d --build`.
- Two additive migrations run on the first `docker compose up -d`: `028_lab_results`
  (blood test results) and `029_api_keys` (participant keys). They add tables and
  change nothing you already have; the `migrate` service applies them before the
  API starts, as always.
- Your `.env` is not changed. An install without an API key, dashboard
  password or broker login keeps working as before, and `healthsave doctor`
  says what is open. `healthsave pair --new-key` adds a key; then pair the
  phone again.
- For later releases, `healthsave update` does all of this for you, and takes
  a backup first.

### Security

- `healthsave setup basic` now generates an API key. A fresh install no longer
  accepts unauthenticated reads and writes from everyone on your network.
  Existing installs keep their `.env` untouched.
- New `healthsave pair` shows the server URL, the API key and, when `qrencode`
  is installed, a QR code for the HealthSave app. `healthsave pair --new-key`
  rotates the key and restarts the API and web.
- The Observatory web dashboard asks for a password when `WEB_PASSWORD` is set.
  Setup generates one for new installs, and `healthsave pair` shows it. Without
  a session, pages redirect to `/login` and every data route (including the
  `/api/*` pass-through to the API) returns `401`. An older `.env` without
  `WEB_PASSWORD` behaves as before, and `healthsave doctor` warns when such a
  dashboard listens on anything but loopback, or when the dashboard has a
  password but the API has no key. Session cookies are also keyed with a
  generated `WEB_SESSION_SECRET`; server actions check the session themselves;
  ten wrong passwords in a minute pause sign-in; sign-in and sign-out refuse
  cross-site posts.
- `healthsave doctor` warns when no API key is set.
- Advanced setup suggests a generated key instead of open access.
- `SECURITY.md` says how to report a vulnerability privately.
- The reverse-proxy example no longer carries the maintainer's hostnames and
  LAN address: `server_name _`, and `generate-self-signed.sh` takes
  `CERT_HOSTNAMES` / `CERT_IPS`.

### Added

- Pre-built images for `linux/amd64` and `linux/arm64`, signed with cosign:
  `ghcr.io/umutkeltek/healthsave-observatory` (API, migrations, worker, agents
  and the Home Assistant bridge) and `ghcr.io/umutkeltek/healthsave-observatory-web`.
  `docker-compose.yml` pulls the images of the release you checked out;
  `docker-compose.build.override.yml` builds them from source instead.
- Lab results. `healthsave labs import FILE.csv` loads blood test results with
  LOINC ids; `GET /api/v2/labs` and `GET /api/v2/labs/{loinc}` return each marker
  against the lab's own printed range and your own history. Results from two labs
  stay separate rows and are never averaged. A Labs page shows the trend per
  marker and one cross-match card (ferritin against resting heart rate) with its
  coverage and limits. (migration `028_lab_results`)
- Participants. One Observatory can hold several people. `healthsave participants
  add NAME` prints a pairing code for the free app; the data lands under that
  person's own key. The `.env` API key stays the admin key and sees everyone;
  `GET /api/v2/owners` lists people, nine `/api/v2/*` reads take `?owner=`, and the
  web dashboard gets a participant switcher. `healthsave participants revoke`
  refuses a key everywhere. The phone routes are unchanged. (migration
  `029_api_keys`)
- Home Assistant pack under `integrations/home-assistant/pack/`: three blueprints
  (wind-down from sleep length, a recovery-aware morning in plain words, a
  low-data warning) and a plain-cards Body dashboard, built on the bridge's own
  `sensor.healthsave_observatory_*` entities.
- The Home Assistant / MQTT bridge publishes one person only. It reads the
  default owner (the person behind the `.env` API key) unless
  `HEALTHSAVE_BRIDGE_OWNER` names another participant's id; a second person's
  rows never reach a published payload.
- Observatory Care, an optional licence for people who want their install
  looked after ([docs](docs/operations/observatory-care.md)):
  `healthsave backup --encrypt`, `--offsite REMOTE` (through rclone, to storage
  you own) and `--schedule daily|weekly`; `healthsave restore --drill FILE`,
  which restores a backup into a throwaway database and compares every table's
  row count; and `healthsave update --rollback`. `healthsave license` installs
  and shows the licence file, which is checked on your machine against a
  built-in public key and never phones home. Encrypted backups still restore
  without a licence.
- Remote access without opening ports: an optional `tailscale` Compose profile
  serves the web app and the API on your tailnet over HTTPS, with no router
  port opened and Funnel off. See
  [Remote access](docs/operations/remote-access.md).
- Settings -> Web sign-in sets, changes or turns off the dashboard password
  (changes need the current password; this browser stays signed in, others are
  signed out). It is stored as a salted scrypt hash in the new `web_data`
  volume and takes over from `WEB_PASSWORD`. `healthsave web-password reset`
  removes it when the password is lost.
- `healthsave update [--to TAG]` moves a git install to the newest release:
  backup first, then checkout of the tag, then a restart of exactly the
  services that were running, on the new release's images. It refuses local
  edits to tracked files and prints the way back if the new release does not
  start.
- `healthsave backup` writes the database (`pg_dump`), `.env` and
  `config.yaml` to one owner-only `.tar` file. `healthsave restore FILE`
  saves the current database first, then restores with TimescaleDB's
  pre/post-restore steps, checks the migration count, and restarts the
  services it stopped. It refuses a backup from a different TimescaleDB version.

### Changed

- The bundled Mosquitto broker requires a login when `MOSQUITTO_USERNAME` and
  `MOSQUITTO_PASSWORD` are set. Setup generates both for new installs, and
  `healthsave up --home-assistant` prints them for Home Assistant's MQTT
  integration. The bridge falls back to this login when `HA_MQTT_USERNAME` and
  `HA_MQTT_PASSWORD` are empty. An older `.env` keeps the broker anonymous,
  with a warning in its logs.
- Setup turns on the four analysis jobs that need no AI model (anomalies,
  trends, correlations, recovery) when it writes a new `config.yaml`, so
  Findings fill in without any AI setup. Advanced setup now keeps them on when
  you skip Ollama. Existing `config.yaml` files and `config.yaml.example` are
  unchanged.
- The AI narrator no longer downloads LiteLLM's model price list from GitHub
  each time LiteLLM loads (it uses the bundled copy), and LiteLLM telemetry is
  off. Bundled Grafana no longer sends usage reports or checks for updates.
  Neither request carried health data, but neither went through the egress
  gate.
- The web app runs on Node.js 22. Node.js 20 no longer gets security fixes.
- Today shows compact readings, links each reading and finding to its
  evidence, and has larger touch targets on phones.

### Fixed

- A fresh install no longer starts with every analysis job off. Compose passes
  an empty `ANALYSIS_*_ENABLED` value when `.env` does not set one, and an
  empty value counted as "off", overriding `config.yaml`. Empty now means "not
  set". The same applies to `LLM_REDACT_CLOUD_PROMPTS`, so an empty value
  keeps cloud-prompt redaction on.
- The installers install the newest published release instead of `main`.
  `npx healthsave` defaulted to a `v0.1.5` tag that never existed, so a fresh
  `npx` install failed. "Newest published" means the GitHub Release, which
  exists only once that release's images are published; without it, the
  newest `vX.Y.Z` tag. Set `HEALTHSAVE_OBSERVATORY_REF` (or `--ref`) to pick a
  tag, branch or commit. The npm bootstrapper is now 0.2.0.
- Activity summaries keep every field when a batch arrives, stand hours
  included.
- Replaying an old batch no longer makes sync readiness report a metric as
  behind when newer data is already stored.
- Testing the AI connection from Settings accepts the same local model hosts
  the server already trusts.

### Compatibility

- The routes the App Store app depends on are unchanged: `POST /api/apple/batch`,
  `GET /api/apple/status` and `GET /api/health`. The OpenAPI lock changed only
  in its version number.
- The remote VM deploy (`deploy/remote-vm/deploy.sh`) still builds from the
  deployed commit, with the same ports and image names as before.

### Known limits
- The bundled Grafana dashboards still read across every person on an
  Observatory that holds participants; filter them per panel or keep Grafana
  off such an install. Findings and the weekly Body Brief are produced for the
  primary person only.

## [1.1.0] - 2026-10-04

The first tagged release since 1.0.0. It contains everything built since May,
including the ingest fixes that came from HealthSave iOS users' reports.

### Upgrade

```bash
git fetch --tags
git checkout v1.1.0
docker compose up -d --build
```

The `migrate` service applies migrations `001` to `027` before the API starts.
Every migration is additive: no table is renamed or dropped, and existing rows
are kept. Read the R1 and R2 notes in [UPGRADING.md](UPGRADING.md) before
upgrading an install that started on 1.0.0.

### Fixed

- Concurrent uploads that revise the same sample, under a new uuid or with a
  changed device or source attribution, no longer reject their batch.
- Database deadlocks and serialization failures are answered as retryable
  server errors instead of `422`, so the app retries the batch instead of
  giving up on it.
- A sample that HealthKit revises under a new uuid at the same timestamp no
  longer rejects its batch.
- A workouts or sleep batch from two devices reaches the v1 tables again.
- `GET /api/apple/coverage` answers per wire metric, in the shape the app
  decodes.
- Current Apple unit strings are accepted; mixed-source device attribution is
  kept; revised HealthKit daily totals replace the old value safely; duplicate
  conflict keys inside one batch are merged before the upsert.
- A deterministic bad payload is answered `422`, never `500`. Clients retry
  `5xx` indefinitely, so a deterministic `500` blocked a metric for good.
- Request bodies, batches and exports have size limits.

### Added

- `POST /api/v2/apple/batch` (HealthSave iOS 1.7.2 and later): each sample
  carries its HealthKit uuid, interval bounds and unit; deletions travel with
  the batch; iOS 1.8.0 and later declare whether a value is one sample or a
  day total.
- A canonical observation store with a source, device and stream registry,
  read through `/api/v2/*`: metrics, series, receipts, changes, insights,
  readiness, privacy, experiments, moments and settings.
- The HealthSave Observatory web app (`apps/web`).
- Sync accounting: delivery receipts, sync run summaries
  (`/api/v2/sync/runs/*`) and `GET /api/apple/coverage` for the app's recovery
  lane.
- Medication dose events and heartbeat series (the beat-to-beat data behind
  an HRV reading, sent by iOS 1.8.5 and later when switched on).
- Statistical findings and a weekly Body Brief. Narration is optional; cloud
  providers are opt-in and receive derived findings only, never raw rows.
- A Home Assistant MQTT bridge with its own namespace and a liveness watchdog.
- Authorization helpers for Whoop, Polar, Google Health and Amazfit, and
  importers for Garmin and Samsung exports (`scripts/`).
- Release discipline: this changelog, [RELEASING.md](RELEASING.md) and a
  release gate that refuses a tag whose version disagrees with the code.

### Docs

- `uuid` is required on every anchored sample, medication dose events
  included ([#45](https://github.com/umutkeltek/healthsave-observatory/issues/45)).

### Compatibility

- The routes the App Store app depends on are unchanged: `POST /api/apple/batch`,
  `GET /api/apple/status` and `GET /api/health`.
- Every HealthSave iOS release can still sync over v1. iOS 1.7.2 and later use
  the v2 batch route when the server offers it. Use the current App Store
  release; its sync repairs work together with the server fixes above.

## [1.0.0] - 2026-05-03

First tagged release, published as "Health Data Hub": a self-hosted Apple
Health server with TimescaleDB, Grafana and Ollama briefings, paired with the
HealthSave iOS app.

The `v1.0.0` tag later went missing from GitHub. It was re-created on
2026-10-04 at `ba7ddfe`, the commit the release was published from (its author
time matches the release's creation time to the second).
