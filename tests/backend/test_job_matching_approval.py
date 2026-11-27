from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch
from uuid import UUID

import pymupdf
from fastapi.testclient import TestClient

from backend.api.app import app
from backend.auth.supabase import require_application_user
from backend.resume.resume_approval import ApprovalStore

USER_A = UUID(int=1)
USER_B = UUID(int=2)
JOB = {
    "company": "Fictional Community Center",
    "position": "Program Assistant",
    "description": "Required: Prepare event schedules.\nPreferred: Prepare meeting notes.",
}


class JobMatchingApprovalTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.enterContext(patch.dict("os.environ", {
            "NVIDIA_API_KEY": "fictional-nvidia", "GROQ_API_KEY": "fictional-groq",
        }))
        self.enterContext(patch("backend.api.resume_workflow.approvals", ApprovalStore(clock=lambda: self.now)))
        self.enterContext(patch.dict(app.dependency_overrides, {require_application_user: lambda: USER_A}))
        self.provider = self.enterContext(patch(
            "requests.sessions.Session.send", side_effect=AssertionError("External HTTP is blocked"),
        ))
        self.client = self.enterContext(TestClient(app))
        workflow = "/resume/workflow"
        text = "Name: Avery Example\nEmail: avery@example.com\nPrepared weekly event schedules."
        started = self.client.post(f"{workflow}/start", json={"extracted_text": text})
        self.assertEqual(started.status_code, 200)
        review = started.json()
        base = {"session_id": review["session_id"], "version": review["version"]}
        preview = self.client.post(f"{workflow}/preview", json={**base, "working_text": review["redacted_text"]})
        self.assertEqual(preview.status_code, 200)
        self.inputs = {**base, "outgoing_text": preview.json()["outgoing_text"], "job": JOB}
        self.assertNotIn("avery@example.com", self.inputs["outgoing_text"])
        self.addCleanup(self.provider.assert_not_called)

    def call(self, action, body):
        return self.client.post(f"/resume/workflow/matching/{action}", json=body)

    def approve(self, inputs=None):
        body = self.inputs if inputs is None else inputs
        response = self.call("approve", body)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return {**body, "approval_token": response.json()["approval_token"]}

    def test_pasted_job_and_pdf_text_can_be_reviewed_without_ai(self):
        self.assertEqual(self.call("submit", self.approve()).json(), {"status": "verified"})
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((72, 72), JOB["description"])
            data = pdf.tobytes()
        extracted = self.client.post("/resume/extract", files={"file": ("job.pdf", data, "application/pdf")})
        self.assertEqual(extracted.status_code, 200)
        self.assertEqual(extracted.json()["extracted_text"], JOB["description"])
        corrected = extracted.json()["extracted_text"] + "\nRequired: Update an event tracker."
        approved = self.approve({**self.inputs, "job": {**JOB, "description": corrected}})
        self.assertEqual(self.call("submit", approved).status_code, 200)

    def test_unreadable_job_pdf_is_rejected(self):
        response = self.client.post("/resume/extract", files={
            "file": ("job.pdf", b"%PDF-1.7\nnot a readable pdf", "application/pdf"),
        })
        self.assertEqual(response.status_code, 422)

    def test_approval_requires_authentication_and_prepared_resume(self):
        response = self.call("approve", {**self.inputs, "outgoing_text": "Different resume."})
        self.assertEqual(response.status_code, 409)
        approved = self.approve()
        with patch.dict(app.dependency_overrides, clear=True):
            self.assertEqual(self.call("approve", self.inputs).status_code, 401)
            self.assertEqual(self.call("submit", approved).status_code, 401)
        with patch.dict(app.dependency_overrides, {require_application_user: lambda: USER_B}):
            self.assertEqual(self.call("submit", approved).status_code, 403)
        self.assertEqual(self.call("submit", approved).status_code, 200)

    def test_every_approved_field_is_bound_to_its_exact_text(self):
        approved = self.approve()
        for field in JOB:
            with self.subTest(field=field):
                changed = {**approved, "job": {**JOB, field: JOB[field] + " "}}
                self.assertEqual(self.call("submit", changed).status_code, 409)
        self.assertEqual(self.call("submit", {**approved, "outgoing_text": "New resume."}).status_code, 409)
        base = {key: approved[key] for key in ("session_id", "version")}
        invalidated = self.client.put("/resume/workflow/version", json={**base, "version": 1})
        self.assertEqual(invalidated.status_code, 204)
        self.assertEqual(self.call("submit", approved).status_code, 409)

    def test_approval_expiry_and_atomic_replay_rejection(self):
        expired = self.approve()
        self.now += 300
        self.assertEqual(self.call("submit", expired).status_code, 403)
        approved = self.approve()
        with ThreadPoolExecutor(max_workers=2) as threads:
            results = list(threads.map(lambda _: self.call("submit", approved).status_code, range(2)))
        self.assertEqual(sorted(results), [200, 403])

    def test_cross_feature_tokens_cannot_be_used(self):
        approved = self.approve()
        resume_only = {key: value for key, value in self.inputs.items() if key != "job"}
        legacy = self.client.post("/resume/workflow/approve", json=resume_only).json()
        self.assertEqual(self.call("submit", self.inputs).status_code, 422)
        self.assertEqual(self.call("submit", {
            **self.inputs, "approval_token": legacy["approval_token"],
        }).status_code, 403)
        self.assertEqual(self.client.post("/resume/workflow/submit", json={
            **resume_only, "approval_token": approved["approval_token"],
        }).status_code, 403)
        for action, payload in (
            ("analyze", {**resume_only, "approval_token": approved["approval_token"]}),
            ("compare", approved),
        ):
            with self.subTest(action=action):
                self.assertEqual(self.client.post(f"/resume/workflow/{action}", json=payload).status_code, 403)
        self.assertEqual(self.call("submit", approved).status_code, 200)

    def test_private_job_input_returns_safe_guidance_without_a_token(self):
        private = "Hiring contact: person@example.com"
        response = self.call("approve", {**self.inputs, "job": {**JOB, "description": private}})
        self.assertEqual(response.status_code, 422)
        self.assertIn("Possible personal contact details in the job description field", response.json()["detail"])
        self.assertNotIn(private, response.text)
        self.assertEqual(self.call("submit", {**self.inputs, "approval_token": "unissued"}).status_code, 403)
        invalid = self.call("approve", {**self.inputs, "unexpected": private})
        self.assertEqual(invalid.status_code, 422)
        self.assertNotIn(private, invalid.text)
