from uuid import UUID

from pydantic import BaseModel, ConfigDict


class Task(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    owner_id: UUID
    title: str
    completed: bool
