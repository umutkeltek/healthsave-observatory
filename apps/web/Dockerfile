# syntax=docker/dockerfile:1
# HealthSave Observatory web — Next.js 16 standalone build, served by Node.
# Build context is apps/web (see docker-compose.yml `web` service).

FROM oven/bun:1 AS build
WORKDIR /app
# Install the audited dependency graph first for layer caching, then build the
# standalone server. A frozen lock keeps the reviewed dependency graph pinned
# instead of resolving fresh caret ranges inside the image.
COPY package.json bun.lock ./
RUN bun install --frozen-lockfile
COPY . .
ENV NEXT_TELEMETRY_DISABLED=1
RUN bun run build

FROM node:22-slim AS runtime
WORKDIR /app
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=4173 \
    HOSTNAME=0.0.0.0
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/data && chown appuser:appuser /app/data
# Next standalone output: a minimal server.js + traced node_modules + static.
COPY --from=build /app/.next/standalone ./
COPY --from=build /app/.next/static ./.next/static
COPY --from=build /app/public ./public
COPY pairing.sh ./pairing.sh
# The release this dashboard belongs to, so Settings can say when the dashboard
# and the server behind it are not the same one. Moved with every release
# (RELEASING.md, step 1); the release check names it when it was missed.
ENV OBSERVATORY_VERSION=v1.9.10
USER appuser
EXPOSE 4173
# Probe the lightweight /api/health route, not `/`: the Today page SSR fans out
# to the backend API and can take >5s to render, which would (and did) trip a
# probe pointed at `/`. The route handler skips the layout + data fetching and
# answers instantly. 127.0.0.1 (not localhost) since the server binds IPv4 only.
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
  CMD node -e "fetch('http://127.0.0.1:4173/api/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
CMD ["node", "server.js"]
