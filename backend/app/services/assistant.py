import re
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.contracts import AIRequest, Operation, ProviderResponse
from app.ai.fake import FakeProvider
from app.ai.prompts.assistant import assistant_prompt
from app.ai.schema import compact_provider_schema
from app.models.conversation import Conversation, ConversationMessage
from app.schemas.assistant import AssistantAnswer, DayChanges, SavedProposal
from app.schemas.trip import ItineraryDay, TripDetail, TripUpdate
from app.services.trips import get_trip

MESSAGE_PAGE_SIZE = 50
CONTEXT_SIZE = 12


def owned_conversation(db: Session, owner_id: UUID, thread_id: UUID, *, lock: bool = False) -> Conversation:
    query = select(Conversation).where(Conversation.id == thread_id, Conversation.owner_id == owner_id)
    result = db.scalar(query.with_for_update() if lock else query)
    if result is None:
        raise HTTPException(404, "Conversation not found")
    return result


def messages(db: Session, thread_id: UUID, limit: int, before: int | None = None) -> list[ConversationMessage]:
    query = select(ConversationMessage).where(ConversationMessage.conversation_id == thread_id)
    if before is not None:
        query = query.where(ConversationMessage.position < before)
    return list(reversed(list(db.scalars(query.order_by(ConversationMessage.position.desc()).limit(limit)))))


def bounded_text(text: str, size: int) -> str:
    return text.encode("utf-8")[:size].decode("utf-8", errors="ignore")


def prepare_answer(
    history: list[ConversationMessage], question: str, trip: TripDetail | None, preferences: dict, offline: bool,
) -> tuple[AIRequest[AssistantAnswer], FakeProvider | None]:
    context = {
        "preferences": preferences,
        "messages": [{"role": item.role, "text": bounded_text(item.content, 500)} for item in history]
        + [{"role": "user", "text": question}],
        "trip": None,
    }
    day = None
    if trip is not None:
        days = {day.date.isoformat(): day for day in trip.itinerary.days}
        explicit_date = re.search(r"\b\d{4}-\d{2}-\d{2}\b", question)
        day = days.get(explicit_date[0]) if explicit_date else trip.itinerary.days[0]
        context["trip"] = {
            "destination": trip.destination, "start_date": trip.start_date.isoformat(),
            "end_date": trip.end_date.isoformat(), "travelers": trip.travelers,
            "budget": str(trip.budget), "currency": trip.currency,
            "estimated_expenses": str(trip.budget_summary.total_estimated_expenses),
            "day": None if day is None else {
                "date": day.date.isoformat(), "expenses": day.expenses.model_dump(mode="json"),
                **{period: [bounded_text(activity.title, 100) for activity in getattr(day, period)]
                   for period in ("morning", "afternoon", "evening")},
            },
        }
    schema = None
    if not offline:
        schema = compact_provider_schema(AssistantAnswer.model_json_schema())
        if day is None:
            schema["properties"].pop("proposal")
            schema.pop("$defs", None)
    request = AIRequest(
        Operation.ASSISTANT, assistant_prompt(context), AssistantAnswer,
        validation_context={"proposal_date": day.date if day else None},
        provider_schema=schema,
    )
    fake = FakeProvider(ProviderResponse(offline_answer(question, day).model_dump_json())) if offline else None
    return request, fake


def offline_answer(question: str, day: ItineraryDay | None) -> AssistantAnswer:
    if day and re.search(r"\b(cheaper|budget|cost|replace|expense)\b", question, re.IGNORECASE):
        return AssistantAnswer(
            text="Offline demonstration. Consider a public attraction and verify admission locally. Review the proposed expense estimate.",
            proposal=DayChanges.model_validate({"date": day.date, "expenses": {"activity": "0.00"}}),
        )
    return AssistantAnswer(
        text="Offline demonstration. Consider public museums, markets, and gardens for lower-cost options. "
             "Check local admission, access, and opening hours independently.",
    )


def save_turn(
    db: Session, thread: Conversation, question: str, answer: AssistantAnswer, trip: TripDetail | None,
) -> None:
    proposal = None
    if answer.proposal is not None and trip is not None:
        proposal = SavedProposal(trip_id=trip.id, revision=trip.revision, change=answer.proposal).model_dump(mode="json")
    db.add_all([
        ConversationMessage(conversation_id=thread.id, position=thread.message_count + 1, role="user", content=question),
        ConversationMessage(conversation_id=thread.id, position=thread.message_count + 2, role="assistant",
                            content=answer.text, proposal=proposal),
    ])
    thread.message_count += 2
    thread.updated_at = func.statement_timestamp()
    db.commit()


def proposal_preview(db: Session, owner_id: UUID, thread: Conversation, position: int) -> TripDetail:
    message = db.get(ConversationMessage, (thread.id, position))
    if message is None or message.proposal is None or thread.trip_id is None:
        raise HTTPException(404, "Proposal unavailable")
    proposal = SavedProposal.model_validate(message.proposal)
    if thread.trip_id != proposal.trip_id:
        raise HTTPException(404, "Proposal unavailable")
    trip = get_trip(db, owner_id, proposal.trip_id)
    if trip.revision != proposal.revision:
        raise HTTPException(409, "Trip changed. Ask for a new proposal.")
    changes = proposal.change.model_dump(exclude_none=True, exclude={"date"})
    data = trip.model_dump(exclude={"budget_summary"})
    for day in data["itinerary"]["days"]:
        if day["date"] == proposal.change.date:
            for period in ("morning", "afternoon", "evening"):
                if period in changes:
                    unchanged = {(item["title"], item["category"]): item.get("attraction") for item in day[period]}
                    day[period] = [
                        item | {"attraction": unchanged.get((item["title"], item["category"]))}
                        for item in changes[period]
                    ]
            day["expenses"].update(changes.get("expenses", {}))
            break
    fields = TripUpdate.model_validate({key: data[key] for key in TripUpdate.model_fields})
    return TripDetail.model_validate(data | fields.model_dump())
