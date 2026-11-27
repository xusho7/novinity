import os
from pathlib import Path
import unittest
from uuid import UUID
from unittest.mock import patch

from fastapi.testclient import TestClient
from presidio_analyzer import RecognizerResult

from backend.api.app import app
from backend.auth.supabase import require_application_user
from backend.resume.resume_privacy import MAX_REVIEW_CHARACTERS, ReviewUnavailableError


class ResumePrivacyTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(app.dependency_overrides, {require_application_user: lambda: UUID(int=1)}))
        self.detector = self.enterContext(patch("backend.resume.gliner_privacy.detect", return_value=[]))

    def review(self, text):
        with TestClient(app) as client:
            return client.post("/resume/review", json={"extracted_text": text})

    def test_junior_engineer_hide_preview_preserves_framework_heading_and_technical_lists(self):
        from backend.api.resume_workflow import protect_recommendation_text

        tools = "Frameworks and tools: FastAPI, React, Git, GitHub, PostgreSQL, pytest, REST APIs"
        languages = "Python, JavaScript, React, REST APIs"
        source = ("Alex Morgan\nalex.morgan@example.test\nJunior software engineer\n"
                  f"Technical skills\n{languages}\n{tools}\n"
                  "Built a Python tracker for a university class project.\nAddress: 100 React Lane")
        preview = protect_recommendation_text(source, matching_context=True)
        self.assertIn(languages, preview)
        self.assertIn(tools, preview)
        self.assertIn("Jordan Sampleton", preview)
        self.assertIn("candidate@example.com", preview)
        for original in ("Alex Morgan", "alex.morgan@example.test", "100 React Lane"):
            self.assertNotIn(original, preview)

    def test_synthetic_preview_preserves_technical_terms_across_sections(self):
        from backend.jobs.job_skill_match import keyword_coverage, skill_keywords
        from backend.api.resume_workflow import protect_recommendation_text

        sections = (
            ("Summary\nProcessed JSON responses.", "JSON"),
            ("Skills: Python,\nDocker, Google Cloud.", "Docker"),
            ("Projects\nBuilt React components.", "React"),
            ("Education\nRelevant coursework: Object-Oriented Programming.", "Object-Oriented Programming"),
            ("Relevant coursework: Programming.", "Programming"),
            ("Experience\nMigrated reporting data to PostgreSQL.", "PostgreSQL"),
            ("Experience\nDeployed on Linux.", "Linux"),
            ("Skills: Python, Google Cloud.", "Google Cloud"),
            ("Proficiency in Python.", "Python"),
        )
        text = "\n".join(section for section, _ in sections)
        hits = []
        offset = 0
        for section, term in sections:
            start = offset + section.index(term)
            hits.append(RecognizerResult(
                "PERSON", start, start + len(term), 0.95,
                recognition_metadata={"recognizer_name": "SpacyRecognizer"},
            ))
            offset += len(section) + 1
        with patch("backend.resume.resume_privacy.get_analyzer") as analyzer:
            analyzer.return_value.analyze.return_value = hits
            protected = protect_recommendation_text(text, matching_context=True)
        self.assertEqual(protected, text)
        self.assertEqual(keyword_coverage(
            skill_keywords(protected, resume=True),
            {"Python", "Docker", "Google Cloud", "React", "PostgreSQL", "Linux"},
        ).percentage, 100)

    def test_same_words_can_be_personal_in_contact_fields(self):
        from backend.api.resume_workflow import protect_recommendation_text

        text = "Skills: Ruby, React\nName: Ruby\nContact: Ruby Smith\nLocation: React"
        hits = [
            RecognizerResult(entity, start, start + len(term), 0.95,
                             recognition_metadata={"recognizer_name": "SpacyRecognizer"})
            for term, entity, start in (
                ("Ruby", "PERSON", text.index("Ruby")),
                ("Ruby", "PERSON", text.index("Ruby", text.index("Name:"))),
                ("Ruby Smith", "PERSON", text.index("Ruby Smith")),
                ("React", "LOCATION", text.rindex("React")),
            )
        ]
        with patch("backend.resume.resume_privacy.get_analyzer") as analyzer:
            analyzer.return_value.analyze.return_value = hits
            protected = protect_recommendation_text(text, matching_context=True)
        self.assertEqual(protected, "Skills: Ruby, React\nName: Jordan Sampleton\nContact: Jordan Sampleton"
                                    "\nLocation: 100 Example Lane, Sample City")

    def test_synthetic_contact_replacements_are_consistent(self):
        from backend.api.resume_workflow import protect_recommendation_text

        contact = ("Name: Avery Example\nEmail: avery@example.test\n"
                   "Phone: +1 202-555-0142\nAddress: 42 React Lane\n")
        protected = protect_recommendation_text(contact * 2, matching_context=True)
        for fictional in ("Jordan Sampleton", "candidate@example.com", "000-555-0140",
                          "100 Example Lane, Sample City"):
            self.assertEqual(protected.count(fictional), 2)
        self.assertEqual(protect_recommendation_text(protected, matching_context=True), protected)

    def test_model_location_for_technology_is_ignored_only_in_the_skill_list(self):
        from backend.api.resume_workflow import protect_recommendation_text

        technical = "Technical summary: Python, JavaScript, React, REST APIs"
        text = technical + "\nLocation: React"
        hits = [RecognizerResult("LOCATION", start, start + len("React"), 0.95,
                                 recognition_metadata={"recognizer_name": "SpacyRecognizer"})
                for start in (text.index("React"), text.rindex("React"))]
        with patch("backend.resume.resume_privacy.get_analyzer") as analyzer:
            analyzer.return_value.analyze.return_value = hits
            result = protect_recommendation_text(text, matching_context=True)
        self.assertEqual(result, technical + "\nLocation: 100 Example Lane, Sample City")

    def test_fictional_pdf_hide_and_keep_preserve_the_wrapped_skill_list(self):
        from backend.jobs.job_skill_match import keyword_coverage, skill_keywords
        from backend.api.resume_workflow import protect_recommendation_text

        pdf = Path(__file__).parent / "fixtures" / "novinity-fictional-junior-software-engineer.pdf"
        with TestClient(app) as client, patch.dict(os.environ, {
            "CAREERFORGE_JOB_DISCOVERY_LIVE": "true",
            "CAREERFORGE_DISCOVERY_CANDIDATES": "5",
            "CAREERFORGE_DISCOVERY_DAILY_CREDITS": "5",
        }):
            extracted = client.post("/resume/extract", files={"file": (pdf.name, pdf.read_bytes(), "application/pdf")})
            self.assertEqual(extracted.status_code, 200)
            source = extracted.json()["extracted_text"]
            name_start = source.index("Alex Morgan")
            self.detector.return_value = [(name_start, name_start + len("Alex Morgan"), .95, "person")]
            self.assertIn("React,\nREST APIs", source)
            for privacy in ("hide", "keep"):
                with self.subTest(privacy=privacy):
                    response = client.post("/resume/workflow/discovery/preview", json={
                        "extracted_text": source, "privacy": privacy,
                    })
                    self.assertEqual(response.status_code, 200)
                    body = response.json()
                    self.assertTrue(body["search_token"])
                    outgoing = body["outgoing_text"]
                    self.assertIn("Python, JavaScript, React, REST APIs, SQL, and Git.", " ".join(outgoing.split()))
                    if privacy == "keep":
                        self.assertEqual(outgoing, source)
                    else:
                        self.assertNotEqual(outgoing, source)
                    skills = skill_keywords(protect_recommendation_text(outgoing, matching_context=True), resume=True)
                    self.assertEqual(keyword_coverage(skills, {"React", "Git"}).percentage, 100)

    def test_single_mentions_survive_wrapping_without_exempting_contact_details(self):
        from backend.jobs.job_skill_match import skill_keywords
        from backend.api.resume_workflow import protect_recommendation_text

        skills = "Built a class project using Python, JavaScript, React,\nREST APIs, SQL, and Git."
        address = "123 Fiction Lane"
        name = "Avery Example"
        email = "avery@example.test"
        phone = "+1 202-555-0142"
        text = f"Name: {name}\nEmail: {email}\nPhone: {phone}\n{skills}\nAddress: {address}"
        self.assertEqual((text.count("React"), text.count("Git")), (1, 1))
        for value in (name, email, phone, address):
            self.assertNotIn(value, protect_recommendation_text(text, matching_context=True))
        hits = [
            RecognizerResult(entity, text.index(term), text.index(term) + len(term), 0.95,
                             recognition_metadata={"recognizer_name": "SpacyRecognizer"})
            for term, entity in (("React", "LOCATION"), ("Git", "PERSON"), (name, "PERSON"))
        ]
        hits.append(RecognizerResult("STREET_ADDRESS", text.index(address), text.index(address) + len(address), 0.95))
        with patch("backend.resume.resume_privacy.get_analyzer") as analyzer:
            analyzer.return_value.analyze.return_value = hits
            outgoing = protect_recommendation_text(text, matching_context=True)
            self.assertIn(skills, outgoing)
            for term in ("React", "Git"):
                self.assertEqual(outgoing.count(term), 1)
                self.assertIn(term, skill_keywords(outgoing, resume=True))
            for value in (name, email, address):
                self.assertNotIn(value, outgoing)

    def test_coursework_survives_but_addresses_and_work_preferences_remain_protected(self):
        from backend.api.resume_workflow import protect_recommendation_text

        coursework = "Relevant coursework: Data Structures, Python, PostgreSQL, and Cloud Computing."
        text = coursework + "\nCoursework: Python at 123 React Lane.\nPreferred work location: Tokyo, Japan."
        preview = protect_recommendation_text(text, matching_context=True)
        self.assertIn(coursework, preview)
        self.assertNotIn("123 React Lane", preview)
        self.assertEqual(preview.splitlines()[-1], "Preferred work location: 100 Example Lane, Sample City, 100 Example Lane, Sample City.")

        # Location and person classifications can vary with surrounding PDF text.
        hits = [
            RecognizerResult(entity, text.index(value), text.index(value) + len(value), 0.95,
                             recognition_metadata={"recognizer_name": "SpacyRecognizer"})
            for value, entity in (("PostgreSQL", "LOCATION"), ("Cloud Computing", "PERSON"), ("Tokyo", "LOCATION"))
        ]
        address = "123 React Lane"
        hits.append(RecognizerResult("STREET_ADDRESS", text.index(address), text.index(address) + len(address), 0.95))
        with patch("backend.resume.resume_privacy.get_analyzer") as analyzer:
            analyzer.return_value.analyze.return_value = hits
            preview = protect_recommendation_text(text, matching_context=True)
        self.assertIn(coursework, preview)
        self.assertIn("Coursework: Python at 100 Example Lane, Sample City.", preview)
        self.assertIn("Preferred work location: 100 Example Lane, Sample City, Japan.", preview)

    def test_reviews_fictional_contact_information_and_preserves_offsets(self):
        text = (
            "Résumé\nName: Avery Example\nEmail: avery@example.com\n"
            "Phone: +1 202-555-0142\nAddress: 123 Example Street\n"
            "Profile: https://www.linkedin.com/in/avery-example\n"
        )
        response = self.review(text)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        result = response.json()
        self.assertEqual(result["original_text"], text)
        items = result["detected_items"]
        by_value = {text[item["start"]:item["end"]]: item for item in items}
        for value, category in (
            ("Avery Example", "PERSON"),
            ("avery@example.com", "EMAIL_ADDRESS"),
            ("+1 202-555-0142", "PHONE_NUMBER"),
            ("123 Example Street", "ADDRESS"),
            ("https://www.linkedin.com/in/avery-example", "URL"),
        ):
            with self.subTest(category=category):
                item = by_value[value]
                self.assertEqual(item["category"], category)
                self.assertEqual(item["replacement_text"], f"[{category}]")
                self.assertGreater(item["confidence"], 0)
                if category == "URL":
                    self.assertEqual(item["status"], "review_required")
                    self.assertIn(value, result["redacted_text"])
                else:
                    self.assertEqual(item["status"], "automatic_redaction")
                    self.assertNotIn(value, result["redacted_text"])
        self.assertEqual([item["start"] for item in items], sorted(item["start"] for item in items))

    def test_leaves_uncertain_street_and_project_url_for_review(self):
        text = (
            "Office renovation at 34 Sample Road.\n"
            "Public project: https://github.com/fictional-org/example-project\n"
        )
        response = self.review(text)
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["redacted_text"], text)
        self.assertTrue(any(
            item["category"] == "ADDRESS" and item["status"] == "review_required"
            for item in result["detected_items"]
        ))
        self.assertTrue(any(
            item["category"] == "URL" and item["status"] == "review_required"
            for item in result["detected_items"]
        ))

    def test_missed_obfuscated_identifier_remains_in_working_text(self):
        contact = "q7_mail [at] sample [dot] invalid"
        text = f"Alternate contact: {contact}\nEmail: avery@example.com"
        response = self.review(text)
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertIn(contact, result["redacted_text"])
        self.assertIn("[EMAIL_ADDRESS]", result["redacted_text"])
        detected_emails = [
            text[item["start"]:item["end"]]
            for item in result["detected_items"]
            if item["category"] == "EMAIL_ADDRESS"
        ]
        self.assertEqual(detected_emails, ["avery@example.com"])

    def test_domain_validation_does_not_make_http_requests(self):
        with patch("requests.sessions.Session.request", side_effect=AssertionError("Unexpected network request")):
            response = self.review("Email: avery@example.com")
        self.assertEqual(response.status_code, 200)
        self.assertIn("[EMAIL_ADDRESS]", response.json()["redacted_text"])

    def test_alex_morgan_resume_keeps_uncertain_contact_details_for_review(self):
        text = (
            "Alex Morgan\nalex.morgan@example.com\n202-555-0142\n"
            "123 Example Street\nSeattle, WA\nSkills: React and PostgreSQL"
        )
        result = self.review(text).json()
        self.assertEqual(result["original_text"], text)
        items = {text[item["start"]:item["end"]]: item for item in result["detected_items"]}
        self.assertEqual(items["Alex Morgan"]["category"], "PERSON")
        self.assertEqual(items["Alex Morgan"]["status"], "review_required")
        self.assertEqual(items["202-555-0142"]["confidence"], 0.4)
        self.assertEqual(items["202-555-0142"]["status"], "automatic_redaction")
        for address in ("123 Example Street", "Seattle"):
            self.assertEqual(items[address]["category"], "ADDRESS")
            self.assertEqual(items[address]["status"], "review_required")
        self.assertNotIn("React", items)
        self.assertNotIn("PostgreSQL", items)
        self.assertEqual(result["redacted_text"], text.replace(
            "alex.morgan@example.com", "[EMAIL_ADDRESS]"
        ).replace("202-555-0142", "[PHONE_NUMBER]"))

    def test_header_name_uses_original_offsets_for_punctuation_and_accents(self):
        name = "Zoë J. D’Arcy"
        text = f"Résumé\r\n  {name}  \r\nInfrastructure Engineer\r\nzoe.darcy@example.com"
        result = self.review(text).json()
        people = [item for item in result["detected_items"] if item["category"] == "PERSON"]
        self.assertEqual([(item["start"], item["end"]) for item in people], [
            (text.index(name), text.index(name) + len(name)),
        ])
        self.assertIn(name, result["redacted_text"])

    def test_job_title_with_unrelated_contact_is_not_a_header_name(self):
        result = self.review("Software Engineer\ncontact@example.com").json()
        self.assertFalse(any(item["category"] == "PERSON" for item in result["detected_items"]))

    def test_header_name_span_excludes_following_job_title(self):
        text = "Alex Morgan\nSoftware Engineer\nalex.morgan@example.com"
        result = self.review(text).json()
        people = [
            text[item["start"]:item["end"]] for item in result["detected_items"]
            if item["category"] == "PERSON"
        ]
        self.assertEqual(people, ["Alex Morgan"])

    def test_technical_work_descriptions_preserve_tools_and_contact_information(self):
        lines = [
            "Name: Avery Example",
            "Email: avery@example.com",
            "Phone: +1 202-555-0142",
            "Address: 42 React Street",
            "City: Linux, WA",
            "Migrated reporting data to PostgreSQL and configured backups.",
            "Tested applications with React and deployed services on Linux.",
            "Versioned code using Git and maintained Docker containers.",
        ]
        text = "\n".join(lines)
        expected = [
            ("Avery Example", "PERSON"), ("avery@example.com", "EMAIL_ADDRESS"),
            ("+1 202-555-0142", "PHONE_NUMBER"), ("42 React Street", "STREET_ADDRESS"),
            ("Linux", "LOCATION"),
        ]
        work_start = text.index(lines[5])
        technical = [("PostgreSQL", "LOCATION"), ("React", "LOCATION"), ("Linux", "LOCATION"),
                     ("Git", "PERSON"), ("Docker", "LOCATION")]
        model_metadata = {"recognizer_name": "SpacyRecognizer"}
        matches = [
            RecognizerResult(entity, start, start + len(value), 0.9,
                             recognition_metadata=model_metadata if entity == "LOCATION" else None)
            for value, entity in expected for start in [text.index(value)]
        ] + [
            RecognizerResult(entity, start, start + len(value), 0.9, recognition_metadata=model_metadata)
            for value, entity in technical for start in [text.index(value, work_start)]
        ]

        with patch("backend.resume.resume_privacy.get_analyzer") as analyzer:
            analyzer.return_value.analyze.return_value = matches
            result = self.review(text).json()
        self.assertEqual(
            [(text[item["start"]:item["end"]], item["category"]) for item in result["detected_items"]],
            [(value, "ADDRESS" if entity in {"LOCATION", "STREET_ADDRESS"} else entity)
             for value, entity in expected],
        )
        self.assertTrue(result["redacted_text"].endswith("\n".join(lines[5:])))

    def test_real_detector_leaves_postgresql_visible_in_migration_sentence(self):
        text = "Migrated reporting data to PostgreSQL and configured backups."
        result = self.review(text).json()
        self.assertFalse(any(
            "PostgreSQL" in text[item["start"]:item["end"]] for item in result["detected_items"]
        ))
        self.assertIn("PostgreSQL", result["redacted_text"])

    def test_mixed_technical_skills_preserve_postgresql_and_redact_contact_details(self):
        skills = "Technical Skills\nPython, PostgreSQL, SQL, FastAPI"
        text = (
            "Name: Avery Example\nEmail: avery@example.com\n"
            "Phone: +1 202-555-0142\nAddress: 42 PostgreSQL Street\n" + skills
        )
        response = self.review(text)
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertTrue(result["redacted_text"].endswith(skills))
        for value in ("Avery Example", "avery@example.com", "+1 202-555-0142", "42 PostgreSQL Street"):
            self.assertNotIn(value, result["redacted_text"])

    def test_technical_actions_preserve_postgresql_outside_the_skills_section(self):
        sentence = "Used Python and PostgreSQL to query and summarize taxi-zone data."
        for heading in ("PROJECT EXPERIENCE", "EXPERIENCE", "TECHNICAL SKILLS"):
            with self.subTest(heading=heading):
                text = f"{heading}\nAddress: 42 PostgreSQL Street\n{sentence}"
                result = self.review(text).json()
                self.assertIn(sentence, result["redacted_text"])
                self.assertNotIn("42 PostgreSQL Street", result["redacted_text"])

    def test_degree_abbreviations_are_preserved_only_in_credential_context(self):
        for degree in ("B.S.", "B.A.", "M.S.", "Ph.D."):
            with self.subTest(degree=degree):
                credential = f"{degree} in Digital Technology (fictional university), expected 2027."
                address = f"42 {degree} Street"
                text = f"EDUCATION\n{credential}\nAddress: {address}\nLocation: {degree}"
                model = {"recognizer_name": "SpacyRecognizer"}
                matches = [
                    RecognizerResult("LOCATION", start, start + len(degree), 0.95, recognition_metadata=model)
                    for start in (text.index(degree), text.rindex(degree))
                ]
                start = text.index(address)
                matches.append(RecognizerResult("STREET_ADDRESS", start, start + len(address), 0.95))
                with patch("backend.resume.resume_privacy.get_analyzer") as analyzer:
                    analyzer.return_value.analyze.return_value = matches
                    result = self.review(text).json()
                self.assertIn(credential, result["redacted_text"])
                self.assertIn("Address: [ADDRESS]", result["redacted_text"])
                self.assertEqual(
                    [item["category"] for item in result["detected_items"] if item["start"] == text.rindex(degree)],
                    ["ADDRESS"],
                )

    def test_real_detector_preserves_fictional_degree_and_redacts_education_street_address(self):
        credential = "B.S. in Digital Technology (fictional university), expected 2027."
        address = "42 B.S. Street"
        result = self.review(f"EDUCATION\n{credential}\nAddress: {address}").json()
        self.assertIn(credential, result["redacted_text"])
        self.assertIn("Address: [ADDRESS]", result["redacted_text"])

    def test_model_location_false_positives_are_filtered_in_skill_and_learning_contexts(self):
        model = {"recognizer_name": "SpacyRecognizer"}
        for tool in ("PostgreSQL", "Python", "AWS"):
            for context in ("Database skills\n{}", "Interested in learning {}, cloud platforms, and web development."):
                with self.subTest(tool=tool, context=context):
                    text = context.format(tool)
                    start = text.index(tool)
                    with patch("backend.resume.resume_privacy.get_analyzer") as analyzer:
                        analyzer.return_value.analyze.return_value = [
                            RecognizerResult("LOCATION", start, start + len(tool), 0.9,
                                             recognition_metadata=model),
                        ]
                        response = self.review(text)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()["detected_items"], [])
                    self.assertEqual(response.json()["redacted_text"], text)

    def test_skill_filter_only_suppresses_location_matches_in_technical_context(self):
        text = "Skills: React and PostgreSQL\n42 React Street\nLocation: React, WA"
        skills_react = text.index("React")
        skills_postgres = text.index("PostgreSQL")
        street = text.index("42 React Street")
        city = text.rindex("React")
        model = {"recognition_metadata": {"recognizer_name": "SpacyRecognizer"}}
        matches = [
            RecognizerResult("LOCATION", skills_react, skills_react + len("React"), 0.85, **model),
            RecognizerResult("LOCATION", skills_postgres, skills_postgres + len("PostgreSQL"), 0.85, **model),
            RecognizerResult("STREET_ADDRESS", street, street + len("42 React Street"), 0.65),
            RecognizerResult("LOCATION", city, city + len("React"), 0.85, **model),
        ]
        with patch("backend.resume.resume_privacy.get_analyzer") as analyzer:
            analyzer.return_value.analyze.return_value = matches
            result = self.review(text).json()
        self.assertEqual(
            [(item["start"], item["confidence"], item["status"]) for item in result["detected_items"]],
            [(street, 0.65, "review_required"), (city, 0.85, "review_required")],
        )
        self.assertEqual(result["redacted_text"], text)

    def test_workflow_retains_project_and_tools_through_outgoing_preview(self):
        sentence = "Built Cloud Lab using Git and Linux."
        text = (
            f"{sentence}\nName: Avery Example\nEmail: avery@example.com\n"
            "Phone: +1 202-555-0142\nAddress: 42 Git Road"
        )
        with TestClient(app) as client:
            response = client.post("/resume/workflow/start", json={"extracted_text": text})
            self.assertEqual(response.status_code, 200, response.text)
            result = response.json()
            self.assertIn(sentence, result["redacted_text"])
            items = {text[item["start"]:item["end"]]: item["category"] for item in result["detected_items"]}
            self.assertEqual(items, {
                "Avery Example": "PERSON", "avery@example.com": "EMAIL_ADDRESS",
                "+1 202-555-0142": "PHONE_NUMBER", "42 Git Road": "ADDRESS",
            })
            preview = client.post("/resume/workflow/preview", json={
                "session_id": result["session_id"], "version": result["version"],
                "working_text": result["redacted_text"],
            })
            self.assertEqual(preview.status_code, 200, preview.text)
            self.assertIn(sentence, preview.json()["outgoing_text"])
            client.post("/resume/workflow/close", json={"session_id": result["session_id"]})

    def test_model_filter_uses_section_context_and_preserves_names_and_locations(self):
        text = "Skills\nGit\nLinux\nProjects\nCloud Lab\nName: Cloud Lab\nLocation: Linux, WA"
        entries = [
            ("Git", "PERSON", text.index("Git"), "SpacyRecognizer"),
            ("Linux", "LOCATION", text.index("Linux"), "SpacyRecognizer"),
            ("Cloud Lab", "PERSON", text.index("Cloud Lab"), "SpacyRecognizer"),
            ("Cloud Lab", "PERSON", text.rindex("Cloud Lab"), "PatternRecognizer"),
            ("Linux", "LOCATION", text.rindex("Linux"), "SpacyRecognizer"),
        ]
        matches = [
            RecognizerResult(category, start, start + len(value), 0.85,
                             recognition_metadata={"recognizer_name": recognizer})
            for value, category, start, recognizer in entries
        ]
        with patch("backend.resume.resume_privacy.get_analyzer") as analyzer:
            analyzer.return_value.analyze.return_value = matches
            response = self.review(text)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [(item["category"], item["start"]) for item in response.json()["detected_items"]],
            [("PERSON", text.rindex("Cloud Lab")), ("ADDRESS", text.rindex("Linux"))],
        )

    def test_extracted_project_title_and_technical_lines_are_not_names(self):
        for text in (
            "Cloud Lab\nBuilt with Git and Linux",
            "Git\nCloud Lab\nLinux",
            "Cloud Lab | Git, Linux",
            "Cloud Lab — Built with Git and Linux",
            "Cloud Lab\nInfrastructure project using Git and Linux",
            "Projects\nCloud\nLab\nBuilt with\nGit and Linux",
            "Cloud Lab\nInfrastructure project\nusing Git and Linux",
            "Cloud Lab\nBuilt with\nGit and Linux",
            "Projects\nExample dashboard\nBuilt it with React.\nCloud Lab\nBuilt with Git and Linux",
            "Projects\nCloud Lab\nSkills: Git, Linux, Python, Docker, Kubernetes\nProjects: Backup Runner, Cloud Lab",
            "Projects: Cloud Academy, Cloud Lab\nSkills: Git, Linux, Docker, Kubernetes",
            "Projects\nCloud Academy\nSkills: Linux, Ruby, Terraform",
        ):
            with self.subTest(text=text), TestClient(app) as client:
                started = client.post("/resume/workflow/start", json={"extracted_text": text})
                self.assertEqual(started.status_code, 200)
                review = started.json()
                self.assertEqual(review["redacted_text"], text)
                preview = client.post("/resume/workflow/preview", json={
                    "session_id": review["session_id"], "version": review["version"], "working_text": text,
                })
                self.assertEqual(preview.status_code, 200)
                self.assertEqual(preview.json()["outgoing_text"], text)
                client.post("/resume/workflow/close", json={"session_id": review["session_id"]})

    def test_explicit_name_still_detected_when_it_matches_the_project_title(self):
        response = self.review("Name: Cloud Lab\nEmail: cloud.lab@example.com")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Name: [PERSON]", response.json()["redacted_text"])

    def test_colon_delimited_project_title_survives_review_and_preview(self):
        project = "Cloud Lab: Configured a Linux virtual machine, SSH access, Nginx, and database backups."
        text = f"Alex Morgan\nalex.morgan@example.com\n{project}"
        with TestClient(app) as client:
            started = client.post("/resume/workflow/start", json={"extracted_text": text})
            self.assertEqual(started.status_code, 200)
            review = started.json()
            self.assertEqual(review["original_text"], text)
            self.assertEqual(review["redacted_text"], f"[PERSON]\n[EMAIL_ADDRESS]\n{project}")
            self.assertEqual([
                text[item["start"]:item["end"]]
                for item in review["detected_items"] if item["category"] == "PERSON"
            ], ["Alex Morgan"])
            preview = client.post("/resume/workflow/preview", json={
                "session_id": review["session_id"], "version": review["version"],
                "working_text": review["redacted_text"],
            })
            self.assertEqual(preview.status_code, 200)
            self.assertEqual(preview.json()["outgoing_text"], review["redacted_text"])
            client.post("/resume/workflow/close", json={"session_id": review["session_id"]})

    def test_project_context_handles_a_title_merged_with_a_name(self):
        from backend.resume.resume_privacy import review_resume_text

        text = "Alex Morgan\nBackup Lab: Configured a Linux virtual machine."
        end = text.index(":") + 1
        merged = RecognizerResult("PERSON", 0, end, 0.85,
                                  recognition_metadata={"recognizer_name": "SpacyRecognizer"})
        with patch("backend.resume.resume_privacy.get_analyzer") as analyzer:
            analyzer.return_value.analyze.return_value = [merged]
            result = review_resume_text(text, initial_threshold=0.5)
        self.assertEqual(result.redacted_text, "[PERSON]\nBackup Lab: Configured a Linux virtual machine.")

    def test_reference_resume_preserves_projects_and_skills_through_preview(self):
        qualifications = "Projects: Cloud Lab\nSkills: Git, Linux, Python"
        text = (
            "Alex Morgan\nalex.morgan@example.com\n090-1234-5678\n"
            f"123 Sakura Street, Tokyo\n\n{qualifications}"
        )
        with TestClient(app) as client:
            started = client.post("/resume/workflow/start", json={"extracted_text": text})
            self.assertEqual(started.status_code, 200)
            review = started.json()
            self.assertIn(qualifications, review["redacted_text"])
            self.assertEqual({item["category"] for item in review["detected_items"]},
                             {"PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER", "ADDRESS"})
            preview = client.post("/resume/workflow/preview", json={
                "session_id": review["session_id"], "version": review["version"],
                "working_text": review["redacted_text"],
            })
            self.assertEqual(preview.status_code, 200)
            self.assertIn(qualifications, preview.json()["outgoing_text"])
            self.assertNotIn("090-1234-5678", preview.json()["outgoing_text"])
            client.post("/resume/workflow/close", json={"session_id": review["session_id"]})

    def test_rejects_blank_and_oversized_text(self):
        self.assertEqual(self.review(" \n").status_code, 422)
        self.assertEqual(self.review("a" * (MAX_REVIEW_CHARACTERS + 1)).status_code, 413)

    def test_phone_formats_and_context_preserve_original_offsets(self):
        for number in (
            "050 1234 5678", "03 1234 5678", "0120-123-456", "０９０－１２３４－５６７８",
            "(415) 555-2671", "415.555.2671", "+1 415 555 2671", "+81 (0)3 1234 5678",
            "+44 20 7946 0958", "+61 2 9374 4000", "408-1234-4320", "408‑1234‑4320",
        ):
            with self.subTest(number=number):
                text = f"Phone: {number}"
                response = self.review(text)
                self.assertEqual(response.status_code, 200)
                result = response.json()
                phones = [item for item in result["detected_items"] if item["category"] == "PHONE_NUMBER"]
                self.assertEqual([(text[item["start"]:item["end"]], item["status"]) for item in phones],
                                 [(number, "automatic_redaction")])
                self.assertEqual(result["redacted_text"], "Phone: [PHONE_NUMBER]")

    def test_ambiguous_phone_shape_stays_visible_and_nonphone_context_is_ignored(self):
        text = (
            "408-1234-4320\nDates: 2024-01-05 and 2020–2024\n"
            "Project stats: 408-1234-4320\nProject ID: 415-555-2671\n"
            "Response volume: 415-555-2671 records"
        )
        response = self.review(text)
        self.assertEqual(response.status_code, 200)
        result = response.json()
        phones = [item for item in result["detected_items"] if item["category"] == "PHONE_NUMBER"]
        self.assertEqual([(item["start"], item["end"], item["status"]) for item in phones],
                         [(0, len("408-1234-4320"), "review_required")])
        self.assertEqual(result["redacted_text"], text)

    def test_returns_clear_error_if_local_model_is_unavailable(self):
        with patch("backend.resume.resume_privacy.get_analyzer", side_effect=ReviewUnavailableError):
            response = self.review("Fictional resume")
        self.assertEqual(response.status_code, 503)
        self.assertIn("Local resume review", response.json()["detail"])
