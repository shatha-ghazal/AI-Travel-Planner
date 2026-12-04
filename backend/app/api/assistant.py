from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.routing import APIRoute
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.contracts import Outcome
from app.ai.errors import AIAccountError, AIError, AIInputError, AIProviderError, AIQuotaError
from app.ai.service import AIService
from app.auth.dependencies import Database, active_user, unauthorized
from app.db.models import User
from app.models.conversation import Conversation
from app.schemas.assistant import ConversationCreate, ConversationDetail, ConversationSummary, UserMessage
from app.schemas.trip import TripDetail
from app.services import assistant
from app.services.trips import get_trip

ASSISTANT_PATH = "/api/v1/assistant/threads"
MAX_BODY_BYTES = 16384
Owner = Annotated[User, Depends(active_user)]
ThreadOffset = Annotated[int, Query(ge=0, le=2**31 - 1)]
MessagePosition = Annotated[int, Query(ge=1, le=2**31 - 1)]


class BoundedAssistantRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def bounded(request: Request):
            if request.method != "POST":
                return await handle(request)
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > MAX_BODY_BYTES:
                    raise HTTPException(413, "Conversation request is too large")
                body.extend(chunk)

            async def receive():
                return {"type": "http.request", "body": bytes(body), "more_body": False}

            return await handle(Request(request.scope, receive))

        return bounded


router = APIRouter(prefix=ASSISTANT_PATH, tags=["Assistant"], route_class=BoundedAssistantRoute,
                   responses={401: {"description": "Active account required"}})


def detail(db: Session, thread: Conversation, before: int | None = None) -> ConversationDetail:
    summary = ConversationSummary.model_validate(thread).model_dump()
    cutoff = min(before, thread.message_count + 1) if before is not None else thread.message_count + 1
    return ConversationDetail(**summary, messages=assistant.messages(db, thread.id, assistant.MESSAGE_PAGE_SIZE, cutoff))


@router.post("", status_code=201)
def create_thread(payload: ConversationCreate, owner: Owner, db: Database) -> ConversationDetail:
    if payload.trip_id is not None:
        get_trip(db, owner.id, payload.trip_id)
    thread = Conversation(owner_id=owner.id, trip_id=payload.trip_id, title=payload.title)
    db.add(thread)
    db.commit()
    return detail(db, thread)


@router.get("")
def list_threads(owner: Owner, db: Database, offset: ThreadOffset = 0) -> list[ConversationSummary]:
    return list(db.scalars(select(Conversation).where(Conversation.owner_id == owner.id)
                           .order_by(Conversation.updated_at.desc(), Conversation.id.desc()).offset(offset).limit(50)))


@router.get("/{thread_id}")
def read_thread(thread_id: UUID, owner: Owner, db: Database, before: MessagePosition | None = None) -> ConversationDetail:
    return detail(db, assistant.owned_conversation(db, owner.id, thread_id), before)


@router.delete("/{thread_id}", status_code=204)
def delete_thread(thread_id: UUID, owner: Owner, db: Database) -> Response:
    db.delete(assistant.owned_conversation(db, owner.id, thread_id, lock=True))
    db.commit()
    return Response(status_code=204)


@router.post("/{thread_id}/messages", responses={
    404: {"description": "Conversation or attached trip unavailable"},
    409: {"description": "Conversation changed while preparing the answer"},
    413: {"description": "Conversation request exceeds the size limit"},
    429: {"description": "AI quota reached"},
    502: {"description": "Unusable provider response"},
    503: {"description": "AI service unavailable"},
    504: {"description": "Provider transport timed out"},
})
def send_message(thread_id: UUID, payload: UserMessage, request: Request, owner: Owner, db: Database) -> ConversationDetail:
    owner_id = owner.id
    thread = assistant.owned_conversation(db, owner_id, thread_id)
    trip_id, count = thread.trip_id, thread.message_count
    trip = get_trip(db, owner_id, trip_id) if trip_id else None
    preferences = {key: getattr(owner, key) for key in ("interests", "currency", "lodging", "transportation")}
    history = assistant.messages(db, thread_id, assistant.CONTEXT_SIZE - 1, count + 1)
    settings = request.app.state.settings
    ai_request, fake = assistant.prepare_answer(history, payload.text, trip, preferences, settings.ai_provider == "fake")
    db.rollback()
    try:
        service = AIService(settings, request.app.state.session_factory, fake)
        answer = service.run(owner_id, ai_request).content
    except AIAccountError:
        raise unauthorized() from None
    except AIInputError:
        raise HTTPException(422, "Conversation context exceeds the AI input limit") from None
    except AIQuotaError:
        raise HTTPException(429, "The daily AI request limit was reached") from None
    except AIProviderError as failure:
        status, message = {
            Outcome.TIMEOUT: (504, "The assistant timed out"),
            Outcome.REFUSED: (422, "The assistant could not fulfill the request"),
            Outcome.PROVIDER_QUOTA: (429, "The provider is temporarily at capacity"),
            Outcome.CREDENTIALS: (503, "The assistant is temporarily unavailable"),
            Outcome.CONNECTION: (503, "The assistant is temporarily unavailable"),
        }.get(failure.outcome, (502, "The provider returned an unusable answer"))
        raise HTTPException(status, message) from None
    except AIError:
        raise HTTPException(503, "The assistant is temporarily unavailable") from None

    thread = assistant.owned_conversation(db, owner_id, thread_id, lock=True)
    if thread.message_count != count or thread.trip_id != trip_id:
        raise HTTPException(409, "Conversation changed. Reload it before sending again.")
    assistant.save_turn(db, thread, payload.text, answer, trip)
    return detail(db, thread)


@router.get("/{thread_id}/messages/{position}/proposal", responses={
    404: {"description": "Conversation, trip, or proposal unavailable"},
    409: {"description": "The trip revision changed"},
})
def preview_proposal(thread_id: UUID, position: int, owner: Owner, db: Database) -> TripDetail:
    return assistant.proposal_preview(db, owner.id, assistant.owned_conversation(db, owner.id, thread_id), position)
