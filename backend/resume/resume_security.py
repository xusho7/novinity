"""Authentication, request limits, and private validation errors for resume routes."""

from threading import Lock
from time import monotonic

from fastapi import Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from backend.auth.supabase import require_application_user

MAX_PDF_BYTES = 5 * 1024 * 1024
MAX_MULTIPART_BYTES = MAX_PDF_BYTES + 64 * 1024
MAX_JSON_BYTES = 2 * 1024 * 1024


class ResumeRequestLimits:
    def __init__(self, *, clock=monotonic, per_minute=120):
        self.clock = clock
        self.per_minute = per_minute
        self.entries = {}
        self.lock = Lock()

    def check(self, user):
        with self.lock:
            now = self.clock()
            deadline, count = self.entries.get(user, (0, 0))
            if deadline <= now:
                if len(self.entries) >= 4096:
                    self.entries = {owner: entry for owner, entry in self.entries.items() if entry[0] > now}
                    if len(self.entries) >= 4096:
                        raise HTTPException(503, "The resume service is busy. Try again later.")
                deadline, count = now + 60, 0
            if count >= self.per_minute:
                raise HTTPException(429, "Too many resume requests. Try again in a minute.",
                                    headers={"Retry-After": "60"})
            self.entries[user] = deadline, count + 1


def limit_resume_request(request: Request, user=Depends(require_application_user)):
    request.app.state.resume_request_limits.check(user)


class PrivateResumeRoute(APIRoute):
    invalid_request_detail = "Invalid resume request."
    max_body_bytes = MAX_JSON_BYTES

    def get_route_handler(self):
        route_handler = super().get_route_handler()

        async def handle(request: Request):
            received = 0

            async def limited_receive():
                nonlocal received
                message = await request.receive()
                received += len(message.get("body", b""))
                if received > self.max_body_bytes:
                    raise HTTPException(413, "The resume request exceeds the upload limit.")
                return message

            length = request.headers.get("content-length")
            if length is not None and (not length.isascii() or not length.isdecimal() or len(length) > 20):
                raise HTTPException(400, "Invalid request length.")
            if length is not None and int(length) > self.max_body_bytes:
                raise HTTPException(413, "The resume request exceeds the upload limit.")
            try:
                return await route_handler(Request(request.scope, limited_receive))
            except RequestValidationError:
                return JSONResponse(status_code=422, content={"detail": self.invalid_request_detail},
                                    headers={"Cache-Control": "no-store"})

        return handle


class PrivatePDFRoute(PrivateResumeRoute):
    max_body_bytes = MAX_MULTIPART_BYTES
