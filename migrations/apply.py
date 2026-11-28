"""Initialize the Novinity schema using the Supabase Session pooler over verified TLS."""

import argparse
import getpass
from hashlib import sha256
import os
from pathlib import Path
import re
import sys

import psycopg
from psycopg import sql

DIRECTORY = Path(__file__).resolve().parent
MIGRATIONS = (
    "000_create_applications.sql",
    "001_add_application_owner.sql",
    "002_add_technical_terms.sql",
    "003_seed_huggingface_technical_terms.sql",
    "004_restrict_novinity_data_access.sql",
    "005_add_provider_reservations.sql",
)
ROLE = "novinity_app"


def migration_contents(name):
    data = (DIRECTORY / name).read_bytes()
    text = re.sub(r"(?m)^\s*--[^\n]*", "", data.decode())
    wrapper = re.fullmatch(r"\s*BEGIN;\s*(.*?)\s*COMMIT;\s*", text, re.S)
    if not wrapper:
        raise ValueError(f"Missing transaction wrapper in {name}.")
    return sha256(data).hexdigest(), wrapper[1]


def ensure_runtime_role(db, password):
    role = db.execute(
        """SELECT rolcanlogin AND NOT (rolsuper OR rolcreatedb OR rolcreaterole
                  OR rolreplication OR rolbypassrls OR rolinherit),
                  NOT EXISTS (SELECT 1 FROM pg_auth_members WHERE member = pg_roles.oid)
           FROM pg_roles WHERE rolname = %s""", (ROLE,),
    ).fetchone()
    if role is not None:
        if not all(role):
            raise ValueError("Existing Novinity role has unsafe attributes or memberships.")
        return
    if not password:
        raise ValueError("A separate runtime password is required to create the Novinity role.")
    verifier = db.pgconn.encrypt_password(password.encode(), ROLE.encode(), b"scram-sha-256").decode()
    db.execute(sql.SQL(
        "CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
        "NOREPLICATION NOBYPASSRLS NOINHERIT PASSWORD {}"
    ).format(sql.Identifier(ROLE), sql.Literal(verifier)))


def apply_migrations(db, runtime_password):
    migrations = {name: migration_contents(name) for name in MIGRATIONS}
    applied = []
    with db.transaction():
        db.execute("SET LOCAL statement_timeout = '60s'")
        db.execute("SELECT pg_advisory_xact_lock(1837733409, 946895427)")
        db.execute("CREATE SCHEMA IF NOT EXISTS novinity_admin")
        db.execute("REVOKE ALL ON SCHEMA novinity_admin FROM PUBLIC")
        db.execute("""CREATE TABLE IF NOT EXISTS novinity_admin.schema_migrations (
            name text PRIMARY KEY, sha256 text NOT NULL,
            applied_at timestamptz NOT NULL DEFAULT now()
        )""")
        history = dict(db.execute(
            "SELECT name, sha256 FROM novinity_admin.schema_migrations"
        ).fetchall())
        if set(history) != set(MIGRATIONS[:len(history)]) or any(
            migrations[name][0] != digest for name, digest in history.items()
        ):
            raise ValueError("Migration history is inconsistent with the checked-in SQL.")
        if not history and any(db.execute(
            "SELECT to_regclass('public.applications'), to_regclass('public.technical_terms')"
        ).fetchone()):
            raise ValueError("Novinity tables already exist without migration history. Review before baselining.")
        ensure_runtime_role(db, runtime_password)
        for name, (digest, statement) in migrations.items():
            if name in history:
                continue
            db.execute(statement, prepare=False)
            db.execute("INSERT INTO novinity_admin.schema_migrations (name, sha256) VALUES (%s, %s)",
                       (name, digest))
            applied.append(name)
    return applied


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", required=True)
    parser.add_argument("--host", required=True, help="Supabase Session pooler hostname.")
    parser.add_argument("--user", required=True, help="Project-qualified migration username.")
    parser.add_argument("--ca", required=True, type=Path)
    args = parser.parse_args()
    if (not re.fullmatch(r"[a-z0-9-]+\.pooler\.supabase\.com", args.host, re.I)
            or not re.fullmatch(r"[a-z0-9_]+\.[a-z0-9]+", args.user)
            or not args.ca.is_file()):
        parser.error("Supply the Session pooler hostname, project-qualified username, and CA file.")
    migration_password = os.environ.get("NOVINITY_MIGRATION_PASSWORD")
    runtime_password = os.environ.get("NOVINITY_RUNTIME_PASSWORD")
    if sys.stdin.isatty() and sys.stderr.isatty():
        if migration_password is None:
            migration_password = getpass.getpass("Migration database password: ")
        if runtime_password is None:
            runtime_password = getpass.getpass("New runtime role password (blank on repeat): ")
    if not migration_password:
        parser.error("A migration password is required through the prompt or protected environment.")
    try:
        with psycopg.connect(host=args.host, port=5432, dbname="postgres", user=args.user,
                             password=migration_password, sslmode="verify-full",
                             sslrootcert=str(args.ca.resolve()), gssencmode="disable",
                             connect_timeout=8, autocommit=True) as db:
            applied = apply_migrations(db, runtime_password)
    except psycopg.Error as error:
        state = error.sqlstate or "unavailable"
        print(f"Migration failed; SQLSTATE: {state}. No migration changes committed.", file=sys.stderr)
        return 1
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    print("Applied " + ", ".join(applied) if applied else "All Novinity migrations are already applied.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
