import unittest
from unittest.mock import MagicMock, patch

import psycopg
from presidio_analyzer import RecognizerResult

from backend.jobs.job_skill_match import skill_keywords
from backend.api.resume_workflow import protect_recommendation_text
from backend.db.technical_terminology import _terms_for_interval, technical_terms


class TechnicalTerminologyTests(unittest.TestCase):
    def setUp(self):
        _terms_for_interval.cache_clear()
        self.addCleanup(_terms_for_interval.cache_clear)
        self.connect = self.enterContext(patch("backend.db.technical_terminology.connect_db"))
        self.cursor = MagicMock()
        self.connect.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value = self.cursor
        self.cursor.fetchall.return_value = [
            ("Ruby", [], ["language"], True),
            ("Azure", ["Microsoft Azure"], ["platform"], True),
            ("Linux", [], ["kernel"], True),
            ("Helm", [], ["chart"], False),
        ]

    def test_one_catalog_query_per_cache_interval_with_case_insensitive_aliases(self):
        with patch("backend.db.technical_terminology.monotonic", return_value=0):
            terms = technical_terms()
            self.assertEqual(terms["microsoft azure"], (("platform",), True))
            self.assertIs(technical_terms(), terms)
        self.cursor.execute.assert_called_once()
        self.assertNotIn("WHERE", self.cursor.execute.call_args.args[0])
        with patch("backend.db.technical_terminology.monotonic", return_value=60):
            self.assertEqual(technical_terms(), terms)
        self.assertEqual(self.cursor.execute.call_count, 2)

    def test_conflicting_alias_is_ignored(self):
        self.cursor.fetchall.return_value.append(("Another Tool", ["Helm"], ["service"], False))
        self.assertNotIn("helm", technical_terms())

    def test_resume_privacy_preserves_skills_and_redacts_contact_details(self):
        technical = (
            "Experience with Docker and Redis\n"
            "Developed applications using React and Python\n"
            "Experience using Ruby\n"
            "Used Google Cloud and Microsoft Azure\n"
            "Skills: JSON, Linux,\n"
            "Helm, PostgreSQL\n"
        )
        contacts = (
            "Ruby Johnson worked on the project.\n"
            "My name is Python Lee\n"
            "Email: docker.redis@example.test\n"
            "Address: 42 Python Lane\n"
        )
        protected = protect_recommendation_text(contacts + technical, matching_context=True)
        self.assertTrue(protected.endswith(technical), protected)
        for value in ("Ruby Johnson", "Python Lee", "docker.redis@example.test", "42 Python Lane"):
            self.assertNotIn(value, protected)
        self.assertIn("My name is Jordan Sampleton", protected)
        self.assertIn("Email: candidate@example.com", protected)
        self.assertIn("Address: 100 Example Lane", protected)
        self.assertEqual(skill_keywords(protected, resume=True), skill_keywords(technical, resume=True))

    def test_catalog_failure_retains_existing_privacy_processing(self):
        self.connect.side_effect = psycopg.OperationalError("fixture")
        text = "My name is Python Lee\nSkills: Python, Docker\nEmail: ruby@example.test"
        protected = protect_recommendation_text(text, matching_context=True)
        self.assertIn("Skills: Python, Docker", protected)
        self.assertNotIn("Python Lee", protected)
        self.assertNotIn("ruby@example.test", protected)
        self.assertEqual(technical_terms(), {})
        self.connect.assert_called_once()

    def test_database_terms_need_context_and_unknown_terms_are_not_exempted(self):
        from backend.resume.resume_privacy import is_resume_technical_term

        terms = technical_terms()
        for text, term, expected in (
            ("Maintained a Helm chart", "Helm", True),
            ("Name: Helm", "Helm", False),
            ("Ruby Johnson worked on the project", "Ruby", False),
            ("Experience using Ruby", "Ruby", True),
            ("Experience with Unrecognized", "Unrecognized", False),
        ):
            with self.subTest(text=text):
                start = text.index(term)
                self.assertEqual(is_resume_technical_term(text, start, start + len(term), terms), expected)

    def test_catalog_term_exemption_applies_only_to_technical_model_hits(self):
        text = "Maintained a Helm chart\nName: Helm"
        positions = [text.index("Helm"), text.rindex("Helm")]
        hits = [
            RecognizerResult("PERSON", start, start + 4, 0.9,
                             recognition_metadata={"recognizer_name": "SpacyRecognizer"})
            for start in positions
        ]
        with patch("backend.resume.resume_privacy.get_analyzer") as analyzer:
            analyzer.return_value.analyze.return_value = hits
            self.assertEqual(protect_recommendation_text(text), "Maintained a Helm chart\nName: Jordan Sampleton")
            _terms_for_interval.cache_clear()
            self.cursor.fetchall.return_value = []
            self.assertEqual(protect_recommendation_text(text),
                             "Maintained a Jordan Sampleton chart\nName: Jordan Sampleton")
