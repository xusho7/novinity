from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from threading import Event
import json
import os
import re
import unittest
from unittest.mock import Mock, patch
from uuid import UUID

from fastapi.testclient import TestClient
from starlette.requests import Request
import pymupdf
import requests

from backend.api.app import app
from backend.auth.supabase import require_application_user
from backend.ai.career_roadmap import SKILL_ROADMAP_PROMPT, generate_roadmap, skill_roadmap_snapshot
from backend.jobs.job_discovery import (
    DiscoveryError, LOCATION_FEATURE_CODES, LOCATION_PAGE_SIZE, Posting, PublicPostingCache, attempt_request,
    parse_postings, search_experience_level, search_roles,
)
import backend.api.job_discovery_workflow as job_discovery_workflow
from backend.api.job_discovery_workflow import posting_for_assessment
from backend.jobs.job_skill_match import skill_keywords
from backend.resume.resume_approval import ApprovalStore
from backend.api.resume_workflow import analyze
from tests.backend.mock_resume_analysis import discovery_resume_response

USER = UUID(int=1)
BASE = "/resume/workflow/discovery/"
ROADMAP = "/resume/workflow/matching/roadmap/"
RESUME = "Name: Alex Morgan\nEmail: alex@example.test\nBuilt an API using Java, C++ and Scala."
EVIDENCE = "Built an API using Java, C++ and Scala."
JOB_REQUIREMENT = "Build an API using Java."
GAP = "Use Kubernetes."


def source_posting(id, title, company, description, **overrides):
    return {
        "id": id, "job_title": title, "company": company, "location": "Tokyo, Japan",
        "country_code": "JP", "description": description, "final_url": f"https://jobs.example.invalid/{id}",
        "date_posted": "2026-11-20", **overrides,
    }


def completion(data):
    reply = Mock(status_code=200)
    reply.json.return_value = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(data)}}]}
    return reply


class DiscoveryWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        stack = self.enterContext(ExitStack())
        self.env = stack.enter_context(patch.dict(os.environ, {
            "CAREERFORGE_JOB_DISCOVERY_LIVE": "true", "CAREERFORGE_JOB_MATCHING_LIVE": "true",
            "CAREERFORGE_JOB_ROADMAP_LIVE": "true", "CAREERFORGE_DISCOVERY_CANDIDATES": "4",
            "CAREERFORGE_DISCOVERY_DAILY_CREDITS": "8", "NVIDIA_API_KEY": "nvidia-fixture-key",
        }))
        stack.enter_context(patch("socket.socket.connect", side_effect=AssertionError("External network blocked")))
        self.detector = stack.enter_context(patch("backend.resume.gliner_privacy.detect", return_value=[]))
        stack.enter_context(patch.dict(app.dependency_overrides, {require_application_user: lambda: USER}))
        stack.enter_context(patch("backend.api.job_discovery_workflow.reviews", ApprovalStore(clock=lambda: self.now)))
        stack.enter_context(patch("backend.api.job_discovery_workflow.cache", PublicPostingCache(clock=lambda: self.now)))
        stack.enter_context(patch("backend.api.resume_workflow.approvals", ApprovalStore(clock=lambda: self.now)))
        self.theirstack = stack.enter_context(patch("backend.jobs.job_discovery.attempt_request", side_effect=self.source))
        self.nvidia = stack.enter_context(patch("backend.ai.ai_service.requests.post", side_effect=self.assess))
        self.client = stack.enter_context(TestClient(app))

    def source(self, method, path, **kwargs):
        if method == "GET":
            self.assertEqual(path, "/v0/catalog/locations")
            self.assertEqual(kwargs["params"], {"country_code": "JP", "name": "Tokyo", "offset": 0,
                                                "limit": LOCATION_PAGE_SIZE, "feature_code": LOCATION_FEATURE_CODES})
            return [{"id": 1850147, "country_code": "JP", "display_name": "Tokyo, Japan"}]
        self.assertEqual((method, path), ("POST", "/v1/jobs/search"))
        self.assertEqual(kwargs["json"], {
            "job_country_code_or": ["JP"], "job_location_or": [{"id": 1850147}],
            "job_title_or": ["software engineer", "software developer", "backend developer"], "posted_at_max_age_days": 30,
            "limit": 4, "page": 0, "include_total_results": False,
        })
        return {"data": [
            source_posting(1, "Software Engineer", "Example Labs", f"Required:\n- {JOB_REQUIREMENT}\n- {GAP}"),
            source_posting(2, "Backend Engineer", "Fictional Systems", f"Required: {JOB_REQUIREMENT}"),
            source_posting(2, "Duplicate", "Fictional Systems", "Required: Build a tracker."),
            source_posting(3, "Pharmacist", "Another Company", "Required: Hold a current pharmacy license."),
        ]}

    def test_fictional_pdf_discovery_preserves_technical_conflicts_and_binds_edits(self):
        pdf = Path(__file__).parent / "fixtures" / "novinity-fictional-junior-software-engineer.pdf"
        upload = self.client.post("/resume/extract", files={"file": (pdf.name, pdf.read_bytes(), "application/pdf")})
        self.assertEqual(upload.status_code, 200)
        text = upload.json()["extracted_text"]
        terms = ("React", "PostgreSQL", "JSON", "Linux", "FastAPI", "GitHub", "pytest")
        self.detector.return_value = [
            (match.start(), match.end(), .99, "organization")
            for term in terms for match in re.finditer(r"\b" + re.escape(term) + r"\b", text)
        ]
        generic = ("Student / new graduate", "University project", "institution", "employers")
        for phrase in generic:
            start = text.index(phrase)
            self.detector.return_value.append((start, start + len(phrase), .99, "organization"))
        with patch("backend.resume.resume_privacy.get_analyzer", side_effect=AssertionError("Legacy detector called")), patch(
            "backend.resume.resume_privacy.technical_terms", return_value={term.casefold(): ((), False) for term in terms},
        ):
            preview = self.post("preview", {"extracted_text": text, "privacy": "hide"})
            self.assertEqual(preview.status_code, 200)
            body = preview.json()
            self.assertEqual(body["outgoing_text"], text)
            actions = {item["original_span"]: item["suggested_action"] for item in body["findings"]["detected_items"]}
            for term in ("FastAPI", "GitHub", "pytest", *generic):
                self.assertNotIn(term, actions)
            self.assertEqual(actions["Example Metropolitan University"], "review")
            self.assertTrue(all(actions.get(term, "review") == "review" for term in terms))
            edit = self.post("draft", {"session_id": body["session_id"], "version": 1, "privacy": "hide",
                                      "outgoing_text": text + "\nBuilt another Python project."})
            self.assertEqual(edit.status_code, 200)
            self.assertEqual(edit.json()["outgoing_text"], text + "\nBuilt another Python project.")
            self.assertNotEqual(edit.json()["search_token"], body["search_token"])
        self.detector.assert_called_once_with(text)
        self.theirstack.assert_not_called()
        self.nvidia.assert_not_called()

    def test_discovery_gliner_failure_offers_manual_path_without_fallback(self):
        self.detector.side_effect = RuntimeError("fixture")
        src = {"extracted_text": RESUME, "privacy": "hide"}
        with patch("backend.resume.resume_privacy.get_analyzer", side_effect=AssertionError("Legacy detector called")):
            self.assertEqual(self.post("preview", src).status_code, 503)
            manual = self.post("preview", {**src, "manual": True})
        self.assertEqual(manual.status_code, 200)
        self.assertEqual(manual.json()["outgoing_text"], RESUME)
        self.assertIsNone(manual.json()["findings"])
        self.theirstack.assert_not_called()
        self.nvidia.assert_not_called()

    @staticmethod
    def roadmap_fixture(topic):
        return {
            "projects": [{"title": f"{topic} sandbox", "description": "Build and test a working example.",
                          "learning_outcome": f"Demonstrate a workflow using {topic}."}],
            "skills": [{"name": topic, "why_useful": "Practice a workflow relevant to the role.",
                        "optional_certification": None}],
        }

    def assess(self, _url, **kwargs):
        system, content = (item["content"] for item in kwargs["json"]["messages"])
        self.assertEqual(system, SKILL_ROADMAP_PROMPT)
        snapshot = json.loads(content)
        self.assertEqual(snapshot["basis"], "skill_keywords")
        self.assertNotIn("resume_excerpt", content)
        topic = next(iter(snapshot["requirements"]), {}).get("requirement", snapshot["position"])
        return completion(self.roadmap_fixture(topic))

    def post(self, action, payload, prefix=BASE):
        return self.client.post(prefix + action, json=payload)

    def prepare(self, privacy="hide"):
        with pymupdf.open() as document:
            document.new_page().insert_text((72, 72), RESUME)
            pdf = document.tobytes()
        response = self.client.post("/resume/extract", files={"file": ("fictional.pdf", pdf, "application/pdf")})
        self.assertEqual(response.status_code, 200)
        response = self.post("preview", {"extracted_text": response.json()["extracted_text"], "privacy": privacy})
        self.assertEqual(response.status_code, 200, response.text)
        prepared = response.json()
        if privacy == "hide":
            self.assertNotIn("alex@example.test", prepared["outgoing_text"])
            self.assertNotIn("Alex Morgan", prepared["outgoing_text"])
        else:
            self.assertEqual(prepared["outgoing_text"], RESUME)
        self.assertIn(EVIDENCE, prepared["outgoing_text"])
        return prepared

    def open_roadmap(self, search, job):
        response = self.post("open-roadmap", {
            "session_id": search["session_id"], "version": search["version"], "rank": job["rank"],
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def discover(self, prepared):
        response = self.post("locations", {"country": "JP", "name": "Tokyo"})
        self.assertEqual(response.status_code, 200)
        place = response.json()["locations"][0]
        preview = {field: prepared[field] for field in ("session_id", "version", "outgoing_text")}
        self.assertEqual(prepared["title_source"], "local")
        self.assertTrue(prepared["search_token"])
        search_payload = {
            **preview, "country": "JP", "location_id": place["id"], "location_seal": place["seal"],
            "roles": prepared["roles"], "roles_seal": prepared["roles_seal"], "approval_token": prepared["search_token"],
            "experience_level": prepared["experience_level"],
            "search_titles": prepared["search_titles"],
        }
        with patch.dict(app.dependency_overrides, {require_application_user: lambda: UUID(int=2)}):
            self.assertEqual(self.post("search", search_payload).status_code, 409)
        changed_level = "senior" if prepared["experience_level"] != "senior" else "early_career"
        self.assertEqual(self.post("search", {**search_payload, "experience_level": changed_level}).status_code, 409)
        self.assertEqual(self.post("search", {**search_payload, "search_titles": ["unapproved title"]}).status_code, 409)
        response = self.post("search", search_payload)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.post("search", search_payload).status_code, 403)
        return preview, response.json()

    def test_resume_analysis_only_sends_the_approved_copy_once_and_limits_search_titles(self):
        prepared = self.prepare()
        review = {field: prepared[field] for field in ("session_id", "version", "outgoing_text")}
        self.assertTrue(prepared["search_token"])
        self.assertEqual(self.post("analyze-resume", {**review, "approval_token": "unapproved"}).status_code, 403)
        self.assertEqual(self.post("approve-resume", {**review, "outgoing_text": "Changed."}).status_code, 409)
        with patch.dict(app.dependency_overrides, {require_application_user: lambda: UUID(int=2)}):
            self.assertEqual(self.post("approve-resume", review).status_code, 403)
        self.nvidia.assert_not_called()
        response = discovery_resume_response(review["outgoing_text"])
        response["titles"][0]["title"] = "  Software   ENGINEER "
        response["titles"][0].pop("evidence", None)
        self.nvidia.side_effect = None
        self.nvidia.return_value = completion(response)
        approval = self.post("approve-resume", review).json()
        body = self.post("analyze-resume", {**review, "approval_token": approval["approval_token"]}).json()
        self.assertEqual(body["search_titles"], ["software engineer"])
        self.assertEqual(body["title_source"], "nvidia")
        self.assertEqual(self.nvidia.call_args.kwargs["json"]["messages"][-1]["content"], review["outgoing_text"])
        next_approval = self.post("approve-resume", review).json()
        self.assertEqual(self.post("analyze-resume", {**review, "approval_token": next_approval["approval_token"]}).status_code, 409)
        self.nvidia.assert_called_once()
        self.theirstack.assert_not_called()

    def test_unusable_provider_titles_fall_back_without_a_second_provider_request(self):
        cases = (
            ("Junior software engineer\nTechnical summary: Python, JavaScript, SQL, FastAPI, React, PostgreSQL.\n"
             "Built a Python tracker for a university class project.",
             {"titles": [{"title": "Senior Backend Engineer"}, {"title": "https://example.test"}]},
             ["junior software engineer", "junior backend developer", "junior frontend developer"]),
            ("Skills: Linux, Terraform.", {"titles": [{"title": 5}]}, ["infrastructure engineer"]),
        )
        for resume, provider, expected in cases:
            with self.subTest(expected=expected):
                prepared = self.post("preview", {"extracted_text": resume, "privacy": "hide"}).json()
                review = {field: prepared[field] for field in ("session_id", "version", "outgoing_text")}
                self.nvidia.reset_mock()
                self.nvidia.side_effect = None
                self.nvidia.return_value = completion(provider)
                approved = self.post("approve-resume", review).json()
                submitted = {**review, "approval_token": approved["approval_token"]}
                response = self.post("analyze-resume", submitted)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["title_source"], "local")
                self.assertEqual(response.json()["search_titles"], expected)
                self.assertTrue(response.json()["search_token"])
                self.assertEqual(self.post("analyze-resume", submitted).status_code, 403)
                self.nvidia.assert_called_once()
        self.theirstack.assert_not_called()

    def test_resume_without_usable_roles_does_not_call_providers(self):
        prepared = self.post("preview", {
            "extracted_text": "Interests: interested in learning Python someday.", "privacy": "hide",
        }).json()
        review = {field: prepared[field] for field in ("session_id", "version", "outgoing_text")}
        approved = self.post("approve-resume", review).json()
        response = self.post("analyze-resume", {**review, "approval_token": approved["approval_token"]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["search_titles"], [])
        self.assertIsNone(response.json()["search_token"])
        self.nvidia.assert_not_called()
        self.theirstack.assert_not_called()

    def test_shortlist_distinguishes_no_postings_from_unverified_requirements(self):
        for rows, requirement_rejections in (
            ([], 0),
            ([source_posting(1, "Software Engineer", "Example Labs", "Qualifications:\n- Python.")], 1),
        ):
            with self.subTest(requirement_rejections=requirement_rejections), \
                 patch("backend.api.job_discovery_workflow.cache", PublicPostingCache(clock=lambda: self.now)), \
                 patch.dict(os.environ, {"CAREERFORGE_DISCOVERY_CANDIDATES": "1"}), \
                 patch("backend.jobs.job_discovery.attempt_request", side_effect=lambda method, path, **kwargs:
                       self.source(method, path, **kwargs) if method == "GET" else {"data": rows}):
                _, shortlist = self.discover(self.prepare())
                self.assertEqual(len(shortlist["results"]), requirement_rejections)
                self.assertEqual(shortlist["retrieved"], len(rows))
                self.assertEqual(shortlist["excluded"], 0)
                self.assertEqual(shortlist["rejected"]["insufficient_skills"], requirement_rejections)
                self.assertEqual(len(shortlist["not_assessable"]), requirement_rejections)
                if requirement_rejections:
                    self.assertTrue(shortlist["results"][0]["qualification_details_limited"])
                    self.assertIsNone(shortlist["results"][0]["percentage"])
                    self.assertEqual(shortlist["not_assessable"][0], {
                        "id": "1", "title": "Software Engineer", "company": "Example Labs",
                        "location": "Tokyo, Japan", "url": "https://jobs.example.invalid/1", "reason": "insufficient_skills",
                    })
        self.nvidia.assert_not_called()

    def test_five_unassessable_jobs_stay_visible_without_authorizing_ai(self):
        rows = [source_posting(i, "Software Engineer", "Example Labs", "Qualifications:\n- Python.")
                for i in range(1, 6)]
        with patch.dict(os.environ, {"CAREERFORGE_DISCOVERY_CANDIDATES": "5"}), \
             patch("backend.jobs.job_discovery.attempt_request", side_effect=lambda method, path, **kwargs:
                   self.source(method, path, **kwargs) if method == "GET" else {"data": rows}):
            preview, shortlist = self.discover(self.prepare())
        self.assertEqual((shortlist["retrieved"], shortlist["excluded"]), (5, 0))
        self.assertEqual(len(shortlist["not_assessable"]), 5)
        self.assertEqual(len(shortlist["results"]), 3)
        self.assertTrue(all(job["qualification_details_limited"] for job in shortlist["results"]))
        self.nvidia.assert_not_called()

    def test_role_based_recommendation_keeps_qualifications_separate_and_uses_minimal_consent(self):
        description = (
            "Responsibilities\n- Build simulation tools using Python.\n"
            "Minimum qualifications\n- Bachelor's degree in engineering.\n"
            "- Two years of professional software development experience.\n"
            "- Experience with C or C++ or MATLAB/Simulink.\n"
            "NICE TO HAVES\n- Linux.\n"
        )
        posting = source_posting(1, "Software Engineer", "Example Labs", description)
        with patch("backend.jobs.job_discovery.attempt_request", side_effect=lambda method, path, **kwargs:
                   self.source(method, path, **kwargs) if method == "GET" else {"data": [posting]}):
            search, report = self.discover(self.prepare("keep"))
        job, = report["results"]
        self.assertTrue(job["qualification_details_limited"])
        self.assertEqual(job["preferred_skills"], ["Linux"])
        self.assertEqual(job["matched_skills"], [])
        self.assertEqual(job["qualifications_to_check"],
                         ["Education or degree requirements", "Experience level or duration", "Alternative qualifications"])
        snapshot = self.open_roadmap(search, job)
        prepared = self.post("prepare", snapshot, ROADMAP).json()
        exact = prepared["outgoing_text"]
        self.assertEqual(json.loads(exact), {
            "basis": "skill_keywords", "position": "Software Engineer", "company": "Example Labs", "requirements": [],
            "posting_topics": ["C++", "Linux", "Python"], "demonstrated_context": ["C++"],
        })
        self.assertFalse(prepared["consent_covered"])
        self.nvidia.assert_not_called()
        self.assertEqual(self.post("analyze", {**snapshot, "approval_token": "unapproved"}, ROADMAP).status_code, 403)
        approval = self.post("approve", {**snapshot, "outgoing_text": exact}, ROADMAP).json()
        self.nvidia.assert_not_called()
        self.nvidia.side_effect = None
        self.nvidia.return_value = completion(self.roadmap_fixture("Linux"))
        result = self.post("analyze", {**snapshot, "approval_token": approval["approval_token"]}, ROADMAP)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), self.roadmap_fixture("Linux"))
        self.nvidia.assert_called_once()
        prompt, content = (message["content"] for message in self.nvidia.call_args.kwargs["json"]["messages"])
        self.assertEqual(content, exact)
        self.assertIn("Do not infer employer requirements", prompt)

    def test_recruiting_footer_is_omitted_and_unsafe_descriptions_are_not_assessable(self):
        requirement = "Use Rust."
        clean = f"Required:\n- {requirement}\n- {GAP}\n"
        footer = "For hiring inquiries, please email jobs@example.test.\nAccessibility phone: (415) 555-0134"
        rows = [
            source_posting(1, "Software Engineer", "Example Labs", clean + footer),
            source_posting(2, "Backend Engineer", "Example Labs", clean + "Private staff email: staff@example.test"),
            source_posting(3, "Backend Engineer", "Example Labs",
                           "Required:\n- Have 3 years of Python experience and email staff@example.test."),
            source_posting(4, "Backend Engineer", "Example Labs", "Qualifications:\n- Python.\n" + footer),
        ]
        with patch("backend.jobs.job_discovery.attempt_request", side_effect=lambda method, path, **kwargs:
                   self.source(method, path, **kwargs) if method == "GET" else {"data": rows}):
            preview, shortlist = self.discover(self.prepare())
        self.assertEqual(shortlist["excluded"], 0)
        self.assertEqual([item["reason"] for item in shortlist["not_assessable"]], ["insufficient_skills"])
        self.assertNotIn("staff@example.test", json.dumps(shortlist))
        self.assertEqual(len(shortlist["results"]), 3)
        self.assertTrue(any(job["percentage"] == 0 for job in shortlist["results"]))
        self.nvidia.assert_not_called()

    def test_five_privacy_flagged_descriptions_do_not_hide_safe_job_summaries(self):
        private_values = (
            "Private staff email: staff@example.test",
            "Internal API key: fixture-secret-value",
            "Password: fixture-only-password",
            "Private phone: (415) 555-0134",
            "<script>window.alert('fixture')</script>",
        )
        rows = [source_posting(i, "Software Engineer", "Example Labs", f"Required: Use Python.\n{value}")
                for i, value in enumerate(private_values, 1)]
        with patch.dict(os.environ, {"CAREERFORGE_DISCOVERY_CANDIDATES": "5"}), \
             patch("backend.jobs.job_discovery.attempt_request", side_effect=lambda method, path, **kwargs:
                   self.source(method, path, **kwargs) if method == "GET" else {"data": rows}):
            _, shortlist = self.discover(self.prepare())
        self.assertEqual((shortlist["retrieved"], shortlist["excluded"]), (5, 0))
        self.assertEqual([job["id"] for job in shortlist["results"]], ["1", "4"])
        self.assertEqual(shortlist["rejected"]["assessment_safety"], 3)
        self.assertEqual([job["url"] for job in shortlist["not_assessable"]],
                         [f"https://jobs.example.invalid/{i}" for i in (2, 3, 5)])
        self.assertTrue(all(job["reason"] == "assessment_safety" for job in shortlist["not_assessable"]))
        for value in private_values:
            self.assertNotIn(value, json.dumps(shortlist))
        self.nvidia.assert_not_called()

    def test_early_career_discovery_ranks_matches_and_generates_roadmap(self):
        technical = "Use Java and Spring Boot."
        junior_description = f"Description:\nRecruiter: alex@example.test\nRequired:\n- {technical}\n- {GAP}"
        rows = [
            source_posting(1, "Senior Software Engineer", "Fictional Senior Co", f"Required: {JOB_REQUIREMENT}"),
            source_posting(2, "Software Engineer", "Example Labs", f"Required: {JOB_REQUIREMENT}", seniority="mid_level"),
            source_posting(3, "Junior Software Engineer", "Fictional Junior Co", junior_description),
            source_posting(4, "Software Developer", "Fictional Developer Co", f"Required: {JOB_REQUIREMENT}"),
        ]

        def source(method, path, **kwargs):
            if method == "GET":
                return self.source(method, path, **kwargs)
            query = kwargs["json"]
            self.assertEqual((query["job_country_code_or"], query["job_location_or"]), (["JP"], [{"id": 1850147}]))
            self.assertEqual((query["page"], query["limit"]), (0, 4))
            self.assertIn("junior software engineer", query["job_title_or"])
            self.assertIn("software engineer", query["job_title_or"])
            return {"data": rows}

        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((72, 72), EVIDENCE + "\nBuilt a tracker for a university class project.")
            fixture = pdf.tobytes()
        upload = self.client.post("/resume/extract", files={"file": ("fictional.pdf", fixture, "application/pdf")})
        self.assertEqual(upload.status_code, 200)
        prepared = self.post("preview", {"extracted_text": upload.json()["extracted_text"], "privacy": "hide"}).json()
        with patch.dict(os.environ, {"CAREERFORGE_JOB_MATCHING_LIVE": "false", "NVIDIA_API_KEY": ""}), \
             patch("backend.jobs.job_discovery.attempt_request", side_effect=source) as provider:
            preview, shortlist = self.discover(prepared)
        self.assertEqual(provider.call_count, 2)  # One catalog lookup and one posting search.
        ranked = shortlist["results"]
        self.assertEqual([job["id"] for job in ranked], ["4", "2", "3"])
        self.assertEqual([job["percentage"] for job in ranked], [100, 100, 100 / 3])
        self.assertEqual([job["reason"] for job in shortlist["not_assessable"]], ["experience"])
        junior = ranked[2]
        self.assertEqual(junior["matched_skills"], ["Java"])
        self.assertEqual(junior["missing_skills"], ["Kubernetes", "Spring Boot"])
        self.nvidia.assert_not_called()

    def test_junior_search_scores_clear_requirements_and_reports_distinct_failures(self):
        rows = [
            source_posting(1, "Junior Software Engineer", "Example Labs",
                           "Required:\n- JavaScript: experience building web applications.\n- Python and SQL.\n"
                           "- React or Vue.\nRecruiting email: careers@example.test"),
            source_posting(2, "Software Engineer", "Example Labs",
                           "Qualifications:\n- Python.\nContact careers@example.test."),
            source_posting(3, "Software Engineer", "Example Labs",
                           'Required: Python.\n<a href="javascript&#58;alert(1)">Open</a>'),
            source_posting(4, "Senior Software Engineer", "Example Labs",
                           "Required: Python.\n<script>fixture</script>"),
        ]
        prepared = self.post("preview", {
            "privacy": "hide",
            "extracted_text": "Junior software engineer\nTechnical skills: Python, JavaScript, SQL.",
        }).json()
        with patch("backend.jobs.job_discovery.attempt_request", side_effect=lambda method, path, **kwargs:
                   self.source(method, path, **kwargs) if method == "GET" else {"data": rows}):
            _, report = self.discover(prepared)
        self.assertEqual([(job["id"], job["percentage"], job["matched_skills"]) for job in report["results"]],
                         [("1", 100, ["JavaScript", "Python", "SQL"]), ("2", None, [])])
        self.assertEqual({job["id"]: job["reason"] for job in report["not_assessable"]},
                         {"2": "insufficient_skills", "3": "assessment_safety", "4": "experience"})
        self.assertNotIn("careers@example.test", json.dumps(report))
        self.nvidia.assert_not_called()

    def test_technical_bullet_survives_actual_description_privacy_scan(self):
        description = "Required skills:\n- Python and PostgreSQL.\n- Hands-on experience with Docker and Redis."
        rows = [
            source_posting(1, "Junior Backend Developer", "Example Labs", description),
            source_posting(2, "Junior Backend Developer", "Example Labs",
                           description + "\nAPI key: fictional-secret"),
            source_posting(3, "Junior Backend Developer", "Example Labs",
                           description + '\n<a href="javascript:alert(1)">Fixture</a>'),
        ]
        prepared = self.post("preview", {
            "privacy": "hide",
            "extracted_text": "Junior software engineer\nTechnical skills: Python, PostgreSQL.",
        }).json()
        with patch("backend.jobs.job_discovery.attempt_request", side_effect=lambda method, path, **kwargs:
                   self.source(method, path, **kwargs) if method == "GET" else {"data": rows}):
            _, report = self.discover(prepared)
        self.assertEqual([(job["id"], job["percentage"], job["missing_skills"]) for job in report["results"]],
                         [("1", 50, ["Docker", "Redis"])])
        self.assertEqual([job["reason"] for job in report["not_assessable"]],
                         ["assessment_safety", "assessment_safety"])
        self.nvidia.assert_not_called()

    def test_skill_exception_leaves_other_identifiers_subject_to_cleanup(self):
        description = "Required skills:\n- Python, PostgreSQL, Docker and Redis.\nContact: Avery Example"
        posting = Posting("1", "Junior Backend Developer", "Example Labs", "Tokyo", description,
                          "https://jobs.example.invalid/1", None, None)
        hits = [
            Mock(direct=True, category=category, start=description.index(value),
                 end=description.index(value) + len(value))
            for value, category in (("PostgreSQL", "ADDRESS"), ("Docker", "PERSON"), ("Redis", "PERSON"),
                                    ("Avery Example", "PERSON"))
        ]
        with patch("backend.api.job_discovery_workflow.scan", return_value=hits), \
             patch("backend.api.job_discovery_workflow.mandatory_skills", wraps=job_discovery_workflow.mandatory_skills) as extract:
            self.assertEqual(posting_for_assessment(posting), ({"Python", "PostgreSQL", "Docker", "Redis"}, None))
        self.assertIn("Contact: [REDACTED]", extract.call_args.args[0])

    def test_technical_requirement_phrases_keep_exact_skills_and_redact_nearby_contacts(self):
        cases = (
            ("Hands-on experience with", "Docker", "Redis", {"Docker", "Redis"}),
            ("Experience using", "Python", "PostgreSQL", {"Python", "PostgreSQL"}),
            ("Proficiency in", "Microsoft Azure", "Google Cloud", {"Azure", "Google Cloud"}),
            ("Familiarity with", "Docker", "Google Cloud", {"Docker", "Google Cloud"}),
            ("Knowledge of", "Microsoft Azure", "Redis", {"Azure", "Redis"}),
            ("Experience working with", "PostgreSQL", "Docker", {"PostgreSQL", "Docker"}),
        )
        contacts = (("Avery Example", "PERSON"), ("avery@example.test", "EMAIL_ADDRESS"),
                    ("+1 202-555-0142", "PHONE_NUMBER"))
        for phrase, first, second, required in cases:
            with self.subTest(phrase=phrase):
                requirement = f"1. {phrase} {first} and {second}."
                description = f"Required skills:\n{requirement} Contact Avery Example at avery@example.test, +1 202-555-0142."
                posting = Posting("1", "Junior Backend Developer", "Example Labs", "Tokyo", description,
                                  "https://jobs.example.invalid/1", None, None)
                hits = [
                    Mock(direct=True, category=category, start=description.index(value),
                         end=description.index(value) + len(value))
                    for value, category in ((first, "PERSON"), (second, "PERSON"), *contacts)
                ]
                with patch("backend.api.job_discovery_workflow.scan", return_value=hits), \
                     patch("backend.api.job_discovery_workflow.mandatory_skills", wraps=job_discovery_workflow.mandatory_skills) as extract:
                    self.assertEqual(posting_for_assessment(posting), (required, None))
                self.assertIn(requirement + " Contact [REDACTED] at [REDACTED], [REDACTED].", extract.call_args.args[0])

    def test_skill_name_in_contact_field_is_not_exempted(self):
        description = "Required skills:\n- Hands-on experience with Docker.\nHow to apply:\nContact: Docker"
        end = len(description)
        posting = Posting("1", "Junior Backend Developer", "Example Labs", "Tokyo", description,
                          "https://jobs.example.invalid/1", None, None)
        hit = Mock(direct=True, category="PERSON", start=end - len("Docker"), end=end)
        with patch("backend.api.job_discovery_workflow.scan", return_value=[hit]), \
             patch("backend.api.job_discovery_workflow.mandatory_skills", wraps=job_discovery_workflow.mandatory_skills) as extract:
            self.assertEqual(posting_for_assessment(posting), ({"Docker"}, None))
        self.assertTrue(extract.call_args.args[0].endswith("Contact: [REDACTED]"))

    def test_description_cleanup_reports_when_redaction_would_remove_a_required_skill(self):
        description = "Required: Python and SQL."
        posting = Posting("1", "Software Engineer", "Example Labs", "Tokyo", description,
                          "https://jobs.example.invalid/1", None, None)
        hit = Mock(direct=True, category="PERSON", start=description.index("Python"),
                   end=description.index("Python") + len("Python"))
        with patch("backend.api.job_discovery_workflow.scan", return_value=[hit]):
            self.assertEqual(posting_for_assessment(posting), (set(), "privacy_cleanup"))

    def test_unsafe_display_fields_and_sensitive_links_are_excluded(self):
        rows = [
            source_posting(1, "Software Engineer", "Example Labs", "Required: Use Python.",
                           location="staff@example.test"),
            source_posting(2, "Software Engineer", "Example Labs", "Required: Use Python.",
                           final_url="https://jobs.example.invalid/2?access_token=fixture-only-token"),
        ]
        with patch("backend.jobs.job_discovery.attempt_request", side_effect=lambda method, path, **kwargs:
                   self.source(method, path, **kwargs) if method == "GET" else {"data": rows}):
            _, shortlist = self.discover(self.prepare())
        self.assertEqual(shortlist["excluded"], 2)
        self.assertEqual(shortlist["rejected"]["privacy"], 2)
        self.assertEqual(shortlist["not_assessable"], [])
        self.assertEqual(shortlist["results"], [])
        self.nvidia.assert_not_called()

    def test_keyword_ranking_and_separate_roadmap_consent(self):
        with patch.dict(os.environ, {"CAREERFORGE_DEV_SINGLE_DISCOVERY_ASSESSMENT": "true"}):
            search, report = self.discover(self.prepare("keep"))
        self.assertEqual([(job["rank"], job["percentage"]) for job in report["results"]], [(1, 100), (2, 50)])
        self.assertEqual(report["results"][0]["url"], "https://jobs.example.invalid/2")
        self.assertNotIn("Alex", str(self.theirstack.call_args_list))
        self.assertNotIn("example.test", str(self.theirstack.call_args_list))
        snapshot = self.open_roadmap(search, report["results"][1])
        self.assertEqual(self.post("analyze", {**snapshot, "approval_token": "unapproved"}, ROADMAP).status_code, 403)
        self.assertEqual(self.post("analyze-covered", snapshot, ROADMAP).status_code, 403)
        self.nvidia.assert_not_called()
        with patch.dict(app.dependency_overrides, {require_application_user: lambda: UUID(int=2)}):
            self.assertEqual(self.post("prepare", snapshot, ROADMAP).status_code, 409)
        prepared = self.post("prepare", snapshot, ROADMAP).json()
        self.assertFalse(prepared["consent_covered"])
        self.assertNotIn("Alex", prepared["outgoing_text"])
        self.assertIn("Kubernetes", prepared["outgoing_text"])
        approved = self.post("approve", {**snapshot, "outgoing_text": prepared["outgoing_text"]}, ROADMAP)
        self.assertEqual(approved.status_code, 200)
        self.nvidia.assert_not_called()
        payload = {**snapshot, "approval_token": approved.json()["approval_token"]}
        roadmap = self.post("analyze", payload, ROADMAP)
        self.assertEqual(roadmap.status_code, 200, roadmap.text)
        self.assertEqual(roadmap.json(), self.roadmap_fixture("Kubernetes"))
        self.assertEqual(self.post("analyze", payload, ROADMAP).status_code, 403)
        self.nvidia.assert_called_once()

    def test_full_roadmap_store_does_not_block_search_and_open_is_owner_bound(self):
        from backend.api import resume_workflow

        store = resume_workflow.approvals
        keys = [store.create((), owner=USER) for _ in range(16)]
        search, report = self.discover(self.prepare("keep"))
        self.assertEqual(set(store.sessions), set(keys))
        job = report["results"][1]
        self.assertNotIn("session_id", job["roadmap"])
        selection = {"session_id": search["session_id"], "version": search["version"], "rank": job["rank"]}
        self.assertEqual(self.post("open-roadmap", selection).status_code, 429)
        with patch.dict(app.dependency_overrides, {require_application_user: lambda: UUID(int=2)}):
            self.assertEqual(self.post("open-roadmap", selection).status_code, 403)
        self.assertEqual(self.post("open-roadmap", {**selection, "rank": 3}).status_code, 404)
        self.assertEqual(self.post("open-roadmap", {**selection, "version": search["version"] + 1}).status_code, 409)
        self.nvidia.assert_not_called()

        store.close(keys[0], owner=USER)
        self.theirstack.reset_mock()
        snapshot = self.open_roadmap(search, job)
        self.assertEqual(self.open_roadmap(search, job), snapshot)
        self.assertEqual(len(store.sessions), 16)
        self.assertEqual(self.post("analyze", {**snapshot, "approval_token": "unapproved"}, ROADMAP).status_code, 403)
        self.nvidia.assert_not_called()
        self.theirstack.assert_not_called()

    def test_keyword_roadmap_keeps_only_relevant_certifications(self):
        plan = self.roadmap_fixture("Kubernetes")
        cert = "Certified Kubernetes Application Developer (CKAD)"
        plan["skills"][0]["optional_certification"] = cert
        self.nvidia.side_effect = None
        self.nvidia.return_value = completion(plan)
        for missing, expected in ((["Kubernetes"], cert), (["Python"], None)):
            with self.subTest(missing=missing):
                outgoing = skill_roadmap_snapshot("Software Engineer", "Example Labs", ["Git"], missing)
                self.assertEqual(generate_roadmap(outgoing, "fixture-key").skills[0].optional_certification, expected)

    def test_keyword_roadmap_personalizes_projects_for_gaps_and_full_matches(self):
        for missing in (["Kubernetes"], []):
            with self.subTest(missing=missing):
                matched = ["Python", "Git"]
                outgoing = skill_roadmap_snapshot("Junior Software Engineer", "Example Labs", matched, missing)
                plan = generate_roadmap(outgoing, "fixture-key")
                messages = self.nvidia.call_args.kwargs["json"]["messages"]
                prompt, sent = (message["content"] for message in messages)
                self.assertEqual(sent, outgoing)
                snapshot = json.loads(sent)
                self.assertEqual([item["requirement"] for item in snapshot["requirements"]], missing or matched)
                self.assertEqual(snapshot.get("demonstrated_context", []), matched if missing else [])
                for instruction in ("realistic portfolio project", "learning outcome", "deepen existing skills",
                                    "Build on skills mentioned in the resume", "Do not invent credentials",
                                    "Missing evidence does not mean", "Do not infer employer requirements"):
                    self.assertIn(instruction, prompt)
                topic = (missing or matched)[0]
                self.assertEqual(plan.projects[0].title, f"{topic} sandbox")
                self.assertEqual(plan.skills[0].name, topic)

    def test_invalid_keyword_roadmap_categories_are_rejected(self):
        from backend.ai.ai_service import AIAnalysisError

        self.nvidia.side_effect = None
        outgoing = skill_roadmap_snapshot("Software Engineer", "Example Labs", ["Python"], [])
        missing_project = self.roadmap_fixture("Python")
        missing_project["projects"] = []
        invented_cert = self.roadmap_fixture("Python")
        invented_cert["skills"][0]["optional_certification"] = "Invented Python Certification"
        for result in (missing_project, invented_cert):
            with self.subTest(result=result):
                self.nvidia.return_value = completion(result)
                with self.assertRaises(AIAnalysisError):
                    generate_roadmap(outgoing, "fixture-key")

    def test_disabled_signed_out_expired_and_no_supported_role(self):
        with patch.dict(app.dependency_overrides, clear=True):
            self.assertEqual(self.post("locations", {"country": "JP", "name": "Tokyo"}).status_code, 401)
        with patch.dict(os.environ, {"CAREERFORGE_JOB_DISCOVERY_LIVE": "false"}):
            self.assertEqual(self.post("locations", {"country": "JP", "name": "Tokyo"}).status_code, 503)
        self.theirstack.assert_not_called()
        preview = self.post("preview", {"extracted_text": "Interested in learning Python.", "privacy": "hide"}).json()
        review = {field: preview[field] for field in ("session_id", "version", "outgoing_text")}
        approval = self.post("approve-resume", review).json()
        self.now += 301
        self.assertEqual(self.post("analyze-resume", {**review, "approval_token": approval["approval_token"]}).status_code, 403)
        self.nvidia.assert_not_called()

    def test_transport_failure_reissues_single_use_approval_without_refunding_budget(self):
        prepared = self.prepare()
        review = {field: prepared[field] for field in ("session_id", "version", "outgoing_text")}
        place = self.post("locations", {"country": "JP", "name": "Tokyo"}).json()["locations"][0]
        analysis = prepared
        payload = {**review, "country": "JP", "location_id": place["id"], "location_seal": place["seal"],
                   **{key: analysis[key] for key in ("roles", "roles_seal", "experience_level", "search_titles")},
                   "approval_token": analysis["search_token"]}
        with patch.dict(os.environ, {"CAREERFORGE_DISCOVERY_CANDIDATES": "5",
                                    "CAREERFORGE_DISCOVERY_DAILY_CREDITS": "5"}), \
             patch("backend.jobs.job_discovery.attempt_request", side_effect=DiscoveryError("Fixture unavailable", "unavailable")) as provider:
            failure = self.post("search", payload)
            self.assertEqual(failure.status_code, 502)
            self.assertEqual(failure.headers["cache-control"], "no-store")
            self.assertEqual(failure.json()["detail"]["code"], "unavailable")
            self.assertEqual(self.post("search", payload).status_code, 403)
            token = failure.json()["detail"]["retry_token"]
            retry = self.post("search", {**payload, "approval_token": token})
            self.assertEqual(retry.json()["detail"]["code"], "local_budget")
            provider.assert_called_once()

    def test_exact_fictional_resume_falls_back_when_any_condition_is_missing(self):
        local = Request({"type": "http", "scheme": "http", "path": "/", "client": ("127.0.0.1", 12345),
                         "server": ("localhost", 8000), "headers": [], "query_string": b""})
        remote = Request({**local.scope, "client": ("192.0.2.1", 12345)})
        public_host = Request({**local.scope, "server": ("novinity.example", 8000)})
        text = job_discovery_workflow.fictional_resume_text()
        flags = {"CAREERFORGE_ENV": "development", "CAREERFORGE_DEV_CONTROLLED_JOB_SEARCH": "true",
                 "CAREERFORGE_DEV_EXACT_FICTIONAL_RESUME": "true"}
        with patch.dict(os.environ, flags), patch("backend.api.job_discovery_workflow.review_resume_text",
                                                return_value=Mock(redacted_text="protected")) as protect:
            for draft, privacy, request, demo in (
                (RESUME, "keep", local, False), (text + "\n", "keep", local, False),
                (text, "hide", local, False), (text, None, local, False),
                (text, "keep", remote, False), (text, "keep", public_host, False),
                (text, "keep", local, True),
            ):
                with self.subTest(privacy=privacy, demo=demo, host=request.url.hostname):
                    self.assertFalse(job_discovery_workflow.use_exact_fictional_resume(
                        draft, privacy, request, demo=demo,
                    ))
                    self.assertEqual(job_discovery_workflow.resume_for_local_matching(
                        draft, privacy, request, demo=demo,
                    ), "protected")
                    protect.assert_called_with(draft, initial_threshold=0.5, matching_context=True, detector="rules")
            for name, value in (("CAREERFORGE_ENV", "production"),
                                ("CAREERFORGE_ENV", ""),
                                ("CAREERFORGE_DEV_CONTROLLED_JOB_SEARCH", "false"),
                                ("CAREERFORGE_DEV_EXACT_FICTIONAL_RESUME", "false")):
                with self.subTest(name=name, value=value), patch.dict(os.environ, {name: value}):
                    self.assertFalse(job_discovery_workflow.use_exact_fictional_resume(
                        text, "keep", local, demo=False,
                    ))
                    self.assertEqual(job_discovery_workflow.resume_for_local_matching(
                        text, "keep", local, demo=False,
                    ), "protected")
            with patch("backend.api.job_discovery_workflow.fictional_resume_text", side_effect=FileNotFoundError):
                self.assertEqual(job_discovery_workflow.resume_for_local_matching(
                    text, "keep", local, demo=False,
                ), "protected")

    def test_unlimited_search_requires_explicit_loopback_development(self):
        with patch.dict(os.environ, {"CAREERFORGE_DEV_UNLIMITED_JOB_SEARCH": "true"}):
            for environment, host, client, enforced in (
                ("development", "localhost", "127.0.0.1", False),
                ("production", "localhost", "127.0.0.1", True),
                ("development", "localhost", "192.0.2.1", True),
                ("development", "example.invalid", "127.0.0.1", True),
            ):
                with self.subTest(environment=environment, host=host, client=client), \
                     patch.dict(os.environ, {"CAREERFORGE_ENV": environment}):
                    request = Request({"type": "http", "path": "/", "headers": [(b"host", host.encode())],
                                       "client": (client, 12345)})
                    cache = PublicPostingCache(clock=lambda: self.now)
                    cache.credit_ledger = Mock()
                    cache.credit_ledger.reserve.return_value = False
                    enforce = job_discovery_workflow.enforce_search_credit_budget(request)
                    self.assertEqual(enforce, enforced)
                    with patch("backend.jobs.job_discovery.attempt_request", return_value={"data": []}) as provider:
                        if enforced:
                            with self.assertRaisesRegex(DiscoveryError, "budget"):
                                cache.search("JP", 1, ["software engineer"], enforce_credit_budget=enforce)
                            provider.assert_not_called()
                            cache.credit_ledger.reserve.assert_called_once_with(4, 8)
                        else:
                            cache.search("JP", 1, ["software engineer"], enforce_credit_budget=enforce)
                            cache.search("JP", 2, ["software engineer"], enforce_credit_budget=enforce)
                            self.assertTrue(cache.search(
                                "JP", 2, ["software engineer"], enforce_credit_budget=enforce,
                            )[1])
                            self.assertEqual(provider.call_count, 2)
                            cache.credit_ledger.reserve.assert_not_called()
    def test_controlled_search_uses_one_title_and_respects_existing_reservation(self):
        with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 12345)) as local, \
             patch.dict(os.environ, {"CAREERFORGE_DEV_CONTROLLED_JOB_SEARCH": "true",
                                     "CAREERFORGE_ENV": "development",
                                     "CAREERFORGE_DEV_EXACT_FICTIONAL_RESUME": "true",
                                     "CAREERFORGE_DISCOVERY_CANDIDATES": "5",
                                     "CAREERFORGE_DISCOVERY_DAILY_CREDITS": "5",
                                     "THEIRSTACK_API_KEY": "fixture-private"}):
            def post(action, body):
                return local.post(BASE + action, json=body)

            place = post("locations", {"country": "JP", "name": "Tokyo"}).json()["locations"][0]
            self.assertEqual(place["id"], 1850147)
            pdf = Path(__file__).parent / "fixtures" / "novinity-fictional-junior-software-engineer.pdf"
            extracted = local.post("/resume/extract", files={"file": (pdf.name, pdf.read_bytes(), "application/pdf")})
            self.assertEqual(extracted.status_code, 200)
            original = extracted.json()["extracted_text"]
            expected_skills = skill_keywords(original, resume=True)
            self.assertEqual(len(expected_skills), 14)
            self.assertIn("Linux", expected_skills)
            with patch.dict(app.dependency_overrides, clear=True):
                anonymous = post("preview", {"privacy": "keep", "extracted_text": original})
                self.assertEqual(anonymous.status_code, 401)

            def prepare_payload():
                preview = post("preview", {"privacy": "keep", "extracted_text": original})
                self.assertEqual(preview.status_code, 200)
                body = preview.json()
                self.assertEqual(body["candidate_limit"], 3)
                self.assertEqual(body["search_titles"], ["junior software engineer"])
                self.assertEqual(body["outgoing_text"], original)
                return {**{key: body[key] for key in ("session_id", "version", "outgoing_text", "roles",
                                                      "roles_seal", "experience_level", "search_titles")},
                        "country": "JP", "location_id": place["id"], "location_seal": place["seal"],
                        "approval_token": body["search_token"]}

            cache = job_discovery_workflow.cache
            cache.reserved.append((self.now, 3))
            payload = prepare_payload()
            self.assertEqual(post("search", {**payload, "location_id": 1850144}).status_code, 409)
            blocked = post("search", payload)
            self.assertEqual(blocked.json()["detail"]["code"], "local_budget")
            self.theirstack.assert_not_called()
            self.assertEqual(list(cache.reserved), [(self.now, 3)])


            self.now += 86400  # Simulate the normal expiry of the earlier reservation.
            description = "Required: Python and Linux.\nRecruiter: Taylor Example\nEmail: hiring@example.test"
            hit = Mock(direct=True, category="PERSON", start=description.index("Linux"),
                       end=description.index("Linux") + len("Linux"))
            rows = [
                source_posting(1, "Junior Software Engineer", "Example Labs", description),
                source_posting(2, "Junior Software Engineer", "Example Labs", "Required: Python and Kubernetes."),
                source_posting(3, "Junior Software Engineer", "Example Labs", "Required: Rust and Kubernetes."),
            ]
            self.theirstack.side_effect = attempt_request
            reply = Mock(status_code=200)
            reply.json.return_value = {"data": rows}
            posting = Posting("1", "Junior Software Engineer", "Example Labs", "Tokyo", description,
                              "https://jobs.example.invalid/1", None, None)
            with patch("backend.api.job_discovery_workflow.scan", return_value=[hit]):
                self.assertEqual(posting_for_assessment(posting), (set(), "privacy_cleanup"))
                unsafe = Posting("2", posting.title, posting.company, posting.location,
                                 description + "\n<script>alert(1)</script>", posting.url, None, None)
                self.assertEqual(posting_for_assessment(unsafe, use_original=True), (set(), "assessment_safety"))
            with patch.object(requests.Session, "request", return_value=reply) as transport, \
                 patch("backend.api.job_discovery_workflow.posting_without_contact_lines") as cleanup, \
                 patch("backend.api.job_discovery_workflow.scan") as scan, \
                 patch("backend.api.job_discovery_workflow.skill_keywords", wraps=skill_keywords) as extract:
                payload = prepare_payload()
                self.assertEqual(post("search", {**payload, "outgoing_text": original + "\n"}).status_code, 409)
                transport.assert_not_called()
                response = post("search", payload)
                self.assertEqual(response.status_code, 200)
                cleanup.assert_not_called()
                self.assertTrue(all(call.args[0] in {"Junior Software Engineer", "Example Labs", "Tokyo, Japan"}
                                    for call in scan.call_args_list))
                resume_calls = [call for call in extract.call_args_list if call.kwargs.get("resume")]
                self.assertEqual(len(resume_calls), 2)
                for call in resume_calls:
                    self.assertEqual(call.args, (original,))
                    self.assertEqual(skill_keywords(*call.args, **call.kwargs), expected_skills)
                transport.assert_called_once()
                self.assertEqual(transport.call_args.args, ("POST", "https://api.theirstack.com/v1/jobs/search"))
                self.assertEqual(transport.call_args.kwargs["timeout"], (5, 60))
                self.assertEqual(transport.call_args.kwargs["json"], {
                    "job_country_code_or": ["JP"], "job_location_or": [{"id": 1850147}],
                    "job_title_or": ["junior software engineer"], "limit": 3,
                    "posted_at_max_age_days": 30, "page": 0, "include_total_results": False,
                })
            scored = response.json()["results"]
            self.assertEqual([job["percentage"] for job in scored], [100, 50, 0])
            self.assertEqual(scored[0]["matched_skills"], ["Linux", "Python"])
            self.assertEqual((scored[1]["matched_skills"], scored[1]["missing_skills"]), (["Python"], ["Kubernetes"]))
            self.assertEqual(list(cache.reserved), [(self.now, 3)])
            self.theirstack.assert_called_once()
            self.nvidia.assert_not_called()
            snapshot = self.open_roadmap(payload, scored[0])
            prepared = self.post("prepare", snapshot, ROADMAP).json()
            exact = prepared["outgoing_text"]
            self.assertEqual(exact, skill_roadmap_snapshot(
                "Junior Software Engineer", "Example Labs", ["Linux", "Python"], [],
            ))
            self.assertFalse(prepared["consent_covered"])
            self.assertEqual(self.post("analyze", {
                **snapshot, "approval_token": "unapproved",
            }, ROADMAP).status_code, 403)
            approved = self.post("approve", {**snapshot, "outgoing_text": exact}, ROADMAP)
            self.assertEqual(approved.status_code, 200)
            self.nvidia.assert_not_called()
            generation = {**snapshot, "approval_token": approved.json()["approval_token"]}
            self.assertEqual(self.post("analyze", generation, ROADMAP).status_code, 200)
            self.assertEqual(self.post("analyze", generation, ROADMAP).status_code, 403)
            self.nvidia.assert_called_once()
            self.assertEqual(self.nvidia.call_args.kwargs["json"]["messages"][1]["content"], exact)

    def test_local_demo_ranks_the_fictional_pdf_without_provider_or_roadmap_approval(self):
        pdf = Path(__file__).parent / "fixtures" / "novinity-fictional-junior-software-engineer.pdf"
        with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 12345)) as local, \
             patch.dict(os.environ, {"CAREERFORGE_DEV_JOB_DEMO": "false",
                                     "CAREERFORGE_DEV_CONTROLLED_JOB_SEARCH": "true",
                                     "CAREERFORGE_JOB_DISCOVERY_LIVE": "false"}):
            def demo(action, body):
                return local.post(BASE + action + "?demo=true", json=body)

            self.assertEqual(demo("locations", {"country": "JP"}).status_code, 404)
            with patch.dict(os.environ, {"CAREERFORGE_DEV_JOB_DEMO": "true"}):
                self.assertEqual(self.client.post(BASE + "locations?demo=true", json={"country": "JP"}).status_code, 404)
                with patch.dict(app.dependency_overrides, clear=True):
                    self.assertEqual(demo("locations", {"country": "JP"}).status_code, 401)
                tokyo = demo("locations", {"country": "JP"}).json()["locations"][0]
                upload = local.post("/resume/extract", files={"file": (pdf.name, pdf.read_bytes(), "application/pdf")})
                preview = demo("preview", {"privacy": "hide", "extracted_text": upload.json()["extracted_text"]}).json()
                payload = {key: preview[key] for key in ("session_id", "version", "outgoing_text", "roles",
                                                         "roles_seal", "experience_level", "search_titles")}
                payload.update(country="JP", location_id=tokyo["id"], location_seal=tokyo["seal"],
                               approval_token=preview["search_token"])
                with patch.dict(os.environ, {"CAREERFORGE_JOB_DISCOVERY_LIVE": "true"}):
                    self.assertEqual(local.post(BASE + "search", json=payload).status_code, 409)
                    review = {key: payload[key] for key in ("session_id", "version", "outgoing_text")}
                    self.assertEqual(local.post(BASE + "approve-resume", json=review).status_code, 410)
                result = demo("search", payload)
                self.assertEqual(result.status_code, 200)
                report = result.json()
                self.assertTrue(report["demo"])
                self.assertEqual([(job["rank"], job["percentage"]) for job in report["results"]],
                                 [(1, 100), (2, 50), (3, 0)])
                self.assertEqual(report["results"][1]["missing_skills"], ["Docker", "Redis"])
                self.assertTrue(all(not job["url"] and "session_id" not in job["roadmap"] for job in report["results"]))
                self.assertEqual(demo("search", payload).status_code, 403)
        self.theirstack.assert_not_called()
        self.nvidia.assert_not_called()

    def test_startup_registers_authenticated_location_route(self):
        with patch.dict(os.environ, {"CAREERFORGE_JOB_DISCOVERY_LIVE": "false"}):
            with patch.dict(app.dependency_overrides, clear=True):
                schema = self.client.get("/openapi.json")
                self.assertEqual(schema.status_code, 200)
                self.assertIn("post", schema.json()["paths"]["/resume/workflow/discovery/locations"])
                self.assertEqual(self.post("locations", {"country": "JP", "name": "", "offset": 0}).status_code, 401)
        self.theirstack.assert_not_called()
        self.nvidia.assert_not_called()

    def test_isolated_demo_roadmap_uses_fixed_fictional_snapshot_and_normal_consent(self):
        selection = {"job_id": "demo-api"}
        settings = {"CAREERFORGE_DEV_JOB_DEMO": "true", "CAREERFORGE_JOB_DISCOVERY_LIVE": "false",
                    "CAREERFORGE_DEV_DEMO_NVIDIA_ROADMAP": "false"}
        with patch.dict(os.environ, settings), TestClient(
            app, base_url="http://localhost:8003", client=("127.0.0.1", 12345),
        ) as local:
            def demo(action, body, *, ai=False):
                return local.post(BASE + action + ("?demo=true&demo_nvidia=true" if ai else "?demo=true"), json=body)

            place = demo("locations", {"country": "JP"}).json()["locations"][0]
            preview = demo("preview", {
                "extracted_text": "Skills: Python, PostgreSQL.\nEmail: private-fixture@example.test", "privacy": "keep",
            }).json()
            payload = {key: preview[key] for key in ("session_id", "version", "outgoing_text", "roles",
                                                     "roles_seal", "experience_level", "search_titles")}
            payload.update(country="JP", location_id=place["id"], location_seal=place["seal"],
                           approval_token=preview["search_token"])
            self.assertEqual(demo("search", payload, ai=True).status_code, 404)
            self.assertEqual(demo("demo-roadmap", selection).status_code, 404)
            with patch.dict(os.environ, {"CAREERFORGE_DEV_DEMO_NVIDIA_ROADMAP": "true"}):
                with TestClient(app, base_url="http://localhost:8000", client=("127.0.0.1", 12345)) as normal:
                    self.assertEqual(normal.post(BASE + "search?demo=true&demo_nvidia=true", json=payload).status_code, 404)
                    self.assertEqual(normal.post(BASE + "demo-roadmap?demo=true", json=selection).status_code, 404)
                with patch.dict(app.dependency_overrides, clear=True):
                    self.assertEqual(demo("search", payload, ai=True).status_code, 401)
                    self.assertEqual(demo("demo-roadmap", selection).status_code, 401)
                result = demo("search", payload, ai=True)
                self.assertEqual(result.status_code, 200)
                self.assertTrue(all("session_id" not in job["roadmap"] for job in result.json()["results"]))
                self.assertEqual(demo("demo-roadmap", {"job_id": "unknown"}).status_code, 422)
                self.assertEqual(demo("demo-roadmap", {**selection, "outgoing_text": RESUME}).status_code, 422)
                expected = (
                    ("demo-web", "Junior Software Engineer", "Fictional Cedar Labs", ["Git", "JavaScript", "React"], []),
                    ("demo-api", "Junior Backend Developer", "Fictional Lantern Systems",
                     ["Python", "PostgreSQL"], ["Docker", "Redis"]),
                    ("demo-platform", "Graduate Software Developer", "Fictional Orbit Studio", [], ["Kubernetes", "Rust"]),
                )
                for job_id, title, company, matched, missing in expected:
                    with self.subTest(job_id=job_id):
                        opened = demo("demo-roadmap", {"job_id": job_id})
                        self.assertEqual(opened.status_code, 200)
                        self.assertEqual(opened.headers["cache-control"], "no-store")
                        snapshot = opened.json()
                        with patch.dict(app.dependency_overrides, {require_application_user: lambda: UUID(int=2)}):
                            self.assertEqual(local.post(ROADMAP + "prepare", json=snapshot).status_code, 409)
                        exact = skill_roadmap_snapshot(title, company, matched, missing)
                        self.assertEqual(local.post(ROADMAP + "prepare", json=snapshot).json(),
                                         {"outgoing_text": exact, "consent_covered": False})
                        self.assertEqual(local.post(ROADMAP + "analyze-covered", json=snapshot).status_code, 403)
                        self.assertEqual(local.post(
                            ROADMAP + "approve", json={**snapshot, "outgoing_text": exact + " "},
                        ).status_code, 409)
                        self.nvidia.assert_not_called()
                        approved = local.post(ROADMAP + "approve", json={**snapshot, "outgoing_text": exact}).json()
                        generation = {**snapshot, "approval_token": approved["approval_token"]}
                        self.assertEqual(local.post(ROADMAP + "analyze", json=generation).status_code, 200)
                        self.assertEqual(local.post(ROADMAP + "analyze", json=generation).status_code, 403)
                        self.nvidia.assert_called_once()
                        self.assertEqual(self.nvidia.call_args.kwargs["json"]["messages"][-1]["content"], exact)
                        self.nvidia.reset_mock()
        self.theirstack.assert_not_called()

    def test_local_tokyo_fixture_issues_user_bound_seals_without_live_discovery(self):
        self.env.update(CAREERFORGE_JOB_DISCOVERY_LIVE="false", CAREERFORGE_DEV_TOKYO_LOCATIONS="true")
        path = "/resume/workflow/discovery/"
        query = {"country": "JP", "name": "Tokyo"}
        self.assertEqual(self.post("locations", query).status_code, 503)
        with TestClient(app, client=("127.0.0.1", 12345)) as local:
            browse = local.post(path + "locations", json={"country": "JP"})
            self.assertEqual(browse.status_code, 200)
            data = browse.json()
            self.assertIsNone(data["next_offset"])
            self.assertEqual([place["id"] for place in data["locations"]], [1850147, 1850144])
            first = local.post(path + "locations", json=query).json()
            self.assertEqual(first, data)
            self.assertEqual(local.post(path + "locations", json={**query, "country": "US"}).json()["locations"], [])
            with patch.dict(app.dependency_overrides, {require_application_user: lambda: UUID(int=2)}):
                second = local.post(path + "locations", json=query).json()
            self.assertRegex(first["locations"][0]["seal"], r"^[0-9a-f]{64}$")
            self.assertNotEqual(first["locations"][0]["seal"], second["locations"][0]["seal"])
            with patch.dict(app.dependency_overrides, clear=True):
                self.assertEqual(local.post(path + "locations", json=query).status_code, 401)
            self.assertEqual(self.post("preview", {"extracted_text": RESUME, "privacy": "hide"}).status_code, 503)
            for privacy in ("hide", "keep"):
                preview = local.post(path + "preview", json={"extracted_text": RESUME, "privacy": privacy})
                self.assertEqual(preview.status_code, 200)
                self.assertEqual(preview.headers["Cache-Control"], "no-store")
                review = preview.json()
                self.assertTrue(review["preview_only"])
                self.assertIsNone(review["search_token"])
                self.assertIsNone(review["roles_seal"])
                self.assertIn(EVIDENCE, review["outgoing_text"])
                if privacy == "hide":
                    self.assertNotIn("alex@example.test", review["outgoing_text"])
                else:
                    self.assertEqual(review["outgoing_text"], RESUME)
                with patch.dict(app.dependency_overrides, {require_application_user: lambda: UUID(int=2)}):
                    self.assertEqual(local.post(path + "close", json={"session_id": review["session_id"]}).status_code, 204)
                from backend.api.job_discovery_workflow import reviews
                self.assertEqual(reviews.sessions[review["session_id"]].owner, USER)
                self.assertFalse(reviews.sessions[review["session_id"]].approvals)
                self.assertEqual(local.post(path + "close", json={"session_id": review["session_id"]}).status_code, 204)
                self.assertNotIn(review["session_id"], reviews.sessions)
        self.theirstack.assert_not_called()
        self.nvidia.assert_not_called()


class DiscoveryDataTests(unittest.TestCase):
    def test_cache_and_credit_reservation_including_provider_failures(self):
        now = 100
        cache = PublicPostingCache(clock=lambda: now)
        with patch.dict(os.environ, {"CAREERFORGE_DISCOVERY_CANDIDATES": "2", "CAREERFORGE_DISCOVERY_DAILY_CREDITS": "4"}), \
             patch("backend.jobs.job_discovery.attempt_request", side_effect=[{"data": []}, DiscoveryError("Fixture failure")]) as call:
            self.assertEqual(cache.search("JP", 1, ["software engineer"]), (((), 0), False))
            self.assertEqual(cache.search("JP", 1, ["software engineer"]), (((), 0), True))
            with self.assertRaisesRegex(DiscoveryError, "Fixture failure"):
                cache.search("JP", 2, ["software engineer"])
            with self.assertRaisesRegex(DiscoveryError, "budget"):
                cache.search("JP", 3, ["software engineer"])
            self.assertEqual(call.call_count, 2)

    def test_slow_search_does_not_block_other_queries_and_reserves_once_per_search(self):
        started, release, joined = Event(), Event(), Event()
        cache = PublicPostingCache()
        cache.credit_ledger = None
        roles = ["software engineer"]

        class ObservedFuture(Future):
            def result(self, timeout=None):
                joined.set()
                return super().result(timeout)

        def provider(method, _path, **kwargs):
            if method == "GET":
                return [{"id": 10, "country_code": "JP", "display_name": "Fixture City"}]
            if kwargs["json"]["job_location_or"][0]["id"] == 2:
                started.set()
                self.assertTrue(release.wait(5))
            return {"data": []}

        with patch("backend.jobs.job_discovery.configured_limit", return_value=(2, 6)), \
             patch("backend.jobs.job_discovery.attempt_request", side_effect=provider) as call, \
             patch("backend.jobs.job_discovery.Future", ObservedFuture), ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(cache.search("JP", 1, roles), (((), 0), False))
            slow = pool.submit(cache.search, "JP", 2, roles)
            try:
                self.assertTrue(started.wait(2))
                duplicate = pool.submit(cache.search, "JP", 2, roles)
                self.assertTrue(joined.wait(2))
                hit = pool.submit(cache.search, "JP", 1, roles)
                lookup = pool.submit(cache.locations, "JP", "Fixture")
                unrelated = pool.submit(cache.search, "JP", 3, roles)
                self.assertEqual(hit.result(timeout=2), (((), 0), True))
                self.assertEqual(lookup.result(timeout=2), ([{"id": 10, "label": "Fixture City"}], None))
                self.assertEqual(unrelated.result(timeout=2), (((), 0), False))
                with self.assertRaisesRegex(DiscoveryError, "budget"):
                    cache.search("JP", 4, roles)
                self.assertEqual(call.call_count, 4)
            finally:
                release.set()
            self.assertEqual(slow.result(timeout=2), (((), 0), False))
            self.assertEqual(duplicate.result(timeout=2), (((), 0), True))
            self.assertEqual(sum(units for _, units in cache.reserved), 6)

    def test_identical_location_requests_share_failure_and_explicit_retry(self):
        started, release, joined = Event(), Event(), Event()
        cache = PublicPostingCache()

        class ObservedFuture(Future):
            def result(self, timeout=None):
                joined.set()
                return super().result(timeout)

        def fail(*args, **kwargs):
            started.set()
            self.assertTrue(release.wait(5))
            raise DiscoveryError("Fixture timeout", "unavailable")

        with patch("backend.jobs.job_discovery.attempt_request", side_effect=fail) as call, \
             patch("backend.jobs.job_discovery.Future", ObservedFuture), ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(cache.locations, "JP", "Fixture")
            try:
                self.assertTrue(started.wait(2))
                second = pool.submit(cache.locations, "JP", "fixture")
                self.assertTrue(joined.wait(2))
            finally:
                release.set()
            for request in (first, second):
                with self.assertRaisesRegex(DiscoveryError, "Fixture timeout") as error:
                    request.result(timeout=2)
                self.assertEqual(error.exception.code, "unavailable")
            self.assertEqual(call.call_count, 1)
            self.assertEqual(len(cache.location_attempts), 1)

            call.side_effect = None
            call.return_value = {"items": []}
            self.assertEqual(cache.locations("JP", "Fixture"), ([], None))
            self.assertEqual(cache.locations("JP", "fixture"), ([], None))
            self.assertEqual(call.call_count, 2)

    def test_country_browse_and_search_use_paged_location_catalog(self):
        cache = PublicPostingCache()
        cities = [{"id": i + 1, "display_name": f"City {i}", "country_code": "BR"}
                  for i in range(LOCATION_PAGE_SIZE)]
        with patch("backend.jobs.job_discovery.attempt_request", side_effect=[cities, {"items": []}, cities[:1]]) as request:
            places, next_offset = cache.locations("BR")
            self.assertEqual(len(places), LOCATION_PAGE_SIZE)
            self.assertEqual(next_offset, LOCATION_PAGE_SIZE)
            self.assertNotIn("name", request.call_args.kwargs["params"])
            self.assertEqual(request.call_args.kwargs["params"]["country_code"], "BR")
            self.assertEqual(cache.locations("BR"), (places, next_offset))
            self.assertEqual(request.call_count, 1)
            self.assertEqual(cache.locations("BR", offset=next_offset), ([], None))
            self.assertEqual(request.call_args.kwargs["params"]["offset"], next_offset)
            self.assertEqual(cache.locations("BR", "São")[0], places[:1])
            self.assertEqual(request.call_args.kwargs["params"]["name"], "São")

    def test_only_safe_current_unique_postings_are_used(self):
        job = source_posting(1, "Software Engineer", "Example Labs", "Required: Build an API.")
        data = [
            job, {**job, "id": 2, "final_url": job["final_url"] + "?utm_source=test"},
            {**job, "id": 3, "closed_at": "2026-11-21"},
            {**job, "id": 4, "final_url": "javascript:alert(1)"},
            {**job, "id": 5, "country_code": "US"},
        ]
        self.assertEqual([posting.id for posting in parse_postings(data, "JP")], ["1"])

    def test_roles_use_asserted_skills_or_actions_and_ignore_aspirations(self):
        self.assertEqual(search_roles("Aspiring DevOps engineer. No professional software development experience."), [])
        self.assertEqual(search_roles("Built a dashboard using Tableau, but want to learn Terraform."), ["data analyst"])
        self.assertEqual(search_roles("Skills\nPython, React\nInterests\nKubernetes"), ["software engineer"])
        self.assertEqual(search_roles("B.S. in Computer Science"), ["software engineer"])
        self.assertEqual(search_roles("Interested in pursuing a degree in computer science."), [])
        self.assertEqual(search_experience_level("Worked as a lead volunteer coordinator."), "early_career")
        self.assertEqual(search_experience_level("No years of professional experience. Skills: Python."), "unspecified")
        self.assertEqual(search_experience_level("5 years of professional experience."), "experienced")
        fixture = Path(__file__).parent / "fixtures" / "mock-discovery-resume.txt"
        self.assertEqual(search_experience_level(fixture.read_text()), "early_career")

    def test_only_job_search_has_a_longer_read_timeout(self):
        cases = (("POST", "/v1/jobs/search", (5, 60)), ("GET", "/v0/catalog/locations", (5, 15)))
        for method, path, timeout in cases:
            with self.subTest(path=path), patch.dict(os.environ, {"THEIRSTACK_API_KEY": "fixture-private"}), \
                 patch.object(requests.Session, "request", return_value=Mock(status_code=200)) as request:
                attempt_request(method, path)
                request.assert_called_once()
                self.assertEqual(request.call_args.kwargs["timeout"], timeout)

    def test_transport_errors_are_generic_and_never_retried(self):
        for status in (401, 402, 429, 500):
            with self.subTest(status=status), patch.dict(os.environ, {"THEIRSTACK_API_KEY": "fixture-private"}), \
                 patch.object(requests.Session, "request", return_value=Mock(status_code=status)) as request:
                with self.assertRaises(DiscoveryError) as error:
                    attempt_request("POST", "/v1/jobs/search", json={"limit": 2})
                self.assertNotIn("fixture-private", str(error.exception))
                request.assert_called_once()
                self.assertFalse(request.call_args.kwargs["allow_redirects"])

    def test_transport_logs_exception_type_without_exception_text(self):
        for exception in (requests.ConnectTimeout, requests.ReadTimeout, requests.ConnectionError):
            with self.subTest(exception=exception.__name__), \
                 patch.dict(os.environ, {"THEIRSTACK_API_KEY": "fixture-private"}), \
                 patch.object(requests.Session, "request", side_effect=exception("sensitive fixture")) as request, \
                 self.assertLogs("uvicorn.error", level="WARNING") as logs:
                with self.assertRaises(DiscoveryError) as error:
                    attempt_request("POST", "/v1/jobs/search", json={"limit": 2})
                self.assertEqual(error.exception.code, "unavailable")
                self.assertIn(exception.__name__, logs.output[0])
                self.assertNotIn("sensitive fixture", logs.output[0])
                request.assert_called_once()

    def test_technical_language_context_preserves_real_contact_detection(self):
        for name, terms in (
            ("fictional-senior-full-stack", {"Java", "C++"}),
            ("fictional-graduate-software", {"Scala"}),
        ):
            path = Path(__file__).parent / "fixtures" / "employer_job_descriptions" / f"{name}.md"
            text = path.read_text(encoding="utf-8").split("\n---\n", 1)[1]
            results = analyze(text, matching_context=True).detected_items
            for term in terms:
                start = text.index(term)
                self.assertFalse(any(item.start < start + len(term) and item.end > start for item in results),
                                 f"{term} should remain intact in {name}")
        restricted = "Name: Alex Morgan\nEmail: alex@example.test\nPhone: (415) 555-0134\nAddress: 42 Fiction Lane"
        review = analyze(restricted, matching_context=True)
        self.assertTrue({"PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER", "ADDRESS"}.issubset(
            {item.category for item in review.detected_items}))
        self.assertEqual(search_roles("Managed warehouse operations."), ["logistics coordinator"])
