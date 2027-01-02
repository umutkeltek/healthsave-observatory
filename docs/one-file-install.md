# Start HealthSave Observatory from one file

Use this for a **new, empty server** on a trusted home network. You need Docker Compose v2 or a dashboard that supports Compose service conditions and local volumes. This setup includes the web dashboard, API, worker and database. It leaves out Grafana and the optional AI model.

## Connect your iPhone

1. Copy [compose.yaml](../deploy/one-file/compose.yaml) from the release you want into a new Compose project. Keep its name for future updates. Start the project. There is no checkout, password to fill in or extra file to download.
2. **Open the dashboard immediately.** Use the server’s private address, for example `http://192.168.1.20:4173`. The first visitor sets the password. Enter a new password twice and save it. If you see **Sign in** before you have chosen a password, stop. Someone else may have set it. Keep your phone disconnected and check the installation.
3. Put your iPhone on the same Wi-Fi. Install [HealthSave](https://apps.apple.com/app/apple-store/id6759843047?pt=127599056&ct=github-observatory&mt=8), scan the code with Camera and confirm the server in HealthSave. On the iPhone itself use **Open HealthSave on this phone**. In HealthSave choose the readings to share and tap **Sync Latest Changes**. Check Today on the dashboard. To see the code again open Settings and choose **Pair a phone with this server**.

**Want to look around first?** Once you have chosen the password, add `/demo` to the dashboard's address, for example `http://192.168.1.20:4173/demo`. It shows made-up readings, needs no iPhone and adds nothing to your data.

The server and manual sends of the last seven days are free. Automatic sync and your whole history need HealthSave Pro, a one-time purchase.

The dashboard uses port 4173 and the phone sends to port 8000. Both use HTTP, so anyone who can watch the traffic could read the password, key or data. Keep both ports private. Do not forward them on your router. The code contains your key. Never share a picture of it. If the phone cannot connect, open the dashboard using the server’s home address instead of `localhost`, and check that both ports are reachable from your phone.

## Back up

Keep the database, settings, keys and reference files together. In your server manager stop the entire project and take a snapshot of all four volumes. Include the Compose file. Keep the backup on encrypted storage you control. It contains readable health data and keys.

With Docker Compose, run these commands in the project folder. Use a fresh backup folder on each run. Stop if any command fails. Restart the original project after the copy.

```sh
umask 077
mkdir backup
cp compose.yaml backup/
docker compose stop
docker compose run --rm --no-deps -T --entrypoint tar db -C /var/lib/postgresql/data -cf - . > backup/database.tar
docker compose run --rm --no-deps -T --entrypoint tar init -C / -cf - secrets app/data app/genetics > backup/settings.tar
docker compose up -d
```

## Restore on an empty server

Use the original Compose file and the same database image. Leave the old server stopped. In a **new folder with a different project name**, put the complete `backup` folder from above. Restore before you open the dashboard. Only use your own trusted backup.

**Never restore into a running project.** Stop it first with `docker compose stop`, or use a new folder. Into a running project the restore can look finished while most of your readings are missing.

```sh
cp backup/compose.yaml .
docker compose run --rm --no-deps -T --entrypoint tar db -C /var/lib/postgresql/data -xpf - < backup/database.tar
docker compose run --rm --no-deps -T --entrypoint tar init -C / -xpf - < backup/settings.tar
docker compose up -d
```

Sign in with your previous password and check a reading you remember. If asked to choose a new password, stop the project and check the backup. If the address changed, pair the phone again.

## Update

Back up first. In your server manager replace the file in the **same project** with the new release’s file and redeploy. For a store install use the store’s update button. At a terminal, replace `compose.yaml` in place and run `docker compose up -d`. Keep all volumes. Never use `down -v` for an update. To undo an update, restore the prior backup into a fresh project with its original file.

## Forgot the dashboard password?

First isolate the server so only you can reach it. Disconnect the network cable or turn off Wi-Fi and use the server itself. Back up first. Move the password file aside with the following command.

```sh
docker compose exec -T web mv /app/data/web-auth.json /app/data/web-auth.previous
```

Open `http://localhost:4173` on the server and set a new password immediately. **Do this before reconnecting the server.** Until then the next visitor can choose the password and see existing readings. Your phone’s key stays the same. When the network is back, open the dashboard at its home address to see the pairing code.
