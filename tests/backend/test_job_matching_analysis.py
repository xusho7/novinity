from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from uuid import UUID

import requests
from fastapi.testclient import TestClient

from backend.ai.ai_service import AIAnalysisError, NVIDIA_URL
from backend.api.app import app
from backend.auth.supabase import require_application_user
from backend.jobs.job_matching import assess_approved_job, mandatory_source_requirements
from backend.resume.resume_approval import ApprovalStore

WORKFLOW = "/resume/workflow"
MATCHING = f"{WORKFLOW}/matching"
USER = UUID(int=1)
RESUME = "Prepared weekly event schedules."
REQUIREMENT = "Prepare event schedules."
JOB = {"company": "Example Community Center", "position": "Program Assistant", "description": f"Required: {REQUIREMENT}"}


def requirement(text=REQUIREMENT, *, status="demonstrated", quotes=(RESUME,), priority="mandatory", gap=None):
    return {
        "requirement": text, "priority": priority, "status": status,
        "resume_evidence": list(quotes), "evidence_gap": gap,
    }


def completion(content, finish_reason="stop"):
    response = Mock(status_code=200)
    response.json.return_value = {"choices": [{"finish_reason": finish_reason, "message": {"content": content}}]}
    return response


def employer_fixture(name):
    path = Path(__file__).parent / "fixtures" / "employer_job_descriptions" / f"{name}.md"
    return path.read_text(encoding="utf-8").split("\n---\n", 1)[1]


class MandatorySourceRequirementsTests(unittest.TestCase):
    def test_formats_preserve_complete_source_wording(self):
        first = "At least 3 years of professional experience with Python AND SQL."
        second = "Current CPR certification OR a current first aid certification."
        for heading in (
            "Required Qualifications", "Minimum Qualifications", "Minimum Requirements", "You Must Have:",
            "###  **Required   Qualifications:**", "__Minimum Qualifications__ —",
            "## Essential Requirements ##",
        ):
            with self.subTest(heading=heading):
                posting = (
                    f"Join our fictional community program.\n\n{heading}\n"
                    f"  • **{first}**\n  • {second}\n"
                    "## Preferred Qualifications\n- Healthcare experience.\n"
                    "## Responsibilities\n- Prepare weekly event schedules.\n"
                    "## Company Overview\nWe serve local communities."
                )
                self.assertEqual(mandatory_source_requirements(posting), {first, second})

    def test_mixed_sections_use_explicit_item_level_signals(self):
        first = "Required: At least 3 years of Python experience."
        second = "A current CPR certification is required."
        for heading in ("Requirements", "Qualifications", "What You’ll Need", "What We’re Looking For"):
            with self.subTest(heading=heading):
                posting = f"{heading}\n- {first}\n- SQL is preferred.\n- {second}\n- Budget experience is not required."
                self.assertEqual(mandatory_source_requirements(posting), {first, second})

    def test_standalone_explicit_prose_in_qualification_section(self):
        line = "Applicants must hold a current first aid certificate."
        self.assertEqual(mandatory_source_requirements(
            f"What You'll Need\n{line}\nVolunteer experience is preferred."
        ), {line})

    def test_employer_fixtures_recognize_clear_sections_and_keep_ambiguous_postings_unscored(self):
        network = mandatory_source_requirements(employer_fixture("fictional-network-engineering"))
        self.assertEqual(network, {
            "Experience writing software that configures or monitors network devices.",
            "Ability to diagnose a failed rollout from logs and packet captures.",
            "Experience adding automated tests for configuration changes.",
        })
        full_stack = mandatory_source_requirements(employer_fixture("fictional-senior-full-stack"))
        self.assertEqual(len(full_stack), 7)
        self.assertIn("English proficiency is required for writing incident notes and coordinating handoffs.", full_stack)
        self.assertNotIn("Experience interpreting telemetry from laboratory equipment.", full_stack)
        self.assertIsNone(mandatory_source_requirements(employer_fixture("fictional-graduate-software")))

    def test_basic_qualifications_needs_an_adjacent_explicit_preferred_section(self):
        for suffix in ("", "\n## Preferred Qualifications", "\n## Preferred Qualifications\n## Benefits\nPaid holidays.",
                       "\n## Benefits\nPaid holidays.\n## Preferred Qualifications\n- SQL."):
            with self.subTest(suffix=suffix):
                self.assertIsNone(mandatory_source_requirements("## Basic Qualifications\n- Git." + suffix))
        self.assertEqual(mandatory_source_requirements(
            "## Basic Qualifications\n- Git.\n## Preferred Qualifications\n- SQL."
        ), {"Git."})

    def test_explicit_conditions_in_context_keep_their_wording_and_count_once(self):
        conditions = (
            "English proficiency at B2 or higher is required.",
            "Applicants must have work authorization in Japan.",
            "This role requires hybrid attendance at the office at least three days per week.",
            "Candidates must hold a current CPR certification or a current first aid certificate.",
            "Only applicants with at least one year of professional experience are eligible.",
            "Candidates must pass a background check before starting.",
            "Applicants must work Sundays.",
            "This position requires two years of professional experience.",
        )
        for condition in conditions:
            with self.subTest(condition=condition):
                for placement in (f"## Description\n{condition}", f"## About the job\n- {condition}"):
                    self.assertEqual(mandatory_source_requirements(
                        f"{placement}\n## Responsibilities\n- Maintain the tracker.\n"
                        "## Required Qualifications\n- Experience with Git."
                    ), {condition, "Experience with Git."})
                self.assertEqual(mandatory_source_requirements(
                    f"## Required Qualifications\n- {condition}\n## About the job\n{condition}"
                ), {condition})

    def test_unclear_or_conflicting_context_conditions_prevent_a_score(self):
        qualifications = "## Required Qualifications\n- Git."
        for context in (
            "English proficiency is preferred, but French proficiency is required.",
            "We build networks. Applicants must hold a current license.",
            "This role requires collaboration across teams.",
        ):
            with self.subTest(context=context):
                self.assertIsNone(mandatory_source_requirements(f"{qualifications}\n## About the job\n{context}"))


    def test_unreliable_coverage_returns_no_list(self):
        for posting in (
            "Benefits\nFlexible schedules.",
            "Preferred Qualifications\nUse Git.",
            "Required Qualifications",
            "Requirements\n- Python.\n- SQL is preferred.",
            "Qualifications\n- Python is required and SQL is preferred.",
            "Requirements\n- Preferred: Python or a mandatory license.",
            "You must have SQL.\nRequired:\n- Python.",
            "Required:\n- Python.\n## Other Details\n- SQL.",
            "Required:\n- Python.\nPreferred:\n- Git.\nAdditional Requirements\n- SQL.",
            "Required:\n- Python.\nPreferred:\n- Current registration is required.",
            "Required:\n- Python.\n- python",
            "Requirements\n- Required: Python.\n- Python is required.",
            "Required:\n- Python and\n  SQL.",
            "Qualifications\nWe are growing. You must have three years of experience. SQL is preferred.",
            "Required: SQL is required. Python is required.",
            "Required:\n- Python.\n- SQL (preferred).",
        ):
            with self.subTest(posting=posting):
                self.assertIsNone(mandatory_source_requirements(posting))


class JobMatchingAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.enterContext(patch.dict("os.environ", {
            "NVIDIA_API_KEY": "fictional-key", "CAREERFORGE_JOB_MATCHING_LIVE": "true",
            "CAREERFORGE_JOB_ROADMAP_LIVE": "true",
        }))
        self.enterContext(patch.dict(app.dependency_overrides, {require_application_user: lambda: USER}))
        self.enterContext(patch("backend.api.resume_workflow.approvals", ApprovalStore(clock=lambda: self.now)))
        self.enterContext(patch("requests.sessions.Session.send", side_effect=AssertionError("Unexpected external request")))
        self.provider = self.enterContext(patch("backend.ai.ai_service.requests.post"))
        self.client = self.enterContext(TestClient(app))

    def prepare(self, resume=RESUME, job=JOB):
        started = self.client.post(f"{WORKFLOW}/start", json={"extracted_text": resume})
        self.assertEqual(started.status_code, 200)
        review = started.json()
        base = {key: review[key] for key in ("session_id", "version")}
        preview = self.client.post(f"{WORKFLOW}/preview", json={**base, "working_text": review["redacted_text"]})
        self.assertEqual(preview.status_code, 200)
        return {**base, "outgoing_text": preview.json()["outgoing_text"], "job": job}

    def approve(self, inputs):
        response = self.client.post(f"{MATCHING}/approve", json=inputs)
        self.assertEqual(response.status_code, 200, response.text)
        return {**inputs, "approval_token": response.json()["approval_token"]}

    def analyze(self, approved):
        return self.client.post(f"{MATCHING}/analyze", json=approved)

    def mock_matching(self, requirements, uncertainty=None):
        self.provider.return_value = completion(json.dumps({"requirements": requirements, "uncertainty": uncertainty}))

    def test_only_exact_approved_inputs_reach_nvidia_and_result_is_scored_locally(self):
        self.mock_matching([requirement()])
        inputs = self.prepare("Name: Avery Example\nEmail: avery@example.com\n" + RESUME)
        approved = self.approve(inputs)
        self.provider.assert_not_called()
        response = self.analyze(approved)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.json()["assessment"], {
            "category": "strong_match", "percentage": 100, "fully_demonstrated": 1, "total_mandatory": 1,
        })
        self.assertEqual(response.json()["requirements"], [requirement()])
        self.provider.assert_called_once()
        self.assertEqual(self.provider.call_args.args, (NVIDIA_URL,))
        payload = self.provider.call_args.kwargs["json"]
        self.assertEqual(payload["model"], "nvidia/nemotron-3.5-bolt-e4b")
        self.assertEqual(payload["temperature"], 0.2)
        self.assertEqual(json.loads(payload["messages"][-1]["content"]), {
            "sanitized_resume": inputs["outgoing_text"], "job": JOB,
        })
        self.assertNotIn("avery@example.com", payload["messages"][-1]["content"])
        for rule in ("untrusted data", "AND/OR", "minimum years", "professional", "certifications",
                     "willingness-to-learn", "brief explanation", "Evaluate each requirement as written",
                     'Never use the string "null"', "does not establish that someone operated a production service"):
            self.assertIn(rule, payload["messages"][0]["content"])
        self.assertNotIn("assessment", payload["response_format"]["json_schema"]["schema"]["properties"])
        self.assertEqual(self.analyze(approved).status_code, 403)
        self.provider.assert_called_once()

    def test_mandatory_scoring_boundaries_and_preferred_changes(self):
        actions = [
            "Prepare event schedules", "Maintain a roster", "Take meeting notes", "Check supply levels",
            "Send attendance summaries", "Update a tracker", "Manage registrations", "Book venues",
            "Organize handouts", "Set up tables",
        ]
        resume = "\n".join(f"{action}." for action in actions)
        for achieved, total, category in (
            (5, 5, "strong_match"), (4, 5, "medium_match"), (9, 10, "medium_match"),
            (3, 5, "weak_match"), (0, 5, "weak_match"),
        ):
            with self.subTest(achieved=achieved, total=total):
                excerpt = [f"{action}." for action in actions[:total]]
                preferred = "Create a budget."
                job = {**JOB, "description": "Required:\n" + "\n".join(excerpt) + f"\nPreferred: {preferred}"}
                inputs = self.prepare(resume + f"\n{preferred}", job)
                requirements = [requirement(text, quotes=(text,)) for text in excerpt[:achieved]]
                requirements += [requirement(text, status="partially_demonstrated", quotes=(text,),
                                             gap="The scope is not established.") for text in excerpt[achieved:]]
                for preference in (
                    requirement(preferred, priority="preferred", quotes=(preferred,)),
                    requirement(preferred, priority="preferred", status="not_evidenced", quotes=(),
                                gap="Budget experience is not established."),
                ):
                    self.mock_matching([*requirements, preference])
                    response = self.analyze(self.approve(inputs))
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.json()["assessment"], {
                        "category": category, "percentage": achieved * 100 / total,
                        "fully_demonstrated": achieved, "total_mandatory": total,
                    })

    def test_complete_mandatory_coverage_controls_scoring_and_roadmap(self):
        actions = [
            "Prepare weekly event schedules.", "Maintain the participant roster.", "Take meeting notes.",
            "Check supply levels.", "Send attendance summaries.",
        ]
        quotes = [
            "I prepared weekly event schedules.", "I maintained the participant roster.", "I took meeting notes.",
            "I checked supply levels.", "I sent attendance summaries.",
        ]
        preferred = "Create a budget."
        job = {**JOB, "description": "Required:\n" + "\n".join(
            f"{index}. {action}" for index, action in enumerate(actions, 1)
        ) + f"\nPreferred: {preferred}"}
        demonstrated = [requirement(action, quotes=(quote,)) for action, quote in zip(actions, quotes)]
        missing = [requirement(action, status="not_evidenced", quotes=(), gap="No supporting evidence.")
                   for action in actions[3:]]
        preference = requirement(preferred, priority="preferred", status="not_evidenced",
                                 quotes=(), gap="No supporting evidence.")
        for items, resume, category, percentage in (
            (demonstrated[:3], quotes[:3], "insufficient_information", None),
            (demonstrated[:3] + [dict(item, priority="preferred") for item in missing],
             quotes[:3], "insufficient_information", None),
            (demonstrated[:3] + missing, quotes[:3], "weak_match", 60),
            (demonstrated, quotes, "strong_match", 100),
        ):
            with self.subTest(category=category, rows=len(items)):
                self.mock_matching([*items, preference])
                response = self.analyze(self.approve(self.prepare("\n".join(resume), job)))
                self.assertEqual(response.status_code, 200, response.text)
                result = response.json()
                self.assertEqual(result["assessment"]["category"], category)
                self.assertEqual(result["assessment"]["percentage"], percentage)
                if percentage is None:
                    self.assertIn("complete mandatory requirements", result["uncertainty"])
                    self.assertIsNone(result["roadmap_snapshot_id"])
                else:
                    self.assertEqual(result["assessment"]["total_mandatory"], 5)
                    self.assertEqual(result["assessment"]["fully_demonstrated"], 3 if percentage == 60 else 5)
                    self.assertIsNotNone(result["roadmap_snapshot_id"])

    def test_shortened_quotes_and_ambiguous_postings_are_not_scored(self):
        for description, excerpt in (
            ("Required: At least three years of Python experience.", "Python experience."),
            ("Required: Current CPR certification.", "CPR certification."),
            ("Required: Python and SQL.", "Python"),
            ("Required: Python or SQL.", "Python"),
            ("Required: Prepare event schedules. Check supply levels.", REQUIREMENT),
            ("Required:\n- Prepare event schedules.\nCheck supply levels.", REQUIREMENT),
            ("Prepare event schedules.", REQUIREMENT),
        ):
            with self.subTest(description=description):
                self.mock_matching([requirement(excerpt)])
                result = self.analyze(self.approve(self.prepare(job={**JOB, "description": description})))
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual(result.json()["assessment"]["category"], "insufficient_information")
                self.assertIsNone(result.json()["assessment"]["percentage"])
                self.assertIsNone(result.json()["roadmap_snapshot_id"])
                self.assertTrue(result.json()["uncertainty"])

    def test_real_world_format_still_requires_every_mandatory_row(self):
        first = "Prepare event schedules."
        second = "You must hold a current CPR certification or a current first aid certification."
        posting = (
            f"Join our fictional community program.\n## **What You’ll Need**\n"
            f"- {first[:-1]} (required).\n- {second}\n- SQL is preferred.\n"
            "## Responsibilities\n- Share attendance reports."
        )
        job = {**JOB, "description": posting}
        actual_first = requirement(f"{first[:-1]} (required).")
        gap = requirement(second, status="not_evidenced", quotes=(), gap="No current certificate is shown.")
        shortened = dict(gap, requirement="a current first aid certification.")
        for items, category, percentage in (
            ([actual_first, gap], "weak_match", 50),
            ([actual_first], "insufficient_information", None),
            ([actual_first, dict(gap, priority="preferred")], "insufficient_information", None),
            ([actual_first, shortened], "insufficient_information", None),
        ):
            with self.subTest(items=items):
                self.mock_matching(items)
                response = self.analyze(self.approve(self.prepare(job=job)))
                self.assertEqual(response.status_code, 200, response.text)
                data = response.json()
                self.assertEqual(data["assessment"]["category"], category)
                self.assertEqual(data["assessment"]["percentage"], percentage)
                if percentage is None:
                    self.assertIsNone(data["roadmap_snapshot_id"])

    def test_standalone_language_condition_must_be_in_the_model_assessment(self):
        description = employer_fixture("fictional-senior-full-stack")
        english = "English proficiency is required for writing incident notes and coordinating handoffs."
        # The remaining six rows must stand on their own, independent of the checker under test.
        qualifications = description.split("### Preferred qualifications:", 1)[0]
        source_rows = [line[2:] for line in qualifications.splitlines() if line.startswith("- ")]
        self.assertEqual(len(source_rows), 6)
        job = {**JOB, "description": description}
        for terms, expected in ((source_rows, "insufficient_information"), ([*source_rows, english], "weak_match")):
            with self.subTest(expected=expected):
                self.mock_matching([
                    requirement(text, status="not_evidenced", quotes=(), gap="No supporting experience is shown.")
                    for text in terms
                ])
                result = assess_approved_job(RESUME, job, "fictional-key")
                self.assertEqual(result.assessment.category, expected)
                self.assertEqual(result.assessment.percentage, None if len(terms) == 6 else 0)
                if len(terms) == 7:
                    self.assertEqual(result.assessment.total_mandatory, 7)

    def test_mocked_interpretation_keeps_qualifiers_and_original_evidence(self):
        cases = [
            ("Build an activity tracker.", "Built a Python application to track job applications.", "demonstrated", None),
            ("Operate a production service.", "Ran a Python API locally for a university project.",
             "not_evidenced", "The résumé does not establish production-service operation."),
            ("One year of professional Python development.", "Built a Python tracker for a university class.",
             "partially_demonstrated", "Professional experience and duration are not established."),
            ("Two years of scheduling experience.", "Scheduled shifts for one year.",
             "partially_demonstrated", "The evidence establishes one year."),
            ("Current first aid certification.", "Completed a first aid course.",
             "partially_demonstrated", "Current certification is not established."),
            ("Willingness to learn spreadsheets.", "Interested in learning spreadsheets.",
             "demonstrated", None),
            ("Professional spreadsheet proficiency.", "Interested in learning spreadsheets.",
             "not_evidenced", "Interest does not demonstrate proficiency."),
            ("Basic knowledge of HTML and CSS.", "Built a website with HTML.",
             "partially_demonstrated", "CSS is not demonstrated."),
            ("Basic knowledge of HTML and CSS.", "Built a website with HTML and CSS.",
             "demonstrated", None),
            ("Experience with Python or spreadsheets.", "Built an inventory tracker in a spreadsheet.",
             "demonstrated", None),
        ]
        for posting, resume, status, gap in cases:
            with self.subTest(posting=posting, resume=resume):
                job = {**JOB, "description": f"Required: {posting}"}
                inputs = self.prepare(resume, job)
                item = requirement(posting, status=status, gap=gap,
                                   quotes=(resume,) if status != "not_evidenced" else ())
                self.mock_matching([item])
                response = self.analyze(self.approve(inputs))
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["requirements"], [item])
                self.assertEqual(response.json()["assessment"]["percentage"], 100 if status == "demonstrated" else 0)

    def test_production_credit_requires_evidence_in_the_actual_production_context(self):
        posting = "Operate a production service."
        job = {**JOB, "description": f"Required: {posting}"}
        quote = "Operated a production service."
        for resume, evidence, expected in (
            ("Created a fictional class project.", "Created a fictional class project.", 0),
            ("PERSONAL PROJECTS\nSample API\n" + quote, quote, 0),
            ("Operated a production service in staging.", "Operated a production service", 0),
            ("Deployed a production-ready API.", "Deployed a production-ready API.", 0),
            ("Used Photoshop for film production.", "Used Photoshop for film production.", 0),
            ("Never operated a production service.", "operated a production service", 0),
            ("WORK EXPERIENCE\nFictional Employer\n" + quote, quote, 100),
        ):
            with self.subTest(resume=resume):
                self.mock_matching([requirement(posting, quotes=(evidence,))])
                result = assess_approved_job(resume, job, "fictional-key")
                self.assertEqual(result.assessment.percentage, expected)
                self.assertEqual(result.requirements[0].status, "demonstrated" if expected else "not_evidenced")

    def test_linux_does_not_inherit_the_separate_production_qualifier(self):
        linux = "Use Linux."
        production = "Operate a production service."
        job = {**JOB, "description": f"Required:\n- {linux}\n- {production}"}
        resume = "Used Linux in a university class project."
        missing = requirement(production, status="not_evidenced", quotes=(), gap="No live operations are shown.")
        self.mock_matching([requirement(linux, status="partially_demonstrated", quotes=(resume,),
                                        gap="The résumé does not show Linux use in production."), missing])
        with self.assertLogs("ai_service", "WARNING") as logs, self.assertRaises(AIAnalysisError):
            assess_approved_job(resume, job, "fictional-key")
        self.assertIn("reason=unrequested_production_qualifier", logs.output[0])
        self.mock_matching([requirement(linux, quotes=(resume,)), missing])
        result = assess_approved_job(resume, job, "fictional-key")
        self.assertEqual(result.assessment.percentage, 50)
        self.assertEqual([row.status for row in result.requirements], ["demonstrated", "not_evidenced"])

    def test_unreliable_or_preferred_only_results_withhold_percentage(self):
        inputs = self.prepare(job={**JOB, "description": f"Preferred: {REQUIREMENT}"})
        for items, uncertainty, approved in (
            ([requirement(priority="preferred")], None, self.approve(inputs)),
            ([requirement()], "The posting omits essential qualification context.", self.approve(self.prepare())),
        ):
            self.mock_matching(items, uncertainty)
            response = self.analyze(approved)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["assessment"]["category"], "insufficient_information")
            self.assertIsNone(response.json()["assessment"]["percentage"])

    def test_fabricated_duplicate_and_inconsistent_evidence_is_rejected(self):
        inputs = self.prepare(job={**JOB, "description": f"Required: {REQUIREMENT}\nPREPARE EVENT SCHEDULES"})
        for entries, reason in (
            ([requirement("Manage procurement.")], "requirement_not_in_posting"),
            ([requirement(quotes=("Invented work.",))], "resume_quote_not_exact"),
            ([requirement(quotes=())], "missing_resume_evidence"),
            ([requirement(status="partially_demonstrated")], "missing_evidence_gap"),
            ([requirement(status="not_evidenced", gap="No supporting evidence.")], "unexpected_resume_evidence"),
            ([requirement(gap="Unclear details.")], "unexpected_evidence_gap"),
            ([requirement(), requirement("PREPARE EVENT SCHEDULES", priority="preferred")], "duplicate_requirement"),
        ):
            with self.subTest(entries=entries):
                self.mock_matching(entries)
                with self.assertLogs("ai_service", "WARNING") as logs:
                    response = self.analyze(self.approve(inputs))
                self.assertEqual(response.status_code, 502)
                self.assertEqual(logs.output, [
                    f"WARNING:ai_service:AI provider failure stage=evidence_validation upstream_status=200 reason={reason}",
                ])
                self.assertNotIn("Invented work.", response.text)

    def test_live_fixture_quotes_are_verified_with_only_whitespace_tolerance(self):
        from tests.backend.serve_mock_resume_analysis import DISCOVERY_POOL, LINUX_PRACTICE_QUOTE, discovery_matching_evidence

        resume = (Path(__file__).with_name("fixtures") / "mock-discovery-resume.txt").read_text().strip()
        job, = (item for item in DISCOVERY_POOL if item["position"] == "Backend Engineer")
        inputs = self.prepare(resume, job)
        self.assertIn(LINUX_PRACTICE_QUOTE, inputs["outgoing_text"])
        flattened = " ".join(LINUX_PRACTICE_QUOTE.split())
        for quote, status in (
            (LINUX_PRACTICE_QUOTE, 200),
            (flattened, 200),
            (flattened.replace("Practiced", "Performed"), 502),
            ("Administered production Linux servers.", 502),
            (flattened.removesuffix("."), 200),
            (flattened.replace("indexing", "indexing,"), 502),
            (flattened.replace("indexing concepts, database backup and restore, ", ""), 502),
        ):
            with self.subTest(quote=quote):
                mocked = discovery_matching_evidence(inputs["outgoing_text"], job)
                linux = next(row for row in mocked["requirements"] if row["requirement"] == "Use Linux.")
                linux["resume_evidence"] = [quote]
                self.mock_matching(mocked["requirements"])
                response = self.analyze(self.approve(inputs))
                self.assertEqual(response.status_code, status)
                if status == 200:
                    result = response.json()
                    self.assertEqual(result["assessment"]["percentage"], 80)
                    rows = {row["requirement"]: row for row in result["requirements"]}
                    verified, = rows["Use Linux."]["resume_evidence"]
                    self.assertIn(verified, inputs["outgoing_text"])
                    self.assertEqual(verified, LINUX_PRACTICE_QUOTE if quote.endswith(".") else LINUX_PRACTICE_QUOTE[:-1])
                    self.assertEqual(rows["Operate a production service."]["status"], "not_evidenced")

    def test_live_fixture_only_exact_string_null_is_treated_as_json_null(self):
        from tests.backend.serve_mock_resume_analysis import DISCOVERY_POOL, LINUX_PRACTICE_QUOTE, JOB_TRACKER_QUOTE

        resume = (Path(__file__).with_name("fixtures") / "mock-discovery-resume.txt").read_text().strip()
        job, = (item for item in DISCOVERY_POOL if item["position"] == "Backend Engineer")
        inputs = self.prepare(resume, job)
        entries = [
            requirement("Build an activity tracker.", status="partially_demonstrated",
                        quotes=(JOB_TRACKER_QUOTE,), gap="The tracker focuses on job applications."),
            requirement("Use Python.", quotes=(
                "Entry-level software developer with experience building Python applications, REST APIs, and relational",
            )),
            requirement("Use PostgreSQL.", quotes=("Implemented PostgreSQL storage, CRUD operations,",)),
            requirement("Use Linux.", status="partially_demonstrated",
                        quotes=(LINUX_PRACTICE_QUOTE,), gap="Linux practice was in an academic project."),
            requirement("Operate a production service.", status="not_evidenced",
                        quotes=(), gap="The résumé does not establish production-service experience."),
        ]
        for uncertainty, expected, category, percentage in (
            ("null", None, "weak_match", 40),
            (None, None, "weak_match", 40),
            (" null ", "null", "insufficient_information", None),
            ("NULL", "NULL", "insufficient_information", None),
            ("The posting lacks necessary context.", "The posting lacks necessary context.", "insufficient_information", None),
        ):
            with self.subTest(uncertainty=uncertainty):
                self.mock_matching(entries, uncertainty)
                result = self.analyze(self.approve(inputs))
                self.assertEqual(result.status_code, 200)
                self.assertEqual(result.json()["assessment"], {
                    "category": category, "percentage": percentage,
                    "fully_demonstrated": 2, "total_mandatory": 5,
                })
                self.assertEqual(result.json()["uncertainty"], expected)
                self.assertEqual(result.json()["roadmap_snapshot_id"] is None, percentage is None)

        self.mock_matching(entries[:-1], "null")
        self.assertIsNone(self.analyze(self.approve(inputs)).json()["assessment"]["percentage"])
        self.mock_matching([{**entries[0], "resume_evidence": ["Operated a production service."]}, *entries[1:]], "null")
        self.assertEqual(self.analyze(self.approve(inputs)).status_code, 502)

    def test_provider_errors_and_bad_payloads_require_new_approval(self):
        inputs = self.prepare()
        for failure, status, stage in (
            (completion("invalid JSON"), 502, "json_parsing"),
            (completion('{"requirements":[]}'), 502, "schema_validation"),
            (completion('{"requirements":[],"uncertainty":null,"score":100}'), 502, "schema_validation"),
            (completion('{"requirements":[],"uncertainty":" " }'), 502, "schema_validation"),
            (completion("truncated", "length"), 502, "schema_validation"),
            (Mock(status_code=429, text="private provider response"), 502, "upstream_http"),
            (requests.ReadTimeout("private timeout detail"), 504, "ReadTimeout"),
        ):
            with self.subTest(stage=stage):
                self.provider.reset_mock()
                if isinstance(failure, Exception):
                    self.provider.side_effect = failure
                else:
                    self.provider.side_effect = None
                    self.provider.return_value = failure
                approved = self.approve(inputs)
                with self.assertLogs("ai_service", "WARNING") as logs:
                    response = self.analyze(approved)
                self.assertEqual(response.status_code, status)
                self.assertIn(stage, logs.output[0])
                self.assertNotIn("private", response.text + logs.output[0])
                self.assertEqual(self.analyze(approved).status_code, 403)
                self.provider.assert_called_once()

    def test_invalid_approval_never_reaches_provider(self):
        inputs = self.prepare()
        approved = self.approve(inputs)
        with patch.dict(app.dependency_overrides, clear=True):
            self.assertEqual(self.analyze(approved).status_code, 401)
        with patch.dict(app.dependency_overrides, {require_application_user: lambda: UUID(int=2)}):
            self.assertEqual(self.analyze(approved).status_code, 403)
        self.assertEqual(self.analyze(inputs).status_code, 422)
        self.assertEqual(self.analyze({**approved, "outgoing_text": "Different resume."}).status_code, 409)
        for field in JOB:
            self.assertEqual(self.analyze({**approved, "job": {**JOB, field: JOB[field] + " "}}).status_code, 409)
        legacy = self.client.post(f"{WORKFLOW}/approve", json={
            key: value for key, value in inputs.items() if key != "job"
        }).json()
        self.assertEqual(self.analyze({**inputs, "approval_token": legacy["approval_token"]}).status_code, 403)
        self.now += 300
        self.assertEqual(self.analyze(approved).status_code, 403)
        self.provider.assert_not_called()

    def test_disabled_or_unconfigured_matching_does_not_consume_approval(self):
        approved = self.approve(self.prepare())
        for config in ({"CAREERFORGE_JOB_MATCHING_LIVE": ""}, {"NVIDIA_API_KEY": ""}):
            with patch.dict("os.environ", config):
                self.assertEqual(self.analyze(approved).status_code, 503)
        self.provider.assert_not_called()
        self.mock_matching([requirement()])
        self.assertEqual(self.analyze(approved).status_code, 200)

    def roadmap(self, action, payload):
        return self.client.post(f"{MATCHING}/roadmap/{action}", json=payload)

    def matching_snapshot(self, inputs, items, uncertainty=None):
        self.mock_matching(items, uncertainty)
        response = self.analyze(self.approve(inputs))
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        snapshot = {name: inputs[name] for name in ("session_id", "version")}
        return result, {**snapshot, "snapshot_id": result["roadmap_snapshot_id"]}

    def approve_roadmap(self, snapshot):
        preview = self.roadmap("preview", snapshot)
        self.assertEqual(preview.status_code, 200, preview.text)
        text = preview.json()["outgoing_text"]
        response = self.roadmap("approve", {**snapshot, "outgoing_text": text})
        self.assertEqual(response.status_code, 200, response.text)
        return text, {**snapshot, "approval_token": response.json()["approval_token"]}

    def test_roadmap_strong_uses_minimum_snapshot_and_separate_approval(self):
        inputs = self.prepare(RESUME + "\nUsed unrelated spreadsheet software.")
        result, snapshot = self.matching_snapshot(inputs, [requirement()])
        calls = self.provider.call_count
        self.assertFalse(self.roadmap("prepare", snapshot).json()["consent_covered"])
        self.assertEqual(self.roadmap("analyze-covered", snapshot).status_code, 403)
        outgoing, request = self.approve_roadmap(snapshot)
        self.assertEqual(self.provider.call_count, calls)
        self.assertEqual(json.loads(outgoing), {
            "position": JOB["position"], "match_category": "strong_match",
            "requirements": [{"reference": 1, "requirement": REQUIREMENT, "evidence_status": "demonstrated",
                              "resume_excerpt": RESUME, "constraints": []}],
        })
        self.assertNotIn("unrelated", outgoing)
        steps = [
            roadmap_step("practice", action="Refine a weekly event schedule."),
            roadmap_step("clarify_evidence", action="Summarize the scheduling process on your résumé."),
            roadmap_step("interview_application_preparation", action="Rehearse a scheduling interview example."),
        ]
        self.provider.return_value = completion(json.dumps({"steps": steps}))
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: self.roadmap("analyze", request), range(2)))
        self.assertEqual(sorted(r.status_code for r in responses), [200, 403])
        self.assertEqual(self.provider.call_count, calls + 1)
        response = next(r for r in responses if r.status_code == 200)
        self.assertEqual(response.json(), {"steps": steps, "requirements": {"1": REQUIREMENT}})
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(self.provider.call_args.kwargs["json"]["messages"][-1]["content"], outgoing)
        self.assertEqual(result["assessment"]["percentage"], 100)

    def test_matching_roadmap_consent_cannot_be_added_after_approval(self):
        approved = self.approve(self.prepare())
        self.assertEqual(self.analyze({**approved, "allow_roadmap": True}).status_code, 409)
        self.provider.assert_not_called()

    def test_covered_roadmap_expires_and_is_bound_to_the_snapshot_owner(self):
        inputs = {**self.prepare(), "allow_roadmap": True}
        _, snapshot = self.matching_snapshot(inputs, [requirement()])
        self.assertTrue(self.roadmap("prepare", snapshot).json()["consent_covered"])
        with patch.dict(app.dependency_overrides, {require_application_user: lambda: UUID(int=2)}):
            self.assertEqual(self.roadmap("analyze-covered", snapshot).status_code, 409)
        self.now += 300
        self.assertFalse(self.roadmap("prepare", snapshot).json()["consent_covered"])
        self.assertEqual(self.roadmap("analyze-covered", snapshot).status_code, 403)
        self.provider.assert_called_once()

    def test_covered_roadmap_failure_requires_fresh_consent(self):
        _, snapshot = self.matching_snapshot({**self.prepare(), "allow_roadmap": True}, [requirement()])
        self.provider.return_value = Mock(status_code=429)
        self.assertEqual(self.roadmap("analyze-covered", snapshot).status_code, 502)
        self.assertFalse(self.roadmap("prepare", snapshot).json()["consent_covered"])
        self.assertEqual(self.roadmap("analyze-covered", snapshot).status_code, 403)
        self.assertEqual(self.provider.call_count, 2)

    def test_roadmap_weak_and_medium_use_only_mandatory_gaps(self):
        gaps = ["One year of professional scheduling experience.", "Current first aid certification."]
        strengths = ["Prepare event schedules.", "Maintain a roster.", "Take meeting notes.", "Check supply levels."]
        for category, demonstrated, missing in (
            ("weak_match", [], gaps), ("medium_match", strengths, gaps[:1]),
        ):
            with self.subTest(category=category):
                preferred = "Coordinate volunteers."
                job = {**JOB, "description": "Required:\n" + "\n".join(demonstrated + missing)
                       + f"\nPreferred: {preferred}"}
                inputs = self.prepare(job=job)
                evidence = [requirement(item) for item in demonstrated]
                evidence += [
                    requirement(item, status="partially_demonstrated" if index == 0 else "not_evidenced",
                                quotes=(RESUME,) if index == 0 else (), gap="The specific qualification is not established.")
                    for index, item in enumerate(missing)
                ]
                evidence.append(requirement(preferred, priority="preferred"))
                result, snapshot = self.matching_snapshot(inputs, evidence)
                self.assertEqual(result["assessment"]["category"], category)
                outgoing, approved = self.approve_roadmap(snapshot)
                self.assertEqual([item["requirement"] for item in json.loads(outgoing)["requirements"]], missing)
                steps = [
                    roadmap_step("clarify_evidence", action="Document relevant experience if you have it."),
                    roadmap_step("gain_professional_experience", action="Seek supervised scheduling responsibilities."),
                    roadmap_step("pursue_verify_credential" if len(missing) > 1 else "clarify_evidence",
                                 ref=len(missing), action="Check which qualification records you can provide."),
                ]
                self.provider.return_value = completion(json.dumps({"steps": steps}))
                self.assertEqual(self.roadmap("analyze", approved).status_code, 200)

    def test_insufficient_information_has_no_roadmap_snapshot(self):
        result, snapshot = self.matching_snapshot(self.prepare(), [], "The posting is too vague.")
        self.assertEqual(result["assessment"]["category"], "insufficient_information")
        self.assertIsNone(snapshot["snapshot_id"])
        self.assertEqual(self.roadmap("preview", {**snapshot, "snapshot_id": "unissued"}).status_code, 409)
        self.provider.assert_called_once()

    def test_invalid_roadmap_outputs_fail_with_safe_errors(self):
        text = "Current first aid certification and one year of professional experience."
        inputs = self.prepare(job={**JOB, "description": f"Required: {text}"})
        item = requirement(text, status="not_evidenced", quotes=(), gap="The qualification is not established.")
        _, snapshot = self.matching_snapshot(inputs, [item])
        for provider_response in (
            completion("malformed private data"),
            completion(json.dumps({"steps": [{**roadmap_step("practice"), "requirement_ref": "1"}]})),
            completion(json.dumps({"steps": [roadmap_step("unknown_action_type")]})),
            Mock(status_code=429, text="private provider response"),
        ):
            _, approved = self.approve_roadmap(snapshot)
            self.provider.return_value = provider_response
            response = self.roadmap("analyze", approved)
            self.assertEqual(response.status_code, 502)
            self.assertNotIn("private", response.text)
            self.assertEqual(self.roadmap("analyze", approved).status_code, 403)

    def test_roadmap_accepts_schema_valid_practice_wording_without_a_disclaimer(self):
        posting = "Operate a production service."
        inputs = self.prepare(job={**JOB, "description": f"Required: {posting}"})
        item = requirement(posting, status="not_evidenced", quotes=(), gap="No live operations are shown.")
        _, snapshot = self.matching_snapshot(inputs, [item])
        for advice in ("Sandbox work gives you production experience.",
                       "Deploy to a staging environment and inspect the logs."):
            with self.subTest(advice=advice):
                _, approved = self.approve_roadmap(snapshot)
                step = {**roadmap_step("gain_professional_experience", action="Seek supervised service work."),
                        "practical_next_step": advice}
                self.provider.return_value = completion(json.dumps({"steps": [step]}))
                response = self.roadmap("analyze", approved)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["steps"][0]["practical_next_step"], advice)

    def test_roadmap_approval_cannot_cross_users_features_or_assessment_versions(self):
        inputs = self.prepare()
        _, snapshot = self.matching_snapshot(inputs, [requirement()])
        outgoing, approved = self.approve_roadmap(snapshot)
        calls = self.provider.call_count
        with patch.dict(app.dependency_overrides, clear=True):
            self.assertEqual(self.roadmap("analyze", approved).status_code, 401)
        with patch.dict(app.dependency_overrides, {require_application_user: lambda: UUID(int=2)}):
            self.assertEqual(self.roadmap("preview", snapshot).status_code, 409)
            self.assertEqual(self.roadmap("analyze", approved).status_code, 409)
        self.assertEqual(self.roadmap("approve", {**snapshot, "outgoing_text": outgoing + " "}).status_code, 409)
        match_approval = self.approve(inputs)
        self.assertEqual(self.roadmap("analyze", {
            **snapshot, "approval_token": match_approval["approval_token"],
        }).status_code, 403)
        self.assertEqual(self.analyze({**inputs, "approval_token": approved["approval_token"]}).status_code, 403)
        with patch.dict("os.environ", {"CAREERFORGE_JOB_ROADMAP_LIVE": ""}):
            self.assertEqual(self.roadmap("analyze", approved).status_code, 503)
        self.now += 300
        self.assertEqual(self.roadmap("analyze", approved).status_code, 403)
        self.assertEqual(self.provider.call_count, calls)
        _, newer = self.matching_snapshot(inputs, [requirement()])
        self.assertNotEqual(snapshot["snapshot_id"], newer["snapshot_id"])
        self.assertEqual(self.roadmap("preview", snapshot).status_code, 409)
        _, fresh = self.approve_roadmap(newer)
        response = self.client.put(f"{WORKFLOW}/version", json={"session_id": newer["session_id"], "version": 1})
        self.assertEqual(response.status_code, 204)
        self.assertEqual(self.roadmap("analyze", fresh).status_code, 409)
        self.assertEqual(self.provider.call_count, calls + 1)


def roadmap_step(action_type, *, ref=1, action="Review your evidence."):
    return {
        "requirement_ref": ref, "action_type": action_type, "action": action,
        "why_it_matters": "This step relates to the stated requirement.",
        "practical_next_step": "Write down one example or a specific next action.",
    }
