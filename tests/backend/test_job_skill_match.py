import unittest

from backend.jobs.job_discovery import Posting, rank_keyword_postings
from backend.jobs.job_matching import mandatory_source_requirements
from backend.jobs.job_skill_match import keyword_coverage, mandatory_skills, skill_keywords


class JobSkillMatchTests(unittest.TestCase):
    def test_autonomous_driving_posting_excludes_preferred_linux_and_responsibilities(self):
        minimum = (
            "Bachelor's degree in engineering.",
            "Two years of professional software development experience.",
            "Professional proficiency in Japanese.",
            "Experience with C or C++ or MATLAB/Simulink.",
        )
        for heading in ("NICE TO HAVES", "## Nice-to-Haves", "**Nice to haves:**",
                        "<h3>Nice to haves</h3>"):
            with self.subTest(heading=heading):
                description = "\n".join((
                    "Responsibilities", "- Develop simulation tools using Python.",
                    "MINIMUM QUALIFICATIONS", *(f"- {item}" for item in minimum),
                    heading, "- Linux.",
                ))
                self.assertEqual(mandatory_skills(description), set())
                self.assertIsNone(keyword_coverage({"Linux"}, mandatory_skills(description)))
                if not heading.startswith("<"):
                    self.assertEqual(mandatory_source_requirements(description), set(minimum))

    def test_plural_preferred_heading_does_not_drop_independent_required_skill(self):
        description = "Minimum qualifications\n- Use Python.\nNice to haves\n- Linux."
        required = mandatory_skills(description)
        self.assertEqual(required, {"Python"})
        self.assertEqual(keyword_coverage({"Linux"}, required).percentage, 0)

    def test_exact_case_aliases_and_boundaries(self):
        self.assertEqual(skill_keywords("python POSTGRESQL JS React.js Git"), {
            "Python", "PostgreSQL", "JavaScript", "React", "Git",
        })
        self.assertEqual(skill_keywords("Django JavaScript GitHub"), {"Django", "JavaScript", "GitHub"})
        self.assertEqual(skill_keywords("Express.js JavaScriptExtra"), set())
        self.assertEqual(skill_keywords("Use go and Java."), {"Go", "Java"})
        self.assertEqual(skill_keywords("We go the extra mile."), set())

    def test_partial_zero_and_missing_skill_data(self):
        required = mandatory_skills("Required skills:\n- Python and PostgreSQL.\nPreferred:\n- AWS.")
        self.assertEqual(required, {"Python", "PostgreSQL"})
        partial = keyword_coverage({"Python", "AWS"}, required)
        self.assertEqual((partial.matched_skills, partial.missing_skills, partial.percentage), (["Python"], ["PostgreSQL"], 50))
        self.assertEqual(keyword_coverage({"AWS"}, required).percentage, 0)
        self.assertIsNone(keyword_coverage({"JavaScript"}, mandatory_skills("Preferred: JavaScript.")))
        self.assertIsNone(keyword_coverage({"JavaScript"}, mandatory_skills("Required: JavaScript or Java.")))
        self.assertIsNone(keyword_coverage({"Python"}, mandatory_skills("Required: Python or equivalent.")))
        self.assertEqual(mandatory_skills("Required: CI/CD with Python and Git."), {"Python", "Git"})
        self.assertEqual(mandatory_skills("Required: Python/Java."), set())
        self.assertEqual(mandatory_skills("Applicants must have 3 years of professional Python experience."), {"Python"})
        self.assertEqual(mandatory_skills("<h3>Required skills</h3><ul><li>React.js</li><li>JS</li></ul>"), {"React", "JavaScript"})

    def test_independent_required_skills_survive_ambiguous_alternatives(self):
        for description in (
            "Required:\n- SQL.\n- Python or JavaScript.",
            "Required:\n- Python/JavaScript.\n- SQL.",
            "Required: Python or equivalent; SQL.",
            "Required: Python or Crystal; SQL.",
        ):
            with self.subTest(description=description):
                self.assertEqual(mandatory_skills(description), {"SQL"})
                self.assertEqual(keyword_coverage({"Python"}, mandatory_skills(description)).percentage, 0)

    def test_resume_ignores_contact_links_and_clear_negation(self):
        self.assertEqual(skill_keywords("python@example.test\nhttps://example.test/Java\nSkills: JavaScript\nNo experience with Go.", resume=True),
                         {"JavaScript"})

    def test_rank_three_postings_including_zero_coverage(self):
        resume = skill_keywords("Python and React.js")
        scored = []
        for i, required in enumerate(("Git", "Python and Git", "Python and React"), 1):
            job = Posting(str(i), "Software Engineer", "Fixture Co", "Tokyo", "", "https://example.invalid/job", None, "junior")
            scored.append((job, keyword_coverage(resume, mandatory_skills(f"Required: {required}"))))
        ranked = rank_keyword_postings(scored, ["software engineer"], "early_career")
        self.assertEqual([(job.id, match.percentage) for job, match in ranked], [("3", 100), ("2", 50), ("1", 0)])
