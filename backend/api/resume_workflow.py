import asyncio
from contextlib import asynccontextmanager, suppress
import os
import re
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, field_validator

from backend.ai.ai_service import (
    AIAnalysisError,
    AIAnalysisTimeout,
    AIConfigurationError,
    JobRecommendations,
    get_groq_api_key,
    get_nvidia_api_key,
    recommend_jobs,
)
from backend.auth.supabase import require_application_user
from backend.ai.career_roadmap import CareerRoadmap, CategorizedCareerRoadmap, generate_roadmap, roadmap_snapshot
from backend.jobs.job_comparison import JobComparison, JobDescriptionInput, compare_approved_resume
from backend.jobs.job_matching import JobMatchingResult, assess_approved_job
from backend.resume.resume_approval import ApprovalStore, text_hash
from backend.resume.resume_security import PrivateResumeRoute, ResumeRequestLimits, limit_resume_request
from backend.resume.resume_privacy import (
    MAX_REVIEW_CHARACTERS,
    CATEGORIES,
    DetectedItem,
    SYNTHETIC_DETAILS,
    ResumePrivacyReview,
    ReviewUnavailableError,
    review_resume_text,
)

approvals = ApprovalStore()
recommendation_approvals = ApprovalStore()
INITIAL_THRESHOLD = 0.5
PLACEHOLDERS = re.compile(r"\[(?:" + "|".join(sorted(set(CATEGORIES.values()))) + r")\]")


@asynccontextmanager
async def cleanup_lifespan(app):
    app.state.resume_request_limits = ResumeRequestLimits()

    async def prune():
        while True:
            await asyncio.sleep(30)
            approvals.cleanup()
            recommendation_approvals.cleanup()

    task = asyncio.create_task(prune())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


router = APIRouter(prefix="/resume/workflow", tags=["resume"], lifespan=cleanup_lifespan,
                   route_class=PrivateResumeRoute, dependencies=[Depends(limit_resume_request)])
AIUser = Annotated[UUID, Depends(require_application_user)]
OpaqueKey = Annotated[str, StringConstraints(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")]


class StartRequest(BaseModel):
    extracted_text: str


class SessionRequest(BaseModel):
    session_id: OpaqueKey


class VersionRequest(SessionRequest):
    version: int = Field(ge=0, le=2**53 - 1)


class PreviewRequest(VersionRequest):
    working_text: str
    review_token: OpaqueKey | None = None


class OutgoingRequest(VersionRequest):
    outgoing_text: str


class SubmitRequest(OutgoingRequest):
    approval_token: OpaqueKey


class AnalysisRequest(SubmitRequest):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class ComparisonRequest(AnalysisRequest):
    job: JobDescriptionInput


class MatchingJob(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    company: Annotated[str, StringConstraints(max_length=300)]
    position: Annotated[str, StringConstraints(max_length=300)]
    description: Annotated[str, StringConstraints(max_length=30_000)]

    @field_validator("company", "position", "description")
    @classmethod
    def require_nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Job fields cannot be blank.")
        return value


class MatchingApprovalRequest(OutgoingRequest):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    job: MatchingJob
    allow_roadmap: StrictBool = False

    def input_hash(self):
        return text_hash(f"{self.job.model_dump_json()}\nroadmap={self.allow_roadmap}")


class MatchingSubmitRequest(MatchingApprovalRequest):
    approval_token: OpaqueKey


class RoadmapRequest(VersionRequest):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    snapshot_id: OpaqueKey


class RoadmapApprovalRequest(RoadmapRequest):
    outgoing_text: Annotated[str, StringConstraints(min_length=1, max_length=100_000)]


class RoadmapGenerateRequest(RoadmapRequest):
    approval_token: OpaqueKey


class PrivateAnalysisRoute(PrivateResumeRoute):
    invalid_request_detail = "Invalid resume analysis request."


class PrivateRecommendationsRoute(PrivateAnalysisRoute):
    invalid_request_detail = "Invalid AI job recommendations request."


class StartedReview(ResumePrivacyReview):
    session_id: str
    version: int


def check_text(text: str):
    if not text.strip():
        raise HTTPException(422, "Provide nonempty resume text.")
    if len(text) > MAX_REVIEW_CHARACTERS:
        raise HTTPException(413, "Resume review accepts up to 100,000 characters.")
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        raise HTTPException(422, "Resume text contains invalid Unicode.") from None


def analyze(text: str, *, matching_context=False, resume_technical_context=False):
    try:
        return review_resume_text(
            text, initial_threshold=INITIAL_THRESHOLD, matching_context=matching_context,
            resume_technical_context=resume_technical_context,
        )
    except ReviewUnavailableError:
        raise HTTPException(503, "Local resume review dependencies or model are unavailable.") from None


def masked_text(text: str) -> str:
    # Keep existing placeholders out of detection without shifting character offsets.
    return PLACEHOLDERS.sub(lambda match: " " * len(match[0]), text)


def outgoing_copy(text: str, identifiers: tuple[tuple[str, str], ...], items: list[DetectedItem]):
    masked = masked_text(text)
    spans = [
        (item.start, item.end, item.replacement_text)
        for item in items if item.direct
    ]
    # Also remove exact restored identifiers if the model misses them in their new context.
    for value, replacement in identifiers:
        start = masked.find(value)
        while start != -1:
            end = start + len(value)
            starts_inside_word = start > 0 and value[0].isalnum() and masked[start - 1].isalnum()
            ends_inside_word = end < len(masked) and value[-1].isalnum() and masked[end].isalnum()
            if not starts_inside_word and not ends_inside_word:
                spans.append((start, end, replacement))
            start = masked.find(value, end)

    merged = []
    for start, end, replacement in sorted(spans):
        if merged and start < merged[-1][1]:
            first, previous_end, previous_replacement = merged[-1]
            merged[-1] = (first, max(end, previous_end), previous_replacement)
        else:
            merged.append((start, end, replacement))
    parts = []
    redactions = []
    cursor = 0
    for start, end, replacement in merged:
        parts.extend((text[cursor:start], replacement))
        redactions.append({
            "category": replacement.removeprefix("[").removesuffix("]"),
            "original_value": text[start:end],
            "replacement_text": replacement,
        })
        cursor = end
    parts.append(text[cursor:])
    return "".join(parts), redactions, merged


def retained_placeholders(placeholders, changes):
    """Map intact draft placeholders through a redaction pass."""
    retained = []
    for original_start, start, end in placeholders:
        if any(left < end and start < right for left, right, _ in changes):
            continue
        shift = sum(len(replacement) - (right - left) for left, right, replacement in changes if right <= start)
        retained.append((original_start, start + shift, end + shift))
    return retained


def match_key(text: str, item: DetectedItem) -> tuple[str, str]:
    return item.category, text_hash(text[item.start:item.end])


def direct_identifiers(text: str, items: list[DetectedItem]) -> tuple[tuple[str, str], ...]:
    return tuple(dict.fromkeys(
        (text[item.start:item.end], item.replacement_text) for item in items if item.direct
    ))


@router.post("/start")
def start_review(request: StartRequest, response: Response, user: AIUser) -> StartedReview:
    check_text(request.extracted_text)
    review = analyze(request.extracted_text)
    session_id = approvals.create(
        direct_identifiers(request.extracted_text, review.detected_items),
        (match_key(request.extracted_text, item) for item in review.detected_items), owner=user,
    )
    response.headers["Cache-Control"] = "no-store"
    return StartedReview(session_id=session_id, version=0, **review.model_dump())


@router.put("/version", status_code=204)
def invalidate_review(request: VersionRequest, user: AIUser):
    approvals.invalidate(request.session_id, request.version, owner=user)
    return Response(status_code=204)


@router.post("/preview")
def prepare_outgoing(request: PreviewRequest, response: Response, user: AIUser):
    check_text(request.working_text)
    response.headers["Cache-Control"] = "no-store"
    identifiers, reviewed_matches, attempt = approvals.begin_preview(
        request.session_id, request.version, text_hash(request.working_text), request.review_token, owner=user
    )
    text = request.working_text
    redactions = []
    placeholders = [(match.start(), match.start(), match.end()) for match in PLACEHOLDERS.finditer(text)]
    # Check both the edited draft and the exact outgoing text if redaction changes it.
    for _ in range(4):
        masked = masked_text(text)
        items = analyze(masked).detected_items if masked.strip() else []
        new_items = [item for item in items if match_key(text, item) not in reviewed_matches]
        if new_items:
            token = approvals.require_review(
                request.session_id, request.version, attempt,
                (match_key(text, item) for item in new_items), direct_identifiers(text, new_items), owner=user,
            )
            return {
                "review_required": True,
                "review_token": token,
                "working_text": text,
                "detected_items": [
                    item.model_copy(update={"status": (
                        "automatic_redaction" if item.direct and (
                            item.status == "automatic_redaction" or item.confidence >= 0.9
                        ) else "review_required"
                    )}).model_dump()
                    for item in new_items
                ],
            }
        outgoing, applied, changes = outgoing_copy(text, identifiers, items)
        if outgoing == text:
            approvals.finish_preview(request.session_id, request.version, attempt, text_hash(text), owner=user)
            return {
                "version": request.version, "outgoing_text": text,
                "replaced_count": len(redactions), "redactions": redactions,
                "retained_placeholder_starts": [original for original, _, _ in placeholders],
            }
        text = outgoing
        redactions.extend(applied)
        placeholders = retained_placeholders(placeholders, changes)
    raise HTTPException(422, "The privacy check could not prepare a stable preview. Review the working text and try again.")


@router.post("/approve")
def approve_outgoing(request: OutgoingRequest, response: Response, user: AIUser):
    check_text(request.outgoing_text)
    token, expires_in = approvals.approve(
        request.session_id, request.version, text_hash(request.outgoing_text), owner=user
    )
    response.headers["Cache-Control"] = "no-store"
    return {"approval_token": token, "expires_in": expires_in}


@router.post("/submit")
def submit_outgoing(request: SubmitRequest, response: Response, user: AIUser):
    """Validate and consume exact-text approval locally."""
    check_text(request.outgoing_text)
    approvals.submit(
        request.session_id, request.version, text_hash(request.outgoing_text), request.approval_token, owner=user
    )
    response.headers["Cache-Control"] = "no-store"
    return {"status": "verified"}


def approve_matching(request: MatchingApprovalRequest, response: Response, user: AIUser):
    check_text(request.outgoing_text)
    for field, value in (
        ("company", request.job.company), ("position", request.job.position), ("job description", request.job.description),
    ):
        masked = masked_text(value)
        if masked.strip() and any(item.direct for item in analyze(masked, matching_context=True).detected_items):
            raise HTTPException(422, f"Possible personal contact details in the {field} field. Review and edit the field, then try again.")
    token, expires_in = approvals.approve(
        request.session_id, request.version, text_hash(request.outgoing_text),
        purpose="job-matching", owner=user, additional_input_hash=request.input_hash(),
    )
    response.headers["Cache-Control"] = "no-store"
    return {"approval_token": token, "expires_in": expires_in}


def consume_matching_approval(request: MatchingSubmitRequest, user: UUID):
    check_text(request.outgoing_text)
    return approvals.submit(
        request.session_id, request.version, text_hash(request.outgoing_text), request.approval_token,
        purpose="job-matching", owner=user, additional_input_hash=request.input_hash(),
    )


def verify_matching(request: MatchingSubmitRequest, response: Response, user: AIUser):
    """Verify and consume matching approval locally."""
    consume_matching_approval(request, user)
    response.headers["Cache-Control"] = "no-store"
    return {"status": "verified"}


class PrivateMatchingRoute(PrivateAnalysisRoute):
    invalid_request_detail = "Invalid job matching approval request."


router.add_api_route("/matching/approve", approve_matching, methods=["POST"], route_class_override=PrivateMatchingRoute)
router.add_api_route("/matching/submit", verify_matching, methods=["POST"], route_class_override=PrivateMatchingRoute)


def analyze_matching(request: MatchingSubmitRequest, response: Response, user: AIUser) -> JobMatchingResult:
    if os.environ.get("CAREERFORGE_JOB_MATCHING_LIVE") != "true":
        raise HTTPException(503, "AI job matching is currently disabled.")
    try:
        api_key = get_nvidia_api_key()
    except AIConfigurationError:
        raise HTTPException(503, "AI job matching is not configured.") from None

    attempt = consume_matching_approval(request, user)
    try:
        result = assess_approved_job(request.outgoing_text, request.job.model_dump(), api_key)
    except AIAnalysisTimeout:
        raise HTTPException(504, "Job matching timed out. Review and approve both inputs again.") from None
    except AIAnalysisError:
        raise HTTPException(502, "Job matching failed. Review and approve both inputs again.") from None
    result.roadmap_snapshot_id = approvals.save_roadmap_snapshot(
        request.session_id, request.version, attempt, user, roadmap_snapshot(result, request.job.position),
        allow_roadmap=request.allow_roadmap,
    )
    response.headers["Cache-Control"] = "no-store"
    return result


router.add_api_route("/matching/analyze", analyze_matching, methods=["POST"], route_class_override=PrivateMatchingRoute)


def preview_career_roadmap(request: RoadmapRequest, response: Response, user: AIUser):
    outgoing = approvals.preview_roadmap(request.session_id, request.version, request.snapshot_id, user)
    response.headers["Cache-Control"] = "no-store"
    return {"outgoing_text": outgoing}


def prepare_career_roadmap(request: RoadmapRequest, response: Response, user: AIUser):
    outgoing, covered = approvals.prepare_roadmap(request.session_id, request.version, request.snapshot_id, user)
    response.headers["Cache-Control"] = "no-store"
    return {"outgoing_text": outgoing, "consent_covered": covered}


def approve_career_roadmap(request: RoadmapApprovalRequest, response: Response, user: AIUser):
    token, expires_in = approvals.approve_roadmap(
        request.session_id, request.version, request.snapshot_id, user, request.outgoing_text,
    )
    response.headers["Cache-Control"] = "no-store"
    return {"approval_token": token, "expires_in": expires_in}


def roadmap_api_key():
    if os.environ.get("CAREERFORGE_JOB_ROADMAP_LIVE") != "true":
        raise HTTPException(503, "AI career roadmap generation is currently disabled.")
    try:
        return get_nvidia_api_key()
    except AIConfigurationError:
        raise HTTPException(503, "AI career roadmap generation is not configured.") from None


def analyze_career_roadmap(request: RoadmapGenerateRequest, response: Response, user: AIUser) -> CareerRoadmap | CategorizedCareerRoadmap:
    api_key = roadmap_api_key()
    outgoing = approvals.submit_roadmap(
        request.session_id, request.version, request.snapshot_id, user, request.approval_token,
    )
    return build_approved_roadmap(request, response, user, outgoing, api_key)


def analyze_covered_roadmap(request: RoadmapRequest, response: Response, user: AIUser) -> CareerRoadmap:
    api_key = roadmap_api_key()
    outgoing = approvals.submit_covered_roadmap(request.session_id, request.version, request.snapshot_id, user)
    return build_approved_roadmap(request, response, user, outgoing, api_key)


def build_approved_roadmap(request, response, user, outgoing, api_key):
    try:
        result = generate_roadmap(outgoing, api_key)
    except AIAnalysisTimeout:
        raise HTTPException(504, "Roadmap generation timed out. Review and approve the roadmap preview again.") from None
    except AIAnalysisError:
        raise HTTPException(502, "Roadmap generation failed. Review and approve the roadmap preview again.") from None
    approvals.preview_roadmap(request.session_id, request.version, request.snapshot_id, user)
    response.headers["Cache-Control"] = "no-store"
    return result


class PrivateRoadmapRoute(PrivateAnalysisRoute):
    invalid_request_detail = "Invalid career roadmap request."


router.add_api_route("/matching/roadmap/preview", preview_career_roadmap, methods=["POST"], route_class_override=PrivateRoadmapRoute)
router.add_api_route("/matching/roadmap/prepare", prepare_career_roadmap, methods=["POST"], route_class_override=PrivateRoadmapRoute)
router.add_api_route("/matching/roadmap/approve", approve_career_roadmap, methods=["POST"], route_class_override=PrivateRoadmapRoute)
router.add_api_route("/matching/roadmap/analyze", analyze_career_roadmap, methods=["POST"], route_class_override=PrivateRoadmapRoute)
router.add_api_route("/matching/roadmap/analyze-covered", analyze_covered_roadmap, methods=["POST"], route_class_override=PrivateRoadmapRoute)


def consume_ai_approval(request: AnalysisRequest, get_api_key, user: UUID):
    check_text(request.outgoing_text)
    try:
        api_key = get_api_key()
    except AIConfigurationError:
        raise HTTPException(503, "AI analysis is not configured.") from None

    approvals.submit(
        request.session_id, request.version, text_hash(request.outgoing_text), request.approval_token, owner=user
    )
    return api_key


def check_recommendations_enabled():
    if os.environ.get("CAREERFORGE_JOB_RECOMMENDATIONS_LIVE") == "false":
        raise HTTPException(503, "AI job recommendations are currently disabled.")


def analyze_outgoing(request: AnalysisRequest, response: Response, user: AIUser) -> JobRecommendations:
    """Recommend jobs using the exact resume covered by the one-time approval."""
    check_recommendations_enabled()
    api_key = consume_ai_approval(request, get_nvidia_api_key, user)
    return recommendation_result(request.outgoing_text, api_key, response)


def recommendation_result(text: str, api_key: str, response: Response) -> JobRecommendations:
    try:
        result = recommend_jobs(text, api_key)
    except AIAnalysisTimeout:
        raise HTTPException(504, "AI job recommendations timed out. Approve the resume again before retrying.") from None
    except AIAnalysisError:
        raise HTTPException(502, "AI job recommendations failed. Approve the resume again before retrying.") from None
    response.headers["Cache-Control"] = "no-store"
    return result


router.add_api_route("/analyze", analyze_outgoing, methods=["POST"], route_class_override=PrivateRecommendationsRoute)


RECOMMENDATION_PURPOSE = "job-recommendations"
class RecommendationPreviewRequest(StartRequest):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    privacy: Literal["hide", "keep"]
    manual: StrictBool = False


class RecommendationDraftRequest(OutgoingRequest):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    version: int = Field(ge=1, le=2**53 - 1)
    privacy: Literal["hide", "keep"]


SYNTHETIC_PATTERN = re.compile("|".join(
    re.escape(value) for value in sorted(SYNTHETIC_DETAILS.values(), key=len, reverse=True)
))


def protect_recommendation_text(text: str, *, matching_context=False) -> str:
    parts = []
    cursor = 0
    fictional_spans = [match.span() for match in SYNTHETIC_PATTERN.finditer(text)]
    review = analyze(text, matching_context=matching_context, resume_technical_context=True)
    for item in review.detected_items:
        if any(start <= item.start and item.end <= end for start, end in fictional_spans):
            continue
        replacement = SYNTHETIC_DETAILS[item.category]
        parts.extend((text[cursor:item.start], replacement))
        cursor = item.end
    parts.append(text[cursor:])
    outgoing = "".join(parts)
    check_text(outgoing)
    return outgoing


def gliner_resume_preview(text: str, privacy: str, *, manual: bool = False):
    check_text(text)
    review = None
    if not manual:
        try:
            review = review_resume_text(text, detector="gliner")
        except ReviewUnavailableError:
            raise HTTPException(503, "GLiNER is unavailable. Retry the review or edit your resume manually.") from None
    outgoing = review.redacted_text if privacy == "hide" and review else text
    check_text(outgoing)
    findings = {
        "original_text": text,
        "detected_items": [
            {**item.model_dump(), "original_span": text[item.start:item.end],
             "suggested_action": "replace" if item.status == "automatic_redaction" else "review"}
            for item in review.detected_items
        ],
    } if review else None
    return outgoing, findings


def preview_recommendation(request: RecommendationPreviewRequest, response: Response, user: AIUser):
    text = request.extracted_text
    hide = request.privacy == "hide"
    outgoing, findings = gliner_resume_preview(text, request.privacy, manual=request.manual)
    store = recommendation_approvals
    session_id = store.create((), owner=user, privacy=request.privacy)
    _, _, attempt = store.begin_preview(session_id, 0, text_hash(text), owner=user, privacy=request.privacy)
    store.finish_preview(session_id, 0, attempt, text_hash(outgoing), owner=user)
    response.headers["Cache-Control"] = "no-store"
    return {
        "session_id": session_id, "version": 0, "outgoing_text": outgoing,
        "findings": findings,
        "protected_replacements": [
            {"start": match.start(), "end": match.end()} for match in SYNTHETIC_PATTERN.finditer(outgoing)
        ] if hide else [],
    }


def approve_recommendation(request: OutgoingRequest, response: Response, user: AIUser):
    check_text(request.outgoing_text)
    token, expires_in = recommendation_approvals.approve(
        request.session_id, request.version, text_hash(request.outgoing_text),
        purpose=RECOMMENDATION_PURPOSE, owner=user,
    )
    response.headers["Cache-Control"] = "no-store"
    return {"approval_token": token, "expires_in": expires_in}


def prepare_recommendation_draft(request: RecommendationDraftRequest, user: AIUser):
    check_text(request.outgoing_text)
    outgoing_hash = text_hash(request.outgoing_text)
    store = recommendation_approvals
    _, _, attempt = store.begin_preview(request.session_id, request.version, outgoing_hash,
                                        owner=user, privacy=request.privacy)
    store.finish_preview(request.session_id, request.version, attempt, outgoing_hash, owner=user)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


def analyze_recommendation(request: AnalysisRequest, response: Response, user: AIUser) -> JobRecommendations:
    check_recommendations_enabled()
    check_text(request.outgoing_text)
    try:
        api_key = get_nvidia_api_key()
    except AIConfigurationError:
        raise HTTPException(503, "AI job recommendations are not configured.") from None
    recommendation_approvals.submit(
        request.session_id, request.version, text_hash(request.outgoing_text), request.approval_token,
        purpose=RECOMMENDATION_PURPOSE, owner=user,
    )
    return recommendation_result(request.outgoing_text, api_key, response)


def close_recommendation(request: SessionRequest, user: AIUser):
    recommendation_approvals.close(request.session_id, owner=user)
    return Response(status_code=204)


router.add_api_route("/recommendations/preview", preview_recommendation, methods=["POST"],
                     route_class_override=PrivateRecommendationsRoute)
router.add_api_route("/recommendations/draft", prepare_recommendation_draft, methods=["POST"],
                     route_class_override=PrivateRecommendationsRoute)
router.add_api_route("/recommendations/approve", approve_recommendation, methods=["POST"],
                     route_class_override=PrivateRecommendationsRoute)
router.add_api_route("/recommendations/analyze", analyze_recommendation, methods=["POST"],
                     route_class_override=PrivateRecommendationsRoute)
router.add_api_route("/recommendations/close", close_recommendation, methods=["POST"],
                     route_class_override=PrivateRecommendationsRoute)


def compare_outgoing(request: ComparisonRequest, response: Response, user: AIUser) -> JobComparison:
    """Compare an explicitly approved outgoing resume with a pasted job description."""
    # Do not alter job wording silently. Reject detectable direct identifiers before consuming approval.
    for value in (request.job.company, request.job.position, request.job.description):
        masked = masked_text(value)
        if masked.strip() and any(item.direct for item in analyze(masked).detected_items):
            raise HTTPException(422, "Remove personal contact details from the job fields before comparing.")
    api_key = consume_ai_approval(request, get_groq_api_key, user)
    try:
        result = compare_approved_resume(request.outgoing_text, request.job, api_key)
    except AIAnalysisTimeout:
        raise HTTPException(504, "Job comparison timed out. Approve the resume again before retrying.") from None
    except AIAnalysisError:
        raise HTTPException(502, "Job comparison failed. Approve the resume again before retrying.") from None
    response.headers["Cache-Control"] = "no-store"
    return result


router.add_api_route("/compare", compare_outgoing, methods=["POST"], route_class_override=PrivateAnalysisRoute)


@router.post("/close", status_code=204)
def close_review(request: SessionRequest, user: AIUser):
    approvals.close(request.session_id, owner=user)
    return Response(status_code=204)
