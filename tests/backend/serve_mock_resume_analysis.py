"""Loopback-only browser harness for the real workflow with a fake AI transport."""

import json
import re
from typing import Annotated
from uuid import UUID
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from unittest.mock import patch

import pymupdf
import uvicorn
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from backend.auth.supabase import bearer, require_application_user

from backend.ai.career_roadmap import PRACTICE_LIMIT, ROADMAP_PROMPT, SKILL_ROADMAP_PROMPT
from backend.jobs.job_comparison import COMPARISON_PROMPT
from backend.jobs.job_matching import MATCHING_PROMPT
from backend.jobs.job_discovery import PublicPostingCache
from backend.api.job_discovery_workflow import router as discovery_router
from backend.api.resume import router as extraction_router
from backend.resume.resume_approval import ApprovalStore
from backend.api.resume_workflow import router as resume_router
from tests.backend.mock_job_comparison import (
    FICTIONAL_JOB, MOCK_COMPARISON_EVIDENCE, STRONG_COMPARISON_EVIDENCE, STRONG_JOB,
)
from tests.backend.mock_resume_analysis import EVIDENCE, FICTIONAL_RESUME, MOCK_ANALYSIS, discovery_resume_response
from backend.api.job_discovery_workflow import RESUME_ANALYSIS_PROMPT
from tests.backend.test_resume_analysis import mock_provider_response

MOCK_PREFIX = "/__careerforge_mock"


class MockPostingCache(PublicPostingCache):
    def _reserve_search(self, limit, budget):
        # The mock lifespan replaces all provider transports with fixture handlers.
        pass


MATCHING_JOB = {
    "company": "Example Community Center",
    "position": "Program Assistant",
    "description": "Required: Build an activity tracker.\nPreferred: Coordinate volunteers.",
}
DISCOVERY_REQUIREMENTS = ("Build an activity tracker.", "Coordinate volunteer schedules.")
def discovery_job(company, position, requirements):
    return {"company": company, "position": position,
            "description": "Required:\n" + "\n".join(f"- {item}" for item in requirements)}


DISCOVERY_JOB = discovery_job("Example Community Center", "Software Development Assistant", DISCOVERY_REQUIREMENTS)
DISCOVERY_POOL = (
    DISCOVERY_JOB,
    discovery_job("Example Platform", "Backend Engineer", (
        DISCOVERY_REQUIREMENTS[0], "Use Python.", "Use PostgreSQL.", "Use Linux.", "Operate a production service.",
    )),
    discovery_job("Example Software Studio", "Junior Software Engineer", (DISCOVERY_REQUIREMENTS[0],)),
    discovery_job("Example Pharmacy", "Pharmacist", ("Hold a current pharmacy license.",)),
    discovery_job("Example Research", "Software Engineer", ("Develop software.",)),
)
KEYWORD_DISCOVERY_POOL = (
    discovery_job("Example Community Center", "Software Development Assistant", ("Use Git and Python.",)),
    discovery_job("Example Platform", "Backend Engineer", ("Use Python, PostgreSQL, Linux, and Kubernetes.",)),
    discovery_job("Example Software Studio", "Junior Software Engineer", ("Use Python.",)),
    DISCOVERY_POOL[3], DISCOVERY_POOL[4],
)
JOB_TRACKER_QUOTE = "Built a Python application to track job applications."
TAXI_DATA_QUOTE = "Used Python and PostgreSQL to query and summarize taxi-zone data."
LINUX_PRACTICE_QUOTE = (
    "Practiced SQL joins, indexing\nconcepts, database backup and restore, and Linux server administration."
)
TRACKER_FIXTURE_QUOTES = (EVIDENCE, "Built an activity tracker using Python.", JOB_TRACKER_QUOTE)
DISCOVERY_QUOTES = {
    DISCOVERY_REQUIREMENTS[0]: TRACKER_FIXTURE_QUOTES,
    DISCOVERY_REQUIREMENTS[1]: ("Coordinated volunteer schedules.",),
    "Use Python.": TRACKER_FIXTURE_QUOTES,
    "Use PostgreSQL.": (EVIDENCE, TAXI_DATA_QUOTE),
    "Use Linux.": (EVIDENCE, LINUX_PRACTICE_QUOTE),
}


def discovery_matching_evidence(resume, job):
    if job == DISCOVERY_POOL[-1]:
        return {"requirements": [], "uncertainty": "The posting lacks enough detail for a reliable assessment."}
    requirements = []
    for row in job["description"].splitlines()[1:]:
        requirement = row.removeprefix("- ")
        quote = next((item for item in DISCOVERY_QUOTES.get(requirement, ())
                      if re.search(rf"(?:^|[\n.!?][ \t]*){re.escape(item)}(?=\s|$)", resume)), None)
        requirements.append({
            "requirement": requirement, "priority": "mandatory",
            "status": "demonstrated" if quote else "not_evidenced",
            "resume_evidence": [quote] if quote else [],
            "evidence_gap": None if quote else "The approved résumé does not establish this requirement.",
        })
    return {"requirements": requirements, "uncertainty": None}


def discovery_gap_roadmap(snapshot):
    requirements = snapshot["requirements"]
    plans = {
        "Operate a production service.": (
            ("Deploy a sandbox backend", f"Use a deployment checklist to verify a small test API. {PRACTICE_LIMIT}",
             "Host your tracker or a sample API in a free local container. Deliver a runbook with a health check."),
            ("Diagnose a simulated outage", f"Inspecting logs and rolling back changes builds useful practice. {PRACTICE_LIMIT}",
             "Break a test configuration in your sandbox, inspect logs, restore service, and write an incident timeline."),
            ("Seek supervised service work", f"Supervised live operations provide real operational responsibilities. {PRACTICE_LIMIT}",
             "Ask about a supervised internship or support rotation. Record the tasks you actually own and the dates."),
        ),
        "Coordinate volunteer schedules.": (
            ("Build a volunteer roster", "A roster helps you match the right people to a shift.",
             "Use a spreadsheet with fictional availability, shift needs, and contact preferences. Deliver one weekly rota."),
            ("Practice covering a cancellation", "Schedule changes test whether your handoff works.",
             "Simulate a cancellation, assign an available replacement, and write the updated shift message."),
            ("Help coordinate a real event", "Coordinating a schedule with real participants builds experience the résumé does not yet establish.",
             "Ask a club or community event whether you can help with one shift roster. Keep an anonymized account of your contribution."),
        ),
    }
    for item in requirements:
        if item["requirement"] in plans:
            action_type = "gain_professional_experience" if item["constraints"] else "practice"
            return {"steps": [
                {"requirement_ref": item["reference"], "action_type": action_type,
                 "action": title, "why_it_matters": why, "practical_next_step": deliverable}
                for title, why, deliverable in plans[item["requirement"]]
            ]}
    return {"steps": [
        {
            "requirement_ref": requirements[index % len(requirements)]["reference"],
            "action_type": "clarify_evidence",
            "action": action,
            "why_it_matters": "This helps clarify whether your experience demonstrates the linked requirement.",
            "practical_next_step": next_step,
        }
        for index, (action, next_step) in enumerate((
            ("Review previous experience for this requirement.", "List any examples you actually completed."),
            ("Record your role in a relevant example.", "Write down what you did and the result. If you have no example, record that."),
            ("Prepare a concise résumé example if you have one.", "Draft a bullet that describes your contribution accurately."),
        ))
    ]}


MATCHING_EVIDENCE = {
    "requirements": [
        {
            "requirement": "Build an activity tracker.", "priority": "mandatory", "status": "demonstrated",
            "resume_evidence": [EVIDENCE], "evidence_gap": None,
        },
        {
            "requirement": "Coordinate volunteers.", "priority": "preferred", "status": "not_evidenced",
            "resume_evidence": [], "evidence_gap": "The résumé does not mention volunteer coordination.",
        },
    ],
    "uncertainty": None,
}


ROADMAP_EVIDENCE = {"steps": [
    {"requirement_ref": 1, "action_type": "practice", "action": "Extend the activity tracker.",
     "why_it_matters": "A small update demonstrates that you can refine the tracker.",
     "practical_next_step": "Add a weekly activity summary and write tests for empty and duplicate records."},
    {"requirement_ref": 1, "action_type": "practice", "action": "Publish a tracker case study.",
     "why_it_matters": "A runnable example makes your demonstrated tracker skills easier to evaluate.",
     "practical_next_step": "Prepare a README with setup steps, screenshots using fictional data, and a short design note."},
    {"requirement_ref": 1, "action_type": "interview_application_preparation",
     "action": "Prepare to discuss the tracker in an interview.",
     "why_it_matters": "A concrete example explains your decisions on a relevant project.",
     "practical_next_step": "Record a two-minute demo explaining one tradeoff and what you would improve next."},
]}


@asynccontextmanager
async def mock_transport(_app):
    response = mock_provider_response(json.dumps(MOCK_ANALYSIS))
    comparison_response = mock_provider_response(json.dumps(MOCK_COMPARISON_EVIDENCE))
    strong_response = mock_provider_response(json.dumps(STRONG_COMPARISON_EVIDENCE))

    def mock_post(*_args, **kwargs):
        sleep(0.4)
        system, user = kwargs["json"]["messages"]
        if system["content"].startswith(RESUME_ANALYSIS_PROMPT):
            return mock_provider_response(json.dumps(discovery_resume_response(user["content"])))
        if system["content"] == SKILL_ROADMAP_PROMPT:
            snapshot = json.loads(user["content"])
            topics = [item["requirement"] for item in snapshot["requirements"]] or [snapshot["position"]]
            topic = topics[0]
            return mock_provider_response(json.dumps({
                "projects": [{"title": f"{topic} sandbox", "description": f"Build and test a sample using {topic}.",
                              "learning_outcome": "Explain the workflow and document the results."}],
                "skills": [{"name": topic, "why_useful": "Practice a workflow related to the selected role.",
                            "optional_certification": None} for topic in topics[:5]],
            }))
        if system["content"].endswith(ROADMAP_PROMPT):
            snapshot = json.loads(user["content"])
            if snapshot["match_category"] != "strong_match":
                return mock_provider_response(json.dumps(discovery_gap_roadmap(snapshot)))
            return mock_provider_response(json.dumps(ROADMAP_EVIDENCE))
        if system["content"] == MATCHING_PROMPT:
            payload = json.loads(user["content"])
            if payload["job"] in DISCOVERY_POOL:
                return mock_provider_response(json.dumps(discovery_matching_evidence(payload["sanitized_resume"], payload["job"])))
            return mock_provider_response(json.dumps(MATCHING_EVIDENCE))
        if system["content"] == COMPARISON_PROMPT:
            if STRONG_JOB["description"] in json.loads(user["content"])["job"]["description"]:
                return strong_response
            return comparison_response
        return response

    mock_places = {
        "JP": [(1850147, "Tokyo, Japan"), (1853909, "Osaka, Japan"), (1863958, "Fukuoka, Japan")],
        "US": [(5128581, "New York, United States"), (5391959, "San Francisco, United States")],
        "DE": [(2950159, "Berlin, Germany"), (2867714, "Munich, Germany")],
        "BR": [(3448439, "São Paulo, Brazil"), (3451190, "Rio de Janeiro, Brazil")],
    }

    def mock_theirstack(method, path, **kwargs):
        if method == "GET" and path == "/v0/catalog/locations":
            params = kwargs["params"]
            country = params["country_code"]
            name = params.get("name", "").casefold()
            start = params["offset"]
            matches = [
                {"id": key, "display_name": label, "country_code": country}
                for key, label in mock_places.get(country, []) if name in label.casefold()
            ]
            return matches[start:start + params["limit"]]
        if method == "POST" and path == "/v1/jobs/search":
            query = kwargs["json"]
            country = query["job_country_code_or"][0]
            location_id = query["job_location_or"][0]["id"]
            location = dict(mock_places.get(country, [])).get(location_id)
            if not location:
                return {"data": []}
            return {"data": [{
                "id": 100 + index, "job_title": job["position"], "company": job["company"],
                "description": job["description"], "location": location, "country_code": country,
                "final_url": f"https://example.invalid/jobs/{100 + index}", "date_posted": "2026-11-24",
            } for index, job in enumerate(KEYWORD_DISCOVERY_POOL[:query["limit"]])]}
        raise AssertionError("Unexpected mock job-search operation")

    with (
        patch.dict("os.environ", {
            "GROQ_API_KEY": "fictional-browser-test-key", "NVIDIA_API_KEY": "fictional-browser-test-key",
            "CAREERFORGE_JOB_MATCHING_LIVE": "true", "CAREERFORGE_JOB_ROADMAP_LIVE": "true",
            "CAREERFORGE_JOB_DISCOVERY_LIVE": "true", "CAREERFORGE_DISCOVERY_CANDIDATES": str(len(DISCOVERY_POOL)),
            "CAREERFORGE_DISCOVERY_DAILY_CREDITS": "12",
        }),
        patch("requests.sessions.Session.send", side_effect=AssertionError("External HTTP is blocked")),
        patch("backend.resume.gliner_privacy.detect", side_effect=lambda text: [
            (start, start + len("Alex Morgan"), .95, "person")
            for start in [text.find("Alex Morgan")] if start >= 0
        ]),
        patch("backend.ai.ai_service.requests.post", side_effect=mock_post),
        patch("backend.api.resume_workflow.approvals", ApprovalStore()),
        patch("backend.api.job_discovery_workflow.reviews", ApprovalStore()),
        patch("backend.api.job_discovery_workflow.cache", MockPostingCache()),
        patch("backend.jobs.job_discovery.attempt_request", side_effect=mock_theirstack),
    ):
        yield


def require_mock_user(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    if credentials is None or credentials.credentials != "careerforge-local-demo":
        raise HTTPException(401, "Sign in with the local mock account.")
    return UUID(int=1)


def create_mock_app():
    app = FastAPI(lifespan=mock_transport)
    app.dependency_overrides[require_application_user] = require_mock_user
    app.include_router(resume_router, prefix=MOCK_PREFIX)
    app.include_router(discovery_router, prefix=MOCK_PREFIX)

    app.include_router(extraction_router, prefix=MOCK_PREFIX)

    @app.get(f"{MOCK_PREFIX}/ready")
    def ready():
        return {"mode": "careerforge-resume-mock-v2"}

    @app.get(f"{MOCK_PREFIX}/applications")
    def applications():
        return []

    return app


if __name__ == "__main__":
    with TemporaryDirectory(prefix="careerforge-mock-") as directory:
        fixture = Path(directory) / "fictional-resume.pdf"
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((72, 72), FICTIONAL_RESUME)
            pdf.save(fixture)
        print(f"Upload this fictional PDF in the mock browser: {fixture}", flush=True)
        for title, job in (("Medium Match", FICTIONAL_JOB), ("Strong Match", STRONG_JOB), ("Job Description Matching", MATCHING_JOB)):
            print(f"Use this fictional job to try {title}:", flush=True)
            for label, value in job.items():
                print(f"{label.title()}: {value}", flush=True)
        uvicorn.run(create_mock_app(), host="127.0.0.1", port=8001)
