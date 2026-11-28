from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import unittest

import psycopg
from psycopg import sql

from migrations.apply import MIGRATIONS, ROLE, apply_migrations, migration_contents

ROOT = Path(__file__).resolve().parents[2]
SOCKET = os.environ.get("NOVINITY_TEST_MIGRATION_SOCKET")


class BootstrapFilesTests(unittest.TestCase):
    def test_history_hashes_the_original_migration_files(self):
        self.assertEqual(len(MIGRATIONS), 6)
        for name in MIGRATIONS:
            digest, contents = migration_contents(name)
            self.assertEqual(digest, hashlib.sha256((ROOT / "migrations" / name).read_bytes()).hexdigest())
            self.assertFalse(contents.lstrip().startswith("BEGIN;"))
            self.assertFalse(contents.rstrip().endswith("COMMIT;"))

    def test_bicep_and_docker_use_the_pinned_public_certificate(self):
        data = (ROOT / "docker/certs/supabase-ca.pem").read_bytes()
        self.assertRegex(data, rb"\A-----BEGIN CERTIFICATE-----\r?\n(?:[A-Za-z0-9+/=]+\r?\n)+-----END CERTIFICATE-----\s*\Z")
        dockerfile = (ROOT / "Dockerfile").read_text()
        self.assertIn(hashlib.sha256(data).hexdigest(), dockerfile)
        config = (ROOT / "infra/modules/container-app.bicep").read_text()
        self.assertIn("NOVINITY_DB_SSLMODE: 'verify-full'", config)
        self.assertIn("/etc/novinity/certs/supabase-ca.pem", config)


@unittest.skipUnless(SOCKET == "/var/run/novinity-test-postgres", "Requires the disposable PostgreSQL socket")
class BootstrapPostgreSQLTests(unittest.TestCase):
    def test_fresh_bootstrap_repeats_and_denies_api_roles(self):
        with psycopg.connect(host=SOCKET, dbname="novinity_migration_test",
                             user="postgres", autocommit=True) as db:
            self.assertEqual(db.execute("SELECT to_regclass('public.applications')").fetchone(), (None,))
            for role in ("anon", "authenticated", "service_role"):
                identifier = sql.Identifier(role)
                db.execute(sql.SQL("CREATE ROLE {}").format(identifier))
                db.execute(sql.SQL(
                    "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO {}"
                ).format(identifier))
            self.assertEqual(apply_migrations(db, "fixture-only-password"), list(MIGRATIONS))
            self.assertEqual(apply_migrations(db, None), [])
            self.assertEqual(db.execute("SELECT count(*) FROM public.technical_terms").fetchone(), (220,))
            for role in ("anon", "authenticated", "service_role"):
                for table in ("applications", "technical_terms"):
                    with self.assertRaises(psycopg.errors.InsufficientPrivilege), db.transaction():
                        db.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
                        db.execute(sql.SQL("SELECT id FROM public.{} LIMIT 0").format(sql.Identifier(table)))
            with db.transaction():
                db.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(ROLE)))
                self.assertIsNotNone(db.execute("""INSERT INTO public.applications (company, position, status)
                    VALUES ('Fictional', 'Test engineer', 'applied') RETURNING id""").fetchone())
                self.assertEqual(db.execute("SELECT count(*) FROM public.technical_terms").fetchone(), (220,))
            with self.assertRaises(psycopg.errors.InsufficientPrivilege), db.transaction():
                db.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(ROLE)))
                db.execute("DELETE FROM public.technical_terms")
            self.verify_provider_reservations(db)
            db.execute("UPDATE novinity_admin.schema_migrations SET sha256 = 'fixture-tampered'")
            with self.assertRaisesRegex(ValueError, "Migration history"):
                apply_migrations(db, None)

    def verify_provider_reservations(self, db):
        def reserve_search(_):
            with psycopg.connect(host=SOCKET, dbname="novinity_migration_test", user="postgres") as client:
                client.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(ROLE)))
                return client.execute("SELECT novinity_admin.reserve_theirstack('search', 3, 9)").fetchone()[0]

        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(sum(pool.map(reserve_search, range(6))), 3)
        self.assertFalse(reserve_search(None))
        with db.transaction():
            db.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(ROLE)))
            self.assertTrue(db.execute("SELECT novinity_admin.reserve_theirstack('location', 1, 24)").fetchone()[0])
        for role in ("anon", "authenticated", "service_role"):
            with self.assertRaises(psycopg.errors.InsufficientPrivilege), db.transaction():
                db.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
                db.execute("SELECT novinity_admin.reserve_theirstack('search', 1, 200)")
        with self.assertRaises(psycopg.errors.InsufficientPrivilege), db.transaction():
            db.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(ROLE)))
            db.execute("DELETE FROM novinity_admin.theirstack_reservations")
        db.execute("UPDATE novinity_admin.theirstack_reservations SET expires_at = now() - interval '1 second'")
        self.assertTrue(reserve_search(None))
