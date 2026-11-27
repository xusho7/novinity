from threading import Lock
from typing import Literal

import pymupdf
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from backend.resume.resume_privacy import (
    DetectedItem,
    Detector,
    MAX_REVIEW_CHARACTERS,
    ResumePrivacyReview,
    ReviewUnavailableError,
    review_resume_text,
)

from backend.resume.resume_security import MAX_PDF_BYTES, PrivatePDFRoute, PrivateResumeRoute, limit_resume_request

MAX_PDF_PAGES = 25
router = APIRouter(route_class=PrivateResumeRoute, dependencies=[Depends(limit_resume_request)])

# MuPDF diagnostics can include snippets from malformed documents.
pymupdf.TOOLS.mupdf_display_errors(False)
pymupdf.TOOLS.mupdf_display_warnings(False)
pdf_lock = Lock()


class ResumeExtraction(BaseModel):
    filename: str
    page_count: int
    extracted_text: str


class ResumeReviewRequest(BaseModel):
    extracted_text: str
    detector: Detector = "presidio"


class ReviewFinding(DetectedItem):
    original_span: str
    suggested_action: Literal["replace", "review"]


class ResumeReviewResponse(ResumePrivacyReview):
    detected_items: list[ReviewFinding]


class ResumePDFError(ValueError):
    """A PDF problem with a message safe to return to the uploader."""


def extract_pdf_text(content: bytes) -> tuple[int, str]:
    if not content:
        raise ResumePDFError("The uploaded file is empty.")
    if not content.startswith(b"%PDF-"):
        raise ResumePDFError("The uploaded file is not a PDF.")

    # Keep concurrent requests from entering PyMuPDF at the same time.
    with pdf_lock:
        try:
            with pymupdf.open(stream=content) as document:
                if not document.is_pdf:
                    raise ResumePDFError("The uploaded file is not a PDF.")
                if document.needs_pass or document.xref_get_key(-1, "Encrypt")[0] != "null":
                    raise ResumePDFError("This PDF is encrypted. Upload an unencrypted copy.")
                page_count = document.page_count
                if not page_count:
                    raise ResumePDFError("This PDF has no pages.")
                if page_count > MAX_PDF_PAGES:
                    raise ResumePDFError("The PDF exceeds the 25-page limit.")
                pages = []
                total = 0
                for page in document:
                    page_text = page.get_text("text", sort=True).strip()
                    total += len(page_text) + (2 if pages else 0)
                    if total > MAX_REVIEW_CHARACTERS:
                        raise ResumePDFError("The PDF exceeds the extracted-text limit.")
                    pages.append(page_text)
        except (RuntimeError, pymupdf.mupdf.FzErrorBase):
            raise ResumePDFError("This PDF is unreadable. Try exporting it again.") from None
        finally:
            pymupdf.TOOLS.reset_mupdf_warnings()

    if not any(pages):
        raise ResumePDFError("This PDF has no extractable text. Upload a text-based PDF instead of a scan or blank document.")
    return page_count, "\n\n".join(pages).strip()


async def extract_resume(request: Request, response: Response) -> ResumeExtraction:
    """Extract text from a PDF resume up to 5 MB."""
    try:
        async with request.form(max_files=1, max_fields=0) as form:
            file = form.get("file")
            if not isinstance(file, UploadFile):
                raise HTTPException(422, "Upload one PDF file.")
            if file.size is not None and file.size > MAX_PDF_BYTES:
                raise HTTPException(413, "The PDF exceeds the 5 MB upload limit.")
            content = await file.read(MAX_PDF_BYTES + 1)
            if len(content) > MAX_PDF_BYTES:
                raise HTTPException(413, "The PDF exceeds the 5 MB upload limit.")
            page_count, text = await run_in_threadpool(extract_pdf_text, content)
            filename = file.filename or "backend.api.resume.pdf"
    except ResumePDFError as error:
        raise HTTPException(422, str(error)) from None
    except HTTPException as error:
        if error.status_code == 400:
            raise HTTPException(400, "Invalid PDF upload.") from None
        raise

    response.headers["Cache-Control"] = "no-store"
    return ResumeExtraction(
        filename=filename,
        page_count=page_count,
        extracted_text=text,
    )


router.add_api_route(
    "/resume/extract", extract_resume, methods=["POST"], tags=["resume"],
    route_class_override=PrivatePDFRoute,
    openapi_extra={"requestBody": {"required": True, "content": {"multipart/form-data": {
        "schema": {"type": "object", "required": ["file"], "properties": {"file": {"type": "string", "format": "binary"}}},
    }}}},
)


@router.post("/resume/review", tags=["resume"])
def review_resume(request: ResumeReviewRequest, response: Response) -> ResumeReviewResponse:
    """Review extracted text locally with the English model.

    The working copy replaces high-confidence identifiers and retains uncertain ones.
    """
    text = request.extracted_text
    if not text.strip():
        raise HTTPException(422, "Provide nonempty extracted resume text.")
    if len(text) > MAX_REVIEW_CHARACTERS:
        raise HTTPException(413, "Resume review accepts up to 100,000 characters.")
    try:
        result = review_resume_text(text, detector=request.detector)
    except ReviewUnavailableError:
        raise HTTPException(503, "Local resume review dependencies or model are unavailable.") from None
    response.headers["Cache-Control"] = "no-store"
    return ResumeReviewResponse(
        original_text=result.original_text,
        redacted_text=result.redacted_text,
        detected_items=[
            ReviewFinding(
                **item.model_dump(), original_span=text[item.start:item.end],
                suggested_action="replace" if item.status == "automatic_redaction" else "review",
            )
            for item in result.detected_items
        ],
    )
