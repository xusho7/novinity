import json
import unittest
from unittest.mock import patch
from uuid import UUID

from fastapi.testclient import TestClient

from backend.api.app import app
from backend.auth.supabase import require_application_user
from backend.resume.gliner_privacy import detect


class GLiNERPrivacyTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(app.dependency_overrides, {
            require_application_user: lambda: UUID(int=1),
        }))
        self.client = self.enterContext(TestClient(app))

    def test_opt_in_returns_findings_and_keeps_uncertainty_in_the_working_copy(self):
        text = ("Ruby Johnson worked on the project.\nGo Ito led the sprint.\n"
                "Email: docker@example.test\nPhone: +1 202-555-0142\nAddress: 42 Ruby Lane\n"
                "Maintained a Helm pipeline.")
        def finding(value, confidence, label):
            start = text.index(value)
            return (start, start + len(value), confidence, label)

        findings = [finding("Ruby Johnson", .94, "person"), finding("Go Ito", .37, "person"),
                    finding("Helm", .95, "person"), finding("docker", .98, "person"),
                    finding("42 Ruby Lane", .35, "street address")]
        with patch("backend.resume.gliner_privacy.detect", return_value=findings), patch(
            "backend.resume.resume_privacy.technical_terms", return_value={"helm": (("pipeline",), False)},
        ) as catalog:
            response = self.client.post("/resume/review", json={"extracted_text": text, "detector": "gliner"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        catalog.assert_called_once()
        result = response.json()
        by_span = {item["original_span"]: item for item in result["detected_items"]}
        self.assertEqual(by_span["Go Ito"], {
            "category": "PERSON", "confidence": .37, "start": text.index("Go Ito"),
            "end": text.index("Go Ito") + len("Go Ito"), "replacement_text": "Jordan Sampleton",
            "status": "review_required", "original_span": "Go Ito", "suggested_action": "review",
        })
        self.assertEqual(by_span["Ruby Johnson"]["suggested_action"], "replace")
        self.assertNotIn("Helm", by_span)
        self.assertNotIn("docker", by_span)
        self.assertEqual(by_span["42 Ruby Lane"]["suggested_action"], "replace")
        for value in ("Jordan Sampleton worked", "Go Ito", "candidate@example.com", "000-555-0140",
                      "100 Example Lane", "Helm pipeline"):
            self.assertIn(value, result["redacted_text"])

    def test_technical_and_generic_words_can_still_identify_a_real_entity(self):
        text = "Employer: GitHub\nSchool: North University\nMy name is Ruby Johnson"
        start = text.index("GitHub")
        with patch("backend.resume.gliner_privacy.detect", return_value=[(start, start + 6, .95, "organization")]), patch(
            "backend.resume.resume_privacy.technical_terms", return_value={"github": (("pipeline",), False)},
        ):
            result = self.client.post("/resume/review", json={"extracted_text": text, "detector": "gliner"}).json()
        findings = {item["original_span"]: item["suggested_action"] for item in result["detected_items"]}
        self.assertEqual(findings, {"GitHub": "review", "North University": "review", "Ruby Johnson": "replace"})

    def test_default_never_loads_gliner_and_explicit_failure_is_generic(self):
        text = "Email: resume@example.com"
        with patch("backend.resume.gliner_privacy.detect", side_effect=RuntimeError("private details")) as detector:
            default = self.client.post("/resume/review", json={"extracted_text": text})
            self.assertEqual(default.status_code, 200)
            self.assertIn("[EMAIL_ADDRESS]", default.json()["redacted_text"])
            detector.assert_not_called()
            opted_in = self.client.post("/resume/review", json={"extracted_text": text, "detector": "gliner"})
            self.assertEqual(opted_in.status_code, 503)
            self.assertNotIn("private details", opted_in.text)

    def test_worker_uses_stdin_and_offline_environment_and_rejects_invalid_offsets(self):
        text = "Go Ito\r\n"
        with patch.dict("os.environ", {"CAREERFORGE_GLINER_HF_HOME": "/tmp", "NVIDIA_API_KEY": "secret"}), patch(
            "backend.resume.gliner_privacy.subprocess.run",
        ) as run:
            run.return_value.stdout = '[[0, 6, 0.31, "person"]]'
            self.assertEqual(detect(text), [[0, 6, .31, "person"]])
            self.assertNotIn(text, run.call_args.args[0])
            self.assertEqual(json.loads(run.call_args.kwargs["input"]), text)
            self.assertEqual(run.call_args.kwargs["env"]["HF_HUB_OFFLINE"], "1")
            self.assertNotIn("NVIDIA_API_KEY", run.call_args.kwargs["env"])
            run.return_value.stdout = '[[0, 9, 0.31, "person"]]'
            with self.assertRaises(RuntimeError):
                detect(text)
