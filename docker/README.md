# Novinity backend container

Build from the repository root with Docker and BuildKit. The lock targets
CPython 3.11 on Linux AMD64. A build downloads the pinned public base, Linux
wheels, and model artifacts. It requires no application secrets.

```sh
docker build --platform linux/amd64 -t novinity-backend:phase1 .
```

The build validates wheel hashes, checks dependency consistency, and initializes
the legacy privacy analyzer and the actual GLiNER worker with networking
disabled. GLiNER processes fictional text during this check. Model
files are fetched from the pinned GLiNER and DeBERTa revisions listed in
`docker/gliner-model.json`. The build verifies their byte sizes and SHA-256
hashes before copying them to the runtime image. The weights stay out of Git.
The worker uses `/opt/gliner-cache` and loads from it offline.

## Verify locally without providers

Start a throwaway container with no network and no host volumes or environment
file. Run the health check inside it.

```sh
container_id=$(docker run --platform linux/amd64 --network none --rm -d novinity-backend:phase1)
trap 'docker stop "$container_id" >/dev/null 2>&1 || true' EXIT
docker exec "$container_id" python -c 'import time, urllib.request
for _ in range(30):
    try:
        with urllib.request.urlopen("http://127.0.0.1:8000/hello", timeout=1) as response:
            assert response.status == 200
            print(response.status, response.read().decode())
            break
    except OSError:
        time.sleep(1)
else:
    raise SystemExit("FastAPI did not become ready")'
docker exec "$container_id" python -c 'import os; assert os.getuid() == 10001'
docker image inspect novinity-backend:phase1 --format '{{.Size}}'
docker stop "$container_id"
trap - EXIT
```

The image listens on port 8000 and starts one Uvicorn worker. The four live AI
and discovery feature flags default to false. `/hello` verifies startup only.
Managed PostgreSQL connectivity, fresh database initialization, ingress and
production secrets are separate deployment steps. Do not pass the development
environment file, local database exports, or a local credit ledger into this image.

## PostgreSQL runtime configuration

Set these variables on the Container App. Do not pass database credentials as
build arguments or include them in the image.

| Variable | Value for Azure PostgreSQL |
| --- | --- |
| `NOVINITY_DB_HOST` | PostgreSQL server DNS name matching its TLS certificate. |
| `NOVINITY_DB_NAME` | Application database name. |
| `NOVINITY_DB_USER` | Dedicated PostgreSQL application role. |
| `NOVINITY_DB_PASSWORD` | Secret reference for the application role's password. |
| `NOVINITY_DB_PORT` | Optional. Defaults to `5432`. |
| `NOVINITY_DB_SSLMODE` | Optional. Remote connections default to and require `verify-full`. |
| `NOVINITY_DB_SSLROOTCERT` | Optional. Defaults to `system` for remote connections. Set a readable CA bundle path if the server chain requires one. |

`verify-full` validates the certificate chain and the PostgreSQL server
hostname. The pinned container driver supports the system CA store. If you
provide a custom trust bundle, include the applicable Azure root CAs and
keep hostname verification enabled. [Microsoft's PostgreSQL TLS guide](https://learn.microsoft.com/azure/postgresql/security/security-tls-how-to-connect)

With only the existing password configured, local development still uses
`localhost:5432`, database `careerforge_db`, user `postgres`, and libpq's
default TLS behavior. Database initialization and Azure connectivity
verification are separate steps.


### Renaming existing settings

`NOVINITY_*` takes precedence over the corresponding `CAREERFORGE_*` name,
even when the new value is empty or `false`. Legacy names are a temporary
fallback. The image sets `NOVINITY_CONTAINER=true` so the application uses
its offline GLiNER cache path and disables the four live flags when neither
name is set. An explicit legacy value still takes precedence over these image
defaults. Provider key names and Supabase settings are unchanged.

When replacing `CAREERFORGE_DISCOVERY_CREDIT_LEDGER` with
`NOVINITY_DISCOVERY_CREDIT_LEDGER`, use the same existing SQLite path. An empty
configured ledger path is rejected. Do not create a new ledger merely to
rename the variable.
