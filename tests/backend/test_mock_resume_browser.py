import unittest
from pathlib import Path

import pymupdf
import requests
from fastapi.testclient import TestClient

from backend.api.app import app as production_app
from tests.backend.mock_job_comparison import FICTIONAL_JOB, MOCK_COMPARISON, STRONG_JOB
from tests.backend.mock_resume_analysis import FICTIONAL_RESUME, MOCK_ANALYSIS
from tests.backend.serve_mock_resume_analysis import (
    MATCHING_JOB, MOCK_PREFIX, TAXI_DATA_QUOTE, create_mock_app,
)


class MockResumeBrowserTests(unittest.TestCase):
    def test_mock_browser_browses_japan_without_a_search_term(self):
        path = f"{MOCK_PREFIX}/resume/workflow/discovery/locations"
        payload = {"country": "JP", "name": "", "offset": 0}
        with TestClient(create_mock_app()) as client:
            self.assertEqual(client.post(path, json=payload).status_code, 401)
            response = client.post(path, json=payload, headers={"Authorization": "Bearer careerforge-local-demo"})
            self.assertEqual(response.status_code, 200, response.text)
            page = response.json()
            self.assertIsNone(page["next_offset"])
            tokyo = next(place for place in page["locations"] if place["label"] == "Tokyo, Japan")
            self.assertEqual(tokyo["id"], 1850147)
            self.assertTrue(tokyo["seal"])

    def test_only_the_mock_app_exposes_the_ready_check(self):
        self.assertEqual(TestClient(production_app).get(f"{MOCK_PREFIX}/ready").status_code, 404)

    def test_distinct_mock_searches_do_not_reserve_provider_credits(self):
        with TestClient(create_mock_app()) as client:
            def post(action, payload):
                response = client.post(f"{MOCK_PREFIX}/resume/workflow/discovery/{action}", json=payload,
                                       headers={"Authorization": "Bearer careerforge-local-demo"})
                self.assertEqual(response.status_code, 200, response.text)
                return response.json()

            locations = post("locations", {"country": "JP"})["locations"]
            self.assertGreaterEqual(len(locations), 3)
            for location in locations:
                prepared = post("preview", {"extracted_text": FICTIONAL_RESUME, "privacy": "hide"})
                search = post("search", {
                    **{key: prepared[key] for key in ("session_id", "version", "outgoing_text", "roles", "roles_seal", "experience_level", "search_titles")},
                    "approval_token": prepared["search_token"], "country": "JP",
                    "location_id": location["id"], "location_seal": location["seal"],
                })
                self.assertFalse(search["cached"])
                self.assertTrue(search["results"])
                self.assertEqual({job["location"] for job in search["results"]}, {location["label"]})

    def test_mock_app_runs_real_workflow_with_no_external_transport(self):
        with TestClient(create_mock_app()) as client:
            self.assertEqual(client.get(f"{MOCK_PREFIX}/ready").json(), {"mode": "careerforge-resume-mock-v2"})
            self.assertEqual(client.get(f"{MOCK_PREFIX}/applications").json(), [])
            self.assertEqual(client.post("/resume/workflow/analyze", json={}).status_code, 404)
            self.assertEqual(client.post(f"{MOCK_PREFIX}/applications", json={}).status_code, 405)
            with self.assertRaisesRegex(AssertionError, "External HTTP is blocked"):
                requests.Session().get("https://integrate.api.nvidia.com/")

            with pymupdf.open() as pdf:
                pdf.new_page().insert_text((72, 72), FICTIONAL_RESUME)
                uploaded = client.post(f"{MOCK_PREFIX}/resume/extract", files={
                    "file": ("fictional.pdf", pdf.tobytes(), "application/pdf"),
                }, headers={"Authorization": "Bearer careerforge-local-demo"})
            self.assertEqual(uploaded.status_code, 200, uploaded.text)

            def post(action, payload):
                return client.post(f"{MOCK_PREFIX}/resume/workflow/{action}", json=payload,
                                   headers={"Authorization": "Bearer careerforge-local-demo"})

            started = post("start", {"extracted_text": uploaded.json()["extracted_text"]})
            self.assertEqual(started.status_code, 200, started.text)
            review = started.json()
            base = {"session_id": review["session_id"], "version": review["version"]}
            preview = post("preview", {**base, "working_text": review["redacted_text"]})
            self.assertEqual(preview.status_code, 200, preview.text)
            payload = {**base, "outgoing_text": preview.json()["outgoing_text"]}
            self.assertNotIn("avery@example.com", payload["outgoing_text"])
            self.assertEqual(post("analyze", payload).status_code, 422)
            approved = post("approve", payload)
            self.assertEqual(approved.status_code, 200, approved.text)
            payload["approval_token"] = approved.json()["approval_token"]
            self.assertEqual(post("analyze", payload).json(), MOCK_ANALYSIS)
            self.assertEqual(post("analyze", payload).status_code, 403)
            self.assertEqual(post("compare", {**payload, "job": FICTIONAL_JOB}).status_code, 403)
            fresh = post("approve", {key: value for key, value in payload.items() if key != "approval_token"})
            self.assertEqual(fresh.status_code, 200, fresh.text)
            comparison = post("compare", {
                **payload, "job": FICTIONAL_JOB, "approval_token": fresh.json()["approval_token"],
            })
            self.assertEqual(comparison.status_code, 200, comparison.text)
            self.assertEqual(comparison.json(), MOCK_COMPARISON)
            fresh = post("approve", {key: value for key, value in payload.items() if key != "approval_token"})
            self.assertEqual(fresh.status_code, 200, fresh.text)
            strong = post("compare", {
                **payload, "job": STRONG_JOB, "approval_token": fresh.json()["approval_token"],
            })
            self.assertEqual(strong.status_code, 200, strong.text)
            self.assertEqual(strong.json()["assessment"]["category"], "strong_match")
            self.assertEqual(strong.json()["learning_roadmap"], [])

            matching_payload = {**base, "outgoing_text": preview.json()["outgoing_text"], "job": MATCHING_JOB}
            matching_approval = post("matching/approve", matching_payload)
            self.assertEqual(matching_approval.status_code, 200, matching_approval.text)
            approved_match = {**matching_payload, "approval_token": matching_approval.json()["approval_token"]}
            matching = post("matching/analyze", approved_match)
            self.assertEqual(matching.status_code, 200, matching.text)
            self.assertEqual(matching.json()["assessment"], {
                "category": "strong_match", "percentage": 100, "fully_demonstrated": 1, "total_mandatory": 1,
            })
            self.assertEqual(post("matching/analyze", approved_match).status_code, 403)

            snapshot = {**base, "snapshot_id": matching.json()["roadmap_snapshot_id"]}
            roadmap_preview = post("matching/roadmap/preview", snapshot)
            self.assertEqual(roadmap_preview.status_code, 200)
            roadmap_approval = post("matching/roadmap/approve", {**snapshot, **roadmap_preview.json()})
            self.assertEqual(roadmap_approval.status_code, 200)
            roadmap = post("matching/roadmap/analyze", {
                **snapshot, "approval_token": roadmap_approval.json()["approval_token"],
            })
            self.assertEqual(roadmap.status_code, 200, roadmap.text)
            self.assertEqual(len(roadmap.json()["steps"]), 3)

            prepared = post("discovery/preview", {"privacy": "hide", "extracted_text": uploaded.json()["extracted_text"]})
            self.assertEqual(prepared.status_code, 200, prepared.text)
            prepared = prepared.json()
            place = post("discovery/locations", {"country": "JP", "name": "Tokyo"}).json()["locations"][0]
            base = {field: prepared[field] for field in ("session_id", "version", "outgoing_text")}
            discovered = post("discovery/search", {
                **base, "country": "JP", "location_id": place["id"], "location_seal": place["seal"],
                "roles": prepared["roles"], "roles_seal": prepared["roles_seal"], "experience_level": prepared["experience_level"],
                "approval_token": prepared["search_token"], "search_titles": prepared["search_titles"],
            })
            self.assertEqual(discovered.status_code, 200, discovered.text)
            report = discovered.json()
            self.assertEqual([job["percentage"] for job in report["results"]], [100, 75, 50])
            self.assertEqual({job["reason"] for job in report["not_assessable"]}, {"relevance", "insufficient_skills"})

    def test_manual_browser_resume_ranks_three_jobs_and_roadmaps_use_only_keywords(self):
        fixture = Path(__file__).with_name("fixtures") / "mock-discovery-resume.txt"
        text = fixture.read_text().strip()
        with TestClient(create_mock_app()) as client:
            def post(action, payload):
                response = client.post(f"{MOCK_PREFIX}/resume/workflow/discovery/{action}", json=payload,
                                       headers={"Authorization": "Bearer careerforge-local-demo"})
                self.assertEqual(response.status_code, 200, response.text)
                return response.json()

            with pymupdf.open() as document:
                document.new_page().insert_text((40, 60), text, fontsize=9)
                upload = client.post(f"{MOCK_PREFIX}/resume/extract", files={
                    "file": ("fictional-resume.pdf", document.tobytes(), "application/pdf"),
                }, headers={"Authorization": "Bearer careerforge-local-demo"})
            self.assertEqual(upload.status_code, 200)
            prepared = post("preview", {"extracted_text": upload.json()["extracted_text"], "privacy": "hide"})
            outgoing = prepared["outgoing_text"]
            self.assertEqual(outgoing.count("PostgreSQL"), text.count("PostgreSQL"))
            self.assertIn(TAXI_DATA_QUOTE, outgoing)
            self.assertNotIn("Alex Morgan", outgoing)

            tokyo = next(city for city in post("locations", {"country": "JP"})["locations"]
                         if city["id"] == 1850147)
            base = {key: prepared[key] for key in ("session_id", "version", "outgoing_text")}
            shortlist = post("search", {
                **base, "country": "JP", "location_id": tokyo["id"], "location_seal": tokyo["seal"],
                "roles": prepared["roles"], "roles_seal": prepared["roles_seal"], "experience_level": prepared["experience_level"],
                "approval_token": prepared["search_token"], "search_titles": prepared["search_titles"],
            })
            results = shortlist["results"]
            self.assertEqual([job["percentage"] for job in results], [100, 100, 75])
            backend = next(job for job in results if job["title"] == "Backend Engineer")
            self.assertEqual(backend["missing_skills"], ["Kubernetes"])
            self.assertIn("PostgreSQL", backend["matched_skills"])
            self.assertEqual([job["reason"] for job in shortlist["not_assessable"]],
                             ["relevance", "insufficient_skills"])
            for job in results:
                snapshot = post("open-roadmap", {
                    "session_id": base["session_id"], "version": base["version"], "rank": job["rank"],
                })
                url = f"{MOCK_PREFIX}/resume/workflow/matching/roadmap/"
                headers = {"Authorization": "Bearer careerforge-local-demo"}
                prepared = client.post(url + "prepare", json=snapshot, headers=headers).json()
                self.assertFalse(prepared["consent_covered"])
                self.assertNotIn(outgoing, prepared["outgoing_text"])
                approval = client.post(url + "approve", json={**snapshot, "outgoing_text": prepared["outgoing_text"]},
                                       headers=headers)
                self.assertEqual(approval.status_code, 200)
                approved = {**snapshot, "approval_token": approval.json()["approval_token"]}
                result = client.post(url + "analyze", json=approved, headers=headers)
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual({item["name"] for item in result.json()["skills"]},
                                 set((job["missing_skills"] or job["matched_skills"])[:5]))
                self.assertIn(result.json()["skills"][0]["name"], result.json()["projects"][0]["title"])
                self.assertEqual(client.post(url + "analyze", json=approved, headers=headers).status_code, 403)

    def test_skill_keyword_results_preserve_zero_matches_and_public_links(self):
        with TestClient(create_mock_app()) as client:
            def post(action, payload):
                response = client.post(f"{MOCK_PREFIX}/resume/workflow/discovery/{action}", json=payload,
                                       headers={"Authorization": "Bearer careerforge-local-demo"})
                self.assertEqual(response.status_code, 200, response.text)
                return response.json()
            prepared = post("preview", {
                "extracted_text": "Skills: JavaScript", "privacy": "hide",
            })
            place = post("locations", {"country": "JP"})["locations"][0]
            report = post("search", {
                **{key: prepared[key] for key in ("session_id", "version", "outgoing_text", "roles",
                                                  "roles_seal", "experience_level", "search_titles")},
                "approval_token": prepared["search_token"], "country": "JP",
                "location_id": place["id"], "location_seal": place["seal"],
            })
            self.assertEqual([job["percentage"] for job in report["results"]], [0, 0, 0])
            self.assertTrue(all(job["url"].startswith("https://example.invalid/jobs/") for job in report["results"]))
