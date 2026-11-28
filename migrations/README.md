# Initialize a fresh Novinity PostgreSQL database

Use this sequence only for a new, empty database. The SQL files do not create
the database itself or any roles. Run the migrations with a database owner or
a migration role with permission to create and alter the objects in `public`.
Use a separate, least-privilege role for the FastAPI runtime.

Apply the files once from the repository root, in this order.

1. `000_create_applications.sql` creates the empty Applications table and its
   generated integer ID.
2. `001_add_application_owner.sql` adds the UUID ownership column and its index.
3. `002_add_technical_terms.sql` creates the privacy terminology catalog and
   inserts the baseline public vocabulary.
4. `003_seed_huggingface_technical_terms.sql` adds reviewed public terminology.

Each file manages its own transaction. Set the target database and migration
role via standard PostgreSQL client settings. For a remote server, verify its
hostname and certificate with `PGSSLMODE=verify-full` and an appropriate CA
configuration. Supply the password through a prompt or a protected credential
mechanism. Confirm that the connection points to the empty target before
running the migrations.

```sh
psql -X -v ON_ERROR_STOP=1 -f migrations/000_create_applications.sql &&
psql -X -v ON_ERROR_STOP=1 -f migrations/001_add_application_owner.sql &&
psql -X -v ON_ERROR_STOP=1 -f migrations/002_add_technical_terms.sql &&
psql -X -v ON_ERROR_STOP=1 -f migrations/003_seed_huggingface_technical_terms.sql
```

Stop on any error. Files that committed before a failure remain applied.
Record which files committed before resuming since 000 and 001 are one-time
migrations. For an existing database, inspect the installed schema and migration
history first. An existing `applications` table means the baseline should
be skipped. Never restore local application records or backups into a fresh
environment as part of this process.

Verify that `public.applications` contains zero rows and
`public.technical_terms` contains 220 public vocabulary rows. Grant the runtime
role CRUD access to `public.applications` and read access to
`public.technical_terms`, along with access to the schema. Verify that the
runtime role can insert an application and read it back with the intended owner.

## Local migration verification

Static checks run with the normal backend tests. To also run the PostgreSQL
test, set `NOVINITY_TEST_PG_BIN` to a directory containing `initdb`, `pg_ctl`,
and `psql`, then run:

```sh
NOVINITY_TEST_PG_BIN=/path/to/postgresql/bin \
  python -B -m unittest tests.backend.test_database_migrations
```

The test starts a temporary cluster with TCP disabled and a private Unix
socket. It uses no configured database credentials and stops the cluster
when the test finishes.

## Hosted Supabase bootstrap

The commands above are for the original local schema. For a fresh Supabase
database, use the checksum-tracked runner after explicit approval:

```sh
.venv/bin/python -B migrations/apply.py --apply \
  --host '<Session pooler hostname>' --user '<project-qualified migration user>' \
  --ca docker/certs/supabase-ca.pem
```

Enter the migration and new runtime passwords at the hidden prompts. Use
different passwords. Automation can provide them from the protected
`NOVINITY_MIGRATION_PASSWORD` and `NOVINITY_RUNTIME_PASSWORD` environment
variables. Use migration credentials only for this bootstrap. FastAPI
uses `novinity_app.<project-ref>` and the runtime password, not the migration
role. A repeat run does not rotate the runtime password.

The runner wraps all pending migrations and history updates in one transaction,
uses an advisory lock, and refuses unknown or changed history or an existing
untracked schema. Migration 004 grants only application CRUD and terminology
read access to the runtime role. It enables RLS on both tables, removes Data
API role grants and fails if those roles retain effective access. The backend
continues to enforce ownership by authenticated user ID. It does not change
Supabase Auth tables or users.

Before enabling traffic, check the deployed pooler login for the runtime role
and probe the Supabase Data API with no key, a publishable key, and a normal
signed-in test account. Use read-only zero-row requests. An eligible API role
should be denied even when tables exist. A 404 before migration alone is
insufficient. Verify the project-level API schema settings separately.
