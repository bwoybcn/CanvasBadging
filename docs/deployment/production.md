# Production installation guide (spec §18.4)

This guide installs Liverpool Advantage Badging for one institution, or for several on one installation,
next to a Canvas LMS. It covers the thirteen topics in spec §18.4. Read the
[security guide](../security/security-guide.md) alongside it, and complete its
pre-production review before go-live.

> The image tags, hostnames and sizes below are examples. Nothing here needs a particular cloud
> provider (spec §18.5): the stack is four containers and PostgreSQL.

## Components

| Component | Image or command | Reachable from | Notes |
|---|---|---|---|
| Reverse proxy | any (Caddy, nginx, an ingress) | Internet | TLS, rate limiting, routes everything to `api` |
| `api` | `docker/api.Dockerfile`, `oc api` | proxy only | FastAPI. Also serves the SPA (`OC_STATIC_DIR`), the public verification pages, DID documents and status lists. Stateless; run several processes (`OC_API_WORKERS`) or two or more replicas. |
| `worker` | same image, `oc worker` | nothing inbound | Canvas sync, evaluation, issuance, status lists, retention. One or more. |
| `signer` | `docker/signer.Dockerfile` | `api` and `worker` only | The only process that holds `SIGNER_KEK` and decrypts keys. Port 8790. |
| PostgreSQL 16+ | managed or self-run | services only | Holds everything, including the job queue. There is no Redis. |
| Artwork store | a volume at `OC_STORAGE_DIR` | `api` | Shared between API replicas (NFS, or one replica) |

## Quick start: the production kit

`docker/compose.production.yaml` is the whole stack for one host: an nginx proxy (TLS, rate
limits), the api, the worker, the signer and PostgreSQL. CI builds it, starts it in production
mode and checks it on every change (`scripts/smoke-production.sh`), so what is described here
is what runs. Sections 1 to 13 below explain each part and what to change if you run the pieces
another way (Kubernetes, a managed database, your own proxy).

You need a Linux host with Docker and the Compose plugin, a DNS name pointing at it, and a TLS
certificate for that name.

1. **Get the release.** Clone the repository at the release you want
   (`git clone --branch v1.0.0 https://github.com/bwoybcn/CanvasBadging.git`). The images for
   each release are on the GitHub container registry; the Releases page lists them.
2. **Fill in the settings.**
   `cp docker/production.env.example docker/production.env && chmod 600 docker/production.env`,
   then give every empty line a value. The file says how to generate each secret. Compose
   refuses to start while one is missing, and the services refuse development values.
   Store a copy of `SIGNER_KEK` offline now: without it the signing keys cannot be recovered.
3. **Put the certificate in place.** Copy the certificate chain and its key to
   `docker/certs/fullchain.pem` and `docker/certs/privkey.pem` (or point `OC_TLS_DIR` at the
   folder that holds them). Reload the proxy after renewing:
   `docker compose -f docker/compose.production.yaml --env-file docker/production.env exec proxy nginx -s reload`.
4. **Start it.**
   `docker compose -f docker/compose.production.yaml --env-file docker/production.env up -d`.
   The first start creates the database roles, applies the migrations and creates the LTI key.
5. **Check it.** `https://<host>/readyz` answers `{"status":"ok", …}`, `https://<host>/healthz/jobs`
   answers `ok` once the worker has started, and `POST https://<host>/dev/login` answers 404.
6. **Carry on with** section 2 (register the tool in Canvas and make the first
   administrator), section 3 (what Liverpool Advantage Badging may read from Canvas), section 6 (the
   institution's signing key), section 7 (backups), section 9 (monitoring: point your
   monitoring tool at `/healthz/jobs`, and set `OC_ALERT_WEBHOOK_URL`) and the
   [pre-production review](../security/security-guide.md).

To run a command inside the stack, for example the ones in sections 2 and 3:
`docker compose -f docker/compose.production.yaml --env-file docker/production.env exec api oc <command>`.

To upgrade: read the changelog, take a backup, set the new `OC_VERSION` in
`docker/production.env`, check out the matching tag, and run the `up -d` command again. It
applies new migrations before the services restart.

## 1. Environment configuration

Settings come from environment variables (backend prefix `OC_`). With `OC_ENV=production` the
services refuse committed development secrets and short secrets, and the development sign-in is
removed.

`OC_ENV` must be set on **all three** services: api, worker and signer. None of them starts
without it, and none accepts a value other than `development`, `test` or `production` (so
`prod` or `Production` stops the service with a message, instead of quietly running in
development mode with secrets anyone can read in the repository). In production the api and
the worker also refuse to start, and the signer refuses to sign, while any active signing key
was created in development or is wrapped with the committed development key-encryption key.

| Variable | Example | Required |
|---|---|---|
| `OC_ENV` | `production` | yes |
| `OC_DATABASE_URL` | `postgresql+psycopg://oc_app:…@db:5432/opencredential` | yes |
| `OC_DATABASE_OWNER_URL` | `postgresql+psycopg://oc_owner:…@db:5432/opencredential` | migrations only |
| `OC_SECRET_KEY` | 32+ random bytes | yes |
| `OC_SIGNER_URL` | `http://signer:8790` | yes |
| `OC_SIGNER_SHARED_SECRET` | 32+ random bytes, same value on the signer | yes |
| `OC_TOKEN_ENCRYPTION_KEY` | 32+ random bytes | yes |
| `OC_PUBLIC_BASE_URL` | `https://credentials.liverpool.ac.uk` | yes |
| `OC_STATIC_DIR` | `/srv/opencredential/frontend` (the built `frontend/dist`) | yes, on `api` |
| `OC_STORAGE_DIR` | `/var/lib/opencredential/assets` | yes |
| `OC_LTI_PRIVATE_KEY_FILE` | `/var/lib/opencredential/lti/tool_key.pem` | yes |
| `OC_LOG_JSON` / `OC_LOG_LEVEL` | `true` / `INFO` | no |
| `OC_SESSION_TTL_MINUTES` | `30` (5 to 240): how long a session lasts without activity | no |
| `OC_SESSION_MAX_MINUTES` | `480` (5 to 1440): how long after the Canvas launch an active session can keep being renewed. At or below the value above, sessions are never renewed. | no |
| `OC_SYNC_MIN_INTERVAL_SECONDS` | `300` (how often a course can be refreshed on demand) | no |
| `OC_API_WORKERS` | `4`: API processes `oc api` starts (default 1). About one for each spare CPU core. | no |
| `OC_FORWARDED_ALLOW_IPS` | the proxy's address or network, or `*` when nothing but the proxy can reach the api (default `127.0.0.1`). Whose `X-Forwarded-For` and `X-Forwarded-Proto` are believed. | yes, behind a proxy on another host or container |
| `OC_RATE_LIMIT_VERIFY_PER_MINUTE` | `60`: checks of a badge one client address may make a minute without signing in. `0` switches it off. | no |
| `OC_RATE_LIMIT_SIGNIN_PER_MINUTE` | `600`: LTI login and launch steps one client address may make a minute. A whole campus can share an address, so keep it generous. | no |
| `OC_ALERT_WEBHOOK_URL` / `OC_ALERT_WEBHOOK_FORMAT` | a chat channel webhook told when background jobs fail; `text` (Slack-style) or `teams` (a Microsoft Teams workflow) | no |
| `OC_CANVAS_TIMEOUT_SECONDS` / `OC_CANVAS_MAX_RETRIES` | `20` / `4` | no |
| `OC_MAIL_BACKEND` | `smtp` to send email, `off` (the default) to send none. See [Email](#email). | no |
| `OC_MAIL_FROM` / `OC_MAIL_REPLY_TO` | `Badges <badges@liverpool.ac.uk>` / the badges help address | with `smtp` |
| `OC_SMTP_HOST` / `OC_SMTP_PORT` / `OC_SMTP_SECURITY` | the university relay, `587`, `starttls` (or `465` and `tls`) | with `smtp` |
| `OC_SMTP_USERNAME` / `OC_SMTP_PASSWORD` | the relay account, if it needs one | no |
| `OC_RATE_LIMIT_EMAIL_PER_MINUTE` | `10`: requests for a sign-in link, and openings of one, one client address may make a minute (access after leaving). `0` switches it off. | no |
| `OC_MAIL_BATCH_MINUTES` | `10`: how long a badge email waits, so awards made together arrive as one email | no |

### Email

With `OC_MAIL_BACKEND=smtp` the worker sends two kinds of plain-text email:

- **To students**, about their own badges: one email when a badge is issued to them, and one
  if a badge of theirs is withdrawn, with the reason given. Emails wait
  `OC_MAIL_BATCH_MINUTES` and go out every five minutes, one email per person for everything
  waiting, so a cohort's awards confirmed together arrive as one email each.
- **To staff**, at 07:00 UTC on weekdays: what is waiting for them (the home page's
  "Waiting for you" list), only when something new has arrived since their last such email.

Emails go to the address Canvas gives at launch or in the class list (the course's LTI
privacy level must include email). Nobody without one is emailed, nor is Canvas's Test
Student, nor anyone in a demonstration institution. Every email has an unsubscribe link (also
offered to mail programs as one-click `List-Unsubscribe`), each person can switch either kind
off on the home page, and an institution administrator can switch all email off under
Administration, Awarding policy. While `OC_MAIL_BACKEND` is `off`, badge emails stay queued
and go once email is switched on. Production refuses `file`, the placeholder sender address,
and `OC_SMTP_SECURITY=none` except for a relay on the same host. The unsubscribe links use
`OC_PUBLIC_BASE_URL`.

**Access after leaving** needs email too: students add an address of their own and, after
their Canvas account closes, sign in at `OC_PUBLIC_BASE_URL/app/sign-in` with a link sent to it.
With email off the screens say it is not available.

Signer: `OC_ENV`, `SIGNER_DATABASE_URL` (as `oc_signer`), `SIGNER_KEK` (32 bytes, base64),
`OC_SIGNER_SHARED_SECRET`, and optionally `SIGNER_PORT`.

## 2. Canvas LTI registration

Follow [../integrations/canvas.md](../integrations/canvas.md) steps 1 to 7, using your production
host in place of `localhost`. In short: create an LTI 1.3 developer key from the tool
configuration at `https://<host>/lti/config.json` (Course Navigation placement, label
"Badges"), deploy it at the root account, register the issuer, client id and
deployment id with `oc canvas register`, then bootstrap the first institution administrator
with `oc admin grant`. If you ever move the tool to a new host, see
[Changing the tool's address](../integrations/canvas.md#changing-the-tools-address).

## 3. OAuth permissions

Liverpool Advantage Badging reads Canvas through an API developer key with **only** the read scopes listed in
[canvas.md, step 3](../integrations/canvas.md#3-create-the-api-developer-key). It never writes to
Canvas. An integration account authorises it once (step 4 and step 6). Tokens are stored
encrypted under `OC_TOKEN_ENCRYPTION_KEY`, refreshed on the server, and never sent to a browser.
Turn on "Enforce scopes" on the key.

## 4. Database setup

```sql
CREATE ROLE oc_owner  LOGIN PASSWORD '…' CREATEROLE;   -- migrations only
CREATE ROLE oc_app    LOGIN PASSWORD '…' NOBYPASSRLS;  -- api and worker
CREATE ROLE oc_signer LOGIN PASSWORD '…' NOBYPASSRLS;  -- signer
CREATE DATABASE opencredential OWNER oc_owner;
REVOKE ALL ON DATABASE opencredential FROM PUBLIC;
GRANT CONNECT ON DATABASE opencredential TO oc_app, oc_signer;
\c opencredential
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
```

Then run `oc migrate` once with `OC_DATABASE_OWNER_URL` set (as a one-off job, before starting
the services). Migrations create the `app`, `jobs` and `keys` schemas, row-level-security
policies and grants. `oc_app` cannot read `keys.private_keys`, and neither runtime role owns a
table. **Never run `oc seed` in production** (it refuses to).

### Database roles

Give the `oc_owner` password only to the migration job and the backup job. The running services
use `oc_app` and `oc_signer`, which cannot bypass row-level security.

## 5. HTTPS and domain configuration

* One public host serves the app, the LTI endpoints and the public verification pages, for
  example `https://credentials.liverpool.ac.uk`. Set `OC_PUBLIC_BASE_URL` to it.
* The **verification domain** (Administration, Institution settings) is the host in issuers'
  `did:web` identities. Usually it is the same host. It must serve `/issuers/<slug>/did.json`
  and `/status/...` over HTTPS with a publicly trusted certificate,
  because external verifiers fetch them. Choose it carefully: once an issuer has signed with
  it, it can never change. (For Liverpool this decision is still open.)
* Terminate TLS at the proxy, forward `X-Forwarded-Proto: https`, and route all paths to `api`.
  Canvas loads the tool in an iframe, so do not send `X-Frame-Options: DENY`.
* Limit requests at the proxy, as in the [security guide](../security/security-guide.md#network).
  The kit's proxy (`docker/nginx/production.conf.template`) does. The app also has a basic
  limit of its own on the public checker and the sign-in steps, as a second line.
* Tell the api which proxy to believe: set `OC_FORWARDED_ALLOW_IPS` to the proxy's address. If
  it is left at its default while the proxy runs on another host or container, every visitor
  looks like the proxy: they share one rate-limit allowance and HSTS is not sent.

## 6. Signing-key provisioning

1. Generate `SIGNER_KEK` (`openssl rand -base64 32`). Store it in your secrets manager, and
   keep an offline copy under the same controls as a root CA key.
2. Start the signer with it. The signer refuses the development KEK when `OC_ENV=production`,
   and refuses to start at all when `OC_ENV` is missing or misspelt.
3. In Administration, Issuers, create the institution's issuer and **authorise** it with the
   basis of its authority. The signer then generates an Ed25519 key, stores it encrypted, and
   publishes `did:web:<verification domain>:issuers:<slug>`.
4. Retire the demo issuer if one exists. A development `did:key` is refused in production.
5. Rotate keys from the issuer page as your key policy requires. Old public keys stay in the DID
   document, so credentials signed earlier still verify. For compromise, see
   [key-compromise.md](../security/key-compromise.md).

## 7. Backup and restoration

See [../operations/backup-restore.md](../operations/backup-restore.md): `scripts/backup.sh`,
`scripts/restore.sh`, and the destructive drill `scripts/backup-restore-drill.sh`, which CI runs
on every pull request.

## 8. Logging

* Every service logs JSON lines to stdout: `event`, `level`, `timestamp`, `request_id`, and the
  request method, path and status. Collect them with your platform's log shipper.
* Logs never contain tokens, keys, credential bodies or learner names. The audit trail of
  people's actions is in the database (Administration, Audit log), not in the logs.
* `X-Request-ID` is accepted from the proxy (or generated) and is returned in every error body,
  so a user's error report can be matched to a log line.

## 9. Monitoring

| Check | Endpoint or source | Alert when |
|---|---|---|
| Liveness | `GET /healthz` (api), `GET /healthz` (signer) | not 200 |
| Readiness | `GET /readyz` checks the database, the schema revision and the signer. Point the load balancer here, not at `/healthz/jobs`. | 503 for more than 2 minutes |
| Background work | `GET /healthz/jobs`: 200 while a worker is running and no job has failed in the last 24 hours, otherwise 503 with the reason (counts only, no personal data) | 503 |
| Failed jobs, pushed to you | set `OC_ALERT_WEBHOOK_URL`: the worker posts to that chat channel within ten minutes of a job failing, and once a day (08:00 UTC) while failed jobs are still waiting. Deal with them in Administration, Reconciliation. | any message |
| Awards not issued | Administration, Reconciliation | any entry older than an hour |
| Status-list freshness | the `published_at` of each status list | older than 2 hours (the hourly job has stopped) |
| Canvas sync | `sync_runs` with status `failed`, or the course progress page | repeated failures for a course |
| Errors | proxy and api logs with status 5xx | rate above baseline |

## 10. Upgrade procedures

1. Read `CHANGELOG.md` for the release.
2. Take a backup (section 7).
3. Build or pull the new images.
4. Run `oc migrate` with the owner URL. Migrations are forward-only in production. A downgrade
   path exists for development (`test_downgrade_to_base_and_upgrade_again`), but restore the
   backup rather than downgrade a live database.
5. Restart the signer, then the workers, then the API replicas one at a time.
6. Check `/readyz` and verify one existing credential on `/verify`. Credentials issued before
   the upgrade must still verify (spec §7.7).

## 11. Public verification infrastructure

Everything a third party needs is public, has no authentication, and is served by `api`:

| Path | What it is |
|---|---|
| `/verify` | A page where anyone can upload or paste a credential and check it |
| `/verify/<share id>` | A student's shared credential page (only when they share it), with Open Graph tags but no learner data |
| `/verify/<share id>/credential.json` | The signed credential file, for wallets |
| `POST /api/v1/verify` | Machine-readable verification |
| `/issuers/<slug>/did.json` | `did:web` documents with every public key, current and historical |
| `/status/<issuer>/<list id>` | Signed Bitstring Status Lists (revocation) |

Credentials stay verifiable as long as the DID documents and status lists are served from the
verification domain. If Liverpool Advantage Badging is ever shut down or replaced, follow
[../administration/preserving-verification.md](../administration/preserving-verification.md).

## 12. Data export

* **Learners:** each learner downloads their signed credentials (My credentials, Download) and a
  copy of their personal data (`GET /api/v1/learners/me/data-export`).
* **Administrators:** issuance records as CSV (Administration, Reports and Issued credentials),
  and a person's data export (`GET /api/v1/admin/people/<id>/data-export`) for subject-access
  requests. Erasure is separate from revocation (see [../administration/erasure.md](../administration/erasure.md)).
* **Whole installation:** the database backup (section 7) is a complete, portable export in
  PostgreSQL's open format.

## 13. Incident recovery

See the incident table in
[../operations/backup-restore.md](../operations/backup-restore.md#incident-recovery), and
[key-compromise.md](../security/key-compromise.md) for signing keys.

## Sizing (starting point)

For about 30,000 learners: two `api` replicas (1 vCPU, 1 GB each) or one with `OC_API_WORKERS=4`
(the kit's default), one `worker` (1 vCPU, 1 GB),
one `signer` (0.5 vCPU, 256 MB), and PostgreSQL with 2 vCPU, 4 GB and 50 GB of storage. Canvas's
API rate limit, not Liverpool Advantage Badging, is usually what limits how fast it can sync.
