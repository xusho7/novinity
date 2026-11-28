"""Check PostgreSQL configuration without opening database connections."""

import os
import unittest
from unittest.mock import patch

import psycopg

from backend.db.database import connect_db


class DatabaseConnectionTests(unittest.TestCase):
    def setUp(self):
        self.environ = self.enterContext(patch.dict(os.environ, {
            "CAREERFORGE_DB_PASSWORD": "fictional-password",
        }, clear=True))
        self.connect = self.enterContext(patch("backend.db.database.psycopg.connect"))

    def configure_remote(self):
        self.environ.update({
            "CAREERFORGE_DB_HOST": "postgres.example.test",
            "CAREERFORGE_DB_NAME": "novinity_test",
            "CAREERFORGE_DB_USER": "novinity_app",
        })

    def test_local_defaults_keep_existing_driver_behavior(self):
        self.assertIs(connect_db(), self.connect.return_value)
        self.connect.assert_called_once_with(
            host="localhost", port=5432, dbname="careerforge_db", user="postgres",
            password="fictional-password",
        )

    def test_remote_connection_defaults_to_verified_tls_and_keeps_caller_options(self):
        self.configure_remote()
        connect_db(connect_timeout=2, options="-c statement_timeout=1000")
        self.connect.assert_called_once_with(
            host="postgres.example.test", port=5432, dbname="novinity_test", user="novinity_app",
            password="fictional-password", sslmode="verify-full", sslrootcert="system", gssencmode="disable",
            connect_timeout=2, options="-c statement_timeout=1000",
        )

    def test_configured_remote_port_and_ca_are_passed_to_driver(self):
        self.configure_remote()
        self.environ.update({
            "CAREERFORGE_DB_PORT": "6432",
            "CAREERFORGE_DB_SSLMODE": "verify-full",
            "CAREERFORGE_DB_SSLROOTCERT": "/fixtures/trusted-roots.pem",
        })
        connect_db()
        self.assertEqual(self.connect.call_args.kwargs["port"], 6432)
        self.assertEqual(self.connect.call_args.kwargs["sslmode"], "verify-full")
        self.assertEqual(self.connect.call_args.kwargs["sslrootcert"], "/fixtures/trusted-roots.pem")

    def test_remote_rejects_weaker_tls_even_if_driver_defaults_allow_it(self):
        self.configure_remote()
        for mode in ("disable", "allow", "prefer", "require", "verify-ca", ""):
            with self.subTest(mode=mode), patch.dict(self.environ, CAREERFORGE_DB_SSLMODE=mode):
                with self.assertRaisesRegex(psycopg.OperationalError, "requires sslmode=verify-full"):
                    connect_db()
        self.connect.assert_not_called()

    def test_local_can_configure_tls_explicitly(self):
        self.environ.update({
            "CAREERFORGE_DB_HOST": "127.0.0.1",
            "CAREERFORGE_DB_SSLMODE": "verify-full",
            "CAREERFORGE_DB_SSLROOTCERT": "/fixtures/local-ca.pem",
        })
        connect_db()
        self.assertEqual(self.connect.call_args.kwargs["sslmode"], "verify-full")
        self.assertEqual(self.connect.call_args.kwargs["sslrootcert"], "/fixtures/local-ca.pem")

    def test_missing_local_password_stops_before_connecting(self):
        del self.environ["CAREERFORGE_DB_PASSWORD"]
        with self.assertRaises(KeyError):
            connect_db()
        self.connect.assert_not_called()

    def test_missing_or_empty_remote_credentials_stop_before_connecting(self):
        self.configure_remote()
        for name in ("CAREERFORGE_DB_NAME", "CAREERFORGE_DB_USER", "CAREERFORGE_DB_PASSWORD"):
            with self.subTest(name=name), patch.dict(self.environ):
                self.environ.pop(name)
                with self.assertRaises(KeyError):
                    connect_db()
                self.environ[name] = ""
                with self.assertRaises(psycopg.OperationalError):
                    connect_db()
        self.connect.assert_not_called()


    def test_novinity_database_settings_win_and_empty_required_values_fail(self):
        self.configure_remote()
        self.environ.update({
            "NOVINITY_DB_HOST": "preferred.example.test",
            "NOVINITY_DB_NAME": "preferred_database",
            "NOVINITY_DB_USER": "preferred_user",
            "NOVINITY_DB_PASSWORD": "preferred-fixture",
            "NOVINITY_DB_PORT": "6432",
        })
        connect_db()
        self.connect.assert_called_once_with(
            host="preferred.example.test", port=6432, dbname="preferred_database",
            user="preferred_user", password="preferred-fixture", sslmode="verify-full",
            sslrootcert="system", gssencmode="disable",
        )
        self.connect.reset_mock()
        for field in ("HOST", "NAME", "USER", "PASSWORD", "PORT", "SSLMODE", "SSLROOTCERT"):
            with self.subTest(field=field), patch.dict(self.environ, {f"NOVINITY_DB_{field}": ""}):
                with self.assertRaises(psycopg.OperationalError):
                    connect_db()
        self.connect.assert_not_called()
