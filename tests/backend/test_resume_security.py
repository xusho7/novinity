"""Offline checks for ownership, request limits, and private résumé errors."""

import unittest
from unittest.mock import patch
from uuid import UUID

import pymupdf
from fastapi.testclient import TestClient

from backend.api.app import app
from backend.auth.supabase import require_application_user
from backend.api.resume import MAX_PDF_PAGES
from backend.resume.resume_approval import ApprovalStore
from backend.resume.resume_security import MAX_MULTIPART_BYTES, ResumeRequestLimits

WORKFLOW = "/resume/workflow"
USER_A, USER_B = UUID(int=1), UUID(int=2)
TEXT = "Built a fictional activity tracker."
MARKER = "FICTIONAL_PRIVATE_AUDIT_MARKER"


class ResumeSecurityTests(unittest.TestCase):
    def setUp(self):
        self.store = ApprovalStore()
        self.enterContext(patch("backend.api.resume_workflow.approvals", self.store))
        self.client = self.enterContext(TestClient(app))

    def post(self, action, body):
        return self.client.post(f"{WORKFLOW}/{action}", json=body)

    def sign_in(self, user):
        return patch.dict(app.dependency_overrides, {require_application_user: lambda: user})

    def test_anonymous_requests_cannot_parse_upload_or_use_review_sessions(self):
        with patch("starlette.requests.Request.form") as parse:
            response = self.client.post("/resume/extract", files={"file": ("fictional.pdf", b"fictional")})
            self.assertEqual(response.status_code, 401)
            parse.assert_not_called()
        self.assertEqual(self.client.post("/resume/review", json={"extracted_text": TEXT}).status_code, 401)
        base = {"session_id": "fictional-session", "version": 0}
        for action, body in (
            ("start", {"extracted_text": TEXT}),
            ("preview", {**base, "working_text": TEXT}),
            ("approve", {**base, "outgoing_text": TEXT}),
            ("submit", {**base, "outgoing_text": TEXT, "approval_token": "fictional-token"}),
            ("close", {"session_id": base["session_id"]}),
        ):
            with self.subTest(action=action):
                self.assertEqual(self.post(action, body).status_code, 401)
        self.assertEqual(self.client.put(f"{WORKFLOW}/version", json=base).status_code, 401)
        self.assertEqual(self.store.sessions, {})

    def test_owner_only_preview_invalidation_approval_close_and_consumption(self):
        with self.sign_in(USER_A):
            started = self.post("start", {"extracted_text": TEXT}).json()
            base = {"session_id": started["session_id"], "version": 0}
            self.assertEqual(self.post("preview", {**base, "working_text": TEXT}).status_code, 200)
            approved_input = {**base, "outgoing_text": TEXT}
            token = self.post("approve", approved_input).json()["approval_token"]
        submission = {**approved_input, "approval_token": token}
        with self.sign_in(USER_B):
            self.assertEqual(self.post("preview", {**base, "working_text": TEXT}).status_code, 403)
            self.assertEqual(self.client.put(f"{WORKFLOW}/version", json={**base, "version": 1}).status_code, 403)
            self.assertEqual(self.post("approve", approved_input).status_code, 403)
            self.assertEqual(self.post("submit", submission).status_code, 403)
            self.assertEqual(self.post("close", {"session_id": base["session_id"]}).status_code, 204)
        with self.sign_in(USER_A):
            self.assertEqual(self.post("submit", submission).status_code, 200)
            self.assertEqual(self.post("submit", submission).status_code, 403)

    def test_one_user_cannot_exhaust_the_review_pool(self):
        with self.sign_in(USER_A):
            for _ in range(16):
                self.assertEqual(self.post("start", {"extracted_text": TEXT}).status_code, 200)
            self.assertEqual(self.post("start", {"extracted_text": TEXT}).status_code, 429)
        with self.sign_in(USER_B):
            self.assertEqual(self.post("start", {"extracted_text": TEXT}).status_code, 200)
        with self.sign_in(USER_A):
            self.post("close", {"session_id": next(iter(self.store.sessions))})
            self.assertEqual(self.post("start", {"extracted_text": TEXT}).status_code, 200)

    def test_request_rate_limit_is_per_user_and_recovers(self):
        now = 100
        app.state.resume_request_limits = ResumeRequestLimits(clock=lambda: now, per_minute=1)
        with self.sign_in(USER_A):
            self.assertEqual(self.post("start", {"extracted_text": TEXT}).status_code, 200)
            rejected = self.client.post("/resume/review", json={"extracted_text": TEXT})
            self.assertEqual(rejected.status_code, 429)
            self.assertEqual(rejected.headers["retry-after"], "60")
        with self.sign_in(USER_B):
            self.assertEqual(self.client.post("/resume/review", json={"extracted_text": TEXT}).status_code, 200)
        now += 60
        with self.sign_in(USER_A):
            self.assertEqual(self.client.post("/resume/review", json={"extracted_text": TEXT}).status_code, 200)

    def test_invalid_payloads_never_echo_rejected_input(self):
        with self.sign_in(USER_A):
            for route, payload in (
                ("/resume/review", {"extracted_text": {"marker": MARKER}}),
                (f"{WORKFLOW}/start", {"extracted_text": {"marker": MARKER}}),
                (f"{WORKFLOW}/preview", {"session_id": "fictional", "version": 0, "working_text": [MARKER]}),
            ):
                response = self.client.post(route, json=payload)
                self.assertEqual(response.status_code, 422)
                self.assertNotIn(MARKER, response.text)
                self.assertEqual(response.headers["cache-control"], "no-store")

    def test_streaming_upload_and_pdf_page_limits(self):
        with self.sign_in(USER_A), patch("backend.api.resume.extract_pdf_text") as extract:
            def oversized_body():
                yield b'--audit\r\nContent-Disposition: form-data; name="file"; filename="fictional.pdf"\r\n\r\n'
                for _ in range(MAX_MULTIPART_BYTES // 65536 + 1):
                    yield b" " * 65536

            response = self.client.post("/resume/extract", content=oversized_body(),
                                        headers={"Content-Type": "multipart/form-data; boundary=audit"})
            self.assertEqual(response.status_code, 413)
            extract.assert_not_called()
        with self.sign_in(USER_A), pymupdf.open() as pdf:
            for _ in range(MAX_PDF_PAGES + 1):
                pdf.new_page()
            response = self.client.post("/resume/extract", files={
                "file": ("fictional.pdf", pdf.tobytes(), "application/pdf"),
            })
            self.assertEqual(response.status_code, 422)
            self.assertIn("25-page", response.json()["detail"])
