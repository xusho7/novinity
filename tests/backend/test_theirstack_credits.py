from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import time
import unittest
from unittest.mock import patch

import psycopg

from backend.jobs.job_discovery import DiscoveryError, PublicPostingCache
from backend.jobs.theirstack_credits import CreditLedger, PostgresCreditLedger, RESERVATION_SECONDS


class TheirStackCreditTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / "credits.sqlite3"
        self.now = 2_000_000_000
        self.expiry = self.now + 60
        self.ledger = CreditLedger(self.path, clock=lambda: self.now)

    def initialize(self):
        self.ledger.initialize("existing-search", 3, self.expiry)

    def test_migration_is_idempotent_and_expires_at_original_cutoff(self):
        self.initialize()
        self.initialize()
        self.assertEqual(self.ledger.active_credits(), 3)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError):
            self.ledger.initialize("existing-search", 3, self.expiry + 1)
        self.now = self.expiry
        self.assertEqual(self.ledger.active_credits(), 0)
        self.initialize()
        self.assertEqual(self.ledger.active_credits(), 0)

    def test_new_processes_share_reservations_and_the_thirty_credit_limit(self):
        self.initialize()
        script = (
            "from backend.jobs.theirstack_credits import CreditLedger; import sys; "
            "ledger = CreditLedger(sys.argv[1], clock=lambda: 2000000000); "
            "print(ledger.reserve(int(sys.argv[2]), 30))"
        )
        def reserve_in_process(credits):
            return subprocess.check_output([sys.executable, "-B", "-c", script, str(self.path), str(credits)], text=True).strip()

        self.assertEqual(reserve_in_process(27), "True")
        self.assertEqual(reserve_in_process(1), "False")
        self.assertEqual(self.ledger.active_credits(), 30)
        self.now += RESERVATION_SECONDS
        self.assertEqual(self.ledger.active_credits(), 0)

    def test_concurrent_connections_cannot_over_reserve(self):
        self.initialize()
        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(
                lambda _: CreditLedger(self.path, clock=lambda: self.now).reserve(3, 30), range(12),
            ))
        self.assertEqual(results.count(True), 9)
        self.assertEqual(self.ledger.active_credits(), 30)

    def test_search_keeps_timeout_reservation_and_cache_does_not_reserve_twice(self):
        self.initialize()
        settings = {"CAREERFORGE_DISCOVERY_CREDIT_LEDGER": str(self.path),
                    "CAREERFORGE_DISCOVERY_DAILY_CREDITS": "30", "CAREERFORGE_DISCOVERY_CANDIDATES": "3"}
        self.now = time()
        with patch.dict(os.environ, settings), patch("backend.jobs.job_discovery.attempt_request", side_effect=(
            DiscoveryError("Fixture timeout", "unavailable"), {"data": []},
        )) as provider:
            with self.assertRaisesRegex(DiscoveryError, "Fixture timeout"):
                PublicPostingCache().search("JP", 1850147, ["software engineer"])
            provider.assert_called_once()
            self.assertEqual(self.ledger.active_credits(), 6)
            restarted = PublicPostingCache()
            self.assertFalse(restarted.search("JP", 1850147, ["software engineer"])[1])
            self.assertTrue(restarted.search("JP", 1850147, ["software engineer"])[1])
            self.assertEqual(self.ledger.active_credits(), 9)
            self.assertEqual(provider.call_count, 2)

    def test_invalid_ledger_blocks_search_without_calling_provider(self):
        with patch.dict(os.environ, {"CAREERFORGE_DISCOVERY_CREDIT_LEDGER": str(self.path)}), \
             patch("backend.jobs.job_discovery.attempt_request") as provider:
            with self.assertRaisesRegex(DiscoveryError, "credit ledger is unavailable"):
                PublicPostingCache().search("JP", 1850147, ["software engineer"])
            self.assertFalse(self.path.exists())
            with closing(sqlite3.connect(self.path)):
                pass
            with self.assertRaisesRegex(DiscoveryError, "credit ledger is unavailable"):
                PublicPostingCache().search("JP", 1850147, ["software engineer"])
            provider.assert_not_called()


class CloudTheirStackCreditTests(unittest.TestCase):
    def test_container_caps_search_and_location_calls_even_if_bypass_is_requested(self):
        with patch.dict(os.environ, {"NOVINITY_CONTAINER": "true"}, clear=True), \
             patch.object(PostgresCreditLedger, "reserve", side_effect=[False, False]) as reserve, \
             patch("backend.jobs.job_discovery.attempt_request") as provider:
            cache = PublicPostingCache()
            with self.assertRaisesRegex(DiscoveryError, "credit budget"):
                cache.search("JP", 1850147, ["software engineer"], enforce_credit_budget=False)
            with self.assertRaisesRegex(DiscoveryError, "location lookup limit"):
                cache.locations("JP", "Tokyo")
            self.assertEqual([call.kwargs for call in reserve.call_args_list], [{}, {"kind": "location"}])
            self.assertEqual(reserve.call_args_list[1].args, (1, 24))
            provider.assert_not_called()

    def test_container_blocks_paid_calls_when_postgres_ledger_is_unavailable(self):
        with patch.dict(os.environ, {"NOVINITY_CONTAINER": "true"}, clear=True), \
             patch("backend.jobs.theirstack_credits.connect_db", side_effect=psycopg.OperationalError), \
             patch("backend.jobs.job_discovery.attempt_request") as provider:
            cache = PublicPostingCache()
            with self.assertRaisesRegex(DiscoveryError, "credit ledger is unavailable"):
                cache.search("JP", 1850147, ["software engineer"])
            with self.assertRaisesRegex(DiscoveryError, "location lookup ledger is unavailable"):
                cache.locations("JP", "Tokyo")
            provider.assert_not_called()
