"""Bounded TheirStack discovery and deterministic ranking for approved job searches."""

from collections import OrderedDict, deque
from concurrent.futures import Future
from dataclasses import dataclass
from datetime import date
from ipaddress import ip_address
import logging
import os
import re
import sqlite3
from threading import Lock
from time import monotonic
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import psycopg
import requests

from backend.config import setting
from backend.jobs.job_skill_match import KeywordCoverage
from backend.jobs.theirstack_credits import CreditLedger, PostgresCreditLedger, RESERVATION_SECONDS

logger = logging.getLogger("uvicorn.error")

BASE_URL = "https://api.theirstack.com"
MAX_CANDIDATES = 6
CACHE_SECONDS = 300
LOCATION_PAGE_SIZE = 20
LOCATION_FEATURE_CODES = ("PPL", "PPLC", "PPLA", "PPLA2", "PPLA3", "PPLA4", "PPLX", "ADM1", "ADM2")
SECTOR_ROLES = {
    "software engineer": r"software develop(?:er|ment)|software engineer|backend|front.end|full.stack|web develop(?:er|ment)|apis?|activity tracker|python|java|javascript|c\+\+|scala|react|fastapi|postgresql|postgres|github|pytest|sql|typescript|django|flask|html|css|node\.js",
    "infrastructure engineer": r"devops|infrastructure engineer|kubernetes|terraform|linux|docker|ansible|site reliability",
    "data analyst": r"data analy(?:sis|st)|tableau|power bi|pandas|dashboards?|statistics",
    "program coordinator": r"program (?:coordinat\w*|assistant)|project coordinat\w*|event schedules?|participant roster|volunteer coordinat\w*",
    "customer support specialist": r"customer service|customer support|help desk|support tickets",
    "accounting assistant": r"bookkeeping|accounts payable|accounts receivable|reconciliations?|accounting",
    "marketing coordinator": r"marketing campaign|digital marketing|content calendar|seo",
    "logistics coordinator": r"inventory tracking|logistics|shipment|warehouse operations",
    "administrative assistant": r"administrative assistant|calendar management|office administration|meeting minutes",
}
EVIDENCE_CONTEXT = re.compile(
    r"\b(?:built|developed|implemented|maintained|operated|deployed|coordinated|managed|"
    r"prepared|tracked|used|configured|analyzed|supported|reconciled|organized|designed|wrote)\b",
    re.IGNORECASE,
)
INTEREST_ONLY = re.compile(r"\b(?:interested in|want to|plan to|hope to|aspiring|learn(?:ing)?|no|not|never|lack\w*|seeking)\b", re.IGNORECASE)
EDUCATION_CONTEXT = re.compile(
    r"^\s*[-*•]?\s*(?:education|coursework|(?:relevant )?courses|"
    r"bachelor(?:'s)?|master(?:'s)?|b\.?s\.?|m\.?s\.?|ph\.?d\.?|degree)(?:\s|:)", re.IGNORECASE,
)
EDUCATION_ROLES = {
    "software engineer": r"computer science|software engineering|web development",
    "infrastructure engineer": r"network engineering|systems administration|cloud computing",
    "data analyst": r"data science|data analytics|applied statistics",
    "accounting assistant": r"accounting|bookkeeping",
}
EARLY_CAREER_EVIDENCE = re.compile(
    r"\b(?:coursework|university (?:class )?project|class project|academic project|personal project|"
    r"internship|intern|recent graduate|entry[- ]level|junior|student|volunteer(?:ing)?|sandbox|staging)\b", re.IGNORECASE,
)
PROFESSIONAL_DURATION = re.compile(
    r"\b([0-9]{1,2})\+?\s+years? of (?:relevant )?(?:professional|industry) experience\b", re.IGNORECASE,
)
SENIOR_EXPERIENCE = re.compile(
    r"^\s*[-*•]?\s*(?:worked|employed|served) as (?:a |an )?(?:senior|staff|principal|lead)\b", re.I,
)
ADVANCED_TITLE = r"senior|staff|principal|director|lead|manager|head of|sr\.?"
EARLY_TITLE = r"junior|jr\.?|graduate|associate|entry[- ]level|intern(?:ship)?|trainee"
HIGHER_TITLE_GRADE = re.compile(r"\b(?:engineer|developer|analyst)\s+(?:ii|iii|iv|2|3|4)\b", re.I)
EARLY_ROLE_TITLES = {
    "software engineer": ("junior software engineer", "graduate software engineer", "entry level software developer",
                          "associate software engineer", "software engineer i", "junior backend engineer",
                          "junior backend developer", "junior frontend developer", "graduate software developer"),
    "infrastructure engineer": ("junior infrastructure engineer", "graduate infrastructure engineer", "junior devops engineer"),
    "data analyst": ("junior data analyst", "graduate data analyst", "entry level data analyst"),
}


class DiscoveryError(RuntimeError):
    def __init__(self, message, code="processing"):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Posting:
    id: str
    title: str
    company: str
    location: str
    description: str
    url: str
    posted: str | None
    seniority: str | None

    def matching_job(self):
        return {"position": self.title, "company": self.company, "description": self.description}


def role_matches(text, pattern):
    return bool(re.search(rf"(?<!\w)(?:{pattern})(?!\w)", text, re.IGNORECASE))


def search_roles(text: str) -> list[str]:
    # Only canonical role terms can become a provider query.
    scores = {}
    skills_section = False
    for line in text.splitlines():
        if EDUCATION_CONTEXT.search(line) and not INTEREST_ONLY.search(line):
            for role, pattern in EDUCATION_ROLES.items():
                if role_matches(line, pattern):
                    scores[role] = scores.get(role, 0) + 1
        heading = re.match(r"^\s*(?:technical |professional )?(?:skills|technologies|tools|technical summary|frameworks and tools)(?:\s*:\s*(.*)|\s*)$", line, re.I)
        if heading:
            skills_section = True
            line = heading[1] or ""
        elif not line.strip() or re.fullmatch(r"\s*(?:projects?|experience|education|interests?|summary|certifications?)\s*:?\s*", line, re.I):
            skills_section = False

        for clause in re.split(r"[.;]\s+|,\s*(?=(?:but|interested|learning|seeking)\b)|\b(?:but|however)\b", line, flags=re.I):
            if INTEREST_ONLY.search(clause):
                continue
            weight = 2 if EVIDENCE_CONTEXT.search(clause) else int(skills_section)
            if not weight:
                continue
            for role, pattern in SECTOR_ROLES.items():
                if role_matches(clause, pattern):
                    scores[role] = scores.get(role, 0) + weight
    return sorted(scores, key=lambda role: (-scores[role], role))[:3]


def search_experience_level(text: str) -> str:
    early_career = False
    experienced = False
    for line in text.splitlines():
        if INTEREST_ONLY.search(line):
            continue
        if EARLY_CAREER_EVIDENCE.search(line):
            early_career = True
            continue
        if SENIOR_EXPERIENCE.match(line):
            return "senior"
        duration = PROFESSIONAL_DURATION.search(line)
        experienced |= bool(duration and int(duration[1]) >= 3)
    return "experienced" if experienced else "early_career" if early_career else "unspecified"


def provider_titles(roles, experience_level):
    if experience_level != "early_career":
        return list(roles)
    return list(dict.fromkeys(title for role in roles for title in EARLY_ROLE_TITLES.get(
        role, (f"junior {role}", f"entry level {role}", f"graduate {role}"),
    )))


def discovery_title_catalog(roles, experience_level):
    variants = {
        "software engineer": ("software developer", "backend developer", "backend engineer", "frontend developer"),
        "infrastructure engineer": ("devops engineer", "platform engineer"),
        "data analyst": ("reporting analyst", "business intelligence analyst"),
    }
    return {
        title: role
        for role in roles
        for title in (
            *provider_titles([role], experience_level), *variants.get(role, ())
        )
    }


def fallback_search_titles(roles, experience_level, skills):
    titles = [provider_titles([role], experience_level)[0] for role in roles]
    if experience_level == "early_career" and "software engineer" in roles:
        if skills & {"FastAPI", "Django", "Flask", "PostgreSQL", "REST APIs"}:
            titles.append("junior backend developer")
        if skills & {"React", "HTML", "CSS", "Vue"}:
            titles.append("junior frontend developer")
        titles.append("graduate software developer")
    return titles[:3]


def local_search_titles(roles, experience_level, skills):
    if not roles:
        return {}
    primary = roles[0]
    catalog = discovery_title_catalog(roles, experience_level)
    titles = fallback_search_titles(roles, experience_level, skills)
    if experience_level == "early_career":
        # Include the neutral title so unqualified title text does not hide
        # early-career openings. Posting triage still excludes advanced roles.
        catalog[primary] = primary
        titles = list(dict.fromkeys([titles[0], primary, *titles[1:]]))
    titles.extend(title for title, role in catalog.items() if role == primary and title not in titles)
    return {title: catalog[title] for title in titles[:3]}


# Use role titles only for discovery triage. Mandatory coverage is checked against the
# original job description independently of these aliases.
ROLE_TITLES = {
    "software engineer": r"software (?:engineer|developer)|(?:backend|back.end|front.end|full.stack|web|applications?) (?:engineer|developer)|software development (?:assistant|intern)",
    "infrastructure engineer": r"(?:infrastructure|devops|site reliability|cloud|platform|systems?) engineer",
    "data analyst": r"(?:data|reporting|business intelligence) analyst",
    "program coordinator": r"(?:program|programme|project|event|volunteer) (?:coordinator|assistant)",
    "customer support specialist": r"(?:customer (?:support|service)|help desk) (?:specialist|representative|associate|technician)",
    "accounting assistant": r"accounting (?:assistant|associate|clerk)|bookkeeper|accounts (?:payable|receivable) (?:clerk|specialist)",
    "marketing coordinator": r"(?:marketing|content) (?:coordinator|assistant|associate)",
    "logistics coordinator": r"(?:logistics|inventory|warehouse) (?:coordinator|assistant|associate)",
    "administrative assistant": r"administrative (?:assistant|coordinator)|office (?:assistant|administrator)",
}


def posting_priority(posting: Posting, roles: list[str], experience_level="unspecified"):
    relevance = max((len(roles) - index for index, role in enumerate(roles)
                     if role_matches(posting.title, ROLE_TITLES.get(role, r"(?!)"))), default=0)
    advanced = posting.seniority in {"senior", "staff", "c_level"} or role_matches(posting.title, ADVANCED_TITLE)
    if advanced:
        return relevance, 2 if experience_level == "senior" else 0
    if experience_level == "early_career":
        if posting.seniority == "mid_level" or HIGHER_TITLE_GRADE.search(posting.title):
            return relevance, 0
        return relevance, 2 if posting.seniority == "junior" or role_matches(posting.title, EARLY_TITLE) else 1
    return relevance, 2


def clean_url(value):
    if not isinstance(value, str) or len(value) > 2048 or any(ch.isspace() or not ch.isprintable() for ch in value):
        return None
    try:
        url = urlsplit(value)
        host = url.hostname
    except ValueError:
        return None
    if (url.scheme != "https" or not host or "." not in host or host.endswith((".local", ".localhost"))
            or url.username is not None or url.password is not None or "\\" in value):
        return None
    try:
        if not ip_address(host).is_global:
            return None
    except ValueError:
        pass
    return value


def parse_postings(data, country):
    seen_ids, seen_links = set(), set()
    postings = []
    for row in data:
        if not isinstance(row, dict) or row.get("closed_at") or row.get("has_blurred_data"):
            continue
        if isinstance(row.get("country_code"), str) and row["country_code"] != country:
            country_codes = row.get("country_codes")
            if not isinstance(country_codes, list) or country not in country_codes:
                continue
        fields = [row.get(key) for key in ("job_title", "company", "location")]
        if not all(isinstance(field, str) and 0 < len(field.strip()) <= 300 for field in fields):
            continue
        url = next((link for key in ("final_url", "source_url", "url") if (link := clean_url(row.get(key)))), None)
        identifier = row.get("id")
        if not url or type(identifier) not in (int, str) or not 0 < len(str(identifier).strip()) <= 128:
            continue
        parts = urlsplit(url)
        # Deduplicate tracking variants without dropping a query parameter from the actual link.
        query = sorted((k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith("utm_"))
        canonical = urlunsplit((parts.scheme, parts.netloc.lower(), parts.path.rstrip("/"), urlencode(query), ""))
        identifier = str(identifier)
        if identifier in seen_ids or canonical in seen_links:
            continue
        seen_ids.add(identifier)
        seen_links.add(canonical)
        desc = row.get("description")
        posted = row.get("date_posted")
        if isinstance(posted, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", posted):
            try:
                date.fromisoformat(posted)
            except ValueError:
                posted = None
        else:
            posted = None
        seniority = row.get("seniority")
        postings.append(Posting(
            identifier, *(field.strip() for field in fields),
            desc.strip() if isinstance(desc, str) and len(desc) <= 30_000 else "",
            url, posted,
            seniority if seniority in ("junior", "mid_level", "senior", "staff", "c_level") else None,
        ))
    return postings


def attempt_request(method, path, **kwargs):
    api_key = os.environ.get("THEIRSTACK_API_KEY", "").strip()
    if not api_key:
        raise DiscoveryError("The job-search provider is not configured.")
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.request(
                method, BASE_URL + path,
                headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
                timeout=(5, 60 if (method, path) == ("POST", "/v1/jobs/search") else 15),
                allow_redirects=False, **kwargs,
            )
    except requests.RequestException as error:
        logger.warning("TheirStack transport failure operation=%s type=%s", path, type(error).__name__)
        raise DiscoveryError("The job-search provider could not be reached. No retry was made.", "unavailable") from None
    if response.status_code != 200:
        logger.warning("TheirStack HTTP failure operation=%s status=%d", path, response.status_code)
    if response.status_code in (402, 429):
        raise DiscoveryError("The job-search provider’s credits or rate limit are unavailable.", "quota")
    if response.status_code >= 500:
        raise DiscoveryError("The job-search provider is temporarily unavailable.", "unavailable")
    if response.status_code != 200:
        raise DiscoveryError("The job-search provider did not accept the request.")
    try:
        return response.json()
    except ValueError:
        raise DiscoveryError("The job-search provider returned an unreadable response.") from None


def lookup_locations(country, name="", offset=0):
    params = {"country_code": country, "feature_code": LOCATION_FEATURE_CODES,
              "offset": offset, "limit": LOCATION_PAGE_SIZE}
    if name:
        params["name"] = name
    result = attempt_request("GET", "/v0/catalog/locations", params=params)
    rows = result.get("items") if isinstance(result, dict) else result
    if not isinstance(rows, list) or len(rows) > LOCATION_PAGE_SIZE:
        raise DiscoveryError("The location catalog returned an unexpected response.")
    locations = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("country_code") != country:
            continue
        identifier, label = row.get("id"), row.get("display_name") or row.get("name")
        if type(identifier) is int and 0 < identifier <= 2**53 - 1 and isinstance(label, str) and 0 < len(label) <= 200:
            locations.setdefault(identifier, {"id": identifier, "label": label})
    next_offset = offset + len(rows) if len(rows) == LOCATION_PAGE_SIZE else None
    return list(locations.values()), next_offset


def configured_limit():
    try:
        limit = int(setting("DISCOVERY_CANDIDATES", "4"))
        budget = int(setting("DISCOVERY_DAILY_CREDITS", "12"))
    except ValueError:
        raise DiscoveryError("The job-search budget is not configured correctly.") from None
    if not 1 <= limit <= MAX_CANDIDATES or not limit <= budget <= 200:
        raise DiscoveryError("The job-search budget is not configured correctly.")
    return limit, budget


class PublicPostingCache:
    """Cache public listings briefly. Reserve the worst case before each uncached request."""

    def __init__(self, clock=monotonic):
        self.clock = clock
        ledger_path = setting("DISCOVERY_CREDIT_LEDGER")
        if ledger_path is not None and not ledger_path.strip():
            raise DiscoveryError("NOVINITY_DISCOVERY_CREDIT_LEDGER must not be empty.", "local_budget")
        self.container_budget = os.environ.get("NOVINITY_CONTAINER") == "true"
        if self.container_budget:
            self.credit_ledger = PostgresCreditLedger()
        else:
            self.credit_ledger = CreditLedger(ledger_path) if ledger_path is not None else None
        self.lock = Lock()
        self.entries = OrderedDict()
        self.reserved = deque()
        self.location_entries = OrderedDict()
        self.location_attempts = deque()
        self.pending_searches = {}
        self.pending_locations = {}

    def _cached(self, entries, pending, query, fetch):
        with self.lock:
            now = self.clock()
            while entries and next(iter(entries.values()))[0] <= now - CACHE_SECONDS:
                entries.popitem(last=False)
            if query in entries:
                return entries[query][1], True
            shared = pending.get(query)
            if shared is None:
                pending[query] = Future()

        if shared is not None:
            return shared.result(), True

        try:
            result = fetch()
        except BaseException as error:
            # Release every waiter even if the fetch failed. Only a new request may try again.
            with self.lock:
                pending.pop(query).set_exception(error)
            raise

        with self.lock:
            entries[query] = self.clock(), result
            if len(entries) > 32:
                entries.popitem(last=False)
            pending.pop(query).set_result(result)
        return result, False

    def locations(self, country, name="", offset=0):
        query = (country, name.casefold(), offset)

        def fetch():
            if self.container_budget:
                self._reserve_location()
                return lookup_locations(country, name, offset)
            with self.lock:
                now = self.clock()
                while self.location_attempts and self.location_attempts[0] <= now - 86400:
                    self.location_attempts.popleft()
                if len(self.location_attempts) >= 24:
                    raise DiscoveryError("The local location lookup limit has been reached.")
                self.location_attempts.append(now)
            return lookup_locations(country, name, offset)

        result, _ = self._cached(self.location_entries, self.pending_locations, query, fetch)
        return result

    def _reserve_location(self):
        try:
            reserved = self.credit_ledger.reserve(1, 24, kind="location")
        except (psycopg.Error, KeyError):
            raise DiscoveryError("The local location lookup ledger is unavailable.") from None
        if not reserved:
            raise DiscoveryError("The local location lookup limit has been reached.")

    def _reserve_search(self, limit, budget):
        if self.credit_ledger is not None:
            try:
                reserved = self.credit_ledger.reserve(limit, budget)
            except (sqlite3.Error, psycopg.Error, KeyError):
                raise DiscoveryError("The local job-search credit ledger is unavailable.") from None
        else:
            with self.lock:
                now = self.clock()
                while self.reserved and self.reserved[0][0] <= now - RESERVATION_SECONDS:
                    self.reserved.popleft()
                reserved = sum(units for _, units in self.reserved) + limit <= budget
                if reserved:
                    self.reserved.append((now, limit))
        if not reserved:
            raise DiscoveryError("The local job-search credit budget has been reached.", "local_budget")

    def search(self, country, location, roles, experience_level="unspecified", search_titles=None, *,
               max_results=None, enforce_credit_budget=True):
        limit, budget = configured_limit()
        if max_results is not None:
            limit = min(limit, max_results)
        titles = search_titles if search_titles is not None else provider_titles(roles, experience_level)
        query = (country, location, tuple(sorted(titles)), limit)

        def fetch():
            # Keep the full reservation even if the provider times out or rejects the request.
            if self.container_budget or enforce_credit_budget:
                self._reserve_search(limit, budget)
            data = attempt_request("POST", "/v1/jobs/search", json={
                "job_country_code_or": [country], "job_location_or": [{"id": location}],
                "job_title_or": titles, "posted_at_max_age_days": 30, "limit": limit,
                "page": 0, "include_total_results": False,
            })
            rows = data.get("data") if isinstance(data, dict) else None
            if not isinstance(rows, list) or len(rows) > limit or not all(isinstance(row, dict) for row in rows):
                raise DiscoveryError("The job-search provider returned an unexpected response.")
            return tuple(parse_postings(rows, country)), len(rows)

        return self._cached(self.entries, self.pending_searches, query, fetch)


def rank_keyword_postings(scored: list[tuple[Posting, KeywordCoverage]], roles: list[str], experience_level: str):
    def score(item):
        posting, coverage = item
        relevance, level_fit = posting_priority(posting, roles, experience_level)
        return (-coverage.percentage, -relevance, -level_fit,
                -date.fromisoformat(posting.posted).toordinal() if posting.posted else 0,
                posting.company.casefold(), posting.title.casefold(), posting.id)

    return sorted(scored, key=score)
