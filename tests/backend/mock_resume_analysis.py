"""Run the resume approval and analysis workflow locally with a mock provider."""

import json
import re
from unittest.mock import patch
from uuid import UUID

from fastapi.testclient import TestClient

from backend.api.app import app
from backend.auth.supabase import require_application_user
from backend.jobs.job_discovery import provider_titles, search_experience_level, search_roles
from tests.backend.test_resume_analysis import mock_provider_response

SKILLS = ("Python", "PostgreSQL", "Linux")
EVIDENCE = "Built a fictional tracker using Python, PostgreSQL, and Linux."
FICTIONAL_RESUME = f"Name: Avery Example\nEmail: avery@example.com\n{EVIDENCE}"
MOCK_ANALYSIS = {"recommendations": [{
    "title": "Junior Data Operations Assistant",
    "reasons": [{"reason": "Built an activity tracker backed by a database.", "evidence": EVIDENCE}],
    "matching_skills": [{"skill": skill, "evidence": EVIDENCE} for skill in SKILLS],
    "skills_to_develop": ["Practice monitoring a small database."],
    "limitations": ["The resume does not establish production operations experience."],
}]}


def discovery_resume_response(resume):
    titles = provider_titles(search_roles(resume), search_experience_level(resume))[:3]
    line = next((line for line in resume.splitlines() if re.search(r"\b(?:Python|JavaScript|Java|API)\b", line)), None)
    return {"titles": [{"title": title, "evidence": line} for title in titles] if line else []}

def post(client, action, payload, expected=200):
    response = client.post(f"/resume/workflow/{action}", json=payload)
    if response.status_code != expected:
        raise SystemExit(f"{action} returned HTTP {response.status_code}; expected {expected}.")
    return response.json()


def main():
    mock_response = mock_provider_response(json.dumps(MOCK_ANALYSIS))
    with (
        patch.dict("os.environ", {"NVIDIA_API_KEY": "fictional-local-key"}),
        patch("requests.sessions.Session.request", side_effect=AssertionError("Unexpected external request")),
        patch("backend.ai.ai_service.requests.post", return_value=mock_response) as provider,
        patch.dict(app.dependency_overrides, {require_application_user: lambda: UUID(int=1)}),
        TestClient(app) as client,
    ):
        review = post(client, "start", {"extracted_text": FICTIONAL_RESUME})
        base = {"session_id": review["session_id"], "version": review["version"]}
        preview = post(client, "preview", {**base, "working_text": review["redacted_text"]})
        if preview.get("review_required"):
            raise SystemExit("The fictional draft unexpectedly required another privacy review.")
        outgoing = preview["outgoing_text"]
        if "Avery Example" in outgoing or "avery@example.com" in outgoing:
            raise SystemExit("The fictional contact information remained in the outgoing text.")
        prepared = {**base, "outgoing_text": outgoing}
        approval = post(client, "approve", prepared)
        provider.assert_not_called()

        approved = {**prepared, "approval_token": approval["approval_token"]}
        analysis = post(client, "analyze", approved)
        if analysis != MOCK_ANALYSIS:
            raise SystemExit("The structured analysis did not match the mock response.")
        if provider.call_args.kwargs["json"]["messages"][-1]["content"] != outgoing:
            raise SystemExit("The provider did not receive the exact approved text.")

        post(client, "analyze", approved, expected=403)
        provider.assert_called_once()

    print("Mock AI Job Recommendations (HTTP 200)")
    print(json.dumps(analysis, indent=2))
    print("Replay rejected (HTTP 403). One mocked provider call; no real provider requests.")


if __name__ == "__main__":
    main()
