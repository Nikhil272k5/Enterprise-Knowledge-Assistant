from __future__ import annotations

import json
import uuid
from collections.abc import Iterator

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import chat_rate_limit, get_db_session
from app.core.authz import Principal
from app.core.constants import SAFE_ERROR_MESSAGE
from app.core.exceptions import AppError, NotFound
from app.db.models import ChatMessage, ChatSession
from app.db.session import get_session_factory, set_tenant
from app.schemas.rag import (
    AnswerResponse,
    FeedbackRequest,
    MessageOut,
    QueryRequest,
    SessionCreate,
    SessionDetailOut,
    SessionOut,
)
from app.services.rag_service import RAGService

router = APIRouter(prefix="/api/v1/chat", tags=["chat"])


def _own_session(db: Session, p: Principal, session_id: uuid.UUID) -> ChatSession:
    """Chat sessions are private: scoped to tenant AND user. Others get a plain 404."""
    s = db.scalar(
        select(ChatSession).where(
            ChatSession.id == session_id,
            ChatSession.organization_id == p.organization_id,
            ChatSession.user_id == p.user_id,
        )
    )
    if s is None:
        raise NotFound("Session not found")
    return s


def _history(db: Session, session: ChatSession, limit: int = 6) -> list[str]:
    rows = db.scalars(
        select(ChatMessage.content)
        .where(
            ChatMessage.session_id == session.id,
            ChatMessage.organization_id == session.organization_id,
            ChatMessage.role == "user",
        )
        .order_by(ChatMessage.created_at.desc())
        .limit(limit)
    )
    return list(reversed(list(rows)))


def _resolve_session(db: Session, p: Principal, body: QueryRequest) -> ChatSession:
    if body.session_id:
        return _own_session(db, p, body.session_id)
    s = ChatSession(
        organization_id=p.organization_id, user_id=p.user_id, title=body.question.strip()[:80] or "New chat"
    )
    db.add(s)
    db.flush()
    return s


def _persist(db: Session, p: Principal, session: ChatSession, question: str, resp: AnswerResponse) -> None:
    db.add(ChatMessage(organization_id=p.organization_id, session_id=session.id, role="user", content=question))
    msg = ChatMessage(
        organization_id=p.organization_id,
        session_id=session.id,
        role="assistant",
        content=resp.answer,
        answer_metadata=resp.model_dump(mode="json", exclude={"answer"}),
    )
    db.add(msg)
    db.flush()
    resp.message_id, resp.session_id = msg.id, session.id


def _scrub_cache_flag(resp: AnswerResponse, p: Principal) -> AnswerResponse:
    """Only admins/developers see the cache indicator (spec: admin-visible diagnostics)."""
    if not p.is_admin:
        resp.retrieval_summary.cache_hit = False
    return resp


@router.post("/sessions", response_model=SessionOut, status_code=201)
def create_session(body: SessionCreate, p: Principal = Depends(chat_rate_limit), db: Session = Depends(get_db_session)):
    s = ChatSession(organization_id=p.organization_id, user_id=p.user_id, title=body.title)
    db.add(s)
    db.flush()
    return SessionOut(id=s.id, title=s.title, created_at=s.created_at)


@router.get("/sessions", response_model=list[SessionOut])
def list_sessions(p: Principal = Depends(chat_rate_limit), db: Session = Depends(get_db_session)):
    rows = db.scalars(
        select(ChatSession)
        .where(ChatSession.organization_id == p.organization_id, ChatSession.user_id == p.user_id)
        .order_by(ChatSession.created_at.desc())
        .limit(200)
    )
    return [SessionOut(id=s.id, title=s.title, created_at=s.created_at) for s in rows]


@router.get("/sessions/{session_id}", response_model=SessionDetailOut)
def get_session(
    session_id: uuid.UUID,
    p: Principal = Depends(chat_rate_limit),
    db: Session = Depends(get_db_session),
):
    """Query history for one session. Stored answers are re-checked against current permissions."""
    s = _own_session(db, p, session_id)
    msgs = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.session_id == s.id, ChatMessage.organization_id == p.organization_id)
        .order_by(ChatMessage.created_at)
    )
    return SessionDetailOut(
        id=s.id,
        title=s.title,
        created_at=s.created_at,
        messages=[
            MessageOut(
                id=m.id,
                role=m.role,
                content=m.content,
                answer_metadata=_history_metadata(db, p, m),
                feedback=m.feedback,
                created_at=m.created_at,
            )
            for m in msgs
        ],
    )


def _history_metadata(db: Session, p: Principal, m: ChatMessage) -> dict | None:
    """Drop citations/excerpts from history if the user can no longer read their documents."""
    meta = m.answer_metadata
    if not meta:
        return None
    from app.core.authz import chunk_filter_for
    from app.db.models import DocumentChunk

    ids = [c["chunk_id"] for c in meta.get("citations", [])]
    if ids:
        ok = {
            str(i)
            for i in db.scalars(
                select(DocumentChunk.id).where(DocumentChunk.id.in_([uuid.UUID(x) for x in ids]), chunk_filter_for(p))
            )
        }
        meta = {
            **meta,
            "citations": [c for c in meta["citations"] if c["chunk_id"] in ok],
            "retrieved": [r for r in meta.get("retrieved", []) if str(r["chunk_id"]) in ok],
        }
    if not p.is_admin and "retrieval_summary" in meta:
        meta = {**meta, "retrieval_summary": {**meta["retrieval_summary"], "cache_hit": False}}
    return meta


@router.post("/query", response_model=AnswerResponse)
def query(
    body: QueryRequest, p: Principal = Depends(chat_rate_limit), db: Session = Depends(get_db_session)
) -> AnswerResponse:
    session = _resolve_session(db, p, body)
    history = _history(db, session)
    resp = RAGService(db).answer(p, body.question, session_id=session.id, history_user_turns=history)
    _persist(db, p, session, body.question, resp)
    return _scrub_cache_flag(resp, p)


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@router.post("/query/stream")
def query_stream(
    body: QueryRequest, p: Principal = Depends(chat_rate_limit), db: Session = Depends(get_db_session)
) -> StreamingResponse:
    """Server-Sent Events. Validation/ownership errors surface as HTTP errors *before* streaming."""
    session = _resolve_session(db, p, body)
    history = _history(db, session)
    session_id = session.id
    db.commit()  # make the session durable; the stream uses its own DB session
    org_id = p.organization_id

    def gen() -> Iterator[str]:
        sdb = get_session_factory()()
        try:
            set_tenant(sdb, org_id)
            sess = sdb.get(ChatSession, session_id)
            assert sess is not None
            service = RAGService(sdb)
            final: AnswerResponse | None = None
            for event, data in service.answer_events(
                p, body.question, session_id=session_id, history_user_turns=history
            ):
                if event == "completed":
                    final = AnswerResponse.model_validate(data)
                    _persist(sdb, p, sess, body.question, final)
                    _scrub_cache_flag(final, p)
                    data = final.model_dump(mode="json")
                yield _sse(event, data)
            sdb.commit()
        except AppError as exc:
            sdb.rollback()
            yield _sse("error", {"message": exc.message})
        except Exception:  # noqa: BLE001 - never leak internals over the stream
            sdb.rollback()
            yield _sse("error", {"message": SAFE_ERROR_MESSAGE})
        finally:
            sdb.close()

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/feedback", status_code=204)
def feedback(
    body: FeedbackRequest,
    p: Principal = Depends(chat_rate_limit),
    db: Session = Depends(get_db_session),
) -> None:
    msg = db.scalar(
        select(ChatMessage)
        .join(ChatSession, ChatSession.id == ChatMessage.session_id)
        .where(
            ChatMessage.id == body.message_id,
            ChatMessage.role == "assistant",
            ChatSession.user_id == p.user_id,
            ChatSession.organization_id == p.organization_id,
        )
    )
    if msg is None:
        raise NotFound("Message not found")
    msg.feedback, msg.feedback_comment = body.rating, body.comment


_ = json
