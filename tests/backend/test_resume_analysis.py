from concurrent.futures import ThreadPoolExecutor
from io import StringIO
import json
import logging
import os
from threading import Event
import unittest
from unittest.mock import Mock, patch
from uuid import UUID

import requests
from fastapi.testclient import TestClient

from backend.ai.ai_service import AIAnalysisError, NVIDIA_URL, JobRecommendations, request_analysis
from backend.api.app import app
from backend.auth.supabase import require_application_user
from backend.resume.resume_approval import ApprovalStore

FICTIONAL_RESUME = (
    "Name: Avery Example\nEmail: avery@example.com\n"
    "Built a fictional tracker with Python and SQLite."
)
EVIDENCE = "Built a fictional tracker with Python and SQLite."
RECOMMENDATION = {
    "title": "Junior Python Developer",
    "reasons": [{"reason": "Built a tracker backed by a database.", "evidence": EVIDENCE}],
    "matching_skills": [{"skill": "Python", "evidence": EVIDENCE}],
    "limitations": ["The resume does not establish production deployment experience."],
    "skills_to_develop": ["Practice deploying small applications."],
}
ANALYSIS = {"recommendations": [RECOMMENDATION]}

def mock_provider_response(content=None):
    response = Mock(status_code=200)
    response.json.return_value = {"choices": [{
        "finish_reason": "stop", "message": {"content": json.dumps(ANALYSIS) if content is None else content},
    }]}
    return response


class JobRecommendationsTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(app.dependency_overrides, {
            require_application_user: lambda: UUID(int=1),
        }))
        self.now = 100
        self.enterContext(patch("backend.api.resume_workflow.approvals", ApprovalStore(clock=lambda: self.now)))
        self.enterContext(patch("backend.api.resume_workflow.recommendation_approvals", ApprovalStore(clock=lambda: self.now)))
        self.enterContext(patch.dict(os.environ, {"NVIDIA_API_KEY": "fictional-key"}))
        self.post = self.enterContext(patch("backend.ai.ai_service.requests.post", return_value=mock_provider_response()))
        self.detector = self.enterContext(patch("backend.resume.gliner_privacy.detect", return_value=[]))
        self.client = self.enterContext(TestClient(app))
        review = self.call("start", {"extracted_text": FICTIONAL_RESUME}).json()
        base = {"session_id": review["session_id"], "version": review["version"]}
        preview = self.call("preview", {**base, "working_text": review["redacted_text"]})
        self.assertEqual(preview.status_code, 200, preview.text)
        self.prepared = {**base, "outgoing_text": preview.json()["outgoing_text"]}

    def call(self, action, body):
        return self.client.post(f"/resume/workflow/{action}", json=body)

    def approve(self):
        response = self.call("approve", self.prepared)
        self.assertEqual(response.status_code, 200, response.text)
        return {**self.prepared, "approval_token": response.json()["approval_token"]}

    def test_signed_out_users_cannot_use_approved_requests(self):
        approved = self.approve()
        with patch.dict(app.dependency_overrides, clear=True):
            for headers in ({}, {"Authorization": "Bearer fictional-invalid-token"}):
                response = self.client.post("/resume/workflow/analyze", json=approved, headers=headers)
                self.assertEqual(response.status_code, 401)
        self.post.assert_not_called()
        self.assertEqual(self.client.post("/resume/workflow/analyze", json=approved).status_code, 200)

    def test_sends_only_approved_text_and_returns_structured_evidence(self):
        approved = self.approve()
        self.post.assert_not_called()
        response = self.call("analyze", approved)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), ANALYSIS)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.post.assert_called_once()
        args, kwargs = self.post.call_args
        self.assertEqual(args, (NVIDIA_URL,))
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer fictional-key")
        self.assertEqual(kwargs["json"]["model"], "nvidia/nemotron-3.5-bolt-e4b")
        self.assertEqual(kwargs["json"]["response_format"], {
            "type": "json_schema",
            "json_schema": {
                "name": "JobRecommendations", "strict": True, "schema": JobRecommendations.model_json_schema(),
            },
        })
        self.assertEqual(kwargs["timeout"], (5, 75))
        self.assertEqual(kwargs["json"]["max_tokens"], 4000)
        self.assertFalse(kwargs["json"]["stream"])
        self.assertNotIn("max_completion_tokens", kwargs["json"])
        self.assertNotIn("reasoning_effort", kwargs["json"])
        prompt = kwargs["json"]["messages"][0]["content"]
        for instruction in ("up to 3 distinct job titles", "right now", "including none", "not verified vacancies"):
            self.assertIn(instruction, prompt)
        self.assertEqual(kwargs["json"]["messages"][-1], {
            "role": "user", "content": self.prepared["outgoing_text"],
        })
        self.assertFalse(kwargs["allow_redirects"])
        provider_payload = json.dumps(kwargs["json"])
        for sensitive in ("Avery Example", "avery@example.com", "fictional-key",
                          approved["approval_token"], approved["session_id"]):
            self.assertNotIn(sensitive, provider_payload)
        self.assertEqual(self.call("analyze", approved).status_code, 403)
        self.post.assert_called_once()

    def test_missing_modified_expired_and_stale_approvals_do_not_call_provider(self):
        self.assertEqual(self.call("analyze", self.prepared).status_code, 422)
        self.assertEqual(self.call("analyze", {**self.prepared, "approval_token": "unissued"}).status_code, 403)
        approved = self.approve()
        self.assertEqual(self.call("analyze", {
            **approved, "outgoing_text": approved["outgoing_text"] + " ",
        }).status_code, 409)
        self.now += 300
        self.assertEqual(self.call("analyze", approved).status_code, 403)
        approved = self.approve()
        self.assertEqual(self.client.put("/resume/workflow/version", json={
            "session_id": approved["session_id"], "version": 1,
        }).status_code, 204)
        self.assertEqual(self.call("analyze", approved).status_code, 409)
        self.post.assert_not_called()

    def test_missing_configuration_and_invalid_request_do_not_consume_approval(self):
        approved = self.approve()
        with patch.dict(os.environ, {"NVIDIA_API_KEY": "", "GROQ_API_KEY": "fictional-no-fallback-key"}):
            response = self.call("analyze", approved)
            self.assertEqual(response.status_code, 503)
        response = self.call("analyze", {**approved, "outgoing_text": "  "})
        self.assertEqual(response.status_code, 422)
        for invalid in (
            {**approved, "original_resume": "Sensitive invalid payload"},
            {**approved, "approval_token": "Sensitive invalid payload"},
        ):
            response = self.call("analyze", invalid)
            self.assertEqual(response.status_code, 422)
            self.assertEqual(response.json(), {"detail": "Invalid AI job recommendations request."})
            self.assertNotIn("Sensitive invalid payload", response.text)
            self.assertNotIn(approved["approval_token"], response.text)
        self.post.assert_not_called()
        self.assertEqual(self.call("analyze", approved).status_code, 200)

    def test_documented_text_parts_and_separate_reasoning(self):
        response = mock_provider_response()
        content = json.dumps(ANALYSIS)
        message = response.json.return_value["choices"][0]["message"]
        message.update({
            "role": "assistant",
            "reasoning_content": "Fictional internal reasoning ignored by the parser",
            "content": [{"type": "text", "text": content[:30]}, {"type": "text", "text": content[30:]}],
        })
        self.post.return_value = response
        result = self.call("analyze", self.approve())
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), ANALYSIS)

    def test_recommendation_limits_and_empty_result(self):
        for count in (0, 1, 2, 3, 4):
            with self.subTest(count=count):
                result = {"recommendations": [
                    {**RECOMMENDATION, "title": f"Fictional role {number + 1}"}
                    for number in range(count)
                ]}
                self.post.return_value = mock_provider_response(json.dumps(result))
                response = self.call("analyze", self.approve())
                self.assertEqual(response.status_code, 200 if count <= 3 else 502)
                if count <= 3:
                    self.assertEqual(response.json(), result)

    def test_duplicate_titles_are_rejected_using_the_existing_error_path(self):
        for duplicate in (RECOMMENDATION["title"], "  JUNIOR python DEVELOPER  "):
            with self.subTest(duplicate=duplicate):
                approved = self.approve()
                self.post.return_value = mock_provider_response(json.dumps({
                    "recommendations": [RECOMMENDATION, {**RECOMMENDATION, "title": duplicate}],
                }))
                with self.assertLogs("ai_service", "WARNING") as logs:
                    response = self.call("analyze", approved)
                self.assertEqual(response.status_code, 502)
                self.assertIn("stage=schema_validation", logs.output[0])
                self.assertNotIn(duplicate.strip(), response.text)
                self.assertEqual(self.call("analyze", approved).status_code, 403)

    def test_fictional_evidence_contexts_with_mocked_recommendations(self):
        cases = (
            ("Interest alone", "Interested in learning Python.", None, None, None, []),
            ("Sparse resume", "Seeking an entry-level role.", None, None, None, []),
            ("Academic project", "Built a Python tracker for a class project.",
             "Junior Python Developer", "python", "Used Python in a class project.",
             ["The resume does not establish professional Python employment."]),
            ("Coursework and volunteering",
             "Completed an introductory accounting course. Scheduled weekly\nshifts as a volunteer.",
             "Operations Assistant", "Scheduled weekly shifts",
             "Volunteer shift scheduling demonstrates transferable coordination skills.", []),
            ("Career changer", "Prepared weekly expense summaries for a community group.",
             "Finance Assistant", "Prepared weekly expense summaries",
             "Preparing expense summaries is transferable to entry-level financial reporting.", []),
            ("Credential unverified", "Completed a first aid course.", None, None, None, []),
            ("Concise literal label", "Built a three-page website using HTML and CSS for a fictional festival.",
             "Junior Web Assistant", "HTML and CSS", "The festival website shows practical web skills.", []),
        )
        for context, resume, title, skill, reason, limitations in cases:
            with self.subTest(context=context):
                review = self.call("start", {"extracted_text": resume}).json()
                base = {key: review[key] for key in ("session_id", "version")}
                preview = self.call("preview", {**base, "working_text": review["redacted_text"]})
                self.assertEqual(preview.status_code, 200)
                evidence = preview.json()["outgoing_text"]
                self.prepared = {**base, "outgoing_text": evidence}
                recommendations = [{
                    "title": title, "reasons": [{"reason": reason, "evidence": evidence}],
                    "matching_skills": [{"skill": skill, "evidence": evidence}],
                    "limitations": limitations, "skills_to_develop": [],
                }] if title else []
                expected = {"recommendations": recommendations}
                self.post.return_value = mock_provider_response(json.dumps(expected))
                response = self.call("analyze", self.approve())
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), expected)
                messages = self.post.call_args.kwargs["json"]["messages"]
                self.assertEqual(messages[-1]["content"], evidence)
                for rule in ("Fictional examples", "internships, volunteering", "essential credential",
                             "transferable skills", "learning goals", "professional employment",
                             "copy the evidence quote first", "that same quote", "ignores capitalization",
                             "including PDF line breaks", "Shift scheduling", "Team coordination",
                             "shortest meaningful, contiguous", "use 'HTML and CSS' as the skill"):
                    self.assertIn(rule, messages[0]["content"])
                if skill == "HTML and CSS":
                    paraphrased = {
                        **recommendations[0],
                        "matching_skills": [{"skill": "Front-end development", "evidence": evidence}],
                    }
                    self.post.return_value = mock_provider_response(json.dumps({"recommendations": [paraphrased]}))
                    with self.assertLogs("ai_service", "WARNING") as logs:
                        self.assertEqual(self.call("analyze", self.approve()).status_code, 502)
                    self.assertIn("reason=skill_not_named_in_excerpt", logs.output[0])

    def test_each_skill_must_match_its_own_quote(self):
        work = "Scheduled weekly shifts as a volunteer."
        other = "Used Python for a class project."
        review = self.call("start", {"extracted_text": f"{work} {other}"}).json()
        base = {key: review[key] for key in ("session_id", "version")}
        preview = self.call("preview", {**base, "working_text": review["redacted_text"]})
        self.assertEqual(preview.status_code, 200)
        self.prepared = {**base, "outgoing_text": preview.json()["outgoing_text"]}

        for skill in ("Shift scheduling", "Python", "shift"):
            with self.subTest(skill=skill):
                card = {
                    **RECOMMENDATION, "title": "Operations Assistant",
                    "reasons": [{"reason": "Volunteer work is relevant to coordination.", "evidence": work},
                                {"reason": "Used Python in class.", "evidence": other}],
                    "matching_skills": [{"skill": skill, "evidence": work}],
                }
                self.post.return_value = mock_provider_response(json.dumps({"recommendations": [card]}))
                with self.assertLogs("ai_service", "WARNING") as logs:
                    response = self.call("analyze", self.approve())
                self.assertEqual(response.status_code, 502)
                self.assertIn("reason=skill_not_named_in_excerpt", logs.output[0])

    def test_pdf_whitespace_is_restored_and_only_grounded_roles_are_returned(self):
        original = "Built a fictional tracker with Python and SQLite."
        wrapped = original.replace("Python and", "Python\n  and")
        started = self.call("start", {"extracted_text": wrapped}).json()
        base = {"session_id": started["session_id"], "version": started["version"]}
        preview = self.call("preview", {**base, "working_text": started["redacted_text"]}).json()
        self.prepared = {**base, "outgoing_text": preview["outgoing_text"]}
        invalid = {
            **RECOMMENDATION,
            "title": "Unsupported role",
            "reasons": [{"reason": "Invented reason", "evidence": original.replace("SQLite", "Oracle")}],
        }
        self.post.return_value = mock_provider_response(json.dumps({
            "recommendations": [invalid, RECOMMENDATION],
        }))
        with self.assertLogs("ai_service", level="WARNING") as logs:
            response = self.call("analyze", self.approve())
        self.assertEqual(response.status_code, 200)
        [recommendation] = response.json()["recommendations"]
        self.assertEqual(recommendation["title"], RECOMMENDATION["title"])
        self.assertEqual(recommendation["reasons"][0]["evidence"], wrapped)
        self.assertEqual(recommendation["matching_skills"][0]["evidence"], wrapped)
        self.assertEqual(logs.records[0].getMessage(),
                         "AI provider failure stage=evidence_validation upstream_status=200 reason=reason_excerpt_not_found")
        self.post.assert_called_once()

    def test_groq_400_logs_only_allowlisted_diagnostics(self):
        private = "secret prompt, token, and generated content"
        for error, expected in (
            ({"code": "unsupported_parameter", "param": "temperature"},
             "reason=unsupported_parameter provider_code=unsupported_parameter parameter=temperature"),
            ({"code": "invalid_json_schema", "param": "response_format.json_schema.schema"},
             "reason=invalid_schema provider_code=invalid_json_schema parameter=response_format.json_schema.schema"),
            ({"code": "json_validate_failed", "param": private},
             "reason=completion_validation provider_code=json_validate_failed"),
            ({"code": private, "param": "response_format"},
             "reason=other_provider_error parameter=response_format"),
            ({"code": [private], "param": {"secret": private}}, "reason=other_provider_error"),
            (None, "reason=other_provider_error"),
        ):
            with self.subTest(expected=expected):
                rejected = Mock(status_code=400)
                if error is None:
                    rejected.json.side_effect = ValueError(private)
                else:
                    rejected.json.return_value = {
                        "error": {**error, "message": private, "failed_generation": private},
                    }
                self.post.reset_mock()
                self.post.return_value = rejected
                with self.assertLogs("ai_service", level="WARNING") as logs:
                    with self.assertRaises(AIAnalysisError):
                        request_analysis("fictional text", "fictional-key", "fixture prompt", JobRecommendations)
                self.assertEqual([record.getMessage() for record in logs.records], [
                    f"AI provider failure stage=upstream_http upstream_status=400 {expected}",
                ])
                self.assertIsNone(logs.records[0].exc_info)
                self.post.assert_called_once()

    def test_provider_errors_are_generic_and_require_fresh_approval(self):
        invalid_envelope = Mock(status_code=200)
        invalid_envelope.json.side_effect = ValueError("secret response body")
        incomplete = mock_provider_response()
        incomplete.json.return_value["choices"][0]["finish_reason"] = "length"
        incomplete.json.return_value["choices"][0]["message"]["content"] = None
        for failure, status, stage, upstream, *reason_codes in (
            (requests.ConnectTimeout("secret connection timeout"), 504, "ConnectTimeout", None),
            (requests.ReadTimeout("secret read timeout"), 504, "ReadTimeout", None),
            (requests.Timeout("secret provider timeout"), 504, "Timeout", None),
            (requests.ConnectionError("secret connection failure"), 502, "connection", None),
            (Mock(status_code=202, text="secret pending data"), 502, "upstream_http", 202),
            (Mock(status_code=400, text="secret provider response"), 502, "upstream_http", 400),
            (Mock(status_code=401, text="secret provider error"), 502, "upstream_http", 401),
            (Mock(status_code=429, text="secret quota error"), 502, "upstream_http", 429),
            (Mock(status_code=307, text="secret redirect destination"), 502, "upstream_http", 307),
            (invalid_envelope, 502, "json_parsing", 200),
            (mock_provider_response("secret invalid model output"), 502, "json_parsing", 200),
            (incomplete, 502, "schema_validation", 200),
            (mock_provider_response([{"type": "image_url", "image_url": "secret body"}]),
             502, "schema_validation", 200),
            (mock_provider_response(json.dumps({**ANALYSIS, "unexpected": "secret invalid field"})),
             502, "schema_validation", 200),
            (mock_provider_response(json.dumps({
                "recommendations": [{**RECOMMENDATION,
                    "matching_skills": [{"skill": "Python", "evidence": "secret invented evidence"}],
                }],
            })), 502, "evidence_validation", 200, "skill_excerpt_not_found"),
            (mock_provider_response(json.dumps({
                "recommendations": [{**RECOMMENDATION,
                    "matching_skills": [{"skill": "Kubernetes", "evidence": EVIDENCE}],
                }],
            })), 502, "evidence_validation", 200, "skill_not_named_in_excerpt"),
            (mock_provider_response(json.dumps({
                "recommendations": [{**RECOMMENDATION,
                    "matching_skills": [{"skill": "SQL", "evidence": EVIDENCE}],
                }],
            })), 502, "evidence_validation", 200, "skill_not_named_in_excerpt"),
            (mock_provider_response(json.dumps({
                "recommendations": [{**RECOMMENDATION, "reasons": [
                    {"reason": "Fictional reason", "evidence": "secret invented quotation"},
                ]}],
            })), 502, "evidence_validation", 200, "reason_excerpt_not_found"),
        ):
            with self.subTest(stage=stage, upstream=upstream):
                self.post.reset_mock()
                self.post.side_effect = [failure]
                approved = self.approve()
                with (
                    self.assertLogs("ai_service", level="WARNING") as logs,
                    patch("backend.ai.ai_service.monotonic", side_effect=[10, 12.25]),
                ):
                    response = self.call("analyze", approved)
                if status == 504:
                    expected = f"AI provider timeout type={stage} elapsed_seconds=2.250"
                else:
                    expected = f"AI provider failure stage={stage}"
                if upstream is not None:
                    expected += f" upstream_status={upstream}"
                if reason_codes:
                    expected += f" reason={reason_codes[0]}"
                self.assertEqual([record.getMessage() for record in logs.records], [expected])
                self.assertIsNone(logs.records[0].exc_info)
                self.assertEqual(response.status_code, status, response.text)
                self.assertIn("Approve the resume again", response.json()["detail"])
                for sensitive in ("secret", "fictional-key", EVIDENCE, approved["approval_token"]):
                    self.assertNotIn(sensitive, response.text)
                self.assertEqual(self.call("analyze", approved).status_code, 403)
                self.post.assert_called_once()
        self.post.side_effect = None
        self.assertEqual(self.call("analyze", self.approve()).status_code, 200)

    def test_rejected_input_and_provider_failure_do_not_log_sensitive_content(self):
        approved = self.approve()
        output = StringIO()
        handler = logging.StreamHandler(output)
        logger = logging.getLogger()
        logger.addHandler(handler)
        try:
            self.assertEqual(self.call("analyze", {
                **approved, "original_resume": "sensitive original text",
            }).status_code, 422)
            self.post.side_effect = requests.ConnectionError("sensitive provider error")
            self.assertEqual(self.call("analyze", approved).status_code, 502)
        finally:
            logger.removeHandler(handler)
        for sensitive in ("sensitive original text", "sensitive provider error", "fictional-key",
                          approved["approval_token"], EVIDENCE):
            self.assertNotIn(sensitive, output.getvalue())

    def test_concurrent_requests_cannot_share_approval(self):
        approved = self.approve()
        provider_started = Event()
        release_provider = Event()

        def blocking_provider(*args, **kwargs):
            provider_started.set()
            if not release_provider.wait(5):
                raise AssertionError("Timed out waiting for competing request")
            return mock_provider_response()

        self.post.side_effect = blocking_provider
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.call, "analyze", approved)
            try:
                self.assertTrue(provider_started.wait(5))
                second = pool.submit(self.call, "analyze", approved)
                self.assertEqual(second.result(timeout=5).status_code, 403)
            finally:
                release_provider.set()
            self.assertEqual(first.result(timeout=5).status_code, 200)
        self.post.assert_called_once()

    def test_recommendation_privacy_choices_send_only_explicitly_approved_preview(self):
        original = (
            "Name: Avery Example\nEmail: avery@example.com\nPhone: (415) 555-0134\n"
            "Address: 42 Fiction Lane, Tokyo, Japan\nLinkedIn: https://www.linkedin.com/in/avery-example\n"
            "Username: @avery_example\nEducation\nNorth Star University\n"
            "Experience\nEngineer at Fictional Widgets Inc.\n" + EVIDENCE
        )
        for privacy in ("hide", "keep"):
            self.post.reset_mock()
            response = self.call("recommendations/preview", {"extracted_text": original, "privacy": privacy})
            self.assertEqual(response.status_code, 200)
            data = response.json()
            preview = {key: data[key] for key in ("session_id", "version", "outgoing_text")}
            outgoing = preview["outgoing_text"]
            self.assertEqual(bool(data["protected_replacements"]), privacy == "hide")
            if privacy == "hide":
                for personal in ("Avery Example", "avery@example.com", "(415) 555-0134", "42 Fiction Lane"):
                    self.assertNotIn(personal, outgoing)
                for synthetic in ("Jordan Sampleton", "candidate@example.com", "555-0140", "Example Lane"):
                    self.assertIn(synthetic, outgoing)
                for item in data["findings"]["detected_items"]:
                    if item["suggested_action"] == "review":
                        self.assertIn(item["original_span"], outgoing)
                self.assertIn(EVIDENCE, outgoing)
            else:
                self.assertEqual(outgoing, original)
            self.assertEqual(self.call("recommendations/analyze", {
                **preview, "approval_token": "unapproved",
            }).status_code, 403)
            with patch.dict(app.dependency_overrides, {require_application_user: lambda: UUID(int=2)}):
                self.assertEqual(self.call("recommendations/approve", preview).status_code, 403)
            self.assertEqual(self.call("recommendations/approve", {
                **preview, "outgoing_text": outgoing + "\nChanged.",
            }).status_code, 409)
            approval = self.call("recommendations/approve", preview)
            self.assertEqual(approval.status_code, 200)
            self.post.assert_not_called()
            approved = {**preview, "approval_token": approval.json()["approval_token"]}
            with patch.dict(os.environ, {"CAREERFORGE_JOB_RECOMMENDATIONS_LIVE": "false"}):
                for endpoint in ("analyze", "recommendations/analyze"):
                    self.assertEqual(self.call(endpoint, approved).status_code, 503)
                self.post.assert_not_called()
            self.assertEqual(self.call("analyze", approved).status_code, 410)
            self.assertEqual(self.call("recommendations/analyze", approved).status_code, 200)
            self.assertEqual(self.post.call_args.kwargs["json"]["messages"][-1]["content"], outgoing)
            self.assertEqual(self.call("recommendations/analyze", approved).status_code, 403)
            self.post.assert_called_once()
            self.assertEqual(self.call("recommendations/close", {"session_id": preview["session_id"]}).status_code, 204)
            self.assertEqual(self.call("recommendations/approve", preview).status_code, 410)

    def test_signed_out_user_cannot_prepare_recommendations_preview(self):
        with patch.dict(app.dependency_overrides, clear=True):
            response = self.call("recommendations/preview", {"extracted_text": FICTIONAL_RESUME, "privacy": "keep"})
        self.assertEqual(response.status_code, 401)
        self.post.assert_not_called()

    def test_gliner_outage_requires_explicit_manual_choice_without_fallback(self):
        self.detector.side_effect = RuntimeError("fixture")
        text = {"extracted_text": FICTIONAL_RESUME, "privacy": "hide"}
        with patch("backend.resume.resume_privacy.get_analyzer", side_effect=AssertionError("Legacy detector called")):
            self.assertEqual(self.call("recommendations/preview", text).status_code, 503)
            manual = self.call("recommendations/preview", {**text, "manual": True})
        self.assertEqual(manual.status_code, 200)
        self.assertEqual(manual.json()["outgoing_text"], FICTIONAL_RESUME)
        self.assertIsNone(manual.json()["findings"])
        self.detector.assert_called_once()
        self.post.assert_not_called()

    def test_edited_recommendation_requires_new_approval_and_sends_exact_text(self):
        for privacy in ("hide", "keep"):
            with self.subTest(privacy=privacy):
                self.post.reset_mock()
                preview = self.call("recommendations/preview", {
                    "extracted_text": FICTIONAL_RESUME + "\nEmail: alex@example.com", "privacy": privacy,
                }).json()
                original = {key: preview[key] for key in ("session_id", "version", "outgoing_text")}
                old_token = self.call("recommendations/approve", original).json()["approval_token"]
                edited = {**original, "version": 1, "outgoing_text": FICTIONAL_RESUME + "\nBuilt a second utility.\n"}
                draft = {**edited, "privacy": privacy}
                with patch.dict(app.dependency_overrides, {require_application_user: lambda: UUID(int=2)}):
                    self.assertEqual(self.call("recommendations/draft", draft).status_code, 403)
                self.assertEqual(self.call("recommendations/draft", {
                    **draft, "privacy": "keep" if privacy == "hide" else "hide",
                }).status_code, 409)
                self.assertEqual(self.call("recommendations/draft", {**draft, "outgoing_text": " "}).status_code, 422)
                self.assertEqual(self.call("recommendations/draft", draft).status_code, 204)
                self.assertEqual(self.call("recommendations/analyze", {
                    **original, "approval_token": old_token,
                }).status_code, 409)
                self.assertEqual(self.call("recommendations/approve", {
                    **edited, "outgoing_text": original["outgoing_text"],
                }).status_code, 409)
                self.post.assert_not_called()
                token = self.call("recommendations/approve", edited).json()["approval_token"]
                approved = {**edited, "approval_token": token}
                self.assertEqual(self.call("recommendations/analyze", approved).status_code, 200)
                self.assertEqual(self.post.call_args.kwargs["json"]["messages"][-1]["content"], edited["outgoing_text"])
                self.assertEqual(self.call("recommendations/analyze", approved).status_code, 403)
                self.post.assert_called_once()

    def test_recommendation_approval_expires_and_closing_preview_revokes_it(self):
        for privacy in ("hide", "keep"):
            with self.subTest(privacy=privacy):
                response = self.call("recommendations/preview", {
                    "extracted_text": FICTIONAL_RESUME, "privacy": privacy,
                })
                self.assertEqual(response.status_code, 200)
                body = response.json()
                preview = {key: body[key] for key in ("session_id", "version", "outgoing_text")}
                approval = self.call("recommendations/approve", preview)
                self.assertEqual(approval.status_code, 200)
                self.now += approval.json()["expires_in"]
                payload = {**preview, "approval_token": approval.json()["approval_token"]}
                self.assertEqual(self.call("recommendations/analyze", payload).status_code, 403)
                fresh = self.call("recommendations/approve", preview)
                self.assertEqual(fresh.status_code, 200)
                self.assertEqual(self.call("recommendations/close", {
                    "session_id": preview["session_id"],
                }).status_code, 204)
                payload["approval_token"] = fresh.json()["approval_token"]
                self.assertEqual(self.call("recommendations/analyze", payload).status_code, 410)
                self.post.assert_not_called()
