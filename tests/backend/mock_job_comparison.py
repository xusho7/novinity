from tests.backend.mock_resume_analysis import EVIDENCE

MANDATORY_REQUIREMENT = "Maintain an activity tracker for outreach programs."
PREFERRED_REQUIREMENT = "Coordinate volunteer schedules."
FICTIONAL_JOB = {
    "company": "Example Community Center",
    "position": "Community Program Coordinator",
    "description": f"Required: {MANDATORY_REQUIREMENT}\nPreferred: {PREFERRED_REQUIREMENT}",
}

MOCK_COMPARISON_EVIDENCE = {
    "job_requirements": [
        {
            "requirement": MANDATORY_REQUIREMENT,
            "priority": "mandatory",
            "status": "partially_demonstrated",
            "resume_evidence": [EVIDENCE],
            "critical": False,
            "evidence_gap": "The tracker example does not show outreach reporting.",
            "next_step": "clarify_resume",
        },
        {
            "requirement": PREFERRED_REQUIREMENT,
            "priority": "preferred",
            "status": "not_evidenced",
            "resume_evidence": [],
            "critical": False,
            "evidence_gap": "The resume does not show volunteer scheduling.",
            "next_step": "develop_skill",
        },
    ],
    "demonstrated_skills": [{"skill": "Python", "evidence": EVIDENCE}],
    "strengths": [{
        "requirement": MANDATORY_REQUIREMENT,
        "evidence": EVIDENCE,
        "explanation": "Building a tracker is relevant to outreach reporting. Outreach work itself is not evidenced.",
        "kind": "transferable",
    }],
    "posting_uncertainty": None,
    "resume_uncertainty": None,
    "prioritized_skills": [
        {
            "skill": "Outreach activity tracking",
            "requirement": MANDATORY_REQUIREMENT,
            "priority": "high",
            "reason": "The tracker project is relevant practice. The resume does not show outreach reporting.",
        },
        {
            "skill": "Volunteer scheduling",
            "requirement": PREFERRED_REQUIREMENT,
            "priority": "medium",
            "reason": "The posting prefers scheduling experience, and the resume does not show it.",
        },
    ],
    "learning_roadmap": [{
        "skill": "Outreach activity tracking",
        "timeline": "1–2 weeks",
        "exercises": ["Record dates and attendance for five fictional outreach events."],
        "project_ideas": ["Adapt the tracker into a sample outreach log and weekly summary."],
    }, {
        "skill": "Volunteer scheduling",
        "timeline": "1 week",
        "exercises": ["Build a weekly rota from fictional availability and identify coverage gaps."],
        "project_ideas": ["Set up a volunteer schedule with backup assignments for a fictional event."],
    }],
    "demonstration_suggestions": [
        {"context": "resume", "suggestion": "Describe the tracker you actually built and the tools you used.", "evidence": EVIDENCE},
        {"context": "interview", "suggestion": "Once completed, explain the sample rota and how you handled gaps.", "evidence": None},
    ],
}

MOCK_COMPARISON = {
    **MOCK_COMPARISON_EVIDENCE,
    "assessment": {
        "category": "good_match",
        "mandatory_evidence_score": 50.0,
        "summary": "Your resume earns at least half of the mandatory evidence points. Review the requirements that are only partly demonstrated or not evidenced.",
    },
}

STRONG_JOB = {
    "company": "Example Community Center",
    "position": "Program Data Assistant",
    "description": "Required: Python.\nPreferred: PostgreSQL.",
}

STRONG_COMPARISON_EVIDENCE = {
    "job_requirements": [{
        "requirement": skill, "priority": priority, "status": "demonstrated", "resume_evidence": [EVIDENCE],
        "critical": False, "evidence_gap": None, "next_step": None,
    } for skill, priority in (("Python", "mandatory"), ("PostgreSQL", "preferred"))],
    "demonstrated_skills": [
        {"skill": skill, "evidence": EVIDENCE} for skill in ("Python", "PostgreSQL")
    ],
    "strengths": [{
        "requirement": "Python", "evidence": EVIDENCE, "kind": "direct",
        "explanation": "The tracker explicitly used the required language.",
    }],
    "posting_uncertainty": None,
    "resume_uncertainty": None,
    "prioritized_skills": [],
    "learning_roadmap": [],
    "demonstration_suggestions": [{
        "context": "interview", "suggestion": "Explain how you used Python and PostgreSQL in the tracker.",
        "evidence": EVIDENCE,
    }],
}
