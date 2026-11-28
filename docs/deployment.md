# Novinity deployment preparation

Phase 1 adds checks and templates. The CI workflow has read-only GitHub
permissions, no Azure login, no deployment environment or secrets, and no
registry push or deployment step. Backend tests run in the AMD64 image with
networking disabled. CI can download public dependencies and model artifacts
while building that image. Browser scenarios use fictional data and mocked
API requests.

## Verify locally without Azure

From the repository root, using Bicep CLI v0.49.2, Node.js 24, and Docker:

```sh
bicep build infra/main.bicep --outfile /tmp/novinity-arm.json
docker build --platform linux/amd64 --tag novinity-ci:backend .
docker run --rm --platform linux/amd64 --network none -e NOVINITY_CONTAINER=false \
  --mount "type=bind,source=$PWD,target=/workspace,readonly" \
  --workdir /workspace novinity-ci:backend \
  python -B -m unittest discover -s tests/backend
```

On a clean checkout with no application environment files:

```sh
cd frontend
npm ci --no-audit --no-fund
node --test tests/unit/*.test.js
VITE_NOVINITY_API_BASE_URL=https://backend.example npm run build
cmp public/staticwebapp.config.json dist/staticwebapp.config.json

# Point CHROME_BIN at a locally installed Chrome executable.
export CHROME_BIN=/path/to/chrome
for variant in mock normal-enabled normal-disabled discovery-only demo demo-nvidia; do
  node testing/browser-regression.mjs "$variant" || break
done
```

## Before any Azure apply

1. Check the GitHub repository visibility and choose the intended visibility
   before publishing release automation. The Phase 1 workflow needs no secrets.
2. Confirm the intended subscription, resource group `rg-novinity-prod`,
   existing `acrnovinity` and its login server
   `acrnovinity-cpfaa3hxftaeajf6.azurecr.io`. The group-scoped template reuses
   them. It reads the login server from ACR. Confirm quota and availability
   for Japan East Container Apps and the selected Static Web Apps Free region
   (the template defaults to East Asia).
3. Inventory any resources left by the Express attempt. Leave Express alone.
   The template manages `novinity-workload-env` as a Workload Profiles
   environment with only the Consumption profile and logs destination `none`.
   If that name already exists, verify it is compatible and review What-If.
   If an existing app is attached to a different environment, stop and plan
   adoption or a new app name before applying. Never apply in Complete mode.
4. Bootstrap the separate managed identity for ACR pulls into the same resource
   group. Grant it only the appropriate pull role for the registry permission
   mode and verify ARM-audience authentication is permitted. Keep ACR admin off.
   In a later phase, add a separate, narrowly scoped GitHub OIDC release
   identity and wait for role propagation before deploying a private image.
5. Use the existing Supabase Free project's **Connect → Session pooler**
   values. Supply its IPv4-compatible hostname and role-qualified username,
   port 5432, project database name, and existing Auth project origin and JWT
   algorithm. The image installs the checksum-verified public Supabase CA at
   /etc/novinity/certs/supabase-ca.pem, which Bicep selects for verify-full.
   Verify a read-only pooler login from the Linux image before rollout.
   Give FastAPI a restricted database role. Supply the password through the
   secure Bicep parameter from a protected source. Keep values out of source,
   command history, and logs. Only the two HTTPS origins are template outputs.
6. Inspect the existing database and Data API grants before any schema changes.
   See [migration instructions](../migrations/README.md). Test migration and
   user isolation separately before applying anything. Do not enable live
   TheirStack until credit reservations survive restart and scale-to-zero.
7. In the next approved phase, use Azure What-If with the same target and inputs
   as the intended incremental deployment. Review any changes to existing
   resources before applying. Build the backend from the approved commit,
   tag it with the full Git SHA, and pass its ACR manifest digest as
   `imageDigest` (format `sha256:<64 lowercase hex characters>`). Do not use
   `latest` for rollout or rollback.

## First rollout and rollback

The backend inherits the image's one-worker command and runs on Consumption
with 2 vCPU, 4 GiB and 0–1 replicas. Its public ingress requires HTTPS and
forwards to port 8000. Startup, readiness and liveness use `/hello`; verify
database and authentication separately. All four provider flags start off.

Build the SWA frontend with its assigned API origin and Supabase public
settings. Keep frontend live features off. The generated SWA origin is the
only backend CORS origin. Add the assigned callback and recovery URLs in
Supabase, then verify direct navigation, signed-in owner isolation, expected
unauthenticated rejection, and fictional résumé review.

Record the last verified backend digest, template parameters and matching
frontend artifact. If a later rollout fails, redeploy the previous digest and
frontend artifact. Keep database migrations backward-compatible so application
rollback does not require reverting data. Measure GLiNER cold-start time and
memory before enabling live features. A scaled-to-zero app loses in-memory
approvals and caches; persistent cloud credit accounting remains a prerequisite.

### Run the read-only deployment preview

In the authenticated Azure CLI environment, use a protected parameter file
outside the repository. Set the existing pull identity to
`novinity-acr-pull` and supply the intended backend manifest digest,
Supabase Auth URL and algorithm, pooler host, database name, project-qualified
runtime username, and protected runtime password. The template compiles the
verified CA path into the runtime configuration. Keep live provider flags off.

    az deployment group what-if --resource-group rg-novinity-prod \
      --template-file infra/main.bicep \
      --parameters @/path/to/protected-parameters.json \
      --result-format ResourceIdOnly

Use the exact same inputs later for the approved incremental apply. The
expected creates are the Consumption environment, backend app, and Free
static site, with existing ACR and identity references. Stop if Azure reports
an unexpected update, deletion, replacement, or non-Free frontend tier.
What-If does not test database credentials or application connectivity.


### Enable automatic job discovery and AI roadmaps after approval

The normal matching interface uses local matching against real TheirStack
postings. It needs discovery enabled in both the frontend and backend. AI
roadmaps have a separate opt-in and require explicit approval of the previewed
job and skill data. Leave the legacy NVIDIA matching flag off because the
normal frontend has no entry point for those endpoints.

1. With both features still disabled, apply migration 005 using the existing
   [Supabase migration runner](../migrations/README.md#hosted-supabase-bootstrap).
   Existing migrations are checksum-verified and skipped. The runtime role
   can reserve calls but cannot read or reset the ledger. If another
   environment shares the TheirStack quota, resolve outstanding reservations
   or isolate the provider budget before enabling searches here.
2. Push the reviewed changes to main and wait for CI and the existing Azure
   release to succeed while discovery and roadmaps remain disabled. The new
   container requires PostgreSQL reservations for searches and catalog
   lookups. If it cannot reserve budget, it makes no provider request.
3. Add the TheirStack key to Azure Container Apps as the secret
   `theirstack-api-key` without logging it. Keep the existing NVIDIA
   secret reference. Enable the backend and set the approved budget. This
   example uses the existing 12-credit default and a three-result request cap:

   ```sh
   az containerapp update -g rg-novinity-prod -n novinity-backend \
     --set-env-vars THEIRSTACK_API_KEY=secretref:theirstack-api-key \
       NOVINITY_JOB_DISCOVERY_LIVE=true NOVINITY_JOB_ROADMAP_LIVE=true \
       NOVINITY_DISCOVERY_DAILY_CREDITS=12 NOVINITY_DISCOVERY_CANDIDATES=3 \
     --output none
   ```

   Do not reapply the initial Bicep template for activation. It defines
   initial disabled flags. The release workflow updates the backend image.
4. Set the GitHub production build flags and rebuild the frontend:

   ```sh
   gh variable set VITE_NOVINITY_LIVE_JOB_DISCOVERY --repo xusho7/novinity --env production --body true
   gh variable set VITE_NOVINITY_LIVE_JOB_ROADMAP --repo xusho7/novinity --env production --body true
   gh workflow run release.yml --repo xusho7/novinity --ref main -f mode=deploy
   ```

5. After verifying health and authorization, use a fictional resume with a
   provider account that has confirmed available quota. Opening the screen
   can query the location catalog. Explicitly confirm the job search, verify
   real postings and local matching, then select a roadmap and approve its
   NVIDIA preview. Verify no automatic retry and that ledger reservations
   persist across a restart. Review and roadmap sessions can still reset
   when their process is replaced.
