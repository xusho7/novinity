"""Verify environment compatibility without reading local credentials or ledgers."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from backend.api.job_discovery_workflow import enable_discovery
from backend.api.resume_workflow import check_recommendations_enabled
from backend.config import setting
from backend.jobs.job_discovery import DiscoveryError, PublicPostingCache


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.env = self.enterContext(patch.dict(os.environ, clear=True))

    def test_container_defaults_do_not_mask_explicit_legacy_values(self):
        self.env["NOVINITY_CONTAINER"] = "true"
        self.assertEqual(setting("GLINER_HF_HOME"), "/opt/gliner-cache")
        self.env["CAREERFORGE_GLINER_HF_HOME"] = "/fixture/cache"
        self.assertEqual(setting("GLINER_HF_HOME"), "/fixture/cache")
        self.env["NOVINITY_GLINER_HF_HOME"] = ""
        self.assertEqual(setting("GLINER_HF_HOME"), "")

        for check in (enable_discovery, check_recommendations_enabled):
            with self.assertRaises(HTTPException) as failure:
                check()
            self.assertEqual(failure.exception.status_code, 503)
        self.env.update(CAREERFORGE_JOB_DISCOVERY_LIVE="true", CAREERFORGE_JOB_RECOMMENDATIONS_LIVE="true")
        enable_discovery()
        check_recommendations_enabled()

    def test_new_paid_feature_values_override_legacy_including_false_and_empty(self):
        for feature, check in (("DISCOVERY", enable_discovery), ("RECOMMENDATIONS", check_recommendations_enabled)):
            with self.subTest(feature=feature), patch.dict(self.env):
                name = f"NOVINITY_JOB_{feature}_LIVE"
                legacy = f"CAREERFORGE_JOB_{feature}_LIVE"
                self.env[name] = "true"
                check()
                self.env[legacy] = "true"
                for value in ("false", ""):
                    self.env[name] = value
                    with self.assertRaises(HTTPException) as failure:
                        check()
                    self.assertEqual(failure.exception.status_code, 503)

    def test_renaming_ledger_setting_keeps_existing_reservations(self):
        with TemporaryDirectory() as temporary:
            path = str(Path(temporary) / "test-ledger.sqlite3")
            self.env["CAREERFORGE_DISCOVERY_CREDIT_LEDGER"] = path
            old = PublicPostingCache().credit_ledger
            old.initialize("fixture", 3, old.clock() + 3600)
            self.env["NOVINITY_DISCOVERY_CREDIT_LEDGER"] = path
            self.env["CAREERFORGE_DISCOVERY_CREDIT_LEDGER"] = "/unused-legacy.sqlite3"
            new = PublicPostingCache().credit_ledger
            self.assertEqual(old.path, new.path)
            self.assertEqual(new.active_credits(), 3)
            self.assertFalse(new.reserve(3, 5))
            self.env["NOVINITY_DISCOVERY_CREDIT_LEDGER"] = ""
            with self.assertRaisesRegex(DiscoveryError, "must not be empty"):
                PublicPostingCache()
