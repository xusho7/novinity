# Novinity

## Overview

Novinity is a career assistant for students and job seekers. It brings application tracking, résumé-based role suggestions, and real job discovery into one web app.

[Open the live application](https://mango-cliff-0125fdd00.8.azurestaticapps.net)

## Motivation

A job search often starts with three questions: What have I applied for? Which roles fit my experience? What should I learn next? Novinity connects those questions while giving users a chance to review their résumé before sharing information with an AI provider.

## Features

| Feature | What it does |
| --- | --- |
| Application tracker | Create, view, update, and delete your own application records after signing in with email or Google. |
| Résumé review | Upload a text-based PDF, review suggested personal-information replacements, and edit the outgoing text. |
| AI Job Recommendations | Get up to three role ideas from NVIDIA based on the approved résumé text. These are suggested job titles to explore. |
| Automatic Job Discovery | Confirm a search for a work location and retrieve up to three real postings from TheirStack. Novinity evaluates skills locally and indicates when a posting has limited qualification information. |
| AI Career Roadmap | Select a job and approve a separate NVIDIA request. The roadmap presents skills to develop, optional certifications where relevant, and project suggestions. A labeled local plan is available as a fallback. |

Job Recommendations and Job Discovery are separate workflows. A roadmap is optional after selecting a job. The older standalone AI matching mode remains disabled in production. **AI Job Fairs & Events** is a Coming Soon placeholder.

## Tech Stack

| Layer | Technology |
| --- | --- |
| Web app | React, JavaScript, and Vite |
| API | Python 3.11, FastAPI, Pydantic, and Uvicorn |
| Identity and data | Supabase Auth, Google OAuth, PostgreSQL, and psycopg |
| Résumé processing | PyMuPDF, GLiNER Small v2.1, deterministic rules, and a PostgreSQL terminology catalog |
| External integrations | NVIDIA Nemotron for recommendations and roadmaps, TheirStack for real postings |
| Infrastructure and delivery | Docker, Azure Static Web Apps, Azure Container Apps, Azure Container Registry, Bicep, and GitHub Actions |

## Architecture

```mermaid
flowchart LR
    User["Browser · React"] -->|"Loads the app"| SWA["Azure Static Web Apps"]
    User <-->|"Sign-in and session"| Auth["Supabase Auth"]
    User <-->|"HTTPS API requests and results"| API["FastAPI · Azure Container Apps"]
    API -->|"Public keys for token verification"| Auth
    API <-->|"Application records, terminology, and reservations over TLS"| DB["Supabase PostgreSQL"]
    API <-->|"Local PDF extraction and privacy review"| Privacy["PyMuPDF, GLiNER, and rules"]
    API <-->|"Approved content and AI output"| AI["NVIDIA"]
    API <-->|"Title and location filters; real postings"| Jobs["TheirStack"]
```

**Request path.** Static Web Apps serves the React bundle. The browser obtains a Supabase session and sends its access token to FastAPI for protected requests. FastAPI queries PostgreSQL through the Supabase Session pooler, runs résumé processing inside the backend, and contacts providers only through the applicable workflow.

**Deployment path.** [CI](.github/workflows/ci.yml) tests the app and compiles [Bicep](infra/main.bicep). The [release workflow](.github/workflows/release.yml) verifies successful CI for the current commit on `main`, signs in to Azure using GitHub OIDC, and publishes or reuses a commit-tagged Linux AMD64 image in Azure Container Registry. Container Apps pulls the image by digest using a managed identity. The release checks `/hello` before publishing the Vite build to Static Web Apps. A failed backend health check restores the prior backend image.

## Privacy and Security

- **Review before sharing.** GLiNER, deterministic checks, and terminology context help identify personal information. Hide mode proposes replacements and highlights uncertain findings for review. Keep mode starts with the extracted text. Users can edit the draft. Detection can miss personal information, so review the final text before approving.
- **Separate provider approvals.** Recommendations send the approved résumé text to NVIDIA, including any personal information left in that text. TheirStack searches use titles and location filters. For a roadmap opened from Job Discovery, NVIDIA receives selected job details and skill information without the full résumé or raw posting description.
- **Protect account data.** FastAPI verifies Supabase token signatures and claims. Application queries are scoped to the authenticated owner. PostgreSQL connections use a restricted runtime role and TLS hostname verification in production. Provider keys are held server-side in Azure secret references.
- **Control provider usage.** Production reserves TheirStack search credits in PostgreSQL before calling the provider. Reservations survive backend restarts. Production is configured for three postings per search and a rolling 12-credit search budget.

## Local Setup

Use Node.js 24 and npm for the frontend, and Docker with BuildKit for the reproducible backend build. For a signed-in local session, configure a development Supabase project and database using the [frontend guide](frontend/README.md), [Docker guide](docker/README.md), and [migration guide](migrations/README.md). Keep provider flags off for offline work.

To start FastAPI from the repository root with an **already provisioned** local Python environment:

```sh
.venv/bin/python -B -m uvicorn backend.api.app:app --host 127.0.0.1 --port 8000
```

In a second terminal, starting from the repository root:

```sh
cd frontend
npm ci --no-audit --no-fund
npm run dev
```

Open the URL printed by Vite, usually `http://localhost:5173`. Vite proxies `/applications` and `/resume` to FastAPI locally. Deployed builds use `VITE_NOVINITY_API_BASE_URL` and the backend CORS allowlist. Never place provider keys or database passwords in a `VITE_` variable.

## Testing

From the repository root, build the backend image and run the backend tests. The build downloads public dependencies and pinned model artifacts. The test container runs without network access.

```sh
docker build --platform linux/amd64 --tag novinity-ci:backend .
docker run --rm --platform linux/amd64 --network none -e NOVINITY_CONTAINER=false \
  --mount "type=bind,source=$PWD,target=/workspace,readonly" \
  --workdir /workspace novinity-ci:backend \
  python -B -m unittest discover -s tests/backend
```

From `frontend/` after installing dependencies:

```sh
node --test tests/unit/*.test.js
npm run build
```

CI also runs mocked browser scenarios on desktop, tablet, and mobile. See the [deployment guide](docs/deployment.md) for local browser checks and infrastructure verification.

## Challenges and Lessons Learned

- **Technical terms can look like personal information.** Context and a terminology catalog help, and users can correct the outgoing text.
- **Job postings vary in quality.** Missing résumé evidence is different from a missing skill. Novinity separates preferred qualifications where identifiable and reports when details are limited.
- **Containers can scale to zero.** PostgreSQL preserves application records and credit reservations. In-progress reviews and approvals can expire or be lost when the backend process is replaced.
- **Health checks have a narrow purpose.** A successful `/hello` confirms that FastAPI responds. Signed-in tests are still needed to verify database access, consent, and provider requests.

**Current limits.** Scanned PDFs without extractable text are unsupported. Automatic Job Discovery and AI Career Roadmap are enabled in production. A fresh signed-in test from a real search through approved NVIDIA roadmap generation is still pending verification.
