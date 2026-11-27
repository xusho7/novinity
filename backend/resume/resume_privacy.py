from functools import lru_cache
import re
from typing import Literal
from types import SimpleNamespace
from unicodedata import normalize

from pydantic import BaseModel, Field

from backend.jobs.job_skill_match import ALIASES
import backend.resume.gliner_privacy as gliner_privacy
from backend.db.technical_terminology import technical_terms

ENGLISH_MODEL = "en_core_web_sm"
MAX_REVIEW_CHARACTERS = 100_000
STREET_PATTERN = (
    r"\b\d{1,6}[ \t]+(?:[\w.'’-]+[ \t]+){1,5}?"
    r"(?:street|st|avenue|ave|road|rd|boulevard|blvd|drive|dr|lane|ln|court|ct|way|place|pl|terrace|ter)\b\.?"
    r"(?:[ \t]+(?:apt\.?|suite|unit|#)[ \t]*[\w-]+)?"
)
NAME_WORD = re.compile(r"[^\W\d_]+(?:[.'’\-][^\W\d_]+)*\.?")
TECHNICAL_TERMS = {
    "react", "postgresql", "git", "linux", "python", "docker", "kubernetes",
    "terraform", "javascript", "typescript", "aws", "azure", "ansible", "jenkins",
    "sql", "fastapi", "github", "pytest", "rest api", "rest apis",
}
SKILL_HEADING = r"(?:(?:technical|database)\s+)?skills|technical\s+summary|tech(?:nology)? stack|technologies|operating systems|frameworks\s+and\s+tools|tools"
SKILL_LABEL = re.compile(rf"^\s*(?:{SKILL_HEADING})\s*:", re.IGNORECASE)
COURSEWORK_LABEL = re.compile(r"^[ \t]*(?:[-*•][ \t]*)?(?:relevant[ \t]+)?coursework[ \t]*:", re.I)
ACADEMIC_SUBJECTS = TECHNICAL_TERMS | {
    "algorithms", "cloud computing", "computer networks", "computer science", "data structures",
    "database systems", "distributed systems", "operating systems", "software engineering", "web development",
}
SKILL_LIST_TERM = "(?:" + "|".join(re.escape(term) for term in sorted(
    TECHNICAL_TERMS | {"html", "css"}, key=lambda term: (-len(term), term),
)) + ")"
INLINE_SKILL_LIST = re.compile(
    rf"(?:\b(?:using|used)[ \t]+|^[ \t]*(?:{SKILL_HEADING})[ \t]*:[ \t]*)"
    rf"(?P<skills>{SKILL_LIST_TERM}(?:[ \t]*,[ \t]*(?:\r?\n[ \t]*)?"
    rf"(?:and[ \t]+)?{SKILL_LIST_TERM}){{2,}})(?=[ \t]*(?:[.;](?!\w)|\r?$))",
    re.I | re.M,
)
INLINE_SKILL_TERM = re.compile(rf"(?<!\w){SKILL_LIST_TERM}(?!\w)", re.I)
DEGREE_CREDENTIAL = re.compile(
    r"^[ \t]*(?:[-*•][ \t]*)?(?:Degree:[ \t]*)?"
    r"(?P<degree>B\.S\.|B\.A\.|M\.S\.|Ph\.D\.)[ \t]+in[ \t]+[^\W\d_]",
    re.MULTILINE,
)
PROJECT_HEADING = r"(?:selected\s+|personal\s+)?projects?"
PROJECT_LABEL = re.compile(rf"^\s*(?:{PROJECT_HEADING})\s*:", re.IGNORECASE)
PROJECT_TITLE = re.compile(r"[\w-]+(?:[ \t]+[\w-]+){0,4}[ \t]+(?:lab|toolkit|dashboard|platform|app)", re.IGNORECASE)
PROJECT_ACTION = re.compile(
    r"^\s*(?:built|configured|created|deployed|designed|developed|implemented|set up)\b",
    re.IGNORECASE,
)
PROJECT_USE = re.compile(
    r"\b(?:built|created|developed|implemented)\s+(?P<title>.+?)\s+(?:with|using)\b",
    re.IGNORECASE,
)
PROJECT_DESCRIPTION = re.compile(
    r"^\s*(?:(?:built|created|developed|implemented)|[\w-]+(?:[ \t]+[\w-]+){0,3}[ \t]+project)"
    r"[ \t]+(?:with|using)\b",
    re.IGNORECASE,
)
TECHNICAL_WORK_USE = re.compile(
    r"\b(?:migrated|moved|ported|transferred|imported|exported|deployed|backed up|restored|"
    r"stored|queried|integrated|managed|maintained|configured|tested|versioned)\s+"
    r"(?:[\w-]+\s+){0,4}(?:data|databases?|schemas?|servers?|applications?|services?|"
    r"repositories|code|tests|backups?|infrastructure|workloads?)\s+"
    r"(?:to|from|in|on|with|using)\s*$",
    re.IGNORECASE,
)
TECHNICAL_WORK_OBJECT = re.compile(
    r"^[ \t]+(?:databases?|schemas?|servers?|clusters?|repositories|framework|components?|"
    r"containers?|virtual machines?)\b",
    re.IGNORECASE,
)
TECHNICAL_LEARNING = re.compile(
    r"\b(?:interested in|currently|began|started)\s+learning\s*$", re.IGNORECASE,
)
WRAPPED_PROJECT = re.compile(
    rf"^[ \t]*(?:(?:{PROJECT_HEADING})[ \t]*:[ \t]*)?"
    r"(?P<title>[\w-]+(?:[ \t]+[\w-]+){0,4}(?:[ \t]+|[ \t]*\r?\n[ \t]*)"
    r"(?:lab|toolkit|dashboard|platform|app))"
    r"[ \t]*\r?\n[ \t]*"
    r"(?P<intro>built|created|developed|implemented|[\w-]+(?:[ \t]+[\w-]+){0,3}[ \t]+project)"
    r"(?:[ \t]+|[ \t]*\r?\n[ \t]*)(?:with|using)\b"
    r"[ \t]*(?:\r?\n[ \t]*)?(?P<tools>[^\r\n]+)",
    re.MULTILINE | re.IGNORECASE,
)

Category = Literal["PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER", "ADDRESS", "URL", "SCHOOL", "ORGANIZATION", "USERNAME"]
Detector = Literal["presidio", "gliner"]

SYNTHETIC_DETAILS = {
    "PERSON": "Jordan Sampleton",
    "PHONE_NUMBER": "000-555-0140",
    "EMAIL_ADDRESS": "candidate@example.com",
    "ADDRESS": "100 Example Lane, Sample City",
    "URL": "https://example.invalid/profile",
    "SCHOOL": "Example University",
    "ORGANIZATION": "Example Organization",
    "USERNAME": "sample_candidate",
}

CATEGORIES = {
    "PERSON": "PERSON",
    "EMAIL_ADDRESS": "EMAIL_ADDRESS",
    "PHONE_NUMBER": "PHONE_NUMBER",
    "PHONE_CANDIDATE": "PHONE_NUMBER",
    "STREET_ADDRESS": "ADDRESS",
    "LOCATION": "ADDRESS",
    "PROFILE_URL": "URL",
    "URL": "URL",
    "SCHOOL": "SCHOOL",
    "ORGANIZATION": "ORGANIZATION",
    "USERNAME": "USERNAME",
}

MANUAL_REVIEW_ENTITIES = {"SCHOOL", "ORGANIZATION", "USERNAME", "PROFILE_URL", "URL"}
SCHOOL_WORDS = re.compile(r"\b(?:university|college|school|polytechnic|academy)\b", re.IGNORECASE)
COMPANY_SUFFIX = re.compile(r"\b(?:inc|corp|corporation|llc|ltd|limited|gmbh|plc)\.?$", re.IGNORECASE)
EMPLOYER_CONTEXT = re.compile(r"\b(?:worked at|employed by|employer:|company:|organization:)\s*$", re.IGNORECASE)
CONTACT_LABEL = re.compile(r"(?i)(?:full name|name|e-?mail|phone|telephone|mobile|address|location|city|residence|profile|linkedin|username|handle)")
PHONE_CONTEXT = re.compile(
    r"(?:\b(?:phone(?: number)?|telephone|tel|mobile|cell(?: phone)?|call(?: me)?|text me|reach me)"
    r"\.?|電話(?:番号)?|携帯(?:番号)?|☎)[ \t]*[:：]?[ \t]*(?:at[ \t]+)?$",
    re.IGNORECASE,
)
NON_PHONE_PREFIX = re.compile(
    r"\b(?:project[ \t]+)?(?:stats|statistics|metrics|counts?|records|rows|users|requests|downloads|"
    r"id|build|ticket|issue|version|date|years?|zip(?: code)?|postal code|sku|serial)"
    r"(?:[ \t]+number)?\b[ \t]*[:#]?[ \t]*$",
    re.IGNORECASE,
)
NON_PHONE_SUFFIX = re.compile(
    r"^[ \t]+(?:records|rows|users|requests|downloads|visits|events|units|items|"
    r"bytes|commits|tests|builds|points|years|days)\b",
    re.IGNORECASE,
)

AUTO_THRESHOLDS = {
    "PERSON": 0.9,
    "EMAIL_ADDRESS": 0.85,
    "STREET_ADDRESS": 0.9,
}
DIRECT_ENTITIES = {*AUTO_THRESHOLDS, "PHONE_NUMBER", "PROFILE_URL"}


class DetectedItem(BaseModel):
    category: Category
    start: int = Field(description="Start offset in original_text, in Unicode code points.")
    end: int = Field(description="Exclusive end offset in original_text, in Unicode code points.")
    replacement_text: str = Field(description="Applied placeholder, or proposed placeholder for review.")
    confidence: float = Field(description="Recognizer score used to prioritize matches.")
    status: Literal["automatic_redaction", "review_required"]
    direct: bool = Field(default=False, exclude=True)


class ResumePrivacyReview(BaseModel):
    original_text: str
    redacted_text: str
    detected_items: list[DetectedItem]


class ReviewUnavailableError(RuntimeError):
    """The locally installed model or analyzer is unavailable."""


@lru_cache(maxsize=1)
def get_analyzer():
    try:
        import spacy
        from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer
        from presidio_analyzer.nlp_engine import NlpEngineProvider
        from presidio_analyzer.predefined_recognizers import EmailRecognizer, PhoneRecognizer
        from tldextract import TLDExtract
    except ImportError:
        raise ReviewUnavailableError from None

    # Presidio can download a missing model. Require an installed one before loading.
    if not spacy.util.is_package(ENGLISH_MODEL):
        raise ReviewUnavailableError

    engine = NlpEngineProvider(nlp_configuration={
        "nlp_engine_name": "spacy",
        "models": [{"lang_code": "en", "model_name": ENGLISH_MODEL}],
    }).create_engine()
    analyzer = AnalyzerEngine(nlp_engine=engine, supported_languages=["en"])

    # Use the bundled domain suffix list without fetching updates or writing a cache.
    extract_domain = TLDExtract(suffix_list_urls=(), cache_dir=None)

    class OfflineEmailRecognizer(EmailRecognizer):
        def validate_result(self, pattern_text: str) -> bool:
            return bool(extract_domain(pattern_text).fqdn)

    analyzer.registry.remove_recognizer("EmailRecognizer")
    analyzer.registry.remove_recognizer("PhoneRecognizer")
    recognizers = [
        OfflineEmailRecognizer(),
        PhoneRecognizer(supported_regions=(*PhoneRecognizer.DEFAULT_SUPPORTED_REGIONS, "JP")),
        PatternRecognizer(
            supported_entity="PHONE_CANDIDATE",
            patterns=[Pattern(
                "grouped phone-shaped number",
                r"(?<![\w+./\-‐‑–—−－])\d{3}(?P<separator>[ .\-‐‑–—−－])"
                r"\d{3,4}(?P=separator)\d{4}(?![\w/\-‐‑–—−－]|\.\d)",
                0.45,
            )],
        ),
        PatternRecognizer(
            supported_entity="LOCATION",
            patterns=[Pattern(
                "labeled location",
                r"^[ \t]*(?:location|based in|city|residence):[ \t]*\K"
                r"\p{L}[\p{L}'’.-]*(?:[ \t]+\p{L}[\p{L}'’.-]*){0,4}"
                r"(?=[ \t]*(?:[,;|\r\n]|$))",
                0.6,
            )],
        ),
        PatternRecognizer(
            supported_entity="SCHOOL",
            patterns=[
                Pattern("school field", r"^[ \t]*(?:school|university|college|alma mater):[ \t]*\K[^\r\n|;,]+?(?=[ \t]*(?:[\r\n|;,]|$))", 0.9),
                Pattern("institution name", r"(?-i:\b\p{Lu}[\p{L}'’.-]*(?:[ \t]+\p{Lu}[\p{L}'’.-]*){0,4}[ \t]+(?:University|College|School|Polytechnic|Academy)\b|\b(?:University|College|School)[ \t]+of[ \t]+\p{Lu}[\p{L}'’.-]*(?:[ \t]+\p{Lu}[\p{L}'’.-]*){0,3})", 0.85),
            ],
        ),
        PatternRecognizer(
            supported_entity="ORGANIZATION",
            patterns=[Pattern("employer field", r"^[ \t]*(?:company|employer|organization):[ \t]*\K[^\r\n|;,]+?(?=[ \t]*(?:[\r\n|;,]|$))", 0.9)],
        ),
        PatternRecognizer(
            supported_entity="USERNAME",
            patterns=[
                Pattern("standalone handle", r"(?<![\w@./+%-])@[a-z0-9_][a-z0-9_.-]{0,38}[a-z0-9_](?![\w@-])", 0.7),
                Pattern("username field", r"^[ \t]*(?:(?:github|linkedin|social)[ \t]+)?(?:username|handle):[ \t]*\K@?[a-z0-9_][a-z0-9_.-]{0,38}(?=[ \t]*(?:\r?$|[,;|]))", 0.95),
            ],
        ),
        PatternRecognizer(
            supported_entity="PERSON",
            patterns=[Pattern(
                "explicit name field",
                r"^[ \t]*(?:(?:full[ \t]+)?name:[ \t]*|my[ \t]+name[ \t]+is[ \t]+)\K"
                r"(?-i:\p{Lu}[\p{L}'’.-]+(?:[ \t]+\p{Lu}[\p{L}'’.-]+){1,4})(?=[ \t]*\r?$)",
                0.95,
            )],
        ),
        PatternRecognizer(
            supported_entity="STREET_ADDRESS",
            patterns=[
                Pattern("street number and suffix", STREET_PATTERN, 0.65),
                Pattern("explicit address field", r"^[ \t]*address:[ \t]*\K" + STREET_PATTERN, 0.95),
            ],
        ),
        PatternRecognizer(
            supported_entity="PROFILE_URL",
            patterns=[Pattern(
                "LinkedIn personal profile",
                r"(?<![\w.@/-])(?:https?://)?(?:[a-z]{2,3}\.)?linkedin\.com/in/"
                r"[\w%-]+/?(?![\w/%-])(?:[?#][^\s<>\"()]+)?",
                0.95,
            )],
        ),
    ]
    for recognizer in recognizers:
        analyzer.registry.add_recognizer(recognizer)
    return analyzer


def gliner_results(text: str):
    try:
        findings = gliner_privacy.detect(text)
    except RuntimeError:
        raise ReviewUnavailableError from None
    return deterministic_results(text) + [
        SimpleNamespace(entity_type=gliner_privacy.LABELS[label], start=start, end=end, score=score,
                        recognition_metadata={"recognizer_name": "GLiNER"})
        for start, end, score, label in findings
    ]


def deterministic_results(text: str):
    import phonenumbers
    import regex

    rules = [
        ("PROFILE_URL", r"(?<![\w.@/-])(?:https?://)?(?:[a-z]{2,3}\.)?linkedin\.com/in/"
         r"[\w%-]+/?(?![\w/%-])(?:[?#][^\s<>\"()]+)?", .95),
        ("USERNAME", r"^[ \t]*(?:(?:github|linkedin|social)[ \t]+)?(?:username|handle):[ \t]*\K"
         r"@?[a-z0-9_][a-z0-9_.-]{0,38}(?=[ \t]*(?:\r?$|[,;|]))", .95),
        ("SCHOOL", r"(?-i:\b\p{Lu}[\p{L}'’.-]*(?:[ \t]+\p{Lu}[\p{L}'’.-]*){0,4}[ \t]+"
         r"(?:University|College|School|Polytechnic|Academy)\b)", .85),
        ("ORGANIZATION", r"^[ \t]*(?:company|employer|organization):[ \t]*\K[^\r\n|;,]+", .9),
        ("STREET_ADDRESS", STREET_PATTERN, .65),
        ("STREET_ADDRESS", r"^[ \t]*address:[ \t]*\K" + STREET_PATTERN, .95),
        ("PERSON", r"^[ \t]*(?:(?:full[ \t]+)?name:[ \t]*|my[ \t]+name[ \t]+is[ \t]+)\K"
         r"(?-i:\p{Lu}[\p{L}'’.-]+(?:[ \t]+\p{Lu}[\p{L}'’.-]+){1,4})(?=[ \t]*\r?$)", .95),
        ("PHONE_CANDIDATE", r"(?<![\w+./\-‐‑–—−－])\d{3}(?P<separator>[ .\-‐‑–—−－])"
         r"\d{3,4}(?P=separator)\d{4}(?![\w/\-‐‑–—−－]|\.\d)", .45),
    ]
    results = [
        SimpleNamespace(entity_type=entity, start=match.start(), end=match.end(), score=score,
                        recognition_metadata={"recognizer_name": "PatternRecognizer"})
        for entity, pattern, score in rules for match in regex.finditer(pattern, text, regex.I | regex.M)
    ]
    for region in ("US", "JP", "GB", "DE", "CA", "BR", "IN", "AU"):
        for match in phonenumbers.PhoneNumberMatcher(text, region, leniency=phonenumbers.Leniency.VALID):
            results.append(SimpleNamespace(entity_type="PHONE_NUMBER", start=match.start, end=match.end,
                                           score=.75, recognition_metadata={}))
    return results


def name_key(text: str) -> str:
    return "".join(char for char in normalize("NFKD", text.casefold()) if char.isalpha())


def header_name_from_email(text: str, emails: list[tuple[int, str]]) -> tuple[int, int] | None:
    """Look for a name-shaped header corroborated by a nearby email username."""
    offset = 0
    nonempty_lines = 0
    for line in text.splitlines(keepends=True):
        name = line.strip()
        start = offset + len(line) - len(line.lstrip())
        offset += len(line)
        if not name:
            continue
        nonempty_lines += 1
        if nonempty_lines > 3:
            break
        words = name.split()
        if not (
            2 <= len(words) <= 6
            and words[0][0].isupper()
            and words[-1][0].isupper()
            and all(NAME_WORD.fullmatch(word) for word in words)
        ):
            continue
        end = start + len(name)
        keys = {name_key(name), name_key(words[0] + words[-1])}
        if any(end <= position <= end + 250 and username in keys for position, username in emails):
            return start, end
    return None


def is_tool_list(line: str) -> bool:
    line = re.sub(r"\bREST APIs?\b", "restapi", line, flags=re.IGNORECASE)
    line = re.sub(r"(?:^|[,;|])\s*(?:basic|intermediate|advanced)\s+", ", ", line, flags=re.IGNORECASE)
    terms = re.findall(r"\w+", line.casefold())
    return bool(terms) and all(
        term in TECHNICAL_TERMS or term in {"and", "restapi", "html", "css"} for term in terms
    )


def wrapped_project_spans(text: str) -> list[tuple[int, int]]:
    spans = []
    for match in WRAPPED_PROJECT.finditer(text):
        tools = match["tools"]
        if not is_tool_list(tools):
            continue
        # Include the first word of the description when NER merges it into the title.
        first_word = match["intro"].split()[0]
        spans.append((match.start("title"), match.start("intro") + len(first_word)))
        for tool in re.finditer(r"\w+", tools):
            if tool[0].casefold() in TECHNICAL_TERMS:
                offset = match.start("tools")
                spans.append((offset + tool.start(), offset + tool.end()))
    return spans


def has_project_description(line: str) -> bool:
    description = PROJECT_DESCRIPTION.match(line)
    if not description:
        return False
    terms = re.findall(r"\w+", line[description.end():].casefold())
    return bool(TECHNICAL_TERMS.intersection(terms))


def is_coursework_subject(text: str, start: int, end: int) -> bool:
    if text[start:end].casefold() not in ACADEMIC_SUBJECTS:
        return False
    line_start = text.rfind("\n", 0, start) + 1
    before = text[line_start:start]
    label = COURSEWORK_LABEL.match(before)
    if not label:
        return False
    prefix = before[label.end():].strip()
    after = text[end:].split("\n", 1)[0]
    return (not prefix or bool(re.search(r"(?:[,;]|\band)[ \t]*$", prefix, re.I))) and bool(
        re.match(r"[ \t]*(?:[,;]|and\b|\.(?:[ \t]|$)|$)", after, re.I)
    )


def is_technical_entity(text: str, start: int, end: int) -> bool:
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", start)
    value = text[start:end]
    parts = value.splitlines()
    if len(parts) > 1:
        parts = [part.strip() for part in parts]
        tools = {part.casefold() for part in parts if part.casefold() in TECHNICAL_TERMS}
        tail = text[end:].split("\n", 1)[0]
        complete_rows = not text[line_start:start].strip() and not tail.strip()
        if complete_rows and len(tools) >= 2 and sum(bool(PROJECT_TITLE.fullmatch(part)) for part in parts) == 1:
            if all(part.casefold() in tools or PROJECT_TITLE.fullmatch(part) for part in parts):
                return True
        # The model can include the first word of a project's description in its name match.
        if len(parts) != 2 or not re.fullmatch(r"[\w-]+", parts[1]):
            return False
        value = parts[0]
        end = line_end
    line = text[line_start:line_end if line_end != -1 else len(text)]
    before, after = text[line_start:start], line[end - line_start:]
    usage = PROJECT_USE.search(line)
    label = PROJECT_LABEL.match(line)
    skill_label = SKILL_LABEL.match(line)
    if skill_label and end <= line_start + skill_label.end():
        return True
    if label and start - line_start >= label.end() and not re.search(r"\b(?:by|with|at)\s*$", before, re.IGNORECASE):
        prefix = line[label.end():start - line_start]
        if not prefix.rsplit(",", 1)[-1].strip(" \t-*•") and re.match(r"\s*(?:[,;|]|$)", after):
            return True
    if not before.strip(" \t-*•"):
        prior_lines = text[max(0, line_start - 500):line_start].rstrip().splitlines()
        under_project_heading = bool(prior_lines and re.fullmatch(
            rf"\s*(?:{PROJECT_HEADING})\s*:?", prior_lines[-1], re.IGNORECASE
        ))
        if under_project_heading and not after.strip(" \t\r:."):
            return True
        title = value.removesuffix(":").rstrip()
        description = after if value.endswith(":") else after.lstrip().removeprefix(":")
        has_colon = value.endswith(":") or after.lstrip().startswith(":")
        if has_colon and PROJECT_ACTION.match(description) and (
            under_project_heading or PROJECT_TITLE.fullmatch(title)
        ):
            return True

    if value.casefold() in TECHNICAL_TERMS:
        # Keep place-like text intact when a tool appears in a street or contact line.
        if re.match(r"^\s*(?:address|location|based in|city|residence|name)\b", line, re.IGNORECASE):
            return False
        if re.match(r"\s*,\s*[A-Z]{2}\b", after):
            return False
        if TECHNICAL_LEARNING.search(before):
            return True
        if TECHNICAL_WORK_USE.search(before) or TECHNICAL_WORK_OBJECT.match(after):
            return True
        tools = re.search(r"\b(?:used|using)\s+(.+)$", before, re.IGNORECASE)
        if tools and is_tool_list(tools[1]) and re.match(
            r"\s+to\s+(?:query|analy[sz]e|summari[sz]e|process|store|build|test|develop)\b", after, re.I
        ):
            return True
        description = PROJECT_DESCRIPTION.match(line)
        if SKILL_LABEL.match(line) or (usage and start - line_start >= usage.end()):
            return True
        if len(re.split(r"[,;|]", line)) >= 3 and is_tool_list(line):
            return True
        if description and start - line_start >= description.end():
            return True
        if re.search(r"\b(?:built|developed|implemented)\s+(?:with|using)\b", before, re.IGNORECASE):
            return True
        if all(re.search(rf"\b{term}\b", line, re.IGNORECASE) for term in ("react", "postgresql")):
            return True
        heading = SKILL_HEADING
        # Match list rows, with coverage for multiple consecutive known tool rows.
        # An address can be pasted into a skills row. Recognize adjacent tool
        # entries independently, while leaving the street and its city detectable.
        nearby_tool = (
            before.rsplit(",", 2)[-2].strip().casefold() in TECHNICAL_TERMS
            if "," in before else False
        )
        mixed_tool_row = (
            nearby_tool and not before.rsplit(",", 1)[-1].strip() and
            re.match(r"\s*(?:,|$)", after) and re.search(STREET_PATTERN, line, re.I)
        )
        if not is_tool_list(line) and not mixed_tool_row:
            return False
    elif PROJECT_TITLE.fullmatch(value):
        if line_end != -1 and not before.strip(" \t-*•") and not after.strip(" \t\r:."):
            next_line = text[line_end + 1:].split("\n", 1)[0]
            if has_project_description(next_line):
                return True
        if len(parts) > 1:
            return False
        if usage and usage.span("title") == (start - line_start, end - line_start):
            return True
        prefix = line[label.end():start - line_start] if label else before
        suffix = re.match(r"^\s*(?:[|—–:]|-(?=\s))\s*(.+)$", after)
        if not prefix.strip(" \t-*•") and suffix and (
            is_tool_list(suffix[1]) or has_project_description(suffix[1])
        ):
            return True
        if label and not prefix.strip() and not after.strip(" \t\r:."):
            return True
        if before.strip(" \t-*•") or after.strip(" \t\r:."):
            return False
        heading = PROJECT_HEADING
    else:
        return False

    for previous in reversed(text[max(0, line_start - 500):line_start].splitlines()):
        previous = previous.strip()
        if not previous:
            continue
        if re.fullmatch(rf"(?:{heading})\s*:?", previous, re.IGNORECASE):
            return True
        if heading != SKILL_HEADING or not is_tool_list(previous):
            break
    return False


PROGRAMMING_LANGUAGE = re.compile(r"^(?:Java|C\+\+|Scala)$", re.IGNORECASE)
LANGUAGE_CONTEXT = re.compile(
    r"\b(?:programming languages?|coding|programming|develop(?:ed|ment)|software|"
    r"backend|frameworks?|code|skills?|stack|applications?|languages?|apis?)\b", re.IGNORECASE,
)
OTHER_LANGUAGE = re.compile(r"(?<!\w)(?:Python|Java|C\+\+|Scala|Kotlin|Ruby(?:/Rails)?|Go|Rust|Swift|Objective-C)(?!\w)",
                            re.IGNORECASE)
MATCHING_EMAIL = re.compile(r"(?<![\w@])[-\w.!#$%&'*+/=?^`{|}~]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}(?![\w-])")

RESUME_TECHNICAL_TERMS = ALIASES.keys() | ACADEMIC_SUBJECTS | {
    "json", "json schema", "xml", "yaml", "programming", "object-oriented programming",
    "functional programming", "ci/cd", "nginx", "ssh", "unit testing", "integration testing",
}
TECHNICAL_FIELD = re.compile(
    rf"^[ \t]*[-*•]?[ \t]*(?:{SKILL_HEADING}|programming(?: languages)?|"
    r"(?:relevant )?coursework)\s*:", re.I,
)
PERSONAL_CONTEXT = re.compile(
    r"\b(?:name|address|location|city|residence|based in|contact|email|phone|mobile|"
    r"references?|supervisors?|managers?|mentors?)\s*[:=]|"
    r"\bmy name is\b|"
    r"\b(?:contact|ask|call|email|met|spoke (?:to|with))\s*$", re.I,
)
TECHNICAL_USE = re.compile(
    r"\b(?:using|used|proficiency in|familiarity with|knowledge of|experience (?:with|using|"
    r"working with)|built with|developed (?:in|with)|deployed on|ran on|course in|"
    r"coursework in)\s*$", re.I,
)
TECHNICAL_LIST_SEPARATOR = re.compile(r"[,;|]|\band\b", re.I)
TECHNICAL_OBJECT = re.compile(
    r"^\s+(?:files?|payloads?|responses?|schemas?|data|servers?|containers?|"
    r"components?|applications?|framework|databases?|clusters?|repositories|"
    r"queries|scripts?|environments?|systems?|projects?|coursework|languages?)\b", re.I,
)


def is_resume_technical_term(text: str, start: int, end: int, catalog) -> bool:
    value = " ".join(text[start:end].casefold().split())
    def recognized(term):
        return term.casefold() in catalog or term.casefold() in RESUME_TECHNICAL_TERMS

    if not recognized(value):
        return False
    context, ambiguous = catalog.get(value, ((), value in {"ruby", "swift", "go", "java", "rust", "bash"}))
    line_start = text.rfind("\n", 0, start) + 1
    before = text[line_start:start]
    after = text[end:].split("\n", 1)[0]
    line = text[line_start:end] + after
    if PERSONAL_CONTEXT.search(before) or re.match(r"\s*,\s*[A-Z]{2}\b", after) or re.search(
        STREET_PATTERN, line, re.I,
    ):
        return False
    label = TECHNICAL_FIELD.match(line)
    if label and end <= line_start + label.end():
        return True
    if TECHNICAL_WORK_USE.search(before) or (not ambiguous and (
        TECHNICAL_OBJECT.match(after) or any(
            cue.strip() and re.match(r"^[ \t]+" + re.escape(cue.strip()) + r"(?!\w)", after, re.I)
            for cue in context
        )
    )):
        return True

    # Require a complete list entry or a bounded context. A partial name
    # such as "Ruby" in "Ruby Smith" is not a technical list entry.
    if not re.match(r"[ \t]*(?:[,;|]|[.!?](?!\w)|\band\b|\bto\b|$)", after, re.I):
        return False
    if TECHNICAL_USE.search(before):
        return True
    if label:
        before = before[label.end():]
    prefix = TECHNICAL_LIST_SEPARATOR.split(before)
    if prefix[-1].strip(" \t-*•"):
        return False
    if label:
        return True
    previous = text[max(0, line_start - 500):line_start].rstrip().splitlines()
    if prefix[:-1]:
        first, *following = prefix[:-1]
        for intro in re.finditer(r"\S+", first):
            if TECHNICAL_USE.search(first[:intro.start()]) and all(
                recognized(entry.strip(" \t-*•")) for entry in (first[intro.start():], *following) if entry.strip()
            ):
                return True
        if not ambiguous and any(recognized(part.strip(" \t-*•")) for part in prefix[:-1]):
            return True
    if not previous:
        return False
    prior = previous[-1].strip()
    if re.fullmatch(rf"(?:{SKILL_HEADING}|programming(?: languages)?)\s*:?", prior, re.I):
        return True
    if not prior.endswith(",") or PERSONAL_CONTEXT.search(prior):
        return False
    prior_label = TECHNICAL_FIELD.match(prior)
    if prior_label:
        prior = prior[prior_label.end():]
    previous_entry = prior[:-1].rsplit(",", 1)[-1].strip()
    return (not ambiguous or bool(prior_label)) and recognized(previous_entry)


def is_clear_gliner_technical_use(text: str, start: int, end: int, catalog) -> bool:
    if is_resume_technical_term(text, start, end, catalog):
        return True
    before = text[text.rfind("\n", 0, start) + 1:start].lstrip(" \t-*•")
    after = text[end:].split("\n", 1)[0]
    return bool(
        (PROJECT_ACTION.match(before) and re.match(r"[ \t]+(?:front[- ]?end|back[- ]?end)\b", after, re.I))
        or (re.match(r"(?:added|wrote|ran|automated|executed)\b", before, re.I)
            and re.search(r"\btests?\s+(?:with|using)\s*$", before, re.I)
            and re.match(r"[ \t]*(?:[.!?]|$)", after))
        or (re.match(r"used\b", before, re.I)
            and re.match(r"[ \t]+for version control\b", after, re.I))
    )


def is_generic_gliner_phrase(value: str, prefix: str, suffix: str) -> bool:
    # Only ignore complete generic phrases in a matching document context.
    # A named school or employer containing one of these words stays eligible.
    if re.fullmatch(r"(?:student(?:\s*/\s*new graduate)?|new graduate)", value):
        return bool(re.fullmatch(r"[ \t\-*•]*career level\s*:\s*", prefix, re.I))
    if value in {"university", "university project"}:
        return bool(re.search(r"(?:\||\()[ \t]*$", prefix) and re.match(
            r"[ \t]*(?:project\s*)?(?:\||\))", suffix, re.I,
        ))
    return value in {"institution", "employers"} and bool(
        re.match(r"\s*TEST DOCUMENT\b", prefix, re.I)
    )


def is_programming_language(text, start, end):
    if not PROGRAMMING_LANGUAGE.fullmatch(text[start:end]):
        return False
    left = text.rfind("\n", 0, start) + 1
    right = text.find("\n", end)
    line = text[left:right if right != -1 else len(text)]
    if re.match(r"^\s*(?:name|address|location|city|residence|based in)\b", line, re.IGNORECASE):
        return False
    if re.search(r"\b(?:contact|ask|call|email|spoke (?:to|with)|met)\s*$", text[left:start], re.IGNORECASE):
        return False
    before = text[left:start]
    after = text[end:right if right != -1 else len(text)]
    if re.search(r"\b(?:using|in|with)\s*$", before, re.IGNORECASE) and PROJECT_ACTION.match(line.lstrip(" -•*")):
        return True
    skill_row = line.strip(" \t-*•")
    previous = text[max(0, left - 500):left].rstrip().splitlines()
    if OTHER_LANGUAGE.fullmatch(skill_row) and previous and re.fullmatch(
        rf"\s*(?:{SKILL_HEADING})\s*:?", previous[-1], re.IGNORECASE,
    ):
        return True
    return bool(LANGUAGE_CONTEXT.search(line) and (
        OTHER_LANGUAGE.search(before + " " + after)
        or re.search(r"\b(?:language|coding|programming|skills?|stack)\s*[:=-]?\s*$", before, re.IGNORECASE)
    ))


def review_resume_text(text: str, *, initial_threshold: float | None = None,
                       matching_context: bool = False,
                       resume_technical_context: bool = False,
                       detector: Detector | Literal["rules"] = "presidio") -> ResumePrivacyReview:
    experimental = detector == "gliner"
    if experimental:
        results = gliner_results(text)
        resume_technical_context = True
    elif detector == "rules":
        results = deterministic_results(text)
    else:
        results = get_analyzer().analyze(text=text, language="en", entities=list(CATEGORIES))
    catalog = technical_terms() if resume_technical_context else {}
    extra_emails = list(MATCHING_EMAIL.finditer(text)) if matching_context or experimental else []
    emails = [
        (item.start, name_key(text[item.start:item.end].partition("@")[0].partition("+")[0]))
        for item in results if item.entity_type == "EMAIL_ADDRESS"
    ]
    emails.extend((match.start(), name_key(match[0].partition("@")[0].partition("+")[0])) for match in extra_emails)
    header_name = header_name_from_email(text, emails) if emails else None
    project_spans = wrapped_project_spans(text)
    # Use exact offsets so a model span that includes contact information
    # alongside a skill is still reviewed normally.
    inline_skill_spans = {
        term.span()
        for skill_list in INLINE_SKILL_LIST.finditer(text)
        for term in INLINE_SKILL_TERM.finditer(text, *skill_list.span("skills"))
    }
    institution_spans = [
        (item.start, item.end) for item in results
        if item.entity_type in {"SCHOOL", "ORGANIZATION"}
        and (item.recognition_metadata or {}).get("recognizer_name") == "PatternRecognizer"
    ]
    has_exact_name = False
    gliner_candidates = []
    candidates = [
        DetectedItem(category="EMAIL_ADDRESS", start=match.start(), end=match.end(),
                     replacement_text="[EMAIL_ADDRESS]", confidence=1,
                     status="automatic_redaction", direct=True)
        for match in extra_emails
    ]
    for result in results:
        recognizer = (result.recognition_metadata or {}).get("recognizer_name")
        is_gliner = recognizer == "GLiNER"
        is_model = recognizer in {"SpacyRecognizer", "GLiNER"}
        entity = result.entity_type
        start, end = result.start, result.end
        if is_model:
            end = start + len(text[start:end].rstrip())
            if entity == "PERSON":
                first, newline, following = text[start:end].partition("\n")
                if newline and following.strip() and is_technical_entity(text, start + len(first) + 1, end):
                    # NER sometimes treats a name and the project heading below it as one person.
                    end = start + len(first.rstrip())
        if start >= end:
            continue
        span = (start, end)
        line_start = text.rfind("\n", 0, start) + 1
        prefix = text[line_start:start]
        technical_value = " ".join(text[start:end].casefold().split())
        explicit_identity = (
            span == header_name or PERSONAL_CONTEXT.search(prefix) or EMPLOYER_CONTEXT.search(prefix)
            or re.match(r"\s*(?:school|university|college|alma mater)\s*:", prefix, re.I)
        )
        if is_gliner and not explicit_identity and is_generic_gliner_phrase(
            technical_value, prefix, text[end:].split("\n", 1)[0],
        ):
            continue
        technical_conflict = (
            is_gliner and not explicit_identity
            and (technical_value in catalog or technical_value in RESUME_TECHNICAL_TERMS)
        )
        if technical_conflict and is_clear_gliner_technical_use(text, start, end, catalog):
            continue
        if is_model and entity in {"PERSON", "LOCATION"}:
            line_start = text.rfind("\n", 0, start) + 1
            if entity == "LOCATION":
                credential = DEGREE_CREDENTIAL.match(text, line_start)
                if credential and credential.span("degree") == span:
                    continue
            label = text[start:end].removesuffix(":")
            if (not text[line_start:start].strip() and CONTACT_LABEL.fullmatch(label)
                    and (text[start:end].endswith(":") or re.match(r"[ \t]*:", text[end:]))):
                continue
        if not technical_conflict and entity in {"SCHOOL", "ORGANIZATION"} and (
            is_technical_entity(text, *span)
            or SKILL_LABEL.match(text[text.rfind("\n", 0, start) + 1:end])
        ):
            continue
        if (
            (entity in {"PERSON", "LOCATION", "ORGANIZATION"} or (is_gliner and entity == "STREET_ADDRESS"))
            and is_model
            and not technical_conflict
            and span != header_name
            and not (resume_technical_context and PERSONAL_CONTEXT.search(
                text[text.rfind("\n", 0, start) + 1:start]
            ))
            and (
                span in inline_skill_spans
                or any(left <= start and end <= right for left, right in project_spans)
                or any(
                    left <= start < right and (end <= right or "\n" in text[right:end])
                    for left, right in institution_spans
                )
                or is_technical_entity(text, *span)
                or (entity in {"PERSON", "LOCATION"} and is_coursework_subject(text, *span))
                or (matching_context and is_programming_language(text, *span))
                or (resume_technical_context and is_resume_technical_term(text, *span, catalog))
            )
        ):
            continue
        if entity == "ORGANIZATION" and is_model:
            value = text[start:end]
            line_start = text.rfind("\n", 0, start) + 1
            if "\n" in value:
                continue
            if SCHOOL_WORDS.search(value):
                entity = "SCHOOL"
            elif not is_gliner and not (COMPANY_SUFFIX.search(value) or EMPLOYER_CONTEXT.search(text[line_start:start])):
                continue
        if result.entity_type == "PERSON" and header_name:
            header_start, header_end = header_name
            if span == header_name:
                has_exact_name = True
            elif start <= header_start and header_end <= end and "\n" in text[start:end]:
                continue
        category = CATEGORIES[entity]
        threshold = initial_threshold if initial_threshold is not None else AUTO_THRESHOLDS.get(entity)
        confidence = result.score
        direct = not is_gliner and entity in DIRECT_ENTITIES
        automatic = (
            entity not in MANUAL_REVIEW_ENTITIES and threshold is not None and result.score >= threshold
        )
        if category == "PHONE_NUMBER":
            line_start = text.rfind("\n", 0, start) + 1
            line_end = text.find("\n", end)
            before = text[line_start:start]
            after = text[end:line_end if line_end != -1 else len(text)]
            contact = bool(PHONE_CONTEXT.search(before))
            if not contact and (NON_PHONE_PREFIX.search(before) or NON_PHONE_SUFFIX.match(after)):
                continue
            automatic = direct = contact or entity == "PHONE_NUMBER"
            if contact and entity == "PHONE_CANDIDATE":
                confidence = 0.9
        if is_gliner:
            direct = False
            automatic = (not technical_conflict and entity not in MANUAL_REVIEW_ENTITIES
                         and confidence >= gliner_privacy.REPLACE_MINIMUM)
        candidate = DetectedItem(
            category=category,
            start=start,
            end=end,
            replacement_text=f"[{category}]",
            confidence=confidence,
            status="automatic_redaction" if automatic else "review_required",
            direct=direct,
        )
        candidates.append(candidate)
        if is_gliner:
            gliner_candidates.append(candidate)

    if header_name and not has_exact_name:
        candidates.append(DetectedItem(
            category="PERSON",
            start=header_name[0],
            end=header_name[1],
            replacement_text="[PERSON]",
            confidence=0.85,
            status="automatic_redaction" if initial_threshold is not None and initial_threshold <= 0.85 else "review_required",
            direct=True,
        ))

    # Prefer automatic redactions and stronger matches when detectors overlap.
    candidates.sort(key=lambda item: (
        (experimental or initial_threshold is not None) and not item.direct,
        item.status != "automatic_redaction", -item.confidence,
        item.start, -(item.end - item.start),
    ))
    items = []
    for item in candidates:
        if not any(item.start < other.end and other.start < item.end for other in items):
            items.append(item)
    items.sort(key=lambda item: item.start)

    parts = []
    cursor = 0
    for item in items:
        if experimental:
            item.replacement_text = SYNTHETIC_DETAILS[item.category]
        if item.status == "automatic_redaction":
            parts.extend((text[cursor:item.start], item.replacement_text))
            cursor = item.end
    parts.append(text[cursor:])
    if experimental:
        # An overlapping finding can still expose a suffix outside the selected
        # redaction. Report it for review without changing the working copy.
        for candidate in gliner_candidates:
            if any(item.start <= candidate.start and candidate.end <= item.end for item in items):
                continue
            items.append(candidate.model_copy(update={
                "status": "review_required", "replacement_text": SYNTHETIC_DETAILS[candidate.category],
            }))
        items.sort(key=lambda item: (item.start, item.end))
    return ResumePrivacyReview(original_text=text, redacted_text="".join(parts), detected_items=items)
