import json
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch
from uuid import UUID

import requests
from fastapi.testclient import TestClient

from backend.api.app import app
from backend.auth.supabase import require_application_user
from backend.ai.ai_service import GROQ_MODEL, GROQ_URL
from backend.jobs.job_comparison import ComparisonEvidence, assess_match
from backend.resume.resume_approval import ApprovalStore
from tests.backend.mock_job_comparison import (
    FICTIONAL_JOB, MOCK_COMPARISON, MOCK_COMPARISON_EVIDENCE, STRONG_COMPARISON_EVIDENCE, STRONG_JOB,
)
from tests.backend.mock_resume_analysis import EVIDENCE, FICTIONAL_RESUME
from tests.backend.test_resume_analysis import mock_provider_response


class JobComparisonTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(app.dependency_overrides, {
            require_application_user: lambda: UUID(int=1),
        }))
        self.now = 100
        self.enterContext(patch("backend.api.resume_workflow.approvals", ApprovalStore(clock=lambda: self.now)))
        self.enterContext(patch.dict("os.environ", {"GROQ_API_KEY": "fictional-key"}))
        self.provider = self.enterContext(patch(
            "backend.ai.ai_service.requests.post", return_value=mock_provider_response(json.dumps(MOCK_COMPARISON_EVIDENCE)),
        ))
        self.client = self.enterContext(TestClient(app))
        started = self.post("start", {"extracted_text": FICTIONAL_RESUME})
        self.assertEqual(started.status_code, 200)
        review = started.json()
        base = {"session_id": review["session_id"], "version": review["version"]}
        preview = self.post("preview", {**base, "working_text": review["redacted_text"]})
        self.assertEqual(preview.status_code, 200, preview.text)
        self.prepared = {**base, "outgoing_text": preview.json()["outgoing_text"]}

    def post(self, action, payload):
        return self.client.post(f"/resume/workflow/{action}", json=payload)

    def approved(self):
        response = self.post("approve", self.prepared)
        self.assertEqual(response.status_code, 200)
        return {**self.prepared, "approval_token": response.json()["approval_token"], "job": FICTIONAL_JOB}

    def test_signed_out_users_cannot_use_approved_requests(self):
        approved = self.approved()
        with patch.dict(app.dependency_overrides, clear=True):
            for headers in ({}, {"Authorization": "Bearer fictional-invalid-token"}):
                response = self.client.post("/resume/workflow/compare", json=approved, headers=headers)
                self.assertEqual(response.status_code, 401)
        self.provider.assert_not_called()
        self.assertEqual(self.client.post("/resume/workflow/compare", json=approved).status_code, 200)

    def test_compares_only_approved_resume_and_pasted_job_and_consumes_approval(self):
        request = self.approved()
        response = self.post("compare", request)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), MOCK_COMPARISON)
        self.assertEqual(response.headers["cache-control"], "no-store")
        provider_payload = self.provider.call_args.kwargs["json"]
        self.assertEqual(self.provider.call_args.args, (GROQ_URL,))
        self.assertEqual(provider_payload["model"], GROQ_MODEL)
        self.assertEqual(provider_payload["response_format"], {
            "type": "json_schema",
            "json_schema": {
                "name": "ComparisonEvidence", "strict": True, "schema": ComparisonEvidence.model_json_schema(),
            },
        })
        self.assertNotIn("reasoning_effort", provider_payload)
        body = provider_payload["messages"][-1]["content"]
        self.assertEqual(json.loads(body), {
            "sanitized_resume": request["outgoing_text"], "job": FICTIONAL_JOB,
        })
        self.assertNotIn("Avery Example", body)
        self.assertNotIn("avery@example.com", body)
        self.assertNotIn(request["approval_token"], body)
        self.assertEqual(self.post("compare", request).status_code, 403)
        self.provider.assert_called_once()

    def test_fenced_completion_and_read_timeout(self):
        self.provider.return_value = mock_provider_response(
            "```json\n" + json.dumps(MOCK_COMPARISON_EVIDENCE) + "\n```"
        )
        self.assertEqual(self.post("compare", self.approved()).json(), MOCK_COMPARISON)

        self.provider.side_effect = requests.ReadTimeout("private provider failure")
        request = self.approved()
        with self.assertLogs("ai_service", level="WARNING") as logs:
            response = self.post("compare", request)
        self.assertEqual(response.status_code, 504)
        self.assertIn("Approve the resume again", response.json()["detail"])
        self.assertNotIn("private provider failure", response.text)
        self.assertRegex(logs.records[0].getMessage(), r"^AI provider timeout type=ReadTimeout elapsed_seconds=\d+\.\d{3}$")
        self.assertEqual(self.post("compare", request).status_code, 403)

    def test_invalid_job_does_not_consume_approval(self):
        request = self.approved()
        response = self.post("compare", {**request, "job": {**FICTIONAL_JOB, "description": " "}})
        self.assertEqual(response.status_code, 422)
        self.provider.assert_not_called()
        self.assertEqual(self.post("compare", request).status_code, 200)

    def test_free_quota_error_does_not_retry_or_fall_back(self):
        self.provider.return_value = Mock(status_code=429, text="private provider payload")
        request = self.approved()
        response = self.post("compare", request)
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("private provider payload", response.text)
        self.assertEqual(self.post("compare", request).status_code, 403)
        self.provider.assert_called_once()
        self.assertEqual(self.provider.call_args.args, (GROQ_URL,))

    def test_job_contact_details_are_rejected_before_provider_or_approval_consumption(self):
        request = self.approved()
        for field, value in (
            ("company", "contact@example.com"),
            ("position", "Coordinator — contact@example.com"),
            ("description", FICTIONAL_JOB["description"] + "\nContact: contact@example.com"),
        ):
            with self.subTest(field=field):
                response = self.post("compare", {**request, "job": {**FICTIONAL_JOB, field: value}})
                self.assertEqual(response.status_code, 422)
                self.assertNotIn("contact@example.com", response.text)
        self.provider.assert_not_called()
        self.assertEqual(self.post("compare", request).status_code, 200)

    def test_missing_modified_expired_and_stale_approval_never_reach_provider(self):
        self.assertEqual(self.post("compare", {**self.prepared, "job": FICTIONAL_JOB}).status_code, 422)
        request = self.approved()
        self.assertEqual(self.post("compare", {**request, "outgoing_text": request["outgoing_text"] + " "}).status_code, 409)
        self.now += 300
        self.assertEqual(self.post("compare", request).status_code, 403)
        request = self.approved()
        self.assertEqual(self.client.put("/resume/workflow/version", json={
            "session_id": request["session_id"], "version": request["version"] + 1,
        }).status_code, 204)
        self.assertEqual(self.post("compare", request).status_code, 409)
        self.provider.assert_not_called()

    def test_fabricated_requirement_or_evidence_is_rejected(self):
        for field, value in (
            ("requirement", "Unlisted certification"),
            ("resume_evidence", ["Invented project experience"]),
        ):
            with self.subTest(field=field):
                invalid = deepcopy(MOCK_COMPARISON_EVIDENCE)
                invalid["job_requirements"][0][field] = value
                self.provider.return_value = mock_provider_response(json.dumps(invalid))
                request = self.approved()
                with self.assertLogs("ai_service", level="WARNING") as logs:
                    self.assertEqual(self.post("compare", request).status_code, 502)
                self.assertEqual(logs.output, [
                    "WARNING:ai_service:AI provider failure stage=evidence_validation upstream_status=200",
                ])
                self.assertEqual(self.post("compare", request).status_code, 403)

    def test_rejects_hiring_guarantees_and_match_percentages_in_generated_guidance(self):
        for suggestion in ("You are guaranteed to be hired.", "Your match score is 97%."):
            with self.subTest(suggestion=suggestion):
                invalid = deepcopy(MOCK_COMPARISON_EVIDENCE)
                invalid["demonstration_suggestions"][0]["suggestion"] = suggestion
                self.provider.return_value = mock_provider_response(json.dumps(invalid))
                self.assertEqual(self.post("compare", self.approved()).status_code, 502)

    def compare_evidence(self, evidence, job):
        self.provider.return_value = mock_provider_response(json.dumps(evidence))
        response = self.post("compare", {**self.approved(), "job": job})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_strong_match_recognizes_evidence_without_inventing_a_roadmap(self):
        result = self.compare_evidence(STRONG_COMPARISON_EVIDENCE, STRONG_JOB)
        self.assertEqual(result["assessment"]["category"], "strong_match")
        self.assertEqual(result["assessment"]["mandatory_evidence_score"], 100)
        self.assertEqual(result["strengths"], STRONG_COMPARISON_EVIDENCE["strengths"])
        self.assertEqual(result["learning_roadmap"], [])
        self.assertEqual(result["prioritized_skills"], [])
        self.assertEqual(result["demonstration_suggestions"][0]["context"], "interview")

    def test_missing_preferred_evidence_does_not_lower_strong_match(self):
        evidence = deepcopy(STRONG_COMPARISON_EVIDENCE)
        evidence["job_requirements"][1].update({
            "status": "not_evidenced", "resume_evidence": [],
            "evidence_gap": "The excerpt does not establish the preferred qualification.",
            "next_step": "clarify_resume",
        })
        result = self.compare_evidence(evidence, STRONG_JOB)
        self.assertEqual(result["assessment"]["category"], "strong_match")
        self.assertEqual(result["assessment"]["mandatory_evidence_score"], 100)
        self.assertEqual(result["job_requirements"][1]["status"], "not_evidenced")

    def test_weighted_score_boundaries(self):
        for statuses, score, category in (
            (["demonstrated"], 100, "strong_match"),
            (["demonstrated"] * 4 + ["not_evidenced"], 80, "good_match"),
            (["partially_demonstrated"], 50, "good_match"),
            (["demonstrated", "not_evidenced"], 50, "good_match"),
            (["partially_demonstrated", "not_evidenced"], 25, "developing_match"),
            (["not_evidenced"], 0, "developing_match"),
        ):
            with self.subTest(statuses=statuses):
                requirements = [
                    {**STRONG_COMPARISON_EVIDENCE["job_requirements"][0], "status": status}
                    for status in statuses
                ]
                assessment = assess_match(ComparisonEvidence.model_validate({
                    **STRONG_COMPARISON_EVIDENCE, "job_requirements": requirements,
                }))
                self.assertEqual(assessment.mandatory_evidence_score, score)
                self.assertEqual(assessment.category, category)

    def test_exact_requirement_wording_and_critical_gap_are_returned(self):
        requirements = [
            ("Experience with Python", "demonstrated", False, None, None),
            ("1+ year of Python", "partially_demonstrated", False,
             "The tracker shows Python use but gives no duration.", "clarify_resume"),
            ("Interested in learning event logistics", "not_evidenced", False,
             "The resume does not mention interest in learning event logistics.", "clarify_resume"),
            ("Production experience with Python is a condition of employment",
             "partially_demonstrated", True, "The tracker is fictional and does not show production use.",
             "develop_skill"),
        ]
        evidence = {**STRONG_COMPARISON_EVIDENCE, "strengths": [], "job_requirements": [
            dict(requirement=text, priority="mandatory", status=status, critical=critical,
                 evidence_gap=gap, next_step=action,
                 resume_evidence=[] if status == "not_evidenced" else [EVIDENCE])
            for text, status, critical, gap, action in requirements
        ]}
        job = {**STRONG_JOB, "description": "Required: " + "\n".join(row[0] for row in requirements)}
        result = self.compare_evidence(evidence, job)
        self.assertEqual(result["job_requirements"], evidence["job_requirements"])
        self.assertEqual(result["assessment"]["mandatory_evidence_score"], 50)
        self.assertEqual(result["assessment"]["category"], "good_match")
        prompt = self.provider.call_args.kwargs["json"]["messages"][0]["content"]
        for wording in ("1+ year", "Interest in learning", "production experience", "condition of employment"):
            self.assertIn(wording, prompt)

    def test_unassessable_resume_withholds_score(self):
        reason = "The resume does not contain enough substantive information."
        result = self.compare_evidence({
            **STRONG_COMPARISON_EVIDENCE, "resume_uncertainty": reason,
        }, STRONG_JOB)
        self.assertEqual(result["assessment"], {
            "category": None, "summary": reason, "mandatory_evidence_score": None,
        })

    def test_rejects_missing_gap_explanation_or_critical_preferred_requirement(self):
        for index, change in ((0, {"evidence_gap": None}), (1, {"critical": True})):
            with self.subTest(change=change):
                evidence = deepcopy(MOCK_COMPARISON_EVIDENCE)
                evidence["job_requirements"][index].update(change)
                self.provider.return_value = mock_provider_response(json.dumps(evidence))
                self.assertEqual(self.post("compare", self.approved()).status_code, 502)

    def test_vague_posting_leaves_match_unrated(self):
        evidence = {
            **STRONG_COMPARISON_EVIDENCE, "job_requirements": [], "strengths": [],
            "posting_uncertainty": "The posting does not describe the work or required qualifications.",
        }
        job = {**STRONG_JOB, "description": "Join our growing team!"}
        result = self.compare_evidence(evidence, job)
        self.assertIsNone(result["assessment"]["category"])
        self.assertEqual(result["assessment"]["summary"], evidence["posting_uncertainty"])
        result = self.compare_evidence({**evidence, "posting_uncertainty": None}, job)
        self.assertIsNone(result["assessment"]["category"])
        self.assertIn("mandatory requirements", result["assessment"]["summary"])

    def test_rejects_strengths_without_linked_resume_evidence_and_fake_gaps(self):
        bad_strength = deepcopy(STRONG_COMPARISON_EVIDENCE)
        bad_strength["strengths"][0]["evidence"] = "Invented experience"
        self.provider.return_value = mock_provider_response(json.dumps(bad_strength))
        self.assertEqual(self.post("compare", {**self.approved(), "job": STRONG_JOB}).status_code, 502)
        fake_gap = {
            **STRONG_COMPARISON_EVIDENCE,
            "prioritized_skills": [{
                "skill": "Advanced Python", "requirement": "Python",
                "priority": "high", "reason": "Build a different project.",
            }],
        }
        self.provider.return_value = mock_provider_response(json.dumps(fake_gap))
        self.assertEqual(self.post("compare", {**self.approved(), "job": STRONG_JOB}).status_code, 502)
