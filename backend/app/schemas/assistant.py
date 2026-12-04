from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BeforeValidator, ConfigDict, Field, StringConstraints, ValidationInfo, model_validator

from pydantic_core import PydanticCustomError

from app.schemas.trip import ActivityContent, Money, TripDate, TripSchema, clean_text

AssistantText = Annotated[str, StringConstraints(min_length=1, max_length=1000), BeforeValidator(clean_text)]
ConversationTitle = Annotated[str, StringConstraints(min_length=1, max_length=100), BeforeValidator(clean_text)]
ActivityChanges = Annotated[list[ActivityContent], Field(min_length=1, max_length=8)]


class ConversationCreate(TripSchema):
    title: ConversationTitle = "New conversation"
    trip_id: UUID | None = None


class UserMessage(TripSchema):
    text: AssistantText


class ExpenseChanges(TripSchema):
    accommodation: Money | None = None
    food: Money | None = None
    transport: Money | None = None
    activity: Money | None = None
    other: Money | None = None

    @model_validator(mode="after")
    def nonempty(self) -> Self:
        if not self.model_dump(exclude_none=True):
            raise PydanticCustomError("empty_proposal_expenses", "Provide at least one expense change")
        return self


class DayChanges(TripSchema):
    date: TripDate
    morning: ActivityChanges | None = None
    afternoon: ActivityChanges | None = None
    evening: ActivityChanges | None = None
    expenses: ExpenseChanges | None = None

    @model_validator(mode="after")
    def nonempty(self) -> Self:
        if not self.model_dump(exclude={"date"}, exclude_none=True):
            raise PydanticCustomError("empty_proposal_changes", "Provide at least one itinerary change")
        return self


class AssistantAnswer(TripSchema):
    text: AssistantText
    proposal: DayChanges | None = None

    @model_validator(mode="after")
    def validate_attachment(self, info: ValidationInfo) -> Self:
        if self.proposal is not None and info.context is not None:
            selected_day = info.context["proposal_date"]
            if selected_day is None:
                raise PydanticCustomError("proposal_without_selected_day", "Proposals require a selected trip day")
            if self.proposal.date != selected_day:
                raise PydanticCustomError("proposal_date_mismatch", "The proposal must target the selected trip day")
        return self


class SavedProposal(TripSchema):
    trip_id: UUID
    revision: int
    change: DayChanges


class ConversationSummary(TripSchema):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    trip_id: UUID | None
    title: str
    message_count: int
    updated_at: datetime


class MessageView(TripSchema):
    model_config = ConfigDict(from_attributes=True)
    position: int
    role: Literal["user", "assistant"]
    content: str
    proposal: SavedProposal | None
    created_at: datetime


class ConversationDetail(ConversationSummary):
    messages: list[MessageView]
