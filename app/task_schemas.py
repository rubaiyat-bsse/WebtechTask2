from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, StringConstraints

from app.schemas import InputModel


class TaskUpdate(InputModel):
    title: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    completed: bool


class TaskCreate(TaskUpdate):
    completed: bool = False


class TaskRead(BaseModel):
    id: UUID
    title: str
    completed: bool
