import unittest

from backend.jobs.job_matching_score import AssessedRequirement, MatchScore, score_mandatory_requirements


def mandatory_requirements(achieved, total):
    return [
        AssessedRequirement(
            f"Fictional requirement {index + 1}", "mandatory",
            "demonstrated" if index < achieved else "not_evidenced",
        )
        for index in range(total)
    ]


class JobMatchingScoreTests(unittest.TestCase):
    def test_mandatory_only_boundaries(self):
        cases = (
            (5, 5, 100, "strong_match"),
            (4, 5, 80, "medium_match"),
            (3, 5, 60, "weak_match"),
            (9, 10, 90, "medium_match"),
            (0, 5, 0, "weak_match"),
            (79, 99, 7900 / 99, "weak_match"),
        )
        for achieved, total, percentage, category in cases:
            with self.subTest(achieved=achieved, total=total):
                score = score_mandatory_requirements(mandatory_requirements(achieved, total))
                self.assertEqual(score, MatchScore(category, percentage, achieved, total))

    def test_partial_evidence_adds_no_credit_but_stays_in_denominator(self):
        requirements = mandatory_requirements(3, 4) + [
            AssessedRequirement("Manage an event budget", "mandatory", "partially_demonstrated"),
        ]
        self.assertEqual(score_mandatory_requirements(requirements), MatchScore("weak_match", 60, 3, 5))

    def test_preferred_qualifications_do_not_change_score(self):
        mandatory = mandatory_requirements(4, 5)
        expected = score_mandatory_requirements(mandatory)
        for status in ("demonstrated", "partially_demonstrated", "not_evidenced"):
            with self.subTest(status=status):
                preferred = AssessedRequirement("Prepare event handouts", "preferred", status)
                self.assertEqual(score_mandatory_requirements([preferred, *mandatory]), expected)

    def test_no_mandatory_requirements_has_no_percentage(self):
        preferred = AssessedRequirement("Prepare event handouts", "preferred", "demonstrated")
        for requirements in ([], [preferred]):
            self.assertEqual(
                score_mandatory_requirements(requirements),
                MatchScore("insufficient_information", None, 0, 0),
            )

    def test_unreliable_assessment_has_no_percentage(self):
        self.assertEqual(
            score_mandatory_requirements(mandatory_requirements(5, 5), reliable=False),
            MatchScore("insufficient_information", None, 5, 5),
        )

    def test_invalid_inputs_are_rejected(self):
        for text, priority, status in (
            (" ", "mandatory", "demonstrated"),
            ("Prepare a budget", "optional", "demonstrated"),
            ("Prepare a budget", "mandatory", "maybe"),
        ):
            with self.subTest(text=text, priority=priority, status=status):
                with self.assertRaises(ValueError):
                    AssessedRequirement(text, priority, status)
        with self.assertRaises(TypeError):
            score_mandatory_requirements(["Prepare a budget"])
        with self.assertRaises(ValueError):
            score_mandatory_requirements([], reliable="false")

    def test_duplicate_mandatory_items_are_rejected(self):
        original = AssessedRequirement("Prepare a budget", "mandatory", "demonstrated")
        for duplicate in (
            original,
            AssessedRequirement("  PREPARE A  BUDGET  ", "mandatory", "not_evidenced"),
        ):
            with self.subTest(duplicate=duplicate):
                with self.assertRaisesRegex(ValueError, "Duplicate mandatory requirement"):
                    score_mandatory_requirements([original, duplicate])
