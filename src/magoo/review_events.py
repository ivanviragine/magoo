"""Version 1 of the persisted Magoo review journal."""

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class EventType(StrEnum):
    """Event names retained from journals written by earlier Magoo releases."""

    CONVERSATION_STARTED = "conversation.started"
    CONVERSATION_CONTINUED = "conversation.continued"
    PARTICIPANT_READY = "participant.ready"
    TURN_STARTED = "turn.started"
    TURN_PROGRESS = "turn.progress"
    TURN_FINISHED = "turn.finished"
    MESSAGE_COMMITTED = "message.committed"
    INPUT_REQUESTED = "input.requested"
    INPUT_RESOLVED = "input.resolved"
    CONVERSATION_FINISHED = "conversation.finished"


class ConversationEvent(BaseModel):
    """One entry in a review's `events.jsonl`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: int = 1
    run_id: str
    seq: int = Field(ge=1)
    ts: datetime
    type: EventType
    data: dict[str, Any] = Field(default_factory=dict)
