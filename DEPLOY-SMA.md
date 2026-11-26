# Pocket ID - Deployment, Smoke, and Mutation Notes

## Quick Start

```bash
./tester-env deploy    # Build image from source, start app + proxy, create admin, seed baseline
./tester-env seed      # Populate with deterministic seed data
./tester-env verify    # Check seeded state (UI + API counts/filters/search)
/tester-env reset     # Clean slate (stop + remove containers/network/volume, keeps image)
```

## CLI Commands

| Command | Description |
|---------|-------------|
| `deploy` | Build Docker image from editable source, start app + Caddy proxy, create initial admin, run seed |
| `seed` | Populate deterministic baseline (12 users, 4 groups + memberships, 4 OIDC clients, 2 API keys, 1 signup token) |
| `verify` | Assert UI reachable, admin exists, seeded counts/filters/search match manifest |
| `reset` | Stop/remove app + proxy containers, network, data volume (keeps image) |
| `stop` | Stop containers (preserves data volume) |
| `token [user]` | Mint one-time browser login link (`/lc/<token>`, no passkey needed) |
| `logs` | Tail app container logs |
| `status` | Show container status |

Options:
- `--run-id <id>` isolates container/volume/network names for parallel runs.
- `--port <port>` binds the proxy to a host port (default: 1411).
- `IMAGE_TAG` env (set by `scripts/rl-env`) selects the image name; manual runs use `tester-env-pocket-id:dev`. `RUN_ID` never scopes the image name, only containers/volumes.
- `TESTER_ENV_BROWSER_ORIGIN` sets `APP_URL` (default `http://localhost:<port>`). Browser runs must deploy with e.g. `TESTER_ENV_BROWSER_ORIGIN=http://host.docker.internal:1411`.

## Build

```bash
./tester-env deploy
```

Prerequisites: `docker`, `python3` (stdlib only seed).

Build from editable source via `docker/Dockerfile` (vite-plus:1.4.0 frontend-builder + golang:1.27.4-alpine backend-builder, alpine:3.24.3 runtime). Single Go binary + embedded SQLite; one app container on internal `:1411` with `/app/data` named volume; Caddy sidecar (`Caddyfile.tester-env`, `caddy:2-alpine`) publishes host `:1411` and strips `; Secure` from `Set-Cookie` so plain-http browser origins keep the session (safe: http `APP_URL` => unprefixed cookie names).

Env (pinned, overridable): `APP_URL`, `ENCRYPTION_KEY=pocket-id-tester-env-key-0123456789abcdef`, `VERSION_CHECK_DISABLED=true`, `ANALYTICS_DISABLED=true`.

- Port: `1411`
- URL: `http://localhost:1411` (manual) or `TESTER_ENV_BROWSER_ORIGIN` (browser runs)
- Reset path: wipe `/app/data` volume (SQLite + uploads + keys).

## Credentials

- Admin: `admin` / `admin@example.com` (created by `POST /api/signup/setup`; email REQUIRED by API).
- Second admin (seeded): `carla.ruiz` / `carla.ruiz@example.com`.
- Browser login: `./tester-env token` -> open printed `/lc/<token>` URL. No password/passkey needed. `Alternative Sign In Methods -> Login Code` also works.

## Seed Data

```bash
./tester-env seed
```

Deterministic Bluebird Studio SSO baseline (idempotent; matched by username/group/client/key name):
- 12 users + initial `admin` = 13 total (`alice.meyer`, `ben.okafor`, `carla.ruiz` admin, `david.lindqvist`, `emma.novak` unverified, `felix.weber` disabled, `greta.silva`, `henrik.dahl` unverified, `ines.dubois`, `jonas.peters` disabled, `katja.larsen`, `liam.obrien`)
- 4 groups: engineering (5), design (3), operations (3), finance (3); `carla.ruiz` in engineering + finance
- 4 OIDC clients: Grafana (confidential PKCE), Nextcloud (confidential), Team Wiki (public PKCE, restricted to engineering + design), Deploy Bot (confidential)
- 2 API keys: `terraform-sync` (expires 2027-06-01), `audit-export` (expires 2027-01-15)
- 1 signup token: ttl 720h, usageLimit 10, grants engineering

Record ids/timestamps vary per reset; assertions use names/counts/flags/relationships only. Signup token value is random per seed; verify asserts usageLimit/usageCount/group only.

## Reset

```bash
./tester-env reset
```

Removes app + proxy containers, network, data volume. Keeps the image (content-addressed tags shared across runs; `scripts/rl-env gc --prune-images` reclaims). Then `deploy` recreates admin + seed.

## Browser Verification

```bash
TESTER_ENV_BROWSER_ORIGIN=http://host.docker.internal:1411 ./tester-env deploy
./tester-env verify
./tester-env token   # open /lc/<token> in browser
```

Checks: `GET /` 200; `GET /api/signup/setup` 404 (admin exists); login-code exchange yields `isAdmin:true`; seeded users/groups/clients/keys/token counts, disabled + verified filters, search (`meyer` -> alice only, `graf` -> Grafana only), group memberships and Team Wiki group restriction.

Browser smoke (2026-11-26, evidence-backed): app loads at browser origin, `/lc/<token>` login succeeds, user + OIDC client creation round-trip visible as rows; seed views show seeded users/groups/clients. Deferred passkey prompt is dismissible and does not gate admin UI.

## Baseline

Pinned SHA: `c0abd9322d0a67e200434baacc662e9c7cde1389` (tag `v2.19.3`)
