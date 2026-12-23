# Security model

How HealthSave Observatory protects a self-hosted health-data stack: the threat
model it assumes, API-key auth and fail-closed behavior, what is exposed on the
network, where secrets live, the cloud-egress boundary, backup security, and the
limits you should know about today.

This page is the single place to reason about trust. For the data-flow side of
the boundary — what crosses to a cloud model and what never does — see
[Privacy & the egress boundary](../concepts/privacy-and-egress.md).

## Threat model

The Observatory is designed as a **LAN-first, self-hosted** application: it runs
on hardware you control (a laptop, a NUC, a Mac mini, a NAS, a homelab VM) and is
**not internet-exposed by default**. The expected deployment is a private network
where the people on it are trusted; the iOS app reaches the backend over the LAN.

It is *not* designed to be published to the open internet as plain HTTP. If you
need remote access, that is an explicit step you take deliberately — terminate
HTTPS at a [reverse proxy](reverse-proxy.md) and never expose port 8000 directly.

## Auth

The PHI surface (`/api/apple/*` and the v2 read API) is gated by an API key:

- **`X-API-Key`** — `healthsave setup` generates a long random `API_KEY` in
  `.env`. `healthsave pair` shows it (and a QR code for the HealthSave app);
  `healthsave pair --new-key` rotates it. Requests without the key are rejected.
- **Keyless means refused, unless you opt out.** If `API_KEY` is empty, the PHI
  surface is *refused* (`503`) unless `ALLOW_NO_AUTH=true` is set. The bundled
  `docker-compose.yml` sets that opt-out by default so a bare
  `docker compose up` works as a local demo, and the API logs a loud warning on
  every start. `healthsave doctor` flags it too. Leave authentication on for any
  deployment that holds real data.

- **Participant keys.** `healthsave participants add NAME` mints one key per
  participant for a coach or clinic Observatory ([Participants](participants.md)).
  Only its SHA-256 is stored. A participant key reaches only the phone routes
  (or, with `--read`, that person's own reads), always as its own person, so a
  phone can neither read the dashboard nor write into someone else's data.
  `healthsave participants revoke NAME` answers that key `401` from then on.

The **Observatory web dashboard** asks for a password when one is set. Set,
change or turn it off in **Settings -> Web sign-in** (changing it or turning it
off asks for the current password). That choice is stored as a salted scrypt
hash in the web container's `web_data` volume and takes over from
`WEB_PASSWORD` in `.env`, which setup generates and `healthsave pair` shows.
An app catalog such as TrueNAS passes the password from the app's form
instead. Lost the Settings password? `healthsave web-password reset` deletes the
stored choice so the installation's password applies again; without that command,
delete `/app/data/web-auth.json` in the web container. A damaged settings file locks the dashboard
(503) rather than opening it. Signing in sets an
HttpOnly session cookie that lasts 30 days, signed with a key built from
`WEB_PASSWORD` and `WEB_SESSION_SECRET` (also generated), so a captured cookie
cannot be cracked back to the password. Changing either value signs every
browser out. Without a session, every page (including ones that only 404)
redirects to `/login`, data routes and server actions return `401`, and each
server action checks the session again itself. Ten wrong passwords in a minute
pause sign-in, and the sign-in page says how long to wait. By default every
browser shares that count. With `WEB_TRUST_PROXY=true` (only when a reverse
proxy you trust is the only way to the web port) each client address has its
own count of ten, and thirty wrong passwords a minute from all addresses
together pause sign-in for everyone. Sign-in and sign-out only accept form
posts from the dashboard's own pages.

The cookie is sent to every port on the same host, so other web apps on the same
machine can see it. If that matters to you, give the dashboard its own hostname
behind the reverse proxy.

A handful of endpoints are intentionally unauthenticated because they expose no
health data: `/health`, `/api/health`, and `/ready` (liveness/readiness), and
`/metrics` (see below).

## Network exposure

What listens, and what to do about it:

- **API (`:8000`)** — the only surface that should be reachable by the app.
  Keep it on the LAN; for remote access, front it with HTTPS via a
  [reverse proxy](reverse-proxy.md).
- **Grafana (`:3000`)** — bundled dashboards. Set a strong `GRAFANA_PASSWORD` and
  do not publish it to the internet.
- **Database (`:5432`)** — TimescaleDB. Keep it bound to localhost or a private
  Docker network. **Never** publish 5432 to the internet.
- **`/metrics`** — the Prometheus endpoint is **unauthenticated by design** so a
  scraper on a private network does not need a key. If you expose it beyond your
  LAN, protect it behind the same reverse proxy. See [Metrics](metrics.md).

## Secret storage

- **`.env`** holds `API_KEY`, `GRAFANA_PASSWORD`, `DB_PASSWORD`, any cloud
  `LLM_API_KEY`, and `HDH_TOKEN_ENC_KEY`. Keep it out of version control
  (it is gitignored) and readable only by the user that runs the stack.
- **Plugin tokens and message destinations are encrypted at rest.** Third-party
  OAuth/refresh tokens for the Whoop and Amazfit poll plugins, and the address,
  password or token you give under **Settings → Messages**, are encrypted with a
  Fernet key (`HDH_TOKEN_ENC_KEY`) before they are stored. Setup generates the
  key for a new install; an older one sets it once in `.env`. Treat it like any
  other secret — losing it means re-authorizing those plugins and setting up
  messages again.
- **A message destination is never given back.** The API and the dashboard show
  only its kind and its last four characters (for e-mail, the domain), and
  neither the logs nor the stored errors contain it.

## Egress

The egress boundary is the core privacy guarantee:

- **Raw observations never leave the host.** No raw health rows are sent to any
  cloud service, by default or otherwise.
- **Cloud AI is opt-in and derived-only.** If you deliberately point the narrator
  at a cloud model, a default-deny egress gate still guarantees only derived
  findings and the assembled, on-device-redacted prompt cross the boundary —
  never raw rows.
- **Messages go only to the service you set up**, and hold no value from your
  readings unless you switch on **Include numbers** ([Messages](../messages.md)).

The full data-flow detail, the redaction step, and the local-vs-cloud paths are
documented in [Privacy & the egress boundary](../concepts/privacy-and-egress.md).

### Outbound calls the stack makes by itself

None that you did not turn on. Bundled Grafana has usage reporting, update
checks and the news feed switched off, and the AI narrator loads LiteLLM with
its bundled model price list (`LITELLM_LOCAL_MODEL_COST_MAP`) and telemetry
off, so it does not fetch from GitHub on import. The connectors you enable
(Whoop, Amazfit and others) call their vendors, a cloud AI model you configure
receives the redacted prompt, and messages go to the service you set up. Ollama runs with `OLLAMA_NO_CLOUD=1`.

## Backup security

Your backups contain the same health data the live database does, so protect them
the same way:

- Back up with `healthsave backup`, or snapshot the TimescaleDB data volume (see
  [Backups & migrations](backup-and-migrations.md)). A `healthsave backup` file
  also contains your `.env` secrets.
- **Encrypt backups at rest**, especially if they leave the host (offsite copies,
  cloud object storage, removable media). An unencrypted dump on a shared drive
  defeats the local-first posture.
- Restrict who can read the backup location, and rotate any credentials used to
  write to remote backup targets.

## Known limits

Be honest about what is and isn't there today:

- **Single shared API key.** There is one `API_KEY` for the PHI surface today —
  every client that holds it has the same access. **Scoped read tokens are
  planned** so you can hand a narrow, revocable token to a script, dashboard, or
  agent without sharing the full key.
- **No built-in TLS.** The API speaks plain HTTP; HTTPS is your reverse proxy's
  job. Don't skip it for anything beyond the LAN.
- **Trust within the LAN is assumed.** The default posture trusts the local
  network; harden it (segmentation, the reverse proxy, Grafana auth) if your LAN
  is shared with untrusted devices.
- **One password for the web dashboard.** There are no separate accounts yet.
  With no password in Settings or `.env`, sign-in is off, which is only safe
  while `WEB_BIND=127.0.0.1` (`healthsave doctor` warns about `.env`; it cannot
  see a Settings choice).
- **The egress gate redacts for the AI narrator only.** Messages ask it before
  they leave, and what they hold is decided by **Include numbers**. The Home
  Assistant MQTT bridge, exports and Grafana send data where you point them
  without passing through it.
- **Health data is not encrypted by the stack.** Use disk encryption on the
  host (FileVault, LUKS, or your NAS's encrypted volumes).

## See also

- [Privacy & the egress boundary](../concepts/privacy-and-egress.md) — what crosses to the cloud and what never does
- [Reverse proxy](reverse-proxy.md) — terminating HTTPS for any access beyond your LAN
- [Backups & migrations](backup-and-migrations.md) — protecting the data volume
- [Metrics](metrics.md) — the unauthenticated scrape endpoint
