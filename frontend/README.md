# Novinity frontend

A React application tracker, written in JavaScript and built with Vite.
It lists and adds applications through the existing FastAPI
`GET /applications` and `POST /applications` endpoints.

## Requirements

- Node.js 20.19+ in the 20.x series, or 22.12+ (Node.js 24 is supported).
- npm 7 or newer.

## Run locally

First, start FastAPI from the CareerForge project folder in one terminal, with
the existing database environment setting available:

```sh
.venv/bin/python -B -m uvicorn backend.api.app:app --host 127.0.0.1 --port 8000
```

In a second terminal, also starting from the CareerForge project folder:

```sh
cd frontend
npm install
npm run dev
```

Open the local URL printed by Vite, usually http://localhost:5173.
Press Ctrl+C in the terminal to stop the server.
After the first installation, you only need `npm run dev` to start it again.

The browser requests `/applications` from Vite. Vite's development proxy forwards
that request to `http://127.0.0.1:8000/applications`, so no backend CORS change is
needed. A proxy is a middle step that passes the request to another server.

The page shows a loading message while waiting, an empty message if there are
no applications, or an error message if the request fails. Missing dates display
as "Not set". If a request fails, check the backend and reload the page.

## AI discovery, matching, and roadmap availability

Each frontend flag defaults to off. Only the exact value `true` enables its controls.
The flags work in normal Vite development and are embedded at build time in production.

| Feature | Frontend flag | Backend flag for authorized live use |
| --- | --- | --- |
| AI Job Recommendations (local Vite) | `VITE_CAREERFORGE_LIVE_JOB_RECOMMENDATIONS` | `CAREERFORGE_JOB_RECOMMENDATIONS_LIVE` |
| Job discovery and location lookup | `VITE_CAREERFORGE_LIVE_JOB_DISCOVERY` | `CAREERFORGE_JOB_DISCOVERY_LIVE` |
| NVIDIA resume analysis for job discovery | `VITE_CAREERFORGE_LIVE_JOB_MATCHING` | `CAREERFORGE_JOB_MATCHING_LIVE` |
| Career roadmap | `VITE_CAREERFORGE_LIVE_JOB_ROADMAP` | `CAREERFORGE_JOB_ROADMAP_LIVE` |

The browser discovery workflow needs both discovery and matching enabled.
It first asks permission to send the exact reviewed resume to NVIDIA for up to
three search titles. TheirStack receives only the approved search titles and
selected location. Novinity ranks postings locally from mandatory skill keyword
coverage and shows matched and missing keywords. Open a ranked job's **View Roadmap**
page and separately approve sharing its job title, company, and skill keywords
to generate a roadmap.

To display the controls on localhost without enabling backend provider calls,
start the normal frontend with the flags you want. For example, from `frontend/`:

```sh
VITE_CAREERFORGE_LIVE_JOB_DISCOVERY=true \
VITE_CAREERFORGE_LIVE_JOB_MATCHING=true \
VITE_CAREERFORGE_LIVE_JOB_ROADMAP=true \
npm run dev -- --host localhost --port 5173 --strictPort
```

Keep the corresponding backend flags unset or explicitly `false` for offline use.
Set `CAREERFORGE_JOB_RECOMMENDATIONS_LIVE=false` explicitly to block NVIDIA
recommendations during offline preparation. An unset recommendations backend
flag preserves the existing API behavior. The independent recommendations
frontend flag applies to normal Vite development.
The browser's flags do not grant API access or authorize disclosure. To test the
working flows without external requests, run
`node testing/browser-regression.mjs normal-enabled` from `frontend/`.
The suite injects fictional auth and responses in a temporary instance using the
normal Vite configuration. `normal-disabled` and `discovery-only` exercise the
disabled and mixed configurations. The existing mock Vite setup remains separate
on port 5174. Start its mock backend from the repository root with
`.venv/bin/python -B -m tests.backend.serve_mock_resume_analysis`. It listens on port 8001.

For an explicitly authorized future live run, keep provider credentials in the
backend environment. Discovery requires `THEIRSTACK_API_KEY` and uses server
credit limits. Resume analysis and roadmaps require `NVIDIA_API_KEY`. Set only the
backend flags needed for that run after confirming the applicable provider limits.
Never use a `VITE_` variable for a provider key.

For offline local resume review in the matching workflow, bind FastAPI to
`127.0.0.1`, use `--no-proxy-headers`, and set
`CAREERFORGE_DEV_TOKYO_LOCATIONS=true` with `CAREERFORGE_JOB_DISCOVERY_LIVE=false`.
For a future approved live run, set the fixture flag to `false`; the live
discovery flag also takes precedence over the fixture.

For a one-posting live job search, set `CAREERFORGE_DISCOVERY_CANDIDATES=1` and
`CAREERFORGE_DISCOVERY_DAILY_CREDITS=1` for that backend process. These limits
apply to job postings, separately from location lookups. Choosing a country can
load a location page immediately. Searching cities, loading more, or retrying can
each request another page. A one-request location test needs a separate
request-count guard or a fixture for the initial browse page.

The previous single discovery assessment flag is no longer used. Scoring up to
three jobs makes no NVIDIA requests. Resume analysis makes one NVIDIA request
on confirmation. After a recognized failure, the same review can be retried
once with a fresh confirmation. Each roadmap requires its own approved NVIDIA call.

For production, pass the same frontend flags to `npm run build` or set them in
`frontend/.env.production.local`. Rebuild to change them. Restart Vite to pick up
changes to development env files. Serve the SPA at `/auth/callback` and
`/reset-password`, and forward `/applications` and `/resume` to the backend on
the same HTTPS origin. The development proxy is absent from the build.

## Set up Google sign-in

1. In Supabase, open **Authentication → Sign In / Providers → Google** and copy the callback URL shown there. For a hosted project it is `https://<project-ref>.supabase.co/auth/v1/callback`.
2. In Google Cloud Console, select a project and open **Google Auth Platform → Branding**. Enter Novinity's display name, support email, and developer contact. Under **Audience**, choose External for personal Google accounts. While testing, add the Google accounts you will use as test users. Under **Data Access**, select the basic identity scopes (`openid`, email, and profile).
3. In **Google Auth Platform → Clients**, create an OAuth client of type **Web application**. For local development, add `http://localhost:5173` to **Authorized JavaScript origins** (or the exact origin you use). Under **Authorized redirect URIs**, paste the Supabase callback from step 1. Save and copy the Client ID and Client Secret.
4. Back in Supabase's Google provider settings, enable Google, enter the Client ID and Client Secret, and save. Keep the secret in Supabase. The frontend continues to use only `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY`.
5. In **Authentication → URL Configuration**, add `http://localhost:5173/auth/callback` under **Redirect URLs**. Use the exact origin and port printed by Vite. For a hosted frontend, add its exact HTTPS `/auth/callback` URL and serve the SPA at that path. Keep the existing Site URL and email confirmation and password reset redirects configured.
6. Open the normal Vite app, choose **Continue with Google** on Log In or Sign Up, and use an allowed Google test account. Verify Applications opens, refresh to confirm the session restores, and sign out. Try cancelling once to verify that email sign-in remains available.

Google redirects to Supabase. Supabase then redirects to Novinity. The two callback addresses belong in different dashboards. Novinity uses the resulting Supabase user ID as the record owner.

[Supabase Google setup](https://supabase.com/docs/guides/auth/social-sign-in/auth-google) · [Supabase redirect URLs](https://supabase.com/docs/guides/auth/redirect-urls) · [Google OAuth client setup](https://developers.google.com/workspace/guides/create-credentials)

## Run frontend unit tests

From `frontend/`, run:

```sh
node --test tests/unit/*.test.js
```

## Build and preview

```sh
npm run build
npm run preview
```

`build` creates optimized website files in `dist/`. `preview` serves those files
locally so you can check the build. Neither command deploys the website.
The proxy is configured for `npm run dev` only. A built or deployed frontend
needs its own routing setup for `/applications`.

## Files

- `index.html`: the browser's starting HTML document.
- `src/main.jsx`: starts React and attaches it to the HTML document.
- `src/App.jsx`: displays the application list and submits new applications.
- `src/styles/index.css`: the page's colors, typography, and responsive layout.
- `vite.config.js`: enables React support and the development API proxy.
- `package.json`: lists dependencies and commands.
- `package-lock.json`: records the exact installed dependency versions.
- `.gitignore`: keeps dependencies, build output, and local settings out of Git.

All frontend commands should be run inside this folder. The Python CLI, backend,
database code, and Python tests remain separate in the parent project.
