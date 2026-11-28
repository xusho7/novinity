"""Verify the fresh-database migration order and schema without using live data."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"
BASELINE = "000_create_applications.sql"
FILES = (
    BASELINE,
    "001_add_application_owner.sql",
    "002_add_technical_terms.sql",
    "003_seed_huggingface_technical_terms.sql",
)


class MigrationFileTests(unittest.TestCase):
    def test_migrations_are_ordered_and_wrapped_in_transactions(self):
        names = sorted(path.name for path in MIGRATIONS.glob("*.sql"))
        self.assertEqual(names[:len(FILES)], list(FILES))
        for name in FILES:
            with self.subTest(name=name):
                lines = (MIGRATIONS / name).read_text().splitlines()
                sql = "\n".join(line for line in lines if not line.lstrip().startswith("--")).strip()
                self.assertTrue(sql.startswith("BEGIN;"))
                self.assertTrue(sql.endswith("COMMIT;"))

    def test_baseline_defines_only_the_empty_applications_table(self):
        sql = (MIGRATIONS / BASELINE).read_text().upper()
        self.assertIn("CREATE TABLE PUBLIC.APPLICATIONS", sql)
        self.assertIn("GENERATED ALWAYS AS IDENTITY PRIMARY KEY", sql)
        self.assertNotIn("OWNER_ID", sql)
        self.assertNotRegex(sql, r"\b(?:INSERT|COPY|UPDATE|DELETE|DROP|TRUNCATE)\b")


@unittest.skipUnless(os.environ.get("NOVINITY_TEST_PG_BIN"), "Set NOVINITY_TEST_PG_BIN to run PostgreSQL integration")
class MigrationPostgreSQLTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bin_dir = Path(os.environ["NOVINITY_TEST_PG_BIN"]).resolve(strict=True)
        root = Path(cls.enterClassContext(tempfile.TemporaryDirectory(prefix="novinity-pg-", dir="/tmp")))
        cls.env = {"PATH": str(bin_dir) + ":/usr/bin:/bin", "HOME": str(root), "LC_ALL": "C"}
        cls.pg_ctl = bin_dir / "pg_ctl"
        cls.psql = bin_dir / "psql"
        cls.data = root / "data"
        cls.socket = root / "socket"
        cls.socket.mkdir(mode=0o700)
        subprocess.run([bin_dir / "initdb", "-D", cls.data, "-U", "novinity_test", "--locale=C",
                        "--encoding=UTF8", "--auth-local=trust", "--auth-host=reject", "--no-sync"],
                       env=cls.env, check=True, capture_output=True, text=True, timeout=30)
        cls.addClassCleanup(cls.stop_cluster)
        subprocess.run([cls.pg_ctl, "-D", cls.data, "-l", root / "postgres.log", "-w", "-t", "15",
                        "-o", f"-c listen_addresses='' -k {cls.socket} -p 18543", "start"],
                       env=cls.env, check=True, capture_output=True, text=True, timeout=30)
        cls.db("-c", "CREATE DATABASE novinity_migration_test;", database="postgres")

    @classmethod
    def stop_cluster(cls):
        if (cls.data / "postmaster.pid").exists():
            subprocess.run([cls.pg_ctl, "-D", cls.data, "-m", "fast", "-w", "-t", "15", "stop"],
                           env=cls.env, check=True, capture_output=True, text=True, timeout=25)

    @classmethod
    def db(cls, *args, database="novinity_migration_test"):
        return subprocess.run([cls.psql, "-XAtq", "--no-password", "--set=ON_ERROR_STOP=1",
                               "--host", cls.socket, "--port", "18543", "--username", "novinity_test",
                               "--dbname", database, *args],
                              env=cls.env, check=True, capture_output=True, text=True, timeout=20).stdout.strip()

    def test_full_migration_chain_creates_existing_schema_and_public_seed(self):
        self.assertEqual(self.db("-c", "SELECT count(*) FROM pg_tables WHERE schemaname = 'public';"), "0")
        for name in FILES:
            with self.subTest(migration=name):
                self.db("-f", MIGRATIONS / name)

        columns = self.db("-c", """
            SELECT column_name, data_type, coalesce(character_maximum_length::text, ''),
                   is_nullable, is_identity
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'applications' ORDER BY ordinal_position;
        """)
        self.assertEqual(columns.splitlines(), [
            "id|integer||NO|YES", "company|character varying|100|NO|NO",
            "position|character varying|150|NO|NO", "status|character varying|50|NO|NO",
            "date_applied|date||YES|NO", "expected_response|character varying|100|YES|NO",
            "owner_id|uuid||YES|NO",
        ])
        self.assertEqual(self.db("-c", """
            SELECT indexname FROM pg_indexes
            WHERE schemaname = 'public' AND tablename = 'applications' ORDER BY indexname;
        """).splitlines(), ["applications_owner_id_idx", "applications_pkey"])
        self.assertEqual(self.db("-c", "SELECT count(*) FROM public.applications;"), "0")
        self.assertEqual(self.db("-c", """
            SELECT count(*), count(DISTINCT lower(canonical_term)) FROM public.technical_terms;
        """), "220|220")
        self.assertEqual(self.db("-c", """
            SELECT canonical_term, is_ambiguous, array_to_string(aliases, ',')
            FROM public.technical_terms
            WHERE canonical_term IN ('Linux', 'Ruby', 'Azure', 'Google Cloud', 'MapReduce')
            ORDER BY canonical_term;
        """).splitlines(), [
            "Azure|t|Microsoft Azure", "Google Cloud|f|GCP,Google Cloud Platform", "Linux|t|",
            "MapReduce|t|", "Ruby|t|",
        ])

        self.assertEqual(self.db("-c", """
            BEGIN;
            INSERT INTO public.applications (company, "position", status, expected_response, owner_id)
            VALUES ('Fictional Labs', 'Test engineer', 'applied', '2026-12-01',
                    '00000000-0000-0000-0000-000000000001')
            RETURNING id, expected_response, owner_id;
            ROLLBACK;
        """), "1|2026-12-01|00000000-0000-0000-0000-000000000001")
        self.assertEqual(self.db("-c", "SELECT count(*) FROM public.applications;"), "0")
