# Installing the HealthSave Observatory MCP server (for AI agents)

This server lets an MCP client read summaries of the user's own health record from
their HealthSave Observatory. It is read-only and speaks stdio. It needs an
Observatory that already runs (release 1.4.0 or newer). It does not install the
Observatory itself; for that, see the README.

## 1. Ask the user for two values

| Variable | What it is |
|---|---|
| `HEALTHSAVE_URL` | The Observatory's address as seen from this computer, for example `http://192.168.1.20:8000`. Port 8000 is the API's default. |
| `HEALTHSAVE_API_KEY` | The read-only key for AI clients. On the computer that runs the Observatory, in its folder (`~/healthsave-observatory` by default), `./healthsave mcp` makes it the first time and prints it; `./healthsave mcp key` shows it again. Run it from that folder: the npm package `healthsave` (0.1.5) has no `mcp` command. |

Never use the admin key (`API_KEY` in the Observatory's `.env`); it can change settings.
Treat the read key like a password: do not print it in logs or chat.

## 2. Pick how to run it

Use the release tag the user's Observatory runs, so the two match. `./healthsave mcp`
in the Observatory folder on the server prints it inside its setup line. `v1.6.10` below is the current release.

**With uv** (needs [uv](https://docs.astral.sh/uv/); check with `uvx --version`):

```
command: uvx
args:    --from git+https://github.com/umutkeltek/healthsave-observatory@v1.6.10#subdirectory=packages/mcp healthsave-mcp
```

**With Docker** (no uv needed; the image is the one the Observatory stack runs):

```
command: docker
args:    run -i --rm --env HEALTHSAVE_URL --env HEALTHSAVE_API_KEY ghcr.io/umutkeltek/healthsave-observatory:v1.6.10 /opt/healthsave-mcp/bin/healthsave-mcp
```

With Docker, `127.0.0.1` means the container itself. If the Observatory runs on the
same computer as the MCP client, use `http://host.docker.internal:8000` as `HEALTHSAVE_URL`.

## 3. Add it to the MCP settings

Read the existing settings file first and add this entry next to the servers already
there. For Cline the file is `cline_mcp_settings.json`. Example with uv:

```json
{
  "mcpServers": {
    "healthsave": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/umutkeltek/healthsave-observatory@v1.6.10#subdirectory=packages/mcp",
        "healthsave-mcp"
      ],
      "env": {
        "HEALTHSAVE_URL": "http://192.168.1.20:8000",
        "HEALTHSAVE_API_KEY": "<the read key>"
      },
      "timeout": 60,
      "disabled": false,
      "autoApprove": []
    }
  }
}
```

If the client cannot find `uvx`, use its full path (`command -v uvx`). Keep
`"timeout": 60`: the first start downloads and builds the server, which can take
longer than a client's default wait (10 seconds in the Cline command line).

## 4. Check it

Call the `observatory_overview` tool. It lists the kinds of data the record holds and
the devices they came from. Other tools: `sleep_summary`, `activity_summary`,
`workouts`, `today_vs_usual`, `metric_trend`, `findings`, `lab_results`, `year_in_health`.

| Answer | Meaning |
|---|---|
| Connection refused or timeout | Wrong `HEALTHSAVE_URL`, or the Observatory is not reachable from this computer. |
| `key_rejected` (HTTP 401) | Wrong or revoked key. Run `healthsave mcp key` on the server. |

More detail: [docs/mcp.md](docs/mcp.md).
