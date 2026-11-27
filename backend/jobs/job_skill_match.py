"""Local technical keyword coverage. A keyword is not evidence of qualification."""

from dataclasses import dataclass
import re

from backend.jobs.job_matching import LIST_MARKER, REQUIREMENT_HEADING, explicit_priority, heading_text

SKILL_ALIASES = {
    "Python": (), "JavaScript": ("JS",), "TypeScript": ("TS",),
    "Java": (), "Go": ("Golang",), "C++": (), "C#": ("C Sharp",),
    "Rust": (), "Ruby": (), "PHP": (), "Scala": (), "Kotlin": (), "Swift": (),
    "SQL": (), "PostgreSQL": ("Postgres",), "MySQL": (), "SQLite": (), "MongoDB": (), "Redis": (),
    "React": ("React.js", "ReactJS"), "Vue": ("Vue.js", "VueJS"), "Angular": (),
    "Node.js": ("NodeJS",), "Next.js": ("NextJS",), "FastAPI": (), "Django": (),
    "Flask": (), "Spring Boot": (), ".NET": ("dotnet",), "HTML": (), "CSS": (),
    "Git": (), "GitHub Actions": (), "GitHub": (), "GitLab": (), "pytest": (), "Jest": (),
    "Docker": (), "Kubernetes": ("K8s",), "Terraform": (), "Ansible": (), "Jenkins": (),
    "Linux": (), "Bash": (), "PowerShell": (), "AWS": ("Amazon Web Services",),
    "Azure": ("Microsoft Azure",), "Google Cloud": ("GCP", "Google Cloud Platform"),
    "REST APIs": ("REST API", "RESTful API", "RESTful APIs"),
    "GraphQL": (), "Kafka": (), "Spark": ("Apache Spark",),
    "Tableau": (), "Power BI": (), "Excel": ("Microsoft Excel",), "Pandas": (),
}

ALIASES = {alias.casefold(): skill for skill, aliases in SKILL_ALIASES.items() for alias in (skill, *aliases)}
KEYWORDS = re.compile(
    r"(?<![\w+#.])(?:" + "|".join(map(re.escape, sorted(ALIASES, key=len, reverse=True))) + r")(?![\w+#]|\.\w)",
    re.I,
)
CONTACT = re.compile(r"https?://\S+|\b\S+@\S+")
PREFERRED = re.compile(r"\b(?:preferred|optional|nice[- ]to[- ]have|bonus|desirable|not required)\b", re.I)
ALTERNATIVE = re.compile(r"\bor\b|\bone of\b", re.I)
NON_ASSERTED = re.compile(
    r"\b(?:no|without|never|not familiar with|no experience with|interested in|want to learn|plan to learn|learning)\b",
    re.I,
)
MARKUP = re.compile(r"</?(?:p|ul|ol|div|strong|b|em|h[1-6]|li)\s*>|<br\s*/?>", re.I)
EXPLICIT_SKILL_REQUIREMENT = re.compile(r"\bmust (?:know|use|be familiar with)\b", re.I)
REQUIRED_SKILL_HEADINGS = {"requirements", "technical requirements", "required technical skills", "mandatory skills"}


@dataclass(frozen=True)
class KeywordCoverage:
    matched_skills: list[str]
    missing_skills: list[str]

    @property
    def percentage(self):
        return 100 * len(self.matched_skills) / (len(self.matched_skills) + len(self.missing_skills))


def skill_keywords(text: str, *, resume=False) -> set[str]:
    skills = set()
    for clause in re.split(r"[\n;]|(?<=[.!?])\s+|\b(?:but|however)\b", CONTACT.sub(" ", text), flags=re.I):
        if resume and NON_ASSERTED.search(clause):
            continue
        for match in KEYWORDS.finditer(clause):
            term = match[0].casefold()
            if term == "go" and not (
                re.fullmatch(r"[\s*•,.()\-]*go[\s*•,.()\-]*", clause, re.I)
                or re.search(r"\b(?:with|in|use|using|languages?|skills?|programming)\s*:?\s*$|[,|/]\s*$",
                             clause[:match.start()], re.I)
                or re.match(r"\s*(?:[,|/]|programming|experience|development)", clause[match.end():], re.I)
            ):
                continue
            skills.add(ALIASES[term])
    return skills


def qualification_lines(description: str):
    section = None
    text = MARKUP.sub(lambda match: "" if match[0].strip("/<> ").casefold() in {"strong", "b", "em"} else "\n", description)
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        marker = LIST_MARKER.match(line)
        if marker:
            line = line[marker.end():].strip()
        if not marker:
            heading = skill_section(line)
            if heading:
                section = heading
                continue
            title, separator, detail = line.partition(":")
            heading = skill_section(title) if separator else None
            if heading:
                section = heading
                line = detail.strip()
            elif line.endswith(":") or line.startswith("#"):
                section = None
                continue
        for part in line.split(";"):
            wording = explicit_priority(part.strip())
            yield section, wording, part


def preferred_qualification_lines(description: str):
    for section, wording, part in qualification_lines(description):
        if wording == "preferred" or (section == "preferred" and wording != "mandatory"):
            yield part


def mandatory_skills(description: str) -> set[str]:
    skills = set()
    for section, wording, part in qualification_lines(description):
        if section == "preferred" or wording == "preferred":
            continue
        found = skill_keywords(part)
        if not found:
            continue
        required = section in {"mandatory", "basic"} or wording == "mandatory" or EXPLICIT_SKILL_REQUIREMENT.search(part)
        if required and PREFERRED.search(part):
            continue
        if required:
            # An unresolved alternative is not a list of independently mandatory skills.
            terms = list(KEYWORDS.finditer(part))
            slash_alternative = any(re.fullmatch(r"\s*/\s*", part[left.end():right.start()])
                                    for left, right in zip(terms, terms[1:]))
            if ALTERNATIVE.search(part) or slash_alternative:
                continue
            skills.update(found)
    return skills


def skill_section(text):
    name = heading_text(text)
    if name.casefold() in REQUIRED_SKILL_HEADINGS:
        return "mandatory"
    heading = REQUIREMENT_HEADING.fullmatch(name)
    return heading.lastgroup if heading else None


def keyword_coverage(resume_skills: set[str], required: set[str]) -> KeywordCoverage | None:
    if not required:
        return None
    return KeywordCoverage(sorted(required & resume_skills), sorted(required - resume_skills))
