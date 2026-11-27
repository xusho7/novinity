import unittest
from uuid import UUID
from unittest.mock import patch

import pymupdf
from fastapi.testclient import TestClient

from backend.api.app import app
from backend.auth.supabase import require_application_user
from backend.resume.resume_approval import ApprovalStore
from backend.resume.resume_privacy import ResumePrivacyReview


class ResumeWorkflowTests(unittest.TestCase):
    text = "Name: Avery Example\n202-555-0142\nEmail: avery@example.com\nBuilt a sample tracker."

    def setUp(self):
        self.enterContext(patch.dict(app.dependency_overrides, {require_application_user: lambda: UUID(int=1)}))
        self.now = 100
        self.store = ApprovalStore(clock=lambda: self.now)
        self.enterContext(patch("backend.api.resume_workflow.approvals", self.store))
        self.client = self.enterContext(TestClient(app))

    def call(self, action, payload, method="POST"):
        return self.client.request(method, f"/resume/workflow/{action}", json=payload)

    def start(self, text=None):
        response = self.call("start", {"extracted_text": text or self.text})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response.json()

    def base(self, review, version=0):
        return {"session_id": review["session_id"], "version": version}

    def prepare(self, base, text, review_token=None):
        response = self.call("preview", {**base, "working_text": text, "review_token": review_token})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("outgoing_text", response.json(), response.text)
        return {**base, "outgoing_text": response.json()["outgoing_text"]}

    def approve(self, prepared):
        response = self.call("approve", prepared)
        self.assertEqual(response.status_code, 200, response.text)
        return {**prepared, "approval_token": response.json()["approval_token"]}

    def test_upload_then_start_sets_initial_threshold_and_preserves_original(self):
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((72, 72), self.text)
            data = pdf.tobytes()
        upload = self.client.post("/resume/extract", files={"file": ("fictional.pdf", data, "application/pdf")})
        self.assertEqual(upload.status_code, 200)
        review = self.start(upload.json()["extracted_text"])
        self.assertEqual(review["original_text"], upload.json()["extracted_text"])
        self.assertIn("[EMAIL_ADDRESS]", review["redacted_text"])
        self.assertIn("[PHONE_NUMBER]", review["redacted_text"])
        phone = next(item for item in review["detected_items"] if item["category"] == "PHONE_NUMBER")
        self.assertEqual(phone["status"], "automatic_redaction")
        self.assertEqual(phone["confidence"], 0.4)

        threshold_text = "Office renovation at 34 Sample Road"
        review = self.start(threshold_text)
        self.assertIn("[ADDRESS]", review["redacted_text"])

    def test_skill_and_learning_context_survive_initial_and_outgoing_privacy_checks(self):
        skills = "Database skills\nPostgreSQL\nPython\nAWS"
        learning = (
            "Interests\n\nInterested in learning PostgreSQL, cloud platforms, and web\n"
            "development. No professional\nPostgreSQL or cloud deployment experience claimed."
        )
        contacts = "Location: Tokyo, Japan\nAddress: 42 PostgreSQL Street"
        original = f"{contacts}\n\n{skills}\n\n{learning}"
        review = self.start(original)
        self.assertEqual(review["original_text"], original)
        self.assertEqual(
            [(original[item["start"]:item["end"]], item["category"]) for item in review["detected_items"]],
            [("Tokyo", "ADDRESS"), ("Japan", "ADDRESS"), ("42 PostgreSQL Street", "ADDRESS")],
        )
        expected = f"Location: [ADDRESS], [ADDRESS]\nAddress: [ADDRESS]\n\n{skills}\n\n{learning}"
        self.assertEqual(review["redacted_text"], expected)

        # Restore the street address to exercise the final scan while retaining location redactions.
        working = review["redacted_text"].replace("Address: [ADDRESS]", "Address: 42 PostgreSQL Street")
        outgoing = self.prepare(self.base(review), working)
        self.assertEqual(outgoing["outgoing_text"], expected)
        self.assertEqual(self.call("submit", self.approve(outgoing)).status_code, 200)

    def test_preview_protects_restored_and_new_identifiers_and_preserves_edits(self):
        review = self.start()
        draft = self.text + "\nAdded a manual edit. Alternate email: another@example.com"
        base = self.base(review)
        recheck = self.call("preview", {**base, "working_text": draft}).json()
        self.assertTrue(recheck["review_required"])
        self.assertEqual([
            draft[item["start"]:item["end"]] for item in recheck["detected_items"]
        ], ["another@example.com"])
        outgoing = self.prepare(base, draft, recheck["review_token"])["outgoing_text"]
        for value in ("Avery Example", "202-555-0142", "avery@example.com", "another@example.com"):
            self.assertNotIn(value, outgoing)
        self.assertIn("Added a manual edit.", outgoing)
        self.assertIn("[PHONE_NUMBER]", outgoing)

    def test_edited_resume_requires_review_and_fresh_approval_for_exact_preview(self):
        qualifications = "Cloud Lab: Configured a Linux virtual machine.\nSkills: Python, Git, Linux"
        review = self.start(qualifications)
        ready = self.prepare(self.base(review), qualifications)
        old_approval = self.approve(ready)
        base = self.base(review, 1)
        self.assertEqual(self.call("version", base, "PUT").status_code, 204)
        draft = (
            f"{qualifications}\nName: Alex Morgan\nEmail: alex.morgan@example.com\nPhone: 090-1234-5678\n"
            "Address: 42 Sample Road\nLinkedIn: https://www.linkedin.com/in/alex-morgan\n"
            "Location: TOKYO\nCompany: Canyon Works"
        )
        payload = {**base, "working_text": draft}
        response = self.call("preview", payload)
        self.assertEqual(response.status_code, 200, response.text)
        recheck = response.json()
        self.assertTrue(recheck["review_required"])
        self.assertNotIn("outgoing_text", recheck)
        self.assertEqual(recheck["working_text"], draft)
        self.assertEqual({draft[item["start"]:item["end"]]: item["status"] for item in recheck["detected_items"]}, {
            "Alex Morgan": "automatic_redaction", "alex.morgan@example.com": "automatic_redaction",
            "090-1234-5678": "automatic_redaction", "42 Sample Road": "automatic_redaction",
            "https://www.linkedin.com/in/alex-morgan": "automatic_redaction",
            "TOKYO": "review_required", "Canyon Works": "review_required",
        })
        self.assertEqual(self.call("submit", old_approval).status_code, 409)
        self.assertEqual(self.call("approve", {**base, "outgoing_text": draft}).status_code, 409)
        self.assertEqual(self.call("preview", {**payload, "review_token": "fake"}).status_code, 409)
        # Repeating the request without acknowledging the findings cannot unlock approval.
        pending = self.call("preview", payload).json()
        self.assertTrue(pending["review_required"])
        latest = self.prepare(base, draft, pending["review_token"])
        outgoing = latest["outgoing_text"]
        self.assertIn(qualifications, outgoing)
        self.assertIn("Location: TOKYO", outgoing)
        self.assertIn("Company: Canyon Works", outgoing)
        self.assertNotIn("alex.morgan@example.com", outgoing)
        self.assertNotIn("090-1234-5678", outgoing)
        self.assertEqual(self.call("submit", {
            **latest, "approval_token": old_approval["approval_token"],
        }).status_code, 403)
        self.assertEqual(self.call("submit", self.approve(latest)).json(), {"status": "verified"})

    def test_tokyo_in_project_title_is_preserved(self):
        text = "Projects: TOKYO Dashboard\nSkills: Python, Git, Linux"
        review = self.start("Built a sample tracker.")
        self.assertEqual(self.prepare(self.base(review, 1), text)["outgoing_text"], text)

    def test_added_grouped_phone_requires_recheck_then_fresh_approval(self):
        text = "Built a sample tracker."
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((72, 72), text + "\nTelephone: 050 1234 5678")
            upload = self.client.post("/resume/extract", files={
                "file": ("fictional.pdf", pdf.tobytes(), "application/pdf"),
            })
        self.assertEqual(upload.status_code, 200, upload.text)
        review = self.start(upload.json()["extracted_text"])
        self.assertIn("Telephone: [PHONE_NUMBER]", review["redacted_text"])
        approved = self.approve(self.prepare(self.base(review), review["redacted_text"]))
        base = self.base(review, 1)
        self.assertEqual(self.call("version", base, "PUT").status_code, 204)
        edited = review["redacted_text"] + "\nPhone: 408-1234-4320\nProject ID: 415-555-2671"
        response = self.call("preview", {**base, "working_text": edited})
        self.assertEqual(response.status_code, 200, response.text)
        recheck = response.json()
        self.assertTrue(recheck["review_required"])
        self.assertEqual([
            (edited[item["start"]:item["end"]], item["status"])
            for item in recheck["detected_items"] if item["category"] == "PHONE_NUMBER"
        ], [("408-1234-4320", "automatic_redaction")])
        self.assertEqual(self.call("submit", approved).status_code, 409)
        final = self.prepare(self.base(review, 2), edited.replace("408-1234-4320", "[PHONE_NUMBER]"),
                             recheck["review_token"])
        self.assertIn("Project ID: 415-555-2671", final["outgoing_text"])
        self.assertNotIn("408-1234-4320", final["outgoing_text"])
        self.assertEqual(self.call("submit", self.approve(final)).status_code, 200)

    def test_review_token_cannot_acknowledge_information_added_after_a_recheck(self):
        review = self.start("Built a sample tracker.")
        first_text = "Built a sample tracker.\nEmail: new@example.com"
        first = self.call("preview", {**self.base(review, 1), "working_text": first_text}).json()
        base = self.base(review, 2)
        edited = first_text.replace("new@example.com", "[EMAIL_ADDRESS]") + "\nPhone: 090-1234-5678"
        retry = self.call("preview", {
            **base, "working_text": edited, "review_token": first["review_token"],
        })
        self.assertEqual(retry.status_code, 200, retry.text)
        self.assertEqual([
            edited[item["start"]:item["end"]] for item in retry.json()["detected_items"]
        ], ["090-1234-5678"])
        self.assertEqual(self.call("approve", {**base, "outgoing_text": edited}).status_code, 409)
        final = self.prepare(
            self.base(review, 3), edited.replace("090-1234-5678", "[PHONE_NUMBER]"),
            retry.json()["review_token"],
        )
        self.assertIn("[PHONE_NUMBER]", final["outgoing_text"])
        self.assertEqual(self.call("submit", self.approve(final)).status_code, 200)

    def test_preview_keeps_ambiguous_project_url_visible_by_default(self):
        draft = "Public project: https://github.com/fictional-org/example-project"
        review = self.start(draft)
        self.assertEqual(review["redacted_text"], draft)
        self.assertEqual(self.prepare(self.base(review), draft)["outgoing_text"], draft)

    def test_preview_lists_actual_replacements_separately_from_visible_details(self):
        text = "Name: Avery Example\nEmail: avery@example.com\nPhone: 090-1234-5678\nCompany: Canyon Works"
        review = self.start(text)
        working = review["redacted_text"].replace("[EMAIL_ADDRESS]", "avery@example.com").replace(
            "[PHONE_NUMBER]", "090-1234-5678"
        )
        response = self.call("preview", {**self.base(review), "working_text": working})
        self.assertEqual(response.status_code, 200, response.text)
        preview = response.json()
        self.assertEqual(preview["redactions"], [
            {"category": "EMAIL_ADDRESS", "original_value": "avery@example.com", "replacement_text": "[EMAIL_ADDRESS]"},
            {"category": "PHONE_NUMBER", "original_value": "090-1234-5678", "replacement_text": "[PHONE_NUMBER]"},
        ])
        self.assertEqual(preview["replaced_count"], len(preview["redactions"]))
        self.assertEqual(preview["retained_placeholder_starts"], [working.index("[PERSON]")])
        expected = working
        for redaction in preview["redactions"]:
            expected = expected.replace(redaction["original_value"], redaction["replacement_text"])
        self.assertEqual(preview["outgoing_text"], expected)
        self.assertIn("Canyon Works", preview["outgoing_text"])
        self.assertNotIn("Avery Example", str(preview["redactions"]))
        self.assertEqual(response.headers["cache-control"], "no-store")

    def test_manual_checks_stay_visible_without_weakening_outgoing_protection(self):
        text = (
            "Education: Northstar University\nCompany: Canyon Works\n"
            "GitHub username: acme-dev\nSocial: @avery_demo\n"
            "LinkedIn: https://www.linkedin.com/in/avery-example\nPhone: 090-1234-5678"
        )
        review = self.start(text)
        expected = {
            "Northstar University": "SCHOOL", "Canyon Works": "ORGANIZATION",
            "acme-dev": "USERNAME", "@avery_demo": "USERNAME",
            "https://www.linkedin.com/in/avery-example": "URL",
        }
        actual = {
            text[item["start"]:item["end"]]: item["category"]
            for item in review["detected_items"] if item["status"] == "review_required"
        }
        self.assertEqual(actual, expected)
        self.assertEqual(review["redacted_text"], text.replace("090-1234-5678", "[PHONE_NUMBER]"))
        outgoing = self.prepare(self.base(review), text)["outgoing_text"]
        self.assertEqual(outgoing, review["redacted_text"].replace("https://www.linkedin.com/in/avery-example", "[URL]"))

    def test_preview_protects_known_identifier_even_if_rescan_misses_it(self):
        review = self.start()
        draft = "Avery Example presented the Exampleton project."
        missed = ResumePrivacyReview(original_text=draft, redacted_text=draft, detected_items=[])
        with patch("backend.api.resume_workflow.analyze", return_value=missed):
            outgoing = self.prepare(self.base(review), draft)["outgoing_text"]
        self.assertEqual(outgoing, "[PERSON] presented the Exampleton project.")

    def test_requires_server_token_and_exact_prepared_and_approved_text(self):
        review = self.start()
        prepared = self.prepare(self.base(review), review["redacted_text"])
        modified = {**prepared, "outgoing_text": prepared["outgoing_text"] + " "}
        self.assertEqual(self.call("submit", {**prepared, "approved": True}).status_code, 422)
        self.assertEqual(self.call("submit", {**prepared, "approval_token": "not-issued"}).status_code, 403)
        self.assertEqual(self.call("approve", modified).status_code, 409)
        approved = self.approve(prepared)
        changed_submission = {**approved, "outgoing_text": modified["outgoing_text"]}
        self.assertEqual(self.call("submit", changed_submission).status_code, 409)
        self.assertEqual(self.call("submit", approved).json(), {"status": "verified"})
        self.assertEqual(self.call("submit", approved).status_code, 403)

    def test_approval_and_submission_verification_are_local(self):
        review = self.start()
        prepared = self.prepare(self.base(review), review["redacted_text"])
        with patch("requests.sessions.Session.request", side_effect=AssertionError("Unexpected external request")):
            approved = self.approve(prepared)
            self.assertEqual(self.call("submit", approved).json(), {"status": "verified"})

    def test_edit_or_decision_version_invalidates_previous_approval(self):
        review = self.start()
        base = self.base(review)
        prepared = self.prepare(base, review["redacted_text"])
        approved = self.approve(prepared)
        next_base = self.base(review, version=1)
        self.assertEqual(self.call("version", next_base, "PUT").status_code, 204)
        self.assertEqual(self.call("submit", approved).status_code, 409)
        self.assertEqual(self.call("approve", prepared).status_code, 409)
        updated = self.prepare(next_base, review["redacted_text"] + "\nManual edit.")
        self.assertIn("Manual edit.", updated["outgoing_text"])
        self.assertEqual(self.call("submit", {
            **updated, "approval_token": approved["approval_token"],
        }).status_code, 403)
        self.assertEqual(self.call("version", next_base, "PUT").status_code, 204)
        self.assertEqual(self.call("submit", self.approve(updated)).status_code, 200)

    def test_approval_expires_and_abandoned_sessions_are_pruned(self):
        review = self.start()
        prepared = self.prepare(self.base(review), review["redacted_text"])
        approved = self.approve(prepared)
        self.now += 301
        self.assertEqual(self.call("submit", approved).status_code, 403)
        self.now += 1500
        self.store.cleanup()
        self.assertNotIn(review["session_id"], self.store.sessions)
        self.assertEqual(self.call("approve", prepared).status_code, 410)

    def test_restoring_a_redaction_invalidates_approval_even_if_preview_matches(self):
        review = self.start()
        prepared = self.prepare(self.base(review), review["redacted_text"])
        approved = self.approve(prepared)
        restored = review["redacted_text"].replace("[EMAIL_ADDRESS]", "avery@example.com")
        next_base = self.base(review, version=1)
        self.assertEqual(self.call("version", next_base, "PUT").status_code, 204)
        updated = self.prepare(next_base, restored)
        self.assertEqual(updated["outgoing_text"], prepared["outgoing_text"])
        self.assertEqual(self.call("submit", approved).status_code, 409)
        self.assertEqual(self.call("submit", {
            **updated, "approval_token": approved["approval_token"],
        }).status_code, 403)

    def test_manual_edit_then_undo_still_requires_fresh_approval(self):
        review = self.start()
        prepared = self.prepare(self.base(review), review["redacted_text"])
        approved = self.approve(prepared)
        for version in (1, 2):
            self.assertEqual(self.call("version", self.base(review, version), "PUT").status_code, 204)
        undone = self.prepare(self.base(review, 2), review["redacted_text"])
        self.assertEqual(undone["outgoing_text"], approved["outgoing_text"])
        self.assertEqual(self.call("submit", {
            **undone, "approval_token": approved["approval_token"],
        }).status_code, 403)

    def test_close_removes_session_and_previous_approval(self):
        review = self.start()
        approved = self.approve(self.prepare(self.base(review), review["redacted_text"]))
        self.assertEqual(self.call("close", {"session_id": review["session_id"]}).status_code, 204)
        self.assertEqual(self.call("submit", approved).status_code, 410)
