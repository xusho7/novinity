from dataclasses import dataclass, field, replace
from hashlib import sha256
from hmac import compare_digest
from secrets import token_urlsafe
from threading import Lock
from time import monotonic
from uuid import UUID

from fastapi import HTTPException


def text_hash(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Approval:
    token_hash: str
    expires: float
    owner: UUID
    additional_input_hash: str | None


@dataclass(frozen=True)
class RoadmapSnapshot:
    id: str
    owner: UUID
    outgoing_text: str
    covered_until: float = 0


@dataclass
class ReviewSession:
    expires: float
    identifiers: tuple[tuple[str, str], ...]
    owner: UUID
    privacy: str | None = None
    version: int = 0
    draft_hash: str | None = None
    outgoing_hash: str | None = None
    approvals: dict[str, Approval] = field(default_factory=dict)
    attempted_approvals: dict[str, int] = field(default_factory=dict)
    retryable_approvals: set[str] = field(default_factory=set)
    reviewed_matches: set[tuple[str, str]] = field(default_factory=set)
    pending_review: tuple[str, frozenset[tuple[str, str]], tuple[tuple[str, str], ...]] | None = None
    preview_attempt: int = 0
    matching_attempt: int = 0
    roadmap: RoadmapSnapshot | None = None
    discovery_roadmaps: dict[int, str] = field(default_factory=dict)
    opened_discovery_roadmaps: dict[int, dict] = field(default_factory=dict)


class ApprovalStore:
    def __init__(self, *, clock=monotonic, session_seconds=1800, approval_seconds=300):
        self.clock = clock
        self.session_seconds = session_seconds
        self.approval_seconds = approval_seconds
        self.sessions: dict[str, ReviewSession] = {}
        self.lock = Lock()

    def _clean(self, now):
        for key, session in list(self.sessions.items()):
            if session.expires <= now:
                del self.sessions[key]
            else:
                session.approvals = {
                    purpose: approval for purpose, approval in session.approvals.items()
                    if approval.expires > now
                }

    def cleanup(self):
        with self.lock:
            self._clean(self.clock())

    def create(self, identifiers, reviewed_matches=(), *, owner, privacy=None):
        with self.lock:
            now = self.clock()
            self._clean(now)
            if sum(session.owner == owner for session in self.sessions.values()) >= 16:
                raise HTTPException(429, "Too many active resume reviews. Close a review or try again later.")
            if len(self.sessions) >= 64:
                raise HTTPException(503, "The review service is busy. Try again later.")
            key = token_urlsafe(32)
            self.sessions[key] = ReviewSession(
                now + self.session_seconds, identifiers, owner=owner, privacy=privacy, reviewed_matches=set(reviewed_matches)
            )
            return key

    def close(self, key, *, owner):
        with self.lock:
            session = self.sessions.get(key)
            if session is not None and session.owner == owner:
                del self.sessions[key]

    def _get(self, key):
        self._clean(self.clock())
        if key not in self.sessions:
            raise HTTPException(410, "This review session expired. Upload the PDF again.")
        return self.sessions[key]

    def _require_version(self, session, version):
        if version != session.version:
            raise HTTPException(409, "The review changed. Prepare and approve the latest outgoing copy.")

    def _advance(self, session, version):
        if version > session.version:
            session.version = version
            session.draft_hash = session.outgoing_hash = None
            session.approvals.clear()
            session.discovery_roadmaps.clear()
            session.opened_discovery_roadmaps.clear()
            self._clear_roadmap(session)
        self._require_version(session, version)

    def _require_owner(self, session, owner):
        if session.owner != owner:
            raise HTTPException(403, "This review belongs to a different account.")

    def invalidate(self, key, version, *, owner):
        with self.lock:
            session = self._get(key)
            self._require_owner(session, owner)
            # A delayed invalidation must not clear a newer preview.
            if version > session.version:
                self._advance(session, version)

    def begin_preview(self, key, version, draft_hash, review_token=None, *, owner, privacy=None):
        with self.lock:
            session = self._get(key)
            self._require_owner(session, owner)
            if session.privacy != privacy:
                raise HTTPException(409, "The privacy option changed. Upload the PDF again.")
            self._advance(session, version)
            if session.draft_hash is not None and session.draft_hash != draft_hash:
                raise HTTPException(409, "The draft changed. Use a new review version.")
            if review_token is not None:
                pending = session.pending_review
                if pending is None or not compare_digest(pending[0], text_hash(review_token)):
                    raise HTTPException(409, "The privacy review changed. Check the latest matches again.")
                session.reviewed_matches.update(pending[1])
                session.identifiers = tuple(dict.fromkeys((*session.identifiers, *pending[2])))
                session.pending_review = None
            session.draft_hash = draft_hash
            session.outgoing_hash = None
            session.approvals.clear()
            self._clear_roadmap(session)
            session.preview_attempt += 1
            return session.identifiers, frozenset(session.reviewed_matches), session.preview_attempt

    def _get_preview_attempt(self, key, version, attempt, owner):
        session = self._get(key)
        self._require_owner(session, owner)
        self._require_version(session, version)
        if session.preview_attempt != attempt:
            raise HTTPException(409, "A newer preview is being prepared.")
        return session

    def require_review(self, key, version, attempt, matches, identifiers, *, owner):
        with self.lock:
            session = self._get_preview_attempt(key, version, attempt, owner)
            token = token_urlsafe(32)
            session.pending_review = (text_hash(token), frozenset(matches), identifiers)
            return token

    def finish_preview(self, key, version, attempt, outgoing_hash, *, owner):
        with self.lock:
            session = self._get_preview_attempt(key, version, attempt, owner)
            session.approvals.clear()
            session.pending_review = None
            session.outgoing_hash = outgoing_hash

    def _require_outgoing(self, session, outgoing_hash):
        if session.outgoing_hash is None or not compare_digest(session.outgoing_hash, outgoing_hash):
            raise HTTPException(409, "The text does not match the prepared outgoing copy.")

    def approve(self, key, version, outgoing_hash, *, purpose="resume", owner, additional_input_hash=None):
        with self.lock:
            session = self._get(key)
            if session.owner != owner:
                raise HTTPException(403, "A current approval is required. Prepare and approve the outgoing copy.")
            self._require_version(session, version)
            self._require_outgoing(session, outgoing_hash)
            return self._issue_approval(session, purpose, owner, additional_input_hash)

    def _issue_approval(self, session, purpose, owner, additional_input_hash):
        token = token_urlsafe(32)
        now = self.clock()
        expires = min(now + self.approval_seconds, session.expires)
        session.approvals[purpose] = Approval(text_hash(token), expires, owner, additional_input_hash)
        return token, max(0, int(expires - now))

    def _checked_approval(self, session, token, purpose, owner):
        approval = session.approvals.get(purpose)
        if approval is None or approval.owner != owner or not compare_digest(approval.token_hash, text_hash(token)):
            raise HTTPException(403, "A current approval is required. Prepare and approve the outgoing copy.")
        return approval

    def submit(self, key, version, outgoing_hash, token, *, purpose="resume", owner, additional_input_hash=None,
               once_per_session=False):
        with self.lock:
            session = self._get(key)
            self._require_version(session, version)
            self._require_owner(session, owner)
            approval = self._checked_approval(session, token, purpose, owner)
            self._require_outgoing(session, outgoing_hash)
            if approval.additional_input_hash != additional_input_hash:
                raise HTTPException(409, "The inputs do not match this approval. Review and approve the outgoing copies.")
            if once_per_session:
                attempts = session.attempted_approvals.get(purpose, 0)
                if attempts and purpose not in session.retryable_approvals:
                    raise HTTPException(409, "This resume analysis cannot be submitted again for this review.")
                session.retryable_approvals.discard(purpose)
                session.attempted_approvals[purpose] = attempts + 1
            del session.approvals[purpose]
            if purpose == "job-matching":
                self._clear_roadmap(session)
                return session.matching_attempt
            if purpose == "discovery-search":
                return session.privacy

    def allow_single_retry(self, key, version, *, purpose, owner):
        with self.lock:
            session = self.sessions.get(key)
            if (session is None or session.owner != owner or session.version != version
                    or session.expires <= self.clock() or session.attempted_approvals.get(purpose) != 1):
                return False
            session.approvals.pop(purpose, None)
            session.retryable_approvals.add(purpose)
            return True

    @staticmethod
    def _clear_roadmap(session):
        session.matching_attempt += 1
        session.roadmap = None
        session.approvals.pop("career-roadmap", None)

    def save_discovery_roadmaps(self, key, version, owner, snapshots):
        with self.lock:
            session = self._get(key)
            self._require_owner(session, owner)
            self._require_version(session, version)
            session.discovery_roadmaps = snapshots

    def open_discovery_roadmap(self, key, version, owner, rank, create):
        with self.lock:
            session = self._get(key)
            self._require_owner(session, owner)
            self._require_version(session, version)
            if rank not in session.discovery_roadmaps:
                raise HTTPException(404, "This job is no longer available in your search results.")
            if rank not in session.opened_discovery_roadmaps:
                session.opened_discovery_roadmaps[rank] = create(session.discovery_roadmaps[rank], owner)
            return session.opened_discovery_roadmaps[rank]

    def save_roadmap_snapshot(self, key, version, attempt, owner, outgoing_text, *, allow_roadmap=False):
        with self.lock:
            session = self._get(key)
            self._require_version(session, version)
            self._require_owner(session, owner)
            if attempt != session.matching_attempt:
                raise HTTPException(409, "A newer match replaced this assessment.")
            if outgoing_text is None:
                return None
            expires = min(session.expires, self.clock() + self.approval_seconds) if allow_roadmap else 0
            snapshot = RoadmapSnapshot(token_urlsafe(32), owner, outgoing_text, expires)
            session.roadmap = snapshot
            return snapshot.id

    def _get_roadmap(self, key, version, snapshot_id, owner):
        session = self._get(key)
        self._require_version(session, version)
        snapshot = session.roadmap
        if snapshot is None or snapshot.id != snapshot_id or snapshot.owner != owner:
            raise HTTPException(409, "This assessment is no longer available. Assess the job match again.")
        return session, snapshot

    def preview_roadmap(self, key, version, snapshot_id, owner):
        with self.lock:
            _, snapshot = self._get_roadmap(key, version, snapshot_id, owner)
            return snapshot.outgoing_text

    def prepare_roadmap(self, key, version, snapshot_id, owner):
        with self.lock:
            _, snapshot = self._get_roadmap(key, version, snapshot_id, owner)
            return snapshot.outgoing_text, snapshot.covered_until > self.clock()

    def submit_covered_roadmap(self, key, version, snapshot_id, owner):
        with self.lock:
            session, snapshot = self._get_roadmap(key, version, snapshot_id, owner)
            if snapshot.covered_until <= self.clock():
                raise HTTPException(403, "Roadmap consent is required.")
            session.roadmap = replace(snapshot, covered_until=0)
            return snapshot.outgoing_text

    def approve_roadmap(self, key, version, snapshot_id, owner, outgoing_text):
        with self.lock:
            session, snapshot = self._get_roadmap(key, version, snapshot_id, owner)
            if snapshot.outgoing_text != outgoing_text:
                raise HTTPException(409, "Review and approve the exact roadmap preview.")
            session.roadmap = replace(snapshot, covered_until=0)
            return self._issue_approval(session, "career-roadmap", owner, text_hash(snapshot.outgoing_text))

    def submit_roadmap(self, key, version, snapshot_id, owner, token):
        with self.lock:
            session, snapshot = self._get_roadmap(key, version, snapshot_id, owner)
            approval = self._checked_approval(session, token, "career-roadmap", owner)
            if approval.additional_input_hash != text_hash(snapshot.outgoing_text):
                raise HTTPException(409, "Review and approve the exact roadmap preview.")
            del session.approvals["career-roadmap"]
            return snapshot.outgoing_text
